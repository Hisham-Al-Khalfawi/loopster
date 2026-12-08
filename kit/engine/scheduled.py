#!/usr/bin/env python3
"""Scheduled controls (FEATURES § 12.6): the runner controls of 3.7 at a chosen time or after a chosen step,
also across platforms.

Rules live per platform in loopster/.state/schedule.json (0600, atomic replace under loopster/.state/schedule.lock):
    {"version": 1, "rules": [{"id": "r<8 hex>", "kind", "at", "step", "program", "seen", "watch", "pause",
                              "note", "created", "by", "src", "state", "fired", "result"}]}
Kinds: pause-at <time>, pause-after-step <step>, stop-after-step <step>, resume-at <time>, start-at <time>,
resume-after <platform id> <step id | program slug>. `due(now, state)` is pure; `fire()` moves each due rule
pending -> fired|failed|missed|expired once, under the lock, and calls the 3.7 code (controls.py
action_pause / action_release / action_resume, the stop flag, the platform's start script).

Another platform (resume-after) is only read: its TASKS.md, archive and queue, never a lock or a write.
CLI: controls.py schedule add|list|cancel|due … (this module's main). Stdlib only.
"""
import sys

sys.dont_write_bytecode = True

import argparse  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import secrets  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))   # the loop (or kit) folder: controls, os_compat, config
import config  # noqa: E402
import os_compat  # noqa: E402
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import aliases  # noqa: E402

VERSION = 1
PROBLEM_KINDS = ("retry-now", "resolve", "skip")   # FEATURES § 14.7: write the § 14.7 request at their time
TIME_KINDS = ("pause-at", "resume-at", "start-at") + PROBLEM_KINDS
STEP_KINDS = ("pause-after-step", "stop-after-step")
PAUSE_KINDS = ("pause-at", "pause-after-step")
START_KINDS = ("resume-at", "start-at", "resume-after")
KINDS = ("pause-at", "pause-after-step", "stop-after-step", "resume-at", "start-at", "resume-after") + PROBLEM_KINDS
STATES = ("pending", "fired", "failed", "cancelled", "expired", "missed")
MAX_PENDING = 20
KEEP_DONE = 50
MAX_AHEAD = 30 * 86400
LATE = 12 * 3600
NOTE_MAX = 200
START_TIMEOUT = 60
RULE_ID_RE = re.compile(r"^r[0-9a-f]{8}\Z")
STEP_ID_RE = re.compile(r"^S[0-9a-z]{1,16}\Z")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}\Z")
PLATFORM_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}\Z")
STEP_LINE_RE = re.compile(r"^- \[( |x|~)\] \*\*(S[0-9a-z]+)\*\*")
PROGRAM_RE = re.compile(r"^<!-- program: ([a-z0-9][a-z0-9-]*) -->\s*$")
TMUX_RE = re.compile(r"^(?:loopster|loop)-.+-[0-9a-f]{6}$")  # names: old (a 4.x runner session until 5.0)
EPOCH_RE = re.compile(r"^[0-9]{9,11}\Z")
REL_RE = re.compile(r"^\+([0-9]{1,5})([mh])\Z")
CLOCK_RE = re.compile(r"^([01]?[0-9]|2[0-3]):([0-5][0-9])\Z")
HOURS_RE = re.compile(r"^[0-9]{1,3}(\.[0-9]{1,2})?\Z")


def _ctl():
    """controls.py: the running __main__ when controls.py called us (so its error classes match), else imported."""
    m = sys.modules.get("__main__")
    if m is not None and os.path.basename(getattr(m, "__file__", "") or "") == "controls.py" \
            and hasattr(m, "action_pause"):
        return m
    import controls
    return controls


def _err(msg):
    return _ctl().ControlError(msg)


def _conflict(msg):
    return _ctl().ConflictError(msg)


# ---------------------------------------------------------------- times

def _zone(tz):
    """tzinfo of the display zone (LOOPSTER_TZ, or TZ when given); None = the system's local time."""
    import datetime as dt
    mode, arg = config.tz_spec(tz, warn=False)
    if mode == "fixed":
        return dt.timezone(dt.timedelta(minutes=arg))
    if mode == "zone":
        return config._zone(arg)
    return None


