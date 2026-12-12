#!/usr/bin/env python3
"""Live session events through Claude Code `http` hooks (FEATURES § 12.3).

The store (EventStore) keeps, in memory only, the last RING events of at most MAX_SESSIONS sessions per account,
and per event only `event`, `session_id`, `cwd`, the time received and `tool` (PreToolUse), `type` and `message`
(Notification, message at most 200 characters) or `reason` (SessionEnd). Prompts, tool input and output,
transcript paths and assistant messages are never kept. `loopster web` feeds it from `POST /api/hooks/event`
(127.0.0.1 only, header `X-Loopster-Hook: <label>:<secret>`).

The secret of an account is 32 random bytes as hex in <web state>/hooks/<label>.secret (0600), where <web state>
is LOOPSTER_WEB_STATE or <kit home>/web/state. Only `hooks install` creates it and only `hooks remove` deletes it.

4.12 (HUB-REMOTE.md § 4.1) also keeps the events in a ring file, <web state>/hook-events/<label>.jsonl (folder
0700 or owner-only ACL, file 0600): one kept event per line, the same caps as the store (RING per session,
MAX_SESSIONS sessions), compacted once it passes FILE_MAX bytes. Writers: the server's route (after its checks) and
`hookevents.py append --account <label>` (a `command` hook: one hook event as JSON on stdin, BODY_MAX, RATE a
second per account). Readers: the local and the hub's `GET /api/sessions/events` (memory, then the file).

CLI (also `loopster sessions hooks …`):
  hookevents.py append --account <label>                one hook event on stdin into the ring file; prints
                                                         nothing, exit 0 or 1 (never 2: that would block Claude)
  hookevents.py install --account <label> [--to web|file] [--dry-run]
                                                         add one handler per event to that account's user
                                                         settings.json (backup first, prints the diff): `web` (the
                                                         default) an http handler posting to `loopster web`,
                                                         `file` a command handler running `append` (no web server
                                                         needed; the kit home path must not hold " % $ or `)
  hookevents.py remove --account <label> [--dry-run]    take exactly those handlers out again (both kinds)
Nothing else in the kit writes an account's settings.json.
"""
import argparse
import collections
import copy
import difflib
import hmac
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))         # accounts
sys.path.insert(0, str(HERE.parent))  # kit folder: config, os_compat
import accounts  # noqa: E402
import os_compat  # noqa: E402

HOOK_PATH = accounts.HOOK_PATH        # /api/hooks/event
HEADER = "X-Loopster-Hook"
EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "Notification", "Stop", "SessionEnd")
RING = 200                            # events per session
MAX_SESSIONS = 200                    # sessions per account (least recently updated dropped)
RATE = 50                             # events per second per account
BODY_MAX = 64 * 1024
TIMEOUT = 2                           # seconds Claude Code waits for the POST
FILE_MAX = 4 * 1024 * 1024          # ring file bytes before it is compacted (to FILE_MAX / 2 at most)
LOCK_WAIT = 1                         # seconds a writer waits for the ring file lock, then drops the event
ON_FAILURE_SINCE = (2, 1, 295)        # first Claude Code version with the `onFailure` handler key

SECRET_RE = re.compile(r"^[0-9a-f]{64}\Z")
SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,100}\Z")
EVENT_RE = re.compile(r"^[A-Za-z]{1,40}\Z")
MASK_RE = re.compile(r'("%s": "[^":]*:)[^"]*"' % HEADER)
VERSION_RE = re.compile(r"\b(\d+)\.(\d+)\.(\d+)\b")


# --- store ------------------------------------------------------------------------------------------------
def _text(v, n):
    return v[:n] if isinstance(v, str) else None


