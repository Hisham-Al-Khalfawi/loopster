"""Scheduler of parallel steps (FEATURES § 5.1, § 5.2; S001).

Tag keys: `par` (the step may run beside other steps) and `after:S005,S006` (depends on exactly these steps,
implies `par`). A step with neither is a barrier: it depends on every earlier step, every later step depends on
it, and it runs alone. A `par` step depends on the nearest earlier barrier; an `after:` step on the steps it
names plus that barrier. A step marked serial (loop/.state/serial/<id>, set after a merge conflict) is a barrier.

`ready` gives the steps that may start now, in file order, at most SLOTS of them. SLOTS = LOOP_PARALLEL minus
running workers, capped by the machine policy's free max_active_workers slots.

At LOOP_PARALLEL=1 the runner does not call this module: it picks the first unchecked step as 3.x does.
`next_steps(parallel=1)` gives exactly that step, so the in-process path keeps the same guarantee.

    python3 -B loop/engine/schedule.py ready --tasks loop/TASKS.md [--running S040,S041]
        [--slots N | --parallel N [--policy-max M --policy-busy B]] [--serial-dir DIR] [--json]

Exit codes as every engine module (common.py): 0 ok, 2 usage error, 4 internal error."""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

MAX_PARALLEL = 8                    # LOOP_PARALLEL is an int 1–8 (FEATURES § 5.8)
ID_RE = re.compile(r"^S[0-9a-z]+\Z")
RESOLVED = ("x", "~")               # done or deferred: a dependency that no longer blocks (§ 5.2)


def kind(step, serial=()):
    """barrier | par | after."""
    tag = step.tag or {}
    if step.id in serial:
        return "barrier"
    if tag.get("after"):
        return "after"
    if tag.get("par"):
        return "par"
    return "barrier"


def dependencies(steps, serial=()):
    """{step id: set of the step ids it waits for}. Only earlier steps count: an `after:` id that is unknown or
    later in the file (lint E6) is ignored, so the graph never has a cycle and the first open step is always
    ready when nothing runs."""
    serial = set(serial)
    deps, earlier, barrier = {}, [], None
    for s in steps:
        k = kind(s, serial)
        if k == "barrier":
            d = set(earlier)
            barrier = s.id
        else:
            d = {barrier} if barrier else set()
            if k == "after":
                seen = set(earlier)
                d |= {a for a in s.tag["after"] if a in seen}
        deps[s.id] = d
        earlier.append(s.id)
    return deps


def slots(parallel, running, policy_max=0, policy_busy=0):
    """Workers that may start now. PARALLEL is clamped to 1–8; POLICY_MAX 0 = no machine limit, else the free
    machine slots (POLICY_MAX − POLICY_BUSY, where busy counts this runner's own workers too) cap it."""
    n = max(1, min(MAX_PARALLEL, int(parallel))) - max(0, int(running))
    if policy_max and int(policy_max) > 0:
        n = min(n, int(policy_max) - max(0, int(policy_busy)))
    return max(0, n)


def _steps(text_or_steps):
    return common.parse_tasks(text_or_steps) if isinstance(text_or_steps, str) else list(text_or_steps)


def ready(text_or_steps, running=(), slots=MAX_PARALLEL, serial=()):
    """The Step objects that may start now, in file order, at most SLOTS: unticked, not running, every dependency
    done or deferred; a barrier only when no step runs."""
    steps = _steps(text_or_steps)
    running = set(running)
    if slots <= 0:
        return []
    deps = dependencies(steps, serial)
    mark = {s.id: s.mark for s in steps}
    out = []
    for s in steps:
        if s.mark != " " or s.id in running:
            continue
        if kind(s, serial) == "barrier" and running:
            continue
        if all(mark.get(d) in RESOLVED for d in deps[s.id]):
            out.append(s)
            if len(out) >= slots:
                break
    if not out and not running:
        # Safety net: the graph above cannot deadlock, but a runner must never stall on a plan it misreads.
        first = common.first_open(steps)
        out = [first] if first else []
    return out


def next_steps(text_or_steps, parallel=1, running=(), policy_max=0, policy_busy=0, serial=()):
    """What a runner dispatches now. PARALLEL <= 1: the first unchecked step, `par`/`after:` ignored (3.x)."""
    steps = _steps(text_or_steps)
    if int(parallel) <= 1:
        if running:
            return []
        first = common.first_open(steps)
        return [first] if first else []
    n = slots(parallel, len(running), policy_max, policy_busy)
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


def _ids(value):
    ids = [x.strip() for x in (value or "").split(",") if x.strip()]
    bad = [x for x in ids if not ID_RE.match(x)]
    if bad:
        raise _Usage("--running: not a step id: " + ", ".join(bad))
    return ids


def _nonneg(value, what):
    if not re.match(r"^[0-9]{1,4}\Z", str(value)):
        raise _Usage(f"{what}: not a whole number: {value!r}")
    return int(value)


def cmd_ready(a):
    try:
        with open(a.tasks, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        raise _Usage(f"cannot read {a.tasks}: {e.strerror or e}")
    running = _ids(a.running)
    serial_dir = a.serial_dir or os.path.join(os.path.dirname(os.path.abspath(a.tasks)), ".state", "serial")
    serial = serial_marks(serial_dir)
    if a.slots is not None:
        n = _nonneg(a.slots, "--slots")
    else:
        n = slots(_nonneg(a.parallel, "--parallel"), len(running), _nonneg(a.policy_max, "--policy-max"),
                  _nonneg(a.policy_busy, "--policy-busy"))
    steps = common.parse_tasks(text)
    got = ready(steps, running=running, slots=n, serial=serial)
    obj = {"ready": [s.id for s in got], "slots": n, "running": running, "serial": sorted(serial),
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
    r.add_argument("--slots", default=None, help="free worker slots (overrides --parallel and the policy)")
    r.add_argument("--parallel", default="1", help="LOOP_PARALLEL (1–8)")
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
