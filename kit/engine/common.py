"""Shared helpers of the 4.0 engine modules (FEATURES § 0.1, § 0.2): the one TASKS.md parser, JSON output,
exit codes and the platform flag.

Python 3 standard library only. Installed flat as loopster/engine/common.py; the modules beside it import it as
`common` (their own folder is first on sys.path when they run as scripts)."""
import json
import os
import re
import sys

try:  # RENAME.md § 5: old LOOP_* environment variables keep working until 5.0 (copied to LOOPSTER_*, with a notice)
    import aliases as _aliases  # engine/aliases.py: this folder is on sys.path for every engine importer
    _aliases.env_compat()
except Exception:  # noqa: BLE001  (a broken alias table never stops the kit)
    pass

# Exit codes, the same in every engine module (FEATURES § 0.2).
OK, FAILED, USAGE, REFUSED, INTERNAL = 0, 1, 2, 3, 4

# Injected platform flag (tests set it): None = detect. Values: linux, darwin, windows, other.
PLATFORM = None


def platform():
    if PLATFORM:
        return PLATFORM
    if os.name == "nt":
        return "windows"
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform == "darwin":
        return "darwin"
    return "other"


def is_windows():
    return platform() == "windows"


# ---------------------------------------------------------------------------------------------- TASKS.md

STEP_LINE_RE = re.compile(r"^- \[( |x|~)\] \*\*(S[0-9a-z]+)\*\*")    # same as controls.py STEP_LINE_RE
PROGRAM_RE = re.compile(r"^<!-- program: ([a-z0-9][a-z0-9-]*) -->$")
SECTION_RE = re.compile(r"^## (.*\S)\s*$")
INDENTED_RE = re.compile(r"^[ \t]+\S")
TAG_RE = re.compile(r"\{[^}]*\}")
NOTE_RE = re.compile(r"^[ \t]+- (Note from .*)$")
VERIFY_RE = re.compile(r"\bVerify:\s*(.*)$")
STATES = {" ": "open", "x": "done", "~": "deferred"}


class Step:
    __slots__ = ("id", "mark", "line_no", "line", "block", "notes", "tag", "verify", "section")

    @property
    def state(self):
        return STATES[self.mark]

    def as_dict(self):
        d = {k: getattr(self, k) for k in self.__slots__}
        d["state"] = self.state
        return d


def parse_tag(text):
    """The first `{…}` of TEXT as {rung, est, tok, par, after}; None without a tag. Unknown words are ignored.
    The bare word `gate` (a stage gate step, OWNER-UX § 6.2) adds "gate": True; other tags have no "gate" key.
    `needs:a,b` (prerequisites outside the plan, OWNER-UX § 6d.2; engine/needs.py) adds "needs": ["a", "b"].
    `tests:<level>` (the step's tests level, OWNER-UX § 6n; engine/testlevel.py) adds "tests": "<level>".
    FEATURES § 21: `tier:t4` / `tier:t5-xhigh` adds "tier"; `vendors:a,b` and `caps:a,b` add lists; the bare word
    `local-only` adds "local_only": True. Keys absent from the tag are absent from the dict."""
    m = TAG_RE.search(text)
    if not m:
        return None
    tag = {"rung": None, "est": None, "tok": None, "par": False, "after": []}
    words = m.group(0)[1:-1].split()
    i = 0
    while i < len(words):
        w = words[i]
        key, sep, val = w.partition(":")
        if w == "par":
            tag["par"] = True
        elif w == "gate":
            tag["gate"] = True
        elif sep and key == "after":
            ids = [x for x in val.split(",") if x]
            # `after:S1 S2` – following bare step ids belong to the same list
            while i + 1 < len(words) and re.match(r"^S[0-9a-z]+,?$", words[i + 1]):
                i += 1
                ids += [x for x in words[i].split(",") if x]
            tag["after"] = ids
        elif sep and key == "needs":
            tag["needs"] = [x for x in val.split(",") if x]
        elif sep and key == "tests":
            tag["tests"] = val
        elif sep and key in ("rung", "est", "tok"):
            tag[key] = val
        elif sep and key == "tier":           # FEATURES § 21.1: t1 … t6 or t<n>-<effort>
            tag["tier"] = val
        elif sep and key in ("vendors", "caps"):   # § 21.4 step keys
            tag[key] = [x for x in val.split(",") if x]
        elif w == "local-only":
            tag["local_only"] = True
        i += 1
    return tag


