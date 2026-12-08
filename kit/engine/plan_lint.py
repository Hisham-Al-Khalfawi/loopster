"""Plan checker (FEATURES § 3, S031): errors block installing, queueing and appending a program; warnings print.

    python3 loopster/engine/plan_lint.py check <steps-file> [--ladder "<rung> …"] [--metrics <metrics.jsonl>]…
                                          [--loop-dir <loop>] [--allow-untagged] [--json]

Errors E1–E13 and warnings W1–W14 as the tables in FEATURES § 3.1 (W9: § 14.1; E8, E9, W10, W11: stage gates,
OWNER-UX § 6.2; W12: a `needs:` item of an unknown kind, OWNER-UX § 6d.2; E10–E13, W13: tiers and the step keys
`vendors:`, `local-only`, `caps:`, FEATURES § 21.6, checked against the platform's `tiers.conf` (--loop-dir) and the
adapters; E11 also asks whether a `vendors:` agent is installed here; W14: an open step's title, its first sentence,
over 70 characters or with a `§`, a backtick, a step id or a path). The open steps' `needs:` items are listed
too (`plan_lint: note S005: needs: bwrap, gh:repo`; --json "needs": [{step, line, needs}]) so the planner can check them
with `loopster doctor --needs <list>` before handing off. A gate step (`{gate}`) needs no Verify: and no rung (E3, E4, W7, W8 do not apply) and is never a
W9 barrier. Only open steps (`- [ ]`) are checked for E3, E4,
E5 and E7 and for the warnings about a single step: done and deferred steps are history and never run again, so a
3.x program keeps linting clean. E1, E2 and E6 look at every step.

--allow-untagged turns E4 into a W8 warning (the 3.x behaviour: the step runs on LOOPSTER_DEFAULT_RUNG); new_program
passes it until the kit's own fixtures carry tags.

Output: `plan_lint: error E3 S005: no 'Verify:' clause`, `plan_lint: warning W2 S012: est 45m above 30m`, then
`plan_lint: <e> errors, <w> warnings`; --json: {"errors": [{id, step, line, msg}], "warnings": […]}.
Exit 0 = no errors, 65 = errors, 2 = usage (a missing file too). Python 3 standard library only."""
import argparse
import json
import os
import re
import statistics
import sys

sys.dont_write_bytecode = True
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import common  # noqa: E402
import gates  # noqa: E402
import needs  # noqa: E402

LADDER = ["haiku-low", "sonnet-medium", "sonnet-high", "sonnet-xhigh", "opus-medium", "opus-high", "opus-xhigh", "fable-high"]
ERRORS_EXIT, USAGE_EXIT = 65, 2
CALIBRATE_MIN = 5
EST_MAX_MIN = 30
TEXT_MAX = 1500

STEPISH_RE = re.compile(r"^- \[[ x~]\] \*\*")
TAG_KEYS = ("rung", "est", "tok", "after")
TAG_START_RE = re.compile(r"\{\s*(?:(?:rung|tier|est|tok|after|needs|tests|vendors|caps)\s*:|par\b|gate\b|local-only\b)")
EST_RE = re.compile(r"^(?=\d)(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$")   # 3.x durations: 12m, 1h30m, 90s
TOK_RE = re.compile(r"^\d+(?:\.\d+)?[kKmMgG]$")
ID_RE = re.compile(r"^S[0-9a-z]+$")
TEST_LEVELS = ("full", "smart", "changed", "fast", "off")    # engine/testlevel.py LEVELS (kept here: no extra import)
INSERTS_RE = re.compile(r"\b(may insert|inserts? (?:\S+ )?steps|insert(?:ing)? (?:follow-up |new |more )?steps|into (?:\S+ )?steps|planning step|"
                        r"insert one (?:\S+ )?step per|steps inserted after)",
                        re.I)
