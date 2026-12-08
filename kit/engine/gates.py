"""Stage gates (OWNER-UX § 6, 4.7 S001): the questions of a stage asked when Loopster reaches it.

A gate is an ordinary step line with the tag `{gate}`; its questions are indented lines under it:

    - [ ] **S020** {gate} Stage gate for T3 — Storage.
      - Q1: Which database? | options: SQLite (recommended) / PostgreSQL / Keep files | affects: S021, S022

A gate never starts a worker session. The runner reaches it (`reach`), holds or keeps going by the strategy
(`wait`, `wait-then-default`, `continue`), and applies the answers (`apply`): one note per question under every
affected step (`  - Note from owner (gate S020): Which database? = SQLite`), the gate ticked, a PROGRESS entry and,
for recommended answers taken at the timeout, one owner-queue line per question. The caller commits the paths
`apply` prints.

Header overrides (lines above the first `## ` that holds a step, as `Brief:`): `Questions: gates|upfront`,
`Gate strategy: wait-then-default|wait|continue`, `Gate timeout: 6h`. They win over the settings the runner passes
(LOOPSTER_GATE_STRATEGY, LOOPSTER_GATE_TIMEOUT).

State: <state dir>/gates/<step id>.json (atomic replace). status `pending` (answers before the gate opened),
`open`, `answered`, `defaulted`; `applied` = the notes are written. A file of another program, or one that does
not parse, is moved aside as `<id>.json.bad-<epoch>` by the commands that write (reach, answer, apply); the read
commands treat it as missing.

    python3 -B loopster/engine/gates.py parse    [--tasks F] [--json]
    python3 -B loopster/engine/gates.py reach    [--tasks F] --step S020 --strategy S --timeout 12h [--queue Q]
    python3 -B loopster/engine/gates.py held     [--tasks F] [--steps]      open `continue` gates (or the steps they hold)
    python3 -B loopster/engine/gates.py due      [--tasks F]                open gates whose default_at has passed
    python3 -B loopster/engine/gates.py idle     [--tasks F]                `continue` gates: nothing else runs, start the clock
    python3 -B loopster/engine/gates.py answered [--tasks F]                gates whose answers wait to be applied
    python3 -B loopster/engine/gates.py answer   [--tasks F] --step S020 Q1=<n|text> … [--other Q1] [--by WHO]
                                             [--source web|cli|chat] [--amend] [--running S021,…]
    python3 -B loopster/engine/gates.py apply    [--tasks F] --step S020 [--default] [--queue Q] [--progress P] [--metrics M]
    python3 -B loopster/engine/gates.py check    [--tasks F] [--mode serial|parallel] [--strategy S] [--timeout T] [--queue Q]
                                             [--blocked S1,…] [--running S2,…]   the runners' check point (§ 6.4):
                                             tab-separated apply/open/idle/held/wait lines
    python3 -B loopster/engine/gates.py list|show <id>
Every command takes --state-dir (default <tasks dir>/.state), --now <epoch> (tests) and --json.
Exit codes as every engine module (common.py): 0 ok, 2 usage error or refused, 4 internal error."""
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
STRATEGIES = ("wait-then-default", "wait", "continue")
QUESTION_MODES = ("upfront", "gates")
SOURCES = ("web", "cli", "chat")
DEFAULT_STRATEGY = "wait-then-default"
DEFAULT_TIMEOUT = 12 * 3600
TIMEOUT_MIN, TIMEOUT_MAX = 60, 30 * 86400
OPTIONS_MIN, OPTIONS_MAX = 2, 6
OTHER_MAX = 300
ID_RE = re.compile(r"^S[0-9a-z]+\Z")
QID_RE = re.compile(r"^[ \t]+- (Q[0-9]+)\s*:")
QUESTION_RE = re.compile(r"^[ \t]+- (Q[0-9]+)\s*:\s*(.*?)\s*\|\s*options:\s*(.*?)\s*(?:\|\s*affects:\s*(.*?)\s*)?$")
AFFECTS_RE = re.compile(r"\|\s*affects:\s*(.*)$")
STEP_IDS_RE = re.compile(r"S[0-9a-z]+")
RECOMMENDED_RE = re.compile(r"\s*\((?:recommended)\)\s*$", re.I)
DURATION_RE = re.compile(r"^([0-9]{1,7})([smhd]?)\Z")
UNIT = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}
HEADER_RES = {
    "questions": re.compile(r"^Questions:\s*(\S+)\s*$"),
    "strategy": re.compile(r"^Gate strategy:\s*(\S+)\s*$"),
    "timeout": re.compile(r"^Gate timeout:\s*(\S+)\s*$"),
}
OWNER_QUEUE_HEADER = ("# Owner queue\n"
                      "Items Loopster could not settle. Loopster only appends; delete or edit lines once handled.\n")


class GateError(ValueError):
    """A gate, answer or apply the engine refuses; the message is shown to the owner."""


def _now(now):
    return int(now if now is not None else time.time())