def _lines(text):
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def program_slug(text):
    first = _lines(text)[0] if text else ""
    m = PROGRAM_RE.match(first)
    return m.group(1) if m else "program"


# Parsed TASKS texts (text -> steps) and files (absolute path -> (file version, steps)). A hit hands out copies:
# callers change steps (marks, notes, tags) and must not change what the next caller gets. Both are bounded.
_PARSE_TEXT_CACHE = {}
_PARSE_TEXT_MAX = 64
_PARSE_FILE_CACHE = {}
_PARSE_FILE_MAX = 512


def _copy_step(s):
    c = Step()
    for k in Step.__slots__:
        v = getattr(s, k)
        if isinstance(v, list):
            v = list(v)
        elif isinstance(v, dict):
            v = {kk: list(vv) if isinstance(vv, list) else vv for kk, vv in v.items()}
        setattr(c, k, v)
    return c


def _bounded_put(cache, limit, key, value, gone=None):
    if key not in cache and len(cache) >= limit:
        if gone:
            for k in [k for k in cache if gone(k)]:
                del cache[k]
        while len(cache) >= limit:
            del cache[next(iter(cache))]
    cache[key] = value


def parse_tasks(text):
    """Every step of a TASKS.md text, in order (see _parse_tasks_text). The same text is parsed once; each call
    gets its own copies of the steps."""
    hit = _PARSE_TEXT_CACHE.get(text)
    if hit is None:
        hit = _parse_tasks_text(text)
        _bounded_put(_PARSE_TEXT_CACHE, _PARSE_TEXT_MAX, text, hit)
    return [_copy_step(s) for s in hit]


def parse_tasks_file(path):
    """The steps of a TASKS file ([] when it cannot be read), read again only when the file changes (mtime, size,
    ctime, inode). Entries of files that are gone are dropped."""
    key = os.path.abspath(path)
    try:
        st = os.stat(key)
    except OSError:
        _PARSE_FILE_CACHE.pop(key, None)
        return []
    ver = (st.st_mtime_ns, st.st_size, st.st_ctime_ns, st.st_ino)
    hit = _PARSE_FILE_CACHE.get(key)
    if not (hit and hit[0] == ver):
        try:
            with open(key, encoding="utf-8", newline="") as f:
                text = f.read()
        except OSError:
            _PARSE_FILE_CACHE.pop(key, None)
            return []
        hit = (ver, _parse_tasks_text(text))
        _bounded_put(_PARSE_FILE_CACHE, _PARSE_FILE_MAX, key, hit, gone=lambda k: not os.path.exists(k))
    return [_copy_step(s) for s in hit[1]]


def _parse_tasks_text(text):
    """Every step of a TASKS.md text, in order. CRLF and LF give the same result.
    Step.block = the step line and its indented lines (as controls._block_end), without line ends;
    Step.line_no is 1-based; Step.verify is the clause after `Verify:` on the step line only (never a note's)."""
    lines = _lines(text)
    steps, section = [], None
    i = 0
    while i < len(lines):
        line = lines[i]
        sm = SECTION_RE.match(line)
        if sm:
            section = sm.group(1)
        m = STEP_LINE_RE.match(line)
        if not m:
            i += 1
            continue
        j = i + 1
        while j < len(lines) and INDENTED_RE.match(lines[j]):
            j += 1
        s = Step()
        s.mark, s.id = m.group(1), m.group(2)
        s.line_no, s.line, s.block = i + 1, line, lines[i:j]
        s.notes = [nm.group(1) for nm in (NOTE_RE.match(x) for x in lines[i + 1:j]) if nm]
        s.tag = parse_tag(line)
        vm = VERIFY_RE.search(line)
        s.verify = vm.group(1).strip() if vm else None
        s.section = section
        steps.append(s)
        i = j
    return steps


def find_step(steps, sid):
    return next((s for s in steps if s.id == sid), None)


def first_open(steps):
    return next((s for s in steps if s.mark == " "), None)


# ---------------------------------------------------------------------------------------------- output

