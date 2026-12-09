"""Warnings: what does not stop or block Loopster today but should be watched or acted on (OWNER-UX § 6k.2).

Pure functions: facts in, warning records out. Nothing here opens a file, runs a command or touches the network;
the callers (the web server, status.py, dashboard.py) gather the facts from what Loopster already records and pass
them in. A fact that is missing (key absent or None) gives no warning: never a guess, never a zero.

The module is `warns.py`, not `warnings.py`: that name would shadow the standard library's `warnings` for every
script run from this directory.

    account_kinds(facts, now, env)   A1–A9, the account and machine kinds
    project_kinds(facts, now, env)   P1–P9 of one project (only P2 when its monitoring is off)
    step_kinds(facts, now, env)      S1–S3 of one project's running steps
    record_kinds(facts, now, env)    R1–R3 of one project (R4 is the page's own)
    unmonitored(off, names, now)     P2 rows from the monitoring list alone
    order(records, selected)         the § 6k.2 order
    summary(records)                 {"warn", "info", "sig"} for snapshot and platforms

Record: {id, kind, label, severity, project: {id, name} | None, step, since, reason, todo, links, figures, sig}.
`sig` is the reason without its live figures (a band, a step and attempt, a version): the page's "Seen" holds
while it stays the same."""
import datetime
import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

VERSION = 1
REASON_MAX = 200
DEFAULTS = {"LOOPSTER_WARN_TIME_PCT": 150, "LOOPSTER_WARN_TOKENS_PCT": 150}
RANGES = {"LOOPSTER_WARN_TIME_PCT": (100, 1000), "LOOPSTER_WARN_TOKENS_PCT": (100, 1000)}
# A1/A3 level (4.5 S009t): one machine value, the policy key warn_usage_pct (controls.WARN_USAGE_*), passed in as
# facts["warn_usage_pct"]; plan usage belongs to the account, not to one project.
USAGE_PCT_DEFAULT = 90
USAGE_PCT_RANGE = (50, 99)
PLAN_STALE = 15 * 60
TOKEN_SOON = 24 * 3600
WEB_STOP_SHOW = 24 * 3600          # A9: shown for 24 h after the dashboard was started again (HEALTH.md § 3)
BUDGET_PCT = 80                     # P8: fixed, no setting (§ 6k.2)
RED_WAITS = ("usage", "env", "budget", "guard", "blocked", "gate")     # § 6c.2 B: a red stop, never P1
AUTOSTART_OFF = ("off", "not set", "disabled")
WINDOWS = (("five_hour", "Current session"), ("seven_day", "Weekly window"))
DEFAULT_ACCOUNT = "default"
LOOPSTER_FILES = ("loopster/",)             # P7: the loop's own files (TASKS, PROGRESS, archive, queue, state, logs)

LABELS = {
    "A1": "Plan usage approaching its limit", "A2": "Plan usage unknown", "A3": "Another account near its limit",
    "A4": "Hub host unreachable", "A5": "Web token expiring", "A6": "Disk space low",
    "A7": "Machine policy holding a project back", "A8": "Machine very busy", "A9": "Web dashboard had stopped",
    "P1": "Project paused", "P2": "Project not monitored", "P3": "Project idle",
    "P4": "Autostart off with steps pending", "P5": "Kit upgrade waits", "P6": "Scheduled control pending",
    "P7": "Uncommitted changes Loopster did not make", "P8": "Budget nearly used",
    "P9": "Runner stopped unexpectedly",
    "S1": "Step running long", "S2": "Step using many tokens", "S3": "Step retried or upgraded",
    "R1": "Brief or knowledge stale", "R2": "Plan checker warnings", "R3": "Owner queue lines not seen",
}
SEVERITY = {"A1": "warn", "A2": "info", "A3": "warn", "A4": "warn", "A5": "warn", "A6": "warn", "A7": "info",
            "A8": "warn", "A9": "info", "P9": "warn",
            "P1": "warn", "P2": "info", "P3": "info", "P4": "info", "P5": "info", "P6": "info", "P7": "warn",
            "P8": "warn", "S1": "warn", "S2": "warn", "S3": "info", "R1": "info", "R2": "info", "R3": "warn"}
QUEUE_DAYS = 7                      # R3 without a seen mark: lines dated in the last 7 days
QUEUE_MAX = 200                     # R3 reads the last 200 owner-queue lines
BUDGET_NAMES = {"LOOPSTER_PROGRAM_TOKEN_BUDGET": "Program token budget", "LOOPSTER_PROGRAM_COST_BUDGET": "Program cost budget",
                "LOOPSTER_DAY_TOKEN_CAP": "24-hour token cap", "LOOPSTER_DAY_COST_CAP": "24-hour cost cap"}
SCHEDULE_WORDS = {"pause-at": "Pause at", "resume-at": "Resume at", "start-at": "Start at",
                  "pause-after-step": "Pause after", "stop-after-step": "Stop after", "resume-after": "Resume after"}


