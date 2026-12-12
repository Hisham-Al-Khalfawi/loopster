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
CONTROL_VALUES = ("off", "view", "actions", "full")  # remote control levels (FEATURES § 12.7, HUB-REMOTE § 3.1)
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
LEVELS = {"off": 0, "view": 1, "actions": 2, "full": 3}
# HUB-REMOTE.md § 2.2: the GET routes a machine answers through `--dump get <route> [k=v…]`, used by both sides:
# route → (machine level, the hub token's permission besides `hub.view` (None = none), answer cap in bytes, hub
# cache seconds). Anything else is never read from a machine (tokens, permissions, config, channel poll, events).
_MB = 1024 * 1024
REMOTE_READS = dict(
    [(r, ("view", None, _MB, 10)) for r in ("/api/step", "/api/step-reports", "/api/step-report", "/api/timeline",
                                            "/api/series", "/api/brief", "/api/notify", "/api/undo-plan")] +
    [(r, ("view", "editor.drafts", _MB, 10)) for r in ("/api/drafts", "/api/draft", "/api/draft/base",
                                                       "/api/templates", "/api/template")] +
    [(r, ("view", None, _MB, 15)) for r in ("/api/controls", "/api/schedule", "/api/problems", "/api/gates",
                                            "/api/policy")] +
    [("/api/live", ("view", "view.live", _MB, 5)), ("/api/live-follow", ("view", "view.live", _MB, 5)),
     ("/api/live-history", ("view", "view.live", _MB, 60)),
     ("/api/activity", ("view", "view.work", _MB, 10)), ("/api/diff", ("view", "view.work", _MB, 10)),
     ("/api/sessions/events", ("view", "sessions.view", 256 * 1024, 5)),
     ("/api/chat", ("view", "chat.view", 512 * 1024, 10))])
CHAT_SEND_VERB = "chat-send"  # the hub action that sends chat (HUB-REMOTE § 3.2); a send drops the chat log cache
READ_CACHE_MAX = 16 * _MB  # the hub's answer cache per machine (HUB-REMOTE § 2.2); the oldest entries go first
# the reads the `platform` bundle also carries at `view` (§ 2.1): route → its key in the bundle
BUNDLE_ROUTES = {"/api/controls": "controls", "/api/schedule": "schedule", "/api/problems": "problems",
                 "/api/gates": "gates", "/api/step-reports": "step_reports", "/api/policy": "policy"}
GET_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,30}\Z")  # the machine's `get` pattern (server DUMP_KEY_RE)
GET_VALUE_RE = re.compile(r"^[A-Za-z0-9._:/-]{0,200}\Z")
SCOPE_MAX = 300  # the machine's longest scope (server DUMP_SCOPE_MAX)
# HUB-REMOTE.md § 2.3: the Live screen stream (`--dump follow`), one per machine and STREAMS_MAX in all; these limits
# replace MAX_OUTPUT for it: one line (a frame), bytes a minute, the event cache per machine, the idle stop
STREAM_LINE_MAX = 576 * 1024
STREAM_MINUTE_MAX = 4 * _MB
STREAM_CACHE_MAX = 8 * _MB
STREAM_IDLE = 30
STREAMS_MAX = 2
STREAM_FRESH = 10  # s: an older last frame (or a stopped stream) answers nothing; the page reads `get` meanwhile
STREAM_FIRST_WAIT = 3  # s a page read waits for a new stream's first frame before it reads `get`
LIVE_LIMIT_DEFAULT, LIVE_LIMIT_MAX = 500, 2000  # the machine's /api/live `limit` (engine/activity.py)
LIVE_NUM_RE = re.compile(r"^[0-9]{1,9}\Z")
PANE_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}/[A-Za-z0-9._-]{1,120}/a[0-9]{1,9}\Z")  # "<program>/<step>/a<n>"
FRAME_PANE_KEYS = ("program", "step", "attempt", "running", "next", "more", "total", "partial", "running_call")
FRAME_STICKY = ("attempts", "summary", "job")  # the machine sends them only when they changed: the last one is kept
FOLLOW_REFUSALS = ("level", "scope", "unknown platform", "monitoring", "live_view")
# `view` = every read of HUB-REMOTE.md § 2 and no verb; `off` = the summary and project drill-down only
# `actions` = the local runner and Schedule buttons, plus the read verbs they need (runner state, schedule list)
ACTION_VERBS = ("pause", "release", "resume", "stop", "stop-after-program", "kill", "schedule-add",
                "schedule-cancel", "controls-show", "schedule-show", "retry-now")
# `full` = settings, requests, queue, program editor (read verbs included), upgrade, autostart, notify test
FULL_VERBS = ("control", "save-defaults", "note", "append-step", "defer", "undefer", "undo-step", "request-cancel",
              "queue-reorder", "queue-hold", "queue-release", "queue-remove", "queue-restore", "queue-program",
              "draft-save", "draft-delete", "draft-submit", "draft-check", "drafts", "draft-get", "draft-base",
              "templates", "template", "undo-plan", "whatif", "upgrade", "autostart", "notify-test",
              "resolve", "skip", "gate-answer", "scheduler-start", CHAT_SEND_VERB, "cloud", "policy-set")
# HUB-REMOTE § 3.2: the verbs new in 4.12; never sent to a machine whose dump has no `remote_api` 2 (an older one
# answers an unknown verb with 400)
NEW_VERBS = ("retry-now", "resolve", "skip", "gate-answer", "scheduler-start", CHAT_SEND_VERB, "cloud", "policy-set")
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
            "accounts", "sessions", "remote_control", "overview", "remote_api", "forced")
# HUB-REMOTE § 2.1: the `platform` bundle's extras from a machine at `view` (kept only in a platform dump, as objects)
EXTRA_KEYS = ("controls", "schedule", "problems", "gates", "step_reports", "policy")
# FEATURES § 12.2: what a dump's accounts and sessions may carry (never pid, root, config_dir or events)
ACCOUNT_KEYS = ("label", "note", "default", "plan_usage", "agent", "provider", "provider_name", "key_env", "set_up",
                "plan_usage_supported", "hooks")
HOOK_STATES = ("off", "web", "file")  # HUB-REMOTE § 2.1: how a machine's hooks report live events per account
CLOUD_KEYS = ("id", "account", "platform", "title", "created", "added", "last_sent", "last_result", "link", "project")
# HUB-REMOTE § 2.1, § 2.4: the local routes a machine's `sessions [all]` read answers on the hub (route → key of
# the answer), its cap and its cache time; they need `sessions.view` besides `hub.view` (as the local Sessions page)
SESSION_READS = {"/api/accounts": "accounts", "/api/sessions": "sessions", "/api/cloud": "cloud"}
SESSIONS_READ_MAX = 512 * 1024
SESSIONS_TTL = 30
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
            "problems", "problems_red", "live_view")  # FEATURES § 14.10: red + amber, red; a 4.1 remote sends neither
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
                if not value or value.startswith("-") or len(value) > 400 or '"' in value:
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


def get_words(route, pairs):
    """The `get` scope words for a route of REMOTE_READS and its query pairs [(key, value)] (HUB-REMOTE § 2.1);
    ValueError for a route outside the table or a pair the machine's pattern refuses."""
    if route not in REMOTE_READS:
        raise ValueError("route")
    words = ["get", route]
    for k, v in pairs:
        if not isinstance(k, str) or not isinstance(v, str) or not GET_KEY_RE.match(k) or not GET_VALUE_RE.match(v):
            raise ValueError("query")
        words.append("%s=%s" % (k, v))
    if len(" ".join(words)) > SCOPE_MAX:
        raise ValueError("query")
    return words


def _pin_ok(pin):
    """A Live screen pin "<program>/<step>" the machine takes (server `_dump_follow_ok`)."""
    parts = pin.split("/") if isinstance(pin, str) else []
    return len(parts) == 2 and all(ID_RE.match(x) and x not in (".", "..") for x in parts)


def remote_command(host, scope="summary", pid=None, os_kind=None):
    """The fixed remote command string: one of the dump forms, nothing else (`get`: PID holds `get_words`)."""
    if scope == "get":
        if not isinstance(pid, list) or pid[:1] != ["get"] or get_words(pid[1], [
                tuple(w.split("=", 1)) for w in pid[2:]]) != pid:
            raise ValueError("bad get scope")
        tail = " " + " ".join(pid)
    elif scope == "platform":
        if not isinstance(pid, str) or not ID_RE.match(pid):
            raise ValueError("bad platform id")
        tail = " platform " + pid
    elif scope == "summary":
        tail = " summary"
    elif scope == "sessions":  # PID: None, or "all" (HUB-REMOTE § 2.1)
        if pid not in (None, "all"):
            raise ValueError("bad sessions scope")
        tail = " sessions" + (" all" if pid else "")
    elif scope == "follow":  # PID: [platform id, "<program>/<step>" pins…] (HUB-REMOTE § 2.3)
        if not isinstance(pid, list) or not pid or not isinstance(pid[0], str) or not ID_RE.match(pid[0]) or \
                not all(_pin_ok(x) for x in pid[1:]):
            raise ValueError("bad follow scope")
        tail = " follow " + " ".join(pid)
        if len(tail) > SCOPE_MAX:
            raise ValueError("bad follow scope")
    else:
        raise ValueError("bad scope")
    kind = os_kind or host.get("os") or "auto"
    return (WINDOWS_CMD if kind == "windows" else POSIX_CMD) + tail


