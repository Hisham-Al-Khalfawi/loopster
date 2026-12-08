"""Dependency graph of one program (FEATURES § 14.1; S003).

"A depends on B" = B must be done before A may start. Only earlier steps in the file can be dependencies, so the
graph never has a cycle. A step without `par`/`after:` is a barrier (it depends on every earlier step and every
later step depends on it); a `par` step depends on the nearest earlier barrier; an `after:S1,S2` step on the named
steps plus that barrier; a step marked serial (loopster/.state/serial/<id>) is a barrier. A runner-inserted `<id>dx`
without its own `par`/`after:` takes `<id>`'s kind and `after:` list, and `<id>` also depends on `<id>dx`
(no `<id>` in the file: the dx step is a barrier). An old `  - Dependents: <ids>|none` line under `<id>` adds the
edge "<named later step> depends on <id>". Unknown or later ids are ignored (plan_lint E6 reports them).
A stage gate (`{gate}`, OWNER-UX § 6.2; kind `gate`) depends on the nearest earlier barrier like a `par` step and
is never a barrier itself; every step its questions affect (`affects:`) also depends on the gate.

For skip-ahead a deferred dependency is undone: a step with a deferred or blocked dependency is never ready.
schedule.py takes its dependency sets from `direct()` and keeps its own parallel rules (deferred = resolved).

    python3 -B loopster/engine/deps.py graph      --tasks <file> [--blocked S1,S2] [--running S3] [--serial-dir DIR] [--json]
    python3 -B loopster/engine/deps.py dependents --tasks <file> --step <id> [--json]
    python3 -B loopster/engine/deps.py ready      --tasks <file> [--blocked S1,S2] [--held S4] [--running S3] [--json]

`--held` (open `continue` stage gates, gates.py held) has the readiness effect of `--blocked`: the gate and every
step that depends on it are not ready. It is a separate flag so blocked.py, the block clock and parking never
see gates.

Exit codes as every engine module (common.py): 0 ok, 2 usage error, 4 internal error."""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
import gates  # noqa: E402

ID_RE = re.compile(r"^S[0-9a-z]+\Z")
IDS_RE = re.compile(r"S[0-9]+[a-z0-9]*")
DEPENDENTS_RE = re.compile(r"^  - Dependents:(.*)$")
TITLE_MAX = 100
TRAILER_RE = re.compile(r"\s(?:Files|Verify):(?:\s|$)")


def _steps(text_or_steps):
    return common.parse_tasks(text_or_steps) if isinstance(text_or_steps, str) else list(text_or_steps or [])


def _own_kind(step, serial):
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


def _dx_base(sid):
    return sid[:-2] if sid.endswith("dx") and len(sid) > 3 else None


def _analyse(steps, serial):
    """(kinds, after lists, full direct sets, reduced direct lists) keyed by step id."""
    serial = set(serial or ())
    by_id = {s.id: s for s in steps}
    pos = {s.id: i for i, s in enumerate(steps)}
    kinds, afters = {}, {}
    for s in steps:
        k, after = _own_kind(s, serial), list((s.tag or {}).get("after") or [])
        base = _dx_base(s.id)
        if base and s.id not in serial and not (s.tag or {}).get("after") and not (s.tag or {}).get("par"):
            b = by_id.get(base)
            if b is None:
                k, after = "barrier", []
            else:
                k = _own_kind(b, serial)
                after = list((b.tag or {}).get("after") or []) if k == "after" else []
        kinds[s.id] = k
        afters[s.id] = [a for a in dict.fromkeys(after) if a in pos and pos[a] < pos[s.id]]
    direct, reduced = {}, {}
    earlier, barrier, since_barrier = [], None, []
    for s in steps:
        k = kinds[s.id]
        if k == "barrier":
            d = set(earlier)
            r = ([barrier] if barrier else []) + since_barrier
            barrier, since_barrier = s.id, []
        else:
            d = {barrier} if barrier else set()
            d |= set(afters[s.id])
            r = d
            since_barrier.append(s.id)
        direct[s.id], reduced[s.id] = d, set(r)
        earlier.append(s.id)
    # `<id>` waits for its earlier `<id>dx`; an old Dependents line adds "named later step depends on <id>";
    # a stage gate's affected later steps depend on the gate.
    for s in steps:
        if kinds[s.id] == "gate":
            for t in gates.affects_of(s):
                if t in pos and pos[t] > pos[s.id] and kinds[t] != "gate":
                    direct[t].add(s.id)
                    reduced[t].add(s.id)
        base = _dx_base(s.id)
        if base in pos and pos[base] > pos[s.id]:
            direct[base].add(s.id)
            reduced[base].add(s.id)
        for line in s.block[1:]:
            m = DEPENDENTS_RE.match(line)
            if not m:
                continue
            for t in IDS_RE.findall(m.group(1)):
                if t in pos and pos[t] > pos[s.id]:
                    direct[t].add(s.id)
                    reduced[t].add(s.id)
    order = lambda ids: sorted(ids, key=pos.__getitem__)  # noqa: E731
    return kinds, afters, direct, {k: order(v) for k, v in reduced.items()}


