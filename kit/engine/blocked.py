"""Blocked steps: the block clock and loopster/.state/blocked.json (FEATURES §§ 14.2, 14.5; S007).

The runner calls this module only when LOOPSTER_BLOCK_AFTER > 0 (0 = off: no call, no file, the 4.1 waits). It is the
only writer of blocked.json (the runner, or controls.py under the loop lock, runs it); every write is an atomic
replace. Words: a step's *clock* adds the seconds the runner spends in step-scope waits for it (§ 14.2); when the
clock reaches LOOPSTER_BLOCK_AFTER the runner parks the step and calls `mark`; the step is then *blocked* until `clear`.

    blocked.py tick    --step <id> --kind <k> [--fault <key>] --secs <n> --after <secs|5m> [--reason <text>]
                       prints counting | blocked | paused (paused = off, or the same fault as a blocked step: rule 4)
    blocked.py reset   --step <id> | --all          drop the clock (progress, counted outcome, deferred, done)
    blocked.py mark    --step <id> --kind <k> [--fault <key>] --reason <text> [--probe <cmd>] [--scope step|machine]
                       [--parked-ref R --parked-sha S --parked-base B --parked-files a,b] [--worktree W]
                       [--held-up S1,S2] [--by runner|cli|web:…] [--backoff-max <secs|30m>]
                       prints first | again (owner-queue dedup); the first re-check is due after min(1 min, backoff-max)
    blocked.py clear   --step <id>[,<id>] | --all   unblock; prints the ids that were blocked
    blocked.py checked --step <id> --result <text> [--backoff-max <secs|30m>]   a failed re-check: back-off 1, 2, 4 … min
    blocked.py due                                  "<id> <next_check epoch> <secs left>" of the earliest re-check, or ""
    blocked.py check-due [--tasks <file>]           blocked ids whose re-check is due now (file order with --tasks)
    blocked.py refresh-held --tasks <file>          held_up of every blocked step from deps.py; "<id> <held ids>" lines;
                                                    first drops the steps that are no longer open ([x]/[~]; JSON "dropped")
    blocked.py ids                                  blocked ids, comma-separated (for deps.py / schedule.py --blocked)
    blocked.py list                                 one line per blocked step and clock
  every command: --state loopster/.state/blocked.json [--program <slug>] [--json] [--now <epoch>]

With --program, a file of another program (or one that cannot be read) is moved aside as blocked.json.bad-<epoch>
and the log line is printed on stderr (the runner logs it). Exit codes as every engine module (common.py): 0 ok,
2 usage error, 4 internal error."""
import argparse
import json
import os
import re
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

VERSION = 1
ID_RE = re.compile(r"^S[0-9a-z]+\Z")
KIND_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}\Z")
# owner_action (OWNER-UX § 6d.1, 4.7 S005): the worker's ENV_FAULT entry said `Kind: owner`; blocked at once, no clock
# needs (OWNER-UX § 6d.2, 4.7 S006): the step's `needs:` prerequisites are unmet before any session (engine/needs.py);
# blocked at once, its probe is the needs check
KINDS = ("worker", "probe", "sandbox", "agent", "owner", "owner_action", "needs")   # a later step-scope wait kind is allowed too
SCOPES = ("step", "machine")
REASON_MAX = 200
FIRST_BACKOFF = 60
BACKOFF_MAX = 1800                                           # ENV_BACKOFF_MAX default
DURATION_RE = re.compile(r"^([0-9]{1,6})([smhd]?)\Z")
UNIT_SECS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}


def _now(now):
    return int(time.time()) if now is None else int(now)


def _check_id(step):
    if not isinstance(step, str) or not ID_RE.match(step):
        raise ValueError(f"not a step id: {step!r}")


def _check_kind(kind):
    if not isinstance(kind, str) or not KIND_RE.match(kind):
        raise ValueError(f"not a wait kind: {kind!r}")


def one_line(text, limit=REASON_MAX):
    return " ".join(str(text or "").split())[:limit]


