#!/usr/bin/env python3
"""Step report "How it went" (OWNER-UX § 6f.1): one deterministic report per step, no model call.

Built from (1) the step's metrics records (`loopster/metrics.jsonl`, archived `metrics.jsonl`): attempts, sessions, rungs,
outcomes, times and tokens against the expected values; (2) the step's runner log lines (escalations, Fable
fallback, usage-limit waits and the failed launches during them, environment faults, "still running after",
safety-cap kills, stuck and diagnose steps, deferrals, merge conflicts, runner-verify failures); (3) the activity
streams kept by `activity.py` (thinking time against tool time, tool time by kind, the longest calls, repeated
runs of one command with their pass and fail counts); (4) the step's PROGRESS entries (outcome, decisions, the
`Delays:` / `Issues:` / `Why:` lines), the owner queue and the test commands named in `loopster/RULES.md`.

build() takes the data; report() reads it from a loop directory; render_text() prints it. Command labels are masked
as the Work view masks them (`activity.mask`); reason sentences never carry a command, only fixed words.
"""
import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import activity  # noqa: E402

KINDS = ("tests", "builds", "waits", "reads", "edits", "network", "other")
KIND_WORDS = {"tests": "test runs", "builds": "builds and installs", "waits": "waits and sleeps",
              "reads": "reads and searches", "edits": "edits", "network": "network calls", "other": "other commands"}
_PRI = ("tests", "builds", "waits", "network", "edits", "other", "reads")
EARLY, LATE = 0.75, 1.25                    # on time = within 25 % of the expected time
FAILED_LAUNCH_SECS = 60                     # a limit record this short with no tokens is a launch that failed
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# a record's `end` (kit 4.5, metrics.end_of: why the attempt ended) -> the outcome names used below
END_OUTCOME = {"ticked": "done", "no-progress": "no_progress", "fable-limit": "limit_fable", "env-fault": "env_fault",
               "safety-cap": "killed", "owner-kill": "owner_kill", "merge-conflict": "merge_conflict",
               "verify-failed": "verify_failed", "fallback-failed": "fallback_failed", "stuck": "handoff"}


def _outcome(r):
    """The record's end (preferred, it tells a handoff, an INCOMPLETE and a FAILED entry apart) or its outcome."""
    end = str(r.get("end") or "")
    if end:
        return END_OUTCOME.get(end, end.replace("-", "_"))
    return str(r.get("outcome") or "?")


WORK_ENDS = {"handoff": "handed off", "no_progress": "made no progress (no step ticked, no commit)",
             "fallback_failed": "did not finish on the fallback model", "failed": "failed",
             "incomplete": "handed off", "blocked": "reported itself blocked"}

_TEST_RE = re.compile(r"(?:^|[\s/])(?:pytest|py\.test|selftest\.(?:sh|ps1)|run\.ps1)\b|\bunittest\b|\bnode\s+--test\b|"
                      r"\b(?:npm|yarn|pnpm)\s+(?:run\s+)?test\b|\b(?:go|cargo)\s+test\b|"
                      r"\b(?:jest|vitest|mocha|bats|phpunit|rspec|tox|ctest)\b|\bplaywright\s+test\b|"
                      r"\bmake\s+(?:check|test)\b|\btests?/run\.py\b")
_WRAPPERS = {"timeout", "nice", "env", "time", "stdbuf", "xvfb-run", "sudo", "nohup", "command", "exec"}
_NEUTRAL = {"cd", "echo", "printf", "true", "false", "date", "set", "export", "pushd", "popd", ":", "source", "."}
_READS = {"cat", "sed", "grep", "rg", "egrep", "fgrep", "find", "ls", "head", "tail", "wc", "less", "more", "awk", "jq",
          "sort", "uniq", "cut", "tree", "stat", "file", "du", "diff", "cmp", "realpath", "readlink", "basename",
          "dirname", "nl", "tr", "column", "zcat", "zgrep", "xxd", "od", "which", "type", "pwd", "tac"}
_GIT_READS = {"log", "show", "diff", "status", "blame", "grep", "ls-files", "rev-parse", "branch", "describe",
              "shortlog", "cat-file", "rev-list"}
_EDITS = {"patch", "mv", "cp", "rm", "mkdir", "touch", "chmod", "ln", "rmdir", "truncate"}
_NETWORK = {"curl", "wget", "gh", "ssh", "scp", "rsync", "nc", "ping", "dig", "nslookup", "http", "https"}
_BUILDS = {"make", "tsc", "gradle", "mvn", "cmake", "setup.sh", "setup.ps1", "install.sh", "make_bundle.sh",
           "install.ps1"}
_TOOL_KINDS = {"Read": "reads", "Grep": "reads", "Glob": "reads", "LS": "reads", "Write": "edits", "Edit": "edits",
               "MultiEdit": "edits", "NotebookEdit": "edits", "WebFetch": "network", "WebSearch": "network"}


