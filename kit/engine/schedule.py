"""Scheduler of parallel steps (FEATURES § 5.1, § 5.2; S001).

Tag keys: `par` (the step may run beside other steps) and `after:S005,S006` (depends on exactly these steps,
implies `par`). A step with neither is a barrier: it depends on every earlier step, every later step depends on
it, and it runs alone. A `par` step depends on the nearest earlier barrier; an `after:` step on the steps it
names plus that barrier. A step marked serial (loopster/.state/serial/<id>, set after a merge conflict) is a barrier.

`ready` gives the steps that may start now, in file order, at most SLOTS of them. SLOTS = LOOPSTER_PARALLEL minus
running workers, capped by the machine policy's free max_active_workers slots. `auto` sets no limit of its own: how
many fit on this computer is asked step by step, in engine/capacity.py (CAPACITY.md § 4).

A stage gate (`{gate}`, kind `gate`, OWNER-UX § 6.4) is returned like a `par` step so the runner can open it;
the runner never dispatches it. HELD (`--held`, the open `continue` gates) leaves the gate and every step that
depends on it out, as BLOCKED does.

At LOOPSTER_PARALLEL=1 the runner does not call this module: it picks the first unchecked step as 3.x does.
`next_steps(parallel=1)` gives exactly that step, so the in-process path keeps the same guarantee.

    python3 -B loopster/engine/schedule.py ready --tasks loopster/TASKS.md [--running S040,S041] [--blocked S039] [--held S020]
        [--slots N|auto | --parallel N|auto [--policy-max M --policy-busy B]] [--serial-dir DIR] [--json]

Exit codes as every engine module (common.py): 0 ok, 2 usage error, 4 internal error."""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
import deps  # noqa: E402

MAX_PARALLEL = 64                   # LOOPSTER_PARALLEL is `auto` or a whole number 1–64 (CAPACITY.md § 6)
AUTO = "auto"
ID_RE = re.compile(r"^S[0-9a-z]+\Z")
RESOLVED = ("x", "~")               # done or deferred: a dependency that no longer blocks (§ 5.2)


def kind(step, serial=()):
    """barrier | par | after | gate."""
    tag = step.tag or {}
    if tag.get("gate"):
        return "gate"
    if step.id in serial:
        return "barrier"
    if tag.get("after"):
        return "after"
    if tag.get("par"):
        return "par"
    return "barrier"


def dependencies(steps, serial=()):
    """{step id: set of the step ids it waits for}, from deps.py (FEATURES § 14.1): the rules above, plus a
    diagnose step `<id>dx` that inherits `<id>`'s dependencies (and `<id>` waits for it) and old `Dependents:`
    lines. Only earlier steps count: an `after:` id that is unknown or later in the file (lint E6) is ignored, so
    the graph never has a cycle and the first open step is always ready when nothing runs."""
    return deps.direct(steps, serial)


def slots(parallel, running, policy_max=0, policy_busy=0, open_steps=0):
    """Workers that may start now. PARALLEL is clamped to 1–64, or `auto`: as many as OPEN_STEPS, the number of open
    steps (the running ones included). POLICY_MAX 0 = no machine limit, else the free machine slots (POLICY_MAX −
    POLICY_BUSY, where busy counts this runner's own workers too) cap it."""
    most = int(open_steps) if parallel == AUTO else max(1, min(MAX_PARALLEL, int(parallel)))
    n = most - max(0, int(running))
    if policy_max and int(policy_max) > 0:
        n = min(n, int(policy_max) - max(0, int(policy_busy)))
    return max(0, n)


def _open(steps):
    return sum(s.mark == " " for s in steps)


def _steps(text_or_steps):
    return common.parse_tasks(text_or_steps) if isinstance(text_or_steps, str) else list(text_or_steps)


def ready(text_or_steps, running=(), slots=MAX_PARALLEL, serial=(), blocked=(), held=()):
    """The Step objects that may start now, in file order, at most SLOTS: unticked, not running, every dependency
    done or deferred; a barrier only when no step runs. BLOCKED (FEATURES § 14.5): blocked step ids; they and every
    step that depends on one (deps.py dependents) are left out, also by the safety net. HELD: open `continue`
    stage gates, left out the same way."""
    steps = _steps(text_or_steps)
    running = set(running)
    if slots <= 0:
        return []
    out_of_play = set()
    if blocked or held:
        g = deps.Graph(steps, serial)
        known = {s.id for s in steps}
        for b in list(blocked) + list(held):
            if b in known:
                out_of_play.add(b)
                out_of_play |= set(g.dependents(b))
    deps_of = dependencies(steps, serial)
    mark = {s.id: s.mark for s in steps}
    out = []
    for s in steps:
        if s.mark != " " or s.id in running or s.id in out_of_play:
            continue
        if kind(s, serial) == "barrier" and running:
            continue
        if all(mark.get(d) in RESOLVED for d in deps_of[s.id]):
            out.append(s)
            if len(out) >= slots:
                break
    if not out and not running:
        # Safety net: the graph above cannot deadlock, but a runner must never stall on a plan it misreads.
        # It never returns a blocked or held-up step: with only those left the runner waits on blocked (§ 14.4).
        first = next((s for s in steps if s.mark == " " and s.id not in out_of_play), None)
        out = [first] if first else []
    return out