def filter_event(data, now):
    """The kept fields of one hook input; ValueError when it is not a hook event."""
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    name, sid = data.get("hook_event_name"), data.get("session_id")
    if not isinstance(name, str) or not EVENT_RE.match(name):
        raise ValueError("bad hook_event_name")
    if not isinstance(sid, str) or not SESSION_RE.match(sid):
        raise ValueError("bad session_id")
    e = {"event": name, "session_id": sid.lower(), "cwd": _text(data.get("cwd"), 1024), "time": int(now)}
    if name == "PreToolUse":
        e["tool"] = _text(data.get("tool_name"), 200)
    elif name == "Notification":
        e["type"] = _text(data.get("notification_type"), 64)
        e["message"] = _text(data.get("message"), 200)
    elif name == "SessionEnd":
        e["reason"] = _text(data.get("reason"), 64)
    return e


class EventStore:
    """Thread-safe ring buffers: account label -> session id -> the last RING events."""

    def __init__(self):
        self._lock = threading.Lock()
        self._acc = {}    # label -> OrderedDict(session id -> deque)
        self._rate = {}   # label -> deque of arrival times within the last second

    def allow(self, label, now=None):
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._rate.setdefault(label, collections.deque())
            while q and q[0] <= now - 1.0:
                q.popleft()
            if len(q) >= RATE:
                return False
            q.append(now)
            return True

    def add(self, label, data, now=None):
        e = filter_event(data, time.time() if now is None else now)
        with self._lock:
            sess = self._acc.setdefault(label, collections.OrderedDict())
            buf = sess.get(e["session_id"])
            if buf is None:
                buf = sess[e["session_id"]] = collections.deque(maxlen=RING)
            buf.append(e)
            sess.move_to_end(e["session_id"])
            while len(sess) > MAX_SESSIONS:
                sess.popitem(last=False)
        return e

    def events(self, label, session_id):
        with self._lock:
            buf = self._acc.get(label, {}).get(str(session_id).lower())
            return [dict(e) for e in buf] if buf else []

    def last(self, label, session_id):
        """{event, time, tool} of a session's newest event, or None (joined into GET /api/sessions)."""
        with self._lock:
            buf = self._acc.get(label, {}).get(str(session_id).lower())
            if not buf:
                return None
            e = buf[-1]
            return {"event": e["event"], "time": e["time"], "tool": e.get("tool")}


# --- secrets ----------------------------------------------------------------------------------------------
def state_dir():
    return Path(os.environ.get("LOOPSTER_WEB_STATE") or (accounts.kit_home() / "web" / "state")).resolve()


def secret_path(label):
    if not accounts.LABEL_RE.match(label or ""):
        raise ValueError("bad account label")
    return state_dir() / "hooks" / ("%s.secret" % label)


def read_secret(label):
    try:
        s = secret_path(label).read_text(encoding="utf-8").strip()
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return s if SECRET_RE.match(s) else None


def check_header(value):
    """The account label when VALUE is `<label>:<secret>` with that account's secret, else None."""
    if not isinstance(value, str):
        return None
    label, sep, given = value.strip().partition(":")
    if not sep or not accounts.LABEL_RE.match(label) or not SECRET_RE.match(given):
        return None
    want = read_secret(label)
    if want is None or not hmac.compare_digest(want.encode(), given.encode()):
        return None
    return label


def write_secret(label, secret):
    p = secret_path(label)
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(str(p.parent), 0o700)
    except OSError:
        pass
    _atomic_write(p, secret + "\n", 0o600)
    if os.name == "nt":
        accounts.restrict_acl(p)


# --- ring file (HUB-REMOTE.md § 4.1) ------------------------------------------------------------------------
def ring_dir():
    return state_dir() / "hook-events"


def ring_path(label):
    if not isinstance(label, str) or not accounts.LABEL_RE.match(label):
        raise ValueError("bad account label")
    return ring_dir() / ("%s.jsonl" % label)


def _ring_read(path):
    """The events of a ring file, oldest first; lines that are not a kept event (a torn last line) are skipped."""
    try:
        with open(str(path), "rb") as f:
            raw = f.read()
    except OSError:
        return []
    out = []
    for line in raw.splitlines():
        try:
            e = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            continue
        if (isinstance(e, dict) and isinstance(e.get("session_id"), str) and SESSION_RE.match(e["session_id"])
                and isinstance(e.get("event"), str) and EVENT_RE.match(e["event"])):
            out.append(e)
    return out