# ---------------------------------------------------------------------------------------------- small helpers
def fmt_min(secs):
    m = int(round((secs or 0) / 60.0))
    if m < 1:
        return "under 1 min"
    if m < 120:
        return "%d min" % m
    return "%d h" % (m // 60) + (" %d min" % (m % 60) if m % 60 else "")


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _launches(n):
    return "%d failed launch%s" % (n, "" if n == 1 else "es")


def _int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _rung_parts(rung):
    parts = str(rung or "").split("-", 1)
    return parts[0], (parts[1] if len(parts) > 1 else "")


def verdict(actual, expected):
    """{kind: early|on_time|late|unknown, text, actual_secs, expected_secs, ratio}: on time within 25 %."""
    actual = int(round(actual or 0))
    if not expected or expected <= 0:
        return {"kind": "unknown", "text": "no estimate", "actual_secs": actual, "expected_secs": None, "ratio": None}
    ratio = actual / float(expected)
    if ratio < EARLY:
        kind, text = "early", "early"
    elif ratio <= LATE:
        kind, text = "on_time", "on time"
    else:
        kind, text = "late", "late ×%.1f" % ratio
    return {"kind": kind, "text": text, "actual_secs": actual, "expected_secs": int(expected),
            "ratio": round(ratio, 2)}


# ---------------------------------------------------------------------------------------------- commands
def test_prefixes(rules_text):
    """The test commands named in RULES.md (backticked commands on lines that mention tests): their script or tool
    part, matched as a substring of a command."""
    keys = []
    for line in (rules_text or "").splitlines():
        if not re.search(r"(?i)\btests?\b|selftest|test suite", line):
            continue
        for cmd in re.findall(r"`([^`\n]{3,200})`", line):
            toks = _clean(cmd.split())
            if not toks or not re.match(r"^[\w./-]+$", toks[0]):
                continue
            key = ""
            if os.path.basename(toks[0]) in ("bash", "sh", "python3", "python", "pwsh", "node", "ruby", "perl"):
                rest = [t for t in toks[1:] if not t.startswith("-")]
                if os.path.basename(toks[0]) == "node" and "--test" in toks:
                    key = "node --test"
                elif rest and ("/" in rest[0] or "." in rest[0]):
                    key = rest[0]
            elif "/" in toks[0] or toks[0].endswith((".sh", ".ps1", ".py")):
                key = toks[0]
            key = key[2:] if key.startswith("./") else key
            if key and key not in keys and "test" in key.lower():
                keys.append(key)
    return keys


def _clean(toks):
    """TOKS without leading environment assignments, wrappers (timeout 60, nice …) and redirections."""
    i = 0
    toks = [t.lstrip("(").rstrip(")") for t in toks]
    while i < len(toks):
        t = toks[i]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t):
            i += 1
        elif t in _WRAPPERS:
            i += 1
            while i < len(toks) and (toks[i].startswith("-") or re.match(r"^[0-9.]+[smhd]?$", toks[i])):
                i += 1
        else:
            break
    return [t for t in toks[i:] if t and not re.match(r"^\d?>&\d$|^\d?>/dev/null$|^&>/dev/null$", t)]


def _seg_kind(toks, tests):
    if not toks:
        return None
    w0 = os.path.basename(toks[0])
    line = " ".join(toks)
    second = toks[1] if len(toks) > 1 else ""
    if w0 in _NEUTRAL:
        return None
    if _TEST_RE.search(line) or any(k in line for k in tests or ()):
        return "tests"
    if (w0 in _BUILDS or (w0 in ("npm", "yarn", "pnpm") and second in ("ci", "install", "i", "add", "build", "run"))
            or (w0 in ("go", "cargo", "docker") and second == "build") or re.search(r"\bpip3? install\b", line)
            or (w0 in ("apt", "apt-get", "brew") and second == "install")):
        return "builds"
    if w0 in ("sleep", "waitpid.sh", "wait"):
        return "waits"
    if w0 in _NETWORK or (w0 == "git" and second in ("push", "pull", "fetch", "clone", "ls-remote")):
        return "network"
    if ((w0 == "sed" and any(t.startswith("-i") for t in toks[1:])) or
            (w0 == "perl" and any(re.match(r"^-\w*i", t) for t in toks[1:])) or w0 in _EDITS or
            (w0 == "git" and second in ("apply", "mv", "rm"))):
        return "edits"
    if w0 in _READS or (w0 == "git" and second in _GIT_READS):
        return "reads"
    return "other"


def classify(cmd, tests=(), jobs=None):
    """(kind, key) of a shell command: its kind by priority over its parts (tests > builds > waits > network >
    edits > other > reads) and the key of the part that decided it (the command without wrappers, pipes into
    filters and redirections). `loopster/detach.sh <name> <cmd>` counts as <cmd>; `loopster/waitpid.sh <name>` as the job
    started under <name> (JOBS remembers them)."""
    best, key = None, ""
    for seg in re.split(r"\s*(?:&&|\|\||;|\||\n)\s*", cmd or ""):
        toks = _clean(seg.split())
        if not toks:
            continue
        w0 = os.path.basename(toks[0])
        if w0 == "detach.sh" and len(toks) > 2:
            kind, k = classify(" ".join(toks[2:]), tests)
            if jobs is not None:
                jobs[toks[1]] = (kind, k)
        elif w0 == "waitpid.sh" and len(toks) > 1 and jobs is not None and toks[1] in jobs:
            kind, k = jobs[toks[1]]
        else:
            kind, k = _seg_kind(toks, tests), " ".join(toks)
        if kind and (best is None or _PRI.index(kind) < _PRI.index(best)):
            best, key = kind, k
    return best or "other", key or (cmd or "").strip()


def command_kind(cmd, tests=(), jobs=None):
    return classify(cmd, tests, jobs)[0]


def label_of(key, kind):
    """Fixed words for a command (never the command itself): reason sentences use these."""
    k = key or ""
    if re.search(r"selftest\.(sh|ps1)", k):
        name = "the PowerShell self-test" if k.endswith("ps1") or ".ps1 " in k else "the self-test"
        if re.search(r"(?i)(^|\s)-(-changed|changed)\b", k):
            return name + ", changed sections"
        if re.search(r"(?i)(^|\s)-(-only|only)\b", k):
            return name + ", chosen sections"
        return name.replace("the ", "the full ", 1)
    if re.search(r"tests?/run\.py", k):
        return "the Python unit tests" + (" (all)" if "--all" in k else "")
    for rx, words in ((r"\bunittest\b", "the Python unit tests"), (r"pytest", "the pytest suite"),
                      (r"node\s+--test", "the Node tests"), (r"run\.ps1", "the PowerShell tests"),
                      (r"\b(npm|yarn|pnpm)\b", "the npm tests"), (r"\bgo\s+test", "the Go tests"),
                      (r"\bcargo\s+test", "the Cargo tests"), (r"playwright|check\.js", "the browser check")):
        if re.search(rx, k):
            return words
    return {"tests": "a test command", "builds": "a build or install", "waits": "a wait", "network": "a network call",
            "edits": "an edit command", "reads": "a read command"}.get(kind, "one command")