HARDEN = ("-o", "ControlMaster=no", "-o", "ControlPath=none", "-o", "PasswordAuthentication=no",
          "-o", "KbdInteractiveAuthentication=no", "-o", "UpdateHostKeys=no", "-o", "RemoteCommand=none")
FOUND_HOST_RE = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._-]{0,252}\Z")  # hubfind's checks (HUB-REMOTE § 1.2)
FOUND_USER_RE = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._-]{0,63}\Z")


def _known_value(paths):
    """`"a" "b"`: each path double-quoted (a Windows profile path can hold spaces); ValueError on a path that cannot be
    quoted (a `"`, a line break, NUL) — that machine is skipped (HUB-REMOTE § 1.4)."""
    for p in paths:
        if not isinstance(p, str) or not p or any(c in p for c in '"\r\n\0'):
            raise ValueError("a known_hosts path that cannot be quoted")
    return " ".join('"%s"' % p for p in paths)


def identity_option(path):
    """`IdentityFile="<path>"`: the only key ssh may use. Never `-i`: OpenSSH skips a missing `-i` file and then adds
    the user's default keys (~/.ssh/id_*), so a hub with no key yet would log in with the user's own key and run the
    hub's command without its forced-command limit (HUB-REMOTE § 1.4). An `IdentityFile` counts even when the file is
    missing. `%` is doubled (ssh expands `%` tokens there); ValueError on a path that cannot be quoted."""
    path = os.path.expanduser(path)
    if not isinstance(path, str) or not path or any(c in path for c in '"\r\n\0'):
        raise ValueError("a key file path that cannot be quoted")
    return 'IdentityFile="%s"' % path.replace("%", "%%")


def found_options(r):
    """The `-F none` head of a found machine's argv from the values `hubfind.resolve()` checked (HUB-REMOTE § 1.4):
    the user's SSH config is never read, so none of its IdentityFile, LocalCommand, RemoteCommand, forwardings, proxies
    or ControlMaster apply. ValueError when the values fail the checks again or the machine needs a jump host."""
    user, name, port, alias = r.get("user"), r.get("hostname"), r.get("port"), r.get("hostkeyalias")
    if not isinstance(user, str) or not FOUND_USER_RE.match(user) or not isinstance(name, str) \
            or not FOUND_HOST_RE.match(name) or type(port) is not int or not 1 <= port <= 65535 \
            or (alias is not None and (not isinstance(alias, str) or not FOUND_HOST_RE.match(alias))):
        raise ValueError("bad resolved values")
    if r.get("jump"):
        raise ValueError("reached through another computer: not probed")
    users, globs = list(r.get("known_user") or []), list(r.get("known_global") or [])
    if not users and not globs:
        raise ValueError("no known_hosts file")
    # An empty list reads the other one again: with `-F none` OpenSSH would otherwise fall back to its defaults.
    out = ["-F", "none", "-l", user, "-p", str(port)]
    if alias:
        out += ["-o", "HostKeyAlias=" + alias]
    return out + ["-o", "UserKnownHostsFile=" + _known_value(users or globs),
                  "-o", "GlobalKnownHostsFile=" + _known_value(globs or users)]


def ssh_argv(host, command, ssh=None):
    """The ssh argv (FEATURES § 10.2, HUB-REMOTE § 6.2): batch mode, known host keys only, every forwarding off, no
    connection sharing, no password or keyboard prompt, no host key updates, no config RemoteCommand, timeouts; with an
    identity only that key (no agent). A found machine (`host["resolved"]`, § 1.4) uses the `-F none` form with its
    resolved values and always the hub key."""
    t = int(host.get("timeout") or 10)
    resolved = host.get("resolved")
    if resolved is not None and not host.get("identity"):
        raise ValueError("a found machine is reached with the hub key only")
    argv = list(ssh or ssh_command()) + ["-T"]
    if resolved is not None:
        argv += found_options(resolved)
    argv += ["-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ForwardAgent=no",
             "-o", "ForwardX11=no", "-o", "ClearAllForwardings=yes", "-o", "PermitLocalCommand=no",
             "-o", "ConnectTimeout=%d" % t, "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2"]
    argv += HARDEN
    if host.get("identity"):
        argv += ["-o", "IdentitiesOnly=yes", "-o", identity_option(host["identity"]), "-o", "IdentityAgent=none"]
    if resolved is not None:
        return argv + ["--", resolved["hostname"], command]
    return argv + ["-p", str(int(host.get("port") or 22)), "--", host["ssh"], command]


def effective_level(hub_control, remote_cap):
    """The lower of the hub's `control =` and the remote's reported cap; anything unknown or absent is off."""
    a = LEVELS.get(hub_control) if isinstance(hub_control, str) else None
    b = LEVELS.get(remote_cap) if isinstance(remote_cap, str) else None
    if a is None or b is None:
        return "off"
    return CONTROL_VALUES[min(a, b)]


def verb_level(verb):
    """"actions", "full", or None for a verb no level allows (tokens, accounts, hooks …)."""
    if verb in ACTION_VERBS:
        return "actions"
    if verb in FULL_VERBS:
        return "full"
    return None


def verb_api(verb):
    """The `remote_api` a machine needs to take VERB: 2 for the verbs new in 4.12, else 1."""
    return 2 if verb in NEW_VERBS else 1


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


def _cap(v, depth=0, strmax=STR_MAX):
    if depth > DEPTH_MAX:
        return None
    if isinstance(v, str):
        return v[:strmax]
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return v if v == v and abs(v) < 1e18 else None
    if isinstance(v, list):
        return [_cap(x, depth + 1, strmax) for x in v[:LIST_MAX]]
    if isinstance(v, dict):
        return {k[:64]: _cap(x, depth + 1, strmax) for k, x in list(v.items())[:LIST_MAX] if isinstance(k, str)}
    return None


def _pick(d, keys):
    return {k: _cap(d[k]) for k in keys if k in d}


def check_accounts(v):
    """A dump's `accounts` through ACCOUNT_KEYS (`hooks` one of HOOK_STATES); None when it is not a list."""
    if not isinstance(v, list):
        return None
    out = [_pick(a, ACCOUNT_KEYS) for a in v[:ACCOUNTS_MAX] if isinstance(a, dict)]
    for a in out:
        if "hooks" in a and a["hooks"] not in HOOK_STATES:
            del a["hooks"]
    return out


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


def _texts(v):
    return [_cap(x) for x in v[:50] if isinstance(x, str)] if isinstance(v, list) else []


