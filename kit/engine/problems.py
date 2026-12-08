"""The problems of one platform's loop (FEATURES § 14.6; S014).

Turns a platform's loop files into the list of its current problems: blocked, waiting on blocked steps, connection
lost, environment fault, usage-limit wait, stuck, being diagnosed, deferred, killed or crashed, merge conflict,
escalated, repeating (the repeat guard, FEATURES § 18.3). status.py, `loopster problems`, the terminal dashboard, the web server and the alert code all read this
list. It only reads: no lock, no write, no network; the one subprocess is a read-only
`git for-each-ref refs/heads/loopster/parked/` (only when a problem's step has no blocked.json row). Inputs are cached
by path, size and mtime, so a long-lived reader (the web server) pays the parse once per change.

    python3 -B loopster/engine/problems.py --repo <path> [--json]
    python3 -B loopster/engine/problems.py --loop-dir <dir> [--json]

Exit codes (§ 0.2): 0 with or without problems, 2 usage error, 4 the loop directory cannot be read."""
import argparse
import calendar
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
import deps  # noqa: E402
import signin  # noqa: E402
try:
    import gates  # noqa: E402  (kit 4.7: stage gates)
except ImportError:   # an older engine copy without gates.py
    gates = None

VERSION = 1
LOG_TAIL = 512 * 1024
PROGRESS_TAIL = 64 * 1024
QUEUE_LINES = 200
METRICS_ROWS = 200
REASON_MAX = 200
SEVERITY_RANK = {"red": 0, "amber": 1, "info": 2}
LABELS = {
    "blocked": "Blocked", "waiting_blocked": "Waiting on blocked steps", "connection": "Connection lost",
    "env_fault": "Environment fault", "usage_wait": "Usage-limit wait", "stuck": "Stuck",
    "diagnosing": "Being diagnosed", "deferred": "Deferred", "killed": "Killed or crashed",
    "merge_conflict": "Merge conflict", "escalation": "Escalated", "gate": "Questions waiting",
    "signin": "Sign-in expiring", "looping": "Looping",
}
SEVERITY = {
    "blocked": "red", "waiting_blocked": "red", "connection": "red", "env_fault": "red", "usage_wait": "amber",
    "stuck": "red", "diagnosing": "amber", "deferred": "amber", "killed": "amber", "merge_conflict": "amber",
    "escalation": "info", "gate": "amber", "signin": "red", "looping": "amber",
}
ACTIONS = {
    "blocked": ["retry-now", "resolve", "defer", "note"], "waiting_blocked": [], "connection": ["retry-now"],
    "env_fault": ["retry-now", "skip", "defer", "note"], "usage_wait": [], "stuck": ["defer", "note"],
    "diagnosing": ["note", "defer"], "deferred": ["undefer", "note"], "killed": ["note", "defer"],
    "merge_conflict": ["note"], "escalation": ["note"], "gate": ["answer"], "signin": [],
    "looping": ["note", "defer"],
}

ID = r"S[0-9][0-9a-z]*"
LINE_RE = re.compile(r"^\[([0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}) UTC\] (.*)$")
OUT_START = "----- worker output"
OUT_END = "----- end worker output -----"
OUT_HEAD_RE = re.compile(r"^----- worker output \(iteration [0-9]+, (w[0-9]+), step (" + ID + r"),")
PROGRAM_LINE_RE = re.compile(r"^(?:active program: |started program:? )([a-z0-9][a-z0-9-]*)")
ITER_RE = re.compile(r"^--- iteration ([0-9]+) \[[^\]]*\]: step (" + ID + r")\b")
FINISHED_RE = re.compile(r"^iteration ([0-9]+) finished in ")
DONE_RE = re.compile(r"^step done: (" + ID + r")\b")
STUCK_RE = re.compile(r"^step (" + ID + r") stuck \((.*?)\)(?:; inserted (" + ID + r") before it|[;:]|$)")
MERGE_RE = re.compile(r"^(merge|unpark) conflict: (" + ID + r") — (.*?)(?:; |$)")
ESC_RE = re.compile(r"^step (" + ID + r") not finished on (\S+); next attempt escalates to ([^ .]+(?:\.[^ .]+)*)")
CAP_RE = re.compile(r"^iteration ([0-9]+) hit the (\S+) limit \(safety cap; session killed\)")
WATCHDOG_RE = re.compile(r"^iteration ([0-9]+): worker killed by the attempt watchdog \((.*)\) after ")
OWNER_KILL_RE = re.compile(r"^owner kill \(mode ([a-z]+)\)(?: by ([^:]+))?: step (" + ID + r")\b")
INTERRUPT_RE = re.compile(r"^(?:step (" + ID + r") interrupted (?:by signal|[0-9]+ times)|resuming step (" + ID
                          + r") \(interrupted at )")
CONN_RE = re.compile(r"^connection: (down|back)(?: \((.*?)\))?")
SAME_FAULT_RE = re.compile(r"^same fault: (" + ID + r") — \S+ as blocked (" + ID + r")")
# FEATURES § 18.3 (4.7 S018): the repeat guard's runner lines; names: old (4.x `loop guard: … looping` read until 5.0)
GUARD_LOOP_RE = re.compile(r"^(?:repeat|loop) guard: (" + ID + r") (?:repeating|looping) \((\w+): (.*), ([0-9]+) times; ([0-9]+) redirects?\)")
GUARD_END_RE = re.compile(r"^(?:repeat|loop) guard: (" + ID + r") ending the attempt \((\w+)\)")
USAGE_RE = re.compile(r"^account usage limit reached; .*retrying step (" + ID + r"|\?)")
ENTRY_RE = re.compile(r"^### (" + ID + r") [—-] ([A-Z_]+) [—-] ")
ENTRY_END_RE = re.compile(r"^(### |---)")
REASON_LABELS = ("Error", "Fault", "Reason", "Why", "Did")
BULLET_RE = re.compile(r"^- \*{0,2}([A-Za-z][A-Za-z ]*?)\*{0,2}:\s*(.*)$")
PROBE_RE = re.compile(r"^- Probe:\s*`?(.*?)`?\s*$")
SCOPE_RE = re.compile(r"^- Fault scope:\s*(.*?)\s*$", re.I)
DEFERRED_RE = re.compile(r"^[ \t]+- Deferred ([0-9]{4}-[0-9]{2}-[0-9]{2})(?:[ T]([0-9]{2}:[0-9]{2})(?::[0-9]{2})?)?"
                         r"(?: UTC)?: (.*)$")
