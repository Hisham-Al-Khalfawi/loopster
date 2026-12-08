#!/usr/bin/env python3
"""Live session events through Claude Code `http` hooks (FEATURES § 12.3).

The store (EventStore) keeps, in memory only, the last RING events of at most MAX_SESSIONS sessions per account,
and per event only `event`, `session_id`, `cwd`, the time received and `tool` (PreToolUse), `type` and `message`
(Notification, message at most 200 characters) or `reason` (SessionEnd). Prompts, tool input and output,
transcript paths and assistant messages are never kept. `loopster web` feeds it from `POST /api/hooks/event`
(127.0.0.1 only, header `X-Loopster-Hook: <label>:<secret>`).

The secret of an account is 32 random bytes as hex in <web state>/hooks/<label>.secret (0600), where <web state>
is LOOPSTER_WEB_STATE or <kit home>/web/state. Only `hooks install` creates it and only `hooks remove` deletes it.

CLI (also `loopster sessions hooks …`):
  hookevents.py install --account <label> [--dry-run]   add one http handler per event to that account's
                                                         user settings.json (backup first, prints the diff)
  hookevents.py remove --account <label> [--dry-run]    take exactly those handlers out again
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

HOOK_PATH = accounts.HOOK_PATH        # /api/hooks/event
HEADER = "X-Loopster-Hook"
EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "Notification", "Stop", "SessionEnd")
RING = 200                            # events per session
MAX_SESSIONS = 200                    # sessions per account (least recently updated dropped)
RATE = 50                             # events per second per account
BODY_MAX = 64 * 1024
TIMEOUT = 2                           # seconds Claude Code waits for the POST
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


# --- settings.json ----------------------------------------------------------------------------------------
def is_ours(h):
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


def change(label, remove=False, dry_run=False, out=None, err=None):
    """Install or remove our handlers in LABEL's user settings.json. Returns the exit code."""
    out, err = out or sys.stdout, err or sys.stderr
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
    if not remove:
        secret = read_secret(label) or (None if dry_run else secrets.token_bytes(32).hex())
        env = accounts.env_for(label, r["accounts"])
        ver = claude_version(env)
        h = handler(label, secret or "0" * 64, web_port(), ver is not None and ver >= ON_FAILURE_SINCE)
        for ev in EVENTS:
            groups = new_hooks.get(ev)
            new_hooks[ev] = (groups if isinstance(groups, list) else []) + [{"hooks": [copy.deepcopy(h)]}]
        for w in warnings_for(data, h["url"]):
            print("warning: " + w, file=out)
    if new_hooks:
        new["hooks"] = new_hooks
    else:
        new.pop("hooks", None)
    before, after = _dump(data) if exists else "", _dump(new)
    shown = accounts.tilde(str(path))
    diff = "".join(difflib.unified_diff(_mask(before).splitlines(True), _mask(after).splitlines(True),
                                        shown + " (before)", shown + " (after)"))
    print("account %s: %s" % (label, shown), file=out)
    if not remove:
        print(EFFECTS % (TIMEOUT, label), file=out)
    if before == after:
        print("no change", file=out)
    else:
        print(diff, end="", file=out)
    if dry_run:
        print("dry run: nothing written", file=out)
        return 0
    if not remove:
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
    if remove:
        try:
            secret_path(label).unlink()
        except FileNotFoundError:
            pass
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="loopster sessions hooks",
                                 description="Live session events: add or remove the Loopster http hooks in one "
                                 "account's user settings.json (backup first, prints the change). Runs only "
                                 "when you call it.")
    sub = ap.add_subparsers(dest="cmd", metavar="install|remove")
    sub.required = True
    for name, text in (("install", "add one http handler per event (SessionStart, UserPromptSubmit, PreToolUse, "
                                   "Notification, Stop, SessionEnd)"),
                       ("remove", "take exactly the Loopster handlers out again and delete the secret")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--account", metavar="<label>", required=True, help="see loopster accounts list")
        p.add_argument("--dry-run", action="store_true", help="print the change only")
    args = ap.parse_args(argv)
    return change(args.account, remove=args.cmd == "remove", dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