FILES_RE = re.compile(r"\bFiles:\s*(.*?)(?:\bVerify:|$)")
CODE_RE = re.compile(r"`([^`]+)`")
SECTION_T_RE = re.compile(r"^T\d")
# W9 (FEATURES § 14.1): steps that stay barriers on purpose. A step is one when a keyword is among the first
# BARRIER_WORDS words of its text (after refs and tag): "T2 review (first step …)", "Release 4.2.0", "Record: …".
BARRIER_KW_RE = re.compile(r"^(?:review|release|install|record|archive|plan|spec|recon)\b", re.I)
BARRIER_WORDS = 4
LEAD_SKIP_RE = re.compile(r"^(?:\s*(?:\[[^\]]*\]|\{[^}]*\}))*")    # refs and tag before the text
TIER_MAX_RE = re.compile(r"^t[1-6]-(max|ultra)$")
W9_MSG = "no `after:`/`par`: depends on every earlier step, skip-ahead cannot pass it"
# W14 (4.10): the first sentence of a step is its title on the dashboard and in status.py (same split as status.py)
TITLE_MAX = 70
TITLE_SENT_RE = re.compile(r"(?<=[a-z0-9)`])\.\s")
TITLE_STEP_ID_RE = re.compile(r"\bS\d{3}[0-9a-z]*\b")
TITLE_PATH_RE = re.compile(r"(?:^|[\s(])(?:~|\.{1,2})?/[\w.-]"                 # /abs, ./rel, ~/home
                           r"|\b[\w.-]+/[\w.-]+/"                              # a/b/…
                           r"|\b[\w.-]+(?:/[\w.-]+)*\.(?:py|sh|ps1|md|js|mjs|json|ya?ml|toml|conf|txt|html|css|ts|tsx|go|rs|java|rb|sql)\b")


def _unquoted(line):
    """LINE with every `code span` blanked (same length), so prose that quotes `{rung:` is not a tag."""
    return CODE_RE.sub(lambda m: " " * len(m.group(0)), line)


def _tag_text(line):
    """The `{…}` tag of a step line (first brace block outside code spans that starts with a tag key or `par`)."""
    line = _unquoted(line)
    m = TAG_START_RE.search(line)
    if not m:
        return None
    end = line.find("}", m.start())
    return line[m.start() + 1:end] if end >= 0 else None


def _parse_tag(body):
    """(tag dict, list of malformed-value messages)."""
    tag = {"rung": None, "est": None, "tok": None, "par": False, "after": []}
    bad = []
    words = body.split()
    i = 0
    while i < len(words):
        w = words[i]
        key, sep, val = w.partition(":")
        if w == "par":
            tag["par"] = True
        elif w == "gate":
            tag["gate"] = True
        elif w == "local-only":                  # FEATURES § 21.4 step keys
            tag["local_only"] = True
        elif not sep:
            pass                                   # bare words (`pin`, the trial's pinned steps) are not keys
        elif sep and key == "after":
            ids = [x for x in val.split(",") if x]
            while i + 1 < len(words) and re.match(r"^S[0-9a-z]+,?$", words[i + 1]):
                i += 1
                ids += [x for x in words[i].split(",") if x]
            tag["after"] = ids
            bad += [f"after: {x!r} is not a step id" for x in ids if not ID_RE.match(x)]
        elif sep and key == "needs":
            tag["needs"] = needs.parse(val)      # kinds are checked by lint (W12), never an error
        elif sep and key == "tests":             # OWNER-UX § 6n: a step's tests level (engine/testlevel.py)
            tag["tests"] = val
            if val not in TEST_LEVELS:
                bad.append(f"tests:{val} is not one of {', '.join(TEST_LEVELS)}")
        elif sep and key == "tier":
            tag["tier"] = val
        elif sep and key in ("vendors", "caps"):
            tag[key] = [x for x in val.split(",") if x]
            if not tag[key]:
                bad.append(f"{key}: lists nothing")
        elif sep and key in ("rung", "est", "tok"):
            tag[key] = val
            if key == "est" and not EST_RE.match(val):
                bad.append(f"est:{val} is not <minutes>m (or h/s)")
            if key == "tok" and not TOK_RE.match(val):
                bad.append(f"tok:{val} is not <n>[kMG]")
        else:
            bad.append(f"unknown tag word {w!r}")
        i += 1
    return tag, bad


