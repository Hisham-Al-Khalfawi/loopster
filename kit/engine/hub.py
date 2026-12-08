#!/usr/bin/env python3
"""Multi-server hub transport (FEATURES § 10): reads other machines' Loopster projects read-only over SSH.

`hosts.conf` (<kit home>/hosts.conf, parsed never sourced) names the hosts; each poll is one `ssh` process
started with an argv list (no shell) that runs the remote kit's `loop_web.py --dump summary|platform <id>` and
nothing else. The output is capped, parsed as JSON and checked against the dump schema; failures keep the last
good data and back off. `ssh_argv` is the one place the ssh command line is built (remote control reuses it).

CLI (also `loopster hub key|test`):
  hub.py key [--remote-os posix|windows] [--key <path>]   create the dedicated key, print authorized_keys lines
  hub.py key --control [--key <path>]                      the second key, forced to `--remote-action` (§ 12.7)
  hub.py test [<hosts.conf>]                               one poll per host, one line each (exit 1 = a failure)
"""
import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (str(HERE), str(HERE.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

MAX_HOSTS = 20
MAX_OUTPUT = 2 * 1024 * 1024
MAX_STDERR = 64 * 1024
MAX_PARALLEL = 4
BACKOFF_MAX = 300
STR_MAX = 4096
LIST_MAX = 5000
DEPTH_MAX = 12
NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}\Z")
SSH_RE = re.compile(r"^[A-Za-z0-9._@-]+\Z")
ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}\Z")
KEYS = ("ssh", "port", "identity", "os", "interval", "timeout", "control", "control_identity")
OS_VALUES = ("auto", "posix", "windows")
CONTROL_VALUES = ("off", "actions", "full")  # remote control levels (FEATURES § 12.7)
LOCAL = "local"  # the id of "this machine" (no SSH); a section may not use it
# names: old — the old path on the REMOTE machine on purpose: a remote may still run 4.8, and on 4.9 the `loop-kit`
# kit home link and the `web/loop_web.py` alias script keep it working; point it at loopster/web/server.py at 5.0.
POSIX_CMD = "python3 -B ~/.claude/loop-kit/web/loop_web.py --dump"  # names: old
WINDOWS_CMD = 'py -3 -B "%USERPROFILE%\\.claude\\loop-kit\\web\\loop_web.py" --dump'  # names: old
KEY_PATH = "~/.ssh/loop_hub_ed25519"
# Remote control (FEATURES § 12.7): a second key forced to `--remote-action`; the request goes on stdin only.
POSIX_CTL_CMD = "python3 -B ~/.claude/loop-kit/web/loop_web.py --remote-action"  # names: old
WINDOWS_CTL_CMD = 'py -3 -B "%USERPROFILE%\\.claude\\loop-kit\\web\\loop_web.py" --remote-action'  # names: old
CTL_KEY_PATH = "~/.ssh/loop_hub_ctl_ed25519"
LEVELS = {"off": 0, "actions": 1, "full": 2}
# `actions` = the local runner and Schedule buttons, plus the read verbs they need (runner state, schedule list)
ACTION_VERBS = ("pause", "release", "resume", "stop", "stop-after-program", "kill", "schedule-add",
                "schedule-cancel", "controls-show", "schedule-show")
# `full` = settings, requests, queue, program editor (read verbs included), upgrade, autostart, notify test
FULL_VERBS = ("control", "save-defaults", "note", "append-step", "defer", "undefer", "undo-step", "request-cancel",
              "queue-reorder", "queue-hold", "queue-release", "queue-remove", "queue-restore", "queue-program",
              "draft-save", "draft-delete", "draft-submit", "draft-check", "drafts", "draft-get", "draft-base",
              "templates", "template", "undo-plan", "whatif", "upgrade", "autostart", "notify-test")