_COUNT_RES = (
    ("unittest", re.compile(r"^Ran (\d+) tests? in")),
    ("node", re.compile(r"^[#ℹ]\s*(pass|fail) (\d+)\s*$")),
    ("pytest", re.compile(r"(\d+) (failed|passed|errors?)\b")),
    ("selftest", re.compile(r"selftest: (?:ALL PASS|(\d+) FAILED)")),
)


def parse_counts(text):
    """(passed, failed) from a test summary line in TEXT (unittest, node --test, pytest, the self-test); None where
    the output does not say. The last summary in the text wins."""
    passed = failed = None
    lines = (text or "").splitlines()
    ran = None
    for i, ln in enumerate(lines):
        s = ln.strip()
        m = _COUNT_RES[0][1].match(s)
        if m:
            ran = int(m.group(1))
            rest = next((x.strip() for x in lines[i + 1:i + 4] if x.strip()), "")
            if rest.startswith("OK"):
                passed, failed = ran, 0
            elif rest.startswith("FAILED"):
                bad = sum(int(n) for n in re.findall(r"(?:failures|errors)=(\d+)", rest))
                passed, failed = ran - bad, bad
            continue
        m = _COUNT_RES[1][1].match(s)
        if m:
            if m.group(1) == "pass":
                passed = int(m.group(2))
            else:
                failed = int(m.group(2))
            continue
        if re.search(r"\b\d+ (?:passed|failed)\b", s) and (" in " in s or "=" in s):
            got = {}
            for n, w in _COUNT_RES[2][1].findall(s):
                w = "failed" if w.startswith("error") else w
                got[w] = got.get(w, 0) + int(n)
            passed, failed = got.get("passed", 0), got.get("failed", 0)
            continue
        m = _COUNT_RES[3][1].search(s)
        if m:
            passed, failed = None, (int(m.group(1)) if m.group(1) else 0)
    return passed, failed


# ---------------------------------------------------------------------------------------------- streams
def _segments(evs):
    cur = []
    for e in evs:
        if e.get("kind") == "segment":
            if cur:
                yield cur
            cur = []
        else:
            cur.append(e)
    if cur:
        yield cur


def _union(spans):
    total, end = 0.0, None
    for a, b in sorted(spans):
        if end is None or a > end:
            total += b - a
            end = b
        elif b > end:
            total += b - end
            end = b
    return total


def profile(evs_list, tests=(), attempts=None):
    """Where the time went in the normalised event lists EVS_LIST (one per attempt): thinking (time between tool
    calls) against tool time by kind, every call (kind, key, masked command, seconds, status, counts) and the
    repeated runs of one command."""
    tools = dict((k, 0.0) for k in KINDS)
    thinking = span = 0.0
    calls, jobs = [], {}
    for n, evs in enumerate(evs_list):
        att = attempts[n] if attempts else n + 1
        for seg in _segments(evs):
            ts = [e["t"] for e in seg if _num(e.get("t")) is not None]
            if not ts:
                continue
            t0, t1 = min(ts), max(ts)
            busy = []
            for s in activity.call_spans(seg):
                if s["sub"] or _num(s["t0"]) is None:
                    continue
                if s["tool"] == "Bash":
                    kind, key = classify(s["target"], tests, jobs)
                    cmd = s["target"]
                else:
                    kind, key = _TOOL_KINDS.get(s["tool"], "other"), ""
                    cmd = "%s(%s)" % (s["tool"], s["target"]) if s["target"] else s["tool"]
                secs = s["secs"] if s["secs"] is not None else max(0.0, t1 - s["t0"])
                tools[kind] += secs
                busy.append((s["t0"], s["t0"] + secs))
                waitjob = (s["tool"] == "Bash" and re.search(r"(^|[\s/])waitpid\.sh\s", cmd or "") is not None
                           and kind != "waits")
                calls.append({"attempt": att, "tool": s["tool"], "kind": kind, "key": key,
                              "command": activity.mask(cmd)[:300], "secs": secs, "status": s["status"] or "",
                              "counts": parse_counts(s["text"]) if kind in ("tests", "builds") else (None, None),
                              "waitjob": waitjob, "finished": s["secs"] is not None})
            busy_secs = _union(busy)
            span += t1 - t0
            thinking += max(0.0, (t1 - t0) - busy_secs)
    return {"thinking": int(round(thinking)), "span": int(round(span)),
            "tools": dict((k, int(round(v))) for k, v in tools.items()), "calls": calls,
            "repeats": _repeats(calls)}


def _repeats(calls):
    groups, order = {}, []
    for c in calls:
        if c["tool"] != "Bash" or c["kind"] in ("reads", "edits", "waits"):
            continue
        g = groups.get(c["key"])
        if g is None:
            g = groups[c["key"]] = {"key": c["key"], "command": c["command"], "kind": c["kind"], "runs": [],
                                    "secs": 0.0}
            order.append(c["key"])
        g["secs"] += c["secs"]
        if c["waitjob"] and g["runs"]:
            if c["status"] != "exit 124":       # waitpid 124 = still running: the run has no result yet
                g["runs"][-1].update(status=c["status"], counts=c["counts"])
            continue
        if c["waitjob"]:
            continue
        g["runs"].append({"status": c["status"], "counts": c["counts"], "secs": c["secs"]})
    out = []
    for k in order:
        g = groups[k]
        if len(g["runs"]) < 2 or g["secs"] < 30:
            continue
        failed = [r for r in g["runs"] if r["status"] not in ("ok", "") or (r["counts"][1] or 0) > 0]
        first = g["runs"][0]["counts"][1]
        out.append({"key": g["key"], "command": g["command"], "label": label_of(g["key"], g["kind"]),
                    "kind": g["kind"], "runs": len(g["runs"]), "failed_runs": len(failed),
                    "first_failures": first, "secs": int(round(g["secs"])),
                    "results": [list(r["counts"]) for r in g["runs"]]})
    out.sort(key=lambda r: -r["secs"])
    return out