def _tokens(s):
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([kKmMgG])", s or "")
    if not m:
        return None
    return float(m.group(1)) * {"k": 1e3, "m": 1e6, "g": 1e9}[m.group(2).lower()]


def _quartiles(vals):
    q = statistics.quantiles(vals, n=4, method="inclusive")
    return q[0], q[2]


def calibration(records):
    """rung -> {"min": (p25, p75), "tok": (p25, p75) or None} from done attempts; rungs with fewer than 5 are left out."""
    by = {}
    for r in records or []:
        if isinstance(r, dict) and not r.get("kind") and r.get("outcome") == "done" and r.get("rung"):
            by.setdefault(r["rung"], []).append(r)
    cal = {}
    for rung, rows in by.items():
        if len(rows) < CALIBRATE_MIN:
            continue
        mins = [(r.get("secs") or 0) / 60.0 for r in rows]
        toks = [r["tokens_total"] for r in rows if isinstance(r.get("tokens_total"), (int, float)) and r["tokens_total"] > 0]
        cal[rung] = {"min": _quartiles(mins), "tok": _quartiles(toks) if len(toks) >= CALIBRATE_MIN else None}
    return cal


def load_records(paths):
    recs = []
    for p in paths:
        try:
            with open(p, encoding="utf-8") as f:
                for line in f:
                    try:
                        recs.append(json.loads(line))
                    except ValueError:
                        pass
        except OSError:
            pass
    return recs


def history_files(loop_dir):
    files = [os.path.join(loop_dir, "metrics.jsonl")]
    arch = os.path.join(loop_dir, "archive")
    if os.path.isdir(arch):
        files += [os.path.join(arch, d, "metrics.jsonl") for d in sorted(os.listdir(arch))]
    return [f for f in files if os.path.isfile(f)]


def _files_of(line):
    m = FILES_RE.search(line)
    return set(CODE_RE.findall(m.group(1))) if m else set()


def _fmt_tok(n):
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k"


def _stays_barrier(s):
    """True for a step that is a barrier on purpose (FEATURES § 14.1): review, release, install, record, plan and
    step-inserting steps, and a runner-inserted diagnose step `<id>dx` (it inherits `<id>`'s dependencies)."""
    if s.id.endswith("dx") or s.id == "S000r" or INSERTS_RE.search(s.line):
        return True
    rest = LEAD_SKIP_RE.sub("", common.STEP_LINE_RE.sub("", s.line, count=1), count=1)
    lead = [w.strip("`*_\"'") for w in rest.split() if re.search(r"\w", w)][:BARRIER_WORDS]
    return any(BARRIER_KW_RE.match(w) for w in lead)


def _title(line):
    """The step's title: its text without refs and tags, up to the end of the first sentence (status.py's split)."""
    m = common.STEP_LINE_RE.match(line)
    rest = line[m.end():] if m else line
    t = re.sub(r"\{[^{}]*\}", "", rest)
    t = re.sub(r"^\s*(\[[^\]]*\]\s*)+", "", t).strip()
    return TITLE_SENT_RE.split(t, maxsplit=1)[0]


def title_problems(line):
    """What makes a step's title unplain for a non-programmer (W14); [] when it reads well."""
    t, out = _title(line), []
    if len(t) > TITLE_MAX:
        out.append(f"{len(t)} characters (above {TITLE_MAX})")
    if "\u00a7" in t:
        out.append("a \u00a7 reference")
    if "`" in t:
        out.append("a backtick")
    if TITLE_STEP_ID_RE.search(t):
        out.append("a step id")
    if TITLE_PATH_RE.search(t):
        out.append("a path")
    return out