def duration(value):
    """Seconds of `12h`, `30m`, `1d`, `3600` (a bare number is seconds); 1 min–30 days, else ValueError."""
    m = DURATION_RE.match(str(value).strip())
    if not m:
        raise ValueError(f"not a duration (e.g. 12h, 30m, 1d): {value!r}")
    secs = int(m.group(1)) * UNIT[m.group(2)]
    if not TIMEOUT_MIN <= secs <= TIMEOUT_MAX:
        raise ValueError(f"gate timeout {value!r} outside 1m–30d")
    return secs


def fmt_duration(secs):
    secs, out = int(secs), ""
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60), ("s", 1)):
        if secs >= n:
            out += f"{secs // n}{unit}"
            secs %= n
    return out or "0s"


def fmt_time(epoch):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(epoch))


def one_line(text):
    return " ".join(str(text or "").split())


# ---------------------------------------------------------------------------------------------- parsing

def is_gate(step):
    return bool((step.tag or {}).get("gate"))


def affects_of(step):
    """The step ids the question lines of gate STEP name after `affects:` (lenient: for the dependency graph)."""
    out = []
    for line in step.block[1:]:
        if QID_RE.match(line):
            m = AFFECTS_RE.search(line)
            if m:
                out += [t for t in STEP_IDS_RE.findall(m.group(1)) if t not in out]
    return out


def _question(line):
    """(question dict, error message or None) of a question line."""
    m = QUESTION_RE.match(line)
    qid = QID_RE.match(line).group(1)
    if not m or not m.group(2):
        return None, f"question line {qid} does not parse (`- {qid}: <question> | options: A (recommended) / B "\
                     f"| affects: S…`)"
    opts = [o.strip() for o in m.group(3).split(" / ")]
    rec = [i for i, o in enumerate(opts) if RECOMMENDED_RE.search(o)]
    opts = [RECOMMENDED_RE.sub("", o).strip() for o in opts]
    q = {"id": qid, "text": m.group(2), "options": opts, "recommended": rec[0] if len(rec) == 1 else None,
         "affects": [t for t in dict.fromkeys(STEP_IDS_RE.findall(m.group(4) or ""))]}
    if not OPTIONS_MIN <= len(opts) <= OPTIONS_MAX:
        return q, f"{qid}: {len(opts)} options (2–6 options, separated by ' / ')"
    if any(not o for o in opts):
        return q, f"{qid}: an empty option"
    if len(rec) != 1:
        return q, f"{qid}: not exactly one recommended option (mark one with ' (recommended)')"
    return q, None


def parse(text_or_steps):
    """Every gate of a program in file order: {step, mark, line, section, title, questions, errors}; errors are
    (line number, message) pairs (plan_lint E8)."""
    steps = common.parse_tasks(text_or_steps) if isinstance(text_or_steps, str) else list(text_or_steps)
    out = []
    for s in steps:
        if not is_gate(s):
            continue
        qs, errs, seen = [], [], set()
        for k, line in enumerate(s.block[1:], 1):
            if not QID_RE.match(line):
                continue
            q, err = _question(line)
            if err:
                errs.append((s.line_no + k, err))
            if q is None:
                continue
            if q["id"] in seen:
                errs.append((s.line_no + k, f"duplicate question id {q['id']}"))
                continue
            seen.add(q["id"])
            qs.append(q)
        if not qs and not errs:
            errs.append((s.line_no, "no question line (`  - Q1: <question> | options: … | affects: …`)"))
        title = common.TAG_RE.sub("", common.STEP_LINE_RE.sub("", s.line, count=1), count=1)
        out.append({"step": s.id, "mark": s.mark, "line": s.line_no, "section": s.section,
                    "title": " ".join(title.split()), "questions": qs, "errors": errs})
    return out


def find(text, step):
    return next((g for g in parse(text) if g["step"] == step), None)


def _header_lines(text):
    lines = common._lines(text)
    first_step = next((i for i, x in enumerate(lines) if common.STEP_LINE_RE.match(x)), len(lines))
    heads = [i for i, x in enumerate(lines[:first_step]) if common.SECTION_RE.match(x)]
    return lines[:heads[-1] if heads else first_step]


def header(text):
    """The program's own gate lines: {questions: upfront|gates|None, strategy: …|None, timeout: secs|None}.
    A value the engine does not know is ignored (None)."""
    out = {"questions": None, "strategy": None, "timeout": None}
    for line in _header_lines(text):
        for key, rx in HEADER_RES.items():
            m = rx.match(line.strip())
            if not m or out[key] is not None:
                continue
            v = m.group(1).strip().lower()
            if key == "questions" and v in QUESTION_MODES:
                out[key] = v
            elif key == "strategy" and v in STRATEGIES:
                out[key] = v
            elif key == "timeout":
                try:
                    out[key] = duration(v)
                except ValueError:
                    pass
    return out


def effective(text, strategy=None, timeout=None):
    """(strategy, timeout seconds) for this program: header > the value passed (platform override, machine config)
    > default."""
    h = header(text)
    s = h["strategy"] or (strategy if strategy in STRATEGIES else None) or DEFAULT_STRATEGY
    return s, h["timeout"] or (int(timeout) if timeout else 0) or DEFAULT_TIMEOUT