LONG_VERBS = ("queue-program", "draft-submit")  # 120 s; every other verb 60 s
ACTION_TIMEOUT, LONG_TIMEOUT = 60, 120
REQUEST_MAX = 300 * 1024  # a 256 KB draft plus the fields
ANSWER_MAX = 64 * 1024
READ_ANSWER_MAX = 320 * 1024  # read verbs may carry a whole draft or template
ACTIONS_PER_MINUTE = 30
SECURITY_NOTE = ("Whoever holds this hub's write token can run code on every host at `full`: append-step and "
                 "queue-program give that host's Loopster workers new instructions, which they carry out with that "
                 "host's worker permissions. `actions` cannot add work: it pauses, resumes, stops, kills and "
                 "schedules only the work already planned. Set `full` only for machines whose owner trusts every "
                 "holder of the hub token; the remote's own cap (remote_control) is its owner's veto.")
TOP_KEYS = ("dump", "kit_version", "host_label", "generated", "tz", "platforms", "snapshot", "tree", "log", "error",
            "accounts", "sessions", "remote_control", "overview")
# FEATURES § 12.2: what a dump's accounts and sessions may carry (never pid, root, config_dir or events)
ACCOUNT_KEYS = ("label", "note", "default", "plan_usage")
GROUP_KEYS = ("label", "error", "age", "truncated")
SESSION_KEYS = ("id", "session_id", "name", "kind", "state", "status", "waiting_for", "alive", "started", "cwd",
                "account", "platform", "worker", "role", "step", "actions")
ACCOUNTS_MAX = 20
SESSIONS_MAX = 500
# FEATURES § 19.2 (4.8 S008): the summary dump's `overview` block (counts, names and labels only)
OV_CARD_KEYS = ("id", "name", "state", "facts", "steps_done", "steps_total", "current", "pace", "finish")
OV_ACCOUNT_KEYS = ("label", "agent", "provider", "note", "plan")
OV_PERSON_KEYS = ("actor", "programs", "controls")
OV_SUM_KEYS = ("attempts", "counted", "finished", "steps", "retried_steps", "secs", "tokens", "tokens_missing",
               "cost_usd", "cost_priced", "cost_attempts", "rw")
OV_PROJECTS_MAX = 500
OV_ROWS_MAX = 5000
ROW_KEYS = ("id", "name", "root", "found", "runner_active", "program", "step", "steps_done", "steps_total",
            "kit_version", "runner", "done", "total", "running", "wait", "pace", "finish",
            "problems", "problems_red")  # FEATURES § 14.10: red + amber, red; a 4.1 remote sends neither
CMD_NOT_FOUND = "is not recognized as an internal or external command"


class HostsError(ValueError):
    pass


def kit_home():
    import config  # noqa: E402  (kit folder: installed beside engine/)
    return Path(config.kit_home())


def default_hosts_file():
    return kit_home() / "hosts.conf"


def _secs(value, key, lo, hi):
    m = re.match(r"^(\d{1,5})\s*(s|m)?\Z", value)
    if not m:
        raise HostsError("%s: expected seconds like 15s or 2m, got %r" % (key, value))
    n = int(m.group(1)) * (60 if m.group(2) == "m" else 1)
    if not lo <= n <= hi:
        raise HostsError("%s must be %d to %d seconds" % (key, lo, hi))
    return n