def _lint_gates(text, steps, header_mode, err, warn):
    """E8 gate syntax, E9 `affects:`, W10 a gate that affects no open step, W11 a gate under `Questions: upfront`
    (OWNER-UX § 6.2). Open gates only: a done gate is history."""
    pos = {s.id: i for i, s in enumerate(steps)}
    by_id = {s.id: s for s in steps}
    for g in gates.parse(steps):
        if g["mark"] != " ":
            continue
        sid = g["step"]
        for line, msg in g["errors"]:
            err("E8", sid, line, msg)
        live = 0
        for q in g["questions"]:
            for t in q["affects"]:
                o = by_id.get(t)
                if o is None:
                    err("E9", sid, g["line"], f"{q['id']} affects {t}: names no step")
                elif pos[t] <= pos[sid]:
                    err("E9", sid, g["line"], f"{q['id']} affects {t}: at or before the gate")
                elif gates.is_gate(o):
                    err("E9", sid, g["line"], f"{q['id']} affects {t}: a gate")
                elif o.mark != " ":
                    err("E9", sid, g["line"], f"{q['id']} affects {t}: already done or deferred")
                else:
                    live += 1
        if not live:
            warn("W10", sid, g["line"], "the gate's questions affect no open step (it would answer nothing)")
        if header_mode == "upfront":
            warn("W11", sid, g["line"], "a stage gate in a program whose header says `Questions: upfront`")


def _lint_tier(s, tag, tmap, installed, err, warn):
    """E5/E10–E13/W13 of one open step (FEATURES § 21.6); returns the rung the step starts on (for W1), or None."""
    import tiers
    from agents import base
    tier, rung = tag.get("tier"), tag["rung"]
    start = rung
    if tier and rung:
        err("E10", s.id, s.line_no, f"tier:{tier} and rung:{rung} both in the tag (keep one)")
        return None
    if tier:
        if TIER_MAX_RE.match(tier):
            err("E5", s.id, s.line_no, f"tier:{tier}: max effort is never used (none low medium high xhigh)")
            return None
        if not tiers.TIER_RE.match(tier):
            err("E10", s.id, s.line_no, f"tier:{tier}: unknown tier (t1 … t6, optionally -none|low|medium|high|xhigh)")
            return None
        t, effort = tiers.TIER_RE.match(tier).groups()
        if effort:
            off = []
            for c in tmap.tiers[t]:
                try:
                    c2 = tmap._with_effort(c, effort)
                except tiers.TierError:
                    continue
                if common.rung_agent(c2) == "claude" and c2 not in tmap._ladder:
                    off.append(c2)
            if off:
                err("E10", s.id, s.line_no, f"tier:{tier}: Claude candidate {', '.join(off)} not on LOOPSTER_LADDER "
                    f"(use another effort, or add it to LOOPSTER_LADDER)")
                return None
        try:
            r = tmap.resolve(tier)
        except tiers.TierError as e:
            err("E10", s.id, s.line_no, str(e))
            return None
        start = r["start"]
    keys = tiers.keys_of(tag)
    if not keys or not start:
        return start
    try:
        r = tmap.resolve(tier or rung)
    except tiers.TierError:
        return start
    t0 = r["tier"]
    pool = list(r["candidates"])
    for t in tiers.TIERS[tiers.TIERS.index(t0) + 1:]:
        pool += [c for c in tmap.tiers[t] if c not in pool]
    ag = tiers._agents()
    fix = f"(add one: loopster tiers set {t0} …)"
    vend = keys.get("vendors") or []
    if vend:
        bad_v = False
        for a in vend:
            if ag.efforts_of(a, tmap.conf) is None:
                err("E11", s.id, s.line_no, f"vendors:{a}: agent {a} is not defined (built in: claude codex gemini "
                    f"qwen, or a section of agents.conf)")
                bad_v = True
            elif installed is not None and not installed(a):
                err("E11", s.id, s.line_no, f"vendors:{a}: agent {a} is not installed on this machine "
                    f"(install it, or drop it from vendors:)")
                bad_v = True
        if bad_v:
            return start
        pool = [c for c in pool if common.rung_agent(c) in vend]
        if not pool:
            err("E11", s.id, s.line_no, f"vendors:{','.join(vend)} but no candidate of these agents at {t0} or above {fix}")
            return start
    if keys.get("local_only"):
        pool = [c for c in pool if tiers.is_local(common.rung_agent(c), tmap.conf)]
        if not pool:
            err("E12", s.id, s.line_no, f"local-only but no local candidate at {t0} or above {fix}")
            return start
    for cap in keys.get("caps") or []:
        if cap not in base.CAPS:
            warn("W13", s.id, s.line_no, f"caps:{cap}: unknown ability (known: {' '.join(base.CAPS)})")
            continue
        has = []
        for c in pool:
            try:
                if cap in ag.get(common.rung_agent(c), tmap.conf).caps:
                    has.append(c)
            except ag.AgentError:
                pass
        if not has:
            err("E13", s.id, s.line_no, f"caps:{cap} but no allowed candidate at {t0} or above declares it {fix}")
    return start


