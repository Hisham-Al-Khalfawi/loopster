"""Preview channel route into interactive terminal sessions (FEATURES § 12.9, S039): the registrations and
message queues shared by the stdio channel server (engine/channel/server.py), `loopster web` and the chat box.

OFF by default: the machine policy key `channel` (off|on) in <kit home>/policy.json. While it is off nothing
registers, nothing is queued, and every channel route answers 403 with OFF.

Files, all owner-only, under <web state>/channels/ (folder 0700, files 0600; <web state> = LOOPSTER_WEB_STATE or
<kit home>/web/state):
  <id>.json        the registration the server writes: {id, secret, pid, ppid, cwd, started}. Writing it is the
                   registration (only the user's own processes can); the server removes it when stdin closes.
  <id>.queue.json  {queued: [{msg_id, content, sender, project}], sent: [times], msgs: {msg_id: project root}}:
                   the messages waiting for the server's next poll, the rate window and where replies go.
  <id>.lock        the queue lock.
A file-backed queue lets the CLI (`loopster chat send --target channel:<id>`) and `loopster web` share it; the
4.12 channel server takes its messages from it itself (`take`, every second), so no web server is needed.
A registration whose ppid (the Claude Code process) is dead is deleted with its queue.
"""
import hmac
import json
import os
import re
import secrets
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # kit folder: os_compat, config, controls
import os_compat  # noqa: E402

ID_RE = re.compile(r"^[0-9a-f]{16}\Z")
SECRET_RE = re.compile(r"^[0-9a-f]{64}\Z")
MSG_ID_RE = re.compile(r"^[0-9a-f]{12}\Z")
HEADER = "X-Loopster-Channel"
OFF = "the terminal chat channel is off on this machine"
QUEUE_MAX = 20                # messages waiting per channel
RATE = 10                     # messages a minute per channel
RATE_WINDOW = 60
POLL_HOLD = 25                # seconds a poll is held open
REPLY_MAX = 4000
MSGS_KEEP = 200               # msg_id → project root entries kept for replies
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class ChannelError(Exception):
    status = 400


class Off(ChannelError):
    status = 403


class Unknown(ChannelError):
    status = 404


class Full(ChannelError):
    status = 429


def kit_home():
    import config  # noqa: E402
    return Path(config.kit_home())


def state_dir():
    return Path(os.environ.get("LOOPSTER_WEB_STATE") or (kit_home() / "web" / "state")).resolve() / "channels"


def on():
    """The machine policy key `channel` is on (an unreadable or invalid policy reads as off)."""
    try:
        import controls  # noqa: E402
        return controls.read_policy()[0].get("channel") == "on"
    except Exception:
        return False


def _dir():
    return os_compat.private_dir(state_dir())   # 0700; Windows: owner-only ACL


def reg_path(cid):
    return state_dir() / (cid + ".json")


def queue_path(cid):
    return state_dir() / (cid + ".queue.json")


def _lock(cid):
    return os_compat.lock(state_dir() / (cid + ".lock"))


def _write_private(path, obj, exclusive=False):
    data = json.dumps(obj, ensure_ascii=False, sort_keys=True).encode("utf-8")
    if exclusive:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os_compat.O_BINARY, 0o600)
        target = None
    else:
        target, path = path, path.with_name(path.name + ".tmp")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os_compat.O_BINARY, 0o600)
    try:
        os_compat.private_file(fd)
        os.write(fd, data)
    finally:
        os.close(fd)
    if target is not None:
        os_compat.replace(str(path), str(target))


def register(cwd, pid, ppid, now=None):
    """(channel id, secret): writes <id>.json. The caller checks `on()` first."""
    d = _dir()
    while True:
        cid = secrets.token_hex(8)
        if not (d / (cid + ".json")).exists():
            break
    secret = secrets.token_hex(32)
    _write_private(d / (cid + ".json"), {"id": cid, "secret": secret, "pid": int(pid), "ppid": int(ppid),
                                         "cwd": str(cwd), "started": round(time.time() if now is None else now, 3)},
                   exclusive=True)
    return cid, secret


def unregister(cid):
    if not ID_RE.match(str(cid or "")):
        return
    for p in (reg_path(cid), queue_path(cid), state_dir() / (cid + ".lock"),
              queue_path(cid).with_name(queue_path(cid).name + ".tmp")):
        try:
            p.unlink()
        except OSError:
            pass