def check_sessions_dump(obj):
    """{accounts, sessions, cloud} of a machine's `sessions [all]` answer (HUB-REMOTE § 2.1), each shaped as the
    local /api/accounts, /api/sessions and /api/cloud answer and kept through the allowlists (no pid, root,
    config_dir); ReadRefused for the machine's refusals, ValueError for anything else."""
    if not isinstance(obj, dict) or obj.get("dump") != 1:
        raise ValueError("not a Loopster dump (schema 1)")
    err = obj.get("error")
    if err in ("level", "cap", "scope"):
        raise ReadRefused(err)
    if err:
        raise ValueError("remote: %s" % str(err)[:200])
    acc, sess, cl = obj.get("accounts"), obj.get("sessions"), obj.get("cloud")
    if obj.get("scope") != "sessions" or not isinstance(acc, dict) or not isinstance(cl, dict) or \
            not (sess is None or isinstance(sess, dict)):
        raise ValueError("invalid answer (not a sessions read)")
    accounts = {"accounts": check_accounts(acc.get("accounts")) or [], "errors": _texts(acc.get("errors")),
                "configured": acc.get("configured") is True}
    sessions = {"accounts": check_sessions(sess.get("accounts")) or [], "errors": _texts(sess.get("errors"))} \
        if sess is not None else {"accounts": [], "errors": [], "configured": False}
    rows = cl.get("sessions") if isinstance(cl.get("sessions"), list) else []
    projects = cl.get("projects") if isinstance(cl.get("projects"), list) else []
    cloud = {"sessions": [_pick(r, CLOUD_KEYS) for r in rows[:SESSIONS_MAX] if isinstance(r, dict)],
             "error": _cap(cl["error"]) if isinstance(cl.get("error"), str) else None,
             "statement": _cap(cl.get("statement")) if isinstance(cl.get("statement"), str) else "",
             "status_text": _cap(cl.get("status_text")) if isinstance(cl.get("status_text"), str) else "",
             "projects": [_pick(r, ("id", "name")) for r in projects[:500] if isinstance(r, dict)]}
    return {"accounts": accounts, "sessions": sessions, "cloud": cloud}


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
                                                                        "remote_control", "overview", "remote_api",
                                                                        "forced", "os")}
    # HUB-REMOTE § 2.1: what the machine can answer (absent = an older machine, remote_api 1) and whether the key
    # ran under its forced command (§ 6.1); a wrong shape is dropped
    ra = obj.get("remote_api")
    if isinstance(ra, int) and not isinstance(ra, bool) and 1 <= ra <= 99:
        out["remote_api"] = ra
    if isinstance(obj.get("forced"), bool):
        out["forced"] = obj["forced"]
    if obj.get("os") in ("posix", "windows"):  # 4.12: the machine's system, for its claude.cmd chat rule (§ 3.2)
        out["os"] = obj["os"]
    if scope == "platform":
        for k in EXTRA_KEYS:
            if isinstance(obj.get(k), dict):
                out[k] = _cap(obj[k])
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
        row = {k: _cap(r[k]) for k in ROW_KEYS if k in r}
        if "live_view" in row and not isinstance(row["live_view"], bool):
            del row["live_view"]
        out["platforms"].append(row)
    if scope == "platform":
        for k in ("snapshot", "tree", "log"):
            if not isinstance(out.get(k), dict):
                raise ValueError("platform dump without %s" % k)
    return out


class ReadRefused(ValueError):
    """A machine's refusal of a `get` (HUB-REMOTE § 2.1): kind is level, route, cap or scope."""

    def __init__(self, kind):
        super().__init__("remote: %s" % kind)
        self.kind = kind


def check_get(obj, route):
    """(status, answer) of a machine's `get` answer for ROUTE, the answer capped as the table says; ReadRefused for
    the machine's own refusals, ValueError for anything that is not such an answer."""
    if not isinstance(obj, dict) or obj.get("dump") != 1:
        raise ValueError("not a Loopster dump (schema 1)")
    err = obj.get("error")
    if err in ("level", "route", "cap", "scope"):
        raise ReadRefused(err)
    if err:
        raise ValueError("remote: %s" % str(err)[:200])
    status = obj.get("status")
    if obj.get("scope") != "get" or obj.get("route") != route or not isinstance(status, int) \
            or isinstance(status, bool) or not 100 <= status <= 599 or "answer" not in obj:
        raise ValueError("invalid answer (not a read of %s)" % route)
    return status, _cap(obj["answer"], strmax=REMOTE_READS[route][2])


class ReadCache:
    """The hub's answers of `get` reads (HUB-REMOTE § 2.2): per machine, per key, at most `limit` bytes of answers
    per machine (the oldest go first); an entry is used while younger than the cache time the caller gives."""

    def __init__(self, limit=READ_CACHE_MAX):
        self.limit = limit
        self.lock = threading.Lock()
        self.hosts = {}  # host -> {key: (at, status, answer, size)} in insertion order
        self.sizes = {}

    def get(self, host, key, ttl, now):
        with self.lock:
            e = self.hosts.get(host, {}).get(key)
            if e is None or now - e[0] >= ttl:
                return None
            return e[1], e[2]

    def put(self, host, key, at, status, answer):
        size = len(json.dumps(answer, separators=(",", ":")))
        with self.lock:
            rows = self.hosts.setdefault(host, {})
            old = rows.pop(key, None)
            total = self.sizes.get(host, 0) - (old[3] if old else 0)
            if size <= self.limit:
                rows[key] = (at, status, answer, size)
                total += size
                while total > self.limit:
                    first = next(iter(rows))
                    total -= rows.pop(first)[3]
            self.sizes[host] = total

    def drop(self, host, key=None):
        """Forget machine HOST's answers, or only its answer for KEY (the `get` words after `get`)."""
        with self.lock:
            if key is None:
                self.hosts.pop(host, None)
                self.sizes.pop(host, None)
                return
            old = self.hosts.get(host, {}).pop(key, None)
            if old is not None:
                self.sizes[host] = self.sizes.get(host, 0) - old[3]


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
            if n < MAX_STDERR:  # only the first 64 KB is kept (HUB-REMOTE § 1.4); the rest is drained
                err.append(chunk[:MAX_STDERR - n])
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


def check_frame(obj):
    """(seq, follow, panes) of one `--dump follow` frame (HUB-REMOTE § 2.3), strings capped by the line limit;
    ReadRefused for the machine's refusals, ValueError("invalid frame") for anything else."""
    if not isinstance(obj, dict) or obj.get("dump") != 1:
        raise ValueError("invalid frame (not a Loopster dump)")
    err = obj.get("error")
    if err:
        if err in FOLLOW_REFUSALS:
            raise ReadRefused(err)
        raise ValueError("remote: %s" % str(err)[:200])
    seq, fol, panes = obj.get("seq"), obj.get("follow"), obj.get("panes")
    if obj.get("scope") != "follow" or not isinstance(seq, int) or isinstance(seq, bool) or \
            not isinstance(fol, dict) or not isinstance(panes, dict):
        raise ValueError("invalid frame")
    out = {}
    for key, p in panes.items():
        evs = p.get("events") if isinstance(p, dict) else None
        if not isinstance(key, str) or not PANE_RE.match(key) or not isinstance(evs, list) or not all(
                isinstance(e, dict) and isinstance(e.get("i"), int) and not isinstance(e["i"], bool) for e in evs):
            raise ValueError("invalid frame (pane)")
        nxt = p.get("next")
        if not isinstance(nxt, int) or isinstance(nxt, bool):
            raise ValueError("invalid frame (pane)")
        q = {k: _cap(p[k], strmax=STREAM_LINE_MAX) for k in FRAME_PANE_KEYS + FRAME_STICKY if k in p}
        q["events"] = [_cap(e, strmax=STREAM_LINE_MAX) for e in evs[:LIST_MAX]]
        q["cut"] = p.get("cut") is True
        out[key] = q
    return seq, _cap(fol, strmax=STREAM_LINE_MAX), out


class StreamBusy(Exception):
    """STREAMS_MAX Live screen streams already run for other machines: the page reads `get` every 5 s instead."""