def _installed_check(conf):
    """agent name -> True when its CLI is on PATH here (no `--version` run, no tokens); cached."""
    import shutil
    seen = {}

    def f(name):
        if name not in seen:
            import agents
            try:
                a = agents.get(name, conf)
                exe = a.default_bin[0] if a.default_bin else name
            except agents.AgentError:
                exe = name
            seen[name] = bool(shutil.which(exe))
        return seen[name]
    return f


def lint(text, ladder=None, records=None, allow_untagged=False, tmap=None, installed=None):
    """{"errors": [...], "warnings": [...]}, each item {id, step, line, msg}. TMAP = the platform's tier map
    (engine/tiers.py; None = the built-in map over LADDER, loaded only when a step has a tier or step keys);
    INSTALLED(agent) -> bool for E11 (None = no installed check)."""
    ladder = list(ladder or LADDER)
    errors, warnings, needed = [], [], []
    _tm = [tmap]

    def tm():
        if _tm[0] is None:
            import tiers
            _tm[0] = tiers.load(None, ladder=ladder)
        return _tm[0]

    def err(rule, sid, line, msg):
        errors.append({"id": rule, "step": sid, "line": line, "msg": msg})

    def warn(rule, sid, line, msg):
        warnings.append({"id": rule, "step": sid, "line": line, "msg": msg})

    lines = common._lines(text)
    # E1: step-like lines that do not parse
    broken = set()
    for n, line in enumerate(lines, 1):
        if not STEPISH_RE.match(line):
            continue
        m = common.STEP_LINE_RE.match(line)
        if not m:
            err("E1", None, n, "step line without an id `**S…**`")
            broken.add(n)
        elif re.search(r"\{[^}]*$", _unquoted(line)):
            err("E1", m.group(2), n, "tag `{…` without `}`")
            broken.add(n)
    steps = [s for s in common.parse_tasks(text) if s.line_no not in broken]
    cal = calibration(records)

    seen, order, tags = {}, {}, {}
    first = next((i for i, x in enumerate(steps) if x.id != "S000r"), 0)   # the plan review comes before the first step
    expanding = set()                       # sections with a step-inserting step so far
    for idx, s in enumerate(steps):
        if idx and INSERTS_RE.search(steps[idx - 1].line) and steps[idx - 1].section == s.section:
            expanding.add(s.section)
        if s.id in seen:
            err("E2", s.id, s.line_no, f"duplicate step id (first on line {seen[s.id]})")
        else:
            seen[s.id] = s.line_no
            order[s.id] = idx
        body = _tag_text(s.line)
        tag, bad = _parse_tag(body) if body is not None else (None, [])
        tags[s.id] = tag
        # E6 on every step
        for a in (tag or {}).get("after", []):
            if a not in order or order[a] >= idx:
                err("E6", s.id, s.line_no, f"after:{a} " + ("comes later in the file" if a in [x.id for x in steps[idx:]]
                                                            else "names no step"))
        if s.mark != " ":
            continue
        if tag and tag.get("needs"):
            needed.append({"step": s.id, "line": s.line_no, "needs": [x["text"] for x in tag["needs"]]})
            for b in needs.problems(tag["needs"]):
                warn("W12", s.id, s.line_no, b)
        if gates.is_gate(s):
            for b in bad:
                err("E7", s.id, s.line_no, b)
            continue
        tp = title_problems(s.line)
        if tp:
            warn("W14", s.id, s.line_no, "title (first sentence) is not plain: " + ", ".join(tp)
                 + "; start with a short title a non-programmer understands, details after it")
        if not s.verify and "Verify:" not in s.line:
            err("E3", s.id, s.line_no, "no 'Verify:' clause")
        elif not CODE_RE.search(s.verify or ""):
            warn("W7", s.id, s.line_no, "Verify: clause has no runnable command (checked only with LOOPSTER_VERIFY=full)")
        start = tag["rung"] if tag else None
        tiered = bool(tag and (tag.get("tier") or tag.get("vendors") or tag.get("caps") or tag.get("local_only")))
        if tag is None or not (tag["rung"] or tag.get("tier")):
            if allow_untagged:
                warn("W8", s.id, s.line_no, "no {rung:…} or {tier:…} tag: runs on LOOPSTER_DEFAULT_RUNG")
            else:
                err("E4", s.id, s.line_no, "no {rung:…} or {tier:…} tag")
        elif tag["rung"] and not tag.get("tier"):
            r = tag["rung"]
            if r.endswith("-max") or r.endswith("-ultra"):
                err("E5", s.id, s.line_no, f"rung {r}: max effort is never a rung")
                tiered = False
            elif r not in ladder and (":" not in r or not any(r in c for c in tm().tiers.values())):
                err("E5", s.id, s.line_no, f"rung {r} not on the ladder ({' '.join(ladder)})")
                tiered = False
        if tiered:
            start = _lint_tier(s, tag, tm(), installed, err, warn)
        for b in bad:
            err("E7", s.id, s.line_no, b)
        if tag is not None and (tag["rung"] or tag.get("tier")) and (not tag["est"] or not tag["tok"]):
            warn("W8", s.id, s.line_no, "no " + " or ".join(k + ":" for k in ("est", "tok") if not tag[k]) + " (estimates fall back to calibration)")
        em = EST_RE.match(tag["est"]) if tag and tag["est"] else None
        est = (int(em.group(1) or 0) * 60 + int(em.group(2) or 0) + int(em.group(3) or 0) / 60.0) if em else None
        tok = _tokens(tag["tok"]) if tag and tag["tok"] else None
        if est is not None and est > EST_MAX_MIN:
            warn("W2", s.id, s.line_no, f"est {tag['est']} above {EST_MAX_MIN}m")
        if len(s.line) > TEXT_MAX:
            warn("W2", s.id, s.line_no, f"step text {len(s.line)} characters (above {TEXT_MAX})")
        c = cal.get(start) if start else None
        if c and est is not None and not (c["min"][0] <= est <= c["min"][1]):
            warn("W1", s.id, s.line_no, f"est {tag['est']} outside {start} p25–p75 {c['min'][0]:.0f}–{c['min'][1]:.0f}m")
        if c and c["tok"] and tok is not None and not (c["tok"][0] <= tok <= c["tok"][1]):
            warn("W1", s.id, s.line_no, f"tok {tag['tok']} outside {start} p25–p75 {_fmt_tok(c['tok'][0])}–{_fmt_tok(c['tok'][1])}")
        if tag and (tag["par"] or tag["after"]) and INSERTS_RE.search(s.line):
            warn("W6", s.id, s.line_no, "{par}/after: on a step that may insert steps (such steps run alone)")
        # W9 also spares the wrap-up steps after a step-inserting step of the same section: they wait for the
        # inserted steps, whose ids nobody knows when the program is written
        if idx > first and not (tag and (tag["par"] or tag["after"] or tag.get("gate"))) and not _stays_barrier(s) \
                and s.section not in expanding:
            warn("W9", s.id, s.line_no, W9_MSG)

    _lint_gates(text, steps, header_mode=gates.header(text)["questions"], err=err, warn=warn)
    # W3: a `## T…` section with 4 or more steps and no review step
    by_sec = {}
    for s in steps:
        by_sec.setdefault(s.section, []).append(s)
    for sec, ss in by_sec.items():
        if sec and SECTION_T_RE.match(sec) and len(ss) >= 4 and not any("review" in x.line.lower() for x in ss):
            warn("W3", None, ss[0].line_no, f"section '{sec}' has {len(ss)} steps and no review step")
    # W4: no record step
    if steps and not re.search(r"record|release|archive", steps[-1].line, re.I):
        warn("W4", steps[-1].id, steps[-1].line_no, "last step is not a record step (no 'record', 'release' or 'archive')")
    # W5: {par} steps that may run at once share a Files: path
    deps = {s.id: set((tags.get(s.id) or {}).get("after") or []) for s in steps}

    def reaches(a, b, seen_=None):
        seen_ = seen_ or set()
        for d in deps.get(a, ()):
            if d == b or (d not in seen_ and (seen_.add(d) or reaches(d, b, seen_))):
                return True
        return False

    run = []
    for s in steps + [None]:
        t = tags.get(s.id) if s else None
        if s is not None and s.mark == " " and t and (t["par"] or t["after"]):      # after: implies par (§ 5.1)
            for o in run:
                common_files = _files_of(o.line) & _files_of(s.line)
                if common_files and not reaches(s.id, o.id) and not reaches(o.id, s.id):
                    warn("W5", s.id, s.line_no, f"runs in parallel with {o.id} and shares Files: {', '.join(sorted(common_files))}")
            run.append(s)
        elif s is None or s.mark == " ":
            run = []
    res = {"errors": errors, "warnings": warnings}
    if needed:
        res["needs"] = needed
    return res