# ---------------------------------------------------------------------------------------------- state file

def state_path(state_dir, step):
    return os.path.join(state_dir, "gates", f"{step}.json")


def _valid(data, step):
    return (isinstance(data, dict) and data.get("step") == step and isinstance(data.get("answers"), dict)
            and isinstance(data.get("questions"), list) and data.get("status") in ("pending", "open", "answered",
                                                                                     "defaulted"))


def load(state_dir, step, program="", now=None, readonly=False):
    """(state or None, log line). A missing file is None. A broken file, or one of another program when PROGRAM is
    given, is moved aside (not with READONLY) and gives None."""
    path = state_path(state_dir, step)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None, ""
    except (OSError, ValueError):
        data, why = None, "cannot be read"
    else:
        why = None if _valid(data, step) else "is not a gate state"
        if why is None and program and data.get("program") != program:
            why = f"belongs to program {data.get('program')}, not {program}"
    if why is None:
        data.setdefault("applied", False)
        data.setdefault("amend", [])
        return data, ""
    if readonly:
        return None, ""
    dest = f"{path}.bad-{_now(now)}"
    try:
        os.replace(path, dest)
    except OSError as e:
        return None, f"gate state: {path} {why}; could not move it aside: {one_line(e)}"
    return None, f"gate state: {path} {why}; moved aside as {dest}"


def save(state_dir, state):
    path = state_path(state_dir, state["step"])
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".gate.", suffix=".tmp", dir=d)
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


def _new_state(program, gate):
    return {"version": VERSION, "program": program, "step": gate["step"], "status": "pending", "opened": None,
            "strategy": None, "timeout": None, "default_at": None, "questions": gate["questions"], "answers": {},
            "closed": None, "closed_how": None, "applied": False, "amend": []}


def _complete(state):
    return all(q["id"] in state["answers"] for q in state["questions"])


def _gate_or_fail(text, step):
    if not ID_RE.match(step or ""):
        raise GateError(f"not a step id: {step!r}")
    g = find(text, step)
    if g is None:
        raise GateError(f"{step} is not a stage gate in this program")
    if g["errors"]:
        raise GateError(f"gate {step}: " + "; ".join(m for _, m in g["errors"]))
    return g


# ---------------------------------------------------------------------------------------------- owner queue

def _write_text(path, text):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".gate.", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def append_queue(path, line):
    """Append LINE to the owner-queue file unless the same line is already there (exact-text dedup). True = added."""
    try:
        with open(path, encoding="utf-8") as f:
            cur = f.read()
    except FileNotFoundError:
        cur = OWNER_QUEUE_HEADER
    if line in cur.splitlines():
        return False
    if cur and not cur.endswith("\n"):
        cur += "\n"
    _write_text(path, cur + line + "\n")
    return True


def _date(now):
    return time.strftime("%Y-%m-%d", time.localtime(now))


def open_queue_line(text, state, now):
    g, sid, prog = find(text, state["step"]), state["step"], state["program"]
    if state["strategy"] == "continue":
        meanwhile = "steps that do not need the answers run; held: " + (", ".join(held_steps(text, [sid])) or "none")
    elif state["strategy"] == "wait-then-default" and state["default_at"]:
        meanwhile = f"Loopster waits; recommended answers at {fmt_time(state['default_at'])}"
    else:
        meanwhile = "Loopster waits for your answers"
    topic = (g or {}).get("section") or "no topic"
    n = len(state["questions"])
    return (f"- {_date(now)} · stage gate {sid} ({topic}): {n} question{'s' if n != 1 else ''} · {prog} {sid} · owner: "
            f"answer in the web Questions panel, with `loopster gate answer {sid} Q1=<n> …`, or say \"loopster questions\" "
            f"in Claude Code · meanwhile: {meanwhile}")


def default_queue_line(state, q, first_affected, now):
    sid = state["step"]
    return (f"- {_date(now)} · {q['text']} = {q['options'][q['recommended']]} (default after "
            f"{fmt_duration(state['timeout'] or DEFAULT_TIMEOUT)}) · {state['program']} {sid} · owner: confirm, or "
            f"change it with `loopster gate answer {sid} --amend {q['id']}=…` before {first_affected or 'the next step'} "
            f"starts · meanwhile: built with the recommended answer")


# ---------------------------------------------------------------------------------------------- runner side

def held_steps(text, gate_ids):
    """The open steps that depend on the gates GATE_IDS (what `continue` holds back), file order."""
    import deps
    g = deps.Graph(text)
    marks = {s.id: s.mark for s in g.steps}
    out = set()
    for gid in gate_ids:
        out |= {d for d in g.dependents(gid) if marks.get(d) == " "}
    return [s.id for s in g.steps if s.id in out]


def _states(text, state_dir, open_only=True):
    prog = common.program_slug(text)
    for g in parse(text):
        if open_only and g["mark"] != " ":
            continue
        st, _ = load(state_dir, g["step"], prog, readonly=True)
        yield g, st


