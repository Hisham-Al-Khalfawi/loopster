#!/usr/bin/env python3
"""Claude Code sessions of every account (FEATURES § 12.2), read through `claude agents --json [--all]`.

One child per account: argv list, that account's CLAUDE_CONFIG_DIR (accounts.env_for), cwd the kit home, stdin
closed, a timeout and a 1 MB output cap. Results are cached per account and --all flag for 10 s; an error is
reported per account and keeps the last good list with its age. Only the documented fields are kept (§ 12.0),
`cwd` is mapped to a platform, loop workers are marked, and every session gets its `actions` (only an exited
background session can take a message). Transcripts are never read.

API: collect(account, all_, roots) -> {"accounts": [{label, error, age, sessions[, truncated]}], "errors": [...]};
normalise(raw, account); map_platform(cwd, roots); platform_roots(env); clear_cache().
CLI (also `loop-kit sessions`):
  sessions.py [--account <label>] [--all] [--json]
  sessions.py hooks install|remove --account <label> [--dry-run]   (hookevents.py, FEATURES § 12.3)
"""
import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))         # accounts
sys.path.insert(0, str(HERE.parent))  # kit folder: loop_config, loop_os
import accounts  # noqa: E402

TTL = 10                    # seconds a result is reused
TIMEOUT = 10
OUT_CAP = 1024 * 1024
MAX_SESSIONS = 500
START_SLACK = 10            # a worker's start time vs loop/.state/current started=

ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}\Z")
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z")
WORKER_RE = re.compile(r"^w[0-9]{1,3}\Z")
KINDS = ("interactive", "background")
STATES = ("working", "blocked", "done", "failed", "stopped")
STATUSES = ("busy", "waiting", "idle")
SECRET_NAME = re.compile(r"(TOKEN|SECRET|PASSWORD|API_KEY|_KEY)$")
SECRET_SHAPE = re.compile(r"\b(sk-[A-Za-z0-9_-]{6,}|[A-Za-z0-9]{40,})")

_cache = {}                 # (label, all) -> {"at", "sessions", "truncated", "error", "ok_at"}
_locks = {}
_guard = threading.Lock()


def clear_cache():
    with _guard:
        _cache.clear()


def _lock(label):
    with _guard:
        return _locks.setdefault(label, threading.Lock())


# --- normalising --------------------------------------------------------------------------------------------
def _text(v, n):
    return v[:n] if isinstance(v, str) and v else None