def _needs_tiers(text):
    """True when an open step's tag names a tier, a step key or another agent's rung (so the map is needed)."""
    return bool(re.search(r"^- \[ \] .*\{[^}]*(?:\btier:|\bvendors:|\bcaps:|\blocal-only\b|rung:[a-z][a-z0-9_-]*:)",
                          text, re.M))


def render(result):
    out = []
    for kind, key in (("error", "errors"), ("warning", "warnings")):
        for x in result[key]:
            out.append(f"plan_lint: {kind} {x['id']} {x['step'] or 'line %d' % x['line']}: {x['msg']}")
    for x in result.get("needs", []):
        out.append(f"plan_lint: note {x['step']}: needs: {', '.join(x['needs'])}")
    out.append(f"plan_lint: {len(result['errors'])} errors, {len(result['warnings'])} warnings")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="plan_lint.py", description="Plan checker (FEATURES § 3).")
    sub = ap.add_subparsers(dest="cmd")
    c = sub.add_parser("check")
    c.add_argument("file")
    c.add_argument("--ladder", help="space-separated rungs (default: the kit ladder)")
    c.add_argument("--metrics", action="append", default=[], help="metrics.jsonl for calibration (repeatable)")
    c.add_argument("--loop-dir", help="read calibration from <loop>/metrics.jsonl and its archive")
    c.add_argument("--allow-untagged", action="store_true")
    c.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return USAGE_EXIT if e.code else 0
    if a.cmd != "check":
        ap.print_usage(sys.stderr)
        return USAGE_EXIT
    try:
        with open(a.file, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        sys.stderr.write(f"plan_lint: cannot read {a.file}: {e.strerror}\n")
        return USAGE_EXIT
    paths = list(a.metrics) + (history_files(a.loop_dir) if a.loop_dir else [])
    ladder = a.ladder.split() if a.ladder else None
    tmap = installed = None
    if _needs_tiers(text):
        import tiers
        tmap = tiers.load(a.loop_dir, ladder=ladder)
        installed = _installed_check(tmap.conf)
    res = lint(text, ladder=ladder, records=load_records(paths), allow_untagged=a.allow_untagged, tmap=tmap,
               installed=installed)
    common.emit(res, a.json, render(res))
    return ERRORS_EXIT if res["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