def reach(text, step, strategy, timeout, state_dir, now=None, queue=None):
    """Open gate STEP (the runner reached it). ('open' | 'already' | 'answered', state). Pending answers that cover
    every question close it at once ('answered', no owner-queue line)."""
    now = _now(now)
    g = _gate_or_fail(text, step)
    if g["mark"] != " ":
        raise GateError(f"gate {step} is already done")
    prog = common.program_slug(text)
    strategy, timeout = effective(text, strategy, timeout)
    st, _log = load(state_dir, step, prog, now=now)
    if st is not None and st["status"] != "pending":
        return ("answered" if st["status"] in ("answered", "defaulted") and not st["applied"] else "already"), st
    old = (st or {}).get("answers") or {}
    st = _new_state(prog, g)
    qids = {q["id"] for q in g["questions"]}
    st["answers"] = {k: v for k, v in old.items() if k in qids}
    st.update(opened=now, strategy=strategy, timeout=timeout)
    if _complete(st):
        st.update(status="answered", closed=now, closed_how="answered")
        save(state_dir, st)
        return "answered", st
    st["status"] = "open"
    st["default_at"] = now + timeout if strategy == "wait-then-default" else None
    save(state_dir, st)
    if queue:
        append_queue(queue, open_queue_line(text, st, now))
    return "open", st


def held(text, state_dir):
    """Open `continue` gates whose answers are not applied yet: the runner passes them as --held."""
    return [g["step"] for g, st in _states(text, state_dir)
            if st and st["strategy"] == "continue" and st["status"] != "pending" and not st["applied"]]


def due(text, state_dir, now=None):
    """Open gates whose default_at has passed: the runner applies the recommended answers."""
    now = _now(now)
    return [g["step"] for g, st in _states(text, state_dir)
            if st and st["status"] == "open" and st.get("default_at") and st["default_at"] <= now]


def idle(text, state_dir, now=None):
    """Nothing else can run: every open `continue` gate without a default time turns into wait-then-default from
    NOW. [(step, default_at)] of the gates changed (a default_at once set is kept)."""
    now = _now(now)
    prog, out = common.program_slug(text), []
    for g, st in _states(text, state_dir):
        if st and st["status"] == "open" and st["strategy"] == "continue" and not st.get("default_at"):
            st, _ = load(state_dir, g["step"], prog, now=now)
            st["default_at"] = now + (st["timeout"] or DEFAULT_TIMEOUT)
            save(state_dir, st)
            out.append((g["step"], st["default_at"]))
    return out


def answered(text, state_dir):
    """Gates whose answers are complete (or amended) and wait for `apply`."""
    return [g["step"] for g, st in _states(text, state_dir, open_only=False)
            if st and ((st["status"] in ("answered", "defaulted") and not st["applied"]) or st["amend"])]


def _answer_text(st, default=False):
    """'Q1=SQLite; Q2=Yes' for the runner's log line; DEFAULT: the recommended answer where none was given."""
    out = []
    for q in st["questions"]:
        a = (st.get("answers") or {}).get(q["id"])
        if a is None and default:
            a = {"value": q["options"][q["recommended"]]}
        if a is not None:
            out.append(f"{q['id']}={one_line(a['value'])}")
    return "; ".join(out)


