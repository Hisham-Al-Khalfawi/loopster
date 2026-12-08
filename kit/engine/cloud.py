#!/usr/bin/env python3
"""Claude Code cloud sessions on claude.ai/code (FEATURES § 12.5), only through the documented `claude` CLI:
create (`claude --cloud "<task>"`), register, send (`claude -p --cloud <id> --output-format json`, the message on
stdin), list and remove. No status, transcript or reply: "Status and replies: open it on claude.ai".

Registry `<kit home>/cloud-sessions.json` (0600, Windows ACL owner only, atomic writes under a lock, at most 200
entries): {"version": 1, "sessions": [{id, account, platform, title, created, added, last_sent, last_result}]}.
An id matches ^(session|cse)_[A-Za-z0-9]{8,64}$; the only link the kit builds is https://claude.ai/code/<id>.
`remove` drops the registry entry only: it never archives or deletes the cloud session.

API: parse_ref(text) -> id; link(id); find_id(output); list_sessions(); add(ref, title, account, platform);
create(task, account, root, platform); send(ref, message); remove(ref); find_platform(project, cwd).
CLI (also `loopster cloud`):
  cloud.py new "<task>" [--account <a>] [--project <path|id>]
  cloud.py add <id|url> [--title <t>] [--account <a>] [--project <path|id>]
  cloud.py list [--json]
  cloud.py send <id|url> "<message>"
  cloud.py remove <id|url>
"""
import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))         # accounts, sessions
sys.path.insert(0, str(HERE.parent))  # kit folder: config, os_compat, controls
import accounts  # noqa: E402

ID_PART = r"(?:session|cse)_[A-Za-z0-9]{8,64}"
ID_RE = re.compile(r"^" + ID_PART + r"\Z")
URL_RE = re.compile(r"^(?:https://)?claude\.ai/code/(" + ID_PART + r")(?:\?[^\s#]*)?\Z")
FIND_RE = re.compile(r"(?<![A-Za-z0-9.@/])(?:https://)?claude\.ai/code/(" + ID_PART + r")(?![A-Za-z0-9_])")
LINK = "https://claude.ai/code/"
FIELDS = ("id", "account", "platform", "title", "created", "added", "last_sent", "last_result")
MAX_ENTRIES = 200
TASK_MAX = 4000
MSG_MAX = 8000
TITLE_MAX = 80
RESULT_MAX = 200
SEND_GAP = 5                 # seconds between two sends to one session
CREATE_TIMEOUT = 120
SEND_TIMEOUT = 60
OUT_CAP = 1024 * 1024
CMD_META = re.compile(r'[&|<>^%"\r\n]')
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
PLATFORM_RE = re.compile(r"^[A-Za-z0-9._-]{1,200}\Z")
STATEMENT = ("The cloud session clones this repository's GitHub remote at the current branch, or uploads a copy "
             "of the local repository when it is not on GitHub.")
STATUS_TEXT = "Status and replies: open it on claude.ai"

_tries = {}                  # id -> last send attempt (this process)
_child_lock = threading.Lock()


class CloudError(Exception):
    code = 400


class NotRegistered(CloudError):
    code = 404


class RateLimited(CloudError):
    code = 429


class Busy(CloudError):
    code = 409


class ChildError(CloudError):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


# --- ids and links ----------------------------------------------------------------------------------------
def parse_ref(text):
    """The checked id from an id or a [https://]claude.ai/code/<id>[?…] link; anything else is refused."""
    if isinstance(text, str):
        if ID_RE.match(text):
            return text
        m = URL_RE.match(text)
        if m:
            return m.group(1)
    raise CloudError("not a cloud session id or claude.ai/code link: give session_… / cse_… or "
                     "https://claude.ai/code/<id>")


def link(sid):
    if not isinstance(sid, str) or not ID_RE.match(sid):
        raise CloudError("bad cloud session id")
    return LINK + sid


def find_id(output):
    m = FIND_RE.search(output or "")
    return m.group(1) if m else None


def clean(text, n):
    return CONTROL.sub("", str(text or ""))[:n]


# --- registry ---------------------------------------------------------------------------------------------
def registry_path():
    return accounts.kit_home() / "cloud-sessions.json"