def _ring_cap(events):
    """OrderedDict session id -> deque of its last RING events, the MAX_SESSIONS most recently updated sessions
    (exactly what EventStore.add keeps)."""
    sess = collections.OrderedDict()
    for e in events:
        sid = e["session_id"]
        buf = sess.get(sid)
        if buf is None:
            buf = sess[sid] = collections.deque(maxlen=RING)
        buf.append(e)
        sess.move_to_end(sid)
        while len(sess) > MAX_SESSIONS:
            sess.popitem(last=False)
    return sess


def _line(e):
    return json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n"


def _ring_compact(path):
    """Rewrite PATH with the caps applied; then drop the least recently updated sessions until it fits in half
    of FILE_MAX (the newest session always stays). Events keep their order across sessions."""
    events = _ring_read(path)
    sess = _ring_cap(events)
    keep = {sid: len(buf) for sid, buf in sess.items()}
    size = sum(len(_line(e).encode("utf-8")) for buf in sess.values() for e in buf)
    while size > FILE_MAX // 2 and len(sess) > 1:
        _sid, buf = sess.popitem(last=False)
        keep.pop(_sid)
        size -= sum(len(_line(e).encode("utf-8")) for e in buf)
    lines = []
    for e in reversed(events):      # newest first, so each session keeps its last events
        n = keep.get(e["session_id"], 0)
        if n:
            keep[e["session_id"]] = n - 1
            lines.append(_line(e))
    _atomic_write(path, "".join(reversed(lines)), 0o600)


def _rate_ok(label, now):
    """RATE events a second per account across processes: the arrival times of the last second in a small
    file beside the ring (called under the ring lock)."""
    p = ring_dir() / (".%s.rate" % label)
    try:
        times = [float(t) for t in json.loads(p.read_text(encoding="utf-8"))]
    except (OSError, ValueError, TypeError, UnicodeDecodeError):
        times = []
    times = [t for t in times if now - 1.0 < t <= now]
    if len(times) >= RATE:
        return False
    times.append(now)
    _atomic_write(p, json.dumps(times), 0o600)
    return True


def _ring_write(label, e, rate_now=None):
    """Append one kept event E to LABEL's ring file under its lock; False when the lock was busy or the rate
    was over (RATE_NOW: the arrival time to count; None = no rate check, the server already did it)."""
    path = ring_path(label)
    os_compat.private_dir(ring_dir())
    with os_compat.lock(ring_dir() / (".%s.lock" % label), wait=LOCK_WAIT) as lk:
        if not lk.ok:
            return False
        if rate_now is not None and not _rate_ok(label, rate_now):
            return False
        fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
        try:
            os.write(fd, _line(e).encode("utf-8"))
            size = os.fstat(fd).st_size
        finally:
            os.close(fd)
        if size > FILE_MAX:
            _ring_compact(path)
    return True


def write_event(label, e):
    """The server's write: E is an event EventStore.add already kept (its route checked the rate)."""
    return _ring_write(label, e)


def append_event(label, data, now=None):
    """Filter one hook input and append it to LABEL's ring file. The kept event, or None when the rate was over
    or the file was busy. ValueError for a bad label or a bad event."""
    now = time.time() if now is None else now
    ring_path(label)
    e = filter_event(data, now)
    return e if _ring_write(label, e, rate_now=now) else None


def file_events(label, session_id):
    """The ring file's events of one session (oldest first, at most RING); [] for a bad label or no file."""
    try:
        path = ring_path(label)
    except ValueError:
        return []
    sid = str(session_id).lower()
    return [dict(e) for e in _ring_cap(_ring_read(path)).get(sid, ())]