def check(tasks_path, state_dir, strategy=None, timeout=None, mode="serial", blocked=(), running=(), now=None,
          queue=None):
    """One runner check point (OWNER-UX § 6.4, both runners): what the runner must do about stage gates now, as
    action tuples in this order:
      ("apply", id, "answered"|"default"|"amended", answers text, by)  apply it first, then check again (nothing
                                                                      else is returned with an apply); BY is the
                                                                      answer sources, for a default the timeout
      ("open", id, n questions, default_at|0, strategy, affects)      a gate the runner reached now (owner-queue
                                                                      line written; the runner logs, notifies, commits)
      ("idle", id, default_at)                                        a `continue` gate: nothing else can run
      ("held", gate ids, held step ids, next step|"")                 open `continue` gates and the steps they hold
      ("wait", id, until|0)                                           no attempt starts: wait for answers
    MODE serial (LOOPSTER_PARALLEL=1, the serial path): the gate is reached when it is the step that would run next
    (the first open step; with blocked or held steps the first ready one). MODE parallel: every ready gate is
    reached. BLOCKED: the ids of blocked steps; RUNNING: steps workers run now (parallel). No gate step in the
    program: [] at once."""
    import deps
    now = _now(now)
    with open(tasks_path, encoding="utf-8") as f:
        text = f.read()
    if not parse(text):
        return []
    prog = common.program_slug(text)
    todo = answered(text, state_dir)
    acts = []
    for sid in todo + [s for s in due(text, state_dir, now=now) if s not in todo]:
        st, _ = load(state_dir, sid, prog, readonly=True)
        g = find(text, sid)
        how = ("amended" if g and g["mark"] == "x" else "answered") if sid in todo else "default"
        given = sorted({a.get("source") or "cli" for a in (st.get("answers") or {}).values()
                        if a.get("source") != "default"})
        by = fmt_duration(st["timeout"] or DEFAULT_TIMEOUT) if how == "default" else (",".join(given) or "cli")
        acts.append(("apply", sid, how, _answer_text(st, default=how == "default"), by))
    if acts:
        return acts
    running = list(running or ())
    for _ in range(64):   # a `continue` gate opened now can make a later gate the next step: reach again
        hold = held(text, state_dir)
        graph = deps.Graph(text)
        ready = graph.ready(blocked=blocked, running=running, held=hold)
        if mode == "parallel":
            cands = [s for s in ready if graph.kind(s) == "gate"]
        else:
            first = next((s.id for s in graph.steps if s.mark == " "), None)
            nxt = ready[0] if (blocked or hold) and ready else (None if blocked or hold else first)
            cands = [nxt] if nxt and graph.kind(nxt) == "gate" else []
        opened = False
        for sid in cands:
            how, st = reach(text, sid, strategy, timeout, state_dir, now=now, queue=queue)
            if how == "answered":
                return acts + [("apply", sid, "answered", _answer_text(st), ",".join(sorted(
                    {a.get("source") or "cli" for a in st["answers"].values()})) or "cli")]
            if how == "open":
                aff = []
                for q in st["questions"]:
                    aff += [t for t in q["affects"] if t not in aff]
                acts.append(("open", sid, str(len(st["questions"])), str(st["default_at"] or 0), st["strategy"],
                             ",".join(aff)))
                opened = opened or st["strategy"] == "continue"
        if not opened:
            break
    waits = [(g["step"], st) for g, st in _states(text, state_dir)
             if st and st["status"] == "open" and not st["applied"] and st["strategy"] != "continue"]
    hold = held(text, state_dir)
    if waits:
        sid, st = waits[0]
        return acts + [("wait", sid, str(st.get("default_at") or 0))]
    if not hold:
        return acts
    graph = deps.Graph(text)
    nxt = [s for s in graph.ready(blocked=blocked, running=running, held=hold) if graph.kind(s) != "gate"]
    acts.append(("held", ",".join(hold), ",".join(held_steps(text, hold)), nxt[0] if nxt else ""))
    if nxt or running:
        return acts
    for sid, at in idle(text, state_dir, now=now):
        acts.append(("idle", sid, str(at)))
    ats = [(st.get("default_at") or 0, g["step"]) for g, st in _states(text, state_dir)
           if st and g["step"] in hold]
    at, sid = min(ats) if ats else (0, hold[0])
    return acts + [("wait", sid, str(at))]


def _value(q, raw, other):
    raw = str(raw)
    if other:
        if "\n" in raw or "\r" in raw:
            raise GateError(f"{q['id']}: an other answer is one line")
        v = one_line(raw)
        if not v or len(v) > OTHER_MAX:
            raise GateError(f"{q['id']}: an other answer has 1–{OTHER_MAX} characters")
        return v
    v = raw.strip()
    if re.match(r"^[0-9]+\Z", v):
        n = int(v)
        if not 1 <= n <= len(q["options"]):
            raise GateError(f"{q['id']}: option {n} does not exist (1–{len(q['options'])})")
        return q["options"][n - 1]
    for o in q["options"]:
        if o.lower() == v.lower():
            return o
    raise GateError(f"{q['id']}: no option {v!r} (1–{len(q['options'])}, the option text, or --other {q['id']} "
                    f"for your own answer)")


def answer(state_dir, step, pairs, other=(), by="", source="cli", amend=False, tasks=None, running=(), now=None):
    """Record answers {Q id: option number | option text | free text (OTHER)}. A gate the runner has not reached
    is stored as `pending` (needs TASKS, the steps-file text). AMEND (after the answers are applied): only
    questions whose affected steps are all still open and not RUNNING; `apply` then writes a replacing note."""
    now = _now(now)
    if source not in SOURCES:
        raise GateError(f"--source: one of {', '.join(SOURCES)}")
    if not pairs:
        raise GateError("no answer given (Q1=<n|text>)")
    prog = common.program_slug(tasks) if tasks else ""
    st, _log = load(state_dir, step, prog, now=now)
    if st is None:
        if amend:
            raise GateError(f"--amend: gate {step} has no applied answers")
        if not tasks:
            raise GateError(f"gate {step} is not open yet (pass the steps file to store pending answers)")
        g = _gate_or_fail(tasks, step)
        if g["mark"] != " ":
            raise GateError(f"gate {step} is already done")
        st = _new_state(prog, g)
    qs = {q["id"]: q for q in st["questions"]}
    other = set(other or ())
    if amend:
        if not st["applied"]:
            raise GateError(f"--amend: gate {step}'s answers are not applied yet; answer without --amend")
        if not tasks:
            raise GateError("--amend needs the steps file")
        marks = {s.id: s.mark for s in common.parse_tasks(tasks)}
        for qid in pairs:
            q = qs.get(qid)
            if q is None:
                continue
            late = [t for t in q["affects"] if marks.get(t) != " " or t in set(running or ())]
            if late:
                raise GateError(f"--amend {qid}: {', '.join(late)} already started or finished")
    elif st["applied"]:
        raise GateError(f"gate {step} is already answered; use --amend to change an answer")
    for qid, raw in pairs.items():
        q = qs.get(qid)
        if q is None:
            raise GateError(f"gate {step} has no question {qid} ({', '.join(qs)})")
        rec = {"value": _value(q, raw, qid in other), "other": qid in other, "by": one_line(by)[:80] or source,
               "at": now, "source": source}
        if amend:
            rec["amended_from"] = (st["answers"].get(qid) or {}).get("value")
            if qid not in st["amend"]:
                st["amend"].append(qid)
        st["answers"][qid] = rec
    if not amend and st["status"] == "open" and _complete(st):
        st.update(status="answered", closed=now, closed_how="answered")
    save(state_dir, st)
    return st