# ---------------------------------------------------------------------------------------------- log
_LOG_RE = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) UTC\] (.*)$")
_ITER_RE = re.compile(r"^--- iteration (\d+) \[([^\]]+)\]: step (\S+) .*? on (\S+), attempt (\d+) ---")
_ID_RE = re.compile(r"(?<![0-9A-Za-z_/.-])([A-Z][0-9][0-9a-z]*)(?![0-9A-Za-z])")
_LOG_KINDS = (
    ("limit_wait", re.compile(r"^account usage limit reached; waiting")),
    ("fable_fallback", re.compile(r"^Fable usage limit reached")),
    ("fable_fallback_failed", re.compile(r"^limit fallback:")),
    ("safety_cap", re.compile(r"^iteration \d+ hit the .* limit \(safety cap")),
    ("watchdog_kill", re.compile(r"^iteration \d+: worker killed by the attempt watchdog")),
    ("exit", re.compile(r"^iteration \d+: claude exited with status")),
    ("overrun", re.compile(r"still running after")),
    ("escalation", re.compile(r"next attempt escalates to")),
    ("env_fault", re.compile(r"^environment fault|^same fault:")),
    ("stuck", re.compile(r"^step \S+ stuck")),
    ("deferred", re.compile(r"^deferred:|^deferral of")),
    ("merge_conflict", re.compile(r"^merge conflict:")),
    ("verify_failed", re.compile(r"^verify failed:")),
    ("verify_passed", re.compile(r"^verify passed:")),
    ("continue", re.compile(r"^continue:")),
    ("done", re.compile(r"^step done:")),
    ("interrupted", re.compile(r"^interrupted attempt of|^resuming step|interrupted \d+ times")),
    ("owner_kill", re.compile(r"^owner kill|^attempt watchdog: owner")),
    ("no_progress", re.compile(r"^no progress this iteration")),
)


def _epoch_utc(s):
    try:
        return int(datetime.datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=datetime.timezone.utc).timestamp())
    except ValueError:
        return None


def owned_log(lines):
    """[(owner, time text, kind, message)] of the runner log LINES that log_events() can use; owner = (program,
    step) the line belongs to (the step it names first, or the step of its `iteration N`), the same for every
    reader, so reports() works it out once for many steps."""
    iters, cur, stuck_owner, out = {}, (None, None), None, []
    for raw in lines or ():
        m = _LOG_RE.match(raw.rstrip("\n"))
        if not m:
            continue
        msg = m.group(2)
        h = _ITER_RE.match(msg)
        if h:
            iters[h.group(1)] = cur = (h.group(2), h.group(3))
            continue
        kind = next((k for k, rx in _LOG_KINDS if rx.search(msg)), None)
        if kind is None:
            continue
        mi = re.match(r"^iteration (\d+)\b", msg)
        if mi:
            owner = iters.get(mi.group(1), (None, None))
        elif kind == "deferred":
            owner = stuck_owner or (None, None)
        elif kind == "no_progress":
            owner = cur
        else:
            ids = _ID_RE.findall(msg)
            pm = re.search(r"\[([a-z0-9][a-z0-9-]*)\]", msg)
            owner = ((pm.group(1) if pm else cur[0]), ids[0]) if ids else (None, None)
        if kind == "stuck":
            stuck_owner = owner
        out.append((owner, m.group(1), kind, msg))
    return out


def log_events(lines, program, step, rows=None):
    """[{t, kind, text, n}] of the runner log LINES that belong to PROGRAM's STEP: lines naming it first, and the
    `iteration N …` lines of its iterations. Runs of one kind are folded into one event with a count n. ROWS:
    owned_log() rows already read (any owner)."""
    out = []
    for owner, ts, kind, msg in (owned_log(lines) if rows is None else rows):
        if owner != (program, step):
            continue
        t = _epoch_utc(ts)
        text = activity.mask(re.sub(r" · worker=\S+$", "", msg))[:400]
        if out and out[-1]["kind"] == kind and kind in ("limit_wait", "env_fault", "overrun", "exit"):
            out[-1]["n"] += 1
            out[-1]["t_last"] = t
            continue
        out.append({"t": t, "kind": kind, "text": text, "n": 1, "t_last": t})
    return out


# ---------------------------------------------------------------------------------------------- PROGRESS
_HEAD_RE = re.compile(r"^### (\S+) — ([A-Z_]+) — (.*)$")


def progress_entries(text, step):
    """[{status, when, lines: {key: [values]}, raw}] of STEP's entries in PROGRESS TEXT, oldest first."""
    out, cur = [], None
    for ln in (text or "").splitlines():
        h = _HEAD_RE.match(ln.strip())
        if h or ln.startswith("## ") or ln.startswith("# "):
            cur = None
            if h and h.group(1) == step:
                cur = {"status": h.group(2), "when": h.group(3).strip(), "lines": {}}
                out.append(cur)
            continue
        if cur is None:
            continue
        m = re.match(r"^- ([A-Z][A-Za-z -]{0,40}?(?: \([^)]*\))?):\s*(.*)$", ln.strip())
        if m:
            cur["lines"].setdefault(m.group(1), []).append(m.group(2).strip())
    return out


def _entry_lines(entries, *keys):
    return [v for e in entries for k in keys for v in e["lines"].get(k, [])]


