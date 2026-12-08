"""Runner verification engine (FEATURES § 2): re-check a step a worker marked done with the step's own `Verify:`
clause.

  verify.py extract --step <id> --tasks <file> [--repo <dir>] [--conf <verify.conf>] [--json]
  verify.py run --step <id> --loop-dir <dir> [--start-sha <sha>] [--mode off|commands|full] [--workdir <dir>]
                [--rung <rung>] [--timeout <dur>] [--total-timeout <dur>] [--skip-re <ere>] [--sandbox <mode>]
                [--claude <bin>] [--settings <file>] [--leave <path>]… [--json | --tsv]
  verify.py reopen --step <id> --loop-dir <dir> --reason <text> [--when "<YYYY-MM-DD HH:MM UTC>"]
                   [--others <id,id…>] [--others-only]

`extract` prints the checks (kind, command, condition, source) without running anything (the plan checker uses
it). `reopen` is the runner's reopen edit (§ 2.4; the runner commits it; exit 1 = the step was not ticked;
`--others <ids>` also unticks steps another step's worker ticked, `--others-only` only those, S035b). `run` reads the clause from the attempt's start commit (`git show <sha>:loopster/TASKS.md`, § 2.1; without
--start-sha the working copy), runs the command checks from the repository root (or --workdir) through
`bash -c` with stdin closed, `LOOPSTER_VERIFY=1` and a timeout that kills the process tree, inside the sandbox when
LOOPSTER_SANDBOX is on (srt for repo/strict/process, the container for container; unavailable = `error`), writes
loopster/.state/verify/<step>.log (replaced per attempt), and in `full` mode asks a read-only verifier session
(loopster/VERIFY_PROMPT.md, LOOPSTER_VERIFY_RUNG) to judge the prose checks.

Result (JSON `result`): pass | unchecked | fail | error | skipped (§ 2.4). Exit codes: 0 for pass, unchecked,
error and skipped (an infrastructure fault never reopens a step; read `result`), 1 for fail, 2 usage error,
4 internal error. Settings come from the options, else the controls catalogue (when it has the key), else the
environment, else the § 2.6 defaults."""
import argparse
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

CUT = 64 * 1024                 # stdout / stderr kept per check (log and JSON)
PROMPT_CUT = 4 * 1024           # per command result in the verifier prompt
DEFAULTS = {"LOOPSTER_VERIFY": "off", "LOOPSTER_VERIFY_RUNG": "sonnet-medium", "LOOPSTER_VERIFY_TIMEOUT": "20m",
            "LOOPSTER_VERIFY_SKIP_RE": ""}
MODES = ("off", "commands", "full")
VERIFIER_TOOLS = "Read,Grep,Glob,Bash"
WINDOWS = os.name == "nt"
VERIFIER_TURNS = "15"
BUILTINS = {"cd", "test", "[", "true", "false", "echo", "printf", "exit", "export", "source", "set"}
SCRIPT_SUFFIXES = (".sh", ".bash", ".py", ".ps1", ".js", ".mjs", ".cjs", ".pl", ".rb")
PLACEHOLDER_RE = re.compile(r"<[A-Za-z][^<>]*>")
ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
SPAN_RE = re.compile(r"`([^`]*)`")
CMP_RE = re.compile(r"^(≥|>=|≤|<=|==|=|>|<)\s*(-?\d+)$")
CMP_OPS = {"≥": ">=", ">=": ">=", "≤": "<=", "<=": "<=", "==": "==", "=": "==", ">": ">", "<": "<"}
EXIT_WORDS = re.compile(r"^(passes|pass|passed|ok|runs|succeeds|exits 0|exit 0)$")
CONNECTOR_RE = re.compile(r"^(and|or|then|,|&|plus)?$")
VERDICT_RE = re.compile(r"^VERIFY:\s*(PASS|FAIL)\b\s*(.*)$")


# ---------------------------------------------------------------------------------------------- the clause

def _after_last_verify(text):
    i = text.rfind("Verify:")
    return text[i + len("Verify:"):].strip() if i >= 0 else None


def clause_of(step):
    """§ 2.1: the last `Note from …` with `Verify:` wins over the step line; the clause is the text after the
    last `Verify:` to the end of the line. None without a clause."""
    for note in reversed(step.notes or []):
        if "Verify:" in note:
            return _after_last_verify(note)
    return _after_last_verify(step.line)


def _wording(step):
    line = re.sub(r"^- \[.\]", "- [ ]", step.line)
    return [line] + [x for x in step.block[1:] if not common.NOTE_RE.match(x)]


def wording_changed(start, now):
    """True when the step's wording differs between the start commit and now, ignoring the tick and notes."""
    if start is None or now is None:
        return start is not now
    return _wording(start) != _wording(now)


# ---------------------------------------------------------------------------------------------- extraction