# ---------------------------------------------------------------------------------------------- apply

def _insert_notes(lines, steps, notes_by_step):
    """Insert NOTES_BY_STEP {id: [note lines]} after each step's block (after its notes), bottom up."""
    for s in sorted((s for s in steps if notes_by_step.get(s.id)), key=lambda s: -s.line_no):
        at = s.line_no - 1 + len(s.block)
        lines[at:at] = notes_by_step[s.id]


def _rewrite(tasks_path, fn):
    with open(tasks_path, encoding="utf-8", newline="") as f:
        raw = f.read()
    nl = "\r\n" if "\r\n" in raw else "\n"
    lines = common._lines(raw)
    steps = common.parse_tasks(raw)
    fn(lines, steps)
    _write_text(tasks_path, nl.join(lines))


def _sources(state):
    src = []
    for a in state["answers"].values():
        if a["source"] != "default" and a["source"] not in src:
            src.append(a["source"])
    return " and ".join(src) or "default"


def apply(tasks_path, step, state_dir, default=False, now=None, queue=None, progress=None, metrics=None):
    """Write the answers of gate STEP into the steps file (notes, tick), the PROGRESS entry, the owner-queue lines
    (DEFAULT: the recommended answer for every question without one) and the metrics record. The paths to commit
    (the metrics file is local and never among them)."""
    now = _now(now)
    with open(tasks_path, encoding="utf-8") as f:
        text = f.read()
    loop_dir = os.path.dirname(os.path.abspath(tasks_path))
    progress = progress or os.path.join(loop_dir, "PROGRESS.md")
    prog = common.program_slug(text)
    st, _log = load(state_dir, step, prog, now=now)
    if st is None or st["status"] == "pending":
        raise GateError(f"gate {step} is not open")
    qs = st["questions"]
    if st["applied"]:
        if not st["amend"]:
            raise GateError(f"gate {step} is already applied")
        notes = {}
        for q in qs:
            if q["id"] in st["amend"]:
                a = st["answers"][q["id"]]
                line = (f"  - Note from owner (gate {step}, amended): {q['text']} = {a['value']} (replaces the "
                        f"earlier answer {a.get('amended_from') or '—'})")
                for t in q["affects"]:
                    notes.setdefault(t, []).append(line)
        _rewrite(tasks_path, lambda lines, steps: _insert_notes(lines, steps, notes))
        st["amend"] = []
        save(state_dir, st)
        return [tasks_path]
    took = []
    if default:
        for q in qs:
            if q["id"] not in st["answers"]:
                st["answers"][q["id"]] = {"value": q["options"][q["recommended"]], "other": False, "by": "default",
                                          "at": now, "source": "default"}
                took.append(q)
    missing = [q["id"] for q in qs if q["id"] not in st["answers"]]
    if missing:
        raise GateError(f"gate {step}: no answer yet for {', '.join(missing)}")
    after = fmt_duration(st["timeout"] or DEFAULT_TIMEOUT)
    notes = {}
    for q in qs:
        a = st["answers"][q["id"]]
        how = f"gate {step}, default taken after {after}" if a["source"] == "default" else f"gate {step}"
        for t in q["affects"]:
            notes.setdefault(t, []).append(f"  - Note from owner ({how}): {q['text']} = {a['value']}")

    def edit(lines, steps):
        gate = next(s for s in steps if s.id == step)
        _insert_notes(lines, steps, notes)
        i = gate.line_no - 1
        lines[i] = lines[i].replace("- [ ] ", "- [x] ", 1)
    _rewrite(tasks_path, edit)
    pairs = "; ".join(f"{q['id']} {q['text']} = {st['answers'][q['id']]['value']}" for q in qs)
    if took and len(took) == len(qs):
        did = f"stage gate default taken after {after} (no answer): {pairs}"
    elif took:
        did = (f"stage gate answered by {_sources(st)}, default taken after {after} for {len(took)} of {len(qs)} "
               f"questions: {pairs}")
    else:
        did = f"stage gate answered by {_sources(st)} ({len(qs)} question{'s' if len(qs) != 1 else ''}): {pairs}"
    order = [s.id for s in common.parse_tasks(text)]
    under = sorted(notes, key=lambda t: order.index(t) if t in order else len(order))
    entry = (f"### {step} — DONE — {fmt_time(now)}\n- Did: {did}\n- Verified: notes written under "
             f"{', '.join(under) or 'no step'}\n- Commit: runner\n- Handoff: none\n")
    try:
        with open(progress, encoding="utf-8") as f:
            cur = f.read()
    except FileNotFoundError:
        cur = ""
    sep = "" if not cur else ("\n" if cur.endswith("\n") else "\n\n")
    _write_text(progress, cur + sep + entry)
    paths = [tasks_path, progress]
    if took and queue:
        for q in took:
            first = next((t for t in order if t in q["affects"]), None)
            append_queue(queue, default_queue_line(st, q, first, now))
        paths.append(queue)
    st.update(applied=True, status="defaulted" if took else "answered", closed=st["closed"] or now,
              closed_how="default" if took else "answered")
    save(state_dir, st)
    if metrics:
        rec = {"kind": "gate", "program": prog, "step": step, "opened": st["opened"], "closed": st["closed"],
               "how": st["closed_how"], "waited": max(0, st["closed"] - (st["opened"] or st["closed"]))}
        with open(metrics, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return paths


# ---------------------------------------------------------------------------------------------- views

def summary(text, state_dir, now=None):
    """Every gate of the program with its state (list/show, the web model, status.py)."""
    now = _now(now)
    out = []
    for g, st in _states(text, state_dir, open_only=False):
        status = (st or {}).get("status") or ("done" if g["mark"] == "x" else "upcoming")
        d = {"step": g["step"], "section": g["section"], "mark": g["mark"], "status": status,
             "applied": bool((st or {}).get("applied")), "strategy": (st or {}).get("strategy"),
             "default_at": (st or {}).get("default_at"), "questions": g["questions"],
             "answers": (st or {}).get("answers") or {}, "errors": [{"line": n, "msg": m} for n, m in g["errors"]],
             "holds": held_steps(text, [g["step"]]) if g["mark"] == " " else []}
        d["seconds_left"] = max(0, d["default_at"] - now) if d["default_at"] and status == "open" else None
        out.append(d)
    return out


def show_text(d):
    head = f"{d['step']}  {d['status']}" + (f" ({d['strategy']})" if d["strategy"] else "") + f" — {d['section'] or ''}"
    lines = [head.rstrip(" —")]
    if d["seconds_left"] is not None:
        lines.append(f"  recommended answers in {fmt_duration(d['seconds_left'])} ({fmt_time(d['default_at'])})")
    for q in d["questions"]:
        lines.append(f"  {q['id']}: {q['text']}  (affects {', '.join(q['affects']) or 'nothing'})")
        for i, o in enumerate(q["options"], 1):
            lines.append(f"    {i}. {o}" + (" (recommended)" if i - 1 == q["recommended"] else ""))
        a = d["answers"].get(q["id"])
        if a:
            lines.append(f"    answer: {a['value']} (by {a['by']})")
    return "\n".join(lines)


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


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError as e:
        raise _Usage(f"cannot read {path}: {e.strerror or e}")


def run(a):
    text = _read(a.tasks)
    sd = a.state_dir or os.path.join(os.path.dirname(os.path.abspath(a.tasks)), ".state")
    now = int(a.now) if a.now is not None else None
    if a.cmd == "parse":
        gs = [dict(g, errors=[{"line": n, "msg": m} for n, m in g["errors"]]) for g in parse(text)]
        common.emit({"gates": gs, "header": header(text)}, a.json,
                    "\n".join(f"{g['step']} {len(g['questions'])} questions" for g in gs))
    elif a.cmd == "reach":
        if a.strategy not in STRATEGIES:
            raise _Usage(f"--strategy: one of {', '.join(STRATEGIES)}")
        try:
            timeout = duration(a.timeout)
        except ValueError as e:
            raise _Usage(f"--timeout: {e}")
        how, st = reach(text, a.step, a.strategy, timeout, sd, now=now, queue=a.queue)
        line = f"open {a.step} {len(st['questions'])} {st['default_at'] or 0}" if how == "open" else how
        common.emit({"result": how, "state": st}, a.json, line)
    elif a.cmd == "held":
        ids = held(text, sd)
        ids = held_steps(text, ids) if a.steps else ids
        common.emit({"held": ids}, a.json, ",".join(ids))
    elif a.cmd == "due":
        ids = due(text, sd, now=now)
        common.emit({"due": ids}, a.json, ",".join(ids))
    elif a.cmd == "idle":
        got = idle(text, sd, now=now)
        common.emit({"idle": [{"step": s, "default_at": t} for s, t in got]}, a.json,
                    "\n".join(f"{s} {t}" for s, t in got))
    elif a.cmd == "check":
        if a.strategy and a.strategy not in STRATEGIES:
            raise _Usage(f"--strategy: one of {', '.join(STRATEGIES)}")
        try:
            timeout = duration(a.timeout) if a.timeout else None
        except ValueError as e:
            raise _Usage(f"--timeout: {e}")
        acts = check(a.tasks, sd, a.strategy or None, timeout, mode=a.mode, blocked=_ids(a.blocked, "--blocked"),
                     running=_ids(a.running, "--running"), now=now, queue=a.queue)
        common.emit({"actions": [list(x) for x in acts]}, a.json, "\n".join("\t".join(x) for x in acts))
    elif a.cmd == "answered":
        ids = answered(text, sd)
        common.emit({"answered": ids}, a.json, ",".join(ids))
    elif a.cmd == "answer":
        pairs = {}
        for p in a.pairs:
            qid, sep, val = p.partition("=")
            if not sep or not re.match(r"^Q[0-9]+\Z", qid.strip()):
                raise _Usage(f"not an answer: {p!r} (Q1=<option number or text>)")
            pairs[qid.strip()] = val
        other = [x.strip() for o in a.other for x in o.split(",") if x.strip()]
        st = answer(sd, a.step, pairs, other=other, by=a.by or "", source=a.source, amend=a.amend, tasks=text,
                    running=_ids(a.running, "--running"), now=now)
        common.emit({"state": st}, a.json, f"{a.step}: {len(st['answers'])} of {len(st['questions'])} answered "
                                           f"({st['status']})")
    elif a.cmd == "apply":
        paths = apply(a.tasks, a.step, sd, default=a.default, now=now, queue=a.queue, progress=a.progress,
                      metrics=a.metrics)
        common.emit({"paths": paths}, a.json, "\n".join(paths))
    elif a.cmd in ("list", "show"):
        gs = summary(text, sd, now=now)
        if a.cmd == "show":
            d = next((g for g in gs if g["step"] == a.id), None)
            if d is None:
                raise _Usage(f"{a.id} is not a stage gate in this program")
            common.emit(d, a.json, show_text(d))
        else:
            common.emit({"gates": gs}, a.json, "\n".join(
                f"{g['step']}  {g['status']}  {len(g['questions'])} questions  {g['section'] or ''}".rstrip()
                for g in gs) or "no stage gates")
    return common.OK


def main(argv=None):
    p = _Parser(prog="gates.py", description="Stage gates (OWNER-UX § 6).")
    sub = p.add_subparsers(dest="cmd")
    cmds = {}
    for name, helptext in (("parse", "gates, their questions and affected steps"), ("reach", "open a gate"),
                           ("held", "open continue gates (--steps: the steps they hold)"),
                           ("due", "open gates whose default time has passed"),
                           ("idle", "nothing else runs: start the default clock of continue gates"),
                           ("answered", "gates whose answers wait to be applied"), ("answer", "record answers"),
                           ("check", "the runner's check point: what to apply, open, hold or wait for"),
                           ("apply", "write the answers into the steps file"), ("list", "every gate"),
                           ("show", "one gate")):
        r = sub.add_parser(name, help=helptext)
        r.add_argument("--tasks", default=os.path.join("loopster", "TASKS.md"))
        r.add_argument("--state-dir", default=None)
        r.add_argument("--now", default=None, type=int)
        r.add_argument("--json", action="store_true")
        cmds[name] = r
    cmds["reach"].add_argument("--step", required=True)
    cmds["reach"].add_argument("--strategy", required=True)
    cmds["reach"].add_argument("--timeout", required=True)
    cmds["reach"].add_argument("--queue", default=None, help="owner-queue file for the open line")
    cmds["held"].add_argument("--steps", action="store_true")
    c_ = cmds["check"]
    c_.add_argument("--mode", choices=("serial", "parallel"), default="serial")
    c_.add_argument("--strategy", default="")
    c_.add_argument("--timeout", default="")
    c_.add_argument("--queue", default=None)
    c_.add_argument("--blocked", default="")
    c_.add_argument("--running", default="")
    a_ = cmds["answer"]
    a_.add_argument("--step", required=True)
    a_.add_argument("pairs", nargs="*")
    a_.add_argument("--other", action="append", default=[])
    a_.add_argument("--by", default="")
    a_.add_argument("--source", default="cli")
    a_.add_argument("--amend", action="store_true")
    a_.add_argument("--running", default="")
    ap = cmds["apply"]
    ap.add_argument("--step", required=True)
    ap.add_argument("--default", action="store_true")
    ap.add_argument("--queue", default=None)
    ap.add_argument("--progress", default=None)
    ap.add_argument("--metrics", default=None)
    cmds["show"].add_argument("id")
    try:
        a = p.parse_args(argv)
        if a.cmd not in cmds:
            raise _Usage("subcommand: " + " | ".join(cmds))
        return run(a)
    except (_Usage, GateError) as e:
        sys.stderr.write(f"gates.py: {e}\n")
        return common.USAGE
    except Exception as e:   # noqa: BLE001 — § 0.2: a crash is exit 4, never a traceback the runner must parse
        sys.stderr.write(f"gates.py: internal error: {e}\n")
        return common.INTERNAL


if __name__ == "__main__":
    common.utf8_stdio()
    sys.exit(main())