def _entry(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not ID_RE.match(raw["id"]):
        return None
    e = {k: None for k in FIELDS}
    e["id"] = raw["id"]
    acc = raw.get("account")
    e["account"] = acc if isinstance(acc, str) and accounts.LABEL_RE.match(acc) else accounts.DEFAULT
    plat = raw.get("platform")
    e["platform"] = plat if isinstance(plat, str) and PLATFORM_RE.match(plat) else None
    e["title"] = clean(raw.get("title"), TITLE_MAX)
    for k in ("created", "added", "last_sent"):
        v = raw.get(k)
        e[k] = v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    e["last_result"] = clean(raw.get("last_result"), RESULT_MAX) if raw.get("last_result") else None
    return e


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as e:
        raise CloudError("cannot read %s: %s" % (path.name, getattr(e, "strerror", None) or "not JSON"))
    raw = data.get("sessions") if isinstance(data, dict) else None
    out = [e for e in (_entry(r) for r in (raw if isinstance(raw, list) else [])) if e]
    return out[:MAX_ENTRIES]


def _write(path, sessions):
    accounts.write_conf(path, json.dumps({"version": 1, "sessions": sessions}, indent=1, sort_keys=True) + "\n")


class _Edit:
    """with _Edit() as sessions: … — read under the lock, written back on a clean exit."""

    def __enter__(self):
        import os_compat  # noqa: E402
        self.path = registry_path()
        self.lock = os_compat.lock(self.path.with_name(".cloud-sessions.lock"), wait=10)
        self.lock.__enter__()
        if not self.lock.ok:
            self.lock.__exit__(None, None, None)
            raise Busy("the cloud registry is locked by another command")
        try:
            self.sessions = _read(self.path)
        except BaseException:
            self.lock.__exit__(None, None, None)
            raise
        return self.sessions

    def __exit__(self, kind, *rest):
        try:
            if kind is None:
                _write(self.path, self.sessions)
        finally:
            self.lock.__exit__(None, None, None)


def list_sessions():
    """Registry entries with their link (reads only; no file is written)."""
    return [dict(e, link=link(e["id"])) for e in _read(registry_path())]


def _find(sessions, sid):
    for e in sessions:
        if e["id"] == sid:
            return e
    raise NotRegistered("cloud session %s is not registered (see loopster cloud list)" % sid)


def _account(label):
    label = label or accounts.DEFAULT
    try:
        accs = accounts.claude_accounts(accounts.load())
        accounts.find(label, accs)
    except accounts.AccountsError as e:
        raise CloudError(str(e))
    return label, accs


def add(ref, title=None, account=None, platform=None, now=None, created=None):
    sid = parse_ref(ref)
    label, _ = _account(account)
    if platform is not None and not PLATFORM_RE.match(str(platform)):
        raise CloudError("bad project id")
    now = time.time() if now is None else now
    with _Edit() as sessions:
        if any(e["id"] == sid for e in sessions):
            raise CloudError("cloud session %s is already registered" % sid)
        if len(sessions) >= MAX_ENTRIES:
            raise CloudError("at most %d cloud sessions are registered: remove one first" % MAX_ENTRIES)
        e = {"id": sid, "account": label, "platform": platform, "title": clean(title, TITLE_MAX),
             "created": created, "added": now, "last_sent": None, "last_result": None}
        sessions.append(e)
    return dict(e)


def remove(ref):
    sid = parse_ref(ref)
    with _Edit() as sessions:
        e = _find(sessions, sid)
        sessions.remove(e)
    return e


# --- children ---------------------------------------------------------------------------------------------
def _check_text(text, limit, starts, what, exe=None):
    if not isinstance(text, str) or not text.strip():
        raise CloudError("%s is empty" % what)
    if len(text) > limit:
        raise CloudError("%s is longer than %d characters" % (what, limit))
    if "\x00" in text:
        raise CloudError("%s holds a NUL character" % what)
    if text.lstrip()[:1] in starts:
        raise CloudError("%s may not start with %s" % (what, " or ".join("'%s'" % s for s in starts)))
    if exe and os.path.splitext(str(exe))[1].lower() in (".cmd", ".bat") and CMD_META.search(text):
        raise CloudError("%s holds a character cmd.exe would read (& | < > ^ %% \" or a line break), and claude "
                         "here is a .cmd file" % what)


def check_task(task, exe=None):
    _check_text(task, TASK_MAX, ("-", "/", "!"), "the task", exe)


def check_message(msg):
    _check_text(msg, MSG_MAX, ("/", "!"), "the message")


def _exe(env):
    exe = accounts.claude_bin(env)
    if not exe:
        raise ChildError(500, "claude not found")
    return exe


def _mask(text, env):
    try:
        import sessions  # noqa: E402
        return sessions.mask(text, env)
    except ImportError:
        return text


def _run(run, argv, env, cwd, timeout, stdin_text=None):
    if not _child_lock.acquire(blocking=False):
        raise Busy("another cloud command is running: try again when it ends")
    try:
        kw = {"input": stdin_text} if stdin_text is not None else {"stdin": subprocess.DEVNULL}
        try:
            p = run(argv, env=env, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=timeout, **kw)
        except subprocess.TimeoutExpired:
            raise ChildError(504, "claude did not answer within %d s" % timeout)
        except OSError as e:
            raise ChildError(500, "cannot run claude: %s" % e.strerror)
    finally:
        _child_lock.release()
    return p.returncode, (p.stdout or "")[:OUT_CAP], (p.stderr or "")[:OUT_CAP]


def create(task, account=None, root=None, platform=None, env=None, now=None, run=subprocess.run,
           timeout=CREATE_TIMEOUT):
    """`claude --cloud <task>` in ROOT; registers the first claude.ai/code/<id> in the output. {ok, id, entry}
    or {ok: false, error, tail} (the output's last 5 lines, cleaned) when the output names no session."""
    label, accs = _account(account)
    env = accounts.env_for(label, accs, env)
    exe = _exe(env)
    check_task(task, exe)
    cwd = str(root) if root else None
    rc, out, err = _run(run, [exe, "--cloud", task], env, cwd, timeout)
    sid = find_id(out) or find_id(err)
    if sid is None:
        lines = [clean(_mask(x, env), 300) for x in (out + err).strip().splitlines() if x.strip()][-5:]
        why = "exit %d; " % rc if rc else ""
        return {"ok": False, "id": None, "tail": lines,
                "error": "%sno claude.ai/code link in the output: register it with `loopster cloud add <id|url>`"
                         % why}
    now = time.time() if now is None else now
    try:
        e = add(sid, title=task.strip()[:TITLE_MAX], account=label, platform=platform, now=now, created=now)
    except CloudError as x:
        if "already registered" not in str(x):
            raise
        e = _find(_read(registry_path()), sid)
    return {"ok": True, "id": sid, "entry": e, "link": link(sid)}


def send(ref, message, env=None, now=None, run=subprocess.run, timeout=SEND_TIMEOUT):
    """`claude -p --cloud <id> --output-format json` with MESSAGE on stdin (never on the command line).
    {ok, id, result}; `result` is "sent", "error: <claude's error>" or "configuration error: <stderr line>"."""
    sid = parse_ref(ref)
    check_message(message)
    e = _find(_read(registry_path()), sid)
    now = time.time() if now is None else now
    last = max(e.get("last_sent") or 0, _tries.get(sid, 0))
    if last and now - last < SEND_GAP:
        raise RateLimited("one message every %d s per cloud session: wait %d s" % (SEND_GAP, SEND_GAP - (now - last)
                                                                                    + 0.999))
    label, accs = _account(e["account"])
    env = accounts.env_for(label, accs, env)
    exe = _exe(env)
    _tries[sid] = now
    rc, out, err = _run(run, [exe, "-p", "--cloud", sid, "--output-format", "json"], env,
                        str(accounts.kit_home()) if accounts.kit_home().is_dir() else None, timeout, message)
    try:
        data = json.loads(out)
    except ValueError:
        data = None
    if isinstance(data, dict) and data.get("ok") is True:
        ok, result = True, "sent"
    elif isinstance(data, dict) and "ok" in data:
        ok, result = False, "error: " + clean(_mask(str(data.get("error") or "unknown error"), env), RESULT_MAX)
    else:
        first = next((x for x in err.splitlines() if x.strip()), "") or ("exit %d" % rc)
        ok, result = False, "configuration error: " + clean(_mask(first.strip(), env), RESULT_MAX)
    with _Edit() as sessions:
        try:
            cur = _find(sessions, sid)
        except NotRegistered:
            cur = None
        if cur is not None:
            if ok:
                cur["last_sent"] = now
            cur["last_result"] = result[:RESULT_MAX]
    return {"ok": ok, "id": sid, "result": result}


# --- platforms and audit ----------------------------------------------------------------------------------
def platform_id(root):
    import sessions  # noqa: E402
    return sessions.platform_id(root)


def _is_platform(d):
    """`loopster/` or a 4.x folder not migrated yet (RENAME.md § 5); either runner, as before."""
    import aliases  # noqa: E402
    return aliases.platform_folder(d, ps1=True) is not None


def find_platform(project=None, cwd=None):
    """(platform id, root): PROJECT is a folder or a platform id; without it the platform holding CWD, else
    (None, CWD)."""
    if project:
        if os.path.isdir(project):
            root = os.path.realpath(project)
            return (platform_id(root) if _is_platform(root) else None), root
        if PLATFORM_RE.match(project):
            import sessions  # noqa: E402
            for r in sessions.platform_roots():
                if platform_id(r) == project:
                    return project, r
        raise NotRegistered("no project %r (give its folder or its id)" % project)
    d = os.path.realpath(cwd or os.getcwd())
    probe = d
    while True:
        if _is_platform(probe):
            return platform_id(probe), probe
        up = os.path.dirname(probe)
        if up == probe:
            return None, d
        probe = up


def audit(root, action, sid, result="ok", src=None):
    """`cloud <action> <id>` into the platform's controls.log (never the message or task text)."""
    if not root:
        return
    try:
        import controls  # noqa: E402
        import aliases  # noqa: E402
        lp = Path(root) / (aliases.platform_folder(root, ps1=True) or "loopster")
        controls.audit(lp, "cloud", action, None, sid, result=result, src=src)
    except Exception:
        pass


# --- CLI --------------------------------------------------------------------------------------------------
def _when(ts):
    if not isinstance(ts, (int, float)):
        return "–"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def cmd_list(args):
    rows = list_sessions()
    if args.json:
        print(json.dumps(rows, indent=1))
        return 0
    if not rows:
        print("No cloud session registered. Create one with `loopster cloud new \"<task>\"` or register one with "
              "`loopster cloud add <id|url>`.")
        return 0
    for e in rows:
        print("%s  %s" % (e["id"], e["title"] or "(no title)"))
        print("  account %s · project %s · last send %s%s" % (e["account"], e["platform"] or "–",
                                                              _when(e["last_sent"]),
                                                              " · " + e["last_result"] if e["last_result"] else ""))
        print("  " + e["link"])
    print(STATUS_TEXT + ".")
    return 0


def cmd_new(args):
    plat, root = find_platform(args.project)
    print(STATEMENT)
    r = create(args.task, account=args.account, root=root, platform=plat)
    if not r["ok"]:
        for x in r["tail"]:
            print("  " + x)
        print("cloud: " + r["error"], file=sys.stderr)
        audit(root, "new", "-", result="no link")
        return 1
    audit(root, "new", r["id"])
    print("created %s\n  %s" % (r["id"], r["link"]))
    return 0


def cmd_add(args):
    plat = None
    if args.project:
        plat, root = find_platform(args.project)
    e = add(args.ref, title=args.title, account=args.account, platform=plat)
    print("registered %s\n  %s" % (e["id"], link(e["id"])))
    return 0


def cmd_send(args):
    r = send(args.ref, args.message)
    print("%s: %s" % (r["id"], r["result"]))
    return 0 if r["ok"] else 1


def cmd_remove(args):
    e = remove(args.ref)
    print("removed %s from the registry (the cloud session itself is kept on claude.ai)" % e["id"])
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="loopster cloud", description="Claude Code cloud sessions (claude.ai/code) "
                                 "through the claude CLI: new, add, list, send, remove. "
                                 "File: <kit home>/cloud-sessions.json. " + STATUS_TEXT + ".")
    sub = ap.add_subparsers(dest="cmd", metavar="new|add|list|send|remove")
    p = sub.add_parser("new", help="create a cloud session for this project (claude --cloud)")
    p.add_argument("task")
    p.add_argument("--account")
    p.add_argument("--project", help="the project's folder or id (default: the current directory's)")
    p = sub.add_parser("add", help="register an existing cloud session by id or link")
    p.add_argument("ref", metavar="id|url")
    p.add_argument("--title")
    p.add_argument("--account")
    p.add_argument("--project")
    p = sub.add_parser("list", help="the registered cloud sessions and their links")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("send", help="queue one message into a cloud session (it travels on stdin)")
    p.add_argument("ref", metavar="id|url")
    p.add_argument("message")
    p = sub.add_parser("remove", help="drop a registry entry (never archives the cloud session)")
    p.add_argument("ref", metavar="id|url")
    args = ap.parse_args(argv)
    if not args.cmd:
        args = ap.parse_args(["list"] + list(argv if argv is not None else sys.argv[1:]))
    try:
        return {"new": cmd_new, "add": cmd_add, "list": cmd_list, "send": cmd_send,
                "remove": cmd_remove}[args.cmd](args)
    except CloudError as e:
        print("cloud: " + str(e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