class Stream:
    """One machine's Live screen stream (HUB-REMOTE § 2.3): its `--dump follow` process with a reader thread, the
    last frame, the per-attempt event cache (`cached`), its stderr (64 KB) and the back-off after a failure. Made and
    driven by `Streams`; `touch()` on every page read, or it stops STREAM_IDLE s after the last one."""

    def __init__(self, owner, host):
        self.owner = owner
        self.name = host["name"]
        self.host = host
        self.pid, self.pins = None, ()
        self.proc = None
        self.gen = 0  # bumped by every start and stop: an old reader thread leaves the state alone
        self.frame = None
        self.frame_at = None
        self.cache = {}  # "<program>/<step>/a<n>" → {start, next, events, bytes, <pane fields>}; oldest first
        self.stderr = b""
        self.error = self.refused = None
        self.error_at = None
        self.fails = 0
        self.retry_at = 0
        self.last_read = owner.clock()
        self.lock = threading.Lock()

    def touch(self):
        self.last_read = self.owner.clock()

    def alive(self):
        p = self.proc
        return p is not None and p.poll() is None

    def cached(self, key):
        """A copy of the cached attempt KEY ({start, next, events, …}) or None. `events` hold every event from
        `start` on (the machine's `i`); an earlier `since` must be read with `get`."""
        with self.lock:
            c = self.cache.get(key)
            return None if c is None else dict(c, events=list(c["events"]))

    def cache_bytes(self):
        with self.lock:
            return sum(c["bytes"] for c in self.cache.values())

    def _start(self, pid, pins):
        """Start the process (the caller holds the owner's lock and stopped any earlier one)."""
        host = self.host
        argv = ssh_argv(host, remote_command(host, "follow", [pid] + list(pins),
                                             self.owner.os_kind(host)), self.owner.ssh)
        if pid != self.pid:
            self.cache, self.frame, self.frame_at = {}, None, None  # another project: nothing of the old one stays
        self.pid, self.pins = pid, tuple(pins)
        self.gen += 1
        self.stderr, self.error, self.refused = b"", None, None
        self.last_read = self.owner.clock()
        self.owner.calls += 1
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    close_fds=True)
        except OSError as e:
            self.proc = None
            self._fail("cannot start ssh: %s" % e)
            return
        self.proc = proc
        gen = self.gen
        threading.Thread(target=self._read_err, args=(proc, gen), name="hub-stream-err", daemon=True).start()
        threading.Thread(target=self._read, args=(proc, gen), name="hub-stream", daemon=True).start()

    def _stop(self):
        """End the process: close its stdin (the machine ends the stream), kill it if it lingers."""
        self.gen += 1
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    def _fail(self, message, refused=None):
        now = self.owner.clock()
        self.error, self.refused, self.error_at = message, refused, now
        self.fails += 1
        self.retry_at = now + min(BACKOFF_MAX, int(self.host.get("interval") or 15) * 2 ** self.fails)

    def _read_err(self, proc, gen):
        kept = []
        n = 0
        while True:
            try:
                chunk = proc.stderr.read(8192)
            except (OSError, ValueError):
                break
            if not chunk:
                break
            if n < MAX_STDERR:  # the first 64 KB is kept; the rest is drained
                kept.append(chunk[:MAX_STDERR - n])
                if gen == self.gen or self.proc is None:
                    self.stderr = b"".join(kept)
            n += len(chunk)
        try:
            proc.stderr.close()
        except OSError:
            pass

    def _read(self, proc, gen):
        """The reader thread: one line at a time, each checked; a line over the line cap, more than the per-minute
        bytes or a frame that fails the check kills the stream (back-off as a poll); nobody reading stops it."""
        o = self.owner
        window, total, problem, refused, idle = [], 0, None, None, False
        while True:
            try:
                line = proc.stdout.readline(o.line_max + 1)
            except (OSError, ValueError):
                break
            if not line:
                break
            if len(line) > o.line_max or not line.endswith(b"\n"):
                problem = "a Live screen message was longer than %d bytes" % o.line_max
                break
            now = o.clock()
            window.append((now, len(line)))
            total += len(line)
            while window and now - window[0][0] >= 60:
                total -= window.pop(0)[1]
            if total > o.minute_max:
                problem = "the Live screen sent more than %d bytes in a minute" % o.minute_max
                break
            try:
                obj = json.loads(line.decode("utf-8"))
                seq, fol, panes = check_frame(obj)
            except ReadRefused as e:
                problem, refused = "remote: %s" % e.kind, e.kind
                break
            except (UnicodeDecodeError, ValueError) as e:
                problem = str(e) if str(e).startswith(("invalid", "remote")) else "invalid frame (not JSON)"
                break
            with self.lock:
                if gen != self.gen:
                    break  # stopped or restarted meanwhile: the files are closed below, the state left alone
                self._apply(seq, fol, panes, now)
            if now - self.last_read >= o.idle:
                idle = True
                break
        if problem is not None or idle:
            try:
                proc.kill()
            except OSError:
                pass
        try:
            rc = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            rc = proc.wait()
        for f in (proc.stdout, proc.stdin):
            try:
                f.close()
            except OSError:
                pass
        with o.lock:
            if gen != self.gen:
                return
            self.gen += 1
            self.proc = None
            if problem is not None:
                self._fail(problem, refused)
            elif not idle and rc not in (0, None):  # the connection failed or dropped
                time.sleep(0.05)  # let the stderr thread keep the last of it
                self._fail(classify(self.host, rc, self.stderr.decode("utf-8", "replace")))

    def _apply(self, seq, fol, panes, now):
        """Keep the frame and merge its panes into the event cache (the caller holds self.lock)."""
        self.frame, self.frame_at = {"seq": seq, "follow": fol, "panes": sorted(panes)}, now
        self.error, self.refused, self.fails = None, None, 0
        for key, p in panes.items():
            c = self.cache.pop(key, None) or {"start": 0, "next": 0, "events": [], "bytes": 0}
            evs = p.pop("events")
            cut = p.pop("cut")
            if evs:
                first = evs[0]["i"]
                if first > c["next"] or first < c["start"] or (cut and first > c["start"] and not c["events"]):
                    keep, c["start"] = [], first  # a gap (cut, or a fresh stream after a restart)
                else:
                    keep = [e for e in c["events"] if e["i"] < first]  # drops the provisional (partial) event
                c["events"] = keep + evs
                c["bytes"] = sum(len(json.dumps(e, separators=(",", ":"))) for e in c["events"])
            c.update(p)
            self.cache[key] = c
        limit = self.owner.cache_max
        while sum(c["bytes"] for c in self.cache.values()) > limit and len(self.cache) > 1:
            self.cache.pop(next(iter(self.cache)))  # the oldest attempt goes first
        for c in self.cache.values():
            while c["bytes"] > limit and c["events"]:
                e = c["events"].pop(0)
                c["bytes"] -= len(json.dumps(e, separators=(",", ":")))
                c["start"] = c["events"][0]["i"] if c["events"] else c["next"]


