"""Step states and the parent roll-up (OWNER-UX § 6l, 4.5 S007), for the coloured step dots and parent triangles.

One state per step, from what the tree and the problems list know about it:

- `done`  finished (steady green), even when it needed several attempts;
- `run`   running on its first attempt (blinking dark cyan);
- `retry` running on its 2nd attempt or later, a retry or an escalation (blinking yellow);
- `halt`  halted (steady magenta): deferred, stuck, blocked or parked, a failed or incomplete attempt with no
          attempt running, or the step the runner is held on (usage-limit wait, environment fault, gate, paused,
          stop flag);
- `todo`  not started (hollow, muted); a step held up by a blocked step stays `todo` with "held: waits for …".

A parent (phase, topic, parent step) takes the roll-up of all its descendants with the owner's precedence
halt > retry > run > done; `done` only when every descendant is finished; anything else is `todo` (muted).
Display only. The page has the same rules in `kit/web/stepstate.js`; both are tested on
`kit/web/tests/stepstate_cases.json`.
"""

KEYS = ("done", "run", "retry", "halt", "todo")
PRECEDENCE = ("halt", "retry", "run")

# problem kinds (engine/problems.py, plus the page's `parked`) that halt a step, with the words of the tooltip
HALT_MARKS = (
    ("stuck", "stuck"), ("blocked", "blocked"), ("parked", "work parked"), ("deferred", "deferred"),
    ("usage_wait", "usage-limit wait"), ("env_fault", "environment fault"), ("connection", "connection lost"),
    ("killed", "killed or crashed"), ("merge_conflict", "merge conflict"), ("diagnosing", "being diagnosed"),
)
WAIT_MARKS = ("waiting", "waiting_blocked")


def _int(v):
    try:
        return int(v) if v is not None and not isinstance(v, bool) else 0
    except (TypeError, ValueError):
        return 0


def step_state(o):
    """{key, text} of one step. `o`: state (done, running, finishing, pending, deferred), attempt (the running
    attempt's number), attempts (the tree row's count), marks (problem kinds), held (why the runner holds at this
    step, or ""), waits_for (ids a held-up step waits for)."""
    o = o if isinstance(o, dict) else {}
    st = o.get("state")
    marks = [m for m in (o.get("marks") or []) if isinstance(m, str)]
    if st == "done":
        return {"key": "done", "text": "finished"}
    halts = [w for k, w in HALT_MARKS if k in marks]
    if st == "deferred" and "deferred" not in marks:
        halts.insert(0, "deferred")
    held = o.get("held") if isinstance(o.get("held"), str) else ""
    if held:
        halts.append(held)
    if halts:
        return {"key": "halt", "text": "halted: " + ", ".join(halts)}
    if st in ("running", "finishing"):
        n = _int(o.get("attempt")) or _int(o.get("attempts"))
        return {"key": "retry" if n >= 2 else "run", "text": "running" + (", attempt %d" % n if n else "")}
    if any(m in marks for m in WAIT_MARKS):
        ids = [x for x in (o.get("waits_for") or []) if isinstance(x, str)]
        return {"key": "todo", "text": "held: waits for " + (", ".join(ids) if ids else "blocked steps")}
    n = _int(o.get("attempts"))
    if st == "pending" and n > 0:
        return {"key": "halt", "text": "halted: attempt %d did not finish" % n}
    return {"key": "todo", "text": "not started"}


def rollup(keys):
    """The roll-up key of a parent from its descendants' keys: halt > retry > run > done (all done) > todo."""
    keys = list(keys or [])
    for k in PRECEDENCE:
        if k in keys:
            return k
    return "done" if keys and all(k == "done" for k in keys) else "todo"


def tree_rollup(steps, parents):
    """{parent id: roll-up key} over every descendant, at any depth. `steps`: {id: key}; `parents`: {id: parent}."""
    desc = {}
    for sid in steps:
        p = parents.get(sid)
        seen = set()
        while p and p not in seen:
            seen.add(p)
            desc.setdefault(p, []).append(steps[sid])
            p = parents.get(p)
    return {p: rollup(ks) for p, ks in desc.items()}