def utf8_stdio(streams=None):
    """Windows: stdout/stderr that are pipes write UTF-8 (errors replaced), as os_compat.utf8_stdio: a cp1252
    pipe cannot encode the `→` and `—` of reasons, so the JSON was lost. POSIX and consoles: no-op."""
    if os.name != "nt":
        return
    for s in streams if streams is not None else (sys.stdout, sys.stderr):
        try:
            if s is not None and not s.isatty() and hasattr(s, "reconfigure"):
                s.reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


# Effort words of every built-in agent (Claude's plus Codex's `ultra`): a display split only, never a launch.
LABEL_EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra", "minimal", "none")


def rung_label(rung):
    """Display text of a rung (FEATURES § 6.7): 'opus-high' -> 'opus · high' (the 3.x form, every '-' a ' · '),
    'codex:gpt-6.2-sol-high' -> 'codex: gpt-6.2-sol · high', 'stub:m1' -> 'stub: m1'; empty -> '—'."""
    if not rung:
        return "—"
    rung = str(rung)
    agent, sep, rest = rung.partition(":")
    if not sep:
        return rung.replace("-", " · ")
    model, dash, effort = rest.rpartition("-")
    return "%s: %s" % (agent, "%s · %s" % (model, effort) if dash and model and effort in LABEL_EFFORTS else rest)


def rung_agent(rung):
    """The agent of a full rung: the prefix before ':', else 'claude'."""
    agent, sep, _ = str(rung or "").partition(":")
    return agent if sep and agent else "claude"


# Log-line suffixes (FEATURES § 11.2 rule 2): a parallel attempt's runner lines end with " · worker=w<n>", a
# non-Claude attempt's with " · agent=<name>". Readers strip them before a 3.x pattern runs and read the values
# apart. lib.sh log_strip_suffixes is the shell twin.
LOG_SUFFIX_RE = re.compile(r" · (worker|agent)=([A-Za-z0-9_.-]+)$")


def split_log_suffixes(text):
    """'<3.x line> · worker=w2 · agent=codex' -> ('<3.x line>', {'worker': 'w2', 'agent': 'codex'})."""
    found = {}
    while True:
        m = LOG_SUFFIX_RE.search(text)
        if not m:
            return text, found
        found.setdefault(m.group(1), m.group(2))
        text = text[:m.start()]


def emit(obj, as_json, text=None, out=None):
    """One JSON object on stdout with AS_JSON, else TEXT (or the JSON when TEXT is None)."""
    if out is None:
        utf8_stdio()
    out = out or sys.stdout
    if as_json or text is None:
        out.write(json.dumps(obj, ensure_ascii=False, sort_keys=False) + "\n")
    else:
        out.write(text.rstrip("\n") + "\n")
    out.flush()


# ---- rungs of any agent (FEATURES § 6.4) --------------------------------------------------------------
# A rung is `[<agent>:]<model>[-<effort>]`. No prefix = `claude:` (every 3.x rung keeps its meaning). The agent
# is the part before the first `:`; the effort is the part after the last `-` when it is one of the agent's
# efforts, otherwise the rung has no effort. controls.py RUNG_RE and metrics.parse_tag accept the same.
RUNG_CHARS_RE = re.compile(r"^[A-Za-z0-9._:/@+-]{1,100}\Z")
AGENT_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}\Z")
CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")
# The effort scale shared by every vendor (FEATURES § 21.2): tags, tier candidates and settings use only these
# words; each adapter's translate_effort() maps them (max and ultra are never used).
EFFORT_SCALE = ("none", "low", "medium", "high", "xhigh")


def split_rung(rung, efforts_of=None):
    """'codex:gpt-6.2-sol-high' -> ('codex', 'gpt-6.2-sol', 'high'); 'opus-high' -> ('claude', 'opus', 'high').
    EFFORTS_OF(agent) -> the agent's effort words (None = unknown agent: no effort split, except Claude's).
    Raises ValueError for characters outside [A-Za-z0-9._:/@+-], an empty part or a bad agent name."""
    if not isinstance(rung, str) or not RUNG_CHARS_RE.match(rung):
        raise ValueError(f"rung {rung!r}: only letters, digits and . _ : / @ + - allowed")
    agent, sep, rest = rung.partition(":")
    if not sep:
        agent, rest = "claude", rung
    if not AGENT_NAME_RE.match(agent) or not rest:
        raise ValueError(f"rung {rung!r}: <agent>:<model>[-<effort>] expected")
    if rest.startswith("-"):  # a model that starts with '-' would read as a flag in the agent's argv
        raise ValueError(f"rung {rung!r}: the model must not start with '-'")
    efforts = CLAUDE_EFFORTS if agent == "claude" else (efforts_of(agent) if efforts_of else None) or ()
    model, dash, effort = rest.rpartition("-")
    if dash and model and effort in efforts:
        return agent, model, effort
    return agent, rest, ""