def parse_hosts(text):
    """[{name, ssh, port, identity, os, interval, timeout, control}] from hosts.conf text; HostsError on any
    bad line (a refused file shows no host at all, never a half-checked one)."""
    hosts, cur = [], None
    for n, raw in enumerate(text.splitlines(), 1):
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()
        if not line:
            continue
        where = "hosts.conf line %d" % n
        m = re.match(r"^\[(.*)\]\Z", line)
        if m:
            name = m.group(1).strip()
            if not NAME_RE.match(name) or name == LOCAL:
                raise HostsError("%s: bad host name %r (letters, digits, . _ -; not %r)" % (where, name, LOCAL))
            if any(h["name"] == name for h in hosts):
                raise HostsError("%s: host %r appears twice" % (where, name))
            if len(hosts) >= MAX_HOSTS:
                raise HostsError("%s: at most %d hosts" % (where, MAX_HOSTS))
            cur = {"name": name, "ssh": None, "port": 22, "identity": None, "os": "auto", "interval": 15,
                   "timeout": 10, "control": "off", "control_identity": None}
            hosts.append(cur)
            continue
        m = re.match(r"^([a-z_]+)\s*=\s*(.*)\Z", line)
        if not m or cur is None:
            raise HostsError("%s: expected [host] or key = value" % where)
        key, value = m.group(1), m.group(2).strip()
        if key not in KEYS:
            raise HostsError("%s: unknown key %r" % (where, key))
        if any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise HostsError("%s: control characters in %s" % (where, key))
        try:
            if key == "ssh":
                if not SSH_RE.match(value) or value.startswith("-"):
                    raise HostsError("ssh must be user@host or a Host alias (letters, digits, . _ @ -; not "
                                     "starting with -)")
                cur["ssh"] = value
            elif key == "port":
                if not value.isdigit() or not 0 < int(value) < 65536:
                    raise HostsError("port must be 1 to 65535")
                cur["port"] = int(value)
            elif key in ("identity", "control_identity"):
                if not value or value.startswith("-") or len(value) > 400:
                    raise HostsError("%s must be a key file path" % key)
                cur[key] = value
            elif key == "os":
                if value not in OS_VALUES:
                    raise HostsError("os must be one of " + ", ".join(OS_VALUES))
                cur["os"] = value
            elif key == "interval":
                cur["interval"] = _secs(value, key, 5, 86400)
            elif key == "timeout":
                cur["timeout"] = _secs(value, key, 1, 120)
            elif key == "control":
                if value not in CONTROL_VALUES:
                    raise HostsError("control must be one of " + ", ".join(CONTROL_VALUES))
                cur["control"] = value
        except HostsError as e:
            raise HostsError("%s: %s" % (where, e))
    for h in hosts:
        if not h["ssh"]:
            raise HostsError("host %r has no ssh = line" % h["name"])
    return hosts


def read_hosts(path):
    """parse_hosts of a file; refuses a file others can write (POSIX)."""
    path = Path(os.path.expanduser(str(path)))
    try:
        st = path.stat()
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise HostsError("%s does not exist (create it: FEATURES § 10.1 format)" % path)
    except (OSError, UnicodeDecodeError) as e:
        raise HostsError("cannot read %s: %s" % (path, e))
    if os.name != "nt" and st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise HostsError("%s is writable by other users: chmod 600 it" % path)
    return parse_hosts(text)


def remote_command(host, scope="summary", pid=None, os_kind=None):
    """The fixed remote command string: one of the two dump forms, nothing else."""
    if scope == "platform":
        if not isinstance(pid, str) or not ID_RE.match(pid):
            raise ValueError("bad platform id")
        tail = " platform " + pid
    elif scope == "summary":
        tail = " summary"
    else:
        raise ValueError("bad scope")
    kind = os_kind or host.get("os") or "auto"
    return (WINDOWS_CMD if kind == "windows" else POSIX_CMD) + tail


def ssh_argv(host, command, ssh=None):
    """The ssh argv (FEATURES § 10.2): batch mode, known host keys only, every forwarding off, timeouts."""
    t = int(host.get("timeout") or 10)
    argv = list(ssh or ssh_command()) + [
        "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ForwardAgent=no",
        "-o", "ForwardX11=no", "-o", "ClearAllForwardings=yes", "-o", "PermitLocalCommand=no",
        "-o", "ConnectTimeout=%d" % t, "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2"]
    if host.get("identity"):
        argv += ["-o", "IdentitiesOnly=yes", "-i", os.path.expanduser(host["identity"])]
    argv += ["-p", str(int(host.get("port") or 22)), "--", host["ssh"], command]
    return argv


def effective_level(hub_control, remote_cap):
    """The lower of the hub's `control =` and the remote's reported cap; anything unknown or absent is off."""
    a = LEVELS.get(hub_control) if isinstance(hub_control, str) else None
    b = LEVELS.get(remote_cap) if isinstance(remote_cap, str) else None
    if a is None or b is None:
        return "off"
    return CONTROL_VALUES[min(a, b)]


def verb_level(verb):
    """"actions", "full", or None for a verb no level allows (chat, policy, tokens, accounts …)."""
    if verb in ACTION_VERBS:
        return "actions"
    if verb in FULL_VERBS:
        return "full"
    return None


def verb_allowed(verb, level):
    need = verb_level(verb)
    return need is not None and LEVELS.get(level, 0) >= LEVELS[need] > 0