def split_parts(clause):
    """Split at `;` outside backticks; empty parts dropped."""
    parts, cur, inside = [], [], False
    for ch in clause:
        if ch == "`":
            inside = not inside
        if ch == ";" and not inside:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return [p.strip() for p in parts if p.strip()]


def parse_conf(text):
    """verify.conf: `name = command` and `name.pass = expected text`; `#` comments."""
    out = {}
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        if k.strip() and v.strip():
            out[k.strip()] = v.strip()
    return out


def is_command(span, repo, which=shutil.which):
    """§ 2.2 rule 1: the first word (after VAR=value words) is a runnable relative path in the repository or a
    program on PATH, and the span has no <placeholder>."""
    if not span.strip() or PLACEHOLDER_RE.search(span):
        return False
    try:
        words = shlex.split(span)
    except ValueError:
        words = span.split()
    while words and ASSIGN_RE.match(words[0]):
        words = words[1:]
    if not words:
        return False
    first = words[0]
    if "/" in first or first.startswith("."):
        if os.path.isabs(first):
            return os.path.isfile(first) and os.access(first, os.X_OK)
        p = Path(repo) / first
        return p.is_file() and (os.access(p, os.X_OK) or p.suffix in SCRIPT_SUFFIXES)
    return first in BUILTINS or bool(which(first))


def _cond(ctype, value=None):
    return {"type": ctype, "value": value}


def parse_condition(text, command=""):
    """§ 2.2 rule 2: the prose after a command as a condition."""
    raw = re.sub(r"\([^)]*\)", " ", text or "")
    raw = re.sub(r"^(?:\s|→|->|=>|[:,.–—])+", "", raw.strip())
    raw = re.sub(r"[\s.]+$", "", raw)
    t = re.sub(r"\s+", " ", raw).lower()
    if not t or EXIT_WORDS.match(t):
        return _cond("exit")
    m = re.match(r"^exits? (\d+)$", t)
    if m:
        return _cond("exit", int(m.group(1)) or None)
    m = re.match(r"^exits? (\d+)\b", t)
    if m:                                       # `exits 1 with the new reason`: exit code here, the rest is prose
        return dict(_cond("prose", (text or "").strip()), exit=int(m.group(1)))
    m = re.match(r"^(?:prints|shows|outputs)\s+`([^`]*)`", raw, re.I)
    if m:
        return _cond("contains", m.group(1))
    if t == "all pass":
        return _cond("contains", "ALL PASS")
    m = CMP_RE.match(t)
    if m:
        return _cond("cmp", [CMP_OPS[m.group(1)], int(m.group(2))])
    if t == "empty":
        return _cond("empty")
    if t == "clean" and re.match(r"^\s*git status\b", command):
        return _cond("clean")
    if t in ("non-empty", "not empty", "nonempty"):
        return _cond("nonempty")
    if t in ("fails", "exits non-zero", "exits nonzero"):
        return _cond("fails")
    return _cond("prose", (text or "").strip())


def _prose(part):
    return {"kind": "prose", "command": None, "condition": _cond("prose", part), "source": part}


def extract(clause, repo, shorthands=None, which=shutil.which):
    """The checks of CLAUSE (FEATURES § 2.2), in order."""
    checks = []
    shorthands = shorthands or {}
    for part in split_parts(clause or ""):
        pieces, pos = [], 0                      # (is_command, text) in order; literals stay as `x`
        for m in SPAN_RE.finditer(part):
            if m.start() > pos:
                pieces.append((False, part[pos:m.start()]))
            span = m.group(1)
            pieces.append((True, span) if is_command(span, repo, which) else (False, m.group(0)))
            pos = m.end()
        if pos < len(part):
            pieces.append((False, part[pos:]))
        cmds = [i for i, (c, _) in enumerate(pieces) if c]
        if not cmds:
            checks += _shorthand_checks(part, shorthands) or [_prose(part)]
            continue
        found, nxt = [], None
        for n in reversed(range(len(cmds))):
            i = cmds[n]
            end = cmds[n + 1] if n + 1 < len(cmds) else len(pieces)
            text = "".join(t for _, t in pieces[i + 1:end])
            if CONNECTOR_RE.match(re.sub(r"\s+", " ", text).strip().lower()) and nxt is not None:
                cond = dict(nxt)
            else:
                cond = parse_condition(text, pieces[i][1])
            nxt = cond
            found.append({"kind": "command", "command": pieces[i][1], "condition": cond, "source": part})
        checks += reversed(found)
    return checks


def _shorthand_checks(part, shorthands):
    names = [k for k in shorthands if not k.endswith(".pass")]
    hits = sorted(((m.start(), m.end(), k) for k in names
                   for m in [re.search(r"(?<![\w.-])" + re.escape(k) + r"(?![\w-])", part, re.I)] if m))
    out = []
    for start, end, name in hits:
        if name + ".pass" in shorthands:
            cond = _cond("contains", shorthands[name + ".pass"])
        else:
            cond = parse_condition(part[end:], shorthands[name])
        out.append({"kind": "command", "command": shorthands[name], "condition": cond, "source": part})
    return out