def normalise(raw, account):
    """The documented fields of one `claude agents --json` entry, checked; None when it is not an object."""
    if not isinstance(raw, dict):
        return None
    s = {}
    v = raw.get("id")
    if isinstance(v, str) and ID_RE.match(v):
        s["id"] = v
    v = raw.get("sessionId")
    if isinstance(v, str) and UUID_RE.match(v):
        s["session_id"] = v.lower()
    v = _text(raw.get("name"), 120)
    if v:
        s["name"] = v
    s["kind"] = raw.get("kind") if raw.get("kind") in KINDS else "unknown"
    if "state" in raw:
        s["state"] = raw["state"] if raw["state"] in STATES else "unknown"
    if raw.get("status") in STATUSES:
        s["status"] = raw["status"]
    v = _text(raw.get("waitingFor"), 60)
    if v:
        s["waiting_for"] = v
    v = raw.get("pid")
    if isinstance(v, int) and not isinstance(v, bool) and v > 0:
        s["pid"] = v
    s["alive"] = "pid" in s
    v = raw.get("startedAt")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
        s["started"] = int(v // 1000)
    v = raw.get("cwd")
    if isinstance(v, str) and v and len(v) <= 4096 and "\x00" not in v:
        s["cwd"] = v
    s["account"] = account
    return s


# --- running claude agents --json ---------------------------------------------------------------------------
def mask(text, env):
    """TEXT with secret-looking environment values and token-shaped strings replaced by ***."""
    for k, v in env.items():
        if v and len(v) >= 4 and SECRET_NAME.search(k):
            text = text.replace(v, "***")
    return SECRET_SHAPE.sub("***", text)


def agent_view_off(env, config_dir):
    if str(env.get("CLAUDE_CODE_DISABLE_AGENT_VIEW", "")).strip().lower() in ("1", "true", "yes", "on"):
        return True
    try:
        with open(os.path.join(config_dir, "settings.json"), encoding="utf-8") as f:
            return json.load(f).get("disableAgentView") is True
    except (OSError, ValueError, AttributeError):
        return False


def run_agents(env, config_dir, all_=False, timeout=TIMEOUT):
    """(raw list, None) or (None, error text) from one `claude agents --json` child."""
    exe = accounts.claude_bin(env)
    if not exe:
        return None, "claude not found"
    argv = [exe, "agents", "--json"] + (["--all"] if all_ else [])
    cwd = env.get("LOOP_KIT_HOME")
    if not cwd:
        try:
            cwd = str(accounts.kit_home())
        except Exception:
            cwd = None
    try:
        p = subprocess.Popen(argv, env=env, cwd=cwd if cwd and os.path.isdir(cwd) else None,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as e:
        return None, "claude not found" if isinstance(e, FileNotFoundError) else "cannot run claude: %s" % e.strerror
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        return None, "timed out"
    if p.returncode != 0:
        if agent_view_off(env, config_dir):
            return None, "agent view is off for this account"
        first = (err.decode("utf-8", "replace").strip().splitlines() or [""])[0]
        return None, ("exit %d: %s" % (p.returncode, mask(first, env)))[:200]
    if len(out) > OUT_CAP:
        return None, "not JSON"
    try:
        data = json.loads(out.decode("utf-8", "replace"))
    except ValueError:
        return None, "not JSON"
    if not isinstance(data, list):
        return None, "not JSON"
    return data, None


def account_sessions(acc, all_=False, env=None, accs=None, now=None, timeout=TIMEOUT):
    """{label, error, age, sessions[, truncated]} for one account, through the 10 s cache."""
    now = time.time() if now is None else now
    label = acc["label"]
    key = (label, bool(all_))
    with _lock(label):
        c = _cache.get(key)
        if c is None or now - c["at"] >= TTL or now < c["at"]:
            aenv = accounts.env_for(label, accs if accs is not None else [acc], env)
            raw, err = run_agents(aenv, acc["config_dir"], all_, timeout)
            c = dict(c or {"sessions": [], "truncated": False, "ok_at": None})
            c["at"], c["error"] = now, err
            if err is None:
                norm = [s for s in (normalise(r, label) for r in raw) if s is not None]
                c["sessions"], c["truncated"], c["ok_at"] = norm[:MAX_SESSIONS], len(norm) > MAX_SESSIONS, now
            _cache[key] = c
    out = {"label": label, "error": c["error"], "age": None if c["ok_at"] is None else int(now - c["ok_at"]),
           "sessions": [dict(s) for s in c["sessions"]]}
    if c["truncated"]:
        out["truncated"] = True
    return out


# --- platforms ----------------------------------------------------------------------------------------------
def platform_id(root):
    """<basename>-<first 6 hex of sha1(root)>, as loop_web.py platform_id."""
    return "%s-%s" % (os.path.basename(root.rstrip("/")) or "root", hashlib.sha1(root.encode()).hexdigest()[:6])


def platform_roots(env=None):
    """Platform roots as the web's discovery finds them: runner tmux sessions, autostart lines (loop_web.py
    helpers, when the web folder is installed beside the engine) and a scan of ENV's LOOP_WEB_ROOTS."""
    env = os.environ if env is None else env
    found = set()
    try:
        sys.path.insert(0, str(HERE.parent / "web"))
        import loop_web  # noqa: E402
        if os.name == "nt":
            live = loop_web.task_roots(loop_web._run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                                      loop_web.TASKS_PS]))
        else:
            live = (loop_web.tmux_roots(loop_web._run(["tmux", "list-sessions", "-F",
                                                       "#{session_name}\t#{session_path}"]))
                    + loop_web.cron_roots(loop_web._run(["crontab", "-l"])))
        found.update(os.path.realpath(r) for r in live if loop_web.is_platform(r))
    except Exception:
        pass
    raw = env.get("LOOP_WEB_ROOTS") or os.path.join(accounts._home(env), "projects")
    scripts = ("run_loop.sh", "run_loop.ps1") if os.name == "nt" else ("run_loop.sh",)
    for base in [accounts.expand(d, env) for d in raw.split(os.pathsep) if d.strip()]:
        for pat in ("*", os.path.join("*", "*")):
            for script in scripts:
                for rl in glob.glob(os.path.join(base, pat, "loop", script)):
                    found.add(os.path.realpath(os.path.dirname(os.path.dirname(rl))))
    return sorted(found)