def next_clock(hour, minute, now, tz=None):
    """Epoch of the next HOUR:MINUTE after NOW in the display zone (DST-aware for zone names and local time)."""
    import datetime as dt
    zone = _zone(tz)
    base = dt.datetime.fromtimestamp(now, zone) if zone else dt.datetime.fromtimestamp(now)
    for days in range(3):
        d = (base + dt.timedelta(days=days)).date()
        t = int(dt.datetime(d.year, d.month, d.day, hour, minute, tzinfo=zone).timestamp())
        if t > now:
            return t
    raise _err("could not place the time")      # not reached


def parse_time(value, now, tz=None, check=False):
    """Epoch seconds of VALUE: an epoch, ISO 8601 with a zone, HH:MM (the next such time in LOOPSTER_TZ) or
    +<n>m / +<n>h. CHECK refuses a time in the past or more than 30 days ahead."""
    v = str(value if value is not None else "").strip()
    now = int(now)
    if EPOCH_RE.match(v):
        t = int(v)
    elif REL_RE.match(v):
        m = REL_RE.match(v)
        t = now + int(m.group(1)) * (60 if m.group(2) == "m" else 3600)
    elif CLOCK_RE.match(v):
        m = CLOCK_RE.match(v)
        t = next_clock(int(m.group(1)), int(m.group(2)), now, tz)
    elif re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}", v):
        import datetime as dt
        try:
            d = dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            raise _err(f"bad time {v!r} (ISO 8601 with a zone)") from None
        if d.tzinfo is None:
            raise _err(f"time {v!r} needs a time zone (e.g. +03:00 or Z)")
        t = int(d.timestamp())
    else:
        raise _err(f"bad time {v!r}: give HH:MM, +<n>m, +<n>h, an epoch or ISO 8601 with a zone")
    if check:
        if t <= now:
            raise _err(f"time {v!r} is in the past")
        if t > now + MAX_AHEAD:
            raise _err(f"time {v!r} is more than 30 days ahead")
    return t


def show_time(t, tz=None):
    """'2026-12-06 18:00 GMT+3' in the display zone."""
    import datetime as dt
    off = config.tz_offset(t, warn=False, value=tz)
    return dt.datetime.fromtimestamp(int(t) + off, dt.timezone.utc).strftime("%Y-%m-%d %H:%M") + " " + \
        config.label_of(off)


def _late_text(s):
    s = max(int(s), 0)
    if s < 3600:
        return f"{s // 60}m"
    return f"{s // 3600}h" + (f"{s % 3600 // 60}m" if s % 3600 // 60 else "")


# ---------------------------------------------------------------- files

def schedule_path(loop_dir):
    return Path(loop_dir) / ".state" / "schedule.json"


def lock_path(loop_dir):
    return Path(loop_dir) / ".state" / "schedule.lock"


def read(loop_dir):
    """{"version": 1, "rules": [...]}; a missing file is empty; a broken one raises ControlError."""
    p = schedule_path(loop_dir)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"version": VERSION, "rules": []}
    except (OSError, ValueError) as e:
        raise _err(f"loopster/.state/schedule.json is not readable ({e}); fix or remove it") from None
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise _err("loopster/.state/schedule.json has no rules list; fix or remove it")
    data["rules"] = [r for r in data["rules"] if isinstance(r, dict) and RULE_ID_RE.match(str(r.get("id", "")))
                     and r.get("kind") in KINDS and r.get("state") in STATES]
    return data


def _trim(rules):
    """Every pending rule and the last KEEP_DONE other rules, in their order."""
    done = [i for i, r in enumerate(rules) if r.get("state") != "pending"]
    drop = set(done[:-KEEP_DONE]) if len(done) > KEEP_DONE else set()
    return [r for i, r in enumerate(rules) if i not in drop]


def _write(loop_dir, data):
    data = {"version": VERSION, "rules": _trim(data["rules"])}
    _ctl()._atomic_write(schedule_path(loop_dir), data)


