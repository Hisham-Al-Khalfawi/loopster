"""Work time (OWNER-UX § 6i): one definition for every counter that shows time spent on steps.

- An atomic step's time = the sum of all its attempts (retries and failed attempts included, `status.work_secs`)
  + the running attempt's elapsed time (now - its start). Whole seconds per step, so every sum is exact.
- A parent step (§ 6h) = its own time + the times of all its sub-steps.
- A topic = the steps shown in it at the top level (a sub-step listed in another topic counts under its parent,
  as the tree shows it); a phase (program) = its topics; the build = its phases.
- Usage-limit, environment and gate waits are not work time and are never added.
- With parallel steps the sum is work time and can exceed the clock: `wall` is the wall-clock span (the union of
  the attempts' intervals), shown as a second, labelled figure.

The page has the same rule in `kit/web/worktime.js`; both are tested on `kit/web/tests/worktime_cases.json`.
"""
try:
    from . import nesting
except ImportError:   # loaded as a top-level module (tests put kit/engine on sys.path)
    import nesting


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0


def step_secs(finished, run_started=None, now=None):
    """Whole seconds of one step: its finished attempts plus the running attempt so far."""
    s = int(round(_num(finished)))
    if run_started and now is not None:
        s += max(0, int(now) - int(run_started))
    return s


def program(steps, now=None):
    """steps: [{id, topic (index), secs, run_started, ...}] of one program in file order.
    → {"steps": {id: own + sub-steps}, "topics": [secs per topic index], "program": secs}."""
    ids = [s["id"] for s in steps]
    par = nesting.parents(ids)
    kids = nesting.children(par)
    own = {s["id"]: step_secs(s.get("secs"), s.get("run_started"), now) for s in steps}
    topic = {}
    for s in steps:
        topic.setdefault(s["id"], s.get("topic") or 0)
    total = {}

    def tot(sid, seen=()):
        if sid not in total:
            total[sid] = own.get(sid, 0) + sum(tot(k, seen + (sid,)) for k in kids.get(sid, []) if k not in seen)
        return total[sid]

    for sid in own:
        tot(sid)
    n = max([t for t in topic.values()] + [-1]) + 1
    topics = [0] * n
    for sid in own:
        if not par.get(sid):
            topics[topic[sid]] += total[sid]
    return {"steps": total, "topics": topics, "program": sum(topics)}


def build(program_secs):
    """The build: the sum of its phases."""
    return sum(int(x or 0) for x in program_secs)


def wall(spans, now=None):
    """Wall-clock seconds covered by the intervals [start, end or None (running → now)]: their union."""
    iv = []
    for sp in spans or []:
        if not sp or not sp[0]:
            continue
        a = int(sp[0])
        b = sp[1] if len(sp) > 1 and sp[1] else now
        if b is None:
            continue
        b = int(b)
        if b > a:
            iv.append((a, b))
    iv.sort()
    out, cur_a, cur_b = 0, None, None
    for a, b in iv:
        if cur_b is None or a > cur_b:
            if cur_b is not None:
                out += cur_b - cur_a
            cur_a, cur_b = a, b
        else:
            cur_b = max(cur_b, b)
    if cur_b is not None:
        out += cur_b - cur_a
    return out


def live_totals(tree, now=None):
    """status.py's `tree` ({"ids": [file order], "secs": {id: finished secs}, "running": {id: attempt start}})
    → {id: own + sub-steps, the running attempts counted up to `now`}: the terminal views' live counters."""
    tree = tree or {}
    secs, run = tree.get("secs") or {}, tree.get("running") or {}
    return program([{"id": i, "secs": secs.get(i), "run_started": run.get(i)} for i in tree.get("ids") or []],
                   now)["steps"]