def duration(value):
    """Seconds of `300`, `5m`, `1h` …; ValueError otherwise."""
    m = DURATION_RE.match(str(value).strip())
    if not m:
        raise ValueError(f"not a duration: {value!r}")
    return int(m.group(1)) * UNIT_SECS[m.group(2)]


# ---------------------------------------------------------------------------------------------- file

def empty(program=""):
    return {"version": VERSION, "program": program or "", "clocks": {}, "blocked": [], "history": {}}


def _valid(data):
    return (isinstance(data, dict) and isinstance(data.get("clocks"), dict) and isinstance(data.get("blocked"), list)
            and isinstance(data.get("history"), dict)
            and all(isinstance(e, dict) and ID_RE.match(str(e.get("step", ""))) for e in data["blocked"]))


def load(path, program="", now=None):
    """(state, log line). A missing file is an empty state. A file that cannot be read, or one of another program
    when PROGRAM is given, is moved aside as `<path>.bad-<epoch>` and the log line says so."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return empty(program), ""
    except (OSError, ValueError) as e:
        return empty(program), _aside(path, now, f"cannot be read ({one_line(e, 80)})")
    if not _valid(data):
        return empty(program), _aside(path, now, "cannot be read (not a blocked.json)")
    if program and data.get("program") and data["program"] != program:
        return empty(program), _aside(path, now, f"belongs to program {data['program']}, not {program}")
    data.setdefault("version", VERSION)
    if program:
        data["program"] = program
    return data, ""


def _aside(path, now, why):
    dest = f"{path}.bad-{_now(now)}"
    try:
        os.replace(path, dest)
    except OSError as e:
        return f"blocked state: {path} {why}; could not move it aside: {one_line(e, 80)}"
    return f"blocked state: {path} {why}; moved aside as {dest}"


def save(path, state):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".blocked.", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------------------------- queries

def entry(state, step):
    for e in state["blocked"]:
        if e.get("step") == step:
            return e
    return None


def ids(state):
    return [e["step"] for e in state["blocked"]]


def same_fault(state, step, kind, fault):
    """The blocked step (not STEP) whose fault is this one (§ 14.2 rule 4), else None. Every sandbox fault is the
    same fault; an owner block, an owner-action block, a needs block or an empty fault key matches nothing."""
    for e in state["blocked"]:
        if e.get("step") == step:
            continue
        if kind == "sandbox" and e.get("kind") == "sandbox":
            return e["step"]
        if kind not in ("owner", "owner_action", "needs") and fault and e.get("kind") == kind and e.get("fault") == fault:
            return e["step"]
    return None


def _file_order(step_ids, tasks_text):
    if not tasks_text:
        return list(step_ids)
    pos = {s.id: i for i, s in enumerate(common.parse_tasks(tasks_text))}
    return sorted(step_ids, key=lambda s: (pos.get(s, len(pos)), s))


def due(state, now=None):
    """The earliest re-check: {"step", "next_check", "in"} or None when nothing is blocked."""
    now = _now(now)
    best = None
    for e in state["blocked"]:
        if best is None or e.get("next_check", 0) < best.get("next_check", 0):
            best = e
    if best is None:
        return None
    nc = int(best.get("next_check", 0))
    return {"step": best["step"], "next_check": nc, "in": max(0, nc - now)}


def check_due(state, now=None, tasks_text=""):
    now = _now(now)
    return _file_order([e["step"] for e in state["blocked"] if int(e.get("next_check", 0)) <= now], tasks_text)


# ---------------------------------------------------------------------------------------------- changes

def tick(state, step, kind, fault, secs, after, reason="", now=None):
    """Add SECS of a step-scope wait to STEP's clock (§ 14.2). Result: counting, blocked (the clock reached AFTER,
    or the step is blocked already: the runner parks it and calls mark) or paused (AFTER <= 0 = off, nothing
    written; or the same fault as a blocked step, `same_fault` names it, the clock does not run)."""
    _check_id(step)
    _check_kind(kind)
    now, secs, after = _now(now), max(0, int(secs)), int(after)
    if after <= 0:
        return {"result": "paused", "step": step, "waited": 0, "after": after}
    if entry(state, step) is not None:
        return {"result": "blocked", "step": step, "waited": 0, "after": after}
    other = same_fault(state, step, kind, fault)
    if other:
        c = state["clocks"].get(step) or {}
        return {"result": "paused", "step": step, "waited": c.get("waited", 0), "after": after, "same_fault": other}
    c = state["clocks"].get(step)
    if c is None:
        c = state["clocks"][step] = {"kind": kind, "fault": fault or "", "started": now, "waited": 0,
                                     "updated": now, "reason": ""}
    c.update(kind=kind, fault=fault or "", updated=now)
    c["waited"] = int(c.get("waited", 0)) + secs
    if reason:
        c["reason"] = one_line(reason)
    res = "blocked" if c["waited"] >= after else "counting"
    return {"result": res, "step": step, "waited": c["waited"], "after": after}


def reset(state, step):
    """Drop STEP's clock (None = every clock). True when a clock was dropped."""
    if step is None:
        had = bool(state["clocks"])
        state["clocks"] = {}
        return had
    return state["clocks"].pop(step, None) is not None