def cmd_append(label, stdin=None, err=None):
    """`append --account <label>`: one hook event as JSON on stdin. Prints nothing on stdout (Claude Code would
    read it); exit 0 when kept or dropped by the rate, 1 when refused."""
    err = err or sys.stderr
    stdin = stdin if stdin is not None else sys.stdin.buffer
    try:
        raw = stdin.read(BODY_MAX + 1)
    except OSError:
        return 1
    if len(raw) > BODY_MAX:
        print("loopster hook: event larger than %d bytes, not kept" % BODY_MAX, file=err)
        return 1
    try:
        data = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
        append_event(label, data)
    except (UnicodeDecodeError, ValueError) as e:
        print("loopster hook: not kept: %s" % e, file=err)
        return 1
    except OSError:
        print("loopster hook: cannot write the event file", file=err)
        return 1
    return 0


# --- settings.json ----------------------------------------------------------------------------------------
COMMAND_MARK = 'hookevents.py" append --account '
UNSAFE_PATH = set('"%$`')                # a shell runs the hook command: refuse these in the kit home path
COMMAND_TIMEOUT = 10                     # seconds Claude Code gives one `append` run


def is_command_ours(h):
    return (isinstance(h, dict) and h.get("type") == "command"
            and COMMAND_MARK in str(h.get("command") or ""))


def is_ours(h):
    if is_command_ours(h):
        return True
    if not isinstance(h, dict) or h.get("type") != "http" or not isinstance(h.get("headers"), dict):
        return False
    try:
        path = urlsplit(str(h.get("url") or "")).path
    except ValueError:
        return False
    return path == HOOK_PATH and HEADER in h["headers"]


def strip_ours(hooks):
    """HOOKS (the settings `hooks` object) without our handlers; groups and events we emptied are dropped."""
    out = {}
    for ev, groups in hooks.items():
        if not isinstance(groups, list):
            out[ev] = groups
            continue
        kept = []
        for g in groups:
            if isinstance(g, dict) and isinstance(g.get("hooks"), list):
                hs = [h for h in g["hooks"] if not is_ours(h)]
                if not hs and g["hooks"]:
                    continue
                g = dict(g, hooks=hs)
            kept.append(g)
        if kept or not groups:
            out[ev] = kept
    return out


def handler(label, secret, port, on_failure):
    h = {"type": "http", "url": "http://127.0.0.1:%d%s" % (port, HOOK_PATH), "timeout": TIMEOUT,
         "headers": {HEADER: "%s:%s" % (label, secret)}}
    if on_failure:
        h["onFailure"] = "continue"
    return h


def hook_command(label, kit=None):
    """The `command` of a file-mode hook for LABEL; ValueError when the kit home path is unsafe in a shell."""
    if not accounts.LABEL_RE.match(label or ""):
        raise ValueError("the account name %r cannot go into a hook command" % label)
    path = str(Path(kit or accounts.kit_home()).resolve() / "engine" / "hookevents.py").replace("\\", "/")
    bad = sorted(set(path) & UNSAFE_PATH) + (["a control character"] if any(ord(c) < 32 for c in path) else [])
    if bad:
        raise ValueError("the Loopster folder %s holds %s, which a hook command cannot carry safely; move the "
                         "kit to a folder without it, or use --to web" % (accounts.tilde(path), " ".join(bad)))
    py = "py -3" if os.name == "nt" else "python3"
    return '%s -B "%s" append --account %s' % (py, path, label)


def command_handler(command):
    return {"type": "command", "command": command, "timeout": COMMAND_TIMEOUT}


def installed_mode(config_dir):
    """`file`, `web` or `off`: which of our handlers CONFIG_DIR's settings.json holds (read only)."""
    try:
        s = json.loads((Path(config_dir) / "settings.json").read_text(encoding="utf-8"))
        hooks = s.get("hooks") if isinstance(s, dict) else None
    except (OSError, ValueError):
        return "off"
    found = set()
    for groups in (hooks.values() if isinstance(hooks, dict) else ()):
        for g in (groups if isinstance(groups, list) else ()):
            for h in (g.get("hooks") if isinstance(g, dict) and isinstance(g.get("hooks"), list) else ()):
                if is_command_ours(h):
                    found.add("file")
                elif is_ours(h):
                    found.add("web")
    return "file" if "file" in found else ("web" if found else "off")