def stop_flag(loop_dir):
    """The runner's stop flag (lib.sh STOP_FILE): <git dir>/loop-stop, else loopster/loop-stop."""
    loop_dir = Path(loop_dir)
    try:
        r = subprocess.run(["git", "-C", str(loop_dir.parent), "rev-parse", "--absolute-git-dir"],
                           capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
                           env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
        g = r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        g = ""
    return Path(g or loop_dir) / "loop-stop"


# ---------------------------------------------------------------- reading a platform (read-only)

def read_steps(path):
    """(program slug or None, {step id: ' ' | 'x' | '~'}) of a steps file; (None, {}) when unreadable."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, {}
    prog, marks = None, {}
    for line in text.splitlines():
        if prog is None:
            m = PROGRAM_RE.match(line)
            if m:
                prog = m.group(1)
                continue
        m = STEP_LINE_RE.match(line)
        if m:
            marks.setdefault(m.group(2), m.group(1))
    return prog, marks


def archived(loop_dir, slug):
    """Archive folders (oldest first) whose TASKS.md is program SLUG."""
    out = []
    try:
        names = sorted(os.listdir(Path(loop_dir) / "archive"))
    except OSError:
        return out
    for n in names:
        d = Path(loop_dir) / "archive" / n
        if slug and read_steps(d / "TASKS.md")[0] == slug:
            out.append(d)
    return out


def queued(loop_dir):
    """Program slugs of loopster/queue/*.md."""
    out = []
    q = Path(loop_dir) / "queue"
    try:
        names = sorted(n for n in os.listdir(q) if n.endswith(".md"))
    except OSError:
        return out
    for n in names:
        slug = read_steps(q / n)[0] or re.sub(r"^[0-9]+-", "", n[:-3])
        out.append(slug)
    return out


def step_fact(loop_dir, program, sid, seen=0):
    """'done' when step SID of PROGRAM is ticked (in TASKS.md or a newer archive), 'pending' while it waits,
    'gone' when it left the program (removed, or the program archived without it), None when unknown now."""
    prog, marks = read_steps(Path(loop_dir) / "TASKS.md")
    if prog == program and sid in marks:
        return "done" if marks[sid] == "x" else "pending"
    arch = archived(loop_dir, program)
    for d in arch[seen:]:
        if read_steps(d / "TASKS.md")[1].get(sid) == "x":
            return "done"
    if len(arch) > seen:
        return "gone"
    return None if prog is None else "gone"


def program_fact(loop_dir, slug, seen=0):
    if len(archived(loop_dir, slug)) > seen:
        return "done"
    prog = read_steps(Path(loop_dir) / "TASKS.md")[0]
    if prog == slug or slug in queued(loop_dir):
        return "pending"
    return None if prog is None else "gone"


# ---------------------------------------------------------------- platform discovery

def platform_id(root):
    """<basename>-<first 6 hex of sha1(root)>, as server.py platform_id and the runner's tmux suffix."""
    return "%s-%s" % (os.path.basename(root.rstrip("/\\")) or "root", hashlib.sha1(root.encode()).hexdigest()[:6])


def is_platform(root):
    """A platform root: `loopster/` or a 4.x folder not migrated yet (RENAME.md § 5, `aliases.platform_folder`)."""
    return aliases.platform_folder(root, ps1=os_compat.IS_WINDOWS) is not None


def platform_dir(root):
    """The installed folder of the platform at ROOT: `<root>/loopster`, or its 4.x folder until it migrates."""
    return Path(root) / (aliases.platform_folder(root, ps1=os_compat.IS_WINDOWS) or "loopster")


def scheduler_dir():
    return Path(config.kit_home()) / "scheduler"


def _live_roots():
    """Roots of runner tmux sessions (POSIX) and of the machine scheduler's platforms list."""
    out = []
    if not os_compat.IS_WINDOWS:
        try:
            r = subprocess.run(["tmux", "list-sessions", "-F", "#{session_name}\t#{session_path}"],
                               capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
            for line in r.stdout.splitlines():
                name, _, path = line.partition("\t")
                if TMUX_RE.match(name) and path.startswith("/"):
                    out.append(path)
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        out += [x for x in (scheduler_dir() / "platforms").read_text(encoding="utf-8").splitlines() if x.strip()]
    except OSError:
        pass
    return out


def platform_roots():
    """Platform roots: runner sessions, the scheduler's list and a scan of LOOPSTER_WEB_ROOTS (two levels deep)."""
    found = set()
    for r in _live_roots():
        if is_platform(r):
            found.add(os.path.realpath(r))
    bases = config.web_roots() or [os.path.expanduser(os.path.join("~", "projects"))]
    found.update(aliases.scan_roots(bases, ps1=os_compat.IS_WINDOWS))
    return sorted(found)


def find_platform(pid, roots=None):
    for r in (platform_roots() if roots is None else roots):
        r = os.path.realpath(r)
        if platform_id(r) == pid and is_platform(r):
            return r
    return None


def _own_root(loop_dir):
    return os.path.realpath(str(Path(loop_dir).resolve().parent))


def _note_platform(loop_dir):
    """Add this platform's root to <kit home>/scheduler/platforms (the machine scheduler's list)."""
    d = os_compat.private_dir(scheduler_dir())   # 0700; Windows: owner-only ACL
    root = _own_root(loop_dir)
    p = d / "platforms"
    with os_compat.lock(d / "platforms.lock"):
        try:
            lines = [x for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
        except OSError:
            lines = []
        if root in lines:
            return
        lines.append(root)
        tmp = d / ".platforms.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os_compat.O_BINARY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            os_compat.private_file(f.fileno())
            f.write("\n".join(lines) + "\n")
        os_compat.replace(tmp, p)


def scheduler_running():
    """True when <kit home>/scheduler/pid names a live process (the machine scheduler, S034)."""
    try:
        text = (scheduler_dir() / "pid").read_text(encoding="utf-8")
        pid = int(re.search(r"[0-9]+", text).group(0))
    except (OSError, AttributeError, ValueError):
        return False
    return os_compat.pid_alive(pid)


# ---------------------------------------------------------------- rules

def args_text(rule, tz=None):
    k = rule.get("kind")
    if k in PROBLEM_KINDS:   # "S010 at <time>", "at <time>" (retry-now without a step)
        return (f"{rule['step']} " if rule.get("step") else "") + "at " + args_text(dict(rule, kind="pause-at"), tz)
    if k in TIME_KINDS:
        return show_time(rule["at"], tz) if isinstance(rule.get("at"), int) else "?"
    if k in STEP_KINDS:
        return str(rule.get("step"))
    w = rule.get("watch") or {}
    return f"{w.get('platform')} {w.get('step') or w.get('program')}"


def _summary(rule):
    out = {"id": rule["id"], "kind": rule["kind"], "args": args_text(rule)}
    if rule.get("reason"):
        out["reason"] = rule["reason"]
    return out


def _same(a, b):
    key = lambda r: (r.get("kind"), r.get("at"), r.get("step"), r.get("pause") or {},  # noqa: E731
                     {k: v for k, v in (r.get("watch") or {}).items() if k in ("platform", "step", "program")})
    return key(a) == key(b)


def _step_arg(v):
    if not isinstance(v, str) or not STEP_ID_RE.match(v):
        raise _err(f"bad step id {v!r} (S followed by digits and lowercase letters)")
    return v


def _check_pending(sid, prog, marks, where=""):
    if prog is None:
        raise _err(f"no active program{where}")
    m = marks.get(sid)
    if m is None:
        raise _err(f"{sid} is not a step of the active program {prog}{where}")
    if m == "x":
        raise _err(f"{sid} is already done{where}; pause now instead")
    if m == "~":
        raise _err(f"{sid} is deferred{where}")


def _problem_args(loop_dir, kind, step, reason):
    """retry-now [--step], resolve --step [--reason], skip --step --reason (FEATURES § 14.7). The step must be
    open in the active program; whether it is blocked is checked when the rule fires (controls.make_request)."""
    if kind not in PROBLEM_KINDS:
        if step not in (None, ""):
            raise _err("--step is only for retry-now, resolve and skip")
        if reason not in (None, ""):
            raise _err("--reason is only for resolve and skip")
        return {}
    if kind == "retry-now" and reason not in (None, ""):
        raise _err("--reason is only for resolve and skip")
    if kind != "retry-now" and step in (None, ""):
        raise _err(f"{kind} needs --step (the step id)")
    if kind == "skip" and reason in (None, ""):
        raise _err("skip needs --reason (why the step is set aside)")
    out = {"step": None}
    if step not in (None, ""):
        sid = _step_arg(step)
        prog, marks = read_steps(Path(loop_dir) / "TASKS.md")
        if prog is None:
            raise _err("no active program")
        m = marks.get(sid)
        if m is None:
            raise _err(f"{sid} is not a step of the active program {prog}")
        if m != " ":
            raise _err(f"{sid} is {'already done' if m == 'x' else 'deferred'}")
        out.update(step=sid, program=prog)
    if kind != "retry-now":
        out["reason"] = _ctl()._one_line(reason, "reason", _ctl().REASON_MAX) if reason else None
    return out


def _new_rule(loop_dir, kind, args, hours, until, indefinite, note, now, roots, step=None, reason=None):
    ctl = _ctl()
    if kind not in KINDS:
        raise _err(f"unknown kind {kind!r} (one of {', '.join(KINDS)})")
    extra = _problem_args(loop_dir, kind, step, reason)
    forms = [x for x in (hours, until, indefinite or None) if x not in (None, False, "")]
    if forms and kind not in PAUSE_KINDS:
        raise _err("--hours, --until and --indefinite are only for pause-at and pause-after-step")
    if len(forms) > 1:
        raise _err("give one of --hours, --until or --indefinite")
    rule = {"kind": kind, "at": None, "step": None, "program": None, "watch": None, "pause": {},
            "note": ctl._one_line_text(note, "note", NOTE_MAX), "created": now, "by": ctl._actor(),
            "src": os.environ.get("LOOPSTER_CONTROLS_SRC", "cli"), "state": "pending", "fired": None, "result": None}
    if kind in TIME_KINDS:
        if len(args) != 1:
            raise _err(f"{kind} takes one time")
        rule["at"] = parse_time(args[0], now, check=True)
        rule.update(extra)
    elif kind in STEP_KINDS:
        if len(args) != 1:
            raise _err(f"{kind} takes one step id")
        sid = _step_arg(args[0])
        prog, marks = read_steps(Path(loop_dir) / "TASKS.md")
        _check_pending(sid, prog, marks)
        rule.update(step=sid, program=prog, seen=len(archived(loop_dir, prog)))
    else:
        if len(args) != 2:
            raise _err("resume-after takes a platform id and a step id or program slug")
        pid, target = args
        if not PLATFORM_ID_RE.match(pid):
            raise _err(f"bad platform id {pid!r}")
        own = _own_root(loop_dir)
        if pid == platform_id(own):
            raise _err("resume-after names another platform, not this platform")
        root = find_platform(pid, roots)
        if root is None:
            raise _err(f"no platform {pid} found (platform discovery: LOOPSTER_WEB_ROOTS and runner sessions)")
        if root == own:
            raise _err("resume-after names another platform, not this platform")
        other = platform_dir(root)
        prog, marks = read_steps(other / "TASKS.md")
        where = f" in {pid}"
        if STEP_ID_RE.match(target):
            _check_pending(target, prog, marks, where)
            watch = {"platform": pid, "root": root, "step": target, "program": prog,
                     "seen": len(archived(other, prog))}
        elif SLUG_RE.match(target):
            if target != prog and target not in queued(other):
                raise _err(f"program {target} is not active or queued{where}")
            watch = {"platform": pid, "root": root, "program": target, "seen": len(archived(other, target))}
        else:
            raise _err(f"bad target {target!r}: a step id (S…) or a program slug")
        rule["watch"] = watch
    if kind in PAUSE_KINDS:
        if hours not in (None, ""):
            h = str(hours)
            if not HOURS_RE.match(h) or not 0.25 <= float(h) <= 720:
                raise _err("--hours must be 0.25-720 (up to 2 decimals)")
            rule["pause"] = {"hours": h}
        elif until not in (None, ""):
            t = parse_time(until, now, check=True)
            if t <= (rule["at"] or now):
                raise _err("--until must be after the pause starts")
            rule["pause"] = {"until": t}
    return rule


def add(loop_dir, kind, args, hours=None, until=None, indefinite=False, note="", now=None, roots=None,
        step=None, reason=None):
    """Validate and store one pending rule; returns it. Audit `schedule add`. STEP and REASON: the problem kinds
    (retry-now, resolve, skip; FEATURES § 14.7)."""
    loop_dir = Path(loop_dir)
    now = int(time.time() if now is None else now)
    rule = _new_rule(loop_dir, kind, list(args or []), hours, until, indefinite, note, now, roots, step, reason)
    with os_compat.lock(lock_path(loop_dir)):
        data = read(loop_dir)
        pend = [r for r in data["rules"] if r.get("state") == "pending"]
        dup = next((r for r in pend if _same(r, rule)), None)
        if dup is not None:
            raise _conflict(f"the same rule is already scheduled ({dup['id']})")
        if len(pend) >= MAX_PENDING:
            raise _conflict(f"at most {MAX_PENDING} pending rules per platform")
        ids = {r.get("id") for r in data["rules"]}
        rid = "r" + secrets.token_hex(4)
        while rid in ids:
            rid = "r" + secrets.token_hex(4)
        rule = dict({"id": rid}, **rule)
        data["rules"].append(rule)
        _write(loop_dir, data)
    _ctl().audit(loop_dir, "schedule", "add", None, _summary(rule))
    _note_platform(loop_dir)
    return rule


def cancel(loop_dir, rid=None, all_=False):
    """Cancel one pending rule (or every one with ALL_); returns the cancelled rules. Audit `schedule cancel`."""
    loop_dir = Path(loop_dir)
    if not all_ and (not isinstance(rid, str) or not RULE_ID_RE.match(rid)):
        raise _err(f"bad rule id {rid!r} (r and 8 hex digits)")
    now = int(time.time())
    with os_compat.lock(lock_path(loop_dir)):
        data = read(loop_dir)
        hit = [r for r in data["rules"] if r.get("state") == "pending" and (all_ or r["id"] == rid)]
        if not hit and not all_:
            raise _conflict(f"no pending rule {rid}")
        for r in hit:
            r.update(state="cancelled", fired=now, result="cancelled by " + _ctl()._actor())
        if hit:
            _write(loop_dir, data)
    for r in hit:
        _ctl().audit(loop_dir, "schedule", "cancel", _summary(r), None)
    return hit


def list_rules(loop_dir, all_=False):
    rules = read(loop_dir)["rules"]
    return rules if all_ else [r for r in rules if r.get("state") == "pending"]


def next_rule(rules):
    """The pending rule that acts next: the earliest time rule, else the first step or watch rule."""
    pend = [r for r in rules if r.get("state") == "pending"]
    timed = sorted((r for r in pend if isinstance(r.get("at"), int)), key=lambda r: r["at"])
    return timed[0] if timed else (pend[0] if pend else None)


VERBS = {"pause-at": "pause at", "resume-at": "resume at", "start-at": "start at", "pause-after-step": "pause after",
         "stop-after-step": "stop after", "resume-after": "resume after", "retry-now": "retry now",
         "resolve": "resolve", "skip": "skip"}


def next_info(loop_dir, tz=None):
    """The next scheduled action for status.py, the dashboard and the web (S033), read without the lock:
    {"id", "kind", "args", "at" (epoch or None), "text" ("pause at 2026-12-06 18:00 GMT+3 (+1 more)"),
    "pending"}; None when no rule is pending or the file is unreadable."""
    try:
        rules = list_rules(loop_dir)
    except Exception:   # noqa: BLE001 — a display never fails on a broken file (the CLI says what is wrong)
        return None
    r = next_rule(rules)
    if r is None:
        return None
    args = args_text(r, tz)
    more = len(rules) - 1
    text = f"{VERBS[r['kind']]} {args}"
    if r["kind"] in PROBLEM_KINDS:   # "args" stays the time alone: the page and the dashboard re-show it in their zone
        args = args_text(dict(r, kind="pause-at"), tz)
    return {"id": r["id"], "kind": r["kind"], "args": args, "at": r["at"] if isinstance(r.get("at"), int) else None,
            "text": text + (f" (+{more} more)" if more else ""), "pending": len(rules)}


def due(now, state):
    """Pure: the due rules of STATE {"rules", "facts": {rule id: done|pending|gone|None}, "kinds"} at NOW, as
    [{"rule", "do": fire|missed|expired, "late"}]."""
    kinds = state.get("kinds") or KINDS
    facts = state.get("facts") or {}
    out = []
    for r in state.get("rules") or []:
        if not isinstance(r, dict) or r.get("state") != "pending" or r.get("kind") not in kinds:
            continue
        if r["kind"] in TIME_KINDS:
            at = r.get("at")
            if isinstance(at, int) and at <= now:
                out.append({"rule": r, "do": "missed" if now - at > LATE else "fire", "late": now - at})
            continue
        f = facts.get(r.get("id"))
        if f == "done":
            out.append({"rule": r, "do": "fire", "late": 0})
        elif f == "gone":
            out.append({"rule": r, "do": "expired", "late": 0})
    return out


def _watch_root(w, roots):
    root = w.get("root")
    if isinstance(root, str) and is_platform(root) and platform_id(os.path.realpath(root)) == w.get("platform"):
        return root
    return find_platform(w.get("platform"), roots) if PLATFORM_ID_RE.match(str(w.get("platform", ""))) else None


def rule_facts(loop_dir, rules, roots=None):
    """{rule id: done|pending|gone|None} for the step and watch rules (reads only)."""
    facts = {}
    for r in rules:
        k = r.get("kind")
        if k in STEP_KINDS:
            facts[r["id"]] = step_fact(loop_dir, r.get("program"), r.get("step"), int(r.get("seen") or 0))
        elif k == "resume-after":
            w = r.get("watch") or {}
            root = _watch_root(w, roots)
            if root is None:
                continue
            other = platform_dir(root)
            seen = int(w.get("seen") or 0)
            facts[r["id"]] = step_fact(other, w.get("program"), w["step"], seen) if w.get("step") \
                else program_fact(other, w.get("program"), seen)
    return facts


def runner_active(loop_dir):
    return os_compat.runner_active(loop_dir)


def start_argv(loop_dir):
    if os_compat.IS_WINDOWS:
        pwsh = os.environ.get("LOOPSTER_PWSH") or shutil.which("pwsh") or "pwsh"   # FEATURES § 12.12
        return [pwsh, "-NoProfile", "-File", str(Path(loop_dir) / "start.ps1")]
    return [str(Path(loop_dir) / "start.sh")]


def run_start(loop_dir):
    """The platform's own start script: argv list, cwd the repository root, 60 s. Returns (exit code, last line)."""
    kw = {} if os_compat.IS_WINDOWS else {"start_new_session": True}
    try:
        r = subprocess.run(start_argv(loop_dir), cwd=_own_root(loop_dir), stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, errors="replace", timeout=START_TIMEOUT, **kw)
    except subprocess.TimeoutExpired:
        raise _err(f"the start script timed out after {START_TIMEOUT} s") from None
    lines = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
    return r.returncode, (lines[-1] if lines else "")[:200]


def _act(loop_dir, rule, now):
    """The 3.7 action of one due rule; returns its result text, raises ControlError on failure."""
    ctl = _ctl()
    k = rule["kind"]
    if k in PROBLEM_KINDS:   # the § 14.7 request, with the schedule's actor; a refusal raises (the rule fails)
        args = {"step": rule["step"]} if rule.get("step") else {}
        if rule.get("reason"):
            args["reason"] = rule["reason"]
        src = rule.get("src") if rule.get("src") in ("web", "cli", "hub") else "cli"
        req = ctl.make_request(loop_dir, k, args, source=src, actor=rule.get("by") or None)
        return f"request {req['id']} queued"
    if k in PAUSE_KINDS:
        p = rule.get("pause") or {}
        reason = f"schedule {rule['id']}"
        if "hours" in p:
            ctl.action_pause(loop_dir, hours=p["hours"], reason=reason, now=now)
        elif "until" in p:
            ctl.action_pause(loop_dir, until=str(p["until"]), reason=reason, now=now)
        else:
            ctl.action_pause(loop_dir, indefinite=True, reason=reason, now=now)
        return "paused"
    if k == "stop-after-step":
        f = stop_flag(loop_dir)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.touch()
        return "stop flag set"
    released = ""
    if k != "start-at":
        ctl.action_resume(loop_dir)
        if (Path(loop_dir) / ".state" / "owner_hold").exists():
            ctl.action_release(loop_dir)
            released = "pause released; "
    if runner_active(loop_dir):
        return released + "runner already active: not started"
    rc, text = run_start(loop_dir)
    if rc != 0:
        raise _err(f"start script exit {rc}: {text}")
    return released + "started" + (f" ({text})" if text else "")


def fire(loop_dir, now=None, kinds=None, roots=None):
    """Fire the due rules once, under the lock; returns [{"rule", "do", "result", "line"}] for the log."""
    loop_dir = Path(loop_dir)
    ctl = _ctl()
    out = []
    with os_compat.lock(lock_path(loop_dir)):
        data = read(loop_dir)
        now = int(time.time() if now is None else now)
        pend = [r for r in data["rules"] if r.get("state") == "pending" and (kinds is None or r["kind"] in kinds)]
        if not pend:
            return out
        todo = due(now, {"rules": pend, "facts": rule_facts(loop_dir, pend, roots), "kinds": kinds})
        for d in todo:
            r, what = d["rule"], d["do"]
            args = args_text(r)
            if what == "fire":
                try:
                    result = _act(loop_dir, r, now)
                    r["state"] = "fired"
                    line = f"schedule fired: {r['kind']} {args} ({r['id']})"
                except (ctl.ControlError, OSError, subprocess.SubprocessError) as e:
                    result = f"failed: {e}"
                    r["state"] = "failed"
                    line = f"schedule failed: {r['kind']} {args} ({r['id']}): {e}"
                key = "fired"
            elif what == "missed":
                result = f"missed ({_late_text(d['late'])} late)"
                r["state"] = "missed"
                line = f"schedule missed: {r['kind']} {args} ({_late_text(d['late'])} late)"
                key = "missed"
            else:
                result = "expired: the step left the program"
                r["state"] = "expired"
                line = f"schedule expired: {r['kind']} {args} ({r['id']})"
                key = "expired"
            r.update(fired=now, result=str(result)[:300])
            ctl.audit(loop_dir, "schedule", key, None, _summary(r), result=r["result"])
            out.append({"rule": r, "do": what, "result": r["result"], "line": line})
        _write(loop_dir, data)
    return out


# ---------------------------------------------------------------- CLI (controls.py schedule …)

def _row(r):
    return dict(r, args=args_text(r), at_text=show_time(r["at"]) if isinstance(r.get("at"), int) else None)


def main(argv, loop_dir):
    ap = argparse.ArgumentParser(prog="controls.py schedule",
                                 description="Scheduled controls: pause, stop, resume or start the runner later; "
                                             "retry, resolve or skip a blocked step at a time.")
    sub = ap.add_subparsers(dest="op", required=True, metavar="add|list|cancel|due")
    p = sub.add_parser("add", help="add a rule: " + " | ".join(KINDS))
    p.add_argument("kind", help=" | ".join(KINDS))
    p.add_argument("args", nargs="*", help="<time> | <step id> | <platform id> <step id|program slug>")
    p.add_argument("--step", help="retry-now (optional), resolve, skip: the step id")
    p.add_argument("--reason", help="skip (required), resolve (optional): why, one line")
    p.add_argument("--hours", help="pause kinds: pause for 0.25-720 hours")
    p.add_argument("--until", help="pause kinds: pause until this time")
    p.add_argument("--indefinite", action="store_true", help="pause kinds: until released (the default)")
    p.add_argument("--note", default="")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("list", help="pending rules (--all: also fired, failed, cancelled, expired, missed)")
    p.add_argument("--all", action="store_true")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("cancel", help="cancel a pending rule (or --all)")
    p.add_argument("id", nargs="?")
    p.add_argument("--all", action="store_true")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("due", help="the due rules (runner and tests); --fire fires them")
    p.add_argument("--fire", action="store_true")
    p.add_argument("--now", type=int, default=None, help="epoch seconds (tests)")
    p.add_argument("--start-only", action="store_true", help="only resume-at, start-at and resume-after")
    p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    loop_dir = Path(loop_dir)
    if a.op == "add":
        r = add(loop_dir, a.kind, a.args, hours=a.hours, until=a.until, indefinite=a.indefinite, note=a.note,
                step=a.step, reason=a.reason)
        if a.json:
            print(json.dumps(_row(r), sort_keys=True))
        else:
            print(f"schedule: added {r['id']} {r['kind']} {args_text(r)}")
        if r["kind"] in START_KINDS and not scheduler_running():
            print("The machine scheduler is not running: run `loopster scheduler start`.")
    elif a.op == "list":
        rules = list_rules(loop_dir, a.all)
        if a.json:
            nxt = next_rule(rules)
            print(json.dumps({"rules": [_row(r) for r in rules], "next": _row(nxt) if nxt else None},
                             indent=1, sort_keys=True))
        elif not rules:
            print("no scheduled rules" if a.all else "no pending scheduled rules")
        for r in ([] if a.json else rules):
            print(f"{r['id']}  {r['state']:<9} {r['kind']} {args_text(r)}"
                  + (f"  — {r['note']}" if r.get("note") else "")
                  + (f"  ({r['result']})" if r.get("result") and r["state"] != "pending" else ""))
    elif a.op == "cancel":
        if not a.all and not a.id:
            raise _err("cancel needs a rule id or --all")
        hit = cancel(loop_dir, a.id, all_=a.all)
        if a.json:
            print(json.dumps([r["id"] for r in hit]))
        else:
            for r in hit:
                print(f"schedule: cancelled {r['id']} {r['kind']} {args_text(r)}")
            if not hit:
                print("schedule: nothing to cancel")
    else:
        kinds = START_KINDS if a.start_only else None
        if a.fire:
            res = fire(loop_dir, now=a.now, kinds=kinds)
            rows = [{"id": o["rule"]["id"], "do": o["do"], "result": o["result"], "line": o["line"]} for o in res]
        else:
            now = int(time.time() if a.now is None else a.now)
            pend = list_rules(loop_dir)
            res = due(now, {"rules": pend, "facts": rule_facts(loop_dir, pend), "kinds": kinds})
            rows = [{"id": d["rule"]["id"], "do": d["do"],
                     "line": f"due: {d['rule']['kind']} {args_text(d['rule'])} ({d['rule']['id']}) → {d['do']}"}
                    for d in res]
        if a.json:
            print(json.dumps(rows, ensure_ascii=False))
        else:
            for row in rows:
                print(row["line"])
    return 0
