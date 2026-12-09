#!/usr/bin/env python3
"""Loopster web dashboard: the tree model of one platform (PLAN § 3).

build_tree(loop_dir) -> {"prefix", "programs": [program…]}; programs in run order: archived (archive/ dir names
sorted), the active one (TASKS.md), queued (queue/*.md sorted). Each program: key (unique within the platform:
"a:<archive dir>", "active:<slug>", "q:<queue file without .md>"), slug, state (done | active | queued), title,
figures, phases. A phase is a "## " section (status.py HEADER_SECTIONS excluded): key "<program key>#<n>",
name, context (its "Context:" line), steps. A step key is "<program key>/<step id>", so ids that repeat across
programs stay apart; metrics are joined per program (its own metrics.jsonl filtered by its slug).

Steps are parsed by status.py parse_tasks + annotate (no parallel parser). Read-only: writes no file.

Logs and commits (S004): git_commits / program_windows / map_commits (commit subjects "[Sxxx]" -> step keys, by
program time window), progress_entries (PROGRESS.md entries per step id), owner_queue (owner-queue "- " lines),
read_log / LogTail / last_events (loopster.log runner lines -> typed events, PLAN § 5).

Aggregates (S005, PLAN § 9): aggregates(tree, loop_dir) -> running program and build averages (overall, per phase,
per model · effort: mean/median actual vs expected secs, ratio) and chart series.
"""
import calendar
import os
import re
import subprocess
import sys
import time

sys.dont_write_bytecode = True  # never leave __pycache__ in a kit or platform folder
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if KIT not in sys.path:
    sys.path.insert(0, KIT)
import metrics as lm  # noqa: E402
from engine.common import split_log_suffixes, rung_agent  # noqa: E402
from engine import aliases, attempts as ATT, nesting, worktime  # noqa: E402
import status as S  # noqa: E402
from dashboard import title_of  # noqa: E402

STEP_STATES = ("done", "running", "pending", "deferred")