def mark(state, step, kind, fault, reason, probe="", scope="step", parked=None, held_up=(), by="runner", now=None,
         backoff_max=BACKOFF_MAX):
    """Block STEP (§ 14.3 step 2): the entry replaces an earlier one, the clock goes into it; its first re-check is
    due after 1 min (at most BACKOFF_MAX). Returns (entry, first) — first = the first block of STEP in this program
    (the owner-queue line is written only then)."""
    _check_id(step)
    _check_kind(kind)
    if scope not in SCOPES:
        raise ValueError(f"not a fault scope: {scope!r}")
    now = _now(now)
    c = state["clocks"].pop(step, None) or {}
    e = {"step": step, "since": now, "clock_started": int(c.get("started", now)), "waited": int(c.get("waited", 0)),
         "kind": kind, "scope": scope, "fault": fault or "", "reason": one_line(reason), "probe": probe or "",
         "parked": parked or None, "last_check": 0, "next_check": now + min(FIRST_BACKOFF, max(1, int(backoff_max))), "checks": 0,
         "check_result": "", "held_up": list(held_up or ()), "by": by or "runner"}
    state["blocked"] = [x for x in state["blocked"] if x.get("step") != step] + [e]
    h = state["history"].setdefault(step, {"blocks": 0, "last_unblocked": 0})
    h["blocks"] = int(h.get("blocks", 0)) + 1
    return e, h["blocks"] == 1


def clear(state, steps, now=None):
    """Unblock STEPS (None = all); their clocks go too. Returns the ids that were blocked, in state order."""
    now = _now(now)
    gone = [e["step"] for e in state["blocked"] if steps is None or e["step"] in steps]
    state["blocked"] = [e for e in state["blocked"] if e["step"] not in gone]
    for s in gone:
        state["clocks"].pop(s, None)
        state["history"].setdefault(s, {"blocks": 0, "last_unblocked": 0})["last_unblocked"] = now
    return gone


def checked(state, step, result, backoff_max=BACKOFF_MAX, now=None):
    """Record a failed re-check of STEP (§ 14.4): next_check by the 4.1 back-off 1, 2, 4 … min, at most
    BACKOFF_MAX (as the 4.1 env_backoff_secs: a cap below 1 min is honoured). Returns the entry, or None when STEP
    is not blocked."""
    e = entry(state, step)
    if e is None:
        return None
    now = _now(now)
    e["checks"] = int(e.get("checks", 0)) + 1
    wait = min(FIRST_BACKOFF * 2 ** min(e["checks"] - 1, 20), max(1, int(backoff_max)))
    e.update(last_check=now, next_check=now + wait, check_result=one_line(result))
    return e


def drop_closed(state, tasks_text, now=None):
    """Unblock every step that is no longer open in TASKS_TEXT ([x] or [~]: ticked, or deferred by the owner without
    the runner's defer_step), so it holds nothing back. A step missing from the file, or an unreadable file, drops
    nothing. Returns the dropped ids, in state order (S013)."""
    if not tasks_text:
        return []
    closed = {s.id for s in common.parse_tasks(tasks_text) if s.mark != " "}
    gone = [e["step"] for e in state["blocked"] if e["step"] in closed]
    return clear(state, set(gone), now=now) if gone else []