def join_rung(agent, model, effort=""):
    """Inverse of split_rung: Claude rungs keep the 3.x form without a prefix."""
    base = f"{model}-{effort}" if effort else model
    return base if agent in ("", "claude") else f"{agent}:{base}"


# ---- usage limits (3.x runner.sh usage_limit_hit / limit_reset_seconds, moved here for every agent) --------
USAGE_LIMIT_RE = re.compile(r"(hit|reached|exceeded) your .*limit|usage limit|rate limit", re.I)
RESET_RE = re.compile(r"resets? (at )?[^·\n]*", re.I)
RELATIVE_RE = re.compile(r"(?i)\b(?:try again|retry|resets?)\s+in\s+((?:[0-9]+(?:\.[0-9]+)?\s*"
                         r"(?:hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\b[\s,and]*)+)")
UNIT_SECS = {"h": 3600, "m": 60, "s": 1}
LIMIT_CAP_SECS = 21600


def last_lines(text, n=5):
    """The last N lines of TEXT, as `tail -n N` (a trailing newline does not start a line)."""
    lines = (text or "").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines[-n:]


def usage_limit_hit(text, pattern=USAGE_LIMIT_RE):
    """The session ended on an account usage / rate limit: PATTERN on one of the last 5 lines (3.x ERE)."""
    return any(pattern.search(line) for line in last_lines(text))


_MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                           "nov", "dec"))}
_CLOCK_RE = re.compile(r"^(?:(?P<mon>[A-Za-z]{3})[a-z]*\.? (?P<day>[0-9]{1,2}),? (?:at )?)?"
                       r"(?P<h>[0-9]{1,2})(?::(?P<mi>[0-9]{2}))?\s*(?P<ap>[ap]\.?m\.?)?$", re.I)


def _zone(name):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name or "UTC")
    except Exception:
        return None


def _clock_target(when, tz, now):
    """Epoch of WHEN ('3pm', '10:30am', '15:00', 'Dec 6, 3pm') in zone TZ, the next one after NOW; None if unread."""
    import datetime as dt
    m = _CLOCK_RE.match(when.strip())
    zone = _zone(tz)
    if not m or zone is None:
        return None
    h, mi = int(m.group("h")), int(m.group("mi") or 0)
    ap = (m.group("ap") or "").lower().replace(".", "")
    if ap:
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (12 if ap == "pm" else 0)
    if h > 23 or mi > 59:
        return None
    base = dt.datetime.fromtimestamp(now, zone)
    if m.group("mon"):
        mon = _MONTHS.get(m.group("mon")[:3].lower())
        if not mon:
            return None
        try:
            base = base.replace(month=mon, day=int(m.group("day")))
        except ValueError:
            return None
    target = int(base.replace(hour=h, minute=mi, second=0, microsecond=0).timestamp())
    while target <= now:
        target += 86400
    return target


def limit_reset_seconds(text, now=None):
    """Seconds until the reset the last 5 lines name ('resets 3pm (Europe/Berlin)', 'resets at 10:30am'),
    + 60 s, at most 6 h; None when no reset time can be read. Twin of the 3.x runner.sh function."""
    import time
    now = int(time.time() if now is None else now)
    found = []
    for line in last_lines(text):
        found += [m.group(0) for m in RESET_RE.finditer(line)]
    if not found:
        return None
    line = found[-1]
    when = re.sub(r"^[Rr][Ee][Ss][Ee][Tt][Ss]? (at )?", "", line, flags=re.I)
    when = re.sub(r"\([^)]*\)", "", when, count=1).rstrip()
    tzm = re.findall(r"\(([^)]*)\)", line)
    target = _clock_target(when, tzm[-1] if tzm else "UTC", now) if when else None
    if target is None:
        return None
    return min(target - now + 60, LIMIT_CAP_SECS)