def account_mode(label):
    """installed_mode of account LABEL's config dir (`off` when the account is unknown)."""
    try:
        acc = accounts.find(label, accounts.claude_accounts(accounts.read()["accounts"]))
    except accounts.AccountsError:
        return "off"
    return installed_mode(acc["config_dir"])


def web_port():
    import config  # noqa: E402
    try:
        return int(config.get("LOOPSTER_WEB_PORT", warn=False) or 8765)
    except ValueError:
        return 8765


def claude_version(env):
    exe = accounts.claude_bin(env)
    if not exe:
        return None
    out, _err = accounts._child([exe, "--version"], env)
    m = VERSION_RE.search(out or "")
    return tuple(int(x) for x in m.groups()) if m else None


def _pattern_match(pattern, url):
    rx = "^" + ".*".join(re.escape(p) for p in str(pattern).split("*")) + r"\Z"
    return re.match(rx, url) is not None


def warnings_for(settings, url):
    w = []
    if settings.get("disableAllHooks") is True:
        w.append("disableAllHooks is true in this settings.json: no hook runs until it is removed")
    allowed = settings.get("allowedHttpHookUrls")
    if isinstance(allowed, list) and not any(_pattern_match(p, url) for p in allowed):
        w.append("allowedHttpHookUrls does not match %s: Claude Code will not call it" % url)
    return w


def _atomic_write(path, text, mode):
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix="." + path.name + ".")
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _dump(obj):
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def _mask(text):
    return MASK_RE.sub(lambda m: m.group(1) + '<secret>"', text)


EFFECTS = ("The hooks run in every session of this account, Loopster workers included; each call waits for the "
           "local POST (%d s at most). When `loopster web` is not running, each event fails at once as a non-blocking "
           "hook error that Claude Code may show in the session. `loopster sessions hooks remove --account %s` "
           "undoes it.")
EFFECTS_FILE = ("The hooks run in every session of this account, Loopster workers included. Each event starts Python "
                "once, for a short moment (about a tenth of a second), and the PreToolUse event comes before every "
                "tool call, so a busy session starts it often. The events go to a private file on this computer, so "
                "the web page and the hub can show them even when `loopster web` is off. "
                "`loopster sessions hooks remove --account %s` undoes it.")