# ---------------------------------------------------------------------------------------------- running

def _cut(data):
    text = data.decode("utf-8", "replace") if isinstance(data, bytes) else data
    raw = text.encode("utf-8")
    if len(raw) <= CUT:
        return text
    return f"[… cut {len(raw) - CUT} bytes …]\n" + raw[-CUT:].decode("utf-8", "replace")


def _popen_kw():
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)}
    return {"start_new_session": True}


def kill_tree(p):
    """Kill P and every process it started (its process group; taskkill /T on Windows)."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            os.killpg(p.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass
    try:
        p.kill()
    except OSError:
        pass


def _spawn(argv, cwd, env, timeout, stdin_text=None):
    """Run ARGV with output in temp files (a grandchild holding a pipe cannot hang us). Returns
    (rc, stdout, stderr, secs, timed_out); rc None when it could not start (stderr = the reason)."""
    t0 = time.monotonic()
    with tempfile.TemporaryFile() as fo, tempfile.TemporaryFile() as fe:
        try:
            p = subprocess.Popen(argv, cwd=cwd, env=env, stdout=fo, stderr=fe,
                                 stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                                 **_popen_kw())
        except OSError as e:
            return None, "", f"cannot start {argv[0]}: {e}", 0.0, False
        timed_out = False
        try:
            if stdin_text is not None:
                try:
                    p.stdin.write(stdin_text.encode("utf-8"))
                    p.stdin.close()
                except OSError:
                    pass
            p.wait(timeout=max(timeout, 0.1))
        except subprocess.TimeoutExpired:
            timed_out = True
            kill_tree(p)
            p.wait()
        if os.name != "nt" and not timed_out:
            try:
                os.killpg(p.pid, signal.SIGKILL)      # leftovers a check started in the background
            except (OSError, ProcessLookupError):
                pass
        fo.seek(0)
        fe.seek(0)
        out = fo.read().decode("utf-8", "replace")
        err = fe.read().decode("utf-8", "replace")
    return p.returncode, out, err, round(time.monotonic() - t0, 2), timed_out


def _clean_lines(out, leave):
    left = []
    leave = [x.rstrip("/") for x in leave or ()]
    for line in out.splitlines():
        if not line.strip():
            continue
        path = line[3:] if len(line) > 3 else line
        path = path.split(" -> ")[-1].strip().strip('"')
        if path.startswith("loopster/.state/") or any(path == x or path.startswith(x + "/") for x in leave):
            continue
        left.append(line)
    return left


def evaluate(cond, rc, out, err, leave=()):
    """(passed, detail) of a finished command for COND."""
    t, v = cond["type"], cond.get("value")
    if t == "exit":
        want = v or 0
        return rc == want, f"exit {rc}" + ("" if rc == want else f" (want {want})")
    if t == "fails":
        return rc != 0, f"exit {rc}" + ("" if rc != 0 else " (want non-zero)")
    if t == "prose":
        want = cond.get("exit") or 0
        if rc != want:
            return False, f"exit {rc} (want {want})"
        return True, f"exit {rc}; prose left to the verifier"
    if rc != 0:
        return False, f"exit {rc}"
    if t == "contains":
        ok = v in out or v in err
        return ok, "output has " + repr(v) if ok else f"output lacks {v!r}"
    if t == "cmp":
        nums = re.findall(r"-?\d+", out)
        if not nums:
            return False, "no number in the output"
        n, (op, want) = int(nums[-1]), v
        ok = {">=": n >= want, "<=": n <= want, "==": n == want, ">": n > want, "<": n < want}[op]
        return ok, f"{n} {op} {want}" + ("" if ok else " is false")
    if t == "empty":
        return not out.strip(), "empty" if not out.strip() else "output not empty"
    if t == "nonempty":
        return bool(out.strip()), "not empty" if out.strip() else "output empty"
    if t == "clean":
        left = _clean_lines(out, leave)
        return not left, "clean" if not left else "not clean: " + "; ".join(left[:5])
    return False, f"unknown condition {t!r}"


def find_bash():
    """bash for the checks. Windows: a bash on PATH unless it is System32's WSL launcher, else Git for
    Windows' bash next to git.exe (as Find-GitBash in runner.ps1); None when there is none."""
    b = shutil.which("bash")
    if not WINDOWS:
        return b
    if b and "\\system32\\" not in os.path.normcase(b):
        return b
    g = shutil.which("git")
    if g:
        d = os.path.dirname(g)
        for c in (os.path.join(d, "..", "bin", "bash.exe"), os.path.join(d, "bash.exe"),
                  os.path.join(d, "..", "usr", "bin", "bash.exe")):
            if os.path.isfile(c):
                return os.path.abspath(c)
    return None