# ---------------------------------------------------------------------------------------------- build
def _sessions(records):
    """(work sessions, failed launches) of the step's records, in start order."""
    recs = sorted((r for r in records if isinstance(r, dict)), key=lambda r: (_int(r.get("started")),
                                                                             _int(r.get("attempt"), 1)))
    work, launches = [], []
    for r in recs:
        tokens = _int(r.get("tokens_total"))
        secs = _int(r.get("secs"))
        s = {"attempt": _int(r.get("attempt"), 1), "rung": str(r.get("rung") or ""),
             "outcome": _outcome(r), "escalate_to": str(r.get("escalate_to") or ""), "started": _int(r.get("started")), "secs": secs,
             "tokens": tokens, "turns": r.get("turns") or r.get("num_turns"), "orient_secs": r.get("orient_secs"),
             "est_secs": r.get("est_secs"), "est_tokens": r.get("est_tokens"), "env_kind": r.get("env_kind") or ""}
        if s["outcome"] == "limit" and tokens == 0 and secs <= FAILED_LAUNCH_SECS:
            launches.append(s)
        else:
            work.append(s)
    return work, launches


def _waits(work, launches):
    out = []
    used = set()
    for i, s in enumerate(work):
        if s["outcome"] not in ("limit", "env_fault", "waiting") or i + 1 >= len(work):
            continue
        a, b = s["started"] + s["secs"], work[i + 1]["started"]
        if b <= a:
            continue
        n = [j for j, x in enumerate(launches) if a <= x["started"] < b]
        used.update(n)
        out.append({"kind": s["outcome"], "secs": b - a, "launches": len(n), "from": a, "until": b,
                    "after_attempt": s["attempt"]})
    left = [x for j, x in enumerate(launches) if j not in used]
    if left:   # launches with no work session before them: the limit was there at the first launch
        a = left[0]["started"]
        nxt = next((w["started"] for w in work if w["started"] > a), left[-1]["started"] + left[-1]["secs"])
        out.append({"kind": "limit", "secs": max(0, nxt - a), "launches": len(left), "from": a, "until": nxt,
                    "after_attempt": None})
    return out


def _changed(prev, cur):
    if prev == cur:
        return "same rung %s" % cur
    pm, pe = _rung_parts(prev)
    cm, ce = _rung_parts(cur)
    if pm != cm:
        return "%s → %s (another model: %s)" % (prev, cur, cm)
    up = EFFORTS.index(ce) > EFFORTS.index(pe) if ce in EFFORTS and pe in EFFORTS else True
    return "%s → %s (%s effort, same model)" % (prev, cur, "more" if up else "less")