def relative_reset_seconds(text):
    """Seconds named by 'try again in 2h 5m' / 'retry in 45s' / 'resets in 30 minutes' (+ 60 s, at most 6 h);
    None when there is none. Other agents' limit messages use this beside limit_reset_seconds."""
    found = list(RELATIVE_RE.finditer(text or ""))
    if not found:
        return None
    total = 0.0
    for num, unit in re.findall(r"([0-9]+(?:\.[0-9]+)?)\s*([hms])", found[-1].group(1).lower()):
        total += float(num) * UNIT_SECS[unit]
    if total <= 0:
        return None
    return min(int(total) + 60, LIMIT_CAP_SECS)


# ------------------------------------------------------------------------------- program editor drafts
# FEATURES § 9.2: one draft model, one renderer and one parser, shared by controls.py (`draft save`,
# `queue-edit`), server.py (`/api/draft/*`) and the page, so all three agree on the steps-file text.
DRAFT_ID_RE = re.compile(r"^d-[0-9a-f]{12}\Z")
DRAFT_BASE_RE = re.compile(r"^(new|running|queued:[A-Za-z0-9_][A-Za-z0-9_.-]{0,199})\Z")
DRAFT_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}\Z")
DRAFT_MAX_BYTES = 256 * 1024
DRAFTS_MAX = 50
DRAFT_STEPS_MAX = 300
DRAFT_STEP_TEXT_MAX = 4096
DRAFT_SECTIONS_MAX = 100
DRAFT_FIELD_MAX = 64 * 1024        # header, a section's context
DRAFT_LINE_MAX = 4096              # one note line
DRAFT_STEP_LINE_RE = re.compile(r"^- \[( |x|~)\] \*\*(S[0-9a-z]+)\*\*(.*)$")
DRAFT_TAG_RE = re.compile(r"^ (\{[^}]*\})(.*)$")
DRAFT_FV_RE = re.compile(r"^(.*?) Files: (.*?) Verify: (.*)$")
DRAFT_V_RE = re.compile(r"^(.*?) Verify: (.*)$")
DRAFT_STEP_ID_RE = re.compile(r"^S[0-9a-z]{1,16}\Z")
DRAFT_STEP_KEYS = ("id", "mark", "text", "rung", "est", "tok", "tests", "est_auto", "tok_auto", "par", "after", "files",
                   "verify", "tag_raw", "notes")


