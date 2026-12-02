#!/usr/bin/env python3
"""Loop web dashboard server (docs/web/PLAN.md §§ 4-7, 10).

A read-only HTTP server on 127.0.0.1 (port 8765 or --port) for every platform loop on this machine. Fixed
routes only: "/", "/charts.js", "/drawer.js", "/app.js", "/app.css" (static whitelist), "/api/platforms", "/api/snapshot?p=<id>",
"/api/tree?p=<id>" (ETag / 304), "/api/log?p=<id>&n=<lines>", "/api/step?p=<id>&program=<key>&step=<id>",
"/api/series", "/api/series/projects", "/api/timeline" (docs/web/CHARTS.md § 5: chart series, ETag / 304),
"/api/undo-plan?p=<id>&step=<id>" (FEATURES § 4.5: the undo dry run),
"/events?p=<id>" (Server-Sent Events: snapshot, log, tree, platforms, heartbeat comment every 15 s).
Platforms are discovered from tmux runner sessions, autostart crontab lines and a scan of $LOOP_WEB_ROOTS.
A watcher polls each platform's fixed file set every 1 s only while that platform has SSE clients.
GET and HEAD, plus POST on a fixed route list (POST_ROUTES) only; 405 otherwise. A Host header other than
127.0.0.1:<port> or localhost:<port> gets 403.
A platform is chosen by its id only (<basename>-<sha1(root)[:6]>); no request value is ever joined onto a path.

Read-only: writes no platform file (no __pycache__ either), runs git with read commands only and
GIT_OPTIONAL_LOCKS=0, never flocks a platform's lock (runner state from /proc/locks), never imports a
platform's own code (figures come from the kit's status.py / model.py next to this folder).

Write path (docs/web/CONTROLS.md § 6): `--start` creates a fresh token (secrets.token_urlsafe(32)) in
$LOOP_WEB_STATE/token (mode 0600) and prints http://127.0.0.1:<port>/#token=<t>; the detached server reads it
from that file (never argv or the environment). Every POST passes, in order: route list (405), Host guard (403),
Origin = http://127.0.0.1:<port> or http://localhost:<port> (403; missing = 403), Content-Type
application/json (415), no Transfer-Encoding (400), Content-Length (411) of at most 16 KB (413), the bad-token
lock-out (429 for 60 s after 5 bad tokens within 60 s), X-Loop-Token by hmac.compare_digest (403 "forbidden"),
then a JSON object (400). `--read-only` registers no POST route and creates no token.

On demand: `--start` runs it detached in tmux session `loop-web`, `--stop` ends it, `--status` reports it
(exit 0 running, 3 stopped), `--token` prints the URL with the token again; without any of these it serves in
the foreground (with its own in-memory token, printed once). Its own pid, log and token live in
$LOOP_WEB_STATE (default <kit home>/web/state/), the only files it writes.
"""
import argparse
import collections
import getpass
import glob
import gzip
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import signal
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

sys.dont_write_bytecode = True  # never leave __pycache__ in a kit or platform folder
WEB = os.path.dirname(os.path.abspath(__file__))
if WEB not in sys.path:
    sys.path.insert(0, WEB)
import model  # noqa: E402  (puts the kit folder on sys.path)
import loop_config  # noqa: E402  (machine config, GENERALIZE § 2)
import loop_os  # noqa: E402  (Windows seams, WINDOWS § 5)
import status as S  # noqa: E402
import dashboard as D  # noqa: E402

HOST = "127.0.0.1"
DEFAULT_PORT = 8765  # built-in default; the machine's LOOP_WEB_PORT changes it (default_port())


def default_port():
    """LOOP_WEB_PORT (environment > config.env), else 8765; --port still wins."""
    try:
        return int(loop_config.get("LOOP_WEB_PORT", warn=False) or DEFAULT_PORT)
    except ValueError:
        return DEFAULT_PORT
STATIC = {"/": ("index.html", "text/html; charset=utf-8"),
          "/charts.js": ("charts.js", "text/javascript; charset=utf-8"),
          "/drawer.js": ("drawer.js", "text/javascript; charset=utf-8"),
          "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/app.css": ("app.css", "text/css; charset=utf-8")}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
SECURITY_HEADERS = (("Content-Security-Policy", CSP), ("X-Content-Type-Options", "nosniff"),
                    ("Referrer-Policy", "no-referrer"), ("X-Frame-Options", "DENY"))
GZIP_MIN = 8 << 10
POST_MAX = 16 * 1024  # request body limit (CONTROLS § 6.6)
JSON_CT_RE = re.compile(r"^application/json\s*(;\s*charset=\"?utf-8\"?\s*)?$", re.I)
BAD_TOKEN_LIMIT = 5  # bad tokens within BAD_TOKEN_WINDOW seconds → every POST gets 429 for LOCKOUT seconds
BAD_TOKEN_WINDOW = 60.0
LOCKOUT = 60.0
STEP_RE = re.compile(r"^S[0-9A-Za-z]{1,16}\Z")
STEP_LINE_RE = re.compile(r"^- \[[ x~]\] \*\*([^*\s]+)\*\*")
ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}\Z")
KIT_VERSION_RE = re.compile(r"\(kit (\d+(?:\.\d+)*)\)")
# Chart series routes (CHARTS § 5): strict arguments, answers cached per (tree version, args)
SERIES_LEVELS = ("phase", "topic", "step")
SERIES_UNITS = ("steps", "time", "count")
SERIES_KEY_RE = re.compile(r"^(all|build|(a|q|active):[A-Za-z0-9._-]{1,200})\Z")
EPOCH_RE = re.compile(r"^[0-9]{1,12}\Z")
POINTS_RE = re.compile(r"^[0-9]{1,9}\Z")
POINTS_DEFAULT, POINTS_MIN, POINTS_MAX = 1000, 50, 4000
RANGE_AHEAD = 400 * 86400  # `to` at most now + 400 days
SERIES_LRU = 64  # answers kept per platform (dropped when the tree version changes)
SERIES_TTL = 60  # an answer whose projection moves with "now" is reused for at most this many seconds
LOG_EVENTS_MAX = 200000  # typed loop.log events kept per platform for the wait bands
# Controls (CONTROLS §§ 6.8, 8, 9): argument shapes checked before any child runs; the platform's own
# loop/controls.py is the authority on value rules.
CONTROLS_MIN = (3, 7, 0)
OLD_ACTIONS = ("stop", "resume", "autostart")
REQUEST_ACTIONS = ("note", "append-step", "defer", "undefer", "queue-reorder", "queue-hold", "queue-release",
                   "queue-remove", "queue-restore", "queue-program", "save-defaults", "undo-step")
FULL_ACTIONS = OLD_ACTIONS + ("stop-after-program", "pause", "release", "kill", "upgrade") + REQUEST_ACTIONS + (
    "request-cancel",)
CTL_STEP_RE = re.compile(r"^S[0-9a-z]{1,16}\Z")
CTL_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}\Z")
CTL_PHASE_RE = re.compile(r"^T[0-9]{1,3}[a-z]?\Z")
CTL_PRESET_RE = re.compile(r"^[A-Za-z0-9 _-]{1,40}\Z")
CTL_ENTRY_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,199}\Z")
CTL_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}\Z")
CTL_RUNG_RE = re.compile(r"^[a-z]+-(low|medium|high|xhigh)\Z")
CTL_REQ_ID_RE = re.compile(r"^[0-9]{8}T[0-9]{6}\.[0-9]{6}-[0-9a-f]{6}\Z")
CTL_UNTIL_RE = re.compile(r"^[0-9][0-9T:.+Z-]{0,39}\Z")
CTL_HOURS_RE = re.compile(r"^[0-9]{1,3}(\.[0-9]{1,2})?\Z")
CTL_VALUE_MAX = 400
CTL_TEXT_MAX = 4000
CTL_PROGRAM_MAX = 15 * 1024
CHILD_TIMEOUT = 30
SHOW_TIMEOUT = 10
# Children the server runs for controls at once, server-wide (S021, CONTROLS-SECURITY F1): GET /api/controls and
# POST /api/whatif need no token, so without a cap a flood (also a cross-site page's no-cors GETs) forks freely.
CHILD_SLOTS = 4
CHILD_WAIT = 5.0  # seconds to wait for a free slot, then 503
_CHILDREN = threading.BoundedSemaphore(CHILD_SLOTS)
OUTPUT_MAX = 4096
DISCOVER_EVERY = 10
REDISCOVER_LIVE = 60  # discovery while SSE clients are connected
TICK = 1.0  # watcher poll interval
SLOT_FRESH = 120  # a slots/waiting/<id> heartbeat older than this is stale (CONTROLS § 5)
DEBOUNCE_QUIET, DEBOUNCE_CAP = 0.3, 2.0
HEARTBEAT = 15.0
CLIENT_QUEUE = 256  # a client this far behind is dropped
TMUX_RE = re.compile(r"^loop-.+-[0-9a-f]{6}$")
CRON_RE = re.compile(r"#\s*loop-kit ([0-9a-f]{6}) (/.*?)\s*$")

# collect() keys that change while a step runs (PLAN § 5); every other key goes in the tree's "status".
SNAPSHOT_KEYS = (
    "generated", "program", "archived", "runner_active", "wait", "waiting_until", "controls", "stop_flag", "autostart",
    "interrupted", "deferred_count", "deferred_ids", "owner_queue_lines", "steps_total", "steps_done",
    "progress_steps", "progress_time", "pace", "pace_text", "token_ratio", "tokens_text", "current", "remaining",
    "remaining_steps", "remaining_expected_secs", "remaining_projected_secs", "remaining_expected_tokens",
    "remaining_projected_tokens", "eta_busy", "eta_wall", "wait_ratio", "next_steps", "build")
# compact step rows of /api/tree (PLAN § 3): one list per step, field names sent once
STEP_FIELDS = ("id", "state", "rung", "est_secs", "est_tokens", "secs", "tokens", "cost", "attempts",
               "final_rung", "ended", "name")
NAME_MAX = 160

# lib.sh status_facts with the lock probe replaced by the value the server already knows: never flock (PLAN § 6)
FACTS_SH = '. "$1/lib.sh"; loop_runner_active() { return "$2"; }; status_facts'


class BadRequest(Exception):
    pass


class Conflict(Exception):
    """409: the version gate or a state conflict (CONTROLS § 9)."""


class ChildFailed(Exception):
    """500 (a child that failed) or 504 (past its timeout)."""

    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


class NotFound(Exception):
    pass


def platform_id(root):
    """<basename>-<first 6 hex of sha1(root)>: lib.sh path_hash, so it equals the runner's tmux suffix."""
    return "%s-%s" % (os.path.basename(root.rstrip("/")) or "root", hashlib.sha1(root.encode()).hexdigest()[:6])


def _stat_key(path):
    try:
        st = os.stat(path)
        return "%d:%d" % (st.st_mtime_ns, st.st_size)
    except OSError:
        return "-"