def run_check(check, cwd, timeout, wrap=None, env=None, leave=(), bash=None):
    """Run one command check through `bash -c` (wrapped by the sandbox prefix WRAP)."""
    bash = bash or find_bash()
    res = {"command": check["command"], "condition": check["condition"], "source": check.get("source", ""),
           "rc": None, "secs": 0.0, "timed_out": False, "passed": False, "error": "", "detail": "",
           "stdout": "", "stderr": ""}
    if check["condition"]["type"] == "prose":
        res["prose"] = check["condition"]["value"]
    if not bash or not os.path.exists(bash):
        res["error"] = res["detail"] = "bash not found"
        return res
    e = dict(os.environ if env is None else env)
    e["LOOPSTER_VERIFY"] = "1"
    rc, out, err, secs, timed_out = _spawn(list(wrap or []) + [bash, "-c", check["command"]], cwd, e, timeout)
    res.update(rc=rc, secs=secs, timed_out=timed_out, stdout=_cut(out), stderr=_cut(err))
    if rc is None:
        res["error"] = res["detail"] = err
    elif timed_out:
        res["detail"] = f"timed out after {timeout:g}s"
    else:
        res["passed"], res["detail"] = evaluate(check["condition"], rc, out, err, leave)
    return res


def sandbox_wrap(mode, loop_dir, workdir, values, plat=None, which=shutil.which, repo_root=None, kit_home=None):
    """§ 2.3: the prefix that runs a verify command under the worker's confinement. {ok, reason, wrap, files}."""
    r = {"ok": True, "reason": "", "wrap": [], "files": {}}
    if not mode or mode == "off":
        return r
    import sandbox
    b = sandbox.build(mode, loop_dir, workdir, values, plat=plat, which=which, repo_root=repo_root,
                      kit_home=kit_home)
    if not b["ok"]:
        return dict(r, ok=False, reason=b["reason"])
    if mode in ("process", "container"):
        return dict(r, wrap=list(b["wrap"]), files=dict(b["files"]))
    srt = which("srt")
    if not srt:
        return dict(r, ok=False, reason=f"sandbox runtime srt not installed (needed to run verify commands "
                                        f"under LOOPSTER_SANDBOX={mode}; npm install -g @anthropic-ai/sandbox-runtime)")
    sb = b["settings"]["sandbox"]
    fs = sb["filesystem"]
    wd = workdir.rstrip("/")
    conf = {"network": {"allowedDomains": list(sb["network"]["allowedDomains"]), "deniedDomains": []},
            "filesystem": {"denyRead": list(fs["denyRead"]),
                           "allowWrite": sandbox._uniq([wd] + list(fs["allowWrite"])),
                           "denyWrite": [wd + "/.git/hooks"]}}
    if mode == "strict" and fs.get("allowRead"):
        conf["filesystem"]["allowRead"] = list(fs["allowRead"])
    path = loop_dir.rstrip("/") + "/.state/verify-srt-settings.json"
    return dict(r, wrap=[srt, "--settings", path], files={path: json.dumps(conf, indent=2) + "\n"})


# ---------------------------------------------------------------------------------------------- verifier session

def _usage_total(u):
    if not isinstance(u, dict):
        return 0
    return sum(int(u.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                            "cache_creation_input_tokens"))


def _result_event(out):
    """The result event of `--output-format json` (one object) or stream-json (the last result line)."""
    try:
        obj = json.loads(out)
        if isinstance(obj, dict):
            return obj
        if isinstance(obj, list):
            out = "\n".join(json.dumps(x) for x in obj)
    except ValueError:
        pass
    found = None
    for line in out.splitlines():
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("type") == "result":
            found = obj
    return found


def build_prompt(prompt_file, step_block, prose, results, commit_range="", diffstat=""):
    head = Path(prompt_file).read_text(encoding="utf-8").rstrip("\n")
    lines = [head, "", "## The step", "", "```", *step_block, "```", "", "## Prose checks to judge", ""]
    lines += [f"{i}. {p}" for i, p in enumerate(prose, 1)] or ["(none)"]
    lines += ["", "## Command checks the runner ran", ""]
    for r in results:
        out = (r.get("stdout") or "") + (("\n[stderr]\n" + r["stderr"]) if r.get("stderr") else "")
        if len(out.encode("utf-8")) > PROMPT_CUT:
            out = "[… cut …]\n" + out.encode("utf-8")[-PROMPT_CUT:].decode("utf-8", "replace")
        lines += [f"- `{r['command']}` → exit {r.get('rc')}, {'passed' if r.get('passed') else 'FAILED'}",
                  "```", out.rstrip("\n"), "```"]
    if not results:
        lines.append("(none)")
    lines += ["", "## The step's commits", "", f"Range: {commit_range or '(unknown)'}", "", "```",
              (diffstat or "(no diff stat)").rstrip("\n"), "```", ""]
    return "\n".join(lines)