def change(label, remove=False, dry_run=False, out=None, err=None, to="web"):
    """Install (TO `web` or `file`) or remove our handlers in LABEL's user settings.json. Returns the exit code."""
    out, err = out or sys.stdout, err or sys.stderr
    command = None
    if not remove and to == "file":
        try:
            command = hook_command(label)
        except ValueError as e:
            print("sessions hooks: cannot install file hooks: %s; nothing written" % e, file=err)
            return 1
    try:
        r = accounts.read()
        acc = accounts.find(label, accounts.claude_accounts(r["accounts"]))
    except accounts.AccountsError as e:
        print("sessions hooks: %s" % e, file=err)
        return 1
    path = Path(acc["config_dir"]) / "settings.json"
    try:
        raw = path.read_text(encoding="utf-8")
        exists = True
    except FileNotFoundError:
        raw, exists = "", False
    except (OSError, UnicodeDecodeError) as e:
        print("sessions hooks: cannot read %s: %s" % (accounts.tilde(str(path)), e), file=err)
        return 1
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        print("sessions hooks: %s is not valid JSON; nothing written" % accounts.tilde(str(path)), file=err)
        return 1
    hooks = data.get("hooks", {}) if isinstance(data, dict) else None
    if not isinstance(hooks, dict):
        print("sessions hooks: %s is not a settings object with a `hooks` object; nothing written"
              % accounts.tilde(str(path)), file=err)
        return 1
    new = copy.deepcopy(data)
    new_hooks = strip_ours(hooks)
    secret = None
    if command:
        h = command_handler(command)
        if not Path(command.split('"')[1]).is_file():
            print("warning: %s does not exist yet: install the kit there before a session starts"
                  % accounts.tilde(command.split('"')[1]), file=out)
        if data.get("disableAllHooks") is True:
            print("warning: " + warnings_for(data, "")[0], file=out)
    elif not remove:
        secret = read_secret(label) or (None if dry_run else secrets.token_bytes(32).hex())
        env = accounts.env_for(label, r["accounts"])
        ver = claude_version(env)
        h = handler(label, secret or "0" * 64, web_port(), ver is not None and ver >= ON_FAILURE_SINCE)
        for w in warnings_for(data, h["url"]):
            print("warning: " + w, file=out)
    if not remove:
        for ev in EVENTS:
            groups = new_hooks.get(ev)
            new_hooks[ev] = (groups if isinstance(groups, list) else []) + [{"hooks": [copy.deepcopy(h)]}]
    if new_hooks:
        new["hooks"] = new_hooks
    else:
        new.pop("hooks", None)
    before, after = _dump(data) if exists else "", _dump(new)
    shown = accounts.tilde(str(path))
    diff = "".join(difflib.unified_diff(_mask(before).splitlines(True), _mask(after).splitlines(True),
                                        shown + " (before)", shown + " (after)"))
    print("account %s: %s" % (label, shown), file=out)
    if command:
        print(EFFECTS_FILE % label, file=out)
    elif not remove:
        print(EFFECTS % (TIMEOUT, label), file=out)
    if before == after:
        print("no change", file=out)
    else:
        print(diff, end="", file=out)
    if dry_run:
        print("dry run: nothing written", file=out)
        return 0
    if not remove and not command:
        write_secret(label, secret)
    if before != after:
        if exists:
            stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
            bak = path.with_name("settings.json.loopster-%s.bak" % stamp)
            n = 1
            while bak.exists():
                n += 1
                bak = path.with_name("settings.json.loopster-%s-%d.bak" % (stamp, n))
            fd = os.open(str(bak), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                f.write(raw)
            if os.name == "nt":
                accounts.restrict_acl(bak)
            print("backup: %s" % accounts.tilde(str(bak)), file=out)
            mode = path.stat().st_mode & 0o777
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            mode = 0o600
        _atomic_write(path, after, mode)
        print("written: %s" % shown, file=out)
    if remove or command:   # file hooks need no secret: the web ones it guarded are gone
        try:
            secret_path(label).unlink()
        except FileNotFoundError:
            pass
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="loopster sessions hooks",
                                 description="Live session events: add or remove the Loopster hooks in one "
                                 "account's user settings.json (backup first, prints the change). Runs only "
                                 "when you call it.")
    sub = ap.add_subparsers(dest="cmd", metavar="install|remove")
    sub.required = True
    for name, text in (("install", "add one handler per event (SessionStart, UserPromptSubmit, PreToolUse, "
                                   "Notification, Stop, SessionEnd)"),
                       ("remove", "take exactly the Loopster handlers out again and delete the secret")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--account", metavar="<label>", required=True, help="see loopster accounts list")
        if name == "install":
            p.add_argument("--to", choices=("web", "file"), default="web",
                           help="where events go: web (default) sends them to the running web page; file keeps "
                           "them in a private file on this computer, so they are recorded even when the web page "
                           "is off (starts Python once per event)")
        p.add_argument("--dry-run", action="store_true", help="print the change only")
    if argv is None:
        argv = sys.argv[1:]
    if argv[:1] == ["append"]:   # a command hook: never argparse's exit 2, which would block the tool call
        rest = argv[1:]
        if len(rest) != 2 or rest[0] != "--account":
            print("usage: hookevents.py append --account <label>", file=sys.stderr)
            return 1
        return cmd_append(rest[1])
    args = ap.parse_args(argv)
    return change(args.account, remove=args.cmd == "remove", dry_run=args.dry_run, to=getattr(args, "to", "web"))


if __name__ == "__main__":
    sys.exit(main())