class Streams:
    """The hub's Live screen streams (HUB-REMOTE § 2.3, § 2.4): one per machine, LIMIT in all. `open` starts or
    reuses a machine's stream (a new project or new pins restart it; while it backs off after a failure it is not
    started); `StreamBusy` when LIMIT other machines stream. Streams nobody read for IDLE s stop."""

    def __init__(self, ssh=None, clock=time.monotonic, limit=STREAMS_MAX, line_max=STREAM_LINE_MAX,
                 minute_max=STREAM_MINUTE_MAX, cache_max=STREAM_CACHE_MAX, idle=STREAM_IDLE, detected=None):
        self.ssh, self.clock, self.limit = ssh, clock, limit
        self.line_max, self.minute_max, self.cache_max, self.idle = line_max, minute_max, cache_max, idle
        self.detected = detected if detected is not None else {}  # the Poller's os = auto findings
        self.streams = {}
        self.lock = threading.Lock()
        self.calls = 0

    def os_kind(self, host):
        return self.detected.get(host["name"]) or host.get("os") or "auto"

    def sweep(self):
        """Stop the streams nobody read for IDLE s (the caller holds self.lock)."""
        now = self.clock()
        for s in self.streams.values():
            if s.proc is not None and now - s.last_read >= self.idle:
                s._stop()

    def open(self, host, pid, pins=()):
        """The Stream of HOST for platform PID and the pins ["<program>/<step>"…], touched (read now)."""
        pins = tuple(pins)
        remote_command(host, "follow", [pid] + list(pins))  # ValueError for a bad id or pin, before anything runs
        with self.lock:
            self.sweep()
            s = self.streams.get(host["name"])
            if s is None:
                s = self.streams[host["name"]] = Stream(self, host)
            s.host = host
            s.touch()
            if s.alive() and (s.pid, s.pins) == (pid, pins):
                return s
            if s.alive():
                s._stop()  # new pins or another project: one stream per machine
            elif (s.pid, s.pins) == (pid, pins) and s.error is not None and self.clock() < s.retry_at:
                return s  # backing off, as a poll does
            others = sum(1 for n, x in self.streams.items() if n != host["name"] and x.alive())
            if others >= self.limit:
                raise StreamBusy(host["name"])
            s._start(pid, pins)
            return s

    def get(self, name):
        """The stream of NAME (touched) or None."""
        with self.lock:
            self.sweep()
            s = self.streams.get(name)
            if s is not None:
                s.touch()
            return s

    def stop(self, name):
        with self.lock:
            s = self.streams.pop(name, None)
            if s is not None:
                s._stop()

    def stop_all(self):
        with self.lock:
            for s in self.streams.values():
                s._stop()
            self.streams = {}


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
        self.reads = ReadCache()  # `get` answers (HUB-REMOTE § 2.2)
        self.streams = Streams(ssh=ssh, detected=self.detected)  # Live screen streams (§ 2.3)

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
        if scope == "summary":  # the summary poll has its own connection (HUB-REMOTE § 2.4)
            return self._run_argv(argv, host)
        with self._lock((host["name"], "read")):  # one short read per machine at a time
            return self._run_argv(argv, host)

    def _run_argv(self, argv, host):
        with self.slots:
            self.calls += 1
            return run_ssh(argv, self._timeout(host))

    def bundle(self, name, route, pairs):
        """A read the `platform` bundle already carries (HUB-REMOTE § 2.1), while it is younger than the route's
        cache time: (200, answer), else None. Never reads over SSH."""
        key = BUNDLE_ROUTES.get(route)
        if key is None or len(pairs) != 1 or pairs[0][0] != "p":
            return None
        e = self.cache.get((name, "platform", pairs[0][1]))
        if not e or e.get("data") is None or e.get("at") is None or key not in e["data"]:
            return None
        if self.clock() - e["at"] >= REMOTE_READS[route][3]:
            return None
        return 200, e["data"][key]

    def live_follow(self, name, pid, pins=(), wait=STREAM_FIRST_WAIT):
        """(200, follow) of NAME's Live screen for platform PID (HUB-REMOTE § 2.3): its stream is opened, or touched
        (so call it on every page read), and its last frame's `follow` answers while it is fresh, waiting up to WAIT
        s for a new stream's first frame. None → read `get /api/live-follow` (5 s cache) instead: STREAMS_MAX other
        machines stream (the third Live screen), or the stream failed and backs off. ValueError for a bad id or pin."""
        try:
            s = self.streams.open(self.hosts[name], pid, pins)
        except StreamBusy:
            return None
        end = time.monotonic() + wait
        while True:
            fol = self._fresh_follow(s, pid)
            if fol is not None:
                return 200, fol
            if not s.alive() or time.monotonic() >= end:
                return None
            time.sleep(0.05)

    def _fresh_follow(self, s, pid):
        """The `follow` of stream S's last frame when it runs for PID and the frame is fresh, else None."""
        with s.lock:
            ok = s.pid == pid and s.frame is not None and s.frame_at is not None and \
                s.owner.clock() - s.frame_at < STREAM_FRESH
            fol = s.frame["follow"] if ok else None
        return fol if fol is not None and s.alive() else None

    def _slug(self, name, pid, key):
        """The program folder (slug) of the tree's program KEY: `active:<slug>` itself, else from the last
        `platform` bundle of PID; None when unknown (the read goes to `get`)."""
        if not isinstance(key, str):
            return None
        if key.startswith("active:"):
            slug = key[len("active:"):]
            return slug if ID_RE.match(slug) and slug not in (".", "..") else None
        e = self.cache.get((name, "platform", pid)) or {}
        progs = ((e.get("data") or {}).get("tree") or {}).get("programs")
        row = next((p for p in progs if isinstance(p, dict) and p.get("key") == key), None) \
            if isinstance(progs, list) else None
        slug = row.get("slug") if row else None
        return slug if isinstance(slug, str) and ID_RE.match(slug) and slug not in (".", "..") else None

    def stream_read(self, name, route, pairs):
        """(200, answer) of `/api/live-follow` or `/api/live` of NAME from its running Live screen stream (HUB-REMOTE
        § 2.3: the last fresh frame, the per-attempt event cache), shaped as the machine's own answer; None when the
        stream cannot answer it (no stream, another project, an attempt or a `since` outside the cache, an odd value):
        the read then goes through `read`. Never reads over SSH; touches the stream (the page still reads it)."""
        if route not in ("/api/live", "/api/live-follow"):
            return None
        q = dict(pairs)
        pid = q.get("p")
        if len(q) != len(pairs) or not pid:
            return None
        s = self.streams.get(name)
        fol = self._fresh_follow(s, pid) if s is not None else None
        if fol is None:
            return None
        if route == "/api/live-follow":
            return (200, fol) if set(q) == {"p"} else None
        if set(q) - {"p", "program", "step", "attempt", "since", "limit"}:
            return None
        key, step = q.get("program"), q.get("step")
        slug = self._slug(name, pid, key)
        if slug is None or not isinstance(step, str) or not ID_RE.match(step):
            return None
        if any(k in q and not LIVE_NUM_RE.match(q[k]) for k in ("attempt", "since", "limit")):
            return None
        since = int(q.get("since") or 0)
        limit = max(1, min(int(q.get("limit") or LIVE_LIMIT_DEFAULT), LIVE_LIMIT_MAX))
        prefix = "%s/%s/a" % (slug, step)
        if "attempt" in q:
            n = int(q["attempt"])
        else:
            with s.lock:
                ns = [int(k[len(prefix):]) for k in s.cache if k.startswith(prefix)]
            if not ns:
                return None
            n = max(ns)
        c = s.cached("%s%d" % (prefix, n))
        atts = c.get("attempts") if c else None
        if not isinstance(atts, list) or since < c["start"]:
            return None
        if "attempt" not in q:  # the machine's default: the running attempt, else the latest
            run = [a for a in atts if isinstance(a, dict) and a.get("running")]
            last = (run or [a for a in atts if isinstance(a, dict)] or [{}])[-1].get("attempt")
            if last != n:
                return None
        evs = [e for e in c["events"] if e["i"] >= since]
        part = evs[:limit]
        more = len(evs) > limit or bool(c.get("more"))
        partial = bool(part) and not more and part[-1].get("kind") == "partial"
        nxt = part[-1]["i"] + 1 if part else since
        if partial:
            nxt = part[-1]["i"]
        return 200, {"program": key, "slug": slug, "step": step, "attempts": atts, "attempt": n,
                     "running": bool(c.get("running")), "events": part, "next": nxt, "more": more,
                     "total": c.get("total") or 0, "partial": partial, "running_call": c.get("running_call"),
                     "job": c.get("job"), "summary": c.get("summary")}

    def read(self, name, route, pairs):
        """(status, answer) of one allow-listed read of `name` (HUB-REMOTE § 2.2, § 2.4): from the bundle or the
        cache while young enough, else one `get` over SSH (one short read per machine at a time; a second request
        for the same key waits and takes the first one's answer). Only 200 answers are cached. ValueError
        (ReadRefused for the machine's refusals) on any failure."""
        host = self.hosts[name]
        words = get_words(route, pairs)
        key = " ".join(words[1:])
        ttl = REMOTE_READS[route][3]
        got = self.bundle(name, route, pairs) or self.reads.get(name, key, ttl, self.clock())
        if got is not None:
            return got
        with self._lock((name, "read")):
            got = self.reads.get(name, key, ttl, self.clock())
            if got is not None:
                return got
            status, answer = check_get(self._remote_json(name, "get", words), route)
            if status == 200:
                self.reads.put(name, key, self.clock(), status, answer)
            return status, answer

    def after_action(self, name, pid, verb):
        """Called after an action was sent to machine NAME for project PID (HUB-REMOTE § 2.2): a chat send drops
        that project's cached chat log, so the next read shows the new message."""
        if verb == CHAT_SEND_VERB:
            self.reads.drop(name, " ".join(get_words("/api/chat", [("p", pid)])[1:]))

    def _remote_json(self, name, scope, pid, limit=None):
        """The JSON object one short read (SCOPE, PID as `remote_command` takes them) of NAME answers; the caller
        holds the machine's read lock. ValueError on a failed call, an answer over LIMIT bytes or not JSON."""
        host = self.hosts[name]
        kind = self.detected.get(name) or host["os"]
        argv = ssh_argv(host, remote_command(host, scope, pid, kind), self.ssh)
        rc, out, err, problem = self._run_argv(argv, host)
        if host["os"] == "auto" and kind != "windows" and rc not in (0, 2, None) and CMD_NOT_FOUND in err.lower():
            self.detected[name] = "windows"
            argv = ssh_argv(host, remote_command(host, scope, pid, "windows"), self.ssh)
            rc, out, err, problem = self._run_argv(argv, host)
        if problem == "timeout":
            raise ValueError("timed out after %d s" % self._timeout(host))
        if problem == "too large" or (limit is not None and len(out) > limit):
            raise ValueError("answer larger than %d KB" % ((limit or MAX_OUTPUT) // 1024))
        if rc not in (0, 2) or (rc == 2 and not out.strip()):  # 2 = the machine's own refusal or route error
            raise ValueError(classify(host, rc, err))
        try:
            return json.loads(out.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ValueError("invalid answer (not JSON)")

    def sessions_read(self, name, route, pairs):
        """(status, answer) of /api/accounts, /api/sessions[?all=1&account=<a>] or /api/cloud of NAME (HUB-REMOTE
        § 2.1, § 2.4): one `sessions [all]` read answers all three, cached SESSIONS_TTL s in `reads` (key
        `sessions` or `sessions all`); `account` keeps that account's group (404 when it has none). ValueError
        (ReadRefused for the machine's refusals) on a failed read, ReadRefused("query") for another query."""
        q = dict(pairs)
        allowed = {"all", "account"} if route == "/api/sessions" else set()
        if route not in SESSION_READS or len(q) != len(pairs) or set(q) - allowed:
            raise ReadRefused("query")
        all_ = q.get("all") in ("1", "true")
        key = "sessions all" if all_ else "sessions"
        got = self.reads.get(name, key, SESSIONS_TTL, self.clock())
        if got is None:
            with self._lock((name, "read")):
                got = self.reads.get(name, key, SESSIONS_TTL, self.clock())
                if got is None:
                    got = 200, check_sessions_dump(self._remote_json(name, "sessions", "all" if all_ else None,
                                                                     SESSIONS_READ_MAX + 1))
                    self.reads.put(name, key, self.clock(), *got)
        answer = got[1][SESSION_READS[route]]
        if q.get("account"):
            groups = [g for g in answer["accounts"] if g.get("label") == q["account"]]
            if not groups:
                return 404, {"error": "unknown account %s" % q["account"][:40]}
            answer = dict(answer, accounts=groups)
        return 200, answer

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
        for k in ("accounts", "sessions", "overview", "remote_api"):  # only what the host reported (absent = "not
            # reported"; no remote_api = an older machine, the page's "Needs Loopster 4.12")
            if k in d:
                card[k] = d[k]
        return card

    def remote_cap(self, name):
        """The cap `name` last reported in its summary dump (None = not reported or no data yet)."""
        return (self.entry(name)["data"] or {}).get("remote_control")

    def level(self, name):
        return effective_level(self.hosts[name]["control"], self.remote_cap(name))

    def set_found(self, hosts):
        """Replace the found machines (`found_host` dicts, HUB-REMOTE § 1.6) beside the `hosts.conf` hosts, which are
        never replaced: a found machine with a `hosts.conf` name is left out. A machine whose SSH values changed or
        that left starts again with no cached data."""
        with self.guard:
            conf = [n for n in self.order if not self.hosts[n].get("found")]
            new = {}
            for h in hosts:
                if h["name"] not in conf and h["name"] not in new:
                    new[h["name"]] = h
            for n in [n for n in self.order if self.hosts[n].get("found")]:
                if n not in new or new[n]["resolved"] != self.hosts[n]["resolved"]:
                    for key in [k for k in self.cache if k[0] == n]:
                        self.cache.pop(key, None)
                    self.reads.drop(n)
                    self.streams.stop(n)
                    self.detected.pop(n, None)
                    self.hosts.pop(n, None)
            self.hosts.update(new)
            self.order = conf + list(new)

    def cards(self):
        """Every host's card, the due ones polled in parallel (MAX_PARALLEL at once)."""
        out = {}
        threads = []
        order = list(self.order)
        for name in order:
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
        return [out[n] for n in order]


def found_host(machine, resolved, interval=15):
    """The `Poller` host of an allowed remembered machine (HUB-REMOTE § 1.6): the hub read key as `identity`, the hub
    control key as `control_identity`, the hub-side level `control` from the file (anything unknown is off), and
    `resolved` (`hubfind.machine_resolved`) so every call is the `-F none` form of § 1.4."""
    os_kind = machine.get("os") if machine.get("os") in ("posix", "windows") else "auto"
    control = machine.get("control") if machine.get("control") in CONTROL_VALUES else "off"
    return {"name": machine["name"], "ssh": machine["ssh"], "port": int(resolved["port"]),
            "identity": os.path.expanduser(KEY_PATH), "control_identity": os.path.expanduser(CTL_KEY_PATH),
            "os": os_kind, "interval": interval, "timeout": 10, "control": control, "resolved": dict(resolved),
            "found": True}


# --- `loopster hub allow`: the machine accepts the hub's keys (HUB-REMOTE.md § 1.7, 4.12) -----------------------

ED25519_HEAD = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"
BLOB_RE = re.compile(r"^[A-Za-z0-9+/]{68}\Z")  # 51 bytes: no padding
ACCOUNT_RE = re.compile(r"^[A-Za-z0-9._$][A-Za-z0-9._$@ -]{0,63}\Z")
UNSAFE_PATH = ('"', "\\", "\n", "\r", "\0")
HUB_COMMENT = "loopster-hub@%s"
HUB_CTL_COMMENT = "loopster-hub-ctl@%s"
UNLIMITED_MSG = "This key is already allowed without the hub's limits. Remove that line first."
OTHER_FORM_MSG = "This key is already allowed with other limits. Remove that line first."


class AllowError(ValueError):
    pass


def check_blob(b64):
    """The hub key as a bare base64 blob: an ed25519 public key and nothing else."""
    import base64
    import binascii
    if not isinstance(b64, str) or not BLOB_RE.match(b64):
        raise AllowError("That is not one of the hub's keys (expected a 68-character ed25519 key).")
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise AllowError("That is not one of the hub's keys (it does not decode).")
    if len(raw) != len(ED25519_HEAD) + 32 or not raw.startswith(ED25519_HEAD):
        raise AllowError("That is not one of the hub's keys (only ed25519 keys are accepted).")
    return b64


def _safe_abs(path, what):
    path = str(path)
    if not path or any(c in path for c in UNSAFE_PATH) or not path.startswith("/"):
        raise AllowError("The %s path cannot be used in a forced command: %r" % (what, path[:200]))
    return path


WIN_PYTHONS = ("py -3", "python")  # the FEATURES § 10.5 launcher words: never a quoted path (cmd.exe strips it)
WIN_ABS_RE = re.compile(r"^[A-Za-z]:\\")
WIN_UNSAFE_PATH = ('"', "%", "\n", "\r", "\0")  # % expands even inside cmd.exe quotes


def _check_user(user):
    if not isinstance(user, str) or not ACCOUNT_RE.match(user):
        raise AllowError("This account name cannot be used in a forced command: %r" % (user,))
    return user


def _windows_kit(kit):
    kit = str(kit).replace("/", "\\")
    if any(c in kit for c in WIN_UNSAFE_PATH) or not WIN_ABS_RE.match(kit):
        raise AllowError("The Loopster path cannot be used in a forced command: %r" % kit[:200])
    return kit.rstrip("\\")


def forced_commands(python, kit, user, system="posix"):
    """The forced commands (dump, remote-action), ending `--user <user>`. POSIX: absolute paths, `shlex.quote`d.
    Windows (cmd.exe runs them): `py -3 -B "<kit>\\web\\server.py" …` or `python …`, never a leading quote."""
    import shlex
    _check_user(user)
    if system == "windows":
        if python not in WIN_PYTHONS:
            raise AllowError("The Python launcher must be one of: %s." % ", ".join(WIN_PYTHONS))
        head = '%s -B "%s\\web\\server.py"' % (python, _windows_kit(kit))
        tail = "--user " + ('"%s"' % user if " " in user else user)
        return "%s --dump %s" % (head, tail), "%s --remote-action %s" % (head, tail)
    python = _safe_abs(python, "Python")
    kit = _safe_abs(kit, "Loopster").rstrip("/") or "/"
    head = "%s -B %s" % (shlex.quote(python), shlex.quote(kit + "/web/server.py"))
    tail = "--user %s" % shlex.quote(user)
    return "%s --dump %s" % (head, tail), "%s --remote-action %s" % (head, tail)


def authorized_line(forced, b64, label, control=False):
    if not isinstance(label, str) or not NAME_RE.match(label):
        raise AllowError("The hub name must be 1-64 letters, digits, dots, dashes or underscores.")
    if "\n" in forced or "\r" in forced or "\0" in forced:
        raise AllowError("The forced command cannot hold line breaks.")
    comment = (HUB_CTL_COMMENT if control else HUB_COMMENT) % label
    # sshd reads \" inside a quoted option as a quote (the Windows form quotes the server path)
    return 'command="%s",restrict ssh-ed25519 %s %s' % (forced.replace('"', '\\"'), check_blob(b64), comment)


def split_key_line(line):
    """An authorized_keys line as (options, keytype, blob, comment), or None for a blank, comment or unreadable
    line. Options may hold double-quoted values with spaces and \\" escapes (sshd's own rules)."""
    s = line.strip()
    if not s or s.startswith("#"):
        return None
    options = ""
    first = s.split(None, 1)[0]
    if not (first.startswith("ssh-") or first.startswith("ecdsa-") or first.startswith("sk-")):
        quoted, i = False, 0
        while i < len(s):
            c = s[i]
            if c == "\\" and quoted and i + 1 < len(s) and s[i + 1] == '"':
                i += 2
                continue
            if c == '"':
                quoted = not quoted
            elif c in " \t" and not quoted:
                break
            i += 1
        options, s = s[:i], s[i:].strip()
    parts = s.split(None, 2)
    if len(parts) < 2:
        return None
    return options, parts[0], parts[1], (parts[2].strip() if len(parts) > 2 else "")


def _option_names(options):
    names, cur, quoted, i = [], "", False, 0
    while i < len(options):
        c = options[i]
        if c == "\\" and quoted and i + 1 < len(options):
            cur += options[i:i + 2]
            i += 2
            continue
        if c == '"':
            quoted = not quoted
        if c == "," and not quoted:
            names.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    names.append(cur)
    return {n.split("=", 1)[0].strip().lower() for n in names if n.strip()}


def _limited(options):
    names = _option_names(options)
    return "restrict" in names and "command" in names


def plan_authorized_keys(text, wanted, label):
    """The new text of authorized_keys with the `wanted` lines (from `authorized_line`), and the counts.
    A line with the same options and key is kept (its comment may differ); lines of this hub label are replaced;
    a wanted key already there in any other form raises AllowError (unrestricted: it could open a shell)."""
    own = {HUB_COMMENT % label, HUB_CTL_COMMENT % label}
    want = {}
    for w in wanted:
        opts, _kt, b64, _c = split_key_line(w)
        want[b64] = (opts, w)
    out, kept, replaced, have = [], 0, 0, set()
    for line in text.splitlines():
        parts = split_key_line(line)
        if parts is None:
            out.append(line)
            continue
        opts, _kt, b64, comment = parts
        if b64 in want:
            if opts == want[b64][0] and b64 not in have:
                have.add(b64)
                out.append(line)
                kept += 1
                continue
            if opts == want[b64][0]:  # a duplicate of a line already kept
                replaced += 1
                continue
            if comment not in own:
                raise AllowError(OTHER_FORM_MSG if _limited(opts) else UNLIMITED_MSG)
        if comment in own:
            replaced += 1
            continue
        out.append(line)
    added = 0
    for b64, (_opts, w) in want.items():
        if b64 not in have:
            out.append(w)
            added += 1
    return "".join(line + "\n" for line in out), {"added": added, "kept": kept, "replaced": replaced}


ICACLS = ["icacls"]  # argv head; the tests put a stand-in here
SID_ADMINS, SID_SYSTEM = "*S-1-5-32-544", "*S-1-5-18"  # Administrators, SYSTEM: SIDs, so any Windows language works
ADMINS_FILE = "administrators_authorized_keys"


def _icacls(path, grants):
    """Inheritance removed, full control to `grants` only. Raises AllowError when icacls fails."""
    argv = list(ICACLS) + [str(path), "/inheritance:r", "/grant:r"] + ["%s:F" % g for g in grants]
    try:
        done = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        done = None
    if done is None or done.returncode != 0:
        raise AllowError("icacls could not limit who may read %s; nothing was changed." % path)


def _write_private(path, text, acl=None):
    """Write-then-rename beside the file, mode 0600 (a symlinked file is written at its target). With `acl`
    (Windows), the temporary file gets that ACL before the rename, so the keys file never has a wider one."""
    path = Path(os.path.realpath(path))
    tmp = path.with_name(".%s.loopster-%d" % (path.name, os.getpid()))
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(str(tmp), 0o600)
        if acl:
            _icacls(tmp, acl)
        os.replace(str(tmp), str(path))
    except BaseException:
        try:
            os.unlink(str(tmp))
        except OSError:
            pass
        raise


def default_system():
    return "windows" if os.name == "nt" else "posix"


def windows_python():
    return "py -3" if shutil.which("py") else "python"


def windows_admin():
    """True when this account is in the Administrators group (its SID shows in `whoami /groups`, elevated or not)."""
    try:
        done = subprocess.run(["whoami", "/groups", "/fo", "csv", "/nh"], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, errors="replace", timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0 and "S-1-5-32-544" in done.stdout


def admins_block(text):
    """True when sshd_config has the Windows default: an active `Match Group administrators` block whose
    AuthorizedKeysFile is the administrators file."""
    in_block = False
    for raw in text.splitlines():
        words = raw.split("#", 1)[0].split()
        if not words:
            continue
        key = words[0].lower()
        if key == "match":
            in_block = [w.lower() for w in words[1:]] == ["group", "administrators"]
        elif in_block and key == "authorizedkeysfile" and len(words) == 2:
            if words[1].replace("\\", "/").lower().endswith("/ssh/" + ADMINS_FILE):
                return True
    return False


def keys_file(home=None, system=None, programdata=None, admin=None):
    """(path, kind): the file this machine's sshd reads the hub's lines from. kind is `user`, or `admins` for an
    administrator of a Windows machine whose sshd_config has the default Match block."""
    home = Path(home or os.path.expanduser("~"))
    user_file = (home / ".ssh" / "authorized_keys", "user")
    if (system or default_system()) != "windows":
        return user_file
    pd = Path(programdata or os.environ.get("ProgramData") or "C:\\ProgramData") / "ssh"
    if not (windows_admin() if admin is None else admin):
        return user_file
    try:
        text = (pd / "sshd_config").read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return user_file
    except OSError:
        text = None  # not readable here: the default block is the OpenSSH default
    if text is None or admins_block(text):
        return pd / ADMINS_FILE, "admins"
    return user_file


def _ps_quote(s):
    return "'%s'" % s.replace("'", "''")


def admin_commands(path, lines):
    """The two PowerShell commands an administrator terminal runs when this session cannot write the
    administrators file: append the lines, then the Administrators-and-SYSTEM ACL."""
    add = "Add-Content -Path %s -Value %s" % (_ps_quote(path), ",".join(_ps_quote(ln) for ln in lines))
    acl = "icacls %s /inheritance:r /grant:r %s %s" % (_ps_quote(path), _ps_quote(SID_ADMINS + ":F"),
                                                       _ps_quote(SID_SYSTEM + ":F"))
    return [add, acl]


def allow(label, read_b64, control_b64=None, home=None, user=None, python=None, kit=None, system=None,
          programdata=None, admin=None):
    """Write the hub's key lines to this account's authorized_keys (Windows administrators: the administrators
    file, § 1.7). Everything is checked before the file is touched. Returns {added, kept, replaced, file, lines},
    plus `pending` (two commands) when an administrator's session cannot write the administrators file."""
    import getpass
    system = system or default_system()
    if not isinstance(label, str) or not NAME_RE.match(label):
        raise AllowError("The hub name must be 1-64 letters, digits, dots, dashes or underscores.")
    check_blob(read_b64)
    if control_b64 is not None:
        check_blob(control_b64)
        if control_b64 == read_b64:
            raise AllowError("The read key and the control key must be two different keys.")
    user = user or getpass.getuser()
    if system == "windows":
        python = python or windows_python()
    dump, ctl = forced_commands(python or sys.executable, str(kit or kit_home()), user, system=system)
    wanted = [authorized_line(dump, read_b64, label)]
    if control_b64 is not None:
        wanted.append(authorized_line(ctl, control_b64, label, control=True))
    path, kind = keys_file(home, system, programdata, admin)
    acl = None
    if system == "windows":
        acl = [SID_ADMINS, SID_SYSTEM] if kind == "admins" else [user, SID_SYSTEM]
    folder = path.parent
    try:
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            text = ""
        new_text, counts = plan_authorized_keys(text, wanted, label)
        if not folder.is_dir():
            folder.mkdir(mode=0o700, parents=True)
            os.chmod(str(folder), 0o700)
        if new_text != text or not path.exists():
            _write_private(path, new_text, acl)
        elif os.name == "posix":
            os.chmod(os.path.realpath(path), 0o600)
    except PermissionError:
        if kind != "admins":
            raise
        counts = {"added": 0, "kept": 0, "replaced": 0, "pending": admin_commands(str(path), wanted)}
    counts.update(file=str(path), lines=wanted)
    return counts


STATEMENT = (
    "A machine shows on this hub only after you paste one line into an SSH session on it. The hub then reads it with "
    "its own key, never with your SSH keys or agent. What the hub may do there is the lower of two levels: the one you "
    "set for the machine on this hub, and the one set on the machine itself. 'See everything' lets it read the Live "
    "screen, sessions and chat. 'Runner buttons' adds pause, stop and the schedule. 'Full control' adds chat messages, "
    "cloud sessions, new steps and settings. With full control, Claude on that machine follows the hub's instructions "
    "and can do anything you can do there. Give it only to a hub you trust as much as that machine. Anyone who holds "
    "this hub's full token, or can read its keys, gets the same power. The machine's owner can lower the level at any "
    "time with one command there, and the hub can never raise it.")  # HUB-REMOTE.md § 6.3
LEVEL_WORDS = {  # HUB-REMOTE.md § 3.1
    "off": "Summary only: the projects' progress, nothing else.",
    "view": "See everything, change nothing.",
    "actions": "Runner buttons: pause, resume, stop, kill and the schedule.",
    "full": "Full control. This can run code and give Claude instructions on that machine.",
}
KEYS_LOG = "hub-keys.log"
# HUB-REMOTE.md § 1.7: the one line to paste into the open SSH session on a found machine, per its shell. The
# fixed part is the machine's own Loopster (4.12); everything after it is plain words (label, level, base64 blobs).
PASTE_PREFIX = {
    "posix": "~/.claude/loopster/bin/loopster",
    "cmd": '"%USERPROFILE%\\.claude\\loopster\\bin\\loopster.cmd"',
    "powershell": '& "$env:USERPROFILE\\.claude\\loopster\\bin\\loopster.cmd"',
}
HINT_TEXT = {  # HUB-REMOTE.md § 1.3: sessions the hub sees but does not probe
    "jump": "Found %s, reached through another computer. The hub uses only its own key and does not go that way. "
            "To show it here, add it to the hub's machine list by hand (see the hub guide).",
    "putty": "Found %s from PuTTY. The hub's SSH does not know its host key yet: run `ssh %s` once in a terminal "
             "and check the fingerprint.",
}


def paste_lines(label, read, ctl=None, level=None):
    """{posix, cmd, powershell}: `loopster hub allow` for a found machine. `level` None = no `--level` (the
    machine's own level stays; the caller passes one only for a token holding `hub.levels`); `ctl` None = no
    control key. Every value is checked, so a line never holds a shell metacharacter; ValueError otherwise."""
    if not isinstance(label, str) or not NAME_RE.match(label):
        raise ValueError("bad hub label")
    if level is not None and level not in LEVEL_WORDS:
        raise ValueError("bad level")
    try:
        words = ["hub", "allow", "--hub", label]
        if level is not None:
            words += ["--level", level]
        words += ["--read", check_blob(read)]
        if ctl is not None:
            words += ["--control", check_blob(ctl)]
    except AllowError as e:
        raise ValueError(str(e))
    tail = " ".join(words)
    return {kind: "%s %s" % (prefix, tail) for kind, prefix in PASTE_PREFIX.items()}


def pub_blob(path):
    """The base64 blob of an ed25519 `.pub` file (`ssh-ed25519 <b64> comment`), or None when the file is missing
    or holds anything else."""
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as f:
            parts = f.read(4096).split()
    except (OSError, UnicodeDecodeError):
        return None
    if len(parts) < 2 or parts[0] != "ssh-ed25519":
        return None
    try:
        return check_blob(parts[1])
    except AllowError:
        return None


def found_view(view, label, read, ctl, levels):
    """A copy of the finder's `view()` for the page (§ 1.3, § 1.7): each found row gets `lines` (None without the
    hub read key) for the level in `levels[name]` (None = no `--level`) and `line`, the tab of its detected system
    (cmd.exe for Windows, the OpenSSH default); each hint row gets its plain `text`; `keys` says which hub keys
    exist, for the card's "Create the hub keys"."""
    out = dict(view)
    rows = []
    for r in view.get("found") or []:
        r = dict(r)
        try:
            r["lines"] = paste_lines(label, read, ctl, levels.get(r.get("name"))) if read else None
        except ValueError:
            r["lines"] = None
        r["line"] = "cmd" if r.get("system") == "windows" else "posix"
        rows.append(r)
    out["found"] = rows
    hints = []
    for h in view.get("hints") or []:
        h = dict(h)
        if h.get("kind") in HINT_TEXT:
            h["text"] = HINT_TEXT[h["kind"]].replace("%s", str(h.get("ssh")))
        hints.append(h)
    out["hints"] = hints
    out["keys"] = {"read": bool(read), "control": bool(ctl)}
    return out


def fingerprint(b64):
    """The key's SHA256 fingerprint as `ssh-keygen -l` prints it."""
    import base64
    import hashlib
    return "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(b64)).digest()).decode().rstrip("=")


def keys_log_path():
    state = os.environ.get("LOOPSTER_WEB_STATE") or str(kit_home() / "web" / "state")
    return Path(os.path.abspath(state)) / KEYS_LOG


def log_keys(entry, path=None):
    """One JSON line in hub-keys.log (0600): time, op, hub label, key fingerprints, level, file; never a key."""
    path = Path(path or keys_log_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    row = dict(entry, t=int(time.time()))
    fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    try:
        os.write(fd, (json.dumps(row, sort_keys=True) + "\n").encode("utf-8"))
    finally:
        os.close(fd)
    return row


def _controls():
    kit = str(HERE.parent)
    if kit not in sys.path:
        sys.path.insert(0, kit)
    import controls  # noqa: E402  (kit folder)
    return controls


def machine_levels():
    """The levels this machine's policy accepts for remote_control (`view` once the machine knows it)."""
    return tuple(_controls().POLICY_REMOTE_CONTROL)


def machine_level():
    pol = _controls().read_policy()[0]
    v = pol.get("remote_control") if isinstance(pol, dict) else None
    return v if v in LEVEL_WORDS else "off"


def set_machine_level(level):
    """Set the machine policy remote_control (the machine's own controls, audited in policy.log). (old, new)."""
    c = _controls()
    if level not in c.POLICY_REMOTE_CONTROL:
        raise AllowError("The level must be one of: %s." % ", ".join(c.POLICY_REMOTE_CONTROL))
    old, new, _w = c.policy_set({"remote_control": level}, src="cli")
    return old.get("remote_control") or "off", new.get("remote_control") or "off"


def forget(label, home=None, system=None, programdata=None, admin=None):
    """Remove every line of this hub label from the keys file `allow` writes. {removed, file, keys}."""
    if not isinstance(label, str) or not NAME_RE.match(label):
        raise AllowError("The hub name must be 1-64 letters, digits, dots, dashes or underscores.")
    system = system or default_system()
    path, kind = keys_file(home, system, programdata, admin)
    acl = None
    if system == "windows":
        import getpass
        acl = [SID_ADMINS, SID_SYSTEM] if kind == "admins" else [getpass.getuser(), SID_SYSTEM]
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"removed": 0, "file": str(path), "keys": []}
    own = {HUB_COMMENT % label, HUB_CTL_COMMENT % label}
    out, keys = [], []
    for line in text.splitlines():
        parts = split_key_line(line)
        if parts is not None and parts[3] in own:
            keys.append(fingerprint(parts[2]) if BLOB_RE.match(parts[2]) else "?")
            continue
        out.append(line)
    if keys:
        _write_private(path, "".join(line + "\n" for line in out), acl)
    return {"removed": len(keys), "file": str(path), "keys": keys}


def cmd_allow(args):
    level = args.level
    try:
        if level is not None and level not in machine_levels():
            raise AllowError("The level must be one of: %s." % ", ".join(machine_levels()))
        res = allow(args.hub, args.read, args.control)
    except AllowError as e:
        print("hub allow: %s" % e, file=sys.stderr)
        return 1
    old = new = machine_level()
    if level is not None:
        try:
            old, new = set_machine_level(level)
        except (AllowError, ValueError, OSError) as e:
            print("hub allow: the keys are in, but the level was not set: %s" % e, file=sys.stderr)
            return 1
    keys = [fingerprint(args.read)] + ([fingerprint(args.control)] if args.control else [])
    entry = {"op": "allow", "hub": args.hub, "keys": keys, "level": new, "file": res["file"]}
    if res.get("pending"):
        log_keys(dict(entry, pending=True))
        print("This account is an administrator of this Windows machine, so its SSH keys live in %s, and this "
              "session may not write there. Run these two commands in a PowerShell opened as administrator:"
              % res["file"])
        for c in res["pending"]:
            print("  " + c)
        if level is not None:
            print("Level on this machine, for every hub (was: %s) now: %s" % (LEVEL_WORDS[old], LEVEL_WORDS[new]))
        print("Until then the hub %s cannot reach this machine." % args.hub)
        return 1
    log_keys(entry)
    what = "the read key" + (" and the control key" if args.control else "")
    print("The hub %s may now reach this machine with %s (%d added, %d already there, %d replaced in %s)."
          % (args.hub, what, res["added"], res["kept"], res["replaced"], res["file"]))
    if level is None:
        print("Level on this machine (unchanged): %s" % LEVEL_WORDS[new])
    else:
        print("Level on this machine, for every hub (was: %s) now: %s" % (LEVEL_WORDS[old], LEVEL_WORDS[new]))
    print("To lower it: loopster policy set remote_control off")
    print("To take this hub's keys off again: loopster hub forget --hub %s" % args.hub)
    print("\n" + STATEMENT)
    return 0


def cmd_forget(args):
    try:
        res = forget(args.hub)
    except AllowError as e:
        print("hub forget: %s" % e, file=sys.stderr)
        return 2
    if not res["removed"]:
        print("No key of the hub %s was in %s; nothing changed." % (args.hub, res["file"]))
        return 0
    log_keys({"op": "forget", "hub": args.hub, "keys": res["keys"], "level": machine_level(), "file": res["file"]})
    print("Removed %d key(s) of the hub %s from %s: that hub can no longer reach this machine."
          % (res["removed"], args.hub, res["file"]))
    return 0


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
    al = sub.add_parser("allow", help="on a machine: let a hub reach it with its keys (only the Loopster commands)")
    al.add_argument("--hub", required=True, help="the hub's name")
    al.add_argument("--read", required=True, help="the hub's read key (the bare base64 part)")
    al.add_argument("--control", default=None, help="the hub's control key (the bare base64 part)")
    al.add_argument("--level", default=None,
                    help="also set how much any hub may do on this machine: off (summary only), view (see everything, change nothing), actions (runner buttons) or full (full control)")
    fo = sub.add_parser("forget", help="on a machine: take a hub's keys off again")
    fo.add_argument("--hub", required=True, help="the hub's name")
    a = ap.parse_args(argv)
    return {"key": cmd_key, "test": cmd_test, "allow": cmd_allow, "forget": cmd_forget}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