def _read_lines(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()
    except OSError:
        return []


def phases_of(path):
    """The "## " sections of a TASKS file that hold steps, in file order: [(name, context or None)].
    Header sections (status.py HEADER_SECTIONS) are left out, as parse_tasks leaves them out."""
    out = []
    for line in _read_lines(path):
        h = re.match(r"^##\s+(.*)$", line)
        if h:
            name = h.group(1).strip()
            out.append([name, None] if name.lower() not in S.HEADER_SECTIONS else None)
            continue
        if out and out[-1] is not None and out[-1][1] is None:
            c = re.match(r"^Context:\s*(.*)$", line)
            if c:
                out[-1][1] = c.group(1).strip()
    return [tuple(p) for p in out if p is not None]


def _step_row(key, st, recs, running, times=None, run_started=None, prov=None):
    rs = [r for r in recs if r.get("step") == st["id"]]
    prov = (prov or {}).get(st["id"]) or {"provider": None, "providers": []}   # FEATURES § 23.6 (4.10)
    tag = st["tag"]
    if st["done"]:
        state = "done"
    elif st.get("deferred"):
        state = "deferred"
    elif running:
        state = "running"
    else:
        state = "pending"
    starts = [S.to_int(r.get("started")) for r in rs if S.to_int(r.get("started"))]
    ends = [S.to_int(r.get("ended")) for r in rs if S.to_int(r.get("ended"))]
    started, finished = run_times(times, st["done"], starts)   # OWNER-UX § 2: the page formats both
    return {
        "key": "%s/%s" % (key, st["id"]), "id": st["id"], "title": st["title"], "full_title": st["full_title"],
        "name": st["name"], "state": state,
        "tag": {"rung": tag.get("rung"), "est": lm.parse_duration(tag.get("est")), "tok": lm.parse_tokens(tag.get("tok"))},
        "rung": st["rung"], "est_secs": st["est_secs"], "est_tokens": st["est_tokens"], "est_src": st["est_src"],
        "attempts": st["attempts"], "rungs_tried": list(st["rungs_tried"]), "final_rung": st["final_rung"],
        "secs": st["secs"], "tokens": st["tokens"], "cost": st["cost"], "tracked": st["tracked"],
        "outcome": rs[-1].get("outcome") if rs else None, "base_context_median": st["base_context_median"],
        "continues": st["continues"], "verify": lm.verify_marks(rs), "started": started, "ended": max(ends) if ends else None,
        "finished": finished,
        # OWNER-UX § 6i: the running attempt's start (the page adds now - start to this step and its ancestors)
        # and each attempt's [start, end] that counted as work (the wall-clock span of parallel steps)
        "run_started": run_started if running else None,
        "spans": [[S.to_int(r.get("started")), S.to_int(r.get("ended"))] for r in rs
                  if S.to_int(r.get("started")) and S.work_secs(r)] +
                 ([[run_started, None]] if running and run_started else []),
        "rw": st.get("rw"),
        "tests": st.get("tests"), "tests_from": st.get("tests_from"), "tests_default": st.get("tests_default"),
        "provider": prov["provider"], "providers": prov["providers"],
        **({"maker": prov["maker"]} if prov.get("maker") else {}),   # 4.11 S026: "OpenRouter · Anthropic" on the badge
    }


def _program(loop_dir, key, slug, state, tasks_path, recs, cal, drung, prefix, current=None, vrecs=(), rw=None, rw_pending=False,
             times=None):
    """One program: phases with annotated steps and its figures. `current` = (step id, rung) of the running
    attempt, or a list of them in parallel mode (active program, runner active), else None. `vrecs` = its verifier-session records (kind: verify,
    FEATURES § 2.5): in tokens_total and cost only, never in attempts, pace or the token ratio. `rw` = the
    reading and working fields by attempt key (FEATURES § 17.3; `rw_pending`: an attempt it lacks is not read
    yet): each step, phase and the figures carry the § 17.4 level `rw`."""
    _, steps = S.parse_tasks(tasks_path)
    S.annotate(loop_dir, steps, recs, cal, drung, rw, rw_pending)
    if hasattr(S, "annotate_tests"):   # OWNER-UX § 6n.1 (4.7 S008c): effective tests level, its source, the default
        S.annotate_tests(loop_dir, slug, steps, recs)
    runs = list(current) if isinstance(current, list) else ([current] if current else [])
    run_ids = {c[0] for c in runs}
    run_start = {c[0]: c[2] for c in runs if len(c) > 2 and c[2]}
    for sid, rung in (c[:2] for c in runs):
        for st in steps:
            if rung and st["id"] == sid and rung not in st["rungs_tried"]:
                st["rungs_tried"].append(rung)
    # FEATURES § 23.6: the finishing attempt's provider and every attempt's identity per step (status.py's helper)
    prov = S.provider_fields(loop_dir, recs, (), {sid: {"rung": rung, "agent": rung_agent(rung)} for sid, rung in
                                                  (c[:2] for c in runs) if sid})["steps"] if hasattr(S, "provider_fields") else {}
    phases = [{"key": "%s#%d" % (key, i), "name": n, "context": c, "steps": []} for i, (n, c) in enumerate(phases_of(tasks_path))]
    loose = None  # steps above the first phase heading
    i = 0
    for st in steps:
        # sections are visited in file order: take the next phase (from the current one) with the step's name
        j = next((k for k in range(i, len(phases)) if phases[k]["name"] == st["section"]), None)
        if j is None:
            if loose is None:
                loose = {"key": "%s#-" % key, "name": st["section"] or "", "context": None, "steps": []}
            loose["steps"].append(_step_row(key, st, recs, False, (times or {}).get((slug, st["id"])), prov=prov))
            continue
        i = j
        phases[j]["steps"].append(_step_row(key, st, recs, st["id"] in run_ids and not st["done"],
                                            (times or {}).get((slug, st["id"])), run_start.get(st["id"]), prov))
    phases = ([loose] if loose else []) + [p for p in phases if p["steps"]]
    par = nesting.parents(st["id"] for st in steps)   # OWNER-UX § 6h: display nesting, same rule as nest.js
    for ph in phases:
        for row in ph["steps"]:
            row["parent"] = par.get(row["id"])
        ph["rw"] = lm.rw_merge(s["rw"] for s in ph["steps"])
    e_s, a_s, e_t, a_t = S.pace_of(steps)
    left = [s for s in steps if not s["done"] and not s.get("deferred")]
    costs = [s["cost"] for s in steps if s["cost"] is not None]
    costs += [lm.cost_usd(r) or 0.0 for r in vrecs]
    actual_tokens = sum(s["tokens"] or 0 for s in steps if s["tokens"] is not None)
    verify_tokens = sum(S.num(r.get("tokens_total")) for r in vrecs)
    figures = {
        "steps_total": len(steps), "steps_done": sum(1 for s in steps if s["done"]),
        "steps_deferred": sum(1 for s in steps if s.get("deferred")), "steps_left": len(left),
        "expected_secs": sum(s["est_secs"] or 0 for s in steps), "expected_tokens": sum(s["est_tokens"] or 0 for s in steps),
        "expected_secs_left": sum(s["est_secs"] or 0 for s in left), "expected_tokens_left": sum(s["est_tokens"] or 0 for s in left),
        "actual_secs": sum(s["secs"] or 0 for s in steps if s["tracked"]),
        "actual_tokens": actual_tokens, "verify_tokens": verify_tokens, "tokens_total": actual_tokens + verify_tokens,
        "cost": sum(costs) if costs else None,
        "pace": (e_s / a_s) if a_s else None, "token_ratio": (a_t / e_t) if e_t else None,
        "rw": lm.rw_merge(ph["rw"] for ph in phases),
    }
    # OWNER-UX § 6i: finished work by the one rule (engine/worktime.py; no live part) and its wall-clock span
    rows = [r for ph in phases for r in ph["steps"]]
    figures["work_secs"] = worktime.program([{"id": r["id"], "topic": 0, "secs": r["secs"]} for r in rows])["program"]
    figures["wall_secs"] = worktime.wall([sp for r in rows for sp in r["spans"] if sp[1]])
    out = {"key": key, "slug": slug, "state": state, "title": title_of(slug or "", prefix),
           "figures": figures, "phases": phases}
    if _has_brief(loop_dir, slug, state, tasks_path):   # FEATURES § 15.5: the panel's "Brief" button
        out["brief"] = True
    return out


def _has_brief(loop_dir, slug, state, tasks_path):
    """A program's brief exists: the active program's `Brief:` line (its file present), a queued program's
    loopster/queue/briefs/<slug>.md, an archived program's brief.md (FEATURES § 15.1). No brief: no key at all."""
    if state == "queued":
        return bool(slug) and os.path.isfile(os.path.join(loop_dir, "queue", "briefs", slug + ".md"))
    if state != "active":
        return os.path.isfile(os.path.join(os.path.dirname(tasks_path), "brief.md"))
    try:
        with open(tasks_path, encoding="utf-8", errors="replace") as f:
            for ln in f:
                if ln.startswith("Brief: `"):
                    rel = ln[len("Brief: `"):].split("`")[0]
                    return bool(rel) and ".." not in rel.split("/") and not os.path.isabs(rel) and \
                        os.path.isfile(os.path.join(os.path.dirname(os.path.abspath(loop_dir)), rel))
                if ln.startswith("- [") or ln.startswith("## "):
                    return False
    except OSError:
        pass
    return False


def _program_records(path, slug):
    """(attempt records, kind: verify records) of the program `slug` in one metrics file."""
    spend = [r for r in lm.load_spend([path]) if r.get("program") == slug]
    return [r for r in spend if not r.get("kind")], [r for r in spend if r.get("kind")]


def build_tree(loop_dir, runner_active=None, now=None, rw=None):
    """The whole tree of the loop in `loop_dir` (read-only). `runner_active` (bool) skips the lib.sh probe;
    `now` is accepted for symmetry with status.collect (the tree has no time-dependent field yet); `rw` = the
    reading and working fields by attempt key (server.py Platform.readwork; None = metrics lines and sidecar)."""
    all_hist = lm.load_records(lm.history_files(loop_dir))
    cal = lm.calibration(loop_dir, all_hist)
    drung = S.default_rung(loop_dir)
    rw, rwp = (lm.load_sidecar(loop_dir), False) if rw is None else (rw, True)
    active_slug, active_steps = S.parse_tasks(os.path.join(loop_dir, "TASKS.md"))
    has_active = bool(active_steps)
    prefix = active_slug.split("-", 1)[0] + "-" if has_active and active_slug and "-" in active_slug else ""
    programs = []
    times = step_times(loop_dir)   # OWNER-UX § 2: finish and run-start times from loopster.log

    arch = os.path.join(loop_dir, "archive")
    for name in sorted(os.listdir(arch)) if os.path.isdir(arch) else []:
        d = os.path.join(arch, name)
        if not os.path.isdir(d):
            continue
        tp = os.path.join(d, "TASKS.md")
        slug = S.archive_slug(d, S.parse_tasks(tp)[0])
        recs, vrecs = _program_records(os.path.join(d, "metrics.jsonl"), slug)
        programs.append(_program(loop_dir, "a:" + name, slug, "done", tp, recs, cal, drung, prefix, vrecs=vrecs, rw=rw, rw_pending=rwp,
                                 times=times))

    if has_active:
        active = bool(runner_active) if runner_active is not None else S.runner_active(loop_dir)
        current = [(k.get("step"), k.get("rung"), S.to_int(k.get("started"))) for k in (S.running_kvs(loop_dir) if active else [])
                   if k.get("program") == active_slug] or None
        recs, vrecs = _program_records(os.path.join(loop_dir, "metrics.jsonl"), active_slug)
        programs.append(_program(loop_dir, "active:%s" % active_slug, active_slug, "active",
                                 os.path.join(loop_dir, "TASKS.md"), recs, cal, drung, prefix, current, vrecs, rw, rwp, times=times))

    qdir = os.path.join(loop_dir, "queue")
    for name in sorted(os.listdir(qdir)) if os.path.isdir(qdir) else []:
        if not name.endswith(".md"):
            continue
        tp = os.path.join(qdir, name)
        slug = S.parse_tasks(tp)[0] or re.sub(r"^\d{14}-|\.md$", "", name)
        programs.append(_program(loop_dir, "q:" + name[:-3], slug, "queued", tp, [], cal, drung, prefix, rw=rw, rw_pending=rwp))
    return {"prefix": prefix, "programs": programs, "next_scheduled": S.next_scheduled(loop_dir)}


def count_build(tree, prefix=None):
    """Programs and steps of the build as status.py `build` counts them: archived programs whose slug starts
    with `prefix` (default: the tree's), plus the active and every queued program."""
    prefix = tree["prefix"] if prefix is None else prefix
    progs = [p for p in tree["programs"] if p["state"] != "done" or S.in_build(p["slug"], prefix)]
    return {"programs_total": len(progs), "steps_total": sum(p["figures"]["steps_total"] for p in progs)}


# ---------------------------------------------------------------- commits (PLAN § 3, "Commits -> programs")

_GIT_CACHE = {}  # realpath(repo) -> (HEAD id, commits)
_START_RE = re.compile(r"^chore\((?:loopster|loop)\): start program (\S+)\s*$")  # names: old (4.x commit scope read until 5.0)
_ARCHIVE_RE = re.compile(r"^chore\((?:loopster|loop)\): archive (?:finished )?program (\S+)")  # names: old (4.x commit scope read until 5.0)
_STEP_SUBJ_RE = (re.compile(r"\[(S\d+[0-9a-z]*)\]\s*$"),
                 re.compile(r"^chore\((?:loopster|loop)\): (?:continue|handoff) (S\d+[0-9a-z]*)\b"))  # names: old
ARCHIVE_SLACK = 3600  # an archived program with no end commit ends at its archive dir time + 1 h


def _git(repo, *args):
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")  # read-only: never refresh the index of a platform
    try:
        r = subprocess.run(["git", "-C", repo] + list(args), capture_output=True, text=True, timeout=10, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def git_commits(repo):
    """[(short sha, commit epoch, subject)] newest first: one `git log` pass, cached by the HEAD commit id."""
    head = (_git(repo, "rev-parse", "HEAD") or "").strip()
    if not head:
        return []
    key = os.path.realpath(repo)
    hit = _GIT_CACHE.get(key)
    if hit and hit[0] == head:
        return hit[1]
    out = _git(repo, "log", "--format=%h%x09%ct%x09%s") or ""
    commits = []
    for line in out.splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3 and parts[1].isdigit():
            commits.append((parts[0], int(parts[1]), parts[2]))
    _GIT_CACHE[key] = (head, commits)
    return commits


def _archive_time(key):
    m = re.match(r"^a:(\d{8}-\d{4})", key)
    if not m:
        return None
    try:
        return calendar.timegm(time.strptime(m.group(1), "%Y%m%d-%H%M"))
    except ValueError:
        return None


def program_windows(commits, programs):
    """{program key: (start epoch | None, end epoch | None)} for the archived and active programs (queued ones
    have not run). Each "start program <slug>" commit opens a window; it ends at that slug's next archive commit
    before the next start, else at the next start, else (archived) the archive dir time + 1 h, else open. Windows
    go to the programs with that slug in run order, newest window to newest program (older ones may be gone)."""
    chron = sorted(commits, key=lambda c: c[1])
    starts = [(t, m.group(1)) for _, t, s in chron for m in [_START_RE.match(s)] if m]
    archives = [(t, m.group(1)) for _, t, s in chron for m in [_ARCHIVE_RE.match(s)] if m]
    by_slug = {}
    for i, (t, slug) in enumerate(starts):
        nxt = starts[i + 1][0] if i + 1 < len(starts) else None
        end = next((at for at, aslug in archives if aslug == slug and at >= t and (nxt is None or at <= nxt)), nxt)
        by_slug.setdefault(slug, []).append([t, end])
    ran = [p for p in programs if p["state"] in ("done", "active")]
    pairs = {}
    for slug in {p["slug"] for p in ran}:
        ps = [p for p in ran if p["slug"] == slug]
        ws = by_slug.get(slug, [])
        for p, w in zip(reversed(ps), reversed(ws)):
            pairs[p["key"]] = w
    out, prev_end = {}, None
    for p in ran:
        w = pairs.get(p["key"])
        start, end = (w[0], w[1]) if w else (prev_end, None)
        if p["state"] == "active":
            end = None
        elif end is None or not w:
            at = _archive_time(p["key"])
            end = at + ARCHIVE_SLACK if at is not None else end
        out[p["key"]] = (start, end)
        prev_end = end
    return out


def commit_step_id(subject):
    for rx in _STEP_SUBJ_RE:
        m = rx.search(subject)
        if m:
            return m.group(1)
    return None


def map_commits(commits, programs, windows=None):
    """{step key: [{"sha", "t", "subject"}] oldest first}: a commit naming a step id maps to the program whose
    window holds its time (the latest-starting one), then to that program's step with that id. Commits outside
    every window, or naming a step the program does not have, stay unmapped."""
    windows = program_windows(commits, programs) if windows is None else windows
    ids = {p["key"]: {st["id"] for ph in p["phases"] for st in ph["steps"]} for p in programs}
    order = sorted(windows.items(), key=lambda kv: -1 if kv[1][0] is None else kv[1][0], reverse=True)
    out = {}
    for sha, t, subj in sorted(commits, key=lambda c: c[1]):
        sid = commit_step_id(subj)
        if not sid:
            continue
        for key, (start, end) in order:
            if (start is None or start <= t) and (end is None or t <= end):
                if sid in ids.get(key, ()):
                    out.setdefault("%s/%s" % (key, sid), []).append({"sha": sha, "t": t, "subject": subj})
                break
    return out


# ---------------------------------------------------------------- PROGRESS entries and owner queue

_ENTRY_RE = re.compile(r"^###\s+(\S+)\s+—\s+([A-Z][A-Z _]*?)\s+—\s+(.+?)\s*$")


def progress_entries(path):
    """{step id: [{"status", "time", "text"}] in file order} from a PROGRESS.md (fenced blocks skipped). The
    text is the entry body without its heading, trailing blank lines dropped."""
    out, cur, fence = {}, None, False
    for line in _read_lines(path):
        if line.startswith("```"):
            fence = not fence
            continue
        if fence:
            continue
        m = _ENTRY_RE.match(line)
        if m:
            cur = {"status": m.group(2), "time": m.group(3), "lines": []}
            out.setdefault(m.group(1), []).append(cur)
        elif line.startswith("#") or line.strip() == "---":
            cur = None
        elif cur is not None:
            cur["lines"].append(line)
    for entries in out.values():
        for e in entries:
            e["text"] = "\n".join(e.pop("lines")).strip("\n")
    return out


def program_progress(loop_dir, program):
    """PROGRESS entries of one program, keyed by step key: active -> loopster/PROGRESS.md, archived ->
    archive/<dir>/PROGRESS.md, queued -> none."""
    key = program["key"]
    if key.startswith("a:"):
        path = os.path.join(loop_dir, "archive", key[2:], "PROGRESS.md")
    elif program["state"] == "active":
        path = os.path.join(loop_dir, "PROGRESS.md")
    else:
        return {}
    return {"%s/%s" % (key, sid): e for sid, e in progress_entries(path).items()}


def owner_queue_path(loop_dir):
    """The owner-queue file: LOOPSTER_OWNER_QUEUE of loopster/models.conf (relative to the repository root), default
    loopster/OWNER_QUEUE.md. The server's own environment is never used: it belongs to another repository."""
    rel = S._conf(loop_dir, "LOOPSTER_OWNER_QUEUE") or S._conf(loop_dir, aliases.setting_old("LOOPSTER_OWNER_QUEUE")) or ""
    if not rel or "$" in rel:  # the platform's own folder: loopster/, or a 4.x loop/ until it migrates (RENAME.md § 5)  names: old
        rel = os.path.basename(os.path.normpath(loop_dir)) + "/OWNER_QUEUE.md"
    root = os.path.dirname(os.path.abspath(loop_dir))
    return rel if os.path.isabs(rel) else os.path.join(root, rel)


def owner_queue(loop_dir):
    """The owner-queue lines ("- " lines, as lib.sh counts them)."""
    return [l for l in _read_lines(owner_queue_path(loop_dir)) if l.startswith("- ")]


# ---------------------------------------------------------------- loopster.log events (PLAN § 5)

_LINE_RE = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) UTC\] (.*)$")
_SID = r"(S\d+[0-9a-z]*)"
# (type, regex); the first match wins. Named groups: step, program.
_EVENTS = [
    ("iteration_start", r"^--- iteration \d+ \[(?P<program>[^\]]+)\]: step (?P<step>\S+)"),
    ("iteration_end", r"^iteration \d+ (?:finished in|: claude exited|hit the)|^iteration \d+: "),
    ("step_done", r"^step done: (?P<step>\S+) \[(?P<program>[^\]]+)\]"),
    ("escalation", r"^step (?P<step>\S+) not finished on .*escalates"),
    ("fable_fallback", r"^Fable usage limit reached at step (?P<step>[^;\s]+)"),
    ("usage_wait", r"^account usage limit reached;(?:.* retrying step (?P<step>[^\s(]+))?"),
    ("env_fault", r"^environment (?:fault|probe passed)(?: \((?P<step>" + _SID + r")?)?"),
    ("stuck", r"^step (?P<step>\S+) stuck \("),
    ("deferred", r"^deferred: (?P<step>\S+)"),
    ("stop", r"^(?:stop requested|=== (?:Loopster|loop) end|Stalled |No unchecked steps and no queued program|MAX_ITERATIONS="  # names: old (4.x `=== loop end` read until 5.0)
             r"|usage limit still in force|ERROR: |Worker reported LOOPSTER_BLOCKED)"),
    ("loop_start", r"^=== (?:Loopster|loop) start"),  # S020 log words; names: old until 5.0
    ("program_started", r"^started program (?P<program>\S+)"),
    ("program_archived", r"^archived program (?P<program>\S+)"),
    ("program_queued", r"^queued program (?P<program>\S+)"),
    ("trial", r"^trial(?: stopped)?: (?P<step>" + _SID + r")?"),
    ("continue", r"^continue: (?P<step>\S+)"),
    ("no_progress", r"^no progress this iteration"),
    # FEATURES § 14.5: blocked steps, skip-ahead and the connection check (kit 4.2)
    ("blocked", r"^blocked: (?P<step>" + _SID + r") "),
    ("blocked_check", r"^blocked check: (?P<step>" + _SID + r")"),
    ("unblocked", r"^unblocked: (?P<step>" + _SID + r")"),
    ("skip_ahead", r"^skip ahead: (?P<step>" + _SID + r")"),
    ("waiting_blocked", r"^waiting on blocked: (?P<step>" + _SID + r")"),
    ("unpark", r"^unpark(?: conflict)?: (?P<step>" + _SID + r")"),
    ("park_failed", r"^park failed: (?P<step>" + _SID + r")"),
    ("same_fault", r"^same fault: (?P<step>" + _SID + r")"),
    ("connection", r"^connection: (?:down|back)"),
    # FEATURES § 18.3 (kit 4.7): the repeat guard and learned pitfalls; `pitfalls: …; skipped` and
    # `repeat guard: …; off` stay plain lines (the log said `loop guard` before 4.9; names: old until 5.0)
    ("looping", r"^(?:repeat|loop) guard: (?P<step>" + _SID + r") (?:looping|repeating|ending the attempt) \("),  # names: old (4.x `loop guard:` read until 5.0)
    ("pitfall_learned", r"^pitfall learned: k-pit-"),
    ("pitfall_dropped", r"^pitfall dropped: k-pit-"),
]
_EVENTS = [(t, re.compile(rx)) for t, rx in _EVENTS]
_ACTIVE_RE = re.compile(r"^active program: (\S+)")
_WORKER_BEGIN = "----- worker output"
_WORKER_END = "----- end worker output"