def draft_clean(value, limit, what, multiline=True):
    """Draft text: CRLF/CR → LF, control characters other than newline and tab removed (NUL included)."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{what} must be text")
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    keep = "\n\t" if multiline else "\t"
    value = "".join(c for c in value if not ((ord(c) < 32 and c not in keep) or ord(c) == 127))
    if len(value) > limit:
        raise ValueError(f"{what} is longer than {limit} characters")
    return value


def _tag_words(step):
    words = []
    for k in ("rung", "est", "tok", "tests"):    # tests: OWNER-UX § 6n.1 (4.7 S008c), the program editor's field
        if step.get(k):
            words.append(f"{k}:{step[k]}")
    if step.get("after"):
        words.append("after:" + ",".join(step["after"]))
    if step.get("par"):
        words.append("par")
    return words


def draft_step_line(step):
    """The `- [ ] **S001** {…} text Files: … Verify: …` line of one draft step."""
    tag = step.get("tag_raw") or ("{" + " ".join(_tag_words(step)) + "}" if _tag_words(step) else "")
    body = step.get("text") or ""
    if step.get("files"):
        body += " Files: " + step["files"]
    if step.get("verify"):
        body += " Verify: " + step["verify"]
    line = f"- [{step.get('mark') or ' '}] **{step['id']}**"
    if tag:
        line += " " + tag
    if body:
        line += body if body.startswith(" ") and not tag else " " + body
    return line


def draft_render(draft):
    """The steps-file text of DRAFT (what new_program reads). parse(render(d)) keeps every field."""
    out = []
    if draft.get("slug"):
        out.append(f"<!-- program: {draft['slug']} -->")
    header = draft.get("header") or ""
    if header:
        out += header.split("\n")
    elif draft.get("title"):
        out += [f"# Loopster tasks — {draft['title']}", ""]
    for sec in draft.get("sections") or []:
        if out and out[-1].strip() and sec.get("blank_before", True):
            out.append("")
        out.append(f"## {sec.get('title') or ''}".rstrip())
        ctx = sec.get("context") or ""
        if ctx or sec.get("steps"):
            out += ctx.split("\n")
        for st in sec.get("steps") or []:
            out.append(draft_step_line(st))
            out += list(st.get("notes") or [])
    return "\n".join(out).rstrip("\n") + "\n"


def _split_body(rest):
    """(text, files, verify) when re-joining gives REST back exactly, else (REST, "", "")."""
    m = DRAFT_FV_RE.match(rest)
    if m and f"{m.group(1)} Files: {m.group(2)} Verify: {m.group(3)}" == rest:
        return m.group(1), m.group(2), m.group(3)
    m = DRAFT_V_RE.match(rest)
    if m and " Files: " not in rest and f"{m.group(1)} Verify: {m.group(2)}" == rest:
        return m.group(1), "", m.group(2)
    return rest, "", ""


def draft_parse_step(line):
    m = DRAFT_STEP_LINE_RE.match(line)
    if not m:
        return None
    st = {"id": m.group(2), "mark": m.group(1), "text": "", "rung": "", "est": "", "tok": "", "tests": "", "est_auto": False,
          "tok_auto": False, "par": False, "after": [], "files": "", "verify": "", "tag_raw": "", "notes": []}
    rest = m.group(3)
    tm = DRAFT_TAG_RE.match(rest)
    if tm:
        tag = parse_tag(tm.group(1)) or {}
        st.update({k: tag.get(k) or "" for k in ("rung", "est", "tok", "tests")})
        st["par"], st["after"] = bool(tag.get("par")), list(tag.get("after") or [])
        if "{" + " ".join(_tag_words(st)) + "}" != tm.group(1):
            st["tag_raw"] = tm.group(1)     # unknown words or another order: kept as written
        rest = tm.group(2)
    if rest.startswith(" ") and (tm or not rest.startswith("  ")):
        rest = rest[1:]
    st["text"], st["files"], st["verify"] = _split_body(rest)
    if draft_step_line(st) != line:     # anything the fields cannot say exactly stays in the text
        st.update(text=m.group(3)[1:] if m.group(3).startswith(" ") else m.group(3), files="", verify="",
                  rung="", est="", tok="", tests="", par=False, after=[], tag_raw="")
        if draft_step_line(st) != line:
            st["text"] = m.group(3)
    return st


def draft_parse(text):
    """A steps-file (or TASKS.md) text as a draft's {title, slug, header, sections}; render() gives it back."""
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").rstrip("\n").split("\n")
    slug = ""
    if lines and PROGRAM_RE.match(lines[0]):
        slug = PROGRAM_RE.match(lines[0]).group(1)
        lines = lines[1:]
    i = 0
    while i < len(lines) and not lines[i].startswith("## "):
        i += 1
    head = lines[:i]
    title = next((h[2:].strip() for h in head if h.startswith("# ")), "")
    title = re.sub(r"^(?:Loopster|Loop) tasks\s*[—-]\s*", "", title)  # names: old (4.x headers)
    sections = []
    while i < len(lines):
        sec = {"title": lines[i][3:], "context": "", "steps": [], "blank_before": not (i and lines[i - 1].strip())}
        i += 1
        ctx = []
        while i < len(lines) and not lines[i].startswith("## ") and not DRAFT_STEP_LINE_RE.match(lines[i]):
            ctx.append(lines[i])
            i += 1
        sec["context"] = "\n".join(ctx) if ctx else ""
        while i < len(lines) and DRAFT_STEP_LINE_RE.match(lines[i]):
            st = draft_parse_step(lines[i])
            i += 1
            while i < len(lines) and not lines[i].startswith("## ") and not DRAFT_STEP_LINE_RE.match(lines[i]):
                st["notes"].append(lines[i])
                i += 1
            sec["steps"].append(st)
        sections.append(sec)
    return {"title": title, "slug": slug, "header": "\n".join(head), "sections": sections}


def _draft_str(d, key, limit, what, multiline=False, rx=None):
    v = draft_clean(d.get(key), limit, what, multiline)
    if rx is not None and v and not rx.match(v):
        raise ValueError(f"bad {what}")
    return v