def build(step, program, records, log_lines=(), streams=None, progress_text="", owner_queue_text="",
          rules_text="", secrets=(), summaries=None, log_rows=None):
    """The "How it went" report of PROGRAM's STEP (a dict, JSON-ready). STREAMS: {attempt: [raw stream lines]}."""
    records = [r for r in records or () if r.get("step", step) == step and r.get("program", program) == program]
    work, launches = _sessions(records)
    tests = test_prefixes(rules_text)
    events = log_events(log_lines, program, step, rows=log_rows)
    entries = progress_entries(progress_text, step)
    est = next((_num(s["est_secs"]) for s in reversed(work) if _num(s["est_secs"])), None)
    est_tok = next((_num(s["est_tokens"]) for s in reversed(work) if _num(s["est_tokens"])), None)
    actual = sum(s["secs"] for s in work)
    v = verdict(actual, est)
    v.update(tokens=sum(s["tokens"] for s in work), expected_tokens=int(est_tok) if est_tok else None)
    waits = _waits(work, launches)

    # attempts, with why each extra one happened and what changed
    attempts, by_n = [], {}
    for s in work:
        a = by_n.get(s["attempt"])
        if a is None:
            a = by_n[s["attempt"]] = {"attempt": s["attempt"], "rung": s["rung"], "sessions": [], "secs": 0,
                                      "tokens": 0, "why": "", "changed": "", "stream": False}
            attempts.append(a)
        a["sessions"].append({k: s[k] for k in ("outcome", "started", "secs", "tokens", "turns")})
        a["secs"] += s["secs"]
        a["tokens"] += s["tokens"]
        a["outcome"] = s["outcome"]
        a["escalate_to"] = s["escalate_to"]   # the runner's escalation target after this attempt ("" = none)

    # PROGRESS handoff reasons and runner-verify reasons, matched to sessions in order
    hand = [e for e in entries if e["status"] in ("INCOMPLETE", "FAILED")]
    verify_txt = [re.sub(r"^verify failed: \S+ — ", "", e["text"]).split("; reopened")[0]
                  for e in events if e["kind"] == "verify_failed"]
    reasons, hand_i, ver_i, ends = [], 0, 0, {}
    cont = {"n": 0, "turns": [], "secs": 0}
    for i, s in enumerate(work):
        o, m, at = s["outcome"], fmt_min(s["secs"]), "attempt %d (%s)" % (s["attempt"], s["rung"])
        if o == "done" or o == "waiting":
            continue
        if o == "continue":
            cont["n"] += 1
            if s["turns"]:
                cont["turns"].append(str(s["turns"]))
            nxt = work[i + 1] if i + 1 < len(work) else None
            cont["secs"] += _int(nxt and nxt.get("orient_secs"))
            continue
        if o in WORK_ENDS:
            why = ""
            if o in ("handoff", "failed", "incomplete", "fallback_failed") and hand_i < len(hand):
                e = hand[hand_i]
                hand_i += 1
                why = (e["lines"].get("Why") or [""])[0]
            cause = "no_progress" if o == "no_progress" else "handoff"
            text = "%s on %s, which %s" % (m, at, WORK_ENDS[o]) + (": " + why if why else "")
            ends[s["attempt"]] = "attempt %d %s" % (s["attempt"], WORK_ENDS[o]) + (": " + why if why else "")
        elif o == "killed":
            cause, text = "safety_cap", "%s on %s, stopped by the safety cap (session killed)" % (m, at)
            ends[s["attempt"]] = "attempt %d was stopped by the safety cap after %s" % (s["attempt"], m)
        elif o == "verify_failed":
            why = verify_txt[ver_i] if ver_i < len(verify_txt) else "its Verify commands failed"
            ver_i += 1
            cause, text = "verify", "%s on %s, whose work failed the runner's check: %s" % (m, at, why)
            ends[s["attempt"]] = "attempt %d's work failed the runner's check: %s" % (s["attempt"], why)
        elif o == "limit":
            w = next((x for x in waits if x["from"] == s["started"] + s["secs"]), None)
            tail = ("%s during the wait, not counted as work" % _launches(w["launches"]) if w and w["launches"]
                    else "the wait is not counted as work")
            cause, text = "limit", "%s cut short by the usage limit; %s" % (m, tail)
        elif o == "limit_fable":
            nxt = work[i + 1]["rung"] if i + 1 < len(work) else "Claude"
            cause, text = "fable_limit", "%s on Fable until its usage limit; the step went on on %s" % (m, nxt)
        elif o == "env_fault":
            cause = "env_fault"
            text = "%s on %s until an environment fault stopped it%s" % (
                m, at, " (%s)" % s["env_kind"] if s["env_kind"] else "")
            ends[s["attempt"]] = "attempt %d stopped on an environment fault" % s["attempt"]
        elif o == "owner_kill":
            cause, text = "owner_kill", "%s on %s, stopped by the owner" % (m, at)
            ends[s["attempt"]] = "the owner stopped attempt %d" % s["attempt"]
        elif o == "interrupted":
            cause, text = "interrupted", "%s on %s, interrupted (the runner or the machine stopped)" % (m, at)
            ends[s["attempt"]] = "attempt %d was interrupted" % s["attempt"]
        else:
            cause, text = o, "%s on %s, which ended: %s" % (m, at, o.replace("_", " "))
            ends[s["attempt"]] = "attempt %d ended: %s" % (s["attempt"], o.replace("_", " "))
        reasons.append({"cause": cause, "secs": s["secs"], "text": text, "attempt": s["attempt"]})
    if cont["n"]:
        text = "%d fresh session%s after the turn budget%s" % (
            cont["n"], "" if cont["n"] == 1 else "s", " (%s turns)" % ", ".join(cont["turns"]) if cont["turns"] else "")
        if cont["secs"]:
            text = "%s re-reading in %s" % (fmt_min(cont["secs"]), text)
        reasons.append({"cause": "continue", "secs": cont["secs"], "text": text, "attempt": None})
    for ev in events:
        if ev["kind"] == "merge_conflict" and not any(r["cause"] == "merge_conflict" for r in reasons):
            reasons.append({"cause": "merge_conflict", "secs": 0, "attempt": None,
                            "text": "the parallel merge conflicted; the step was run again alone"})
    for i, a in enumerate(attempts[1:], 1):
        prev = attempts[i - 1]
        a["why"] = ends.get(prev["attempt"], "attempt %d ended: %s" % (prev["attempt"], prev.get("outcome", "?")))
        a["changed"] = _changed(prev["rung"], a["rung"])

    worker = {"delays": _entry_lines(entries, "Delays"), "issues": _entry_lines(entries, "Issues"),
              "why": _entry_lines(entries, "Why")}
    for d in worker["delays"]:
        mm = re.match(r"^(\d+)\s*min\b", d)
        reasons.append({"cause": "reported", "secs": int(mm.group(1)) * 60 if mm else 0, "text": d,
                        "attempt": None})

    # streams: where the time went
    notes, time, longest, repeats = [], None, [], []
    streams = streams or {}
    kept = sorted(n for n, lines in streams.items() if lines)
    if kept:
        evs = [activity.normalise(streams[n], secrets) for n in kept]
        prof = profile(evs, tests, attempts=kept)
        for a in attempts:
            a["stream"] = a["attempt"] in kept
        time = {"thinking": prof["thinking"], "span": prof["span"], "tools": prof["tools"],
                "calls": len(prof["calls"])}
        longest = [{k: (int(round(c[k])) if k == "secs" else c[k]) for k in ("attempt", "tool", "kind", "command",
                                                                            "secs", "status")}
                   for c in sorted(prof["calls"], key=lambda c: -c["secs"])[:5]]
        repeats = prof["repeats"]
        if v["kind"] == "late":
            explained = dict((k, 0) for k in KINDS)
            for rep in repeats:
                if rep["secs"] < 60:
                    continue
                explained[rep["kind"]] += rep["secs"]
                if rep["failed_runs"]:
                    tail = ("%d failures on the first" % rep["first_failures"] if rep["first_failures"]
                            else "%d of them failed" % rep["failed_runs"])
                    text = "%s running %s: %d runs, %s" % (fmt_min(rep["secs"]), rep["label"], rep["runs"], tail)
                else:
                    text = "%s running %s: %d runs" % (fmt_min(rep["secs"]), rep["label"], rep["runs"])
                reasons.append({"cause": rep["kind"], "secs": rep["secs"], "text": text, "attempt": None})
            floor = max(120, 0.1 * actual)
            for k in ("tests", "builds", "waits", "network"):
                rest = prof["tools"][k] - explained[k]
                n = sum(1 for c in prof["calls"] if c["kind"] == k)
                if rest >= floor:
                    reasons.append({"cause": k, "secs": rest, "attempt": None,
                                    "text": "%s on %s (%d call%s)" % (fmt_min(rest), KIND_WORDS[k], n,
                                                                      "" if n == 1 else "s")})
        for a in attempts:
            if not a["stream"]:
                notes.append("No activity stream for attempt %d: its time comes from the metrics, the runner log "
                             "and PROGRESS." % a["attempt"])
    else:
        notes.append("No activity stream kept for this step (attempts before kit 4.5, or removed after "
                     "LOOPSTER_ACTIVITY_KEEP_DAYS): this report uses the metrics, the runner log and PROGRESS.")
        if summaries:
            notes.append("The archive keeps a summary of %d attempt%s (tool counts, files, errors) but not the "
                         "stream." % (len(summaries), "" if len(summaries) == 1 else "s"))
    if not work:
        notes.append("No metrics record for this step yet.")
    if v["kind"] == "late" and not any(r["secs"] for r in reasons):
        reasons.append({"cause": "unexplained", "secs": max(0, actual - int(est or 0)), "attempt": None,
                        "text": "%s over the expected time; %s" % (
                            fmt_min(actual - (est or 0)),
                            "no single cause shows in the activity stream" if kept
                            else "no activity stream was kept to show where")})
    reasons.sort(key=lambda r: -r["secs"])
    for r in reasons:
        r["secs"] = int(round(r["secs"]))

    # good to know
    good = []
    for d in _entry_lines(entries, "Decision (Claude-chosen)", "Decision"):
        good.append({"kind": "decision", "text": d})
    step_rx = re.compile(r"(?<![0-9A-Za-z_-])%s %s(?![0-9A-Za-z])" % (re.escape(program), re.escape(step)))
    for ln in (owner_queue_text or "").splitlines():
        if ln.lstrip().startswith("- ") and step_rx.search(ln):
            good.append({"kind": "owner_queue", "text": activity.mask(ln.strip()[2:])})
    for d in _entry_lines(entries, "Skipped"):
        good.append({"kind": "skipped", "text": d})
    for d in _entry_lines(entries, "Verified", "Tests"):
        for clause in re.split(r";\s+|\.\s+", d):
            if re.search(r"(?i)\bskipped\b", clause) and not re.search(r"(?i)\d+\s+skipped|skipped=\d", clause):
                good.append({"kind": "skipped", "text": clause.strip().rstrip(".")})
    for d in _entry_lines(entries, "Full-test leftovers"):
        good.append({"kind": "leftovers", "text": d})
    for d in worker["issues"]:
        good.append({"kind": "issue", "text": d})
    for ev in events:
        if ev["kind"] in ("deferred", "stuck", "fable_fallback", "fable_fallback_failed"):
            good.append({"kind": ev["kind"], "text": ev["text"]})
    good = [g for i, g in enumerate(good) if g not in good[:i]]

    return {"step": step, "program": program, "verdict": v, "top": reasons[0]["text"] if reasons else "",
            "reasons": reasons, "attempts": attempts, "waits": waits,
            "not_counted_secs": sum(w["secs"] for w in waits), "time": time, "longest": longest,
            "repeats": repeats, "events": events, "good_to_know": good, "worker": worker, "notes": notes,
            "sources": {"records": len(records), "failed_launches": len(launches), "log_events": len(events),
                        "streams": len(kept), "progress_entries": len(entries),
                        "summaries": len(summaries or ())}}