def _proc_lock_keys():
    """{(major, minor, inode)} of every file lock the kernel lists (Linux), else None."""
    try:
        with open("/proc/locks", encoding="ascii", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    keys = set()
    for line in lines:
        parts = line.split()
        if len(parts) < 6 or parts[1] == "->":  # "->" lines are waiters, not holders
            continue
        dev = parts[5].split(":")
        if len(dev) != 3:
            continue
        try:
            keys.add((int(dev[0], 16), int(dev[1], 16), int(dev[2])))
        except ValueError:
            continue
    return keys


def _pid_runs(pid_file):
    try:
        with open(pid_file, encoding="ascii") as f:
            pid = int(f.read().strip())
    except (OSError, ValueError):
        return False
    return loop_os.pid_alive(pid)


def _runner_pid_runs(pid_file):
    """Windows runner: loop/.state/runner.pid (`pid=`, `created=` FILETIME ticks, written by run_loop.ps1)
    names a live process with that creation time (read-only; the lock is never probed)."""
    vals = {}
    try:
        with open(pid_file, encoding="utf-8", errors="replace") as f:
            for line in f:
                k, _, v = line.strip().partition("=")
                vals[k] = v
    except OSError:
        return False
    try:
        pid = int(vals.get("pid", ""))
        created = int(vals["created"]) if vals.get("created") else None
    except ValueError:
        return False
    return loop_os.pid_alive(pid, created=created)


def is_platform(root):
    """A repository root with an installed loop: loop/run_loop.sh, or on Windows also loop/run_loop.ps1."""
    names = ("run_loop.sh", "run_loop.ps1") if loop_os.IS_WINDOWS else ("run_loop.sh",)
    return any(os.path.isfile(os.path.join(root, "loop", n)) for n in names)


def _run(cmd):
    """stdout of a read-only command (tmux list-sessions, crontab -l), "" when it fails or is missing."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=5,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def tmux_roots(text):
    """Roots of runner tmux sessions `loop-<name>-<path hash>` (`session_name<TAB>session_path` lines)."""
    out = []
    for line in text.splitlines():
        name, _, path = line.partition("\t")
        if TMUX_RE.match(name) and path.startswith("/"):
            out.append(path)
    return out


WIN_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|[\\/])")
TASKS_PS = ("Get-ScheduledTask -TaskPath '\\loop-kit\\' -ErrorAction SilentlyContinue"
            " | ForEach-Object { $_.Description }")


def task_roots(text):
    """Roots named by the descriptions of the `\\loop-kit\\` scheduled tasks (Windows autostart), one per line."""
    return [line.strip() for line in text.splitlines() if WIN_PATH_RE.match(line.strip())]


def cron_roots(text):
    """Roots of autostart crontab lines ending `# loop-kit <hash> <root>`; the hash must be the root's."""
    out = []
    for line in text.splitlines():
        m = CRON_RE.search(line)
        if m and hashlib.sha1(m.group(2).encode()).hexdigest()[:6] == m.group(1):
            out.append(m.group(2))
    return out


class LogTailSafe(model.LogTail):
    """LogTail that skips a line the parser rejects (e.g. an impossible timestamp) instead of losing the batch."""

    def _events(self, lines):
        out = []
        for line in lines:
            try:
                out += model.LogTail._events(self, [line])
            except (ValueError, OverflowError):
                continue
        return out


def kit_gate(loop):
    """(installed kit version or None, full controls?) (CONTROLS § 1.7): loop/KIT_VERSION first, else the 3.6
    regex on status.py (3.0 for every kit before 3.7); full only from 3.7.0 with loop/controls.py present."""
    ver = None
    try:
        with open(os.path.join(loop, "KIT_VERSION"), encoding="utf-8", errors="replace") as f:
            ver = f.read(40).strip() or None
    except OSError:
        pass
    if ver is None or not re.match(r"^[0-9]{1,4}(\.[0-9]{1,4}){0,3}$", ver):
        ver = None
        try:
            with open(os.path.join(loop, "status.py"), encoding="utf-8", errors="replace") as f:
                m = KIT_VERSION_RE.search(f.read(400))
            ver = m.group(1) if m else None
        except OSError:
            pass
    try:
        full = ver is not None and tuple(int(x) for x in ver.split(".")) >= CONTROLS_MIN
    except ValueError:
        full = False
    return ver, full and os.path.isfile(os.path.join(loop, "controls.py"))


def needs_kit(ver):
    return "needs kit 3.7 (installed: %s)" % (ver or "unknown")


def run_child(argv, cwd, timeout, fail_msg):
    """A control child: fixed argv, no shell, at most CHILD_SLOTS at once server-wide (CONTROLS § 6.8).
    Returns (rc, stdout, stderr); raises ChildFailed 503 (no free slot), 504 (timeout) or 500 (cannot run)."""
    if not _CHILDREN.acquire(timeout=CHILD_WAIT):
        raise ChildFailed(503, "server busy: too many control processes at once; try again")
    try:
        r = subprocess.run(argv, shell=False, cwd=cwd, timeout=timeout, close_fds=True, start_new_session=True,
                           env=child_env(), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           errors="replace")
    except subprocess.TimeoutExpired:
        raise ChildFailed(504, "timed out after %d s" % timeout)
    except OSError:
        raise ChildFailed(500, fail_msg)
    finally:
        _CHILDREN.release()
    return r.returncode, r.stdout, r.stderr


def child_env():
    """PATH, HOME and the LOOP_* variables (tests) only; never a variable that redirects controls.py."""
    env = {k: v for k, v in os.environ.items()
           if k in ("PATH", "HOME") or (k.startswith("LOOP_") and k != "LOOP_DIR" and not k.startswith("LOOP_CONTROLS_"))}
    env.setdefault("PATH", "/usr/bin:/bin")
    return env


class Platform:
    """One platform loop: a repository root with loop/run_loop.sh. Every method only reads."""

    def __init__(self, root, found):
        self.root = os.path.realpath(root)
        self.loop = os.path.join(self.root, "loop")
        self.id = platform_id(self.root)
        self.name = os.path.basename(self.root)
        self.found = list(found)
        self._lock = threading.Lock()
        self._git_dir = None
        self._facts = (0, None, None)  # (time, runner_active, facts)
        self._tree = (None, None, None)  # (version, tree, payload bytes)
        self._avg = (None, None)  # (version, running program's overall averages row)
        self._recs = (None, [])  # (tree version, deduplicated metrics records of every program)
        self._probe = (0, False)  # lib.sh probe result where /proc/locks and .lock.d are missing
        self._series_lock = threading.Lock()
        self._series = collections.OrderedDict()  # (args) -> (moving, time, body bytes), for _series_ver only
        self._series_ver = None
        self._proj = {}  # unit -> (tree version, time, projects-level series)
        self._log = None  # (LogTailSafe of loop.log, typed events so far)
        self._wmark = (None, "")  # (loop.log offset, hash of its wait intervals)
        self.watch = Watch(self)

    # ---- cheap facts -------------------------------------------------------------------------------------
    def git_dir(self):
        if self._git_dir is None:
            out = model._git(self.root, "rev-parse", "--absolute-git-dir")
            self._git_dir = (out or "").strip() or os.path.join(self.root, ".git")
        return self._git_dir

    def runner_active(self, locks=None):
        if loop_os.IS_WINDOWS:  # no /proc/locks, and a lock probe could fool a start.ps1 (WINDOWS § 5.8)
            return _runner_pid_runs(os.path.join(self.loop, ".state", "runner.pid"))
        lock = os.path.join(self.loop, ".lock")
        locks = _proc_lock_keys() if locks is None else locks
        if locks is not None:
            try:
                st = os.stat(lock)
            except OSError:
                return False
            return (os.major(st.st_dev), os.minor(st.st_dev), st.st_ino) in locks
        pid_file = os.path.join(self.loop, ".lock.d", "pid")
        if os.path.exists(pid_file):
            return _pid_runs(pid_file)
        t, v = self._probe
        if time.time() - t >= 10:
            v = S.runner_active(self.loop)
            self._probe = (time.time(), v)
        return v

    def watched_files(self):
        """The fixed file set whose (mtime, size) keys make the tree version (PLAN § 6)."""
        L, g = self.loop, self.git_dir()
        files = [os.path.join(L, n) for n in ("TASKS.md", "PROGRESS.md", "metrics.jsonl", "models.conf", "queue",
                                              "archive", os.path.join(".state", "current"),
                                              os.path.join(".state", "attempts"), os.path.join(".lock.d", "pid"))]
        files += [model.owner_queue_path(L), os.path.join(g, "HEAD"), os.path.join(g, "packed-refs"),
                  os.path.join(g, "loop-stop")]
        try:
            with open(os.path.join(g, "HEAD"), encoding="utf-8") as f:
                head = f.read().strip()
            if head.startswith("ref: refs/"):
                files.append(os.path.join(g, head[5:]))
        except OSError:
            pass
        return files

    def controls_keys(self):
        """{changed-name: stat key} of the files behind the SSE `controls` event (CONTROLS § 9.7)."""
        st = os.path.join(self.loop, ".state")
        keys = {n: _stat_key(os.path.join(st, f)) for n, f in (
            ("overlay", "controls.json"), ("audit", "controls.log"), ("wait", "wait"), ("hold", "owner_hold"),
            ("kill", "owner_kill"), ("upgrade", "owner_upgrade"), ("stop", "owner_stop_after_program"))}
        req = os.path.join(st, "requests")
        try:
            n = sum(1 for e in os.scandir(req) if e.name.endswith(".json"))
        except OSError:
            n = -1
        keys["requests"] = "%s:%d" % (_stat_key(req), n)
        keys["stop"] += "|" + _stat_key(os.path.join(self.git_dir(), "loop-stop"))
        try:
            keys["policy"] = _stat_key(str(kit_controls().policy_path()))
        except Exception:  # no kit controls.py next to the server: no policy to watch
            keys["policy"] = "-"
        return keys

    def tree_version(self, active=None):
        active = self.runner_active() if active is None else active
        keys = [_stat_key(p) for p in self.watched_files()] + ["active=%d" % bool(active)]
        return hashlib.sha1("|".join(keys).encode()).hexdigest()[:16]

    def facts(self, active):
        """lib.sh status_facts without its lock probe, cached 60 s."""
        t, a, f = self._facts
        if f is not None and a == active and time.time() - t < 60:
            return f
        try:
            r = subprocess.run(["bash", "-c", FACTS_SH, "_", S.HERE, "0" if active else "1"], capture_output=True,
                               text=True, errors="replace", timeout=30, env=S.lib_env(self.loop) or None)
            f = dict(line.split(": ", 1) for line in r.stdout.splitlines() if ": " in line)
        except (OSError, subprocess.SubprocessError):
            f = {}
        self._facts = (time.time(), active, f)
        return f

    def log_offset(self):
        """Byte offset just past the last complete line of loop.log."""
        path = os.path.join(self.loop, "loop.log")
        try:
            with open(path, "rb") as f:
                size = f.seek(0, 2)
                start = max(0, size - (64 << 10))
                f.seek(start)
                i = f.read().rfind(b"\n")
        except OSError:
            return 0
        return start + i + 1 if i >= 0 else 0

    def run_script(self, argv, timeout=CHILD_TIMEOUT):
        """One of the platform's own scripts: fixed argv, no shell, cwd = the repository root (CONTROLS § 6.8).
        Returns (rc, stdout, stderr); raises ChildFailed(504) past the timeout, ChildFailed(503) when every
        child slot stays busy for CHILD_WAIT seconds."""
        return run_child(argv, self.root, timeout, "could not run the platform's script")

    def controls_argv(self, actor, *args):
        head = [sys.executable, "-B", os.path.join(self.loop, "controls.py"), "--loop-dir", self.loop]
        if actor:
            head += ["--source", "web", "--actor", actor]
        return head + list(args)

    def clean(self, text):
        """Child output for the page: no repository or state path, at most OUTPUT_MAX characters."""
        text = (text or "").replace(self.root, "<repo>").replace(state_dir(), "<state>")
        return text[:OUTPUT_MAX]

    def summary(self, locks=None):
        """The /api/platforms row: cheap reads only (no collect())."""
        active = self.runner_active(locks)
        slug, steps = S.parse_tasks(os.path.join(self.loop, "TASKS.md"))
        step = None
        if active:
            cur = S.read_kv(os.path.join(self.loop, ".state", "current")) or {}
            step = cur.get("step") if cur.get("program") == slug else None
        kit = kit_gate(self.loop)[0]
        return {"id": self.id, "name": self.name, "root": self.root, "found": self.found, "runner_active": active,
                "program": slug if steps else None, "step": step, "steps_done": sum(1 for s in steps if s["done"]),
                "steps_total": len(steps), "kit_version": kit}

    # ---- figures -----------------------------------------------------------------------------------------
    def status(self, active, now=None):
        return S.collect(self.loop, now=now, runner_active=active, facts=self.facts(active))

    def snapshot(self):
        active = self.runner_active()
        st = self.status(active) or {}
        snap = {k: st.get(k) for k in SNAPSHOT_KEYS}
        if isinstance(snap["build"], dict):
            snap["build"] = {k: v for k, v in snap["build"].items() if k != "programs"}
        snap["runner_active"] = active
        version = self.tree_version(active)
        snap["avg"] = self._avg[1] if self._avg[0] == version else None
        snap["plan"] = D.read_plan_usage()
        snap["tokens"] = token_panel(self.records(version), st, snap["plan"], st.get("generated") or int(time.time()))
        snap["tree_version"] = version
        snap["log_offset"] = self.log_offset()
        return snap

    def records(self, version):
        """Every metrics record (active + archived programs), deduplicated as kit/dashboard.py does; cached per
        tree version (metrics.jsonl and archive/ are in the watched set)."""
        if self._recs[0] == version:
            return self._recs[1]
        rows, seen = [], set()
        for path in [os.path.join(self.loop, "metrics.jsonl")] + sorted(glob.glob(os.path.join(self.loop, "archive", "*", "metrics.jsonl"))):
            try:
                f = open(path, encoding="utf-8")
            except OSError:
                continue
            with f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(r, dict) or (r.get("kind") and r.get("kind") not in S.lm.SPEND_KINDS):
                        continue
                    kind = r.get("kind")  # kind: verify = a verifier session (FEATURES § 2.5), keyed apart
                    key = (kind, r.get("session_id"), r.get("step"), r.get("started"), r.get("ended") if kind else None)
                    if key not in seen:
                        seen.add(key)
                        rows.append(r)
        self._recs = (version, rows)
        return rows

    def tree(self):
        """(version, tree dict, JSON bytes), rebuilt only when the version changed."""
        with self._lock:
            active = self.runner_active()
            version = self.tree_version(active)
            if self._tree[0] == version:
                return self._tree
            now = int(time.time())
            st = self.status(active, now) or {}
            tree = model.build_tree(self.loop, runner_active=active, now=now)
            aggs = model.aggregates(tree, self.loop, now=now,
                                    projected_finish=(st.get("build") or {}).get("projected_finish"), status=st)
            programs = []
            for p in tree["programs"]:
                phases = [{"key": ph["key"], "name": ph["name"], "context": ph["context"],
                           "steps": [[(s.get(f) or "")[:NAME_MAX] if f == "name" else s.get(f) for f in STEP_FIELDS]
                                     for s in ph["steps"]]} for ph in p["phases"]]
                programs.append({"key": p["key"], "slug": p["slug"], "state": p["state"], "title": p["title"],
                                 "figures": p["figures"], "phases": phases})
            wire = {"version": version, "prefix": tree["prefix"], "step_fields": list(STEP_FIELDS),
                    "programs": programs, "owner_queue": model.owner_queue(self.loop)[-200:], "status": {k: v for k, v in st.items() if k not in SNAPSHOT_KEYS or k == "build"},
                    "aggregates": aggs}
            self._tree = (version, tree, json.dumps(wire, separators=(",", ":")).encode())
            self._avg = (version, (aggs.get("running") or {}).get("overall"))
            return self._tree

    # ---- chart series (CHARTS § 5) ----------------------------------------------------------------------
    def log_events(self):
        """Typed loop.log events, read incrementally: each call parses only the bytes added since the last one
        (a shrunk log starts again); at most LOG_EVENTS_MAX newest kept."""
        path = os.path.join(self.loop, "loop.log")
        with self._series_lock:
            try:
                size = os.path.getsize(path)
            except OSError:
                size = 0
            if self._log is None or size < self._log[0].offset:
                self._log = (LogTailSafe(path), [])
            tail, events = self._log
            while True:
                off = tail.offset
                events += tail.poll()
                if tail.offset == off:
                    break
            if len(events) > LOG_EVENTS_MAX:
                del events[:len(events) - LOG_EVENTS_MAX]
            return list(events)

    def waits_mark(self):
        """Short hash of the wait intervals in loop.log (CHARTS § 4.8). loop.log is not in the tree version, so
        the series and timeline routes add this to their ETag and cache key; recomputed only when the log grew."""
        events = self.log_events()
        with self._series_lock:
            off = self._log[0].offset
            if self._wmark[0] == off:
                return self._wmark[1]
        ws = model.waits(events, int(time.time()))
        key = "|".join("%s:%s:%s" % (w["kind"], w["from"], "open" if w["open"] else w["to"]) for w in ws)
        self._wmark = (off, hashlib.sha1(key.encode()).hexdigest()[:8])
        return self._wmark[1]

    def answer(self, args, make):
        """(tree version, JSON bytes) of a series-route answer: the LRU per (tree version, args); `make(version,
        tree)` returns (answer dict, moving), and a moving answer (projection or running step) lives SERIES_TTL s."""
        args = tuple(args)
        version, tree, _ = self.tree()
        with self._series_lock:
            if self._series_ver != version:
                self._series.clear()
                self._series_ver = version
            hit = self._series.get(args)
            if hit and (not hit[0] or time.time() - hit[1] < SERIES_TTL):
                self._series.move_to_end(args)
                return version, hit[2]
        obj, moving = make(version, tree)
        body = json.dumps(obj, separators=(",", ":")).encode()
        with self._series_lock:
            if self._series_ver == version:
                self._series[args] = (moving, time.time(), body)
                self._series.move_to_end(args)
                while len(self._series) > SERIES_LRU:
                    self._series.popitem(last=False)
        return version, body

    def series(self, version, tree, level, key, unit, lo, hi, n):
        now = int(time.time())
        try:
            d = model.series_payload(tree, level, key, unit, now, model.current_attempt(self.loop, tree))
        except KeyError:
            raise NotFound("unknown key")
        except ValueError:
            raise BadRequest("bad level or unit")
        model.decimate_payload(d, n, lo, hi)
        d.update(version=version, platform=self.name, waits=model.waits(self.log_events(), now, lo, hi))
        return d, bool(d.get("running") or any(s.get("projection") for s in d.get("series", [])))

    def timeline(self, version, tree, key, lo, hi):
        now = int(time.time())
        try:
            d = model.timeline_payload(self.loop, tree, key, events=self.log_events(), now=now, lo=lo, hi=hi)
        except KeyError:
            raise NotFound("unknown key")
        d.update(version=version, platform=self.name, **{"from": lo, "to": hi})
        return d, any(a[2] is None for a in d["attempts"])

    def project_series(self, unit):
        """(tree version, this platform's projects-level series), cached per (version, unit); one with a
        projection is rebuilt after SERIES_TTL s."""
        version, tree, _ = self.tree()
        with self._series_lock:
            hit = self._proj.get(unit)
            if hit and hit[0] == version and (not hit[2]["projection"] or time.time() - hit[1] < SERIES_TTL):
                return version, dict(hit[2])
        s = model.project_series(tree, self.id, self.name, unit, int(time.time()), model.current_attempt(self.loop, tree))
        with self._series_lock:
            self._proj[unit] = (version, time.time(), s)
        return version, dict(s)  # decimation replaces the copy's lists, never the cached ones

    def log(self, n):
        return {"events": model.last_events(os.path.join(self.loop, "loop.log"), n), "offset": self.log_offset()}

    def tasks_path(self, key):
        if key.startswith("a:"):
            return os.path.join(self.loop, "archive", key[2:], "TASKS.md")
        if key.startswith("q:"):
            return os.path.join(self.loop, "queue", key[2:] + ".md")
        return os.path.join(self.loop, "TASKS.md")

    def step(self, program_key, step_id):
        _, tree, _ = self.tree()
        prog = next((p for p in tree["programs"] if p["key"] == program_key), None)
        if prog is None:
            raise NotFound("unknown program")
        skey = "%s/%s" % (program_key, step_id)
        row = next((s for ph in prog["phases"] for s in ph["steps"] if s["key"] == skey), None)
        if row is None:
            raise NotFound("unknown step")
        # the key came from the tree (archive dir names, queue file names), never from the request
        lines, inside = [], False
        for line in model._read_lines(self.tasks_path(prog["key"])):
            m = STEP_LINE_RE.match(line)
            if m:
                inside = m.group(1) == step_id
                if inside:
                    lines.append(line)
                continue
            if inside and line.startswith("  "):
                lines.append(line)
            else:
                inside = False
        commits = model.map_commits(model.git_commits(self.root), tree["programs"]).get(skey, [])
        return {"program": program_key, "step": step_id, "row": row, "text": "\n".join(lines),
                "progress": model.program_progress(self.loop, prog).get(skey, []),
                "commits": [{"sha": c["sha"], "time": c["t"], "subject": c["subject"]} for c in commits]}


def _json(obj):
    return json.dumps(obj, separators=(",", ":"))


class Client:
    """One SSE connection: the watcher queues (event, data JSON); the handler thread writes them."""

    def __init__(self):
        self.q = queue.Queue(maxsize=CLIENT_QUEUE)
        self.alive = True

    def put(self, event, data):
        try:
            self.q.put_nowait((event, data))
        except queue.Full:  # too far behind: drop it, the browser reconnects
            self.alive = False


class Watch:
    """The change watcher of one platform (PLAN § 6). tick() runs every TICK s only while clients exist: it stats
    the fixed file set, debounces a change, then reads new loop.log lines (`log`), recomputes the snapshot
    (`snapshot`) and, when the tree version moved, rebuilds the tree (`tree`). Nothing is opened while the
    (mtime, size) keys stay the same."""

    def __init__(self, plat):
        self.plat = plat
        self.clients = set()
        self.recomputes = 0
        self.keys = self.log_key = self.tail = self.last = self.version = None
        self.ctl = {}

    def log_path(self):
        return os.path.join(self.plat.loop, "loop.log")

    def state(self, locks=None):
        active = self.plat.runner_active(locks)
        files = self.plat.watched_files() + [D.PLAN_FILE]
        return (tuple(_stat_key(f) for f in files), active), _stat_key(self.log_path())

    def start(self, snap):
        """Baseline at the first client: the keys now, the log tail at the snapshot's offset."""
        self.keys, self.log_key = self.state()
        self.ctl = self.plat.controls_keys()
        self.tail = LogTailSafe(self.log_path(), offset=snap.get("log_offset") or 0)
        try:
            last = model.last_events(self.log_path(), 1)
            self.tail.program = last[-1]["program"] if last else None
        except (OSError, ValueError):
            pass
        self.last, self.version = self._strip(snap), snap.get("tree_version")

    @staticmethod
    def _strip(snap):
        return _json({k: v for k, v in snap.items() if k != "generated"})

    def broadcast(self, event, data):
        for c in list(self.clients):
            c.put(event, data)

    def controls_tick(self):
        """Sends `controls` {changed, t} when a controls file moved; the event carries no values (§ 9.7)."""
        ctl = self.plat.controls_keys()
        changed = [n for n in ctl if ctl[n] != self.ctl.get(n)]
        self.ctl = ctl
        if changed:
            self.broadcast("controls", _json({"changed": changed, "t": int(time.time())}))
        return bool(changed)

    def tick(self, locks=None):
        sent = self.controls_tick()
        keys, log_key = self.state(locks)
        if keys == self.keys and log_key == self.log_key:
            return sent
        quiet = start = time.monotonic()
        while time.monotonic() - start < DEBOUNCE_CAP:  # wait for DEBOUNCE_QUIET s without a further change
            time.sleep(0.1)
            now = self.state()
            if now != (keys, log_key):
                keys, log_key = now
                quiet = time.monotonic()
            elif time.monotonic() - quiet >= DEBOUNCE_QUIET:
                break
        recompute = keys != self.keys
        if log_key != self.log_key:
            try:
                events = self.tail.poll()
            except (OSError, ValueError, OverflowError):
                events = []
            if events:
                self.broadcast("log", _json({"offset": self.tail.offset, "events": events}))
                recompute = recompute or any(e.get("t") for e in events)
        self.keys, self.log_key = keys, log_key
        if not recompute:
            return False
        self.recomputes += 1
        version = self.plat.tree_version(keys[1])
        if version != self.version:
            self.plat.tree()  # fills snapshot["avg"] for the new version
        snap = self.plat.snapshot()
        body = self._strip(snap)
        if body != self.last:
            self.last = body
            self.broadcast("snapshot", _json(snap))
        if snap.get("tree_version") != self.version:
            self.version = snap.get("tree_version")
            self.broadcast("tree", _json({"version": self.version}))
        return True


class Hub:
    """One thread for every watched platform: ticks each with clients every TICK s (one /proc/locks read per
    tick), rediscovers platforms every REDISCOVER_LIVE s, and exits when no client is left."""

    def __init__(self, registry):
        self.registry = registry
        self.lock = threading.Lock()
        self.watched = {}  # platform id -> Platform with clients
        self.thread = None
        self.closing = threading.Event()
        self._disc = time.time()

    def running(self):
        t = self.thread
        return t is not None and t.is_alive()

    def add(self, plat, client, snap):
        with self.lock:
            if not plat.watch.clients:
                plat.watch.start(snap)
            plat.watch.clients = plat.watch.clients | {client}  # copy on write: broadcast iterates freely
            self.watched[plat.id] = plat
            if not self.running():
                self._disc = time.time()
                self.thread = threading.Thread(target=self.run, name="loop-web-watch", daemon=True)
                self.thread.start()

    def remove(self, plat, client):
        with self.lock:
            plat.watch.clients = plat.watch.clients - {client}
            if not plat.watch.clients:
                self.watched.pop(plat.id, None)

    def close(self):
        self.closing.set()

    def run(self):
        while not self.closing.is_set():
            with self.lock:
                for pid, plat in list(self.watched.items()):  # drop clients that fell behind
                    plat.watch.clients = {c for c in plat.watch.clients if c.alive}
                    if not plat.watch.clients:
                        del self.watched[pid]
                plats = list(self.watched.values())
                if not plats:
                    self.thread = None
                    return
            locks = _proc_lock_keys()
            for plat in plats:
                try:
                    plat.watch.tick(locks)
                except Exception:  # one bad platform or file must not stop the others
                    pass
            if time.time() - self._disc >= REDISCOVER_LIVE:
                self._disc = time.time()
                self.rediscover(plats)
            self.closing.wait(TICK)

    def rediscover(self, plats):
        try:
            before = sorted(self.registry.platforms)
            found = self.registry.refresh(force=True)
            if sorted(found) == before:
                return
            locks = _proc_lock_keys()
            data = _json([p.summary(locks) for p in sorted(found.values(), key=lambda p: p.name)])
        except Exception:
            return
        for plat in plats:
            plat.watch.broadcast("platforms", data)


class Registry:
    """Platforms by id. `roots` (tests, --root) fixes the list; otherwise discovery (PLAN § 4) runs at most
    once per 10 s."""

    def __init__(self, roots=None):
        self.fixed = [os.path.realpath(r) for r in roots] if roots else None
        self.platforms = {}
        self._at = 0
        self._lock = threading.Lock()

    def discover(self):
        if self.fixed is not None:
            return {r: ["arg"] for r in self.fixed if is_platform(r)}
        found = {}

        def add(root, how):
            if is_platform(root):
                found.setdefault(os.path.realpath(root), set()).add(how)

        if loop_os.IS_WINDOWS:  # no tmux or crontab: the autostart scheduled tasks name their roots
            for root in task_roots(_run(["powershell", "-NoProfile", "-NonInteractive", "-Command", TASKS_PS])):
                add(root, "task")
        else:
            for root in tmux_roots(_run(["tmux", "list-sessions", "-F", "#{session_name}\t#{session_path}"])):
                add(root, "tmux")
            for root in cron_roots(_run(["crontab", "-l"])):
                add(root, "cron")
        scripts = ("run_loop.sh", "run_loop.ps1") if loop_os.IS_WINDOWS else ("run_loop.sh",)
        for base in loop_config.web_roots():
            for pat in ("*", os.path.join("*", "*")):
                for script in scripts:
                    for rl in sorted(glob.glob(os.path.join(base, pat, "loop", script))):
                        add(os.path.dirname(os.path.dirname(rl)), "scan")
        return {r: sorted(h) for r, h in found.items()}

    def refresh(self, force=False):
        with self._lock:
            if not force and self.platforms and time.time() - self._at < DISCOVER_EVERY:
                return self.platforms
            plats = {pid: p for pid, p in self.platforms.items() if p.watch.clients}  # kept while watched
            for root, how in self.discover().items():
                pid = platform_id(root)
                old = self.platforms.get(pid)
                if old is not None and old.root == root:
                    old.found = sorted(set(how))
                    plats[pid] = old
                else:
                    plats[pid] = Platform(root, sorted(set(how)))
            self.platforms, self._at = plats, time.time()
            return plats

    def get(self, pid):
        if not isinstance(pid, str) or not ID_RE.match(pid):
            raise NotFound("unknown platform")
        p = self.platforms.get(pid) or self.refresh(force=pid not in self.platforms).get(pid)
        if p is None:
            raise NotFound("unknown platform")
        return p


def write_token(path, token):
    """Write `token` to `path` atomically; the file never exists with a mode wider than 0600."""
    tmp = os.path.join(os.path.dirname(path), ".token.%d.tmp" % os.getpid())
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | loop_os.O_BINARY, 0o600)
    try:
        if loop_os.IS_WINDOWS:  # owner-only ACL on the still empty file; a rename keeps it (WINDOWS § 5.2)
            os.close(fd)
            fd = None
            if not restrict_acl(tmp):
                raise OSError("icacls could not restrict %s to the current user" % tmp)
            fd = os.open(tmp, os.O_WRONLY | os.O_TRUNC | loop_os.O_BINARY)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            fd = None
            f.write(token + "\n")
        loop_os.replace(tmp, path)
    except BaseException:
        if fd is not None:
            os.close(fd)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def restrict_acl(path):
    """Windows: only the current user may read or write PATH (inheritance removed, one grant), via icacls."""
    try:
        r = subprocess.run(["icacls", path, "/inheritance:r", "/grant:r", "%s:(R,W)" % loop_os.user_name()],
                           capture_output=True, text=True, errors="replace", timeout=20, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def read_token(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip() or None
    except OSError:
        return None


def new_token():
    return secrets.token_urlsafe(32)


class Auth:
    """The write token in memory, its file (None = in memory only) and the bad-token lock-out."""

    def __init__(self, token, path=None, clock=time.monotonic):
        self._token = token
        self.path = path
        self.clock = clock
        self._bad = collections.deque()
        self._locked_until = None
        self._lock = threading.Lock()

    def locked(self):
        with self._lock:
            if self._locked_until is None:
                return False
            if self.clock() < self._locked_until:
                return True
            self._locked_until = None
            return False

    def check(self, given):
        """Whether `given` is the token; a bad one counts toward the lock-out."""
        with self._lock:
            good = given is not None and hmac.compare_digest(given.encode("utf-8", "surrogateescape"),
                                                             self._token.encode("utf-8"))
            if good:
                return True
            now = self.clock()
            self._bad.append(now)
            while self._bad and self._bad[0] <= now - BAD_TOKEN_WINDOW:
                self._bad.popleft()
            if len(self._bad) >= BAD_TOKEN_LIMIT:
                self._locked_until = now + LOCKOUT
                self._bad.clear()
            return False

    def actor(self):
        """The audit actor of this token, `web:<first 6 hex of sha256(token)>` (never the token itself)."""
        with self._lock:
            return "web:" + hashlib.sha256(self._token.encode("utf-8")).hexdigest()[:6]

    def rotate(self):
        """A new token: written to the file first (when there is one), then swapped in memory."""
        with self._lock:
            token = new_token()
            if self.path:
                write_token(self.path, token)
            self._token = token
            return token


class Handler(BaseHTTPRequestHandler):
    server_version = "loop-web"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # quiet: the launcher's log keeps errors only
        pass

    # ---- responses ---------------------------------------------------------------------------------------
    def send(self, code, body=b"", ctype="application/json; charset=utf-8", headers=(), api=True):
        gz = (len(body) > GZIP_MIN and "gzip" in (self.headers.get("Accept-Encoding") or ""))
        if gz:
            body = gzip.compress(body, 6)
        self.send_response(code)
        for k, v in SECURITY_HEADERS:
            self.send_header(k, v)
        for k, v in headers:
            self.send_header(k, v)
        if api:
            self.send_header("Cache-Control", "no-store")
        if code != 304:
            self.send_header("Content-Type", ctype)
            if gz:
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD" and code != 304:
            self.wfile.write(body)

    def send_json(self, obj, headers=()):
        self.send(200, json.dumps(obj, separators=(",", ":")).encode(), headers=headers)

    def error(self, code, msg, headers=()):
        self.send(code, json.dumps({"error": msg}).encode(), headers=headers)

    def reject_method(self):
        self.close_connection = True
        self.error(405, "method not allowed", headers=(("Allow", "GET, HEAD"),))

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_TRACE = do_CONNECT = reject_method

    def post_error(self, code, msg, field=None):
        self.send(code, json.dumps({"ok": False, "error": msg, "field": field}).encode())

    def do_POST(self):
        """Writes: every check of CONTROLS § 6.6, in order, before the body is parsed."""
        auth = getattr(self.server, "auth", None)
        route = POST_ROUTES.get(urlsplit(self.path).path) if auth is not None else None
        if route is None:
            return self.reject_method()
        self.close_connection = True  # until the body has been read
        if not self.host_ok():
            return self.post_error(403, "forbidden host")
        port = self.server.server_address[1]
        origins = self.headers.get_all("Origin") or []
        if len(origins) != 1 or origins[0] not in ("http://127.0.0.1:%d" % port, "http://localhost:%d" % port):
            return self.post_error(403, "forbidden origin")
        ctypes = self.headers.get_all("Content-Type") or []
        if len(ctypes) != 1 or not JSON_CT_RE.match(ctypes[0].strip()):
            return self.post_error(415, "content type must be application/json")
        if self.headers.get_all("Transfer-Encoding"):
            return self.post_error(400, "transfer encoding not allowed")
        lengths = self.headers.get_all("Content-Length") or []
        if not lengths:
            return self.post_error(411, "content length required")
        if len(lengths) != 1 or not re.match(r"^[0-9]{1,9}$", lengths[0].strip()):
            return self.post_error(400, "bad content length")
        n = int(lengths[0])
        if n > POST_MAX:
            return self.post_error(413, "body larger than %d bytes" % POST_MAX)
        try:
            body = self.rfile.read(n)
        except OSError:
            return
        if len(body) != n:
            return
        self.close_connection = False
        if auth.locked():
            self.close_connection = True
            return self.post_error(429, "too many bad tokens; try again in a minute")
        tokens = self.headers.get_all("X-Loop-Token") or []
        if urlsplit(self.path).path not in POST_NO_TOKEN and not auth.check(tokens[0] if len(tokens) == 1 else None):
            self.close_connection = True
            return self.post_error(403, "forbidden")
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return self.post_error(400, "body is not valid JSON")
        if not isinstance(data, dict):
            return self.post_error(400, "body must be a JSON object")
        try:
            route(self, data)
        except BadRequest as e:
            self.post_error(400, str(e), getattr(e, "field", None))
        except NotFound as e:
            self.post_error(404, str(e))
        except Conflict as e:
            self.post_error(409, str(e))
        except ChildFailed as e:
            self.post_error(e.code, str(e))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:  # never leak a trace, a path or a token
            self.post_error(500, "internal error")

    def api_token_rotate(self, data):
        self.send_json({"ok": True, "token": self.server.auth.rotate()})

    # ---- controls (CONTROLS §§ 8, 9) ---------------------------------------------------------------------
    def api_controls(self, q):
        """GET: the controls view of one platform. 3.7: its own `controls.py show --json --full`; older kits:
        a view the server builds itself (catalogue [], the three gated actions)."""
        plat = self.platform(q)
        ver, full = kit_gate(plat.loop)
        read_only = getattr(self.server, "auth", None) is None
        if read_only:
            caps = {"full": False, "actions": [], "reason": "server is read-only"}
        elif full:
            caps = {"full": True, "actions": list(FULL_ACTIONS), "reason": None}
        else:
            caps = {"full": False, "actions": list(OLD_ACTIONS), "reason": needs_kit(ver)}
        if full:
            rc, out, err = plat.run_script(plat.controls_argv(None, "show", "--json", "--full"), SHOW_TIMEOUT)
            try:
                view = json.loads(out) if rc == 0 else None
            except ValueError:
                view = None
            if not isinstance(view, dict):
                raise ChildFailed(500, plat.clean(err).strip() or "controls.py show failed")
        else:
            view = old_kit_view(plat)
        view.update(platform=plat.id, kit_version=ver, server={"read_only": read_only}, capabilities=caps)
        self.send_json(view)

    def api_undo_plan(self, q):
        """GET /api/undo-plan?p=<id>&step=<id>: the platform's own `controls.py undo-plan --json` (FEATURES § 4.5),
        the dry run the "Undo step…" dialog lists; no token, nothing written."""
        plat = self.platform(q)
        step = one(q, "step")
        if not step or not CTL_STEP_RE.match(step):
            raise BadRequest("bad step")
        ver, full = kit_gate(plat.loop)
        if not full:
            raise Conflict(needs_kit(ver))
        rc, out, err = plat.run_script(plat.controls_argv(None, "undo-plan", "--step=" + step, "--json"), SHOW_TIMEOUT)
        try:
            view = json.loads(out) if rc == 0 else None
        except ValueError:
            view = None
        if not isinstance(view, dict):
            msg = plat.clean((err or "").strip().splitlines()[-1] if (err or "").strip() else "")
            if rc == 2 and "invalid choice" in msg:
                raise Conflict("this platform's kit has no undo step (needs kit 4.0)")
            raise ChildFailed(500, msg or "controls.py undo-plan failed")
        for k in ("refusals", "warnings"):
            for r in view.get(k) or []:
                if isinstance(r, dict):
                    r["text"] = plat.clean(str(r.get("text", "")))
        self.send_json(view)

    # ---- machine policy and what-if (CONTROLS §§ 9.4, 9.5) ------------------------------------------------
    def policy_view(self):
        """GET /api/policy body: the policy (read here, never a path), the platforms' ranks, slots and log."""
        C = kit_controls()
        pol, err, _ = C.read_policy()
        sd = C.slots_dir()
        locks = _proc_lock_keys()
        busy = 0
        for i in range(1, C.POLICY_MAX_WORKERS + 1):
            lock = os.path.join(sd, "slot-%d.lock" % i)
            try:
                st = os.stat(lock)
                held = locks is not None and (os.major(st.st_dev), os.minor(st.st_dev), st.st_ino) in locks
            except OSError:
                held = False
            busy += bool(held or _pid_runs(os.path.join(sd, "slot-%d.d" % i, "pid")))
        prio = pol.get("priority") or []
        now = time.time()
        plats = []
        for pid, plat in sorted(self.server.registry.refresh().items()):
            ver, full = kit_gate(plat.loop)
            hb = os.path.join(sd, "waiting", pid)
            try:
                waiting = full and now - os.stat(hb).st_mtime <= SLOT_FRESH
            except OSError:
                waiting = False
            active = plat.runner_active(locks)
            plats.append({"id": pid, "name": os.path.basename(plat.root), "kit_version": ver, "bound": full,
                          "rank": prio.index(pid) if pid in prio else None, "waiting": bool(waiting),
                          "holds_slot": bool(full and active and pol.get("max_active_workers")
                                             and os.path.exists(os.path.join(plat.loop, ".state", "current"))
                                             and not waiting)})
        default = os.path.realpath(str(loop_config.kit_home() / "policy.json"))
        return {"policy": pol, "valid": err is None, "error": "invalid policy file: no limits" if err else None,
                "path_is_default": os.path.realpath(str(C.policy_path())) == default, "platforms": plats,
                "slots": {"max": pol.get("max_active_workers") or 0, "busy": busy},
                "log": C.read_policy_log(20)}

    def api_policy(self, q):
        self.send_json(self.policy_view())

    def api_policy_post(self, data):
        """POST /api/policy {"set": {...partial...}}: the kit's own controls.py next to the server (§ 9.4)."""
        changes = data.get("set")
        if not isinstance(changes, dict) or not changes:
            raise field_error("set must be a non-empty object", "set")
        C = kit_controls()
        for k, v in changes.items():
            if k not in ("max_active_workers", "priority", "plan_guard"):
                raise field_error("unknown policy key %s" % str(k)[:40], "set")
        text = json.dumps(changes)
        if len(text) > CTL_VALUE_MAX * 8:
            raise field_error("policy change too large", "set")
        argv = [sys.executable, "-B", C.__file__, "--source", "web", "--actor", self.server.auth.actor(),
                "policy", "set", "--object", text]
        rc, out, err = run_child(argv, os.path.dirname(C.__file__), CHILD_TIMEOUT, "could not run controls.py")
        if rc != 0:
            last = (err or out).strip().splitlines()
            msg = last[-1] if last else "refused"
            msg = msg[len("controls: "):] if msg.startswith("controls: ") else msg
            msg = msg.replace(str(C.policy_path()), "<policy>").replace(state_dir(), "<state>")[:OUTPUT_MAX]
            if rc == 2:
                raise BadRequest(msg)
            raise ChildFailed(500, msg)
        self.send_json(self.policy_view())

    def api_whatif(self, data):
        """POST /api/whatif: the platform's own `controls.py whatif`; no token, nothing written (§ 9.5)."""
        plat, ver, full = self.write_platform(data)
        if not full:
            raise Conflict(needs_kit(ver))
        prop = {}
        values = data.get("values") or {}
        if not isinstance(values, dict) or len(values) > 100:
            raise field_error("values must be an object", "values")
        for k, v in values.items():
            if not CTL_KEY_RE.match(k):
                raise field_error("bad key", "values")
            if not isinstance(v, (str, int, float)) or isinstance(v, bool) or len(str(v)) > CTL_VALUE_MAX:
                raise field_error("bad value for %s" % k, k)
        prop["values"] = {k: str(v) for k, v in values.items()}
        unset = data.get("unset") or []
        if not isinstance(unset, list) or len(unset) > 100 or \
                not all(isinstance(k, str) and CTL_KEY_RE.match(k) for k in unset):
            raise field_error("unset must be a list of keys", "unset")
        prop["unset"] = unset
        preset = data.get("preset")
        if preset is not None:
            prop["preset"] = ctl_match(preset, CTL_PRESET_RE, "preset")
        ov = data.get("overrides") or {}
        if not isinstance(ov, dict) or len(ov) > 200:
            raise field_error("overrides must be an object", "overrides")
        for t, r in ov.items():
            if not (CTL_STEP_RE.match(t) or CTL_PHASE_RE.match(t)):
                raise field_error("bad step or phase id", "overrides")
            if r is not None and not (isinstance(r, str) and CTL_RUNG_RE.match(r)):
                raise field_error("bad rung for %s" % t, t)
        prop["overrides"] = ov
        path = write_temp_text(json.dumps(prop))
        try:
            rc, out, err = plat.run_script(plat.controls_argv(None, "whatif", "--json", path))
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
        try:
            view = json.loads(out) if rc == 0 else None
        except ValueError:
            view = None
        if not isinstance(view, dict):
            msg = plat.clean((err or "").strip().splitlines()[-1] if (err or "").strip() else "")
            msg = msg[len("controls: "):] if msg.startswith("controls: ") else msg
            if rc == 2:
                raise BadRequest(msg or "refused")
            raise ChildFailed(500, msg or "controls.py whatif failed")
        view["warnings"] = [plat.clean(w) for w in view.get("warnings") or []]
        self.send_json(view)

    def write_platform(self, data):
        pid = data.get("p")
        if not isinstance(pid, str):
            raise field_error("missing p", "p")
        plat = self.server.registry.get(pid)
        ver, full = kit_gate(plat.loop)
        return plat, ver, full

    def run_controls(self, plat, *args):
        rc, out, err = plat.run_script(plat.controls_argv(self.server.auth.actor(), *args))
        if rc == 0:
            return out
        msg = plat.clean((err or out).strip().splitlines()[-1] if (err or out).strip() else "")
        msg = msg[len("controls: "):] if msg.startswith("controls: ") else msg
        if rc == 3:
            raise Conflict(msg or "refused")
        if rc == 2:
            raise BadRequest(msg or "refused")
        raise ChildFailed(500, msg or "controls.py failed (exit %d)" % rc)

    def api_control(self, data):
        """POST /api/control: overlay changes through the platform's own controls.py (§ 9.2)."""
        plat, ver, full = self.write_platform(data)
        op = data.get("op")
        if op not in ("set", "unset", "reset", "preset", "undo", "override"):
            raise field_error("bad op", "op")
        if not full:
            raise Conflict(needs_kit(ver))
        if op == "set":
            args = ["set", "--", ctl_key(data), ctl_text(data.get("value"), "value", CTL_VALUE_MAX, empty=True)]
        elif op == "unset":
            args = ["unset", "--", ctl_key(data)]
        elif op in ("reset", "undo"):
            args = [op]
        elif op == "preset":
            verb = data.get("verb")
            if verb not in ("apply", "save", "delete"):
                raise field_error("bad verb", "verb")
            args = ["preset", verb, "--", ctl_match(data.get("name"), CTL_PRESET_RE, "name")]
        else:
            verb = data.get("verb")
            if verb == "clear" and data.get("all") is True:
                args = ["override", "clear", "--all"]
            elif verb in ("set", "clear"):
                target = data.get("target")
                if not (isinstance(target, str) and (CTL_STEP_RE.match(target) or CTL_PHASE_RE.match(target))):
                    raise field_error("bad target", "target")
                args = ["override", verb, "--program=" + ctl_match(data.get("program"), CTL_SLUG_RE, "program"),
                        "--target=" + target]
                if verb == "set":
                    args.append("--rung=" + ctl_match(data.get("rung"), CTL_RUNG_RE, "rung"))
            else:
                raise field_error("bad verb", "verb")
        out = self.run_controls(plat, *args)
        last = None
        try:
            rows = json.loads(plat.run_script(plat.controls_argv(None, "log", "--n", "1", "--json"),
                                              SHOW_TIMEOUT)[1])
            last = rows[-1] if rows else None
        except (ValueError, ChildFailed, IndexError, TypeError):
            pass
        self.send_json({"ok": True, "result": "done", "output": plat.clean(out), "audit": last})

    def api_action(self, data):
        """POST /api/action: runner, task, queue and request actions (§ 9.3)."""
        plat, ver, full = self.write_platform(data)
        action = data.get("action")
        if action not in FULL_ACTIONS:
            raise field_error("unknown action", "action")
        args = data.get("args")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise field_error("args must be an object", "args")
        if not full and action not in OLD_ACTIONS:
            raise Conflict(needs_kit(ver))
        confirm = data.get("confirm")
        if action in ("kill", "defer", "undo-step"):
            step = ctl_match(args.get("step"), CTL_STEP_RE, "step")
            if confirm != step:
                raise field_error("type the step id to confirm", "confirm")
        if action == "queue-remove":
            entry = ctl_match(args.get("entry"), CTL_ENTRY_RE, "entry")
            slug = re.sub(r"^[0-9]+-", "", entry[:-3] if entry.endswith(".md") else entry)
            if confirm not in (entry, slug):
                raise field_error("type the program slug to confirm", "confirm")
        script = lambda name: os.path.join(plat.loop, name)  # noqa: E731
        if action == "stop":
            return self.send_script(plat, [script("start.sh"), "--stop"])
        if action == "resume":
            if full:
                self.run_controls(plat, "resume")
            return self.send_script(plat, [script("start.sh")])
        if action == "autostart":
            state = args.get("state")
            if state not in ("on", "off"):
                raise field_error("state must be on or off", "state")
            if not os.path.isfile(script("autostart.sh")):
                raise Conflict("this platform has no loop/autostart.sh")
            return self.send_script(plat, [script("autostart.sh"), "enable" if state == "on" else "disable"])
        if action in REQUEST_ACTIONS:
            return self.request_action(plat, action, args)
        if action == "stop-after-program":
            if args.get("cancel") is True:
                cli = ["stop-after-program", "--cancel"]
            else:
                prog = args.get("program", "current")
                if prog != "current":
                    ctl_match(prog, CTL_SLUG_RE, "program")
                cli = ["stop-after-program", "--program=" + prog]
                stay = args.get("stay", False)
                if not isinstance(stay, bool):
                    raise field_error("stay must be true or false", "stay")
                if stay:
                    cli.append("--stay")
        elif action == "pause":
            forms = [k for k in ("until", "hours", "indefinite") if args.get(k) not in (None, False)]
            if len(forms) != 1:
                raise field_error("give exactly one of until, hours or indefinite", "args")
            if forms[0] == "until":
                cli = ["pause", "--until=" + ctl_match(str(args["until"]), CTL_UNTIL_RE, "until")]
            elif forms[0] == "hours":
                cli = ["pause", "--hours=" + ctl_match(str(args["hours"]), CTL_HOURS_RE, "hours")]
            elif args["indefinite"] is True:
                cli = ["pause", "--indefinite"]
            else:
                raise field_error("indefinite must be true", "indefinite")
            cli.append("--reason=" + ctl_text(args.get("reason", ""), "reason", 120, empty=True))
        elif action == "release":
            cli = ["release"]
        elif action == "kill":
            mode = args.get("mode")
            if mode not in ("retry", "escalate", "defer", "stop"):
                raise field_error("bad mode", "mode")
            cli = ["kill", "--mode=" + mode, "--step=" + args["step"]]
        elif action == "upgrade":
            if args.get("cancel") is True:
                cli = ["upgrade", "--cancel"]
            elif args.get("at") in ("step", "program"):
                cli = ["upgrade", "--at=" + args["at"]]
            else:
                raise field_error("at must be step or program", "at")
        else:  # request-cancel
            cli = ["request-cancel", "--id=" + ctl_match(args.get("id"), CTL_REQ_ID_RE, "id")]
        out = self.run_controls(plat, *cli)
        self.send_json({"ok": True, "result": "done", "output": plat.clean(out)})

    def send_script(self, plat, argv):
        rc, out, err = plat.run_script(argv)
        text = plat.clean((out or "") + (err or "")).strip()
        if rc != 0:
            raise ChildFailed(500, text or "the script failed (exit %d)" % rc)
        self.send_json({"ok": True, "result": "done", "output": text})

    def request_action(self, plat, action, args):
        """`controls.py request <action> … --json`: applied at once unless a runner is active (§ 1.4)."""
        cli = ["request", action, "--json"]
        text = None
        if action == "note":
            if args.get("context") is True:
                cli.append("--context")
            else:
                cli.append("--step=" + ctl_match(args.get("step"), CTL_STEP_RE, "step"))
            text = ctl_text(args.get("text"), "text", CTL_TEXT_MAX)
        elif action == "append-step":
            text = ctl_text(args.get("text"), "text", CTL_TEXT_MAX)
        elif action in ("defer", "undefer"):
            cli.append("--step=" + ctl_match(args.get("step"), CTL_STEP_RE, "step"))
            if action == "defer" and args.get("reason") not in (None, ""):
                cli.append("--reason=" + ctl_text(args.get("reason"), "reason", 200))
        elif action == "undo-step":  # FEATURES § 4.5: the platform's controls.py checks refusals 1–8
            cli.append("--step=" + ctl_match(args.get("step"), CTL_STEP_RE, "step"))
            if args.get("reason") not in (None, ""):
                cli.append("--reason=" + ctl_text(args.get("reason"), "reason", 200))
            force = args.get("force", False)
            if not isinstance(force, bool):
                raise field_error("force must be true or false", "force")
            if force:
                cli.append("--force")
        elif action == "queue-reorder":
            order = args.get("order")
            if not isinstance(order, list) or not order or len(order) > 200:
                raise field_error("order must be a list of queue entries", "order")
            cli += ["--order"] + [ctl_match(e, CTL_ENTRY_RE, "order") for e in order]
        elif action.startswith("queue-") and action != "queue-program":
            cli.append("--entry=" + ctl_match(args.get("entry"), CTL_ENTRY_RE, "entry"))
        elif action == "queue-program":
            cli.append("--slug=" + ctl_match(args.get("slug"), CTL_SLUG_RE, "slug"))
            text = ctl_text(args.get("text"), "text", CTL_PROGRAM_MAX, multiline=True)
        elif action == "save-defaults":
            keys = args.get("keys")
            if keys is not None:
                if not isinstance(keys, list) or not keys or len(keys) > 100:
                    raise field_error("keys must be a list of keys", "keys")
                cli += ["--keys"] + [ctl_key({"key": k}) for k in keys]
        tmp = None
        try:
            if text is not None:
                tmp = write_temp_text(text)
                cli.append("--text-file=" + tmp)
            rc, out, err = plat.run_script(plat.controls_argv(self.server.auth.actor(), *cli))
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        try:
            res = json.loads(out) if out.strip() else None
        except ValueError:
            res = None
        if not isinstance(res, dict) or "request" not in res:
            msg = plat.clean((err or "").strip().splitlines()[-1] if (err or "").strip() else "")
            msg = msg[len("controls: "):] if msg.startswith("controls: ") else msg
            if rc == 3:
                raise Conflict(msg or "refused")
            if rc == 2:
                raise BadRequest(msg or "refused")
            raise ChildFailed(500, msg or "controls.py request failed (exit %d)" % rc)
        rid = res["request"].get("id")
        app = res.get("apply") or {}
        mine = next((r for r in app.get("results", []) if r.get("id") == rid), None)
        if mine and mine.get("status") == "ok":
            return self.send_json({"ok": True, "result": "applied", "request_id": rid,
                                   "commit": plat.clean(str(mine.get("info") or ""))})
        if mine:
            return self.post_error(409, plat.clean(str(mine.get("info") or "failed")))
        waiting = (app.get("reasons") or ["runner active"])[0]
        self.send(202, json.dumps({"ok": True, "result": "pending", "request_id": rid,
                                   "waiting": plat.clean(str(waiting))}).encode())

    def __getattr__(self, name):
        # any other method (PROPFIND, FOO …) gets the same 405 instead of http.server's bare 501
        if name.startswith("do_"):
            return self.reject_method
        raise AttributeError(name)

    # ---- routing -----------------------------------------------------------------------------------------
    def host_ok(self):
        """Exactly one Host header naming this server, and an absolute-form target (if any) naming it too."""
        port = self.server.server_address[1]
        allowed = ("127.0.0.1:%d" % port, "localhost:%d" % port)
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or hosts[0] not in allowed:
            return False
        if not self.path.startswith("/"):
            parts = urlsplit(self.path)
            return parts.scheme == "http" and parts.netloc in allowed
        return True

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.host_ok():
            self.close_connection = True
            return self.error(403, "forbidden host")
        try:
            parts = urlsplit(self.path)
            path, q = parts.path, parse_qs(parts.query, keep_blank_values=True)
            if path in STATIC:
                return self.static(path)
            route = ROUTES.get(path)
            if route is None:
                return self.error(404, "not found")
            route(self, q)
        except BadRequest as e:
            self.error(400, str(e))
        except Conflict as e:
            self.error(409, str(e))
        except NotFound as e:
            self.error(404, str(e))
        except ChildFailed as e:
            self.error(e.code, str(e))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:  # never leak a trace or a path
            self.error(500, "internal error")

    def static(self, path):
        name, ctype = STATIC[path]
        try:
            with open(os.path.join(WEB, name), "rb") as f:
                body = f.read()
        except OSError:
            return self.error(404, "not found")
        self.send(200, body, ctype=ctype, headers=(("Cache-Control", "no-cache"),), api=False)

    def platform(self, q):
        pid = one(q, "p")
        if pid is None:
            raise BadRequest("missing p")
        return self.server.registry.get(pid)

    def api_platforms(self, q):
        plats = self.server.registry.refresh()
        locks = _proc_lock_keys()
        self.send_json([p.summary(locks) for p in sorted(plats.values(), key=lambda p: p.name)])

    def api_config(self, q):
        """Machine display settings for the page (GENERALIZE § 2.5): the display zone; nothing secret."""
        self.send_json({"display_tz": loop_config.display_tz(warn=False)})

    def api_snapshot(self, q):
        self.send_json(self.platform(q).snapshot())

    def api_tree(self, q):
        plat = self.platform(q)
        version = plat.tree_version()
        etag = '"%s"' % version
        if self.headers.get("If-None-Match") == etag and plat._tree[0] == version:
            return self.send(304, headers=(("ETag", etag),))
        version, _, body = plat.tree()
        etag = '"%s"' % version
        if self.headers.get("If-None-Match") == etag:
            return self.send(304, headers=(("ETag", etag),))
        self.send(200, body, headers=(("ETag", etag),))

    def api_log(self, q):
        plat = self.platform(q)
        n = one(q, "n")
        try:
            n = 200 if n is None else max(1, min(2000, int(n)))
        except ValueError:
            raise BadRequest("bad n")
        self.send_json(plat.log(n))

    def events(self, q):
        """SSE stream (PLAN § 5): `retry`, a first `snapshot`, then what the watcher sends; a `: hb` comment every
        HEARTBEAT s. A failed write ends the stream and drops the client."""
        plat = self.platform(q)
        snap = plat.snapshot()
        self.close_connection = True
        self.send_response(200)
        for k, v in SECURITY_HEADERS:
            self.send_header(k, v)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command == "HEAD":
            return
        hub, client = self.server.hub, Client()
        hub.add(plat, client, snap)
        try:
            self.wfile.write(b"retry: 3000\n\n" + sse("snapshot", _json(snap)))
            while client.alive and not hub.closing.is_set():
                try:
                    event, data = client.q.get(timeout=HEARTBEAT)
                except queue.Empty:
                    self.wfile.write(b": hb\n\n")
                    continue
                self.wfile.write(sse(event, data))
        except OSError:  # client gone
            pass
        finally:
            client.alive = False
            hub.remove(plat, client)

    def api_step(self, q):
        plat = self.platform(q)
        program, step = one(q, "program"), one(q, "step")
        if not step or not STEP_RE.match(step):
            raise BadRequest("bad step")
        if not program or not re.match(r"^(a|q|active):[A-Za-z0-9._-]{1,200}$", program):
            raise BadRequest("bad program")
        self.send_json(plat.step(program, step))

    # ---- chart series (CHARTS § 5) -----------------------------------------------------------------------
    def send_answer(self, version, args, body):
        etag = '"%s-%s"' % (version, hashlib.sha1(_json(args).encode()).hexdigest()[:10])
        if self.headers.get("If-None-Match") == etag:
            return self.send(304, headers=(("ETag", etag),))
        self.send(200, body, headers=(("ETag", etag),))

    def cached_answer(self, plat, args, make):
        """304 before any work when the tree is cached at this version and the ETag matches; else the answer.
        The wait bands' mark joins the args: loop.log is not in the tree version (S007)."""
        args = list(args) + [plat.waits_mark()]
        version = plat.tree_version()
        etag = '"%s-%s"' % (version, hashlib.sha1(_json(args).encode()).hexdigest()[:10])
        if self.headers.get("If-None-Match") == etag and plat._tree[0] == version:
            return self.send(304, headers=(("ETag", etag),))
        version, body = plat.answer(args, make)
        self.send_answer(version, args, body)

    def api_series(self, q):
        series_check(q, ("p", "level", "key", "unit", "from", "to", "points"))
        plat = self.platform(q)
        level = one(q, "level")
        if level not in SERIES_LEVELS:
            raise BadRequest("bad level")
        key = series_key(q)
        if level == "phase":
            key = key or "all"
        elif key is None:
            raise BadRequest("missing key")
        unit = series_unit(q)
        lo, hi = series_range(q)
        n = series_points(q)
        self.cached_answer(plat, ["series", level, key, unit, lo, hi, n],
                           lambda version, tree: plat.series(version, tree, level, key, unit, lo, hi, n))

    def api_timeline(self, q):
        series_check(q, ("p", "key", "from", "to"))
        plat = self.platform(q)
        key = series_key(q) or "build"
        lo, hi = series_range(q)
        self.cached_answer(plat, ["timeline", key, lo, hi],
                           lambda version, tree: plat.timeline(version, tree, key, lo, hi))

    def api_series_projects(self, q):
        """Cross-project series (CHARTS § 5.2): each platform's part cached per its own version and unit."""
        series_check(q, ("unit", "from", "to", "points"))
        unit = series_unit(q)
        lo, hi = series_range(q)
        n = series_points(q)
        plats = sorted(self.server.registry.refresh().values(), key=lambda p: (p.name, p.id))
        args = ["projects", unit, lo, hi, n]
        vers = sorted("%s:%s" % (p.id, p.tree_version()) for p in plats)
        version = hashlib.sha1("|".join(vers).encode()).hexdigest()[:16]
        etag = '"%s-%s"' % (version, hashlib.sha1(_json(args).encode()).hexdigest()[:10])
        if self.headers.get("If-None-Match") == etag and all(p._tree[0] == p.tree_version() for p in plats):
            return self.send(304, headers=(("ETag", etag),))
        series, errors, vers = [], [], []
        for p in plats:
            try:
                v, s = p.project_series(unit)
            except Exception:  # a platform whose tree fails to load is listed, never fatal (no path leaks)
                errors.append({"p": p.id, "error": "tree failed to load"})
                continue
            vers.append("%s:%s" % (p.id, v))
            series.append(s)
        version = hashlib.sha1("|".join(sorted(vers + ["%s:error" % e["p"] for e in errors])).encode()).hexdigest()[:16]
        now = int(time.time())
        d = {"version": version, "level": "project", "key": "all", "unit": unit, "now": now, "totals_as_of": now,
             "series": series, "errors": errors}
        model.decimate_payload(d, n, lo, hi)
        self.send_answer(version, args, _json(d).encode())


def token_panel(all_rows, st, plan, now):
    """The TOKENS panel figures of kit/dashboard.py token_lines() as data (numbers, epoch seconds, fractions).
    rows = the build's records (program starts with the build prefix, else the program's own)."""
    n = S.num
    b = st.get("build") or {}
    prefix = b.get("prefix") or st.get("program") or ""
    rows = [r for r in all_rows if prefix and str(r.get("program", "")).startswith(prefix)]
    live = n((st.get("current") or {}).get("tokens_so_far"))
    week = (plan or {}).get("seven_day") or {}
    w_start = week["resets_at"] - 7 * 86400 if n(week.get("resets_at")) else now - 7 * 86400
    in_week = [r for r in all_rows if n(r.get("ended")) >= w_start]
    last = {}
    for r in rows:
        if r.get("outcome") == "done" and not r.get("kind"):
            last[(r.get("program"), r.get("step"))] = r
    per_step = {}
    for r in rows:
        if r.get("kind"):  # a verifier session: in spend, cost and the mix, not in efficiency or step sizes
            continue
        k = (r.get("program"), r.get("step"))
        per_step[k] = per_step.get(k, 0) + n(r.get("tokens_total"))
    done_exp = sum(n(r.get("est_tokens")) for r in last.values())
    done_spent = sum(per_step[k] for k in last)
    sizes = sorted(per_step[k] for k in last)
    parts = {"cache_read": 0, "cache_write": 0, "input": 0, "output": 0}
    models = {}
    for r in rows:
        t = r.get("tokens") if isinstance(r.get("tokens"), dict) else {}
        for k in parts:
            parts[k] += n(t.get(k))
        pm = r.get("per_model") if isinstance(r.get("per_model"), dict) else {}
        for name, m in pm.items():
            fam = next((f for f in ("fable", "opus", "sonnet", "haiku") if f in name), name)
            models[fam] = models.get(fam, 0) + n((m or {}).get("total") if isinstance(m, dict) else 0)
        if r.get("kind") and not pm:  # a verifier record: its rung's model takes its tokens
            fam = str(r.get("rung") or "?").split("-", 1)[0]
            models[fam] = models.get(fam, 0) + n(r.get("tokens_total"))
    exp_left = n(b.get("expected_tokens_left"))
    return {
        "spent": sum(n(r.get("tokens_total")) for r in rows) + live, "cost": sum(n(r.get("cost_usd")) for r in rows),
        "sessions": len(rows), "week_tokens": sum(n(r.get("tokens_total")) for r in in_week) + live,
        "week_cost": sum(n(r.get("cost_usd")) for r in in_week), "week_start": w_start,
        "week_known": bool(n(week.get("resets_at"))), "expected_build": done_exp + exp_left, "expected_left": exp_left,
        "projected_left": b.get("projected_tokens_left"), "efficiency": (done_spent / done_exp) if done_exp else None,
        "finished": len(last),
        "last_hour": sum(n(r.get("tokens_total")) for r in all_rows if n(r.get("ended")) >= now - 3600) + live,
        "day_rate": sum(n(r.get("tokens_total")) for r in all_rows if n(r.get("ended")) >= now - 86400) / 24.0,
        "median_step": sizes[len(sizes) // 2] if sizes else 0, "mix": parts,
        "models": sorted(models.items(), key=lambda kv: -kv[1]), "live": live,
    }


def sse(event, data):
    return ("event: %s\n" % event + "".join("data: %s\n" % line for line in data.split("\n")) + "\n").encode()


def one(q, name):
    v = q.get(name)
    if v is None:
        return None
    if len(v) != 1:
        raise BadRequest("repeated %s" % name)
    return v[0]


def series_check(q, allowed):
    """400 on an argument outside `allowed` or a repeated one (CHARTS § 5.1: anything else → 400)."""
    for k in q:
        if k not in allowed:
            raise BadRequest("unknown argument")
        one(q, k)


def series_key(q):
    key = one(q, "key")
    if key is not None and not SERIES_KEY_RE.match(key):
        raise BadRequest("bad key")
    return key


def series_unit(q):
    unit = one(q, "unit") or "steps"
    if unit not in SERIES_UNITS:
        raise BadRequest("bad unit")
    return unit


def series_range(q):
    """(from, to) integer epochs or None: 0 ≤ from < to ≤ now + 400 days."""
    out = []
    for name in ("from", "to"):
        v = one(q, name)
        if v is not None and not EPOCH_RE.match(v):
            raise BadRequest("bad %s" % name)
        out.append(None if v is None else int(v))
    lo, hi = out
    limit = int(time.time()) + RANGE_AHEAD
    if (hi is not None and hi > limit) or (lo is not None and lo >= (limit if hi is None else hi)):
        raise BadRequest("bad range")
    return lo, hi


def series_points(q):
    v = one(q, "points")
    if v is None:
        return POINTS_DEFAULT
    if not POINTS_RE.match(v):
        raise BadRequest("bad points")
    return max(POINTS_MIN, min(POINTS_MAX, int(v)))


def field_error(msg, field):
    e = BadRequest(msg)
    e.field = field
    return e


def ctl_match(value, rx, field):
    if not isinstance(value, str) or not rx.match(value):
        raise field_error("bad %s" % field, field)
    return value


def ctl_text(value, field, limit, empty=False, multiline=False):
    """Free text: a string of at most LIMIT characters, no control characters (newlines and tabs only when
    MULTILINE)."""
    if not isinstance(value, str) or (not empty and not value.strip()) or len(value) > limit:
        raise field_error("%s must be text of 1-%d characters" % (field, limit), field)
    allowed = "\n\t" if multiline else ""
    if any((ord(c) < 32 and c not in allowed) or ord(c) == 127 for c in value):
        raise field_error("%s holds control characters" % field, field)
    return value


def ctl_key(data):
    key = data.get("key")
    if not isinstance(key, str) or not CTL_KEY_RE.match(key):
        raise field_error("bad key", "key")
    try:
        import controls as C  # the kit's catalogue next to this server (kit/ or ~/.claude/loop-kit/)
        if key not in C.CATALOGUE:
            raise field_error("unknown key %s" % key, "key")
    except ImportError:
        pass
    return key


def kit_controls():
    """The kit's own controls.py next to this server (kit/ or ~/.claude/loop-kit/): the machine policy."""
    import controls
    return controls


def write_temp_text(text):
    """Free text for a child: a 0600 file in $LOOP_WEB_STATE/tmp/ (never argv text)."""
    d = os.path.join(state_dir(), "tmp")
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd, path = tempfile.mkstemp(prefix="text.", dir=d)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def old_kit_view(plat):
    """The controls view of a platform older than 3.7: read only, nothing under its loop/.state/ written."""
    stop_flag = os.path.exists(os.path.join(plat.root, ".git", "loop-stop"))
    cron = _run([os.environ.get("LOOP_CRONTAB_BIN", "crontab"), "-l"])
    autostart = plat.root in cron_roots(cron)
    inst = None
    try:
        with open(os.path.join(str(loop_config.kit_home()), "VERSION"), encoding="utf-8") as f:
            inst = f.read(40).strip() or None
    except OSError:
        pass
    return {"kit_installed": inst, "catalogue": [], "values": {}, "errors": [], "overrides": {},
            "overlay_error": None,
            "state": {"runner_active": plat.runner_active(), "stop_flag": stop_flag, "autostart": autostart},
            "requests": {"pending": [], "failed": []}, "audit": [], "presets": {"builtin": [], "owner": []}}


ROUTES = {"/api/platforms": Handler.api_platforms, "/api/config": Handler.api_config, "/api/snapshot": Handler.api_snapshot,
          "/api/tree": Handler.api_tree, "/api/log": Handler.api_log, "/api/step": Handler.api_step,
          "/events": Handler.events, "/api/controls": Handler.api_controls, "/api/policy": Handler.api_policy,
          "/api/series": Handler.api_series, "/api/series/projects": Handler.api_series_projects,
          "/api/timeline": Handler.api_timeline, "/api/undo-plan": Handler.api_undo_plan}
# POST routes (CONTROLS § 6.6.1); POST_NO_TOKEN routes skip only the X-Loop-Token check (§ 9: what-if)
POST_ROUTES = {"/api/token/rotate": Handler.api_token_rotate, "/api/control": Handler.api_control,
               "/api/action": Handler.api_action, "/api/policy": Handler.api_policy_post,
               "/api/whatif": Handler.api_whatif}
POST_NO_TOKEN = frozenset({"/api/whatif"})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def server_bind(self):
        # http.server's version calls socket.getfqdn(host), a reverse DNS lookup that can stall the start
        # for over 30 s (macOS CI runners); the name is not used, the host is always 127.0.0.1
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[0], self.server_address[1]

    def server_close(self):
        hub = getattr(self, "hub", None)
        if hub is not None:
            hub.close()
        super().server_close()


def make_server(port=DEFAULT_PORT, roots=None, token=None, token_path=None, read_only=False, clock=time.monotonic):
    """The server bound to 127.0.0.1:<port> (0 = a free port). `roots` fixes the platform list (tests).
    POST routes exist only with a `token` and not `read_only`; `token_path` is the file a rotation rewrites."""
    httpd = Server((HOST, port), Handler)
    httpd.auth = None if read_only or not token else Auth(token, token_path, clock)
    httpd.registry = Registry(roots)
    httpd.registry.refresh(force=True)
    httpd.hub = Hub(httpd.registry)
    return httpd


SESSION = "loop-web"
START_WAIT = 20.0
# Windows --start: a child outside the console's process group, without a console window (WINDOWS § 5.8)
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
# the tmux server's environment is not the caller's: these are handed to the detached server explicitly
PASS_ENV = ("HOME", "PATH", "LOOP_WEB_STATE", "LOOP_WEB_ROOTS", "LOOP_PLAN_USAGE", "LOOP_KIT_HOME",
            "CLAUDE_CONFIG_DIR", "LOOP_CONFIG", "LOOP_TZ", "LOOP_SSH_HINT", "LOOP_POLICY", "LOOP_PRESETS")


def state_dir():
    return os.path.abspath(os.environ.get("LOOP_WEB_STATE") or os.path.join(str(loop_config.kit_home()), "web", "state"))


def _state_file(name):
    return os.path.join(state_dir(), name)


def _tmux(*args):
    try:
        return subprocess.run(("tmux",) + args, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(args, 127, "", str(e))


def session_exists():
    if loop_os.IS_WINDOWS:
        return False
    return _tmux("has-session", "-t", "=" + SESSION).returncode == 0


def session_is_ours():
    """Whether the `loop-web` tmux session was started from this state folder (`--start` runs it with
    `-c <state folder>`), so --stop never ends a server that another state folder owns."""
    if not session_exists():
        return False
    r = _tmux("display-message", "-p", "-t", "=" + SESSION, "#{session_path}")
    return r.returncode == 0 and os.path.realpath(r.stdout.strip() or "/nonexistent") == os.path.realpath(state_dir())


def _is_server(pid, created=None):
    """Whether `pid` is a live loop_web.py (a recycled pid is not: Windows compares the creation time)."""
    if loop_os.IS_WINDOWS:
        return loop_os.pid_alive(pid, created=created)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            return b"loop_web.py" in f.read()
    except OSError:  # no /proc
        return "loop_web.py" in _run(["ps", "-p", str(pid), "-o", "command="])


def server_state():
    """(pid, port) of the running server recorded in the state folder, else None."""
    try:
        with open(_state_file("loop-web.pid"), encoding="utf-8") as f:
            vals = [int(x) for x in f.read().split()]
        pid, port = vals[:2]
    except (OSError, ValueError):
        return None
    created = vals[2] if len(vals) > 2 else None
    return (pid, port) if pid > 1 and _is_server(pid, created) else None


def pid_line(pid, port):
    """The pid file line: `<pid> <port>`, on Windows plus the creation time (FILETIME ticks)."""
    created = loop_os._win_process_created(pid) if loop_os.IS_WINDOWS else None
    return "%d %d\n" % (pid, port) if created is None else "%d %d %d\n" % (pid, port, created)


def urls(port, token=None):
    frag = "#token=%s" % token if token else ""
    return ("loop web: http://%s:%d/%s\nfrom another machine: ssh -L %d:%s:%d %s"
            % (HOST, port, frag, port, HOST, port, loop_config.get("LOOP_SSH_HINT", warn=False)))


def boot_token(read_only, detached):
    """(token, file) for the serving process: none when read-only; the detached server reads the file --start
    wrote (a new one if it is missing); a foreground server keeps its own token in memory only."""
    if read_only:
        return None, None
    if detached:
        path = _state_file("token")
        token = read_token(path)
        if not token:
            token = new_token()
            write_token(path, token)
        return token, path
    return new_token(), None


def serve_banner(port, token, detached):
    """The line the serving process prints: never the token when it goes to the detached server's log."""
    if detached or not token:
        return "loop web: http://%s:%d/" % (HOST, port)
    return "loop web: http://%s:%d/#token=%s" % (HOST, port, token)


def _remove_token():
    try:
        os.remove(_state_file("token"))
    except OSError:
        pass


def port_free(port):
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # as the server: TIME_WAIT is not "held"
        try:
            s.bind((HOST, port))
        except OSError:
            return False
    return True


def start(port, roots, read_only=False):
    running = server_state()
    if running:
        print("loop web: already running (pid %d)\n%s"
              % (running[0], urls(running[1], read_token(_state_file("token")))))
        return 0
    if session_exists():
        print("loop web: tmux session %s already exists (started with another state folder?); "
              "end it with --stop" % SESSION, file=sys.stderr)
        return 1
    if not 0 < port < 65536 or not port_free(port):
        print("loop web: port %d is already in use by another process (or invalid); choose one with --port"
              % port, file=sys.stderr)
        return 1
    os.makedirs(state_dir(), mode=0o700, exist_ok=True)
    if not loop_os.IS_WINDOWS:
        os.chmod(state_dir(), 0o700)
    pid_file, log = _state_file("loop-web.pid"), _state_file("loop-web.log")
    if os.path.exists(pid_file):
        os.remove(pid_file)
    token = None
    if read_only:
        _remove_token()
    else:  # a fresh token on every start, handed over through the 0600 file only
        token = new_token()
        write_token(_state_file("token"), token)
    cmd = [sys.executable, "-B", os.path.abspath(__file__), "--port", str(port),
           "--pid-file", pid_file, "--log", log] + (["--read-only"] if read_only else [])
    for r in roots or ():
        cmd += ["--root", os.path.abspath(r)]
    if loop_os.IS_WINDOWS:  # no tmux: a detached child inherits this environment (WINDOWS § 5.8)
        try:
            child = subprocess.Popen(cmd, cwd=state_dir(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, close_fds=True,
                                     creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW)
        except OSError as e:
            print("loop web: could not start the server: %s" % e, file=sys.stderr)
            _remove_token()
            return 1
        alive, where = (lambda: child.poll() is None), "detached"
    else:
        cmd = ["env"] + ["%s=%s" % (k, os.environ[k]) for k in PASS_ENV if k in os.environ] + cmd
        # several arguments: tmux executes them directly, without a shell
        done = _tmux("new-session", "-d", "-s", SESSION, "-c", state_dir(), *cmd)
        if done.returncode != 0:
            print("loop web: could not start tmux: %s" % done.stderr.strip(), file=sys.stderr)
            _remove_token()
            return 1
        alive, where = session_exists, "tmux session " + SESSION
    until = time.time() + START_WAIT
    while time.time() < until:
        running = server_state()
        if running:
            print("loop web: started (pid %d, %s, log %s%s)\n%s"
                  % (running[0], where, log, ", read-only" if read_only else "", urls(running[1], token)))
            return 0
        if not alive():
            break
        time.sleep(0.1)
    print("loop web: the server did not start; see %s" % log, file=sys.stderr)
    _remove_token()
    return 1


def running_ids():
    """(pid, created) from the pid file, for re-checks while stopping."""
    try:
        with open(_state_file("loop-web.pid"), encoding="utf-8") as f:
            vals = [int(x) for x in f.read().split()]
        return vals[0], (vals[2] if len(vals) > 2 else None)
    except (OSError, ValueError, IndexError):
        return 0, None


def stop():
    running = server_state()
    had_session = session_is_ours()
    if had_session:
        _tmux("kill-session", "-t", "=" + SESSION)
    elif not running and session_exists():
        print("loop web: tmux session %s belongs to another state folder; not stopped" % SESSION, file=sys.stderr)
        return 1
    if running:
        try:
            os.kill(running[0], signal.SIGTERM)
        except OSError:
            pass
        until = time.time() + 5
        while _is_server(*running_ids()) and time.time() < until:
            time.sleep(0.1)
        if _is_server(*running_ids()):
            print("loop web: pid %d did not stop" % running[0], file=sys.stderr)
            return 1
    try:
        os.remove(_state_file("loop-web.pid"))
    except OSError:
        pass
    _remove_token()
    print("loop web: stopped" if running or had_session else "loop web: was not running")
    return 0


def status():
    running = server_state()
    if running:
        print("loop web: running (pid %d)\n%s" % (running[0], urls(running[1])))
        return 0
    if session_exists():
        print("loop web: running in tmux session %s, not started from %s" % (SESSION, state_dir()))
        return 0
    print("loop web: stopped")
    return 3


def print_token():
    running = server_state()
    if not running:
        print("loop web: stopped")
        return 3
    token = read_token(_state_file("token"))
    if not token:
        print("loop web: running read-only (no token)")
        return 1
    print(urls(running[1], token))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Loop web dashboard (127.0.0.1 only; writes need the token).")
    ap.add_argument("--port", type=int, default=default_port())
    ap.add_argument("--root", action="append", help="platform repository root (repeatable; default: discovery)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--start", action="store_true", help="run detached (tmux session %s; Windows: a detached process)" % SESSION)
    mode.add_argument("--stop", action="store_true", help="end the detached server")
    mode.add_argument("--status", action="store_true", help="say whether it runs (exit 3 = stopped)")
    mode.add_argument("--token", action="store_true", help="print the URL with the write token again")
    ap.add_argument("--read-only", action="store_true", help="no write route at all, no token")
    ap.add_argument("--pid-file", help=argparse.SUPPRESS)  # set by --start for the detached server
    ap.add_argument("--log", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.start:
        return start(a.port, a.root, a.read_only)
    if a.stop:
        return stop()
    if a.status:
        return status()
    if a.token:
        return print_token()
    if a.log:
        fd = os.open(a.log, os.O_WRONLY | os.O_APPEND | os.O_CREAT | loop_os.O_BINARY, 0o600)
        os.dup2(fd, 1)
        os.dup2(fd, 2)
        os.close(fd)
    detached = bool(a.pid_file)
    token, token_path = boot_token(a.read_only, detached)
    httpd = make_server(a.port, a.root, token=token, token_path=token_path, read_only=a.read_only)
    if a.pid_file:  # written once the port is bound: --start waits for it
        tmp = a.pid_file + ".tmp"
        loop_os.write_text(tmp, pid_line(os.getpid(), httpd.server_address[1]))
        loop_os.replace(tmp, a.pid_file)
    print(serve_banner(httpd.server_address[1], token, detached or bool(a.log)), flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