def next_steps(text_or_steps, parallel=1, running=(), policy_max=0, policy_busy=0, serial=()):
    """What a runner dispatches now. PARALLEL <= 1: the first unchecked step, `par`/`after:` ignored (3.x)."""
    steps = _steps(text_or_steps)
    if parallel != AUTO and int(parallel) <= 1:
        if running:
            return []
        first = common.first_open(steps)
        return [first] if first else []
    n = slots(parallel, len(running), policy_max, policy_busy, _open(steps))
    return ready(steps, running=running, slots=n, serial=serial)


def serial_marks(directory):
    """Step ids marked serial: the file names in DIRECTORY (missing = none)."""
    try:
        return {n for n in os.listdir(directory) if ID_RE.match(n)}
    except OSError:
        return set()


# ---------------------------------------------------------------------------------------------- CLI

class _Usage(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _Usage(message)


def _ids(value, what="--running"):
    ids = [x.strip() for x in (value or "").split(",") if x.strip()]
    bad = [x for x in ids if not ID_RE.match(x)]
    if bad:
        raise _Usage(f"{what}: not a step id: " + ", ".join(bad))
    return ids


def _nonneg(value, what):
    if not re.match(r"^[0-9]{1,4}\Z", str(value)):
        raise _Usage(f"{what}: not a whole number: {value!r}")
    return int(value)


def _number_or_auto(value, what):
    return AUTO if value == AUTO else _nonneg(value, what)


def cmd_ready(a):
    try:
        with open(a.tasks, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        raise _Usage(f"cannot read {a.tasks}: {e.strerror or e}")
    running = _ids(a.running)
    blocked = _ids(a.blocked, "--blocked")
    held = _ids(a.held, "--held")
    serial_dir = a.serial_dir or os.path.join(os.path.dirname(os.path.abspath(a.tasks)), ".state", "serial")
    serial = serial_marks(serial_dir)
    steps = common.parse_tasks(text)
    if a.slots is not None and a.slots != AUTO:
        n = _nonneg(a.slots, "--slots")
    elif a.slots == AUTO:
        n = slots(AUTO, len(running), open_steps=_open(steps))
    else:
        n = slots(_number_or_auto(a.parallel, "--parallel"), len(running), _nonneg(a.policy_max, "--policy-max"),
                  _nonneg(a.policy_busy, "--policy-busy"), _open(steps))
    got = ready(steps, running=running, slots=n, serial=serial, blocked=blocked, held=held)
    obj = {"ready": [s.id for s in got], "slots": n, "running": running, "blocked": blocked, "held": held,
           "serial": sorted(serial),
           "steps": [{"id": s.id, "kind": kind(s, serial), "line_no": s.line_no,
                      "rung": (s.tag or {}).get("rung")} for s in got]}
    common.emit(obj, a.json, "\n".join(obj["ready"]))
    return common.OK


def main(argv=None):
    p = _Parser(prog="schedule.py", description="Ready set of parallel steps (FEATURES § 5.2).")
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser("ready", help="the steps that may start now, in file order")
    r.add_argument("--tasks", required=True)
    r.add_argument("--running", default="", help="comma-separated ids of the running steps")
    r.add_argument("--blocked", default="", help="comma-separated ids of the blocked steps (FEATURES § 14.5)")
    r.add_argument("--held", default="", help="comma-separated ids of the open `continue` stage gates (OWNER-UX § 6.4)")
    r.add_argument("--slots", default=None, help="free worker slots, or auto: every ready step (overrides --parallel "
                                                  "and the policy)")
    r.add_argument("--parallel", default="1", help="LOOPSTER_PARALLEL (auto or 1–64)")
    r.add_argument("--policy-max", default="0", help="the policy's max_active_workers (0 = no limit)")
    r.add_argument("--policy-busy", default="0", help="machine slots held now (this runner's workers included)")
    r.add_argument("--serial-dir", default=None, help="default: <tasks dir>/.state/serial")
    r.add_argument("--json", action="store_true")
    try:
        a = p.parse_args(argv)
        if a.cmd != "ready":
            raise _Usage("subcommand: ready")
        return cmd_ready(a)
    except _Usage as e:
        sys.stderr.write(f"schedule.py: {e}\n")
        return common.USAGE
    except Exception as e:   # noqa: BLE001 — § 0.2: a crash is exit 4, never a traceback the runner must parse
        sys.stderr.write(f"schedule.py: internal error: {e}\n")
        return common.INTERNAL


if __name__ == "__main__":
    sys.exit(main())