# --------------------------------------------------------------------------------------------- helpers
def settings(values=None):
    """The per-project warning settings (time and tokens) as ints: a value that is not a whole number or is out of
    range → the default."""
    out = {}
    for key, default in DEFAULTS.items():
        v = (values or {}).get(key)
        try:
            n = int(str(v).strip())
        except (TypeError, ValueError):
            n = default
        lo, hi = RANGES[key]
        out[key] = n if lo <= n <= hi else default
    return out


def usage_pct(v):
    """The plan-usage warning level: a whole number in USAGE_PCT_RANGE, else USAGE_PCT_DEFAULT."""
    if isinstance(v, bool) or isinstance(v, float):
        return USAGE_PCT_DEFAULT
    try:
        n = int(str(v).strip())
    except (TypeError, ValueError):
        return USAGE_PCT_DEFAULT
    lo, hi = USAGE_PCT_RANGE
    return n if lo <= n <= hi else USAGE_PCT_DEFAULT


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _mask_line(text, env):
    """One line through the problems masking (sessions.mask where the kit has it), at most REASON_MAX chars."""
    try:
        import problems
        return problems.one_line(text, env or {}, REASON_MAX)
    except Exception:                                   # noqa: BLE001 — masking must never break the list
        t = " ".join(str(text or "").split())
        return t if len(t) <= REASON_MAX else t[:REASON_MAX - 1].rstrip() + "…"


def _zone(tz):
    if not tz:
        return None
    try:
        import common
        return common._zone(tz)
    except Exception:                                   # noqa: BLE001
        return None


def _when(epoch, now, tz=""):
    """'14:00' today, 'Mon 09:00' on another day (display zone when given, else UTC)."""
    z = _zone(tz) or datetime.timezone.utc
    t = datetime.datetime.fromtimestamp(epoch, z)
    n = datetime.datetime.fromtimestamp(now, z)
    return t.strftime("%H:%M") if t.date() == n.date() else t.strftime("%a %H:%M")