def refresh_held(state, tasks_text):
    """held_up of every blocked step = its open dependents in the graph (deps.py), file order."""
    import deps
    g = deps.Graph(tasks_text)
    marks = {s.id: s.mark for s in g.steps}
    for e in state["blocked"]:
        e["held_up"] = [d for d in g.dependents(e["step"]) if marks.get(d) == " "]
    return {e["step"]: e["held_up"] for e in state["blocked"]}


# ---------------------------------------------------------------------------------------------- CLI

class _Usage(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _Usage(message)


def _ids_arg(value):
    out = [x.strip() for x in (value or "").split(",") if x.strip()]
    bad = [x for x in out if not ID_RE.match(x)]
    if bad:
        raise _Usage("not a step id: " + ", ".join(bad))
    return out


def _dur(value, what):
    try:
        return duration(value)
    except ValueError:
        raise _Usage(f"{what}: not a duration: {value!r}")


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError as e:
        raise _Usage(f"cannot read {path}: {e.strerror or e}")


def _show_entry(e, now):
    left = max(0, int(e.get("next_check", 0)) - now)
    return (f"{e['step']} blocked {e['kind']} since={e['since']} waited={e.get('waited', 0)}s checks={e.get('checks', 0)}"
            f" next_check_in={left}s held_up={','.join(e.get('held_up') or []) or 'none'} — {e.get('reason', '')}")


def run(a):
    now = _now(a.now)
    state, msg = load(a.state, a.program, now=now)
    if msg:
        sys.stderr.write(msg + "\n")
    write, out, text = False, None, ""
    try:
        if a.cmd == "tick":
            secs, after = _dur(a.secs, "--secs"), _dur(a.after, "--after")
            out = tick(state, a.step, a.kind, a.fault, secs, after, reason=a.reason, now=now)
            write = after > 0 and out["result"] != "paused"
            text = out["result"]
        elif a.cmd == "reset":
            if not a.all and not a.step:
                raise _Usage("reset wants --step <id> or --all")
            steps = None if a.all else _ids_arg(a.step)
            gone = [s for s in (steps or list(state["clocks"])) if reset(state, s)]
            write, out, text = bool(gone), {"reset": gone}, " ".join(gone)
        elif a.cmd == "mark":
            parked = None
            if a.parked_ref:
                parked = {"ref": a.parked_ref, "sha": a.parked_sha, "base": a.parked_base,
                          "files": [f for f in a.parked_files.split(",") if f]}
            elif a.worktree:
                parked = {"worktree": a.worktree}
            e, first = mark(state, a.step, a.kind, a.fault, a.reason, probe=a.probe, scope=a.scope, parked=parked,
                            held_up=_ids_arg(a.held_up), by=a.by, now=now,
                            backoff_max=_dur(a.backoff_max, "--backoff-max"))
            write, out, text = True, {"entry": e, "first": first}, "first" if first else "again"
        elif a.cmd == "clear":
            if not a.all and not a.step:
                raise _Usage("clear wants --step <id> or --all")
            gone = clear(state, None if a.all else _ids_arg(a.step), now=now)
            write, out, text = bool(gone), {"cleared": gone}, " ".join(gone)
        elif a.cmd == "checked":
            e = checked(state, a.step, a.result, backoff_max=_dur(a.backoff_max, "--backoff-max"), now=now)
            write, out = e is not None, {"entry": e}
            text = f"{a.step} next {e['next_check']}" if e else f"{a.step} not blocked"
        elif a.cmd == "due":
            out = {"due": due(state, now)}
            d = out["due"]
            text = f"{d['step']} {d['next_check']} {d['in']}" if d else ""
        elif a.cmd == "check-due":
            got = check_due(state, now, _read(a.tasks) if a.tasks else "")
            out, text = {"due": got}, " ".join(got)
        elif a.cmd == "refresh-held":
            text_ = _read(a.tasks)
            dropped = drop_closed(state, text_, now)
            held = refresh_held(state, text_)
            write, out = bool(held) or bool(dropped), {"held_up": held, "dropped": dropped}
            text = "\n".join(f"{s} {','.join(h) or 'none'}" for s, h in held.items())
        elif a.cmd == "ids":
            out, text = {"blocked": ids(state)}, ",".join(ids(state))
        else:   # list
            out = state
            text = "\n".join([_show_entry(e, now) for e in state["blocked"]]
                             + [f"{s} clock {c.get('kind')} waited={c.get('waited', 0)}s — {c.get('reason', '')}"
                                for s, c in state["clocks"].items()])
    except ValueError as e:
        raise _Usage(str(e))
    if write:
        save(a.state, state)
    common.emit(out, a.json, text)
    return common.OK


def main(argv=None):
    common.utf8_stdio()
    p = _Parser(prog="blocked.py", description="Blocked steps and the block clock (FEATURES §§ 14.2, 14.5).")
    sub = p.add_subparsers(dest="cmd")

    def cmd(name, help_):
        c = sub.add_parser(name, help=help_)
        c.add_argument("--state", default="loopster/.state/blocked.json")
        c.add_argument("--program", default="", help="active program slug; a file of another program is moved aside")
        c.add_argument("--json", action="store_true")
        c.add_argument("--now", type=int, default=None, help=argparse.SUPPRESS)
        return c

    c = cmd("tick", "add a step-scope wait to the step's clock: counting | blocked | paused")
    c.add_argument("--step", required=True)
    c.add_argument("--kind", required=True)
    c.add_argument("--fault", default="", help="same-fault key, e.g. probe:<command>")
    c.add_argument("--secs", required=True)
    c.add_argument("--after", required=True, help="LOOPSTER_BLOCK_AFTER (seconds or 5m); 0 = off")
    c.add_argument("--reason", default="")
    c = cmd("reset", "drop a step's clock")
    c.add_argument("--step", default="")
    c.add_argument("--all", action="store_true")
    c = cmd("mark", "block a step (after parking)")
    c.add_argument("--step", required=True)
    c.add_argument("--kind", required=True)
    c.add_argument("--fault", default="")
    c.add_argument("--reason", required=True)
    c.add_argument("--probe", default="")
    c.add_argument("--scope", default="step")
    c.add_argument("--parked-ref", default="")
    c.add_argument("--parked-sha", default="")
    c.add_argument("--parked-base", default="")
    c.add_argument("--parked-files", default="")
    c.add_argument("--worktree", default="")
    c.add_argument("--held-up", default="")
    c.add_argument("--by", default="runner")
    c.add_argument("--backoff-max", default=str(BACKOFF_MAX), help="ENV_BACKOFF_MAX: the first re-check at most then")
    c = cmd("clear", "unblock steps")
    c.add_argument("--step", default="")
    c.add_argument("--all", action="store_true")
    c = cmd("checked", "record a failed re-check (back-off)")
    c.add_argument("--step", required=True)
    c.add_argument("--result", default="")
    c.add_argument("--backoff-max", default=str(BACKOFF_MAX))
    cmd("due", "the earliest re-check")
    c = cmd("check-due", "blocked steps whose re-check is due")
    c.add_argument("--tasks", default="")
    c = cmd("refresh-held", "held_up of every blocked step from the dependency graph")
    c.add_argument("--tasks", required=True)
    cmd("ids", "blocked step ids, comma-separated")
    cmd("list", "blocked steps and clocks")
    try:
        a = p.parse_args(argv)
        if a.cmd is None:
            raise _Usage("subcommand: tick | reset | mark | clear | checked | due | check-due | refresh-held | ids | list")
        return run(a)
    except _Usage as e:
        sys.stderr.write(f"blocked.py: {e}\n")
        return common.USAGE
    except Exception as e:   # noqa: BLE001 — § 0.2: a crash is exit 4, never a traceback the runner must parse
        sys.stderr.write(f"blocked.py: internal error: {e}\n")
        return common.INTERNAL


if __name__ == "__main__":
    sys.exit(main())