def rung_argv(rung):
    model, sep, effort = (rung or "").rpartition("-")
    if not sep:
        model, effort = rung, ""
    return ["--model", model] + (["--effort", effort] if effort else [])


def run_verifier(step_block, prose, results, cwd, rung, timeout, claude_bin, prompt_file, commit_range="",
                 diffstat="", settings_file=None, wrap=None, env=None):
    """§ 2.3 verifier session: {kind: verify, result pass|fail|error, reason, rung, tokens_total, cost_usd, secs,
    text}. Any ending other than one VERIFY line, a timeout or a start failure is `error`."""
    r = {"kind": "verify", "result": "error", "reason": "", "rung": rung, "tokens_total": 0, "cost_usd": 0.0,
         "secs": 0.0, "text": ""}
    try:
        prompt = build_prompt(prompt_file, step_block, prose, results, commit_range, diffstat)
    except OSError as e:
        return dict(r, reason=f"cannot read the verifier prompt: {e}")
    exe = claude_bin or "claude"
    if WINDOWS and not wrap:  # an npm `claude.cmd` shim: CreateProcess needs the resolved path (PATHEXT)
        exe = shutil.which(exe) or exe
    argv = list(wrap or []) + [exe, "-p"] + rung_argv(rung) + [
        "--permission-mode", "dontAsk", "--tools", VERIFIER_TOOLS, "--max-turns", VERIFIER_TURNS,
        "--output-format", "json"]
    if settings_file:
        argv += ["--settings", settings_file]
    e = dict(os.environ if env is None else env)
    e["LOOPSTER_VERIFY"] = "1"
    rc, out, err, secs, timed_out = _spawn(argv, cwd, e, timeout, stdin_text=prompt)
    r["secs"] = secs
    if rc is None:
        return dict(r, reason=err)
    if timed_out:
        return dict(r, reason=f"verifier session timed out after {timeout:g}s")
    ev = _result_event(out)
    text = ev.get("result") if isinstance(ev, dict) else None
    if isinstance(ev, dict):
        r["tokens_total"] = _usage_total(ev.get("usage"))
        r["cost_usd"] = float(ev.get("total_cost_usd") or 0.0)
    if not isinstance(text, str):
        text = out
    r["text"] = text[-PROMPT_CUT:]
    if isinstance(ev, dict) and ev.get("is_error"):
        return dict(r, reason="verifier session error: " + (text.strip().splitlines() or ["?"])[-1][:200])
    if rc != 0:
        return dict(r, reason=f"verifier session exit {rc}: " + ((err or out).strip().splitlines() or ["?"])[-1][:200])
    last = next((x.strip() for x in reversed(text.splitlines()) if x.strip()), "")
    m = VERDICT_RE.match(last)
    if not m:
        return dict(r, reason="verifier gave no VERIFY: PASS / VERIFY: FAIL line")
    if m.group(1) == "PASS":
        return dict(r, result="pass")
    return dict(r, result="fail", reason=m.group(2).strip() or "no reason given")


# ---------------------------------------------------------------------------------------------- one step

def _log(path, step_id, outcome, results, verifier):
    lines = [f"# verify {step_id}: {outcome['result']}" + (f" — {outcome['reason']}" if outcome["reason"] else ""),
             f"# {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}", ""]
    for r in results:
        lines += [f"## `{r['command']}`", f"condition: {r['condition']['type']}"
                  + (f" {r['condition']['value']!r}" if r["condition"].get("value") is not None else ""),
                  f"exit {r['rc']}, {r['secs']}s" + (", timed out" if r["timed_out"] else "")
                  + f", {'passed' if r['passed'] else 'FAILED'}: {r['detail']}",
                  "--- stdout", r["stdout"].rstrip("\n"), "--- stderr", r["stderr"].rstrip("\n"), ""]
    if verifier:
        lines += [f"## verifier session ({verifier['rung']}): {verifier['result']}"
                  + (f" — {verifier['reason']}" if verifier["reason"] else ""),
                  f"{verifier['secs']}s, {verifier['tokens_total']} tokens, USD {verifier['cost_usd']}",
                  verifier["text"].rstrip("\n"), ""]
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:  # Path.write_text(newline=) needs 3.10
        f.write("\n".join(lines) + "\n")