def direct(text_or_steps, serial=()):
    """{step id: set of the step ids it waits for directly} (full form: a barrier lists every earlier step).
    schedule.py's dependency sets."""
    return _analyse(_steps(text_or_steps), serial)[2]


def title_of(step):
    """The step text without checkbox, id, refs, tag and Files:/Verify: trailers; at most TITLE_MAX characters."""
    rest = step.line.split("**", 2)[2] if step.line.count("**") >= 2 else step.line
    rest = rest.strip()
    while rest.startswith("["):
        end = rest.find("]")
        if end < 0:
            break
        rest = rest[end + 1:].lstrip()
    rest = common.TAG_RE.sub("", rest, count=1)
    rest = " ".join(rest.split())
    # the "Files:" / "Verify:" trailers are not part of the title (S024: as status.py step_name)
    rest = TRAILER_RE.split(rest, maxsplit=1)[0].rstrip(" .") or rest
    return rest if len(rest) <= TITLE_MAX else rest[:TITLE_MAX - 1].rstrip() + "…"


class Graph:
    """The dependency graph of one program. Queries on unknown ids give empty answers (kind: None)."""

    def __init__(self, text_or_steps, serial=()):
        self.program = common.program_slug(text_or_steps) if isinstance(text_or_steps, str) else "program"
        self.steps = _steps(text_or_steps)
        self._pos = {s.id: i for i, s in enumerate(self.steps)}
        self._mark = {s.id: s.mark for s in self.steps}
        self._kind, self._after, self._direct, self._reduced = _analyse(self.steps, serial)
        self._serial = set(serial or ())
        closure = {}
        for s in self.steps:                       # file order: every dependency's closure is already known
            c = set(self._direct[s.id])
            for d in self._direct[s.id]:
                c |= closure[d]
            closure[s.id] = c
        self._closure = closure
        down = {s.id: set() for s in self.steps}
        for sid, c in closure.items():
            for d in c:
                down[d].add(sid)
        self._down = down

    def _order(self, ids):
        return sorted(ids, key=self._pos.__getitem__)

    def kind(self, sid):
        return self._kind.get(sid)

    def after(self, sid):
        return list(self._after.get(sid, []))

    def runs_alone(self, sid):
        return sid in self._pos and (self._kind[sid] == "barrier" or sid in self._serial or _dx_base(sid) is not None)

    def deps(self, sid):
        """Direct dependencies in reduced form (for display), file order."""
        return list(self._reduced.get(sid, []))

    def depends_on(self, sid):
        return self._order(self._closure.get(sid, ()))

    def dependents(self, sid):
        return self._order(self._down.get(sid, ()))

    def _known(self, ids):
        return {i for i in (ids or ()) if i in self._pos}

    def held_by(self, sid, blocked=()):
        """The blocked or deferred steps upstream of SID (non-empty = held up)."""
        blocked = self._known(blocked)
        return self._order(d for d in self._closure.get(sid, ()) if d in blocked or self._mark[d] == "~")

    def _done(self, sid):
        return all(self._mark[d] == "x" for d in self._closure[sid])

    def ready(self, blocked=(), running=(), held=()):
        """Skip-ahead candidates (§ 14.3), file order: open, not blocked, not running, not held up by a blocked
        step, every dependency done ([x]; deferred, blocked or open = not done). HELD (open `continue` stage
        gates, OWNER-UX § 6.4) works as BLOCKED for readiness: the gate and its dependents are left out."""
        held_gates = self._known(held)
        blocked, running = self._known(blocked) | held_gates, self._known(running)
        held = set()
        for b in blocked:
            held |= self._down[b]
        return [s.id for s in self.steps
                if s.mark == " " and s.id not in blocked and s.id not in running and s.id not in held
                and self._done(s.id)]

    def state(self, sid, blocked=(), running=()):
        m = self._mark[sid]
        if m == "x":
            return "done"
        if m == "~":
            return "deferred"
        if sid in running:
            return "running"
        if sid in blocked:
            return "blocked"
        return "ready" if self._done(sid) else "waiting"

    def to_json(self, blocked=(), running=()):
        blocked_l = [i for i in dict.fromkeys(blocked or ()) if i in self._pos]
        running_l = [i for i in dict.fromkeys(running or ()) if i in self._pos]
        b, r = set(blocked_l), set(running_l)
        out, edges = [], []
        for s in self.steps:
            red = self.deps(s.id)
            edges += [[d, s.id] for d in red]
            out.append({"id": s.id, "title": title_of(s), "section": s.section, "line": s.line_no, "mark": s.mark,
                        "kind": self._kind[s.id], "after": self.after(s.id), "runs_alone": self.runs_alone(s.id),
                        "deps": red, "state": self.state(s.id, b, r), "held_by": self.held_by(s.id, b)})
        return {"program": self.program, "steps": out, "edges": edges, "blocked": blocked_l, "running": running_l}


