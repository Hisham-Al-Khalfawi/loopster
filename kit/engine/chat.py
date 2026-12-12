#!/usr/bin/env python3
"""Chat box engine (FEATURES § 12.8): one message to one target of one project, logged per platform.

Targets (`<kind>[:<id>]`):
  note[:<step>]       a note under a pending step through the platform's own `loopster/controls.py request note`
                      (text on stdin; one line, at most 1000 characters); default = the next step to start.
                      While the runner is active the request is queued and applied between attempts.
  bg:<session_id>     `[claude, --resume, <session_id>, --bg, <msg>]` for a background session of this project
                      whose process has exited (`"message" in actions`, sessions.py); the session's account
                      environment, cwd = its folder, 60 s. A `note:` line = Claude Code started a copy.
  cloud:<id>          cloud.py `send` (message on stdin) to a cloud session registered for this project.
  channel:<id>        the preview channel (§ 12.9, S039); refused while the machine policy key `channel` is off.

Limits: at most 4000 characters, no control character but newline and tab; bg and channel messages may not
start with `/`, `!` or `-`, cloud ones not with `/` or `!`; with claude.cmd a bg message may not hold cmd.exe
metacharacters; at most 10 messages a minute per project; one `claude` child at a time (cloud.py's lock).
Argv lists only, never a shell.

Log `loopster/.state/chat.jsonl` (0600; last 500 entries or 1 MB): {time, actor, target, text, result, from}.
Audit lines in controls.log (kind `chat`) carry the target and the length, never the text.

API: parse_target(t); check_text(text, kind, exe); targets(root); send(root, target, text, actor, src);
read_log(root, n); append_log(root, entry); channel_reply(cid, msg_id, text).
CLI (also `loopster chat`):
  chat.py send [--project <path|id>] [--target <t>] "<msg>" | --file <path|->
  chat.py targets [--project <path|id>] [--json]
  chat.py log [--project <path|id>] [--n 50] [--json]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))         # accounts, sessions, cloud
sys.path.insert(0, str(HERE.parent))  # kit folder: os_compat, controls
import accounts  # noqa: E402
import channels  # noqa: E402
import cloud  # noqa: E402
import os_compat  # noqa: E402
import sessions  # noqa: E402

MSG_MAX = 4000
NOTE_MAX = 1000
RATE = 10                     # messages a minute per project
RATE_WINDOW = 60
BG_TIMEOUT = 60
NOTE_TIMEOUT = 60
LOG_KEEP = 500
LOG_BYTES = 1024 * 1024
RESULT_MAX = 200
KINDS = ("note", "bg", "cloud", "channel")
STEP_RE = re.compile(r"^S[0-9a-z]{1,16}\Z")
CHANNEL_RE = re.compile(r"^[0-9a-f]{16}\Z")
ACTOR_RE = re.compile(r"^[A-Za-z0-9._:@-]{1,64}\Z")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
CMD_META = re.compile(r'[&|<>^%"\r\n]')
PENDING_RE = re.compile(r"^- \[ \] \*\*(S[0-9a-z]{1,16})\*\*")
UUID_FIND = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
CHANNEL_OFF = "the terminal chat channel is off on this machine"
NOTE_RUNNING = "A note under the running step reaches only its next attempt."
CMDLINE_TEXT = "A background-session message travels on the command line: your own processes can see it while " \
               "claude runs."
CHANNEL_QUEUED = "queued: the terminal session gets it within a few seconds"
SERVER = HERE / "channel" / "server.py"


def _channel_send(root, channel_id, text, actor):
    """Queue TEXT for the terminal session of CHANNEL_ID (FEATURES § 12.9); {ok, result}."""
    try:
        channels.enqueue(channel_id, text, actor, platform_id(root), root)
    except channels.Off as e:
        raise Refused(str(e))
    except channels.Unknown as e:
        raise NotFound(str(e))
    except channels.Full as e:
        raise RateLimited(str(e))
    return {"ok": True, "result": CHANNEL_QUEUED}


channel_send = _channel_send  # callable(root, channel_id, text, actor) -> {ok, result}; tests may replace it


def channel_reply(cid, msg_id, text, now=None):
    """The `reply` of terminal session CID to message MSG_ID (FEATURES § 12.9): the text is untrusted (cleaned,
    capped at 4000), logged `from: session` in the chat log of the project the message came from, the log entry.
    Shared by the channel server's own file transport (HUB-REMOTE § 4.2) and the 4.11 route POST
    /api/channel/reply. Refused (403) while the key is off, ChatError when empty, NotFound for an unknown msg_id."""
    if not channels.on():
        raise Refused(channels.OFF)
    clean = channels.clean_reply(text)
    if not clean:
        raise ChatError("the reply is empty")
    root = channels.msg_root(cid, msg_id)
    if root is None or not any(os.path.isdir(os.path.join(root, f)) for f in ("loopster", "loop")):  # names: old (4.x loop/)
        raise NotFound("unknown msg_id")
    return append_log(root, {"time": round(time.time() if now is None else now, 3), "actor": "session",
                             "target": "channel:" + cid, "text": clean, "result": "", "from": "session",
                             "msg_id": msg_id})


class ChatError(Exception):
    code, status = 2, 400


class NotFound(ChatError):
    status = 404


class Refused(ChatError):
    status = 403


class RateLimited(ChatError):
    code, status = 3, 429


class Busy(ChatError):
    code, status = 3, 409


# --- targets and text ---------------------------------------------------------------------------------------
def parse_target(t):
    """(kind, id) of a target; id None for the default note. ChatError when malformed."""
    if not isinstance(t, str) or not t:
        raise ChatError("no target (note[:<step>], bg:<session id>, cloud:<id> or channel:<id>)")
    kind, _, tid = t.partition(":")
    if kind == "note" and t == "note":
        return "note", None
    if kind == "note" and STEP_RE.match(tid):
        return "note", tid
    if kind == "bg" and sessions.UUID_RE.match(tid):
        return "bg", tid.lower()
    if kind == "cloud" and cloud.ID_RE.match(tid):
        return "cloud", tid
    if kind == "channel" and CHANNEL_RE.match(tid):
        return "channel", tid
    raise ChatError("bad target %r (note[:<step>], bg:<session id>, cloud:<id> or channel:<id>)" % t[:80])


def check_text(text, kind, exe=None):
    if not isinstance(text, str) or not text.strip():
        raise ChatError("the message is empty")
    limit = NOTE_MAX if kind == "note" else MSG_MAX
    if len(text) > limit:
        raise ChatError("the message is longer than %d characters" % limit)
    if CONTROL.search(text):
        raise ChatError("the message holds a control character (only newline and tab are allowed)")
    if kind == "note" and ("\n" in text.strip() or "\r" in text):
        raise ChatError("a step note is one line")
    starts = {"bg": "/!-", "channel": "/!-", "cloud": "/!"}.get(kind, "")
    if starts and text.lstrip()[:1] in starts:
        raise ChatError("the message may not start with %s" % " or ".join("'%s'" % c for c in starts))
    if kind == "bg" and exe and os.path.splitext(str(exe))[1].lower() in (".cmd", ".bat") and CMD_META.search(text):
        raise ChatError("the message holds a character cmd.exe would read (& | < > ^ % \" or a line break), and "
                        "claude here is a .cmd file")


def platform_id(root):
    return sessions.platform_id(str(root))


def pending_steps(root):
    try:
        text = (Path(root) / "loopster" / "TASKS.md").read_text(encoding="utf-8")
    except OSError:
        return []
    return [m.group(1) for m in (PENDING_RE.match(x) for x in text.splitlines()) if m]


def _runner_active(root):
    try:
        return bool(os_compat.runner_active(Path(root) / "loopster"))
    except Exception:
        return False


def channel_on():
    try:
        import controls  # noqa: E402
        return controls.read_policy()[0].get("channel") == "on"
    except Exception:
        return False


def _collect(root):
    roots = sorted(set(sessions.platform_roots()) | {os.path.realpath(str(root))})
    return sessions.collect(roots=roots)


def _bg_sessions(root, collect):
    pid = platform_id(root)
    data = (collect or (lambda: _collect(root)))()
    for a in data.get("accounts", []):
        for s in a.get("sessions", []):
            if "message" in (s.get("actions") or []) and s.get("platform") == pid and s.get("session_id"):
                yield s


def _cloud_sessions(root):
    pid = platform_id(root)
    try:
        return [e for e in cloud.list_sessions() if e.get("platform") == pid]
    except cloud.CloudError:
        return []


def targets(root, collect=None):
    """{project, targets: [{target, kind, label[, default]}], channel, note_running, cmdline}."""
    out = []
    for i, sid in enumerate(pending_steps(root)):
        t = {"target": "note:" + sid, "kind": "note", "label": "note under " + sid}
        if i == 0:
            t["default"] = True
        out.append(t)
    try:
        for s in _bg_sessions(root, collect):
            out.append({"target": "bg:" + s["session_id"], "kind": "bg", "account": s.get("account"),
                        "label": "background session " + (s.get("name") or s["session_id"][:8])})
    except Exception:
        pass
    for e in _cloud_sessions(root):
        out.append({"target": "cloud:" + e["id"], "kind": "cloud", "account": e.get("account"),
                    "label": "cloud session " + (e.get("title") or e["id"]), "link": cloud.link(e["id"])})
    on = channel_on()
    if on:
        for c in channels.live():
            if channels.in_project(c, root):
                out.append({"target": "channel:" + c["id"], "kind": "channel",
                            "label": "terminal session in %s (process %s)" % (os.path.basename(c["cwd"]) or c["cwd"],
                                                                             c.get("ppid"))})
    return {"project": platform_id(root), "targets": out, "channel": on, "note_running": NOTE_RUNNING,
            "cmdline": CMDLINE_TEXT}


# --- log ----------------------------------------------------------------------------------------------------
def log_path(root):
    return Path(root) / "loopster" / ".state" / "chat.jsonl"


def _rows(p):
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for x in lines:
        try:
            r = json.loads(x)
        except ValueError:
            continue
        if isinstance(r, dict) and isinstance(r.get("target"), str):
            out.append(r)
    return out


def read_log(root, n=50):
    rows = _rows(log_path(root))
    return rows[-n:] if n and n > 0 else rows


def append_log(root, entry):
    p = log_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    with os_compat.lock(p.with_name("chat.lock")):
        lines = [json.dumps(r, ensure_ascii=False, sort_keys=True) for r in _rows(p)]
        lines.append(json.dumps(entry, ensure_ascii=False, sort_keys=True))
        lines = lines[-LOG_KEEP:]
        size = sum(len(x.encode()) + 1 for x in lines)
        while len(lines) > 1 and size > LOG_BYTES:
            size -= len(lines.pop(0).encode()) + 1
        tmp = p.with_name("chat.jsonl.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os_compat.O_BINARY, 0o600)
        try:
            os_compat.private_file(fd)
            os.write(fd, ("\n".join(lines) + "\n").encode())
        finally:
            os.close(fd)
        os_compat.owner_only(tmp)   # Windows: owner-only ACL (private_file is a no-op there)
        os_compat.replace(tmp, p)
    return entry


def _rate(root, now):
    recent = [r for r in read_log(root, n=0) if r.get("from") == "user" and isinstance(r.get("time"), (int, float))
              and now - RATE_WINDOW < r["time"] <= now]
    if len(recent) >= RATE:
        raise RateLimited("at most %d messages a minute per project: wait a moment" % RATE)


def audit(root, kind, tid, n, result, src=None):
    """`chat: <kind> <id> <n> chars → <result>` in controls.log; never the text."""
    try:
        import controls  # noqa: E402
        controls.audit(Path(root) / "loopster", "chat", kind, None, "%s %d chars" % (tid or "-", n),
                       result=result, src=src)
    except Exception:
        pass


# --- sending ------------------------------------------------------------------------------------------------
def _clean(text, n=RESULT_MAX):
    return " ".join(CONTROL.sub("", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text or "")).split())[:n]


def _send_note(root, sid, text, actor, src, run):
    steps = pending_steps(root)
    if sid is None:
        if not steps:
            raise ChatError("no pending step to take a note")
        sid = steps[0]
    loop = Path(root) / "loopster"
    ctl = loop / "controls.py"
    if not ctl.is_file():
        raise ChatError("this project's Loopster has no controls.py (upgrade it)")
    busy = _runner_active(root)
    argv = [sys.executable, "-B", str(ctl), "--loop-dir", str(loop), "--source", src]
    if actor and ACTOR_RE.match(actor):
        argv += ["--actor", actor]
    argv += ["request", "note", "--step=" + sid, "--json"] + (["--no-apply"] if busy else [])
    target = "note:" + sid
    try:
        p = run(argv, input=text.strip(), capture_output=True, text=True, errors="replace", timeout=NOTE_TIMEOUT)
    except subprocess.TimeoutExpired:
        return target, False, "error: controls.py did not answer within %d s" % NOTE_TIMEOUT
    except OSError as e:
        return target, False, "error: cannot run controls.py: %s" % e.strerror
    if p.returncode not in (0, 1):
        last = next((x for x in reversed((p.stderr or p.stdout or "").splitlines()) if x.strip()), "")
        last = last[len("controls: "):] if last.startswith("controls: ") else last
        return target, False, "refused: " + _clean(last or "exit %d" % p.returncode)
    try:
        res = json.loads(p.stdout).get("apply")
    except (ValueError, AttributeError):
        res = None
        if p.returncode:
            return target, False, "error: controls.py exit %d" % p.returncode
    if res is None or res.get("busy"):
        return target, True, "queued: the runner applies it between attempts"
    infos = [str(r.get("info") or "") for r in res.get("results", []) if r.get("status") != "applied"]
    if res.get("failed"):
        return target, False, "error: " + _clean(next((x for x in infos if x), "the note was not added"))
    if res.get("applied"):
        return target, True, "added under " + sid
    why = next((x for x in infos + list(res.get("reasons") or []) if x), "")
    return target, True, "queued" + (": " + _clean(why) if why else "")


def _send_bg(root, sid, text, collect, run, timeout):
    s = next((x for x in _bg_sessions(root, collect) if x["session_id"] == sid), None)
    if s is None:
        raise NotFound("background session %s cannot take a message here (exited background sessions of this "
                       "project only; see loopster chat targets)" % sid)
    cwd = s.get("cwd")
    if not cwd or not os.path.isdir(cwd):
        raise ChatError("the session's folder no longer exists")
    try:
        env = accounts.env_for(s.get("account") or accounts.DEFAULT)
    except accounts.AccountsError as e:
        raise ChatError(str(e))
    exe = accounts.claude_bin(env)
    if not exe:
        raise ChatError("claude not found")
    check_text(text, "bg", exe)
    try:
        rc, out, err = cloud._run(run, [exe, "--resume", sid, "--bg", text], env, cwd, timeout)
    except cloud.Busy:
        raise Busy("another claude command is running: try again when it ends")
    except cloud.ChildError as e:
        return False, "error: " + _clean(str(e)), None
    if rc:
        first = next((x for x in err.splitlines() if x.strip()), "") or next(
            (x for x in out.splitlines() if x.strip()), "") or "exit %d" % rc
        return False, "error: " + _clean(sessions.mask(first, env)), None
    for line in out.splitlines() + err.splitlines():
        if line.strip().lower().startswith("note:"):
            ids = [x.lower() for x in UUID_FIND.findall(line) if x.lower() != sid]
            if ids:
                return True, "Claude Code started a copy: " + ids[0], ids[0]
            return True, "Claude Code started a copy: " + _clean(sessions.mask(line.strip()[5:], env)), None
    return True, "sent", None


def _send_cloud(root, cid, text, run):
    if not any(e["id"] == cid for e in _cloud_sessions(root)):
        raise NotFound("cloud session %s is not registered for this project (see loopster cloud list)" % cid)
    try:
        r = cloud.send(cid, text, run=run)
    except cloud.RateLimited as e:
        raise RateLimited(str(e))
    except cloud.Busy:
        raise Busy("another claude command is running: try again when it ends")
    except cloud.NotRegistered as e:
        raise NotFound(str(e))
    except cloud.ChildError as e:
        return False, "error: " + _clean(str(e))
    except cloud.CloudError as e:
        raise ChatError(str(e))
    return bool(r.get("ok")), r.get("result") or ""


def send(root, target, text, actor=None, src="cli", now=None, run=subprocess.run, collect=None, timeout=None):
    """Send TEXT to TARGET of the project at ROOT. {ok, target, result[, copy], entry}. Refusals before any
    child (bad target or text, rate, busy, unknown target, channel off) raise ChatError subclasses and are
    not logged; a send that ran is logged and audited, failed or not."""
    root = os.path.realpath(str(root))
    kind, tid = parse_target(target)
    if kind == "channel" and not channel_on():
        raise Refused(CHANNEL_OFF)
    check_text(text, kind)
    now = time.time() if now is None else now
    _rate(root, now)
    actor = actor or os.environ.get("LOOPSTER_CONTROLS_ACTOR") or os_compat.user_name()
    src = src if src in ("cli", "web", "hub") else "cli"
    copy = None
    if kind == "note":
        target, ok, result = _send_note(root, tid, text, actor, src, run)
    elif kind == "bg":
        ok, result, copy = _send_bg(root, tid, text, collect, run, BG_TIMEOUT if timeout is None else timeout)
    elif kind == "cloud":
        ok, result = _send_cloud(root, tid, text, run)
    else:
        if channel_send is None:
            raise NotFound("no terminal session has registered channel %s" % tid)
        r = channel_send(root, tid, text, actor)
        ok, result = bool(r.get("ok")), str(r.get("result") or "")
    result = result[:RESULT_MAX]
    entry = {"time": round(now, 3), "actor": actor, "target": target, "text": text, "result": result,
             "from": "user"}
    append_log(root, entry)
    audit(root, kind, target.partition(":")[2], len(text), result if ok else "failed: " + result, src)
    out = {"ok": ok, "target": target, "result": result, "entry": entry}
    if copy:
        out["copy"] = copy
    return out


# --- CLI ----------------------------------------------------------------------------------------------------
def _when(ts):
    if not isinstance(ts, (int, float)):
        return "–"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def _root(project):
    try:
        _, root = cloud.find_platform(project)
    except cloud.CloudError as e:
        raise ChatError(str(e))
    if not (Path(root) / "loopster").is_dir():
        raise ChatError("%s is not a project with Loopster (give --project <folder|id>)" % root)
    return root


def cmd_send(args):
    if args.file is not None:
        if args.message is not None:
            raise ChatError("give the message or --file, not both")
        if args.file == "-":
            text = sys.stdin.read()
        else:
            try:
                text = Path(args.file).read_text(encoding="utf-8")
            except OSError as e:
                raise ChatError("cannot read %s: %s" % (args.file, e.strerror))
        text = text.rstrip("\n")
    elif args.message is not None:
        text = args.message
    else:
        raise ChatError("no message (give it as an argument, or --file <path|->)")
    r = send(_root(args.project), args.target, text)
    print("%s: %s" % (r["target"], r["result"]))
    if r["target"].startswith("bg:"):
        print(CMDLINE_TEXT)
    return 0 if r["ok"] else 1


def cmd_targets(args):
    t = targets(_root(args.project))
    if args.json:
        print(json.dumps(t, indent=1, ensure_ascii=False))
        return 0
    for x in t["targets"]:
        print("%-46s %s%s" % (x["target"], x["label"], "  (default)" if x.get("default") else ""))
    if not t["targets"]:
        print("No target: no pending step, background session or cloud session for this project.")
    print(NOTE_RUNNING)
    print("Terminal sessions (preview channel): " + ("on" if t["channel"] else "off on this machine"))
    return 0


def cmd_log(args):
    rows = read_log(_root(args.project), n=args.n)
    if args.json:
        print(json.dumps(rows, indent=1, ensure_ascii=False))
        return 0
    if not rows:
        print("No chat messages yet.")
    for r in rows:
        who = "session" if r.get("from") == "session" else (r.get("actor") or "?")
        print("%s  %s → %s: %s" % (_when(r.get("time")), who, r.get("target"), r.get("text", "")))
        if r.get("result"):
            print("    " + str(r["result"]))
    return 0


def channel_setup(account=None):
    """The setup text of `loopster chat channel`: printed, never applied (FEATURES § 12.9)."""
    server = str(SERVER.resolve())
    win = os.name == "nt"
    cmd, args = ("py", ["-3", "-B", server]) if win else ("python3", ["-B", server])
    shown = " ".join([cmd] + args[:-1] + ['"%s"' % server if win or " " in server else server])
    prefix = ""
    if account:
        try:
            acc = accounts.find(account, accounts.claude_accounts(accounts.load()))
        except Exception as e:
            raise ChatError(str(e))
        cfg = None if acc.get("default") else acc.get("config_dir")
        if cfg:
            prefix = ('$env:CLAUDE_CONFIG_DIR="%s"; ' if win else 'CLAUDE_CONFIG_DIR="%s" ') % cfg
    entry = {"mcpServers": {"loopster": {"command": cmd, "args": args}}}
    on = channel_on()
    return "\n".join([
        "Loopster chat into terminal sessions (preview channel): " + ("on" if on else "off on this machine"),
        "" if on else "Turn it on first: loopster controls policy set channel on (or the Controls drawer, after unlock).",
        "",
        "1. Add the channel server to Claude Code once (user scope):",
        "   " + prefix + "claude mcp add --scope user loopster -- " + shown,
        "   or put this entry into a project's .mcp.json:",
        "   " + json.dumps(entry, indent=1).replace("\n", "\n   "),
        "2. Start the terminal session with the channel loaded:",
        "   " + prefix + "claude --dangerously-load-development-channels server:loopster",
        "   Claude Code asks once to confirm and shows \"Channels (experimental)\".",
        "3. Keep loopster web running; the session appears as a chat target of its project.",
        "",
        "Channels are a Claude Code research preview: they need claude.ai or Console API-key sign-in (not Bedrock,",
        "Agent Platform or Foundry); claude.ai Team and Enterprise organisations must turn on channelsEnabled.",
        "Loopster never edits .mcp.json or ~/.claude.json, and never answers tool approval prompts.",
    ])


def cmd_channel(args):
    print(channel_setup(args.account))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="loopster chat", description="The chat box: a message to a Loopster step "
                                 "(note), a background session, a cloud session or (preview) a terminal session "
                                 "of one project. Log: loopster/.state/chat.jsonl.")
    sub = ap.add_subparsers(dest="cmd", metavar="send|targets|log|channel")
    p = sub.add_parser("send", help="send one message (default target: a note under the next step)")
    p.add_argument("message", nargs="?")
    p.add_argument("--target", default="note", help="note[:<step>] | bg:<session id> | cloud:<id> | channel:<id>")
    p.add_argument("--file", help="read the message from a file, or - for stdin")
    p.add_argument("--project", help="the project's folder or id (default: the current directory's)")
    p = sub.add_parser("targets", help="the targets this project offers")
    p.add_argument("--project")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("log", help="the last messages and their results")
    p.add_argument("--project")
    p.add_argument("--n", type=int, default=50)
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("channel", help="print how to start a terminal session with the preview channel")
    p.add_argument("--account", help="an account label of accounts.conf (its CLAUDE_CONFIG_DIR)")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help()
        return 2
    try:
        return {"send": cmd_send, "targets": cmd_targets, "log": cmd_log, "channel": cmd_channel}[args.cmd](args)
    except ChatError as e:
        print("chat: " + str(e), file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