DEP_DEFERRED_RE = re.compile(r"^depends on deferred (" + ID + r")\b")
STEP_IN_TEXT_RE = re.compile(r"\b(" + ID + r")\b")
CONF_RE = r'^\s*(?:export\s+)?%s=["\']?([^"\'\n#]*)'

_CACHE = {}


# ---------------------------------------------------------------------------------------------- reading

def _read(path, tail=0):
    """The text of PATH (its last TAIL bytes when TAIL > 0, from a line start), cached by size and mtime; "" when
    it cannot be read."""
    try:
        st = os.stat(path)
    except OSError:
        return ""
    key = (path, tail)
    hit = _CACHE.get(key)
    if hit and hit[0] == (st.st_size, st.st_mtime_ns):
        return hit[1]
    try:
        with open(path, "rb") as f:
            if tail and st.st_size > tail:
                f.seek(st.st_size - tail)
                data = f.read()
                nl = data.find(b"\n")
                data = data[nl + 1:] if nl >= 0 else b""
            else:
                data = f.read()
    except OSError:
        return ""
    text = data.decode("utf-8", errors="replace").replace("\r\n", "\n")
    _CACHE[key] = ((st.st_size, st.st_mtime_ns), text)
    return text


def _parsed(name, path, tail, parse, extra=""):
    """PARSE(text of PATH) cached while the text (and EXTRA) stay the same."""
    text = _read(path, tail)
    key = (name, path)
    hit = _CACHE.get(key)
    if hit and hit[0] is text and hit[1] == extra:
        return hit[2]
    value = parse(text)
    _CACHE[key] = (text, extra, value)
    return value


def _kv(path):
    text = _read(path)
    if not text:
        return None
    d = {}
    for line in text.splitlines():
        k, _, v = line.partition("=")
        if k:
            d[k] = v
    return d


def _int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _conf(loop_dir, key, env=None):
    """KEY as the runner reads it: the environment, then loopster/models.conf."""
    v = (env if env is not None else os.environ).get(key)
    if v not in (None, ""):
        return v.strip()
    m = re.search(CONF_RE % key, _read(os.path.join(loop_dir, "models.conf")), re.M)
    return m.group(1).strip() if m else None