# ---------------------------------------------------------------------------------------------- CLI

class _Usage(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _Usage(message)


def _ids(value, what):
    ids = [x.strip() for x in (value or "").split(",") if x.strip()]
    bad = [x for x in ids if not ID_RE.match(x)]
    if bad:
        raise _Usage(f"{what}: not a step id: " + ", ".join(bad))
    return ids


def _graph(a):
    try:
        with open(a.tasks, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        raise _Usage(f"cannot read {a.tasks}: {e.strerror or e}")
    serial_dir = a.serial_dir or os.path.join(os.path.dirname(os.path.abspath(a.tasks)), ".state", "serial")
    try:
        serial = {n for n in os.listdir(serial_dir) if ID_RE.match(n)}
    except OSError:
        serial = set()
    return Graph(text, serial=serial)


def cmd_graph(a):
    g = _graph(a)
    obj = g.to_json(blocked=_ids(a.blocked, "--blocked"), running=_ids(a.running, "--running"))
    lines = [f"{s['id']}  {s['state']}  {s['kind']}  <- {' '.join(s['deps']) or '-'}"
             + (f"  held by {' '.join(s['held_by'])}" if s["held_by"] else "") for s in obj["steps"]]
    common.emit(obj, a.json, "\n".join(lines))
    return common.OK


def cmd_dependents(a):
    g = _graph(a)
    if g.kind(a.step) is None:
        raise _Usage(f"--step: no step {a.step} in {a.tasks}")
    ids = g.dependents(a.step)
    common.emit({"step": a.step, "dependents": ids}, a.json, "\n".join(ids))
    return common.OK


def cmd_ready(a):
    g = _graph(a)
    blocked, running = _ids(a.blocked, "--blocked"), _ids(a.running, "--running")
    held = _ids(a.held, "--held")
    ids = g.ready(blocked=blocked, running=running, held=held)
    common.emit({"ready": ids, "blocked": blocked, "held": held, "running": running}, a.json, "\n".join(ids))
    return common.OK


# ------------------------------------------------------------------------------ `loopster deps` (§ 14.7)

def _program_tasks(loop_dir, slug):
    """(text, origin) of the program: active (no slug or the active slug), queued, archived; raises _Usage."""
    path = os.path.join(loop_dir, "TASKS.md")
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        text = ""
    if not slug or (text and common.program_slug(text) == slug):
        if not text:
            raise _Usage(f"no active program in {loop_dir}")
        return text, "active"
    for origin, folder, pick in (("queued", "queue", lambda n: n.endswith(f"-{slug}.md") or n == f"{slug}.md"),
                                 ("archived", "archive", lambda n: n.endswith(f"-{slug}") or n == slug)):
        d = os.path.join(loop_dir, folder)
        try:
            names = sorted(n for n in os.listdir(d) if pick(n))
        except OSError:
            names = []
        if names:
            p = os.path.join(d, names[-1])
            p = os.path.join(p, "TASKS.md") if os.path.isdir(p) else p
            with open(p, encoding="utf-8") as f:
                return f.read(), origin
    raise _Usage(f"--program: no program {slug} (active, loopster/queue/ or loopster/archive/)")


def view_model(loop_dir, slug=None, now=None):
    """(graph, display state per id, problem per id, facts) of a program, the live state merged by problems.py."""
    import problems
    text, origin = _program_tasks(loop_dir, slug)
    try:
        serial = {n for n in os.listdir(os.path.join(loop_dir, ".state", "serial")) if ID_RE.match(n)}
    except OSError:
        serial = set()
    g = Graph(text, serial=serial if origin == "active" else ())
    blocked, running, prob, parked, stuck, skip = [], [], {}, set(), set(), False
    if origin == "active":
        data = problems.build(loop_dir, now=now)
        for p in data["problems"]:
            if p["step"] and p["step"] not in prob:
                prob[p["step"]] = p
            if p["kind"] == "blocked":
                blocked.append(p["step"])
                if (p.get("detail") or {}).get("parked"):
                    parked.add(p["step"])
            if p["kind"] in ("stuck", "diagnosing") and p["step"]:
                stuck.add(p["step"])
        running = problems._running(loop_dir)
        cur = problems._kv(os.path.join(loop_dir, ".state", "current")) or {}
        skip = cur.get("skip_ahead") in ("1", "true", "yes")
    states = {}
    for s in g.steps:
        st = "done" if origin == "archived" else g.state(s.id, set(blocked), set(running))
        if st in ("waiting", "ready", "blocked") and s.id in stuck:
            st = "stuck"
        elif st == "blocked" and s.id in parked:
            st = "parked"
        states[s.id] = st
    return g, states, prob, {"origin": origin, "blocked": blocked, "running": running, "skip_ahead": skip}


def _holds_up(g, states, sid):
    return [d for d in g.dependents(sid) if states[d] not in ("done", "deferred")]


def _line_info(g, states, prob, facts, sid):
    st = states[sid]
    if st == "done":
        return ""
    parts = []
    if g.kind(sid) == "barrier":
        parts.append("waits for every step before it")
    elif g.deps(sid):
        parts.append("after " + ", ".join(g.deps(sid)))
    held = g.held_by(sid, facts["blocked"])
    if held and st not in ("blocked", "parked"):
        parts.append("held up by " + ", ".join(held))
    p = prob.get(sid)
    files = (((p or {}).get("detail") or {}).get("parked") or {}).get("files") or []
    if st == "parked":
        parts.append(f"parked {len(files)} files" if files else "parked")
    if st in ("blocked", "parked", "deferred"):
        n = len(_holds_up(g, states, sid))
        if n:
            parts.append(f"holds up {n}")
    out = " · ".join(parts)
    if st == "running" and facts["skip_ahead"]:
        out += " (skip ahead)"
    return out


def _shown_state(g, states, facts, sid):
    st = states[sid]
    if st == "waiting" and g.kind(sid) == "barrier" and not g.held_by(sid, facts["blocked"]):
        return "barrier"
    return st


def view_text(g, states, prob, facts):
    counts = {}
    for s in g.steps:
        k = states[s.id]
        if k == "waiting" and g.held_by(s.id, facts["blocked"]):
            k = "held up"
        counts[k] = counts.get(k, 0) + 1
    order = ["done", "running", "stuck", "parked", "blocked", "held up", "deferred", "ready", "waiting"]
    head = f"{g.program} — {len(g.steps)} steps" + (": " + ", ".join(f"{counts[k]} {k}" for k in order if counts.get(k))
                                                    if counts else "")
    lines, section = [head], None
    for s in g.steps:
        if s.section != section:
            section = s.section
            lines.append(section or "(no section)")
        info, st = _line_info(g, states, prob, facts, s.id), _shown_state(g, states, facts, s.id)
        lines.append(f"  {s.id:<5} {st:<10}  {info}" if info else f"  {s.id:<5} {st}")
    return "\n".join(lines)


def _tree_note(g, states, prob, sid):
    p = prob.get(sid)
    if states[sid] in ("blocked", "parked") and p:
        bits = [p["reason"]] if p.get("reason") else []
        files = ((p.get("detail") or {}).get("parked") or {}).get("files") or []
        if files:
            bits.append(f"parked {len(files)} files")
        return f"  ({'; '.join(bits)})" if bits else ""
    return ""


def view_step_text(g, states, prob, facts, sid, depth):
    lines = [f"{sid}  {states[sid]} — {title_of(g.steps[g._pos[sid]])}", "Depends on"]
    seen = set()

    def down(x, lvl):
        for d in g.deps(x):
            ind = "  " * lvl
            if d in seen:
                lines.append(f"{ind}{d}  {states[d]}  (see above)")
                continue
            seen.add(d)
            if g.kind(d) == "barrier" and g.deps(d):
                lines.append(f"{ind}{d}  {states[d]}{_tree_note(g, states, prob, d)}  (barrier: and every step before it)")
                continue
            lines.append(f"{ind}{d}  {states[d]}{_tree_note(g, states, prob, d)}")
            if lvl < depth:
                down(d, lvl + 1)
    down(sid, 1)
    if len(lines) == 2:
        lines.append("  nothing")
    rev = {}
    for s in g.steps:
        for d in g.deps(s.id):
            rev.setdefault(d, []).append(s.id)
    every = g.dependents(sid)
    lines.append(f"Holds up ({len(every)} in all)")
    shown, seen = set(), set()

    def up(x, lvl):
        for d in rev.get(x, []):
            ind = "  " * lvl
            if d in seen:
                lines.append(f"{ind}{d}  {states[d]}  (see above)")
                continue
            seen.add(d)
            shown.add(d)
            held = g.held_by(d, facts["blocked"])
            lines.append(f"{ind}{d}  {states[d]}" + (f"  held up by {', '.join(held)}" if held and states[d] == "waiting" else ""))
            if lvl < depth:
                up(d, lvl + 1)
    up(sid, 1)
    if not every:
        lines.append("  nothing")
    elif len(shown) < len(every):
        lines.append(f"  … and {len(every) - len(shown)} more (loopster deps --step {sid} --depth 9)")
    return "\n".join(lines)


def view_json(g, states, facts, sid=None):
    obj = g.to_json(blocked=facts["blocked"], running=facts["running"])
    for s in obj["steps"]:
        s["display_state"] = states[s["id"]]
    obj["origin"] = facts["origin"]
    if sid:
        obj["step"] = sid
        obj["depends_on"] = g.depends_on(sid)
        obj["holds_up"] = g.dependents(sid)
    return obj


def cmd_view(a):
    loop_dir = a.loop_dir or os.path.join(a.repo or ".", "loopster")
    if not os.path.isdir(loop_dir):
        sys.stderr.write(f"deps.py: cannot read the Loopster directory {loop_dir}\n")
        return common.INTERNAL
    g, states, prob, facts = view_model(loop_dir, a.program)
    if a.step and g.kind(a.step) is None:
        raise _Usage(f"--step: no step {a.step} in {g.program}")
    if a.depth < 1:
        raise _Usage("--depth: at least 1")
    text = view_step_text(g, states, prob, facts, a.step, a.depth) if a.step else view_text(g, states, prob, facts)
    common.emit(view_json(g, states, facts, a.step), a.json, text)
    return common.OK


def main(argv=None):
    p = _Parser(prog="deps.py", description="Dependency graph of a program (FEATURES § 14.1).")
    sub = p.add_subparsers(dest="cmd")
    for name, helptext in (("graph", "every step with its kind, reduced dependencies and state"),
                           ("dependents", "every step that needs --step, directly or through others"),
                           ("ready", "skip-ahead candidates in file order")):
        r = sub.add_parser(name, help=helptext)
        r.add_argument("--tasks", required=True)
        r.add_argument("--serial-dir", default=None, help="default: <tasks dir>/.state/serial")
        r.add_argument("--json", action="store_true")
        if name == "dependents":
            r.add_argument("--step", required=True)
        else:
            r.add_argument("--blocked", default="", help="comma-separated ids of the blocked steps")
            r.add_argument("--running", default="", help="comma-separated ids of the running steps")
            if name == "ready":
                r.add_argument("--held", default="", help="comma-separated ids of the open `continue` stage gates")
    v = sub.add_parser("view", help="`loopster deps`: the program's steps with their states, or one step's trees")
    v.add_argument("--repo", default=None)
    v.add_argument("--loop-dir", default=None)
    v.add_argument("--step", default=None)
    v.add_argument("--program", default=None, help="a queued or archived program's slug (default: the active one)")
    v.add_argument("--depth", type=int, default=2)
    v.add_argument("--json", action="store_true")
    try:
        a = p.parse_args(argv)
        if a.cmd not in ("graph", "dependents", "ready", "view"):
            raise _Usage("subcommand: graph | dependents | ready | view")
        if a.cmd == "view" and a.repo and a.loop_dir:
            raise _Usage("--repo and --loop-dir exclude each other")
        return {"graph": cmd_graph, "dependents": cmd_dependents, "ready": cmd_ready, "view": cmd_view}[a.cmd](a)
    except _Usage as e:
        sys.stderr.write(f"deps.py: {e}\n")
        return common.USAGE
    except Exception as e:   # noqa: BLE001 — § 0.2: a crash is exit 4, never a traceback the runner must parse
        sys.stderr.write(f"deps.py: internal error: {e}\n")
        return common.INTERNAL


if __name__ == "__main__":
    sys.exit(main())