def verify_step(step, mode, repo, loop_dir, workdir=None, timeout=1200.0, total_timeout=None,
                rung="sonnet-medium", skip_re="", claude_bin=None, prompt_file=None, shorthands=None,
                which=shutil.which, bash=None, sandbox=None, leave=(), commit_range="", diffstat="",
                settings_file=None, env=None):
    """Verify STEP (a common.Step) in MODE. SANDBOX = sandbox_wrap() result or None. Returns
    {step, result, reason, checks, results, unchecked, secs, log, verifier}."""
    t0 = time.monotonic()
    out = {"step": step.id, "result": "skipped", "reason": "", "checks": [], "results": [], "unchecked": 0,
           "secs": 0.0, "log": None, "verifier": None}
    if mode not in MODES:
        return dict(out, result="error", reason=f"unknown LOOPSTER_VERIFY mode {mode!r}")
    if mode == "off" or (skip_re and re.search(skip_re, step.line)):
        return out
    workdir = workdir or repo
    clause = clause_of(step)
    checks = extract(clause, repo, shorthands, which) if clause else []
    out["checks"] = checks
    log = Path(loop_dir) / ".state" / "verify" / f"{step.id}.log"
    out["log"] = log.as_posix()

    def finish(result, reason="", verifier=None):
        out.update(result=result, reason=reason, verifier=verifier, secs=round(time.monotonic() - t0, 2))
        _log(log, step.id, out, out["results"], verifier)
        return out

    if not clause:
        return finish("unchecked", "no Verify: clause")
    wrap = []
    if sandbox is not None:
        if not sandbox["ok"]:
            return finish("error", "sandbox unavailable: " + sandbox["reason"])
        for path, text in sandbox["files"].items():
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        wrap = sandbox["wrap"]
    deadline = t0 + (total_timeout or float("inf"))
    for c in checks:
        if c["kind"] != "command":
            continue
        left = deadline - time.monotonic()
        if left <= 0:
            return finish("error", "verification time cap reached")
        r = run_check(c, workdir, min(timeout, left), wrap=wrap, env=env, leave=leave, bash=bash)
        out["results"].append(r)
        if r["error"]:
            return finish("error", f"`{c['command']}`: {r['error']}")
        if not r["passed"]:
            return finish("fail", f"`{c['command']}` → {r['detail']}")
    prose = [c["condition"]["value"] for c in checks if c["kind"] == "prose"]
    prose += [r["prose"] for r in out["results"] if r.get("prose")]
    out["unchecked"] = len(prose)
    if not prose:
        return finish("pass")
    if mode == "commands":
        return finish("unchecked", f"{len(prose)} unchecked")
    left = deadline - time.monotonic()
    v = run_verifier(step.block, prose, out["results"], workdir, rung, min(timeout, left), claude_bin,
                     prompt_file or (HERE.parent / "VERIFY_PROMPT.md").as_posix(), commit_range, diffstat,
                     settings_file, wrap, env)
    out["unchecked"] = 0
    if v["result"] == "pass":
        return finish("pass", verifier=v)
    if v["result"] == "fail":
        return finish("fail", "verifier: " + v["reason"], verifier=v)
    return finish("error", v["reason"], verifier=v)


# ---------------------------------------------------------------------------------------------- runner side (S030)

def tsv(res):
    """One tab-separated line for the bash runner: result, checks, secs, unchecked, wording_changed, reason,
    verifier rung, tokens_total, cost_usd, secs, result (verifier fields empty without a session), others
    (comma-separated ids, S035b)."""
    v = res.get("verifier") or {}
    clean = lambda x: re.sub(r"\s+", " ", "" if x is None else str(x)).strip()  # noqa: E731
    vals = [res.get("result"), len(res.get("checks") or []), res.get("secs") or 0, res.get("unchecked") or 0,
            1 if res.get("wording_changed") else 0, res.get("reason")]
    vals += [v.get(k) for k in ("rung", "tokens_total", "cost_usd", "secs", "result")] if v else [""] * 5
    vals.append(",".join(res.get("others") or []))
    return "\t".join(clean(x) for x in vals)


def others_ticked(start_steps, now_steps, own):
    """S035b: ids of the steps other than OWN that were open (`[ ]`) at the start commit and are ticked or
    deferred (`[x]`/`[~]`) now: ticked during OWN's attempt, never verified."""
    now = {s.id: s.state for s in now_steps}
    return [s.id for s in start_steps if s.id != own and s.state == "open" and now.get(s.id) in ("done", "deferred")]