# ---------------------------------------------------------------------------------------------- reading a loop
def _read(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _jsonl(path):
    out = []
    for ln in _read(path).splitlines():
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        if isinstance(o, dict):
            out.append(o)
    return out


def active_program(loop_dir):
    first = _read(Path(loop_dir) / "TASKS.md").split("\n", 1)[0].strip()
    m = re.match(r"^<!-- program: ([a-z0-9][a-z0-9-]*) -->$", first)
    return m.group(1) if m else ""


def archive_dir(loop_dir, program):
    d = Path(loop_dir) / "archive"
    hits = sorted(p for p in d.iterdir() if p.is_dir() and p.name.endswith("-" + program)) if d.is_dir() else []
    return hits[-1] if hits else None


def owner_queue_path(loop_dir):
    rel = "loopster/OWNER_QUEUE.md"
    for ln in _read(Path(loop_dir) / "models.conf").splitlines():
        m = re.match(r"^\s*LOOPSTER_OWNER_QUEUE=[\"']?([^\"'#]+?)[\"']?\s*(#.*)?$", ln)
        if m:
            rel = m.group(1).strip()
    p = Path(rel)
    return p if p.is_absolute() else Path(loop_dir).resolve().parent / p


def _by_owner(rows):
    out = {}
    for r in rows:
        out.setdefault(r[0], []).append(r)
    return out


def _inputs(loop_dir, program, log=None, arch=None):
    """What every report of PROGRAM shares, read once: its metrics records (live and archived, deduplicated),
    the loopster.log rows by owner, PROGRESS (live or archived), owner queue, RULES.md and the archive dir."""
    loop_dir = Path(loop_dir)
    given = arch is not None
    arch = Path(arch) if given else archive_dir(loop_dir, program)
    seen, records = set(), []
    for src in [loop_dir / "metrics.jsonl"] + ([arch / "metrics.jsonl"] if arch else []):
        for r in _jsonl(src):
            if r.get("program") != program:
                continue
            k = (r.get("step"), r.get("attempt"), r.get("started"), r.get("outcome"))
            if k not in seen:
                seen.add(k)
                records.append(r)
    if not given and (active_program(loop_dir) == program or arch is None):
        progress = _read(loop_dir / "PROGRESS.md")
    else:
        progress = _read(arch / "PROGRESS.md")
    return {"loop": loop_dir, "arch": arch, "records": records,
            "log": log if log is not None else read_log(loop_dir), "progress": progress,
            "queue": _read(owner_queue_path(loop_dir)), "rules": _read(loop_dir / "RULES.md"), "summaries": None}


def _report_from(inp, program, step, secrets=()):
    loop_dir, arch = inp["loop"], inp["arch"]
    streams = {}
    try:
        for a in activity.attempts(loop_dir, program, step):
            if a.get("kept") or a.get("running"):
                lines, _ = activity.read_lines(loop_dir, program, step, a["attempt"])
                streams[a["attempt"]] = lines
    except ValueError:
        pass
    summaries = None
    if not streams and arch is not None:
        if inp["summaries"] is None:
            body = json.loads(_read(arch / "activity.json") or "{}")
            inp["summaries"] = [x for x in body.get("attempts") or [] if isinstance(x, dict)]
        summaries = [x for x in inp["summaries"] if x.get("step") == step]
    records = [r for r in inp["records"] if r.get("step") == step]
    return build(step, program, records, streams=streams, progress_text=inp["progress"],
                 owner_queue_text=inp["queue"], rules_text=inp["rules"], secrets=secrets, summaries=summaries,
                 log_rows=inp["log"].get((program, step), []))


def report(loop_dir, program, step, secrets=(), arch=None):
    """build() on the data of a loop directory: its metrics (and the program's archived metrics), loopster.log, the
    kept activity streams (or the archive's summaries), PROGRESS (live or archived), owner queue and RULES.md."""
    return _report_from(_inputs(loop_dir, program, arch=arch), program, step, secrets)


def read_log(loop_dir):
    """loopster.log as owned_log() rows indexed by owner (program, step)."""
    return _by_owner(owned_log(_read(Path(loop_dir) / "loopster.log").splitlines()))


def reports(loop_dir, program, steps, secrets=(), log=None, arch=None):
    """{step: report} for several STEPS of PROGRAM, the shared files read once (the web Finished steps table).
    LOG: read_log() of the loop, when the caller reads several programs; ARCH: the program's archive dir when
    the caller knows it (else the newest one of that slug)."""
    inp = _inputs(loop_dir, program, log, arch)
    return dict((s, _report_from(inp, program, s, secrets)) for s in steps)


def summary(r):
    """The Finished steps table's cell (4.5 S009c): verdict, the top reason, the marks (retried = more than one
    attempt, upgraded = an attempt on another rung, waited = time not counted as work, fault = an environment
    fault) and the first reasons for the tooltip. Reason sentences only: never a command."""
    v = r["verdict"]
    return {"verdict": v["kind"], "text": v["text"], "ratio": v.get("ratio"), "top": r["top"],
            "retried": len(r["attempts"]) > 1,
            "upgraded": any("\u2192" in (a.get("changed") or "") for a in r["attempts"]),
            "waited": bool(r["waits"]), "fault": any(x.get("cause") == "env_fault" for x in r["reasons"]),
            "reasons": [x["text"] for x in r["reasons"][:6]]}


def locked(r):
    """The report as a page without the Work-view permission sees it (OWNER-UX § 6f access rule): verdict,
    reasons, kinds and minutes stay; command labels (longest calls, repeated commands) go."""
    out = dict(r)
    out.update(longest=[], repeats=[], locked=True)
    return out


# ---------------------------------------------------------------------------------------------- text
def render_text(r):
    v = r["verdict"]
    head = "%s · %s — how it went: %s" % (r["step"], r["program"], v["text"])
    if v.get("expected_secs"):
        head += " (%s of %s expected)" % (fmt_min(v["actual_secs"]), fmt_min(v["expected_secs"]))
    out = [head]
    if r["reasons"]:
        out.append("Why:")
        out += ["  - " + x["text"] for x in r["reasons"]]
    if len(r["attempts"]) > 1 or any(len(a["sessions"]) > 1 for a in r["attempts"]):
        out.append("Attempts:")
        for a in r["attempts"]:
            line = "  %d · %s · %s · %s · %s sessions" % (a["attempt"], a["rung"], a.get("outcome", "?"),
                                                           fmt_min(a["secs"]), len(a["sessions"]))
            if a["why"]:
                line += " — why: %s; changed: %s" % (a["why"], a["changed"])
            out.append(line)
    if r["waits"]:
        out.append("Not counted as work: %s" % "; ".join(
            "%s waiting (%s%s)" % (fmt_min(w["secs"]), w["kind"].replace("_", " "),
                                   ", " + _launches(w["launches"]) if w["launches"] else "")
            for w in r["waits"]))
    if r["time"]:
        t = r["time"]
        parts = ["thinking %s" % fmt_min(t["thinking"])] + ["%s %s" % (k, fmt_min(t["tools"][k])) for k in KINDS
                                                            if t["tools"].get(k)]
        out.append("Where the time went: " + " · ".join(parts))
    if r["repeats"]:
        out.append("Repeated commands: " + "; ".join(
            "%s ×%d (%d failed), %s" % (x["label"], x["runs"], x["failed_runs"], fmt_min(x["secs"]))
            for x in r["repeats"]))
    if r["longest"]:
        out.append("Longest calls:")
        out += ["  %s · %s · %s" % (fmt_min(c["secs"]), c["kind"], c["command"][:120]) for c in r["longest"][:3]]
    if r["good_to_know"]:
        out.append("Good to know:")
        out += ["  - %s: %s" % (g["kind"].replace("_", " "), g["text"]) for g in r["good_to_know"]]
    out += ["Note: " + n for n in r["notes"]]
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="How a step went (OWNER-UX § 6f.1).")
    ap.add_argument("step")
    ap.add_argument("--loop", default="loopster", help="the Loopster directory (default: loopster)")
    ap.add_argument("--program", default="", help="the program slug (default: the active one)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    program = a.program or active_program(a.loop)
    if not program:
        print("step_report: no program (give --program)", file=sys.stderr)
        return 2
    try:
        r = report(a.loop, program, a.step)
    except ValueError as e:
        print("step_report: %s" % e, file=sys.stderr)
        return 2
    sys.stdout.write(json.dumps(r, ensure_ascii=False, indent=1) + "\n" if a.json else render_text(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