def _secs(value, default):
    m = re.match(r"^([0-9]+)([smhd]?)$", (value or "").strip())
    if not m:
        return default
    return int(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


def _epoch(stamp):
    try:
        return calendar.timegm(time.strptime(stamp, "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return None


SECRET_NAME = re.compile(r"(TOKEN|SECRET|PASSWORD|API_KEY|_KEY)$")          # = sessions.SECRET_NAME
SECRET_SHAPE = re.compile(r"\b(sk-[A-Za-z0-9_-]{6,}|[A-Za-z0-9]{40,})")     # = sessions.SECRET_SHAPE
# shapes SECRET_SHAPE misses (S023): loop web tokens (base64url, so `-`/`_` split the 40-character run; scoped
# `lt1.<id>.<secret>`), Authorization values, key=value secrets and credentials in URLs (as brief.py checks)
MORE_SECRETS = (
    (re.compile(r"\blt1\.[A-Za-z0-9]+\.[A-Za-z0-9_-]{20,}"), "***"),
    (re.compile(r"(?i)\b(bearer|basic)(\s+)[A-Za-z0-9_+/.=~-]{8,}"), r"\1\2***"),
    (re.compile(r"(?i)((?:key|token|secret|password)[A-Za-z0-9_-]*[\"']?\s*[=:]\s*[\"']?)"
                r"(?=[A-Za-z0-9_+/.=-]*[0-9])[A-Za-z0-9_+/.=-]{16,}"), r"\1***"),
    (re.compile(r"\b([a-z][a-z0-9+.-]*://[^/\s:@]+:)[^/\s@]+@"), r"\1***@"),
    (re.compile(r"(?<![A-Za-z0-9_-])(?=[A-Za-z_-]*[0-9])[A-Za-z0-9_-]{40,}"), "***"),
)


def _mask(text, env):
    """sessions.mask where the kit has it (kit/engine); an installed loopster/engine has no sessions.py, so the same
    rules run here: secret-named environment values and token-shaped strings become ***."""
    try:
        import sessions
        text = sessions.mask(text, env)
    except Exception:                                   # noqa: BLE001 — masking must never break the view
        for k, v in env.items():
            if v and len(v) >= 4 and SECRET_NAME.search(k):
                text = text.replace(v, "***")
        text = SECRET_SHAPE.sub("***", text)
    for rx, repl in MORE_SECRETS:
        text = rx.sub(repl, text)
    return text


def one_line(text, env, limit=REASON_MAX):
    t = _mask(" ".join(str(text or "").split()), env)
    return t if len(t) <= limit else t[:limit - 1].rstrip() + "…"


# ---------------------------------------------------------------------------------------------- the log

class LogFacts:
    """What the runner lines of loopster.log (after the active program's start line, last 512 KB) say per step."""

    def __init__(self):
        self.ev = {}             # step -> {kind: (epoch, data, attempt index)}
        self.starts = {}         # step -> attempt starts seen
        self.conn = None         # (state, epoch, detail) of the newest connection: line
        self.same_fault = {}     # step -> (epoch, blocked id)
        self.usage = None        # (epoch, step, text)


def _log_facts(text, program):
    lines = text.split("\n")
    start = 0
    for i, line in enumerate(lines):
        m = LINE_RE.match(line)
        if m:
            p = PROGRAM_LINE_RE.match(m.group(2))
            if p and p.group(1) == program:
                start = i + 1
    f = LogFacts()
    cur = None                # serial: the step of the running iteration
    workers = {}              # parallel: worker -> step
    inside = False

    def put(step, kind, at, data):
        f.ev.setdefault(step, {})[kind] = (at, data, f.starts.get(step, 0))

    def ended(step):
        """An attempt of STEP ended: problems of an earlier attempt end with it."""
        n = f.starts.get(step, 0)
        evs = f.ev.get(step, {})
        for k in ("killed", "merge_conflict", "escalation", "looping"):
            if k in evs and evs[k][2] < n:
                del evs[k]

    for line in lines[start:]:
        if line.startswith(OUT_START):
            h = OUT_HEAD_RE.match(line)
            if h:
                workers[h.group(1)] = h.group(2)
                ended(h.group(2))
            inside = True
            continue
        if line == OUT_END:
            inside = False
            continue
        if inside:
            continue
        m = LINE_RE.match(line)
        if not m:
            continue
        at = _epoch(m.group(1))
        body, suf = common.split_log_suffixes(m.group(2))
        wstep = workers.get(suf.get("worker")) if suf.get("worker") else None
        it = ITER_RE.match(body)
        if it:
            sid = it.group(2)
            f.starts[sid] = f.starts.get(sid, 0) + 1
            f.ev.get(sid, {}).pop("stuck", None)
            if suf.get("worker"):
                workers[suf["worker"]] = sid
            else:
                cur = sid
            continue
        if FINISHED_RE.match(body):
            s = wstep or cur
            if s:
                ended(s)
            continue
        d = DONE_RE.match(body)
        if d:
            f.ev.pop(d.group(1), None)
            continue
        s = STUCK_RE.match(body)
        if s:
            put(s.group(1), "stuck", at, {"why": s.group(2), "line": body})
            if s.group(3):
                put(s.group(1), "diagnosing", at, {"why": s.group(2), "dx": s.group(3)})
            continue
        mc = MERGE_RE.match(body)
        if mc:
            put(mc.group(2), "merge_conflict", at, {"which": mc.group(1), "files": mc.group(3)})
            continue
        e = ESC_RE.match(body)
        if e:
            put(e.group(1), "escalation", at, {"rung": e.group(2), "next": e.group(3).rstrip(".")})
            continue
        c = CAP_RE.match(body)
        if c:
            s = wstep or cur
            if s:
                put(s, "killed", at, {"how": "cap", "value": c.group(2)})
            continue
        w = WATCHDOG_RE.match(body)
        if w:
            s = wstep or cur
            if s:
                put(s, "killed", at, {"how": "watchdog", "value": w.group(2)})
            continue
        o = OWNER_KILL_RE.match(body)
        if o:
            put(o.group(3), "killed", at, {"how": "owner", "mode": o.group(1), "by": (o.group(2) or "the owner").strip()})
            continue
        i = INTERRUPT_RE.match(body)
        if i:
            put(i.group(1) or i.group(2), "killed", at, {"how": "interrupted"})
            continue
        gl = GUARD_LOOP_RE.match(body)
        if gl:
            put(gl.group(1), "looping", at, {"trigger": gl.group(2), "what": gl.group(3), "n": int(gl.group(4)),
                                             "nudges": int(gl.group(5))})
            continue
        ge = GUARD_END_RE.match(body)
        if ge:
            old = f.ev.get(ge.group(1), {}).get("looping")
            data = dict(old[1] if old else {"trigger": ge.group(2)}, ended=True)
            put(ge.group(1), "looping", old[0] if old else at, data)
            continue
        cn = CONN_RE.match(body)
        if cn:
            f.conn = (cn.group(1), at, cn.group(2) or "")
            continue
        sf = SAME_FAULT_RE.match(body)
        if sf:
            f.same_fault[sf.group(1)] = (at, sf.group(2))
            continue
        u = USAGE_RE.match(body)
        if u:
            f.usage = (at, None if u.group(1) == "?" else u.group(1), body)
    return f


# ---------------------------------------------------------------------------------------------- PROGRESS.md

def _entries(text):
    """{step: {status: [lines of its newest entry with that status]}} of the PROGRESS tail."""
    out, cur = {}, None
    for line in text.split("\n"):
        m = ENTRY_RE.match(line)
        if m:
            cur = []
            out.setdefault(m.group(1), {})[m.group(2)] = cur
            continue
        if ENTRY_END_RE.match(line):
            cur = None
            continue
        if cur is not None:
            cur.append(line)
    return out


def entry_reason(lines):
    """The text of the entry's first bullet labelled Error, Fault, Reason, Why or Did (in that order)."""
    found = {}
    for line in lines or ():
        m = BULLET_RE.match(line)
        if m and m.group(1).strip().lower() not in found:
            found[m.group(1).strip().lower()] = m.group(2)
    for label in REASON_LABELS:
        if label.lower() in found:
            return found[label.lower()]
    return ""


def _entry_field(lines, rx):
    for line in lines or ():
        m = rx.match(line)
        if m:
            return m.group(1).strip()
    return ""


# ---------------------------------------------------------------------------------------------- the rest

def _owner_queue(loop_dir, env):
    q = _conf(loop_dir, "LOOPSTER_OWNER_QUEUE", env) or "loopster/OWNER_QUEUE.md"
    path = q if os.path.isabs(q) else os.path.join(os.path.dirname(os.path.abspath(loop_dir)), q)
    return _read(path).split("\n")[-QUEUE_LINES:]


def _owner_line(queue, program, step):
    needle = f"{program} {step}"
    for line in reversed(queue):
        if needle in line and "owner:" in line:
            t = line.split("owner:", 1)[1]
            return t.split(" · meanwhile:", 1)[0].strip()
    return ""


def _metrics(loop_dir, program):
    rows = {}
    for line in _read(os.path.join(loop_dir, "metrics.jsonl"), LOG_TAIL).split("\n")[-METRICS_ROWS:]:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict) and r.get("program") == program and r.get("step"):
            rows[r["step"]] = r
    return rows


def _attempts(loop_dir, program):
    out = {}
    for line in _read(os.path.join(loop_dir, ".state", "attempts")).split("\n"):
        p = line.split()
        if len(p) >= 3 and p[0] == program:
            out[p[1]] = _int(p[2]) or 0
    return out


def _running(loop_dir):
    ids = []
    wdir = os.path.join(loop_dir, ".state", "workers")
    try:
        names = sorted(n for n in os.listdir(wdir) if re.match(r"^w[0-9]+$", n))
    except OSError:
        names = []
    for n in names:
        kv = _kv(os.path.join(wdir, n)) or {}
        if kv.get("step"):
            ids.append(kv["step"])
    if not ids:
        kv = _kv(os.path.join(loop_dir, ".state", "current")) or {}
        if kv.get("step"):
            ids.append(kv["step"])
    return ids


def _guard_live(loop_dir):
    """{step: guard state} of the running attempts (FEATURES § 18.2): `.state/guard.json` of the serial runner,
    `.state/guard-<worker>.json` of a parallel worker; only a state whose step is the one running."""
    st_dir = os.path.join(loop_dir, ".state")
    pairs = []
    wdir = os.path.join(st_dir, "workers")
    try:
        names = sorted(n for n in os.listdir(wdir) if re.match(r"^w[0-9]+$", n))
    except OSError:
        names = []
    for n in names:
        kv = _kv(os.path.join(wdir, n)) or {}
        if kv.get("step"):
            pairs.append((kv["step"], os.path.join(st_dir, f"guard-{n}.json")))
    if not pairs:
        kv = _kv(os.path.join(st_dir, "current")) or {}
        if kv.get("step"):
            pairs.append((kv["step"], os.path.join(st_dir, "guard.json")))
    out = {}
    for sid, path in pairs:
        try:
            st = json.loads(_read(path) or "null")
        except ValueError:
            continue
        if isinstance(st, dict) and st.get("step") == sid:
            try:
                st["_mtime"] = int(os.stat(path).st_mtime)
            except OSError:
                st["_mtime"] = None
            out[sid] = st
    return out


def looping_reason(trigger, what, n, nudges):
    """"<trigger>: <what>, <n> times after <k> redirect(s)" (FEATURES § 18.3)."""
    k = _int(nudges) or 0
    tail = f"after {k} redirect{'' if k == 1 else 's'}"
    if what and _int(n):
        return f"{trigger or '?'}: {what}, {_int(n)} times {tail}"
    return f"{trigger or '?'} {tail}"


def _blocked_state(loop_dir, program):
    try:
        data = json.loads(_read(os.path.join(loop_dir, ".state", "blocked.json")) or "null")
    except ValueError:
        return {"blocked": [], "clocks": {}}
    if not isinstance(data, dict) or (data.get("program") and data.get("program") != program):
        return {"blocked": [], "clocks": {}}
    rows = [e for e in data.get("blocked") or [] if isinstance(e, dict) and re.match("^" + ID + r"\Z", str(e.get("step", "")))]
    clocks = data.get("clocks") if isinstance(data.get("clocks"), dict) else {}
    return {"blocked": rows, "clocks": clocks}


def _parked_refs(repo):
    try:
        r = subprocess.run(["git", "-C", repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/loopster/parked/",
                            "refs/heads/loop/parked/"],  # names: old
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return {}
    out = {}
    for ref in r.stdout.split() if r.returncode == 0 else ():
        out[ref.rsplit("/", 1)[-1]] = {"ref": ref, "files": []}
    return out


def _clock(epoch, tz):
    if not epoch:
        return "?"
    z = common._zone(tz) if tz else None
    if z is None:
        return time.strftime("%H:%M", time.gmtime(epoch))
    import datetime
    return datetime.datetime.fromtimestamp(epoch, z).strftime("%H:%M")


# ---------------------------------------------------------------------------------------------- the model

def build(loop_dir, now=None, env=None):
    """The § 14.6 problems dict of the loop in LOOPSTER_DIR."""
    env = dict(os.environ if env is None else env)
    now = int(time.time() if now is None else now)
    loop_dir = os.path.abspath(loop_dir)
    repo = os.path.dirname(loop_dir)
    tasks = _read(os.path.join(loop_dir, "TASKS.md"))
    program = common.program_slug(tasks) if tasks else ""
    out = {"version": VERSION, "program": program or None, "generated": now,
           "counts": {"red": 0, "amber": 0, "info": 0}, "problems": []}
    if not tasks:
        return out
    gkey = ("graph", os.path.join(loop_dir, "TASKS.md"))
    hit = _CACHE.get(gkey)
    if hit and hit[0] is tasks:
        g = hit[1]
    else:
        g = deps.Graph(tasks)
        _CACHE[gkey] = (tasks, g)
    steps = {s.id: s for s in g.steps}
    pos = {s.id: i for i, s in enumerate(g.steps)}
    tz = _conf(loop_dir, "LOOPSTER_TZ", env) or ""
    bst = _blocked_state(loop_dir, program)
    blocked_ids = [e["step"] for e in bst["blocked"] if e["step"] in steps and steps[e["step"]].mark == " "]
    running = _running(loop_dir)
    wait = _kv(os.path.join(loop_dir, ".state", "wait"))
    log = _parsed("log", os.path.join(loop_dir, "loopster.log"), LOG_TAIL, lambda t: _log_facts(t, program), program)
    prog = _parsed("progress", os.path.join(loop_dir, "PROGRESS.md"), PROGRESS_TAIL, _entries)
    queue = _owner_queue(loop_dir, env)
    attempts = _attempts(loop_dir, program)
    metrics = _metrics(loop_dir, program)
    block_after = _secs(_conf(loop_dir, "LOOPSTER_BLOCK_AFTER", env), 300)
    cap = _int(_conf(loop_dir, "STALL_LIMIT", env)) or 3
    problems = []

    def is_open(sid):
        return sid in steps and steps[sid].mark == " "

    def open_dependents(sid):
        return [d for d in g.dependents(sid) if is_open(d)] if sid in steps else []

    def add(kind, step, since, reason, source, now_text, next_check=None, held_up=(), steps_=None, detail=None):
        d = dict(detail or {})
        if step:
            ol = _owner_line(queue, program, step)
            if ol:
                d["owner_line"] = one_line(ol, env)
            if step in attempts:
                d.setdefault("attempts", attempts[step])
            r = metrics.get(step) or {}
            if r.get("returned"):
                d["returned"] = True
                d["blocked_secs"] = _int(r.get("blocked_secs")) or 0
        problems.append({
            "id": f"{kind}:{step or '-'}", "kind": kind, "label": LABELS[kind], "severity": SEVERITY[kind],
            "step": step, "steps": list(steps_ if steps_ is not None else ([step] if step else [])),
            "title": deps.title_of(steps[step]) if step in steps else None, "since": since,
            "reason": one_line(reason, env), "reason_source": source, "now": one_line(now_text, env),
            "next_check": next_check, "held_up": list(held_up), "actions": list(ACTIONS[kind]), "detail": d})

    run_txt = running[0] if running else None
    # blocked
    for e in bst["blocked"]:
        sid = e["step"]
        if sid not in blocked_ids:
            continue
        owner = e.get("kind") == "owner"
        # OWNER-UX § 6d.1 (4.7 S005): the worker said Kind: owner; its probe (if any) is re-run between steps,
        # without one only the owner's retry now or resolve brings it back
        oact = e.get("kind") == "owner_action"
        nds = e.get("kind") == "needs"   # OWNER-UX § 6d.2 (4.7 S006): unmet `needs:`, found before any session
        det = {"block_kind": e.get("kind") or "", "probe": _mask(e.get("probe") or "", env),
               "checks": _int(e.get("checks")) or 0, "check_result": one_line(e.get("check_result") or "", env),
               "by": e.get("by") or "runner", "scope": e.get("scope") or "step", "waited": _int(e.get("waited")) or 0}
        if oact:
            det["owner_action"] = one_line(re.sub(r"^owner:\s*", "", e.get("reason") or ""), env)
        if nds:
            det["needs"] = one_line(re.sub(r"^needs:\s*", "", e.get("reason") or ""), env)
        pk = e.get("parked")
        if isinstance(pk, dict):
            det["parked"] = {"ref": pk.get("ref") or f"loopster/parked/{sid}",
                             "files": [_mask(str(x), env) for x in pk.get("files") or []]}
            if pk.get("worktree"):
                det["parked"]["worktree"] = pk["worktree"]
        others = [r for r in running if r != sid]
        add("blocked", sid, _int(e.get("since")), e.get("reason") or "",
            "owner" if owner else "owner action" if oact else "needs" if nds else "blocked.json",
            f"runs the steps that do not depend on it (now: {others[0]})" if others
            else "waits on it: nothing else is ready",
            None if owner or (oact and not e.get("probe")) else _int(e.get("next_check")), open_dependents(sid),
            detail=det)
        if oact:   # OWNER-UX § 6d.3 (4.7 S007): the red banner names the action and the command, without `detail`
            problems[-1]["action"] = det["owner_action"]
            problems[-1]["command"] = command("retry-now", sid)
    # OWNER-UX § 6d.3 (4.7 S007): the Claude Code sign-in ends within 3 days (the runners' daily check)
    si = signin.state(loop_dir, now)
    if si:
        add("signin", None, _int(si.get("checked")), si["detail"], "sign-in check",
            "keeps running until the sign-in ends; then every session fails")
        problems[-1]["action"] = si["detail"] + "; renew it before then"
        problems[-1]["command"] = "claude setup-token"
    # waits
    wkind = (wait or {}).get("kind")
    wsince, wuntil = _int((wait or {}).get("since")), _int((wait or {}).get("until")) or None
    wreason = (wait or {}).get("reason") or ""
    if wkind == "blocked":
        held = []
        for b in blocked_ids:
            held += [d for d in open_dependents(b) if d not in held]
        add("waiting_blocked", blocked_ids[0] if blocked_ids else None, wsince, wreason, "wait",
            f"waits; checks the blocked steps again at {_clock(wuntil, tz)}", wuntil, held, steps_=list(blocked_ids))
    conn_wait = wkind == "env" and wreason.startswith("environment fault (connection")
    if conn_wait or (log.conn and log.conn[0] == "down"):
        since = log.conn[1] if log.conn and log.conn[0] == "down" else wsince
        reason = log.conn[2] if log.conn and log.conn[0] == "down" and log.conn[2] else wreason
        add("connection", None, since, reason, "log", "waits; no step is set aside", wuntil if wkind == "env" else None)
    elif wkind == "env":
        cur = (_kv(os.path.join(loop_dir, ".state", "current")) or {}).get("step")
        if not cur:
            m = STEP_IN_TEXT_RE.search(wreason)
            cur = m.group(1) if m else None
        if cur not in blocked_ids:
            ent = (prog.get(cur) or {}).get("ENV_FAULT") if cur else None
            reason, source = (entry_reason(ent), "progress") if ent and entry_reason(ent) else (wreason, "wait")
            scope = (_entry_field(ent, SCOPE_RE) or "step").strip("`* ").lower() if ent else "step"
            scope = scope if scope in ("step", "machine") else "step"
            det = {"fault_scope": scope}
            probe = _entry_field(ent, PROBE_RE) if ent else ""
            if probe:
                det["probe"] = _mask(probe, env)
            c = bst["clocks"].get(cur) if cur else None
            sf = log.same_fault.get(cur) if cur else None
            if block_after == 0:
                now_text = "waits (skip-ahead is off)"
            elif scope == "machine":
                now_text = "waits (the whole machine: fault scope machine)"
            elif sf and (wsince is None or sf[0] >= wsince - 60):
                now_text = f"waits; the same fault already blocks {sf[1]}"
            else:
                waited = _int((c or {}).get("waited")) or 0
                det["block_clock"] = {"waited": waited, "limit": block_after}
                now_text = ("waits and retries when the probe passes; sets the step aside at "
                            f"{_clock(now + max(0, block_after - waited), tz)}")
            add("env_fault", cur, wsince, reason, source, now_text, wuntil, open_dependents(cur) if cur else [],
                detail=det)
    elif wkind == "usage":
        sid = log.usage[1] if log.usage else None
        reason = log.usage[2] if log.usage else wreason
        add("usage_wait", sid, wsince, reason, "log" if log.usage else "wait",
            f"waits until {_clock(wuntil, tz)}, then retries {sid}" if sid else f"waits until {_clock(wuntil, tz)}",
            wuntil)
    # TASKS: deferred and diagnosing
    for s in g.steps:
        if s.mark == "~":
            last = None
            for line in s.block[1:]:
                m = DEFERRED_RE.match(line)
                if m:
                    last = m
            if last and not DEP_DEFERRED_RE.match(last.group(3)):
                since = calendar.timegm(time.strptime(f"{last.group(1)} {last.group(2) or '00:00'}", "%Y-%m-%d %H:%M"))
                held = []
                for o in g.steps:
                    for line in o.block[1:]:
                        m = DEFERRED_RE.match(line)
                        dm = DEP_DEFERRED_RE.match(m.group(3)) if m else None
                        if dm and dm.group(1) == s.id and o.id not in held:
                            held.append(o.id)
                add("deferred", s.id, since, last.group(3), "tasks",
                    "goes on without it; the steps that depend on it are deferred too", None, held)
        elif s.mark == " " and s.id.endswith("dx") and len(s.id) > 3:
            base = s.id[:-2]
            ev = (log.ev.get(base) or {}).get("diagnosing")
            since = ev[0] if ev else int(os.stat(os.path.join(loop_dir, "TASKS.md")).st_mtime)
            why = ev[1]["why"] if ev else ""
            add("diagnosing", base, since, why, "log",
                f"runs {s.id} (diagnose and fix), then gives {base} one more attempt", None, open_dependents(base),
                detail={"diagnose_step": s.id})
    # the log's per-step problems
    for sid, evs in log.ev.items():
        if not is_open(sid):
            continue
        st = evs.get("stuck")
        if st and not is_open(sid + "dx"):
            det = {}
            ent = (prog.get(sid) or {}).get("STUCK")
            if ent and entry_reason(ent):
                det["progress"] = one_line(entry_reason(ent), env)
            add("stuck", sid, st[0], st[1]["why"], "log", "inserts a diagnose step, or defers it with its dependents",
                None, open_dependents(sid), detail=det)
        k = evs.get("killed")
        if k:
            how = k[1]["how"]
            reason = {"cap": f"safety cap {k[1].get('value')} reached",
                      "watchdog": f"killed by the attempt watchdog ({k[1].get('value')})",
                      "owner": f"killed by {k[1].get('by')} (mode {k[1].get('mode')})",
                      "interrupted": "interrupted (the runner or machine stopped)"}[how]
            n = attempts.get(sid, 0) + 1
            add("killed", sid, k[0], reason, "log", f"retries it (attempt {n} of {cap} before it is stuck)",
                detail={"how": how})
        mc = evs.get("merge_conflict")
        if mc:
            unpark = mc[1]["which"] == "unpark"
            add("merge_conflict", sid, mc[0], mc[1]["files"], "log",
                f"ran it from a clean tree; its parked work is kept on loopster/parked/{sid}" if unpark
                else "runs it again alone on the main tree", detail={"conflict": mc[1]["which"]})
        es = evs.get("escalation")
        if es:
            add("escalation", sid, es[0], f"{es[1]['rung']} did not finish it", "log",
                f"retries it on {es[1]['next']}", detail={"rung": es[1]["rung"], "next_rung": es[1]["next"]})
    # looping (FEATURES § 18.3): live from the running attempt's guard state, ended from the metrics field
    live = _guard_live(loop_dir)
    stop_on = (_conf(loop_dir, "LOOPSTER_GUARD_STOP", env) or "off").strip().lower() == "on"
    for sid in sorted(set(live) | set(metrics), key=lambda x: pos.get(x, -1)):
        if not is_open(sid):
            continue
        ev = (log.ev.get(sid) or {}).get("looping")
        st = live.get(sid)
        if st is not None and st.get("looping"):
            stop = stop_on or st.get("stop") in ("note", "ended")
            add("looping", sid, ev[0] if ev else st.get("_mtime"),
                looping_reason(st.get("trigger"), st.get("what"), st.get("n"), st.get("nudges")), "guard",
                "ends the attempt; the next attempt runs one rung stronger" if stop
                else "the worker goes on (LOOPSTER_GUARD_STOP is off)",
                detail={"trigger": st.get("trigger"), "nudges": _int(st.get("nudges")) or 0, "live": True,
                        "stop": st.get("stop")})
            continue
        r = metrics.get(sid) or {}
        if str(r.get("guard_looping") or "") not in ("1", "True", "true"):
            continue
        d = ev[1] if ev else {}
        reason = looping_reason(d.get("trigger") or r.get("guard_trigger"), d.get("what"), d.get("n"),
                                d.get("nudges") if ev else r.get("guard_nudges"))
        n = attempts.get(sid, 0) + 1
        add("looping", sid, ev[0] if ev else _int(r.get("ended")), reason, "metrics",
            f"retries it (attempt {n} of {cap}) and tells the worker it looped",
            detail={"trigger": r.get("guard_trigger"), "nudges": _int(r.get("guard_nudges")) or 0, "live": False,
                    "stop": r.get("guard_stop")})
    # open stage gates (OWNER-UX § 6.5): questions the loop needs answered
    if gates is not None:
        try:
            gsum = gates.summary(tasks, os.path.join(loop_dir, ".state"), now=now)
        except Exception:   # noqa: BLE001 — a broken gate state never hides the other problems
            gsum = []
        for d in gsum:
            if d["status"] != "open":
                continue
            n = len(d["questions"])
            left = d["seconds_left"]
            if d["strategy"] == "continue" and left is None:
                now_text = "runs the steps that do not need the answers"
            elif left is None:
                now_text = "waits for your answers"
            else:
                now_text = f"waits; takes the recommended answers in {_age(left)} ({_clock(d['default_at'], tz)})"
            opened = (gates.load(os.path.join(loop_dir, ".state"), d["step"], program, now=now, readonly=True)[0]
                      or {}).get("opened")
            add("gate", d["step"], opened, f"{n} question{'s' if n != 1 else ''} to answer", "gates", now_text,
                d["default_at"] if left is not None else None, d["holds"],
                detail={"questions": n, "seconds_left": left, "strategy": d["strategy"],
                        "answered": len(d["answers"])})
    # parked work of a step without a blocked.json row (§ 14.3: it survives a lost state file)
    rowless = [p for p in problems if p["step"] and p["kind"] != "blocked" and p["step"] not in blocked_ids]
    if rowless:
        refs = _parked_refs(repo)
        for p in rowless:
            if p["step"] in refs:
                p["detail"].setdefault("parked", refs[p["step"]])
    big = float("inf")
    problems.sort(key=lambda p: (SEVERITY_RANK[p["severity"]], p["since"] if p["since"] is not None else big,
                                 pos.get(p["step"], -1)))
    for p in problems:
        out["counts"][p["severity"]] += 1
    out["problems"] = problems
    return out


# ---------------------------------------------------------------------------------------------- text

def _age(secs):
    secs = max(0, int(secs))
    if secs < 3600:
        return f"{secs // 60} min"
    if secs < 86400:
        return f"{secs // 3600} h {secs % 3600 // 60} min"
    return f"{secs // 86400} d {secs % 86400 // 3600} h"


def command(verb, step):
    if verb == "answer":
        return f"loopster gate answer {step} Q1=<n> …"
    if verb == "note":
        return f'loopster controls request note --step {step} --text "…"'
    if verb in ("defer", "undefer"):
        return f"loopster controls request {verb} --step {step}"
    return f"loopster controls request {verb}" + (f" --step {step}" if step else "")


def render(data, tz="", now=None):
    now = int(time.time() if now is None else now)
    ps = data.get("problems") or []
    if not ps:
        return "No problems.\n"
    c = data["counts"]
    lines = [f"Problems ({len(ps)}: {c['red']} red, {c['amber']} amber, {c['info']} info)"
             + (f" — {data['program']}" if data.get("program") else "")]
    for p in ps:
        mark = {"red": "!!", "amber": "! ", "info": "i "}[p["severity"]]
        head = f" {mark} {p['label']}" + (f" · {p['step']}" if p["step"] else "")
        if p.get("title"):
            head += f" — {p['title']}"
        lines.append(head)
        if p["since"]:
            lines.append(f"    since {_clock(p['since'], tz)} ({_age(now - p['since'])} ago)")
        if p["reason"]:
            lines.append(f"    reason: {p['reason']} ({p['reason_source']})")
        lines.append(f"    Loopster {p['now']}")
        if p.get("action"):
            lines.append(f"    owner: {p['action']}" + (f" — run `{p['command']}`" if p.get("command") else ""))
        if p["next_check"]:
            lines.append(f"    next check: {_clock(p['next_check'], tz)}")
        if len(p["steps"]) > 1:
            lines.append(f"    steps: {', '.join(p['steps'])}")
        if p["held_up"]:
            lines.append(f"    held up: {', '.join(p['held_up'])}")
        d = p.get("detail") or {}
        if d.get("parked"):
            files = d["parked"].get("files") or []
            lines.append(f"    parked: {d['parked']['ref']}" + (f" ({len(files)} files: {', '.join(files[:5])}"
                                                                 + (", …" if len(files) > 5 else "") + ")" if files else ""))
        if d.get("owner_line"):
            lines.append(f"    owner queue: {d['owner_line']}")
        if d.get("attempts") is not None:
            lines.append(f"    counted attempts: {d['attempts']}")
        for v in p["actions"]:
            lines.append(f"    {v}: {command(v, p['step'])}")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------- views for status.py and the dashboard

SECTION_MAX = 5          # problems shown by the status Problems section (§ 14.7)
COLOURS = {"red": "\033[31m", "amber": "\033[33m"}


def public(data):
    """The § 14.6 items without `detail` (status.py --json)."""
    return [{k: v for k, v in p.items() if k != "detail"} for p in (data or {}).get("problems") or []]


def gates_line(data):
    """`Open gates: S020 (2 questions, default in 4 h 12 min; holds S021, S022)` (OWNER-UX § 6.5), '' without an
    open stage gate. Needs the problems with their `detail` (build(), not public())."""
    parts = []
    for p in (data or {}).get("problems") or []:
        if p["kind"] != "gate":
            continue
        d = p.get("detail") or {}
        n = d.get("questions") or 0
        bits = f"{n} question{'s' if n != 1 else ''}"
        if d.get("seconds_left") is not None:
            bits += f", default in {_age(d['seconds_left'])}"
        elif d.get("strategy") == "continue":
            bits += ", other steps run"
        if p.get("held_up"):
            bits += "; holds " + ", ".join(p["held_up"])
        parts.append(f"{p['step']} ({bits})")
    return ("Open gates: " + "; ".join(parts)) if parts else ""


def alarming(data):
    """The red and amber problems (the ones the status views show)."""
    return [p for p in (data or {}).get("problems") or [] if p["severity"] in ("red", "amber")]


def step_labels(data, short=False):
    """{step id: [label, …]} for the step lists: `blocked`, `owner action`, `needs`, `parked`, `held up by S010` (short: `held up`),
    `deferred`, `diagnosing`, `stuck`, `looping`."""
    out = {}

    def put(sid, label):
        if sid and label not in out.setdefault(sid, []):
            out[sid].append(label)
    holders = {}
    for p in (data or {}).get("problems") or []:
        k, sid = p["kind"], p["step"]
        if k == "blocked":
            put(sid, "blocked")
            if (p.get("detail") or {}).get("block_kind") == "owner_action":   # 4.7 S005: waits for the owner
                put(sid, "owner action")
            if (p.get("detail") or {}).get("block_kind") == "needs":          # 4.7 S006: a prerequisite is missing
                put(sid, "needs")
            if (p.get("detail") or {}).get("parked"):
                put(sid, "parked")
        elif k in ("deferred", "diagnosing", "stuck", "looping"):
            put(sid, k)
        elif k == "gate":                            # OWNER-UX § 6.5: `[gate]`, and `[held]` on the steps it holds
            put(sid, "gate")
            for h in p.get("held_up") or []:
                put(h, "held")
        if k in ("blocked", "deferred"):
            for h in p.get("held_up") or []:
                holders.setdefault(h, [])
                if sid not in holders[h]:
                    holders[h].append(sid)
    for h, by in holders.items():
        if h in out and "blocked" in out[h]:
            continue
        put(h, "held up" if short else "held up by " + ", ".join(by))
    return out


def _short_action(verb, step, first):
    c = command(verb, step)
    return c if first else c.replace("loopster controls request ", "")


def section_lines(data, tz="", now=None, colour=False):
    """The Problems section of `status.py` and `status.py --steps` (§ 14.7); [] when no red or amber problem."""
    ps = alarming(data)
    if not ps:
        return []
    now = int(time.time() if now is None else now)
    out = [f"Problems ({len(ps)})"]
    for p in ps[:SECTION_MAX]:
        mark = "!!" if p["severity"] == "red" else "! "
        reason = p["reason"] or ""
        if p["step"]:
            head = f" {mark} {p['step']} {p['label'].lower()}"
            if p["since"]:
                head += f" {_age(now - p['since'])}"
            if reason:
                head += f" · {reason}"
            rest = [f"Loopster {p['now']}"] if p["now"] else []
        else:
            head = f" {mark} {p['label'].lower()}" + (f" since {_clock(p['since'], tz)}" if p["since"] else "")
            if reason:
                head += f" · {reason}"
            if p["now"]:
                head += f" · Loopster {p['now']}"
            rest = []
        if p["next_check"]:
            rest.append(f"next check {_clock(p['next_check'], tz)}")
        if p["held_up"]:
            rest.append("held up: " + ", ".join(p["held_up"]))
        lines = [head]
        if rest:
            lines.append("    " + " · ".join(rest))
        acts = [v for v in p["actions"] if v != "note"]
        if acts:
            lines.append("    owner: " + " | ".join(_short_action(v, p["step"], i == 0) for i, v in enumerate(acts)))
        if colour:
            lines = [COLOURS[p["severity"]] + ln + "\033[0m" for ln in lines]
        out += lines
    if len(ps) > SECTION_MAX:
        out.append(f" … and {len(ps) - SECTION_MAX} more: loopster problems")
    return out


def headline(data, tz=""):
    """(severity, text) of the dashboard's problems line, or None: `Problems: 2 — S010 blocked (probe exited 2) ·
    usage-limit wait until 14:00`."""
    ps = alarming(data)
    if not ps:
        return None
    parts = []
    for p in ps:
        if p["step"]:
            t = f"{p['step']} {p['label'].lower()}"
            if p["reason"]:
                t += f" ({p['reason']})"
        else:
            t = p["label"].lower() + (f" until {_clock(p['next_check'], tz)}" if p["next_check"] else "")
        parts.append(t)
    sev = "red" if any(p["severity"] == "red" for p in ps) else "amber"
    return sev, f"Problems: {len(ps)} — " + " · ".join(parts)


def blocked_ids(data):
    return [p["step"] for p in (data or {}).get("problems") or [] if p["kind"] == "blocked" and p["step"]]


# ---------------------------------------------------------------------------------------------- CLI

class _Usage(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _Usage(message)


def main(argv=None):
    common.utf8_stdio()
    p = _Parser(prog="problems.py", description="The current problems of a platform's Loopster (FEATURES § 14.6).")
    p.add_argument("--repo", default=None, help="the platform's repository (its loopster/ is read)")
    p.add_argument("--loop-dir", default=None, help="the Loopster directory itself")
    p.add_argument("--json", action="store_true")
    p.add_argument("--now", type=int, default=None, help=argparse.SUPPRESS)
    try:
        a = p.parse_args(argv)
        if a.repo and a.loop_dir:
            raise _Usage("--repo and --loop-dir exclude each other")
        loop_dir = a.loop_dir or os.path.join(a.repo or ".", "loopster")
        if not os.path.isdir(loop_dir) or not os.access(loop_dir, os.R_OK | os.X_OK):
            sys.stderr.write(f"problems.py: cannot read the Loopster directory {loop_dir}\n")
            return common.INTERNAL
        data = build(loop_dir, now=a.now)
        if a.json:
            sys.stdout.write(json.dumps(data, ensure_ascii=False) + "\n")
        else:
            sys.stdout.write(render(data, _conf(loop_dir, "LOOPSTER_TZ") or "", a.now))
        return common.OK
    except _Usage as e:
        sys.stderr.write(f"problems.py: {e}\n")
        return common.USAGE
    except Exception as e:   # noqa: BLE001 — § 0.2: a crash is exit 4, never a traceback
        sys.stderr.write(f"problems.py: internal error: {e}\n")
        return common.INTERNAL


if __name__ == "__main__":
    sys.exit(main())