def _band(pct, size):
    return int(pct // size * size)


def _tokens(n):
    for div, unit in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if n >= div:
            v = n / div
            return ("%d%s" % (v, unit)) if v == int(v) or v >= 100 else ("%.1f%s" % (v, unit))
    return "%d" % n


def _hash(items):
    return hashlib.sha1("\n".join(items).encode("utf-8")).hexdigest()[:12]


def _rec(kind, key, project=None, step=None, since=None, reason="", todo="", links=(), figures=None, sig="",
         env=None):
    pname = project.get("name") if project else None
    rid = "%s:%s:%s" % (kind, pname or "-", step or "-")
    if key is not None:
        rid = "%s:%s:%s" % (kind, pname or "-", key)
    return {"id": rid, "kind": kind, "label": LABELS[kind], "severity": SEVERITY[kind],
            "project": {"id": project.get("id"), "name": pname} if project else None, "step": step,
            "since": _num(since), "reason": _mask_line(reason, env), "todo": _mask_line(todo, env),
            "links": [dict(x) for x in links], "figures": figures or {}, "sig": str(sig)}


USAGE = ({"kind": "usage", "label": "Usage"},)
CONTROLS = ({"kind": "controls", "label": "Controls"},)


def _controls(section):
    return ({"kind": "controls", "label": "Controls", "section": section},)


# ------------------------------------------------------------------------------------- account, machine
def account_kinds(facts, now, env=None):
    """A1–A7 from FACTS (each key optional; absent or None = not known, no warning, except `plan` = None, which
    is A2 'No plan usage recorded'):
      plan            the plan-usage record (`read_plan_usage()`: five_hour/seven_day {used_percentage,
                      resets_at}, updated) or None when there is none
      accounts        [{label, usage}] with usage = `accounts.plan_usage(label)` (None when it has none)
      account_errors  [text] of `accounts.read()` errors
      hosts           [{name, error, error_at, fails, since?}] of the hub poller
      tokens          [{id, label, expires, revoked}] of `engine/tokens.py`
      disks           [{mount, free_mb, min_free_mb, projects: [names]}]
      policy          [{project: {id, name}, reason: "slot" | "plan_guard", used, max, since}]
      machine         this machine's facts (`health.machine_facts()`), machine_policy the machine policy — A8
      web_last_stop   {last_seen, cause, started_again} of the web dashboard's last unexpected stop — A9
      warn_usage_pct  the machine policy's plan-usage warning level (A1, A3; missing or invalid → 90)
      tz              the display zone"""
    tz = facts.get("tz") or ""
    out = []
    limit = usage_pct(facts.get("warn_usage_pct"))
    if "plan" in facts:
        out += _a1_a2(facts.get("plan"), limit, now, tz, env)
    for acc in facts.get("accounts") or ():
        out += _a3(acc, limit, now, tz, env)
    for i, err in enumerate(facts.get("account_errors") or ()):
        out.append(_rec("A3", "accounts.conf:%d" % (i + 1), reason="accounts.conf: %s" % err,
                        todo="Fix `accounts.conf`", links=USAGE, sig="error:" + _hash([str(err)]), env=env))
    for h in facts.get("hosts") or ():
        out += _a4(h, now, tz, env)
    for t in facts.get("tokens") or ():
        out += _a5(t, now, tz, env)
    a6_mounts = []
    for d in facts.get("disks") or ():
        a6 = _a6(d, env)
        out += a6
        a6_mounts += [d.get("mount")] if a6 else []
    for p in facts.get("policy") or ():
        out += _a7(p, env)
    out += _a8(facts.get("machine"), facts.get("machine_policy"), a6_mounts, env)
    out += _a9(facts.get("web_last_stop"), now, tz, env)
    return out


def _health():
    import health
    return health


def _a8(machine, policy, a6_mounts, env):
    """HEALTH.md § 5–6: every figure past its machine-policy level (a disk A6 already names is left out)."""
    if not isinstance(machine, dict):
        return []
    figures, parts = _health().exceeded(machine, policy if isinstance(policy, dict) else {}, tuple(a6_mounts))
    if not parts:
        return []
    return [_rec("A8", "machine", reason="This computer is very busy: %s. Steps may run slowly or time out."
                 % ", ".join(parts),
                 todo="Close programs you do not need, or let fewer steps run at once. "
                      "The warning levels are in the machine policy.",
                 links=_controls("policy"), figures=figures, sig="A8:" + ",".join(sorted(figures)), env=env)]


def _a9(last, now, tz, env):
    """HEALTH.md § 3, § 6: the web dashboard had stopped unexpectedly; shown for 24 h after it was started again."""
    if not isinstance(last, dict):
        return []
    seen, again = _num(last.get("last_seen")), _num(last.get("started_again"))
    if seen is None or again is None or now - again >= WEB_STOP_SHOW:
        return []
    cause = str(last.get("cause") or "gone")
    why = "The web dashboard stopped at %s because %s. It was started again at %s." % (
        _when(seen, now, tz), _health().cause_text(cause), _when(again, now, tz))
    return [_rec("A9", "web", since=again, reason=why, todo="Nothing to do: it is running again.",
                 figures={"last_seen": seen, "cause": cause, "started_again": again},
                 sig="A9:%s:%d:%d" % (cause, seen, again), env=env)]


def _windows(rec, limit, now):
    for key, name in WINDOWS:
        w = rec.get(key) if isinstance(rec, dict) else None
        pct = _num(w.get("used_percentage")) if isinstance(w, dict) else None
        if pct is None or pct < limit:
            continue
        resets = _num(w.get("resets_at"))
        if resets is not None and resets <= now:
            continue
        yield key, name, pct, resets


def _a1_a2(plan, limit, now, tz, env):
    if not isinstance(plan, dict):
        return [_rec("A2", None, reason="No plan usage recorded", todo=A2_TODO, links=USAGE, sig="missing",
                     env=env)]
    out = []
    updated = _num(plan.get("updated"))
    if updated is None or now - updated > PLAN_STALE:
        mins = int((now - updated) // 60) if updated is not None else None
        why = ("Plan usage last updated %d min ago: the status line is not running" % mins if mins is not None
               else "Plan usage has no update time")
        return [_rec("A2", None, since=updated, reason=why, todo=A2_TODO, links=USAGE, sig="stale",
                     figures={"age_s": int(now - updated) if updated is not None else None}, env=env)]
    for key, name, pct, resets in _windows(plan, limit, now):
        at = (" until %s" % _when(resets, now, tz)) if resets is not None else ""
        if pct >= 100:
            why = "%s at its limit; projects wait%s" % (name, at)
        else:
            why = "%s at %d %%%s; Loopster will wait at 100 %%" % (
                name, pct, (", resets %s" % _when(resets, now, tz)) if resets is not None else "")
        out.append(_rec("A1", key, since=updated, reason=why,
                        todo="Slow down or pause Loopster until the reset; see Usage", links=USAGE,
                        figures={"window": key, "pct": pct, "resets_at": resets, "limit": limit},
                        sig="%s:%d:%s" % (key, _band(pct, 5), resets), env=env))
    return out


A2_TODO = "Open a Claude Code session with Loopster's status line, or run `loopster accounts` to check it"


def _a3(acc, limit, now, tz, env):
    label = str(acc.get("label") or "")
    usage = acc.get("usage")
    if not label or label == DEFAULT_ACCOUNT or not isinstance(usage, dict):
        return []
    hits = sorted(_windows(usage, limit, now), key=lambda w: -w[2])
    if not hits:
        return []
    key, name, pct, resets = hits[0]
    why = "Account %s: %s at %d %%%s" % (label, name.lower(), pct,
                                        (", resets %s" % _when(resets, now, tz)) if resets is not None else "")
    return [_rec("A3", label, since=usage.get("updated"), reason=why,
                 todo="Move projects to another account, or wait for the reset", links=USAGE,
                 figures={"account": label, "window": key, "pct": pct, "resets_at": resets},
                 sig="%s:%s:%d" % (label, key, _band(pct, 5)), env=env)]


def _error_class(text):
    t = (text or "").lower()
    if "permission denied" in t or "publickey" in t or "host key" in t:
        return "permission"
    if "timed out" in t or "timeout" in t:
        return "timeout"
    if "255" in t or "unreachable" in t or "no route" in t or "refused" in t or "resolve" in t:
        return "unreachable"
    return "error"


def _a4(h, now, tz, env):
    name, err, fails = h.get("name"), h.get("error"), _num(h.get("fails"))
    if not name or not err or fails is None or fails < 2:
        return []
    since = _num(h.get("since")) or _num(h.get("error_at"))
    why = "Host %s: %s, %d failed polls%s" % (name, err, fails, (" since %s" % _when(since, now, tz)) if since else "")
    return [_rec("A4", name, since=since, reason=why,
                 todo="Check the host is up and `ssh %s` works without a password" % name,
                 links=({"kind": "hub", "label": "Hub"},), figures={"host": name, "fails": fails},
                 sig="%s:%s" % (name, _error_class(err)), env=env)]


def _a5(t, now, tz, env):
    exp = _num(t.get("expires"))
    if exp is None or t.get("revoked") is not None or not t.get("id") or not (now < exp <= now + TOKEN_SOON):
        return []
    day = "today" if _when(exp, now, tz).count(" ") == 0 else "on " + _when(exp, now, tz).split(" ")[0]
    why = "Token '%s' expires %s at %s" % (t.get("label") or t.get("id"), day, _when(exp, now, tz).split(" ")[-1])
    return [_rec("A5", t["id"], since=exp - TOKEN_SOON, reason=why,
                 todo="Create a new token before it expires (Controls → Tokens)", links=_controls("tokens"),
                 figures={"expires": exp}, sig="%s:%d" % (t["id"], exp), env=env)]


def _a6(d, env):
    free, floor = _num(d.get("free_mb")), _num(d.get("min_free_mb"))
    mount = d.get("mount")
    if free is None or not floor or not mount or free >= 2 * floor:
        return []
    names = ", ".join(d.get("projects") or ()) or mount
    why = "%.1f GB free on the disk of %s; Loopster stops below %.1f GB" % (free / 1024.0, names, floor / 1024.0)
    return [_rec("A6", mount, reason=why,
                 todo="Free disk space; Loopster pauses with an environment fault below the limit",
                 figures={"free_mb": free, "min_free_mb": floor}, sig="%s:%d" % (mount, free // 1024), env=env)]


def _a7(p, env):
    proj = p.get("project") if isinstance(p.get("project"), dict) else None
    reason = p.get("reason")
    if not proj or reason not in ("slot", "plan_guard"):
        return []
    if reason == "slot":
        used, mx = _num(p.get("used")), _num(p.get("max"))
        if used is None or mx is None or used < mx:
            return []
        why = "%s waits for a worker slot (%d of %d in use)" % (proj.get("name"), used, mx)
        figures = {"used": used, "max": mx}
    else:
        why = "%s is held by the machine plan guard" % proj.get("name")
        figures = {}
    return [_rec("A7", None, project=proj, since=p.get("since"), reason=why,
                 todo="Raise the limit or change priorities in Controls → Machine policy",
                 links=_controls("policy"), figures=figures, sig="%s:%s" % (proj.get("id"), reason), env=env)]


# -------------------------------------------------------------------------------------------- projects
def unmonitored(off, names=None, now=None):
    """P2 rows from the monitoring list alone (`monitor.json` `off`: {platform id: {t, by}}) and the projects'
    names ({id: name}). Nothing of those loops is read."""
    out = []
    for pid in sorted(off or {}):
        ent = off[pid] if isinstance(off[pid], dict) else {}
        out.append(_p2({"id": pid, "name": (names or {}).get(pid) or pid}, ent.get("t"), now))
    return out


def _p2(project, t, now):
    since = _num(t)
    why = "%s is not monitored%s: this dashboard does not read its Loopster" % (
        project["name"], (" since %s" % _when(since, now if now is not None else since)) if since else "")
    return _rec("P2", None, project=project, since=since, reason=why,
                todo="Turn monitoring on to see its steps and warnings",
                links=({"kind": "monitor", "label": "Monitoring"},), sig=str(since or ""))


def project_kinds(facts, now, env=None):
    """P1–P8 of one project from FACTS (each key optional; absent or None = not known, no warning):
      project {id, name}; monitored (False → only P2 from monitor_t, nothing else is looked at)
      pending (open steps of the active program), alive (runner runs), step (its current step), wait (wait kind),
      stop_flag (mtime of the stop flag, None when absent), hold ({t, until} of a live owner hold),
      stop_after (mtime of owner_stop_after_program) — P1
      queue [{slug, held}], last_line_t — P3;  autostart — P4;  kit_version, kit_installed — P5
      schedule (rules of schedule.json) — P6
      dirty [paths], running, baseline_dirty [paths], loop_files [extra loop-owned paths] — P7
      budgets [{key, used, limit}] (the sums of metrics.guard_check) — P8
      runner_stopped (`health.runner_state()`: the runner stopped without being asked) — P9
      settings (the project's warning settings), tz"""
    project = facts.get("project") or {}
    if facts.get("monitored") is False:
        return [_p2(project, facts.get("monitor_t"), now)]
    tz = facts.get("tz") or ""
    out = []
    out += _p1(project, facts, now, tz, env)
    out += _p3(project, facts, env)
    out += _p4(project, facts, env)
    out += _p5(project, facts, env)
    for rule in facts.get("schedule") or ():
        out += _p6(project, rule, now, tz, env)
    out += _p7(project, facts, env)
    for b in facts.get("budgets") or ():
        out += _p8(project, b, env)
    out += _p9(project, facts.get("runner_stopped"), now, tz, env)
    return out


def _p9(project, st, now, tz, env):
    """HEALTH.md § 6: the runner's marker was left behind (killed, crashed, the computer restarted)."""
    if not isinstance(st, dict):
        return []
    seen = _num(st.get("last_seen"))
    if seen is None:
        return []
    cause = str(st.get("cause") or "gone")
    text = st.get("cause_text") or _health().cause_text(cause, st.get("exit"))
    why = "Loopster stopped working on this project at %s because %s. Nobody asked it to stop." % (
        _when(seen, now, tz), text)
    return [_rec("P9", "runner", project=project, since=seen, reason=why,
                 todo="Start it again with `loopster/start.sh`. To have it start by itself after a restart, run "
                      "`loopster/autostart.sh enable`.",
                 links=_controls("runner"), figures={"cause": cause, "last_seen": seen},
                 sig="P9:%s:%d" % (cause, seen), env=env)]


def _hold_live(hold, now):
    if not isinstance(hold, dict):
        return False
    until = hold.get("until")
    try:
        u = int(str(until).strip())
    except (TypeError, ValueError):
        return False
    return u == 0 or u > now


def _p1(project, f, now, tz, env):
    pending, alive = _num(f.get("pending")), f.get("alive")
    if not pending or pending <= 0 or alive is None:
        return []
    if alive and f.get("wait") in RED_WAITS:
        return []                                       # an error, a limit or a gate: Problems, red
    stop, hold, after = _num(f.get("stop_flag")), f.get("hold"), _num(f.get("stop_after"))
    if alive and stop is not None and not _hold_live(hold, now) and f.get("wait") != "hold":
        return []                                       # 4.5 S009z: running but set to stop (pink), not a warning
    if stop is not None:
        kind, since = "stop flag", stop
    elif _hold_live(hold, now):
        kind, since = "hold", _num(hold.get("t"))
    elif not alive and after is not None:
        kind, since = "stop after program", after
    else:
        return []                                       # running, or a crash / kill / sign-in failure (red)
    at = (" since %s" % _when(since, now, tz)) if since else ""
    if alive and kind == "stop flag" and f.get("step"):
        why = "Paused by the user (stop flag): stopping after %s; %d steps wait" % (f["step"], pending)
    elif kind == "hold":
        why = "Paused by the owner (hold)%s; %d steps wait" % (at, pending)
    elif kind == "stop after program":
        why = "Stopped after its program as asked%s; %d steps wait" % (at, pending)
    else:
        why = "Paused by the user (stop flag)%s; %d steps wait" % (at, pending)
    return [_rec("P1", None, project=project, since=since, reason=why,
                 todo="Resume: Controls → Resume, or `loopster/start.sh`", links=CONTROLS,
                 figures={"pending": pending, "stop": kind}, sig="%s:%s" % (kind, since or ""), env=env)]


def _p3(project, f, env):
    queue = f.get("queue")
    if f.get("alive") is not False or f.get("pending") != 0 or queue is None:
        return []
    if not queue:
        why, sig = "Idle: no program queued", "idle"
    elif all(q.get("held") for q in queue):
        why, sig = "%d program%s queued, all held" % (len(queue), "s" if len(queue) != 1 else ""), "held"
    else:
        return []
    return [_rec("P3", None, project=project, since=f.get("last_line_t"), reason=why,
                 todo="Queue a program, or release a held one", links=_controls("queue"),
                 figures={"queued": len(queue)}, sig=sig, env=env)]


def _p4(project, f, env):
    pending, auto = _num(f.get("pending")), f.get("autostart")
    if not pending or pending <= 0 or not isinstance(auto, str) or auto.strip().lower() not in AUTOSTART_OFF:
        return []
    return [_rec("P4", None, project=project,
                 reason="Autostart is off: after a reboot Loopster does not resume (%d steps pending)" % pending,
                 todo="`loopster/autostart.sh enable`", links=_controls("autostart"), figures={"pending": pending},
                 sig="off", env=env)]


def _version(v):
    parts = []
    for p in str(v).strip().lstrip("v").split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        if not digits:
            return None
        parts.append(int(digits))
    return tuple(parts + [0] * (3 - len(parts)))


def _p5(project, f, env):
    have, inst = f.get("kit_version"), f.get("kit_installed")
    if not have or not inst:
        return []
    a, b = _version(have), _version(inst)
    if a is None or b is None or a >= b:
        return []
    return [_rec("P5", None, project=project,
                 reason="Kit %s here, %s installed on this machine" % (have, inst),
                 todo="Upgrade at the next program boundary: Controls → Upgrade", links=_controls("upgrade"),
                 figures={"kit_version": have, "kit_installed": inst}, sig="%s>%s" % (have, inst), env=env)]


def _p6(project, rule, now, tz, env):
    if not isinstance(rule, dict) or rule.get("state") != "pending" or not rule.get("id"):
        return []
    kind = rule.get("kind") or ""
    word = SCHEDULE_WORDS.get(kind, kind)
    at = _num(rule.get("at"))
    target = _when(at, now, tz) if at is not None else (rule.get("step") or rule.get("program") or "")
    why = ("%s %s" % (word, target)).strip()
    if rule.get("by"):
        why += " (scheduled by %s)" % rule["by"]
    return [_rec("P6", rule["id"], project=project, since=rule.get("created"), reason=why,
                 todo="Cancel or change it in Controls → Schedule if it is no longer wanted",
                 links=_controls("schedule"), figures={"rule": rule["id"], "kind": kind, "at": at},
                 sig=rule["id"], env=env)]


def _p7(project, f, env):
    dirty = f.get("dirty")
    if dirty is None:
        return []                                       # no git, or not read: nothing
    own = tuple(LOOPSTER_FILES) + tuple(f.get("loop_files") or ())
    paths = {p for p in dirty if p and not any(p == o or (o.endswith("/") and p.startswith(o)) for o in own)}
    if f.get("running"):
        base = f.get("baseline_dirty")
        if base is None:
            return []
        paths &= set(base)
    paths = sorted(paths)
    if not paths:
        return []
    shown = ", ".join(paths[:2]) + (" and %d more" % (len(paths) - 2) if len(paths) > 2 else "")
    why = "%d file%s changed outside Loopster: %s; a step that must change them will wait" % (
        len(paths), "s" if len(paths) != 1 else "", shown)
    return [_rec("P7", None, project=project, reason=why, todo="Commit or revert them",
                 links=({"kind": "owner_queue", "label": "Owner queue"},),
                 figures={"count": len(paths), "paths": paths[:20]}, sig=_hash(paths), env=env)]


def _p8(project, b, env):
    key, used, limit = b.get("key"), _num(b.get("used")), _num(b.get("limit"))
    if key not in BUDGET_NAMES or used is None or not limit or limit <= 0:
        return []
    pct = used * 100.0 / limit
    if not (BUDGET_PCT <= pct < 100):
        return []
    if "COST" in key:
        fig = "$%.2f of $%.2f" % (used, limit)
    else:
        fig = "%s of %s" % (_tokens(used), _tokens(limit))
    why = "%s %d %% used (%s)" % (BUDGET_NAMES[key], int(pct), fig)
    return [_rec("P8", key, project=project, reason=why,
                 todo="Raise the budget in Controls → Settings, or let Loopster stop when it is reached",
                 links=_controls("settings"), figures={"key": key, "used": used, "limit": limit, "pct": int(pct)},
                 sig="%s:%d" % (key, _band(pct, 5)), env=env)]


# ----------------------------------------------------------------------------------------------- steps
def _step_link(sid):
    return ({"kind": "step", "label": "Step details", "step": sid, "tab": "work"},)


def step_kinds(facts, now, env=None):
    """S1–S3 of one project's running steps from FACTS (each key optional; absent or None = no warning):
      project {id, name}; settings (the project's warning settings); ladder [rungs, weakest first]
      running [{id, attempt, started (epoch of the attempt's start), attempt_started (the same when not given),
               est_secs (from the step's `est:` tag only: None without one), est_tokens (its `tok:` tag only),
               tokens (the running attempt's tokens so far), rung, tag_rung, fallback (the Fable fallback)}]
      done {tokens, expected}: the program's done steps that have a `tok:` tag, actual against expected"""
    project = facts.get("project") or {}
    s = settings(facts.get("settings"))
    ladder = list(facts.get("ladder") or ())
    out = []
    for st in facts.get("running") or ():
        if not isinstance(st, dict) or not st.get("id"):
            continue
        out += _s1(project, st, now, s["LOOPSTER_WARN_TIME_PCT"], env)
        out += _s2(project, st, s["LOOPSTER_WARN_TOKENS_PCT"], env)
        out += _s3(project, st, ladder, env)
    done = facts.get("done") or {}
    used, exp = _num(done.get("tokens")), _num(done.get("expected"))
    if used is not None and exp:
        pct = used * 100.0 / exp
        if pct >= s["LOOPSTER_WARN_TOKENS_PCT"]:
            out.append(_rec("S2", "program", project=project, reason="Done steps used %s of %s expected (%d %%)" % (
                _tokens(used), _tokens(exp), int(pct)), todo="Check the step's work; split big steps in the next plan",
                figures={"tokens": int(used), "expected": int(exp), "pct": int(pct)},
                sig="program:%d" % _band(pct, 50), env=env))
    return out


def _s1(project, st, now, limit, env):
    est, started = _num(st.get("est_secs")), _num(st.get("started"))
    if not est or started is None or est <= 0:
        return []
    elapsed = now - started
    pct = elapsed * 100.0 / est
    if pct < limit:
        return []
    sid = st["id"]
    return [_rec("S1", None, project=project, step=sid, since=int(started + est * limit / 100.0),
                 reason="%s at %d m of %d m expected (%d %%)" % (sid, elapsed // 60, est // 60, int(pct)),
                 todo="Look at its live work; stop it if it is stuck", links=_step_link(sid),
                 figures={"elapsed_s": int(elapsed), "expected_s": int(est), "pct": int(pct)},
                 sig="%s:%s:%d" % (sid, st.get("attempt") or 1, _band(pct, 50)), env=env)]


def _s2(project, st, limit, env):
    exp, used = _num(st.get("est_tokens")), _num(st.get("tokens"))
    if not exp or used is None or exp <= 0:
        return []
    pct = used * 100.0 / exp
    if pct < limit:
        return []
    sid = st["id"]
    return [_rec("S2", None, project=project, step=sid,
                 reason="%s used %s of %s expected (%d %%)" % (sid, _tokens(used), _tokens(exp), int(pct)),
                 todo="Check the step's work; split big steps in the next plan", links=_step_link(sid),
                 figures={"tokens": int(used), "expected": int(exp), "pct": int(pct)},
                 sig="%s:%d" % (sid, _band(pct, 50)), env=env)]


def _s3(project, st, ladder, env):
    sid, rung, tag = st["id"], st.get("rung") or "", st.get("tag_rung") or ""
    try:
        attempt = int(st.get("attempt") or 1)
    except (TypeError, ValueError):
        attempt = 1
    upgraded = bool(rung and tag and rung in ladder and tag in ladder and ladder.index(rung) > ladder.index(tag))
    fallback = bool(st.get("fallback"))
    if attempt < 2 and not upgraded and not fallback:
        return []
    bits = ["%s attempt %d" % (sid, attempt)] if attempt >= 2 else [sid]
    if fallback:
        bits.append("on the Fable fallback (%s)" % rung if rung else "on the Fable fallback")
    elif rung:
        bits.append("on %s (tag %s)" % (rung, tag) if tag and tag != rung else "on %s" % rung)
    since = st.get("attempt_started") if st.get("attempt_started") is not None else st.get("started")
    return [_rec("S3", None, project=project, step=sid, since=since, reason=", ".join(bits),
                 todo="Read why the last attempt failed", links=_step_link(sid),
                 figures={"attempt": attempt, "rung": rung, "tag_rung": tag, "fallback": fallback},
                 sig="%s:%d:%s" % (sid, attempt, rung), env=env)]


# --------------------------------------------------------------------------------------- plan, records
_SRC_RE = None


def _sources(text):
    """The file names a brief-stale report mentions, in order, once each."""
    global _SRC_RE
    if _SRC_RE is None:
        import re
        _SRC_RE = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)*[\w-]+\.(?:md|py|sh|ps1|js|json|conf|txt|toml|yml|yaml))\b")
    seen = []
    for m in _SRC_RE.finditer(text or ""):
        if m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


def line_hash(line):
    """The seen mark's hash of one owner-queue line (sha1 hex)."""
    return hashlib.sha1(str(line).encode("utf-8")).hexdigest()


def _line_day(line):
    try:
        return int(datetime.datetime.strptime(str(line)[2:12], "%Y-%m-%d").replace(
            tzinfo=datetime.timezone.utc).timestamp())
    except ValueError:
        return None


def unseen_lines(lines, mark, now):
    """The owner-queue lines after the seen MARK ({lines, hash}); without a mark, those dated in the last
    QUEUE_DAYS days."""
    lines = list(lines or ())[-QUEUE_MAX:]
    if isinstance(mark, dict) and mark.get("hash"):
        for i in range(len(lines) - 1, -1, -1):
            if line_hash(lines[i]) == mark["hash"]:
                return lines[i + 1:]
        n = _num(mark.get("lines"))
        return lines[int(n):] if n is not None and 0 <= n <= len(lines) else lines
    cut = now - (QUEUE_DAYS + 1) * 86400            # a line carries its day only: count that whole day
    return [l for l in lines if (_line_day(l) or 0) > cut]


def record_kinds(facts, now, env=None):
    """R1–R3 of one project from FACTS (each key optional; absent or None = no warning):
      project {id, name}
      brief_stale {text, t}: `loopster/.state/brief-stale` and its mtime; knowledge_stale {count, anchors}
      lint [{program, codes: [W-codes of plan_lint]}]: the active and each queued program
      owner_queue {lines: [the "- " lines], seen: {lines, hash} | None}: the web server's seen mark"""
    project = facts.get("project") or {}
    out = []
    out += _r1(project, facts.get("brief_stale"), facts.get("knowledge_stale"), env)
    for prog in facts.get("lint") or ():
        out += _r2(project, prog, env)
    out += _r3(project, facts.get("owner_queue"), now, env)
    return out


def _r1(project, brief, know, env):
    parts, sig, since, figures = [], [], None, {}
    if isinstance(brief, dict) and str(brief.get("text") or "").strip():
        src = _sources(brief["text"])
        n = len(src)
        shown = ", ".join(src[:2]) + (", …" if n > 2 else "")
        parts.append("Brief stale: %d source%s changed (%s)" % (n, "" if n == 1 else "s", shown) if n
                     else "Brief stale")
        sig += ["brief"] + src
        since = _num(brief.get("t"))
        figures["brief_sources"] = n
    if isinstance(know, dict) and (_num(know.get("count")) or 0) > 0:
        n = int(know["count"])
        parts.append("%d knowledge entr%s stale" % (n, "y" if n == 1 else "ies"))
        sig += ["knowledge"] + sorted(str(a) for a in know.get("anchors") or ())
        figures["knowledge_entries"] = n
    if not parts:
        return []
    return [_rec("R1", None, project=project, since=since, reason="; ".join(parts),
                 todo="The next review step refreshes them; nothing to do unless it is long overdue",
                 links=({"kind": "brief", "label": "Brief"},), figures=figures, sig=_hash(sig), env=env)]


def _r2(project, prog, env):
    codes = [str(c) for c in (prog or {}).get("codes") or ()]
    slug = str((prog or {}).get("program") or "")
    if not codes or not slug:
        return []
    count = {}
    for c in codes:
        count[c] = count.get(c, 0) + 1
    ordered = sorted(count, key=lambda c: (-count[c], c))
    return [_rec("R2", slug, project=project, reason="%s: %d warning%s (%s)" % (
        slug, len(codes), "" if len(codes) == 1 else "s", ", ".join("%s ×%d" % (c, count[c]) for c in ordered)),
        todo="Open the program in the editor and fix them before it starts",
        links=({"kind": "editor", "label": "Program editor", "program": slug},),
        figures={"program": slug, "codes": count}, sig="%s:%s" % (slug, ",".join(sorted(count))), env=env)]


def _r3(project, oq, now, env):
    if not isinstance(oq, dict):
        return []
    new = unseen_lines(oq.get("lines"), oq.get("seen"), now)
    if not new:
        return []
    last = str(new[-1])
    text = last[2:]
    bits = [b.strip() for b in text.split("·")]
    if len(bits) >= 4:
        text = "%s (%s)" % (bits[3].replace("owner:", "").strip() or bits[1], bits[2])
    if len(text) > 90:
        text = text[:89].rstrip() + "…"
    days = [d for d in (_line_day(l) for l in new) if d is not None]
    n = len(new)
    return [_rec("R3", None, project=project, since=min(days) if days else None,
                 reason="%d owner-queue line%s not seen, the newest: '%s'" % (n, "" if n == 1 else "s", text),
                 todo="Read them and act; mark them seen", links=({"kind": "owner_queue", "label": "Owner queue"},),
                 figures={"unseen": n}, sig="%d:%s" % (n, line_hash(last)[:12]), env=env)]


# ------------------------------------------------------------------------------------------ order, sums
def order(records, selected=None):
    """warn before info; inside one severity the selected project's first, then account and machine, then other
    projects by name; then oldest `since` first (none last); ties by id."""
    def key(r):
        proj = r.get("project") or None
        if proj and selected and proj.get("id") == selected:
            group, name = 0, ""
        elif not proj:
            group, name = 1, ""
        else:
            group, name = 2, str(proj.get("name") or "")
        since = r.get("since")
        return (0 if r.get("severity") == "warn" else 1, group, name,
                0 if since is not None else 1, since or 0, str(r.get("id")))
    return sorted(records, key=key)


def summary(records):
    """Counts and a signature (hash of the sorted ids and sigs): the page refetches only when it changes."""
    warn = sum(1 for r in records if r.get("severity") == "warn")
    pairs = sorted("%s=%s" % (r.get("id"), r.get("sig")) for r in records)
    return {"warn": warn, "info": len(records) - warn, "sig": _hash(pairs) if pairs else ""}


# ---- terminal views (status.py, dashboard.py; § 6k.2 CLI) --------------------------------------------------
CLI_MARK = {"warn": "!", "info": "i"}
CLI_COLOUR = {"warn": "\033[33m", "info": "\033[2m"}   # amber, muted


def cli_lines(records, colour=False):
    """The Warnings section of status.py: a heading, then per warning ` ! <label> · <reason>` (`i` for info)
    and its what-to-do line indented; [] when there are none."""
    if not records:
        return []
    out = ["Warnings (%d)" % len(records)]
    for r in records:
        sev = r.get("severity") or "info"
        line = " %s %s · %s" % (CLI_MARK.get(sev, "i"), r.get("label") or r.get("kind") or "", r.get("reason") or "")
        out.append(CLI_COLOUR.get(sev, "") + line + "\033[0m" if colour else line)
        if r.get("todo"):
            out.append("    " + r["todo"])
    return out


def steps_line(records):
    """`Warnings: <n> — <first reason>[; +<k> more]` (status.py --steps, dashboard.py); None when there are none."""
    if not records:
        return None
    text = "Warnings: %d — %s" % (len(records), records[0].get("reason") or records[0].get("label") or "")
    return text + ("; +%d more" % (len(records) - 1) if len(records) > 1 else "")