def reopen(loop_dir, step_id, reason, when, others=(), own=True):
    """§ 2.4 reopen edit, run by the runner (which commits it): untick `- [x] **<id>**` (or a worker-written
    `- [~]`, S035b) in loopster/TASKS.md, add `  - Note from verifier (<date>): …` after the step's indented lines,
    append a `### <id> — FAILED — <when>` entry to loopster/PROGRESS.md. OTHERS (S035b): ids ticked during
    STEP_ID's attempt, unticked in the same edit with `  - Note from verifier (<date>): ticked during <id>'s
    attempt, not verified` and no PROGRESS entry. OWN=False leaves STEP_ID alone. False (nothing written) when
    OWN and the step is not ticked, or when nothing was ticked."""
    loop = Path(loop_dir)
    tasks = loop / "TASKS.md"
    lines = tasks.read_text(encoding="utf-8").splitlines(keepends=True)

    def find(sid):
        return next((i for i, l in enumerate(lines) if l.startswith((f"- [x] **{sid}**", f"- [~] **{sid}**"))), None)

    def untick(idx, note):
        nl = "\r\n" if lines[idx].endswith("\r\n") else "\n"
        lines[idx] = "- [ ]" + lines[idx][5:]
        end = idx + 1
        while end < len(lines) and common.INDENTED_RE.match(lines[end]):
            end += 1
        if end == len(lines) and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += nl
        lines.insert(end, f"  - Note from verifier ({when[:10]}): {note}{nl}")

    reason = re.sub(r"\s+", " ", reason).strip() or "check failed"
    idx = find(step_id) if own else None
    if own and idx is None:
        return False
    if own:
        untick(idx, f"{reason}; output in loopster/.state/verify/{step_id}.log")
    done = [sid for sid in dict.fromkeys(others) if sid != step_id and find(sid) is not None]
    for sid in done:
        untick(find(sid), f"ticked during {step_id}'s attempt, not verified")
    if not own and not done:
        return False
    with open(tasks, "w", encoding="utf-8", newline="") as f:
        f.write("".join(lines))
    if not own:
        return True
    prog = loop / "PROGRESS.md"
    text = prog.read_text(encoding="utf-8") if prog.is_file() else ""
    sep = "" if not text else ("\n" if text.endswith("\n\n") else ("\n\n" if not text.endswith("\n") else "\n"))
    entry = (f"### {step_id} — FAILED — {when}\n- Did: runner verification failed: {reason}\n"
             f"- Handoff: the step's commits stay; fix forward. Output in loopster/.state/verify/{step_id}.log; see the "
             f"Note from verifier under the step in loopster/TASKS.md.\n")
    with open(prog, "a", encoding="utf-8", newline="\n") as f:
        f.write(sep + entry)
    return True


# ---------------------------------------------------------------------------------------------- CLI