def parse_log_line(line, program=None):
    """One runner line -> {"t", "type", "step", "program", "text"} or None (untimestamped worker output).
    `program` is the program known from earlier lines; it fills events that name none."""
    m = _LINE_RE.match(line)
    if not m:
        return None
    text = m.group(2)
    ev = {"t": calendar.timegm(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")), "type": "other",
          "step": None, "program": program, "text": text}
    core, sfx = split_log_suffixes(text)   # FEATURES § 11.2 rule 2: " · worker=w<n>" off before the 3.x patterns
    if sfx.get("worker"):
        ev["worker"] = sfx["worker"]
    if sfx.get("agent"):
        ev["agent"] = sfx["agent"]
    a = _ACTIVE_RE.match(core)
    if a:
        ev["program"] = a.group(1)
        return ev
    for typ, rx in _EVENTS:
        mm = rx.match(core)
        if mm:
            ev["type"] = typ
            g = mm.groupdict()
            if g.get("step"):
                ev["step"] = g["step"].rstrip(".,;:")
            if g.get("program"):
                ev["program"] = g["program"]
            break
    return ev


class LogTail:
    """Offset-based tail of a loopster.log: poll() returns the typed events of the complete lines added since the
    last poll. A partial last line waits for its newline; a shrunk file (rotated, rewritten) starts again at 0.
    Worker output blocks are skipped; the program carries over from earlier lines."""

    def __init__(self, path, offset=0, max_bytes=8 << 20):
        self.path, self.offset, self.max_bytes = path, offset, max_bytes
        self.program, self.in_worker = None, False

    def poll(self):
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return []
        if size < self.offset:
            self.offset, self.program, self.in_worker = 0, None, False
        if size == self.offset:
            return []
        with open(self.path, "rb") as f:
            f.seek(self.offset)
            data = f.read(min(size - self.offset, self.max_bytes))
        end = data.rfind(b"\n")
        if end < 0:
            return []
        self.offset += end + 1
        return self._events(data[:end + 1].decode("utf-8", "replace").splitlines())

    def _events(self, lines):
        out = []
        for line in lines:
            if line.startswith(_WORKER_BEGIN):
                self.in_worker = True
                continue
            if line.startswith(_WORKER_END):
                self.in_worker = False
                continue
            if self.in_worker:
                continue
            ev = parse_log_line(line, self.program)
            if ev:
                if ev["type"] != "program_queued":  # a queued program is not the running one
                    self.program = ev["program"]
                out.append(ev)
        return out


def read_log(path, offset=0):
    """(events, new offset) of a loopster.log from byte `offset` to its last complete line."""
    t = LogTail(path, offset)
    ev = t.poll()
    return ev, t.offset


_GATE_DONE_RE = re.compile(r"^gate (?:answered|default taken): (" + _SID + r")\b")
_TIMES_CACHE = {}


def step_times(loop_dir):
    """OWNER-UX § 2: {(program, step id): {"finished", "reset"}} from loopster/loopster.log. `finished` = the time of
    the step's last `step done:` line (a runner-ticked gate step: `gate answered:` / `gate default taken:`);
    `reset` = where the step's current run begins: its last `unblocked:` line or an earlier `step done:` (the step
    was done, then undone), whichever is later; None when neither. Cached by the log's size and mtime."""
    path = aliases.log_path(loop_dir)
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (st.st_size, st.st_mtime_ns)
    hit = _TIMES_CACHE.get(path)
    if hit and hit[0] == key:
        return hit[1]
    done, unb = {}, {}
    for ev in read_log(path)[0]:
        typ, sid, prog = ev["type"], ev.get("step"), ev.get("program")
        if typ == "other":
            g = _GATE_DONE_RE.match(ev.get("text") or "")
            typ, sid = ("step_done", g.group(1)) if g else (typ, sid)
        if not sid or not prog:
            continue
        if typ == "step_done":
            done.setdefault((prog, sid), []).append(ev["t"])
        elif typ == "unblocked":
            unb[(prog, sid)] = ev["t"]
    out = {}
    for k in set(done) | set(unb):
        d = done.get(k) or []
        out[k] = {"finished": d[-1] if d else None, "done": d, "unblocked": unb.get(k)}
    if len(_TIMES_CACHE) > 64:
        _TIMES_CACHE.clear()
    _TIMES_CACHE[path] = (key, out)
    return out


def run_times(times, done, starts):
    """(started, finished) of one step from its step_times entry (or None), whether it is ticked, and its
    attempts' start epochs: started = the first attempt of the current run (after the last unblock, or after the
    previous `step done:` when the step was done before), finished only for a ticked step with a log line."""
    t = times or {}
    d = list(t.get("done") or [])
    finished = d[-1] if done and d else None
    prev = d[-2] if done and len(d) > 1 else (d[-1] if not done and d else None)
    bounds = [x for x in (prev, t.get("unblocked")) if x is not None and (finished is None or x <= finished)]
    reset = max(bounds) if bounds else None
    s = sorted(x for x in starts if x)
    cur = [x for x in s if reset is None or x >= reset]
    return (cur[0] if cur else (s[0] if s and reset is None else None)), finished


def last_events(path, n, chunk=256 << 10, keep=None, since=None):
    """The last `n` typed events of a loopster.log, reading back from its end in chunks (never the whole 2 MB file
    unless it needs to). Events whose program is named only earlier in the file than the chunk read keep None.
    `keep(event)` keeps only matching events; with `since` (epoch s) reading stops once a chunk starts before it."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return []
    start = size
    while True:
        start = max(0, start - chunk)
        with open(path, "rb") as f:
            f.seek(start)
            data = f.read(size - start)
        if start > 0:  # drop the partial first line
            data = data[data.find(b"\n") + 1:] if b"\n" in data else b""
        cut = data.rfind(b"\n")
        data = data[:cut + 1] if cut >= 0 else b""
        lines = data.decode("utf-8", "replace").splitlines()
        t = LogTail(path)
        # a chunk that begins inside a worker block: an end marker before any begin marker says so
        b = next((i for i, l in enumerate(lines) if l.startswith(_WORKER_BEGIN)), len(lines))
        e = next((i for i, l in enumerate(lines) if l.startswith(_WORKER_END)), len(lines))
        t.in_worker = start > 0 and e < b
        ev = t._events(lines)
        before = since is not None and any(e.get("t") is not None and e["t"] < since for e in ev)
        if keep is not None:
            ev = [e for e in ev if keep(e)]
        if len(ev) >= n or start == 0 or before:
            return ev[-n:] if n > 0 else []
        chunk *= 2


# ---------------------------------------------------------------- aggregates (PLAN § 9)

def _steps_of(program):
    return [s for ph in program["phases"] for s in ph["steps"]]


def _avg_row(steps):
    """Averages over the done steps of `steps` that have metrics: n, mean/median actual and expected secs,
    their sums, ratio = Σ expected / Σ actual (status.py pace), and the done steps without metrics."""
    done = [s for s in steps if s["state"] == "done"]
    tr = [s for s in done if s["tracked"]]
    act = [s["secs"] or 0 for s in tr]
    est = [s["est_secs"] or 0 for s in tr]
    a, e = sum(act), sum(est)
    return {
        "n": len(tr), "untracked": len(done) - len(tr),
        "mean_secs": a / len(tr) if tr else None, "median_secs": S.statistics.median(act) if tr else None,
        "mean_est_secs": e / len(tr) if tr else None, "median_est_secs": S.statistics.median(est) if tr else None,
        "actual_secs": a, "expected_secs": e, "ratio": (e / a) if a else None,
    }


def _rung_of(s):
    return s["final_rung"] or s["rung"] or "untagged"


def _averages(programs):
    """overall, per phase (phases with done steps) and per model · effort (final rung) over `programs`."""
    steps = [s for p in programs for s in _steps_of(p)]
    per_phase = []
    for p in programs:
        for ph in p["phases"]:
            if any(s["state"] == "done" for s in ph["steps"]):
                per_phase.append(dict(_avg_row(ph["steps"]), key=ph["key"], name=ph["name"], program=p["key"]))
    rungs = sorted({_rung_of(s) for s in steps if s["state"] == "done" and s["tracked"]})
    per_rung = [dict(_avg_row([s for s in steps if s["tracked"] and _rung_of(s) == k]), rung=k) for k in rungs]
    return {"overall": _avg_row(steps), "per_phase": per_phase, "per_rung": per_rung}


def running_program(tree):
    """The active program, else the last archived one, else None."""
    progs = tree["programs"]
    return next((p for p in progs if p["state"] == "active"), None) or \
        next((p for p in reversed(progs) if p["state"] == "done"), None)


def build_programs(tree, prefix=None):
    """The build's programs as status.py counts them (archived with the prefix, the active, every queued)."""
    prefix = tree["prefix"] if prefix is None else prefix
    return [p for p in tree["programs"] if p["state"] != "done" or S.in_build(p["slug"], prefix)]


def _hour_buckets(now, hours):
    last = int(now) // 3600 * 3600
    return list(range(last - (hours - 1) * 3600, last + 1, 3600))


def _hourly(records, now, hours, by=None):
    """{group: {hour start: tokens}} of `records` bucketed by `ended` hour over the last `hours` hours up to now's
    hour; group = by(record), or None for one group."""
    hs = set(_hour_buckets(now, hours))
    out = {}
    for r in records:
        end, tok = S.to_int(r.get("ended")), r.get("tokens_total")
        if end is None or not isinstance(tok, (int, float)):
            continue
        h = end // 3600 * 3600
        if h in hs:
            g = out.setdefault(by(r) if by else None, {})
            g[h] = g.get(h, 0) + tok
    return out


def tokens_per_hour(records, now, hours=48):
    """[[hour start (epoch), tokens]] for the last `hours` hours up to now's hour, records bucketed by `ended`."""
    b = _hourly(records, now, hours).get(None, {})
    return [[h, b.get(h, 0)] for h in _hour_buckets(now, hours)]


def rung_group_key(rung):
    """Sort key of the mix charts (FEATURES § 6.7): grouped by agent (Claude first, then the others by name),
    then by rung."""
    a = rung_agent(rung)
    return (a != "claude", a, rung or "")


def mix_hourly(records, now, hours=48):
    """CHARTS § 3 chart 10: {"hours": [hour start…], "rungs": {rung: [tokens per hour]}} (+ "agents": {rung: agent}
    when another agent ran), records by their own (attempt) rung, grouped by agent, then rung; per hour the rungs
    sum to tokens_per_hour."""
    hs = _hour_buckets(now, hours)
    g = _hourly(records, now, hours, by=lambda r: r.get("rung") or "untagged")
    keys = sorted(g, key=rung_group_key)
    out = {"hours": hs, "rungs": {k: [g[k].get(h, 0) for h in hs] for k in keys}}
    if any(rung_agent(k) != "claude" for k in keys):  # § 11.2 rule 5: Claude-only loops get no new key
        out["agents"] = {k: rung_agent(k) for k in keys}
    return out


# ---- chart series (CHARTS § 3, § 3.1; S005) ----------------------------------------------------------------

HIST_EDGES = [0, 2, 4, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 60, None]  # minutes; None = ∞ (CHARTS § 3.1)
PACE_WINDOW = 10      # rolling pace: last 10 timed done steps
PACE_FIRST = 3        # first rolling point after 3 steps
ACTIVITY_DAYS = 28    # activity heatmap: at most the last 28 days


def step_attempts(loop_dir, program, step_id, rw=None):
    """Step details (FEATURES § 6.7): one row per attempt record of `step_id` in the program's metrics, in file
    order, with its agent (absent = claude), fallback marker, cost (None for cost_source=none) and outcome; and
    its reading and working fields (§ 17.5, `rw` = the web's lookup by attempt key, None = metrics line and
    sidecar), `rw_source` "pending" when the lookup does not hold it yet."""
    path = _metrics_path(loop_dir, program)
    side = lm.load_sidecar(loop_dir) if rw is None else rw
    out = []
    for r in lm.load_records([path]) if path else []:
        if r.get("program") != program.get("slug") or r.get("step") != step_id:
            continue
        cst = lm.cost_usd(r)  # engine/prices.cost_of (FEATURES § 20.2)
        src = (r.get("cost_source") or "reported") if cst is None else (
            "priced" if r.get("cost_source") in ("none", "priced") else (r.get("cost_source") or "reported"))
        ident = ATT.normalise(r)  # FEATURES § 19.3: provider, model id, effort, account and actor per attempt
        out.append({"attempt": S.to_int(r.get("attempt")) or 1, "rung": r.get("rung"),
                    **{k: ident.get(k) for k in ("provider", "maker", "model", "model_id", "effort", "account", "actor")},
                    "agent": r.get("agent") or rung_agent(r.get("rung")), "fallback": r.get("fallback") is True,
                    "outcome": r.get("outcome"), "started": S.to_int(r.get("started")), "ended": S.to_int(r.get("ended")),
                    "secs": r.get("secs"), "tokens": r.get("tokens_total"), "cost_source": src,
                    "cost": cst,
                    "worker": r.get("worker"), "verify": r.get("verify"),
                    # FEATURES § 18.3 (4.7 S018): the loop guard's fields, present only when it fired
                    **{k: r[k] for k in ("guard_nudges", "guard_trigger", "guard_looping", "guard_stop") if k in r}})
        lv = lm.rw_level([r], side, rw is not None)
        out[-1].update({k: lv[k] for k in lm.RW_SUMS + ("read_pct_time", "read_pct_tokens")},
                       rw_source="pending" if lv["rw_pending"] else ((lm.rw_of(r) or side.get(lm.rw_key(r)) or {})
                                                                     .get("rw_source") or "none"))
    return out


def _timed_by_end(steps):
    """Done steps with metrics and an end time, in `ended` order."""
    return sorted((s for s in _timed(steps) if s["ended"]), key=lambda s: s["ended"])


def phase_completion(build):
    """Chart 8: [{key, slug, state, done, left, deferred}] per build program, the active one first."""
    order = [p for p in build if p["state"] == "active"] + [p for p in build if p["state"] != "active"]
    rows = []
    for p in order:
        st = [s["state"] for s in _steps_of(p)]
        rows.append({"key": p["key"], "slug": p["slug"], "state": p["state"], "done": st.count("done"),
                     "left": st.count("pending") + st.count("running"), "deferred": st.count("deferred")})
    return rows


def pace_rolling(steps, window=PACE_WINDOW, first=PACE_FIRST):
    """Chart 9: [[ended, Σ expected ÷ Σ actual of the last `window` timed done steps]] (status.py pace on the
    window), from the `first`-th step on."""
    t = _timed_by_end(steps)
    out = []
    for i in range(first - 1, len(t)):
        p = _pace(t[max(0, i + 1 - window):i + 1])
        if p is not None:
            out.append([t[i]["ended"], p])
    return out


def cost_by_rung(records, slugs):
    """Chart 11: [{rung, cost, steps}] over the metrics records of the programs `slugs`, each attempt under its
    own rung (like status.py's per-rung table); steps = done rows of that rung. Folding small slices is the page's."""
    by = {}
    for r in records:
        if r.get("program") not in slugs:
            continue
        g = by.setdefault(r.get("rung") or "untagged", {"cost": 0.0, "steps": 0})
        g["cost"] += lm.cost_usd(r) or 0.0
        g["steps"] += r.get("outcome") in lm.DONE_OUTCOMES
    return [{"rung": k, "cost": by[k]["cost"], "steps": by[k]["steps"]} for k in sorted(by)]


def step_scatter(steps):
    """Chart 12: [{key, id, rung, est_secs, secs, tokens}] per timed done step with both times (log-log)."""
    return [{"key": s["key"], "id": s["id"], "rung": _rung_of(s), "est_secs": s["est_secs"], "secs": s["secs"],
             "tokens": s["tokens"]} for s in _timed_by_end(steps) if s["secs"] and s["est_secs"]]


def duration_hist(steps):
    """Chart 13: {"edges": HIST_EDGES (minutes), "rungs": {rung: [count per bin]}}; secs in [edge_i, edge_i+1)."""
    n = len(HIST_EDGES) - 1
    rungs = {}
    for s in _timed(steps):
        if s["secs"] is None:
            continue
        m = s["secs"] / 60.0
        i = next(i for i in range(n) if HIST_EDGES[i + 1] is None or m < HIST_EDGES[i + 1])
        rungs.setdefault(_rung_of(s), [0] * n)[i] += 1
    return {"edges": list(HIST_EDGES), "rungs": rungs}


def tokens_cumulative(steps):
    """Chart 22: [[ended, Σ actual tokens, Σ expected tokens]] over the timed done steps in `ended` order."""
    out, a, e = [], 0, 0
    for s in _timed_by_end(steps):
        a += s["tokens"] or 0
        e += s["est_tokens"] or 0
        out.append([s["ended"], a, e])
    return out


def activity(steps, now, days=ACTIVITY_DAYS):
    """Chart 26: [[UTC day start (epoch), UTC hour 0-23, steps done]] for the non-empty cells of the last `days`
    days up to now's day, by `ended`. The page shifts the cells to the chosen zone (CHARTS § 3.1)."""
    first = (int(now) // 86400 - (days - 1)) * 86400
    cells = {}
    for s in steps:
        if s["state"] != "done" or not s.get("ended") or s["ended"] < first:
            continue
        k = (s["ended"] // 86400 * 86400, s["ended"] % 86400 // 3600)
        cells[k] = cells.get(k, 0) + 1
    return [[d, h, cells[(d, h)]] for d, h in sorted(cells)]


def _bars(rows, cat, label, fields):
    """Column form of status.py table rows for grouped bars: {label: [row[cat]…], field: [row[field]…]}."""
    if not rows:
        return None
    out = {label: [r[cat] for r in rows]}
    out.update({f: [r.get(f) for r in rows] for f in fields})
    return out


def quality_bars(status):
    """Chart 18 from status.py `quality.rows` (None without rows)."""
    rows = ((status or {}).get("quality") or {}).get("rows")
    return _bars(rows, "rung", "rungs", ("done", "retry_rate", "critical_per_10", "important_per_10"))


def trial_bars(status):
    """Chart 19 from status.py `trial.rows` (None without rows)."""
    rows = ((status or {}).get("trial") or {}).get("rows")
    return _bars(rows, "arm", "arms", ("done", "retry_rate", "defects_per_10", "median_tokens", "median_cost"))


def aggregates(tree, loop_dir, now=None, projected_finish=None, prefix=None, records=None, status=None):
    """PLAN § 9: {"running": averages of the running program, "build": averages over the build's programs
    with metrics, "series": chart series}. `projected_finish` = status.py build.projected_finish (else
    estimated here from the build's expected time left and pace); `records` = every metrics record of the
    platform (default: loaded from loop_dir); `status` = the status.py payload (quality and trial bars, else
    None). Seconds throughout. Read-only. The five 3.6 keys keep their shapes; the chart series add the CHARTS § 3 keys."""
    now = int(time.time()) if now is None else int(now)
    run = running_program(tree)
    build = build_programs(tree, prefix)
    with_metrics = [p for p in build if any(s["tracked"] for s in _steps_of(p))]

    running = dict(_averages([run]), program=run["key"], slug=run["slug"]) if run else None
    bavg = dict(_averages(with_metrics), programs=[p["key"] for p in with_metrics])

    bsteps = [s for p in build for s in _steps_of(p)]
    ends = sorted(s["ended"] for s in bsteps if s["state"] == "done" and s["ended"])
    steps_done = [[t, i + 1] for i, t in enumerate(ends)]
    n_done = sum(1 for s in bsteps if s["state"] == "done")
    left = [s for s in bsteps if s["state"] in ("pending", "running")]
    if projected_finish is None and left:
        e, a = bavg["overall"]["expected_secs"], bavg["overall"]["actual_secs"]
        secs_left = sum(s["est_secs"] or 0 for s in left)
        projected_finish = now + int(round(secs_left * a / e if a and e else secs_left))
    projection = [[now, n_done], [int(projected_finish), n_done + len(left)]] if projected_finish and left else []

    if records is None:
        records = lm.load_spend(lm.history_files(loop_dir))  # verifier sessions count in tokens/h, mix, cost
    mix = {}
    for s in bsteps:
        if s["state"] == "done" and s["tracked"]:
            m = mix.setdefault(_rung_of(s), {"rung": _rung_of(s), "steps": 0, "tokens": 0})
            m["steps"] += 1
            m["tokens"] += s["tokens"] or 0
    series = {
        "steps_done": steps_done, "projection": projection,
        "tokens_per_hour": tokens_per_hour(records, now),
        "pace_per_program": [{"key": p["key"], "slug": p["slug"], "state": p["state"], "pace": p["figures"]["pace"],
                              "token_ratio": p["figures"]["token_ratio"]} for p in build if p["figures"]["pace"]],
        "model_mix": [mix[k] for k in sorted(mix, key=rung_group_key)],
        "phase_expected_actual": [{"key": ph["key"], "name": ph["name"], "n": ph["n"], "expected_secs": ph["expected_secs"],
                                   "actual_secs": ph["actual_secs"]} for ph in (running["per_phase"] if running else [])],
        "phase_completion": phase_completion(build),
        "pace_rolling": pace_rolling(bsteps),
        "mix_hourly": mix_hourly(records, now),
        "cost_by_rung": cost_by_rung(records, {p["slug"] for p in build}),
        "step_scatter": step_scatter(bsteps),
        "duration_hist": duration_hist(bsteps),
        "tokens_cumulative": tokens_cumulative(bsteps),
        "activity": activity(bsteps, now),
        "quality_bars": quality_bars(status),
        "trial_bars": trial_bars(status),
    }
    rw = {"project": lm.rw_merge(p["figures"].get("rw") for p in tree["programs"]),   # FEATURES § 17.4
          "build": lm.rw_merge(p["figures"].get("rw") for p in build)}
    return {"running": running, "build": bavg, "series": series, "rw": rw}


# ---- progress series (CHARTS § 4; S003) ------------------------------------------------------------------

SERIES_LEVELS = ("phase", "topic", "step")
SERIES_UNITS = ("steps", "time", "count")
SERIES_NOTE = "Totals cover the steps written so far; steps inserted at run time make them grow."
SLOW_MIN = 3   # a series with fewer timed done steps takes the build's pace (CHARTS § 4.5)
BAND_MIN = 4   # no p25-p75 band with fewer timed done steps


def running_attempts(loop_dir, program):
    """`/api/tree` `running` (FEATURES § 5.7): [{step, worker, rung, started, attempt}] of the program's running
    attempts, oldest first (one per worker in parallel mode; worker None when serial). The caller checks the
    runner is active."""
    return [{"step": k.get("step"), "worker": k.get("worker"), "rung": k.get("rung"),
             "started": S.to_int(k.get("started")), "attempt": S.to_int(k.get("attempt")) or 1}
            for k in S.running_kvs(loop_dir) if k.get("program") == program]


def current_attempt(loop_dir, tree):
    """{"key": step key, "started": epoch} of the running step of the tree (from .state/current), else None."""
    runs = [s for p in tree["programs"] for s in _steps_of(p) if s["state"] == "running"]
    if not runs:
        return None
    kv = S.read_kv(os.path.join(loop_dir, ".state", "current")) or {}
    # parallel mode: .state/current names the oldest running step; take that one, not the first in file order
    run = next((s for s in runs if s["id"] == kv.get("step")), runs[0])
    return {"key": run["key"], "started": S.to_int(kv.get("started"))}


def _timed(steps):
    """Done steps with metrics, as status.pace_of counts them."""
    return [s for s in steps if s["state"] == "done" and s["tracked"]]


def _pace(steps):
    """Σ expected ÷ Σ actual secs of the done steps with metrics (status.pace_of), None without any."""
    e, a, _, _ = S.pace_of([dict(s, done=True) for s in _timed(steps)])
    return (e / a) if a else None


def _stats(steps):
    """(pace or 1.0, (p25, p75) or None) of `steps`: the projection's inputs."""
    return _pace(steps) or 1.0, _quartiles(steps)


def _quartiles(steps):
    """(p25, p75) of the per-step paces est ÷ secs (metrics._p75's method), None under BAND_MIN steps."""
    r = [s["est_secs"] / s["secs"] for s in _timed(steps) if s["secs"] and s["est_secs"]]
    if len(r) < BAND_MIN:
        return None
    q = S.statistics.quantiles(r, n=4, method="inclusive")
    return q[0], q[2]


def _secs_left(left, pace, now, current, build=False):
    """Projected seconds for the `left` steps at `pace`; the running one as status.py `remaining` does:
    max(started + est ÷ pace, now) - now, or with `build` as status.py `build` does: max(est - elapsed, 0) ÷
    pace (S007). `current` None = every left step in full."""
    total = 0.0
    for s in left:
        est = (s["est_secs"] or 0) / pace
        if current and s["key"] == current["key"] and current.get("started"):
            if build:
                est = max((s["est_secs"] or 0) - (now - current["started"]), 0) / pace
            else:
                est = max(current["started"] + est, now) - now
        total += est
    return total


def _unit(unit, steps):
    """(increment of a step, value of a cumulative amount) for `unit` over the series `steps`."""
    if unit == "time":
        tot = sum(s["est_secs"] or 0 for s in steps)
        return (lambda s: s["est_secs"] or 0), (lambda x: 100.0 * x / tot if tot else 0.0)
    if unit == "steps":
        n = len(steps)
        return (lambda s: 1), (lambda x: 100.0 * x / n if n else 0.0)
    return (lambda s: 1), (lambda x: x)


def _series(key, name, kind, state, steps, unit, now, pool, current, start=None, build=False):
    """One cumulative series over `steps` (CHARTS § 4.2-4.6). `pool` = the build's steps, for the pace when
    the series has fewer than SLOW_MIN timed steps, as _stats(build steps); None = always the series' own.
    `start` = the projection's start time (None: now); `build` = project the running step as status.py's
    build does (_secs_left)."""
    inc, val = _unit(unit, steps)
    done = [s for s in steps if s["state"] == "done"]
    untimed = [s for s in done if not s["ended"]]
    timed = sorted((s for s in done if s["ended"]), key=lambda s: s["ended"])
    left = [s for s in steps if s["state"] in ("pending", "running")]
    acc = sum(inc(s) for s in untimed)
    points = []
    for i, s in enumerate(timed):
        acc += inc(s)
        points.append([s["ended"], val(acc), i])
    projection = None
    if left:
        pace, q = _stats(steps) if pool is None or len(_timed(steps)) >= SLOW_MIN else pool
        t0 = now if start is None else start
        cur = current if start is None else None
        end_v = val(acc + sum(inc(s) for s in left))
        projection = {"from": [t0, val(acc)], "to": [t0 + int(round(_secs_left(left, pace, now, cur, build))), end_v],
                      "pace": pace, "band": None}
        if q:
            projection["band"] = {"early": t0 + int(round(_secs_left(left, q[1], now, cur, build))),
                                  "late": t0 + int(round(_secs_left(left, q[0], now, cur, build))),
                                  "p25": q[0], "p75": q[1]}
    # expected pace: from the first step (task order) that has a start, each later non-deferred step its
    # tag's expected secs, end to end; the steps before it are its baseline
    expected = []
    first = next((i for i, s in enumerate(steps) if s["started"]), None)
    if first is not None:
        t, x = steps[first]["started"], sum(inc(s) for s in steps[:first] if s["state"] != "deferred")
        expected.append([t, val(x)])
        for s in steps[first:]:
            if s["state"] == "deferred":
                continue
            t, x = t + (s["est_secs"] or 0), x + inc(s)
            expected.append([t, val(x)])
    return {"key": key, "name": name, "kind": kind, "state": state, "total": len(steps), "done": len(done),
            "deferred": sum(1 for s in steps if s["state"] == "deferred"), "untimed_done": len(untimed),
            "baseline": val(sum(inc(s) for s in untimed)), "points": points, "n_raw": len(points), "exact": True,
            "projection": projection, "expected": expected}


def _program_by_key(tree, key):
    p = next((p for p in tree["programs"] if p["key"] == key), None)
    if p is None:
        raise KeyError(key)
    return p


def series_payload(tree, level, key=None, unit="steps", now=None, current=None):
    """Progress series of one platform (CHARTS § 5.1 without the transport fields), in seconds since the epoch.
    level "phase": one series per program (key "all", default, or "build"); "topic": one per `## ` section of
    program `key`; "step": one series of program `key` or "build", with `steps` [id, title, final rung, secs,
    est secs, attempts] of its timed done steps in `ended` order (points' third field indexes it).
    `current` = current_attempt(). ValueError on a bad level or unit, KeyError on an unknown key."""
    if level not in SERIES_LEVELS:
        raise ValueError("level")
    if unit not in SERIES_UNITS:
        raise ValueError("unit")
    now = int(time.time()) if now is None else int(now)
    build = build_programs(tree)
    pool = _stats([s for p in build for s in _steps_of(p)])
    out = {"level": level, "unit": unit, "now": now, "totals_as_of": now, "note": SERIES_NOTE,
           "running": dict(current) if current else None}
    if level == "phase":
        key = key or "all"
        if key not in ("all", "build"):
            raise KeyError(key)
        progs = tree["programs"] if key == "all" else build
        series, flat = [], []
        active = next((p for p in progs if p["state"] == "active"), None)
        chain, next_queued = now, True
        for p in progs:
            # the active program projects from now; of the queued ones only the next, from the active one's
            # projected finish; archived programs never (their unchecked steps do not run)
            start, project = None, p["state"] == "active"
            if p["state"] == "queued":
                start, project, next_queued = chain, next_queued, False
            s = _series(p["key"], p["slug"], "program", p["state"], _steps_of(p), unit, now, pool, current, start)
            if not project:
                s["projection"] = None
            if p is active and s["projection"]:
                chain = s["projection"]["to"][0]
            if s["points"] or s["projection"] or p is active:
                series.append(s)
            else:
                flat.append({k: s[k] for k in ("key", "name", "state", "total", "done", "baseline")})
        out.update(key=key, series=series, flat=flat)
    elif level == "topic":
        p = _program_by_key(tree, key)
        series, t = [], None
        for ph in p["phases"]:
            # topics run in file order: the first with steps left projects from now, each later one from
            # the previous one's projected finish
            s = _series(ph["key"], ph["name"], "topic", p["state"], ph["steps"], unit, now, pool, current, t)
            if s["projection"]:
                t = s["projection"]["to"][0]
            series.append(s)
        out.update(key=key, series=series)
    else:
        if key == "build":
            progs, name = build, "build"
        else:
            progs = [_program_by_key(tree, key)]
            name = progs[0]["slug"]
        steps = [s for p in progs for s in _steps_of(p)]
        s = _series(key, name, "steps", progs[0]["state"] if key != "build" else "build", steps, unit, now, pool,
                    current, build=key == "build")
        timed = sorted((s for s in steps if s["state"] == "done" and s["ended"]), key=lambda s: s["ended"])
        out.update(key=key, series=[s], steps=[[x["id"], x["title"][:160], x["final_rung"] or x["rung"], x["secs"],
                                               x["est_secs"], x["attempts"]] for x in timed])
    return out


def project_series(tree, pid, name, unit="steps", now=None, current=None):
    """The projects-level series of one platform (CHARTS § 5.2): its build, with status.py's build projection
    ((Σ expected secs left - the running step's elapsed, floor 0) ÷ the build's pace; `current` =
    current_attempt())."""
    if unit not in SERIES_UNITS:
        raise ValueError("unit")
    now = int(time.time()) if now is None else int(now)
    steps = [s for p in build_programs(tree) for s in _steps_of(p)]
    return _series(pid, name, "project", "build", steps, unit, now, None, current, build=True)


# ---------------------------------------------------------------- decimation (CHARTS § 5.5)

def lttb(points, n):
    """Largest-Triangle-Three-Buckets of `points` ([t, value, …], t ascending) down to `n`. It only selects
    raw points (the same objects, in order) and always keeps the first, the last, and the points with the
    smallest and the largest value (each replaces the pick of its bucket). Fewer than n+1 points: unchanged."""
    m = len(points)
    if n >= m:
        return list(points)
    if n <= 2:
        return [points[0], points[-1]][:max(n, 0)] if m else []
    every = (m - 2) / (n - 2)
    keep, a = [0], 0
    for i in range(n - 2):
        lo, hi = int(i * every) + 1, int((i + 1) * every) + 1
        nlo, nhi = hi, min(int((i + 2) * every) + 1, m)
        if nlo >= nhi:
            nlo, nhi = m - 1, m
        ax, ay = points[a][0], points[a][1]
        cx = sum(points[j][0] for j in range(nlo, nhi)) / (nhi - nlo)
        cy = sum(points[j][1] for j in range(nlo, nhi)) / (nhi - nlo)
        best, area = lo, -1.0
        for j in range(lo, hi):
            ar = abs((ax - cx) * (points[j][1] - ay) - (ax - points[j][0]) * (cy - ay))
            if ar > area:
                best, area = j, ar
        keep.append(best)
        a = best
    keep.append(m - 1)
    # the extremes: put each into the slot of its bucket (slot k holds bucket k-1 for 1 <= k <= n-2)
    # (min and max in one bucket: the second is added, one point over n)
    done = set()
    for x in (min(range(m), key=lambda j: points[j][1]), max(range(m), key=lambda j: points[j][1])):
        if x not in keep:
            k = min(max(int((x - 1) // every) + 1, 1), n - 2)
            if keep[k] in done:
                keep.append(x)
            else:
                keep[k] = x
        done.add(x)
    return [points[j] for j in sorted(set(keep))]


def decimate(points, n, lo=None, hi=None):
    """(points, exact, raw count in the window) for one series (CHARTS § 5.5): inside [lo, hi] (None = open)
    every raw point when they fit in `n`, else LTTB to `n`; plus the raw point just outside each edge, so the
    line reaches the plot edges."""
    i0 = 0 if lo is None else next((i for i, p in enumerate(points) if p[0] >= lo), len(points))
    i1 = len(points) if hi is None else next((i for i, p in enumerate(points) if p[0] > hi), len(points))
    inside = points[i0:i1]
    exact = len(inside) <= n
    out = list(inside) if exact else lttb(inside, n)
    if i0 > 0:
        out.insert(0, points[i0 - 1])
    if i1 < len(points):
        out.append(points[i1])
    return out, exact, len(inside)


def decimate_payload(payload, n, lo=None, hi=None):
    """Decimate every series of a series_payload() answer in place (points and the expected-pace line, and
    the folded "others" when present) and add the transport fields points, from and to."""
    for s in payload.get("series", []) + ([payload["others"]] if payload.get("others") else []):
        if s.get("points") is not None:
            s["points"], s["exact"], s["n_raw"] = decimate(s["points"], n, lo, hi)
        if s.get("expected"):
            s["expected"] = decimate(s["expected"], n, lo, hi)[0]
    payload.update(points=n, **{"from": lo, "to": hi})
    return payload


# ---------------------------------------------------------------- waits (CHARTS § 4.8)

# 3.7 gate lines (runner.sh pre_attempt_gate) are untyped "other" events; their kinds come from the text
_GATE = [("hold", re.compile(r"^owner hold(?! expired)")), ("window", re.compile(r"^outside run window")),
         ("slot", re.compile(r"^waiting for a machine slot")), ("guard", re.compile(r"^guard: .*; waiting until"))]
_UNTIL_FULL = re.compile(r"(?:until|next start) (\d{4}-\d\d-\d\d \d\d:\d\d) UTC")
_UNTIL_HM = re.compile(r"\(until (\d\d):(\d\d) UTC\)")
_CLOSE_TYPES = ("iteration_start", "step_done", "loop_start", "program_started", "unblocked")
_CLOSE_TEXT = re.compile(r"^(?:environment probe passed|owner hold expired|machine slot \d+ of \d+ taken|guard: .* cleared)")


def _until(ev):
    """The epoch a wait line names as its end, or None (`until released`, no time)."""
    m = _UNTIL_FULL.search(ev["text"])
    if m:
        return calendar.timegm(time.strptime(m.group(1), "%Y-%m-%d %H:%M"))
    m = _UNTIL_HM.search(ev["text"])
    if m:
        t = ev["t"] - ev["t"] % 86400 + int(m.group(1)) * 3600 + int(m.group(2)) * 60
        return t + 86400 if t < ev["t"] - 60 else t
    return None


def _wait_kind(ev):
    if ev["type"] == "usage_wait":
        return "usage_wait"
    if ev["type"] == "env_fault" and ev["text"].startswith("environment fault"):
        return "env_fault"
    if ev["type"] == "stop":
        return "stopped"
    if ev["type"] == "waiting_blocked":  # FEATURES § 14.4: only blocked steps and their dependents are left
        return "blocked"
    if ev["type"] == "other":
        return next((k for k, rx in _GATE if rx.match(ev["text"])), None)
    return None


def waits(events, now=None, lo=None, hi=None):
    """Wait intervals [{"from", "to", "kind", "text", "until", "open"}] from typed loopster.log events, in time
    order. Kinds: usage_wait, env_fault, hold, window, slot, guard (3.7 gate lines), blocked (waiting on blocked
    steps, 4.2) and stopped (a stop or loop end until the next loop start). A wait ends at the next event that
    shows work again (iteration start, step done, loop start, unblocked, probe passed, hold expired, slot taken, guard cleared), at another wait, or at the
    time it names (`until`), whichever is first; consecutive lines of the same kind merge. An open wait ends
    `now`, or at its until when that is earlier. Only waits overlapping [lo, hi] are returned."""
    now = int(time.time()) if now is None else int(now)
    out, cur = [], None

    def close(t):
        if cur["until"] is not None and cur["until"] < t:
            t = cur["until"]
        cur["to"] = max(t, cur["from"])
        out.append(cur)

    for ev in events:
        kind = _wait_kind(ev)
        if cur is not None:
            if kind == cur["kind"]:
                if kind != "stopped":
                    cur["until"], cur["text"] = _until(ev), ev["text"][:200]
                continue
            if kind or ev["type"] in _CLOSE_TYPES or _CLOSE_TEXT.match(ev["text"]):
                close(ev["t"])
                cur = None
        if kind and cur is None:
            cur = {"from": ev["t"], "to": None, "kind": kind, "text": ev["text"][:200],
                   "until": None if kind == "stopped" else _until(ev), "open": False}
    if cur is not None:
        if cur["until"] is None or cur["until"] >= now:
            cur["open"] = True
        close(now)
    return [w for w in out if (lo is None or w["to"] >= lo) and (hi is None or w["from"] <= hi)]


# ---------------------------------------------------------------- Gantt time line (CHARTS § 5.3)

TIMELINE_CAP = 4000


def _metrics_path(loop_dir, program):
    k = program["key"]
    if k.startswith("a:"):
        return os.path.join(loop_dir, "archive", k[2:], "metrics.jsonl")
    if k.startswith("active:"):
        return os.path.join(loop_dir, "metrics.jsonl")
    return None


def timeline_payload(loop_dir, tree, key, events=None, now=None, lo=None, hi=None, cap=TIMELINE_CAP):
    """Step-attempt intervals for the Gantt (CHARTS § 5.3). key "build": one lane per program of the build;
    a program key: one lane per `## ` topic. attempts [lane, start, end, rung, outcome, attempt n, step id
    (, worker: parallel mode, FEATURES § 5.7)] from the metrics records (started, ended), plus the running attempt (end None, outcome "running"),
    sorted by start; those overlapping [lo, hi]; at most `cap`, newest kept (`capped`); `workers` = the worker
    ids seen (the Gantt's sub-lanes; [] when serial). `events` = the typed
    loopster.log events (None: read loopster/loopster.log). KeyError on an unknown key."""
    now = int(time.time()) if now is None else int(now)
    if key == "build":
        progs = build_programs(tree)
        lanes = [{"key": p["key"], "name": p["slug"]} for p in progs]
        lane_of = {(p["slug"], s["id"]): i for i, p in enumerate(progs) for s in _steps_of(p)}
    else:
        p = _program_by_key(tree, key)
        progs = [p]
        lanes = [{"key": ph["key"], "name": ph["name"]} for ph in p["phases"]]
        lane_of = {(p["slug"], s["id"]): i for i, ph in enumerate(p["phases"]) for s in ph["steps"]}
    rows = []
    for p in progs:
        path = _metrics_path(loop_dir, p)
        for r in lm.load_records([path]) if path else []:
            lane = lane_of.get((r.get("program"), r.get("step")))
            start = S.to_int(r.get("started"))
            if lane is None or not start:
                continue
            rows.append([lane, start, S.to_int(r.get("ended")), r.get("rung"), r.get("outcome"),
                         S.to_int(r.get("attempt")) or 1, r.get("step")] + ([r["worker"]] if r.get("worker") else []))
    run_ids = {s["id"] for p in progs for s in _steps_of(p) if s["state"] == "running"}
    for kv in S.running_kvs(loop_dir) if run_ids else []:
        lane = lane_of.get((kv.get("program"), kv.get("step")))
        if lane is not None and kv.get("step") in run_ids and S.to_int(kv.get("started")):
            rows.append([lane, S.to_int(kv["started"]), None, kv.get("rung"), "running",
                         S.to_int(kv.get("attempt")) or 1, kv["step"]] + ([kv["worker"]] if kv.get("worker") else []))
    rows = [a for a in rows if (lo is None or (a[2] or now) >= lo) and (hi is None or a[1] <= hi)]
    rows.sort(key=lambda a: (a[1], a[6]))
    capped = len(rows) > cap
    if capped:
        rows = rows[-cap:]
    if events is None:
        events = read_log(aliases.log_path(loop_dir))[0]
    return {"key": key, "now": now, "lanes": lanes, "attempts": rows, "capped": capped,
            "workers": sorted({a[7] for a in rows if len(a) > 7}, key=lambda w: (len(w), w)),
            "waits": waits(events, now, lo, hi)}