def map_platform(cwd, roots):
    """{platform, root[, worker]} for the longest root holding CWD; platform None when no root does."""
    if not cwd:
        return {"platform": None}
    real = os.path.realpath(cwd)
    best = None
    for r in roots:
        r = os.path.realpath(r)
        if (real == r or real.startswith(r.rstrip(os.sep) + os.sep)) and (best is None or len(r) > len(best)):
            best = r
    if best is None:
        return {"platform": None}
    out = {"platform": platform_id(best), "root": best}
    rest = os.path.relpath(real, best).split(os.sep)
    if len(rest) >= 3 and rest[0] == "loop" and rest[1] == ".worktrees" and WORKER_RE.match(rest[2]):
        out["worker"] = rest[2]
    return out


def _kv(path):
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    out = {}
    for line in text.splitlines():
        k, sep, v = line.partition("=")
        if sep:
            out[k.strip()] = v.strip()
    return out


def read_ppid(pid):
    """The parent pid of PID, or None where it cannot be read."""
    try:
        with open("/proc/%d/stat" % pid, encoding="utf-8", errors="replace") as f:
            return int(f.read().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        pass
    if os.name == "nt" or sys.platform.startswith("linux"):
        return None
    try:
        p = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True, timeout=5,
                           stdin=subprocess.DEVNULL)
        return int(p.stdout.strip()) if p.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def worker_step(s, where, ppid_of=None):
    """The step id when session S is the loop worker of the platform at WHERE (map_platform result)."""
    root = where.get("root")
    if not root:
        return None
    rel = ("loop/.state/workers/" + where["worker"]) if where.get("worker") else "loop/.state/current"
    cur = _kv(os.path.join(root, rel))
    step = cur.get("step")
    if not step:
        return None
    try:
        wpid = int(cur.get("worker_pid", ""))
    except ValueError:
        wpid = None
    pid = s.get("pid")
    if pid and wpid:
        if pid == wpid:
            return step
        parent = (ppid_of or read_ppid)(pid)
        if parent is not None:
            return step if parent == wpid else None
    try:
        started = int(cur.get("started", ""))
    except ValueError:
        return None
    if "started" in s and abs(s["started"] - started) <= START_SLACK:
        return step
    return None


def decorate(s, roots, ppid_of=None):
    """S with platform, root, worker, role, step and actions."""
    s.update(map_platform(s.get("cwd"), roots))
    step = worker_step(s, s, ppid_of)
    if step:
        s["role"], s["step"] = "loop-worker", step
    message = (s["kind"] == "background" and not s["alive"] and "session_id" in s and not step)
    s["actions"] = ["message"] if message else []
    return s