def parse_duration(text):
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([smhd]?)\s*", str(text))
    if not m:
        raise ValueError(f"bad duration {text!r}")
    return float(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


def setting(loop_dir, key):
    """Catalogue value (when controls.py knows KEY), else the environment, else the § 2.6 default."""
    try:
        sys.path.insert(0, str(HERE.parent))
        import controls
        eff = controls.effective(str(loop_dir))
        if key in eff:
            return eff[key][0]
    except Exception:  # noqa: BLE001 - the catalogue is optional here
        pass
    return os.environ.get(key, DEFAULTS.get(key, ""))


def _git(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return p.returncode, p.stdout


def main(argv=None):
    ap = argparse.ArgumentParser(prog="verify.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("--step", required=True)
    e.add_argument("--tasks", required=True)
    e.add_argument("--repo")
    e.add_argument("--conf")
    e.add_argument("--json", action="store_true")
    r = sub.add_parser("run")
    r.add_argument("--step", required=True)
    r.add_argument("--loop-dir", required=True)
    r.add_argument("--start-sha")
    r.add_argument("--mode", choices=MODES)
    r.add_argument("--workdir")
    r.add_argument("--rung")
    r.add_argument("--timeout")
    r.add_argument("--total-timeout")
    r.add_argument("--skip-re")
    r.add_argument("--sandbox")
    r.add_argument("--claude")
    r.add_argument("--settings")
    r.add_argument("--leave", action="append", default=[])
    r.add_argument("--json", action="store_true")
    r.add_argument("--tsv", action="store_true", help="one tab-separated line for the bash runner (S030)")
    o = sub.add_parser("reopen")
    o.add_argument("--step", required=True)
    o.add_argument("--loop-dir", required=True)
    o.add_argument("--reason", default="")
    o.add_argument("--when", default="")
    o.add_argument("--others", default="", help="comma-separated ids ticked during the attempt (S035b)")
    o.add_argument("--others-only", action="store_true", help="leave --step itself alone (S035b)")
    a = ap.parse_args(argv)

    if a.cmd == "extract":
        tasks = Path(a.tasks)
        repo = Path(a.repo) if a.repo else tasks.resolve().parent.parent
        conf = Path(a.conf) if a.conf else tasks.resolve().parent / "verify.conf"
        try:
            step = common.find_step(common.parse_tasks(tasks.read_text(encoding="utf-8")), a.step)
        except OSError as err:
            print(f"verify.py: {err}", file=sys.stderr)
            return common.USAGE
        if not step:
            print(f"verify.py: no step {a.step} in {tasks}", file=sys.stderr)
            return common.USAGE
        clause = clause_of(step)
        short = parse_conf(conf.read_text(encoding="utf-8")) if conf.is_file() else {}
        checks = extract(clause, str(repo), short) if clause else []
        text = "\n".join(f"{c['kind']}: {c['command'] or c['source']} [{c['condition']['type']}]" for c in checks)
        common.emit({"step": a.step, "clause": clause, "checks": checks}, a.json, text=text or "(no checks)")
        return common.OK

    if a.cmd == "reopen":
        when = a.when or time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
        try:
            others = [x for x in re.split(r"[,\s]+", a.others) if x]
            ok = reopen(a.loop_dir, a.step, a.reason, when, others=others, own=not a.others_only)
            return common.OK if ok else common.FAILED
        except OSError as err:
            print(f"verify.py: {err}", file=sys.stderr)
            return common.USAGE

    loop_dir = Path(a.loop_dir).resolve()
    repo = loop_dir.parent
    rel = (loop_dir / "TASKS.md").relative_to(repo).as_posix()
    try:
        now_text = (loop_dir / "TASKS.md").read_text(encoding="utf-8")
    except OSError as err:
        print(f"verify.py: {err}", file=sys.stderr)
        return common.USAGE
    now_steps = common.parse_tasks(now_text)
    now = common.find_step(now_steps, a.step)
    step, changed, others = now, False, []
    if a.start_sha:
        rc, start_text = _git(repo, "show", f"{a.start_sha}:{rel}")
        if rc != 0:
            print(f"verify.py: cannot read {rel} at {a.start_sha}", file=sys.stderr)
            return common.USAGE
        start_steps = common.parse_tasks(start_text)
        step = common.find_step(start_steps, a.step)
        changed = wording_changed(step, now)
        others = others_ticked(start_steps, now_steps, a.step)
    if not step:
        print(f"verify.py: no step {a.step}", file=sys.stderr)
        return common.USAGE
    mode = a.mode or setting(loop_dir, "LOOPSTER_VERIFY")
    try:
        timeout = parse_duration(a.timeout or setting(loop_dir, "LOOPSTER_VERIFY_TIMEOUT"))
        total = parse_duration(a.total_timeout) if a.total_timeout else None
    except ValueError as err:
        print(f"verify.py: {err}", file=sys.stderr)
        return common.USAGE
    workdir = Path(a.workdir).resolve() if a.workdir else repo
    sb_mode = a.sandbox or setting(loop_dir, "LOOPSTER_SANDBOX") or "off"
    sb = None
    if sb_mode != "off":
        try:
            import sandbox
            values, controls = sandbox._values(loop_dir)
            sb = sandbox_wrap(sb_mode, loop_dir.as_posix(), workdir.as_posix(), values, repo_root=repo.as_posix(),
                              kit_home=Path(controls.kit_home()).as_posix())
        except Exception as err:  # noqa: BLE001 - fail closed: a bad sandbox value is `error`, never unconfined
            sb = {"ok": False, "reason": str(err), "wrap": [], "files": {}}
    conf = loop_dir / "verify.conf"
    if a.start_sha:  # shorthands from the start commit too (§ 2.1): a worker cannot redefine them (S035)
        crc, conf_text = _git(repo, "show", f"{a.start_sha}:{conf.relative_to(repo).as_posix()}")
        short = parse_conf(conf_text) if crc == 0 else {}
    else:
        short = parse_conf(conf.read_text(encoding="utf-8")) if conf.is_file() else {}
    commit_range, diffstat = "", ""
    if a.start_sha:
        commit_range = f"{a.start_sha}..HEAD"
        # in the work directory: a parallel step's rebased worktree (S004) holds its commits after the main HEAD
        diffstat = _git(workdir, "diff", "--stat", commit_range)[1][-PROMPT_CUT:]
    res = verify_step(step, mode, str(repo), str(loop_dir), workdir=str(workdir), timeout=timeout,
                      total_timeout=total, rung=a.rung or setting(loop_dir, "LOOPSTER_VERIFY_RUNG"),
                      skip_re=a.skip_re if a.skip_re is not None else setting(loop_dir, "LOOPSTER_VERIFY_SKIP_RE"),
                      claude_bin=a.claude or setting(loop_dir, "LOOPSTER_CLAUDE_BIN") or "claude",
                      shorthands=short, sandbox=sb, leave=a.leave, commit_range=commit_range,
                      diffstat=diffstat, settings_file=a.settings)
    res["wording_changed"] = changed
    res["others"] = others
    res["mode"] = mode
    text = f"verify {a.step}: {res['result']}" + (f" — {res['reason']}" if res["reason"] else "")
    if a.tsv:
        common.utf8_stdio()
        print(tsv(res))
    else:
        common.emit(res, a.json, text=text)
    return common.FAILED if res["result"] == "fail" else common.OK


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001 - FEATURES § 0.2: internal error = exit 4
        print(f"verify.py: internal error: {e}", file=sys.stderr)
        sys.exit(common.INTERNAL)