def action_command(host, os_kind=None):
    """The fixed control command (the forced command of the control key): nothing from the request in it."""
    kind = os_kind or host.get("os") or "auto"
    return WINDOWS_CTL_CMD if kind == "windows" else POSIX_CTL_CMD


def action_argv(host, os_kind=None, ssh=None):
    """ssh_argv with the control key (`control_identity`, default CTL_KEY_PATH), never the dump key."""
    h = dict(host, identity=host.get("control_identity") or CTL_KEY_PATH)
    return ssh_argv(h, action_command(host, os_kind), ssh)


def action_timeout(verb):
    return LONG_TIMEOUT if verb in LONG_VERBS else ACTION_TIMEOUT


def run_action(host, request, ssh=None, os_kind=None):
    """Send one request (a dict) on stdin to `host`'s `--remote-action`: (status, answer dict). The answer is
    the remote's own JSON ({ok, status, result|error}); transport failures come back as 502/504."""
    data = json.dumps(request, separators=(",", ":")).encode("utf-8")
    if len(data) > REQUEST_MAX:
        return 413, {"ok": False, "status": 413, "error": "request larger than %d KB" % (REQUEST_MAX // 1024)}
    timeout = action_timeout(request.get("verb"))
    rc, out, err, problem = run_ssh(action_argv(host, os_kind, ssh), timeout, stdin=data)
    if problem == "timeout":
        return 504, {"ok": False, "status": 504, "error": "no answer within %d s" % timeout}
    if problem == "too large":
        return 502, {"ok": False, "status": 502, "error": "answer too large"}
    try:
        obj = json.loads(out.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        obj = None
    if not isinstance(obj, dict) or not isinstance(obj.get("ok"), bool):
        msg = classify(host, rc, err) if rc not in (0, None) else "invalid answer (not JSON)"
        if rc is None:
            msg = err[:200]
        return 502, {"ok": False, "status": 502, "error": msg}
    status = obj.get("status")
    if not isinstance(status, int) or not 200 <= status <= 599:
        status = 200 if obj["ok"] else 500
    if obj["ok"]:
        return status, {"ok": True, "status": status, "result": _cap(obj.get("result"))}
    return status, {"ok": False, "status": status, "error": str(obj.get("error") or "refused")[:400],
                    "field": obj.get("field") if isinstance(obj.get("field"), str) else None}


class GateBusy(Exception):
    pass


class GateRate(Exception):
    pass


class ActionGate:
    """One remote action at a time per host and at most ACTIONS_PER_MINUTE a minute per host (§ 12.7)."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.busy = set()
        self.times = {}
        self.guard = threading.Lock()

    def acquire(self, name):
        with self.guard:
            if name in self.busy:
                raise GateBusy("an action on %s is still running" % name)
            now = self.clock()
            t = [x for x in self.times.get(name, []) if x > now - 60]
            if len(t) >= ACTIONS_PER_MINUTE:
                self.times[name] = t
                raise GateRate("at most %d actions a minute on %s" % (ACTIONS_PER_MINUTE, name))
            t.append(now)
            self.times[name] = t
            self.busy.add(name)

    def release(self, name):
        with self.guard:
            self.busy.discard(name)


def audit_action(path, entry):
    """Append one JSON line (0600) to an audit file: never argument text, only who, what, where and the result."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
        try:
            os.write(fd, (json.dumps(entry, sort_keys=True) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
    except OSError:
        pass


def ssh_command():
    """["ssh"] (ssh.exe of the built-in OpenSSH client on Windows); LOOPSTER_HUB_SSH names another binary."""
    return [os.environ.get("LOOPSTER_HUB_SSH") or shutil.which("ssh") or "ssh"]


def _cap(v, depth=0):
    if depth > DEPTH_MAX:
        return None
    if isinstance(v, str):
        return v[:STR_MAX]
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return v if v == v and abs(v) < 1e18 else None
    if isinstance(v, list):
        return [_cap(x, depth + 1) for x in v[:LIST_MAX]]
    if isinstance(v, dict):
        return {k[:64]: _cap(x, depth + 1) for k, x in list(v.items())[:LIST_MAX] if isinstance(k, str)}
    return None


def _pick(d, keys):
    return {k: _cap(d[k]) for k in keys if k in d}


def check_accounts(v):
    """A dump's `accounts` through ACCOUNT_KEYS; None when it is not a list."""
    if not isinstance(v, list):
        return None
    return [_pick(a, ACCOUNT_KEYS) for a in v[:ACCOUNTS_MAX] if isinstance(a, dict)]


def check_sessions(v):
    """A dump's `sessions` (one group per account) through GROUP_KEYS and SESSION_KEYS; None when not a list."""
    if not isinstance(v, list):
        return None
    out = []
    for g in v[:ACCOUNTS_MAX]:
        if not isinstance(g, dict):
            continue
        o = _pick(g, GROUP_KEYS)
        rows = g.get("sessions") if isinstance(g.get("sessions"), list) else []
        o["sessions"] = [_pick(s, SESSION_KEYS) for s in rows[:SESSIONS_MAX] if isinstance(s, dict)]
        out.append(o)
    return out


def _ov_rows(v, width, last):
    """A list of fixed-width rows: strings, numbers or None in front, LAST(x) for the last item."""
    out = []
    for r in (v if isinstance(v, list) else [])[:OV_ROWS_MAX]:
        if not isinstance(r, list) or len(r) != width:
            continue
        head = [_cap(x) if isinstance(x, (str, int, float)) and not isinstance(x, bool) else None for x in r[:-1]]
        tail = last(r[-1])
        if tail is not None:
            out.append(head + [tail])
    return out


def check_overview(v):
    """A dump's `overview` block (FEATURES § 19.2) through the OV_* allowlists; None when it is not one."""
    if not isinstance(v, dict) or not isinstance(v.get("projects"), list):
        return None
    sums = (lambda x: _pick(x, OV_SUM_KEYS) if isinstance(x, dict) else None)
    count = (lambda x: x if isinstance(x, int) and not isinstance(x, bool) and 0 <= x < 1e9 else None)
    ids = (lambda x: [_cap(i) for i in x[:50] if isinstance(i, str)] if isinstance(x, list) else None)
    projects = []
    for p in v["projects"][:OV_PROJECTS_MAX]:
        if not isinstance(p, dict) or not isinstance(p.get("id"), str) or not ID_RE.match(p["id"]):
            continue
        o = _pick(p, OV_CARD_KEYS)
        o["buckets"] = _ov_rows(p.get("buckets"), 7, sums)
        o["facts"] = _ov_rows(p.get("facts"), 7, count)
        o["model_ids"] = _ov_rows(p.get("model_ids"), 4, ids)
        projects.append(o)
    rows = (lambda x, keys: [_pick(a, keys) for a in x[:ACCOUNTS_MAX * 5] if isinstance(a, dict)]
            if isinstance(x, list) else [])
    return {"v": 1, "projects": projects, "accounts": rows(v.get("accounts"), OV_ACCOUNT_KEYS),
            "people": rows(v.get("people"), OV_PERSON_KEYS)}


def check_dump(obj, scope="summary"):
    """The dump with unknown keys dropped and every string capped; ValueError when it is not a dump."""
    if not isinstance(obj, dict) or obj.get("dump") != 1:
        raise ValueError("not a Loopster dump (schema 1)")
    if obj.get("error"):
        raise ValueError("remote: %s" % str(obj["error"])[:200])
    out = {k: _cap(obj[k]) for k in TOP_KEYS if k in obj and k not in ("platforms", "accounts", "sessions",
                                                                        "remote_control", "overview")}
    if "overview" in obj:  # FEATURES § 19.2: absent (a kit older than 4.8) stays absent
        out["overview"] = check_overview(obj["overview"])
    if "accounts" in obj:  # absent (a 4.0 remote) stays absent: the page says "not reported"
        out["accounts"] = check_accounts(obj["accounts"])
    if "sessions" in obj:
        out["sessions"] = check_sessions(obj["sessions"])
    if "remote_control" in obj:  # the remote's cap (§ 12.7); absent (4.0 kit) stays absent = off
        out["remote_control"] = obj["remote_control"] if obj["remote_control"] in CONTROL_VALUES else "off"
    rows = obj.get("platforms")
    if not isinstance(rows, list):
        raise ValueError("dump without a platform list")
    out["platforms"] = []
    for r in rows[:500]:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not ID_RE.match(r["id"]):
            raise ValueError("dump with a bad platform row")
        out["platforms"].append({k: _cap(r[k]) for k in ROW_KEYS if k in r})
    if scope == "platform":
        for k in ("snapshot", "tree", "log"):
            if not isinstance(out.get(k), dict):
                raise ValueError("platform dump without %s" % k)
    return out


def classify(host, rc, err):
    """A host-card error line from ssh's exit code and stderr (never the raw output beyond one line)."""
    low = err.lower()
    if "host key verification failed" in low or "no matching host key" in low or "host identification has changed" in low:
        return "host key not known: run `ssh %s` once and check the fingerprint" % host["ssh"]
    if "unrecognized arguments: --dump" in low:  # a 3.x loop_web.py has no --dump
        return "kit 3.x on %s: update it to 4.0" % host["name"]
    if "permission denied" in low:
        return "permission denied: add the hub key to the remote's authorized_keys (loopster hub key)"
    if "could not resolve hostname" in low:
        return "host name not found: %s" % host["ssh"]
    if "connection refused" in low:
        return "connection refused (is the SSH server running on port %d?)" % host["port"]
    if "timed out" in low:
        return "connection timed out"
    if CMD_NOT_FOUND in low:
        return "the remote cannot run Python: install Python 3 (Windows: the py launcher) and the kit"
    if "no such file" in low and "loop_web.py" in low:
        return "no 4.x kit on %s: install the kit there" % host["name"]
    last = [ln.strip() for ln in err.splitlines() if ln.strip()]
    return "ssh failed (exit %s)%s" % (rc, (": " + last[-1][:200]) if last else "")


def run_ssh(argv, timeout, stdin=None):
    """(exit code, stdout bytes, stderr text, problem): stdout capped at MAX_OUTPUT, the process killed at
    `timeout` s or once the cap is passed; problem is None, "timeout" or "too large". `stdin` (bytes) is written
    to the process and closed (remote control requests); otherwise stdin is empty."""
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL if stdin is None else subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, close_fds=True)
    except OSError as e:
        return None, b"", "cannot start ssh: %s" % e, None
    out, err, big = [], [], []

    def write_in():
        try:
            proc.stdin.write(stdin)
        except OSError:
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass

    def read_out():
        n = 0
        while True:
            chunk = proc.stdout.read(65536)
            if not chunk:
                return
            n += len(chunk)
            if n > MAX_OUTPUT:
                big.append(True)
                proc.kill()
                return
            out.append(chunk)

    def read_err():
        n = 0
        while True:
            chunk = proc.stderr.read(8192)
            if not chunk:
                return
            if n < MAX_STDERR:
                err.append(chunk)
            n += len(chunk)

    threads = [threading.Thread(target=f, daemon=True) for f in (read_out, read_err) + ((write_in,) if stdin is not None else ())]
    for t in threads:
        t.start()
    try:
        rc = proc.wait(timeout=timeout)
        problem = None
    except subprocess.TimeoutExpired:
        proc.kill()
        rc, problem = proc.wait(), "timeout"
    for t in threads:
        t.join(5)
    for f in (proc.stdout, proc.stderr) + ((proc.stdin,) if stdin is not None else ()):
        try:
            f.close()
        except OSError:
            pass
    if big:
        problem = "too large"
    return rc, b"".join(out), b"".join(err).decode("utf-8", "replace"), problem


class Poller:
    """Per-host polling with caching, one ssh at a time per host, at most MAX_PARALLEL at once, and back-off
    (doubling from 2 × interval up to BACKOFF_MAX) that keeps the last good data with its time."""

    def __init__(self, hosts, ssh=None, clock=time.time):
        self.hosts = {h["name"]: h for h in hosts}
        self.order = [h["name"] for h in hosts]
        self.ssh = ssh
        self.clock = clock
        self.cache = {}  # (host, scope, pid) -> entry
        self.locks = {}
        self.guard = threading.Lock()
        self.slots = threading.BoundedSemaphore(MAX_PARALLEL)
        self.detected = {}  # host -> "windows" once os = auto found cmd.exe
        self.calls = 0

    def _lock(self, key):
        with self.guard:
            return self.locks.setdefault(key, threading.Lock())

    def entry(self, name, scope="summary", pid=None):
        """The cached entry, polling first when it is due: {data, at, error, error_at, fails, next}."""
        host = self.hosts.get(name)
        if host is None:
            raise KeyError(name)
        key = (name, scope, pid)
        with self._lock(key):
            e = self.cache.get(key) or {"data": None, "at": None, "error": None, "error_at": None, "fails": 0,
                                        "next": 0}
            now = self.clock()
            if now >= e["next"]:
                e = dict(e)
                try:
                    e["data"], e["at"], e["error"], e["fails"] = self.poll(host, scope, pid), self.clock(), None, 0
                    e["next"] = e["at"] + host["interval"]
                except ValueError as err:
                    e["error"], e["error_at"], e["fails"] = str(err), self.clock(), e["fails"] + 1
                    e["next"] = e["error_at"] + min(BACKOFF_MAX, host["interval"] * 2 ** e["fails"])
                self.cache[key] = e
            return e

    def poll(self, host, scope="summary", pid=None):
        """One dump from `host` (ValueError with the host-card message on any failure)."""
        kind = self.detected.get(host["name"]) or host["os"]
        rc, out, err, problem = self._run(host, scope, pid, kind)
        if host["os"] == "auto" and kind != "windows" and rc not in (0, None) and CMD_NOT_FOUND in err.lower():
            self.detected[host["name"]] = "windows"  # cmd.exe answered: the OpenSSH Server default shell
            rc, out, err, problem = self._run(host, scope, pid, "windows")
        if problem == "timeout":
            raise ValueError("timed out after %d s" % self._timeout(host))
        if problem == "too large":
            raise ValueError("answer larger than %d MB" % (MAX_OUTPUT // (1024 * 1024)))
        if rc != 0:
            raise ValueError(classify(host, rc, err))
        try:
            obj = json.loads(out.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ValueError("invalid answer (not JSON)")
        return check_dump(obj, scope)

    @staticmethod
    def _timeout(host):
        return 3 * host["timeout"]

    def _run(self, host, scope, pid, kind):
        argv = ssh_argv(host, remote_command(host, scope, pid, kind), self.ssh)
        with self.slots:
            self.calls += 1
            return run_ssh(argv, self._timeout(host))

    def card(self, name):
        """The /api/hub/hosts card of a host."""
        h = self.hosts[name]
        e = self.entry(name)
        d = e["data"] or {}
        card = {"name": name, "local": False, "ssh": h["ssh"], "os": self.detected.get(name) or h["os"],
                "interval": h["interval"], "control": h["control"], "ok": e["error"] is None and e["data"] is not None,
                "updated": e["at"], "error": e["error"], "error_at": e["error_at"],
                "retry_at": e["next"] if e["error"] else None, "kit_version": d.get("kit_version"),
                "host_label": d.get("host_label"), "tz": d.get("tz"), "generated": d.get("generated"),
                "platforms": d.get("platforms") or [], "remote_control": d.get("remote_control"),
                "level": effective_level(h["control"], d.get("remote_control"))}
        for k in ("accounts", "sessions", "overview"):  # only what the host reported (absent = "not reported")
            if k in d:
                card[k] = d[k]
        return card

    def remote_cap(self, name):
        """The cap `name` last reported in its summary dump (None = not reported or no data yet)."""
        return (self.entry(name)["data"] or {}).get("remote_control")

    def level(self, name):
        return effective_level(self.hosts[name]["control"], self.remote_cap(name))

    def cards(self):
        """Every host's card, the due ones polled in parallel (MAX_PARALLEL at once)."""
        out = {}
        threads = []
        for name in self.order:
            def one(n=name):
                try:
                    out[n] = self.card(n)
                except Exception as e:  # one broken host never hides the others
                    out[n] = {"name": n, "local": False, "ok": False, "error": "internal error: %s" % type(e).__name__,
                              "platforms": []}
            t = threading.Thread(target=one, daemon=True)
            t.start()
            threads.append(t)
        for t in threads:
            t.join()
        return [out[n] for n in self.order]


def cmd_key(args):
    control = bool(getattr(args, "control", False))
    key = args.key or (CTL_KEY_PATH if control else KEY_PATH)
    comment = "loop-hub-ctl" if control else "loop-hub"
    path = Path(os.path.expanduser(key))
    if not path.exists():
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        keygen = shutil.which(os.environ.get("LOOPSTER_HUB_SSH_KEYGEN") or "ssh-keygen")
        if not keygen:
            print("hub key: ssh-keygen not found (install the OpenSSH client)", file=sys.stderr)
            return 1
        done = subprocess.run([keygen, "-q", "-t", "ed25519", "-N", "", "-C", comment, "-f", str(path)],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if done.returncode != 0:
            print("hub key: ssh-keygen failed: %s" % done.stderr.strip()[:300], file=sys.stderr)
            return 1
        print("hub key: created %s (no passphrase; used only for %s)"
              % (path, "remote control requests" if control else "the read-only dump"))
    else:
        print("hub key: %s exists (kept)" % path)
    try:
        pub = Path(str(path) + ".pub").read_text(encoding="utf-8").strip()
    except OSError:
        print("hub key: %s.pub is missing" % path, file=sys.stderr)
        return 1
    if not re.match(r"^ssh-ed25519 [A-Za-z0-9+/=]+( .*)?\Z", pub):
        print("hub key: %s.pub is not an ed25519 public key" % path, file=sys.stderr)
        return 1
    pub = " ".join(pub.split()[:2]) + " " + comment
    forms = ("posix", "windows") if args.remote_os == "any" else (args.remote_os,)
    for kind in forms:
        if control:
            cmd = WINDOWS_CTL_CMD if kind == "windows" else POSIX_CTL_CMD
        else:
            cmd = WINDOWS_CMD if kind == "windows" else POSIX_CMD
        where = ("%USERPROFILE%\\.ssh\\authorized_keys (administrators: "
                 "%PROGRAMDATA%\\ssh\\administrators_authorized_keys)" if kind == "windows" else "~/.ssh/authorized_keys")
        print("\n%s remote: add this line to %s" % ("Windows" if kind == "windows" else "Linux/macOS", where))
        print('command="%s",restrict %s' % (cmd.replace('"', '\\"'), pub))
    if control:
        print("\nThen in hosts.conf, under that host: control = actions (or full) and control_identity = %s" % key)
        print("On the remote machine its owner allows it: loopster policy set remote_control actions (or full)")
        print("\nSecurity: " + SECURITY_NOTE)
    else:
        print("\nThen in hosts.conf: identity = %s" % key)
    return 0


def cmd_test(args):
    try:
        hosts = read_hosts(args.hosts or default_hosts_file())
    except HostsError as e:
        print("hub test: %s" % e, file=sys.stderr)
        return 2
    if not hosts:
        print("hub test: no host in the file")
        return 1
    bad = 0
    for c in Poller(hosts).cards():
        if c["ok"]:
            print("%-20s ok   kit %s, %d platform(s)" % (c["name"], c.get("kit_version") or "?", len(c["platforms"])))
        else:
            bad += 1
            print("%-20s FAIL %s" % (c["name"], c["error"]))
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="loopster hub", description="multi-server hub (read-only over SSH)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("key", help="create the dedicated hub key and print the authorized_keys lines")
    k.add_argument("--remote-os", choices=("any", "posix", "windows"), default="any")
    k.add_argument("--key", default=None, help="key file (default %s; with --control %s)" % (KEY_PATH, CTL_KEY_PATH))
    k.add_argument("--control", action="store_true",
                   help="the second key for remote control: its line forces `loop_web.py --remote-action`")
    t = sub.add_parser("test", help="poll every host once and print the result")
    t.add_argument("hosts", nargs="?")
    a = ap.parse_args(argv)
    return cmd_key(a) if a.cmd == "key" else cmd_test(a)


if __name__ == "__main__":
    sys.exit(main())