# --- collecting ---------------------------------------------------------------------------------------------
def collect(account=None, all_=False, roots=None, env=None, now=None, accounts_path=None, timeout=TIMEOUT,
            ppid_of=None):
    """Every account's sessions (or ACCOUNT's only: AccountsError when unknown)."""
    env = dict(os.environ if env is None else env)
    errors = []
    try:
        r = accounts.read(accounts_path, env)
        accs, errors = accounts.claude_accounts(r["accounts"]), list(r["errors"])   # § 20.3: Claude-only
    except accounts.AccountsError as e:
        accs, _ = accounts.parse("", env)
        errors = [str(e)]
    if account:
        accs_sel = [accounts.find(account, accs)]
    else:
        accs_sel = accs
    roots = platform_roots(env) if roots is None else roots
    out = []
    for acc in accs_sel:
        a = account_sessions(acc, all_, env, accs, now, timeout)
        a["sessions"] = [decorate(s, roots, ppid_of) for s in a["sessions"]]
        out.append(a)
    return {"accounts": out, "errors": errors}


# --- CLI ----------------------------------------------------------------------------------------------------
def _when(ts):
    if ts is None:
        return "-"
    try:
        import loop_config  # noqa: E402
        off = loop_config.tz_offset(ts, warn=False)
    except Exception:
        off = -time.timezone
    return time.strftime("%m-%d %H:%M", time.gmtime(ts + off))


def _age(s):
    if not s:
        return ""
    return " (list from %ds ago)" % s if s < 120 else " (list from %dm ago)" % (s // 60)


def table(data):
    lines = []
    head = ("ACCOUNT", "KIND", "STATE", "WAITING FOR", "PLATFORM OR FOLDER", "STARTED", "NAME", "ACTIONS")
    rows = []
    for a in data["accounts"]:
        if a["error"]:
            lines.append("%s: error: %s%s" % (a["label"], a["error"], _age(a["age"])))
        for s in a["sessions"]:
            where = s.get("platform") or s.get("cwd") or "-"
            if s.get("worker"):
                where += " " + s["worker"]
            state = s.get("state") or s.get("status") or "-"
            if s.get("role") == "loop-worker":
                state += " (loop step %s)" % s["step"]
            rows.append((a["label"], s["kind"], state, s.get("waiting_for", "-"), where, _when(s.get("started")),
                         s.get("name", "-"), "message" if s["actions"] else "view-only"))
        if a.get("truncated"):
            lines.append("%s: more than %d sessions, the rest not shown" % (a["label"], MAX_SESSIONS))
    for e in data.get("errors", []):
        lines.append("accounts.conf: " + e)
    if not rows:
        return "\n".join(["no sessions"] + lines)
    width = [max(len(str(r[i])) for r in [head] + rows) for i in range(len(head))]
    body = ["  ".join(str(c).ljust(width[i]) for i, c in enumerate(r)).rstrip() for r in [head] + rows]
    return "\n".join(body + lines)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["hooks"]:  # live events (§ 12.3): only on this explicit command
        import hookevents  # noqa: E402
        return hookevents.main(argv[1:])
    ap = argparse.ArgumentParser(prog="loop-kit sessions", description="Claude Code sessions of every account "
                                 "(claude agents --json). Interactive sessions and loop workers are view-only.",
                                 epilog="loop-kit sessions hooks install|remove --account <label> [--dry-run]: "
                                 "live events through http hooks in that account's settings.json (see "
                                 "loop-kit sessions hooks --help).")
    ap.add_argument("--account", metavar="<label>", help="only this account (see loop-kit accounts list)")
    ap.add_argument("--all", action="store_true", help="also completed background sessions")
    ap.add_argument("--json", action="store_true", help='{"accounts": [{"label", "error", "age", "sessions"}]}')
    args = ap.parse_args(argv)
    try:
        data = collect(args.account, args.all)
    except accounts.AccountsError as e:
        print("sessions: " + str(e), file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"accounts": data["accounts"]}, indent=1, sort_keys=True))
        for e in data["errors"]:
            print("accounts.conf: " + e, file=sys.stderr)
    else:
        print(table(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