def load(cid):
    """The registration dict, or None when missing or malformed."""
    if not ID_RE.match(str(cid or "")):
        return None
    try:
        reg = json.loads(reg_path(cid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(reg, dict) or reg.get("id") != cid or not SECRET_RE.match(str(reg.get("secret") or "")):
        return None
    return reg


def _alive(reg):
    ppid = reg.get("ppid")
    return os_compat.pid_alive(ppid) if isinstance(ppid, int) and ppid > 1 else os_compat.pid_alive(reg.get("pid"))


def find(cid):
    """The live registration of CID, or None (a dead one is removed)."""
    reg = load(cid)
    if reg is None:
        return None
    if not _alive(reg):
        unregister(cid)
        return None
    return reg


def check(value):
    """The channel id when VALUE is `<id>:<secret>` of a live registration (constant-time compare), else None."""
    if not isinstance(value, str):
        return None
    cid, _, secret = value.strip().partition(":")
    if not ID_RE.match(cid) or not SECRET_RE.match(secret):
        return None
    reg = find(cid)
    if reg is None or not hmac.compare_digest(reg["secret"].encode(), secret.encode()):
        return None
    return cid


def public(reg):
    return {k: reg.get(k) for k in ("id", "pid", "ppid", "cwd", "started")}


def live():
    """The live registrations without their secrets, oldest first; dead ones are removed."""
    d = state_dir()
    if not d.is_dir():
        return []
    out = []
    for p in d.glob("*.json"):
        cid = p.name[:-len(".json")]
        if ID_RE.match(cid):
            reg = find(cid)
            if reg is not None:
                out.append(public(reg))
    return sorted(out, key=lambda r: (r.get("started") or 0, r["id"]))


def in_project(reg, root):
    """True when the registration's cwd is ROOT or inside it."""
    cwd, root = os.path.realpath(str(reg.get("cwd") or "")), os.path.realpath(str(root))
    return cwd == root or cwd.startswith(root.rstrip(os.sep) + os.sep)


def _read_q(cid):
    try:
        q = json.loads(queue_path(cid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        q = {}
    if not isinstance(q, dict):
        q = {}
    return {"queued": [m for m in q.get("queued") or [] if isinstance(m, dict)],
            "sent": [t for t in q.get("sent") or [] if isinstance(t, (int, float))],
            "msgs": q.get("msgs") if isinstance(q.get("msgs"), dict) else {}}


def enqueue(cid, text, sender, project, root, now=None):
    """Queue TEXT for channel CID; the msg_id. Off / Unknown / Full."""
    if not on():
        raise Off(OFF)
    if find(cid) is None:
        raise Unknown("no terminal session has registered channel %s" % cid)
    now = time.time() if now is None else now
    with _lock(cid):
        q = _read_q(cid)
        sent = [t for t in q["sent"] if now - t < RATE_WINDOW]
        if len(q["queued"]) >= QUEUE_MAX:
            raise Full("%d messages already wait for this terminal session" % QUEUE_MAX)
        if len(sent) >= RATE:
            raise Full("at most %d messages a minute to one terminal session" % RATE)
        msg_id = secrets.token_hex(6)
        q["queued"].append({"msg_id": msg_id, "content": text, "sender": str(sender), "project": str(project)})
        q["sent"] = sent + [now]
        msgs = dict(q["msgs"])
        msgs[msg_id] = os.path.realpath(str(root))
        q["msgs"] = dict(list(msgs.items())[-MSGS_KEEP:])
        _write_private(queue_path(cid), q)
    return msg_id


def take(cid):
    """The queued messages of CID, removed from the queue."""
    if not queue_path(cid).exists():
        return []
    with _lock(cid):
        q = _read_q(cid)
        out = q["queued"]
        if out:
            q["queued"] = []
            _write_private(queue_path(cid), q)
    return out


def msg_root(cid, msg_id):
    """The project root a message to CID came from (where its reply is logged), or None."""
    if not MSG_ID_RE.match(str(msg_id or "")):
        return None
    root = _read_q(cid)["msgs"].get(msg_id)
    return root if isinstance(root, str) else None


def drop_all():
    """Turning the key off drops every queued channel message (registrations stay; they stay inert)."""
    d = state_dir()
    if not d.is_dir():
        return
    for p in d.glob("*.queue.json"):
        try:
            p.unlink()
        except OSError:
            pass


def clean_reply(text):
    """A reply written by Claude: untrusted; control characters but newline and tab removed, capped."""
    if not isinstance(text, str):
        return ""
    return CONTROL.sub("", text.replace("\r\n", "\n")).strip()[:REPLY_MAX]