def draft_check(draft):
    """A draft from the page or a file, checked against § 9.2's limits and normalised (unknown keys dropped,
    text cleaned). Raises ValueError with a short reason."""
    if not isinstance(draft, dict):
        raise ValueError("draft must be an object")
    out = {"id": draft.get("id") or "", "rev": draft.get("rev") or 0}
    if out["id"] and not (isinstance(out["id"], str) and DRAFT_ID_RE.match(out["id"])):
        raise ValueError("bad draft id")
    if not isinstance(out["rev"], int) or isinstance(out["rev"], bool) or out["rev"] < 0:
        raise ValueError("rev must be a whole number")
    out["title"] = _draft_str(draft, "title", 200, "title")
    out["slug"] = _draft_str(draft, "slug", 64, "slug", rx=DRAFT_SLUG_RE)
    base = draft.get("base") or "new"
    if not isinstance(base, str) or not DRAFT_BASE_RE.match(base):
        raise ValueError("base must be new, running or queued:<file>")
    out["base"] = base
    out["base_sha256"] = _draft_str(draft, "base_sha256", 64, "base_sha256", rx=re.compile(r"^[0-9a-f]{64}\Z"))
    for k in ("created", "updated"):
        v = draft.get(k)
        out[k] = v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0
    out["header"] = _draft_str(draft, "header", DRAFT_FIELD_MAX, "header", multiline=True)
    secs = draft.get("sections") or []
    if not isinstance(secs, list) or len(secs) > DRAFT_SECTIONS_MAX:
        raise ValueError(f"sections must be a list of at most {DRAFT_SECTIONS_MAX}")
    out["sections"], n = [], 0
    for sec in secs:
        if not isinstance(sec, dict):
            raise ValueError("a section must be an object")
        s = {"title": _draft_str(sec, "title", 200, "section title"),
             "context": _draft_str(sec, "context", DRAFT_FIELD_MAX, "section context", multiline=True),
             "blank_before": sec.get("blank_before", True) is not False, "steps": []}
        steps = sec.get("steps") or []
        if not isinstance(steps, list):
            raise ValueError("steps must be a list")
        for st in steps:
            n += 1
            if n > DRAFT_STEPS_MAX:
                raise ValueError(f"a draft holds at most {DRAFT_STEPS_MAX} steps")
            if not isinstance(st, dict):
                raise ValueError("a step must be an object")
            sid = st.get("id")
            if not isinstance(sid, str) or not DRAFT_STEP_ID_RE.match(sid):
                raise ValueError(f"bad step id {str(sid)[:20]!r}")
            mark = st.get("mark") or " "
            if mark not in (" ", "x", "~"):
                raise ValueError(f"bad mark of {sid}")
            c = {"id": sid, "mark": mark}
            for k in ("text", "files", "verify", "tag_raw"):
                c[k] = _draft_str(st, k, DRAFT_STEP_TEXT_MAX, f"{k} of {sid}")
            for k in ("rung", "est", "tok"):
                c[k] = _draft_str(st, k, 100, f"{k} of {sid}", rx=re.compile(r"^[A-Za-z0-9._:/@+-]+\Z"))
            c["tests"] = _draft_str(st, "tests", 20, f"tests of {sid}", rx=re.compile(r"^[a-z]+\Z"))
            for k in ("est_auto", "tok_auto", "par"):
                c[k] = st.get(k) is True
            after = st.get("after") or []
            if not isinstance(after, list) or len(after) > 50 or \
                    not all(isinstance(a, str) and DRAFT_STEP_ID_RE.match(a) for a in after):
                raise ValueError(f"after of {sid} must be a list of step ids")
            c["after"] = list(after)
            notes = st.get("notes") or []
            if not isinstance(notes, list) or len(notes) > 200:
                raise ValueError(f"notes of {sid} must be a list of lines")
            c["notes"] = [draft_clean(x, DRAFT_LINE_MAX, f"a note of {sid}", multiline=False) for x in notes]
            if len(draft_step_line(c)) > DRAFT_STEP_TEXT_MAX:
                raise ValueError(f"step {sid} is longer than {DRAFT_STEP_TEXT_MAX} characters")
            s["steps"].append(c)
        out["sections"].append(s)
    if len(json.dumps(out, ensure_ascii=False).encode()) > DRAFT_MAX_BYTES:
        raise ValueError(f"draft is larger than {DRAFT_MAX_BYTES // 1024} KB")
    return out
