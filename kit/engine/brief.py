"""Program briefs (FEATURES § 15; S029): the compiled per-program view of the rules, the CLAUDE.md files, the spec
and the file maps a worker reads instead of reading everything (§ 15.2).

    python3 -B loopster/engine/brief.py skeleton <steps-file> [--out <file>] [--slug <slug>] [--repo <dir>]
    python3 -B loopster/engine/brief.py check    [<brief>] [--steps <file>] [--repo <dir>] [--json]
    python3 -B loopster/engine/brief.py stale    [--brief <file>] [--step <id>] [--write <path>] [--repo <dir>] [--json]
    python3 -B loopster/engine/brief.py topic    <step id> [--brief <file>] [--repo <dir>]
    python3 -B loopster/engine/brief.py stamp    [<brief>] [--steps <file>] [--repo <dir>]
    python3 -B loopster/engine/brief.py snapshot [<brief>] [--repo <dir>]
    python3 -B loopster/engine/brief.py gain     [--loop-dir loop] [--repo <dir>] [--json]

`--repo` defaults to the current folder; source paths are relative to it, `~/.claude/…` means $CLAUDE_CONFIG_DIR
(else <home>/.claude). `--brief` defaults to the `Brief:` line of <repo>/loopster/TASKS.md. Of the user's CLAUDE.md only
the `loop-kit` block is ever read. `snapshot` writes loopster/.state/brief-snap/<slug>/<key>.txt for every source whose
text still matches its fingerprint (new_program calls it after installing a brief, § 15.3).

Exit codes (§ 0.2): 0 ok / fresh, 1 check failed / stale, 2 usage error, 3 refused (brief missing or not
parseable; stamp while check reports errors), 4 internal error.

`secret_findings(text)` is the one shared secret-pattern helper (§ 15.4); § 16's knowledge check imports it."""
import argparse
import datetime
import difflib
import hashlib
import os
import posixpath
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

MARKER = "<!-- loop-brief: 1 -->"
SLUG_RE = re.compile(r"^# Brief: ([a-z0-9][a-z0-9-]*)\s*$")
SOURCE_RE = re.compile(r"^- `([a-z0-9-]+)` · `([^`]+)` · (.+?) · sha256:([0-9a-f]{64})\s*$")
TOPIC_RE = re.compile(r"^## Topic (\S+) — (.*\S)\s*$")
TOPIC_ID_RE = re.compile(r"^T[0-9]+[a-z0-9]*\Z")
NA_RE = re.compile(r'^- `([a-z0-9-]+)` § "([^"]*)"(?: "(.*?)")?: (.*)$')
FILE_LINE_RE = re.compile(r"^- `([^`]+)`(.*)$")
SKILL_PTR_RE = re.compile(r"^- `([^`]+)` §")
BRIEF_LINE_RE = re.compile(r"^Brief: `([^`]+)`")
QUEUED_BY_RE = re.compile(r"^Queued-by:")  # stamped by new_program (FEATURES § 20.4), not part of the plan
HEADING_RE = re.compile(r"^(#{1,6}) +(.*?)\s*#*\s*$")
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
ITEM_RE = re.compile(r"^(?:[-*+]|[0-9]+[.)])(?: +|$)")
COMMENT_RE = re.compile(r"^\s*<!--.*-->\s*$")
TODO_RE = re.compile(r"\bTODO\b")
SHARED_SUBS = ("Owner decisions", "Rules", "Commands", "Safety and privacy")
TOPIC_SUBS = ("Files", "Spec", "Pitfalls", "Skills")
FIXED = ("## Sources", "## Shared", "## Not applicable")
RULE_KEYS = ("rules", "claude-repo", "claude-user")
USER_CLAUDE = "~/.claude/CLAUDE.md"
USER_PART = "block loop-kit"
TOKEN_BUDGET = 3500
KNOWLEDGE_TOPIC_BUDGET = 6000
PER_SOURCE_LINES, ALL_LINES = 60, 200
NO_TOPIC = "No topic section for {}: do the Context loading reads of loopster/TASKS.md."


# ---------------------------------------------------------------------------------------------- texts and parts

def normalise(data):
    """§ 15.1: UTF-8 (invalid bytes replaced), no BOM, LF line ends, no trailing blanks per line or at the end."""
    if isinstance(data, bytes):
        data = data.decode("utf-8", errors="replace")
    data = data.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(ln.rstrip(" \t") for ln in data.split("\n")).rstrip("\n").rstrip(" \t\n")


def fingerprint(data):
    return hashlib.sha256(normalise(data).encode("utf-8")).hexdigest()


def _headings(lines):
    """[(index, level, text)] of the Markdown headings outside fenced code blocks."""
    out, fence = [], None
    for i, ln in enumerate(lines):
        fm = FENCE_RE.match(ln)
        if fence:
            if fm and fm.group(1)[0] == fence[0] and len(fm.group(1)) >= len(fence) and not ln.strip()[len(fm.group(1)):].strip():
                fence = None
            continue
        if fm:
            fence = fm.group(1)
            continue
        hm = HEADING_RE.match(ln)
        if hm:
            out.append((i, len(hm.group(1)), hm.group(2)))
    return out


def _header(lines):
    """The TASKS header: the lines above the first `## ` heading that holds a step line, without the lines the
    installer stamps (program slug, `Brief:`, `Queued-by:`)."""
    heads = [(i, t) for i, lvl, t in _headings(lines) if lvl == 2]
    end = len(lines)
    for n, (i, _t) in enumerate(heads):
        stop = heads[n + 1][0] if n + 1 < len(heads) else len(lines)
        if any(common.STEP_LINE_RE.match(x) for x in lines[i:stop]):
            end = i
            break
    return [x for x in lines[:end]
            if not common.PROGRAM_RE.match(x) and not BRIEF_LINE_RE.match(x) and not QUEUED_BY_RE.match(x)]


def parse_part(part):
    """('whole'|'header'|'block'|'section', arg) or ValueError."""
    part = part.strip()
    if part in ("whole", "header"):
        return part, None
    m = re.match(r"^block ([A-Za-z0-9_.-]+)\Z", part)
    if m:
        return "block", m.group(1)
    m = re.match(r'^section "(.+)"\Z', part)
    if m:
        return "section", m.group(1)
    raise ValueError(f"unknown part: {part}")


def part_text(text, part):
    """The normalised text of PART of TEXT, or None when the block or section is not there."""
    kind, arg = parse_part(part)
    lines = normalise(text).split("\n")
    if kind == "whole":
        return "\n".join(lines)
    if kind == "header":
        return normalise("\n".join(_header(lines)))
    if kind == "block":
        # the machine block was renamed in 4.9: a brief naming either name reads whichever is there
        names = [arg] + [o for o in ("loopster", "loop-kit") if arg in ("loopster", "loop-kit") and o != arg]  # names: old
        for name in names:
            begin, end = f"<!-- {name}:begin -->", f"<!-- {name}:end -->"
            try:
                i = [x.strip() for x in lines].index(begin)
                j = [x.strip() for x in lines[i + 1:]].index(end) + i + 1
            except ValueError:
                continue
            return normalise("\n".join(lines[i + 1:j]))
        return None
    heads = _headings(lines)
    for n, (i, lvl, _t) in enumerate(heads):
        if lines[i] == arg:
            stop = next((j for j, l2, _ in heads[n + 1:] if l2 <= lvl), len(lines))
            return normalise("\n".join(lines[i:stop]))
    return None


class Ctx:
    """Where sources are read: REPO for relative paths, USER_DIR for `~/.claude/…`."""

    def __init__(self, repo=".", user_dir=None):
        self.repo = Path(repo)
        if user_dir is None:
            env = os.environ.get("CLAUDE_CONFIG_DIR")
            user_dir = Path(env) if env else Path.home() / ".claude"
        self.user_dir = Path(user_dir)

    def path(self, rel):
        if rel == "~/.claude" or rel.startswith("~/.claude/"):
            return self.user_dir / rel[len("~/.claude/"):] if rel != "~/.claude" else self.user_dir
        if rel.startswith("~") or os.path.isabs(rel) or ".." in Path(rel).parts:
            raise ValueError(f"source path must be relative to the repository or under ~/.claude/: {rel}")
        return self.repo / rel

    @property
    def tasks(self):
        return self.repo / "loopster" / "TASKS.md"


def read_part(ctx, path, part, override=None):
    """The normalised text of a source part; None when the file or the part is missing. The user's CLAUDE.md is
    read only inside its loop-kit block (ValueError for any other part). OVERRIDE: the file text to use instead."""
    user_claude = path.startswith("~") and posixpath.normpath(path.replace("\\", "/")).lower() == USER_CLAUDE.lower()
    if user_claude and part.strip() != USER_PART:   # S039: `~/.claude/./CLAUDE.md` or another case is the same file
        raise ValueError(f"{USER_CLAUDE}: only the part `{USER_PART}` may be read")
    parse_part(part)
    if override is None:
        try:
            override = ctx.path(path).read_bytes()
        except OSError:
            return None
    return part_text(normalise(override), part)


# ---------------------------------------------------------------------------------------------- rule items

class Item:
    __slots__ = ("heading", "headings", "text")

    def __init__(self, heading, headings, text):
        self.heading, self.headings, self.text = heading, headings, text


def _collapse(s):
    return " ".join(s.split())


def rule_items(text):
    """Every top-level list item or paragraph of a rule source (§ 15: rule item), with its nearest heading
    (`(top)` above the first) and every enclosing heading. Comment-only lines (block markers) are not items."""
    lines = normalise(text).split("\n")
    heads = {i: (lvl, t) for i, lvl, t in _headings(lines)}
    items, stack, cur, kind, blank = [], [], None, None, False

    def flush():
        nonlocal cur, kind
        if cur:
            t = _collapse(" ".join(cur))
            if t:
                hs = [h for _, h in stack] or ["(top)"]
                items.append(Item(hs[-1], hs, t))
        cur, kind = None, None

    fence = False
    for i, ln in enumerate(lines):
        if i in heads:
            flush()
            lvl, t = heads[i]
            stack = [(lv, h) for lv, h in stack if lv < lvl] + [(lvl, t)]
            blank = False
            continue
        fm = FENCE_RE.match(ln)
        if fence or fm:
            if fm:
                fence = not fence
            if cur is None:
                cur, kind = [], "para"
            cur.append(ln.strip())
            blank = False
            continue
        if not ln.strip():
            blank = True
            if kind == "para":
                flush()
            continue
        if COMMENT_RE.match(ln):
            continue
        indented = ln[:1] in (" ", "\t")
        if ITEM_RE.match(ln):
            flush()
            cur, kind = [ITEM_RE.sub("", ln, count=1)], "item"
        elif indented and cur is not None and kind == "item":
            cur.append(ln.strip())
        elif cur is not None and not blank:
            cur.append(ln.strip())
        else:
            flush()
            cur, kind = [ln.strip()], "para"
        blank = False
    flush()
    return items


# ---------------------------------------------------------------------------------------------- secrets

SECRET_PATTERNS = (
    ("token shape", re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
                               r"|xox[abposr]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|lt1\.[A-Za-z0-9]+\.[A-Za-z0-9_-]{20,})")),
    ("authorization value", re.compile(r"(?i)\b(?:bearer|basic)\s+(?=[A-Za-z0-9_+/.=-]*[0-9])[A-Za-z0-9_+/.=-]{16,}")),
    ("key-like value", re.compile(r"(?i)(?:key|token|secret|password)[A-Za-z0-9_-]*[\"']?\s*[=:]\s*[\"']?"
                                  r"(?=[A-Za-z0-9_+/.=-]*[0-9])([A-Za-z0-9_+/.=-]{16,})")),
    ("private key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("URL with credentials", re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@")),
)


def copied_text(source, text):
    """The first line of the first window of 3 consecutive non-blank lines of SOURCE, 120 characters or more
    together, that TEXT holds (lines compared stripped); None when nothing is copied. One helper for the copied
    skill text of § 15.4 and the copied rule text of § 16.5."""
    flat = "\n".join(ln.strip() for ln in text.split("\n") if ln.strip())
    src = [ln.strip() for ln in source.split("\n") if ln.strip()]
    for i in range(len(src) - 2):
        win = src[i:i + 3]
        if sum(len(x) for x in win) >= 120 and "\n".join(win) in flat:
            return win[0]
    return None


def pointers_present(text):
    import knowledge
    return bool(knowledge.pointers(text))


def knowledge_pointer_problems(repo, text):
    """(errors, warnings) of the `- knowledge:` pointer lines of a brief (§ 16.4)."""
    import knowledge
    ptrs = knowledge.pointers(text)
    if not ptrs:
        return [], []
    k = knowledge.load(repo) if (Path(repo) / "loopster" / "knowledge").is_dir() else None
    if k is None:
        return [f"knowledge pointer: {ptrs[0][0]}#{ptrs[0][1]} but this project has no loopster/knowledge/ files"], []
    errs, warns = [], []
    for f, a in ptrs:
        got = k.expand(a, f)
        if got is None:
            errs.append(f"knowledge pointer: {f}#{a} not found")
            continue
        rows = knowledge.stale_rows(repo, got)
        if rows:
            warns.append(f"knowledge pointer: {f}#{a} points to stale entries ({', '.join(r['anchor'] for r in rows)}):"
                         " run knowledge stale")
    return errs, warns


def secret_findings(text):
    """[(line number, kind)] of secret-looking values in TEXT (§ 15.4, shared with § 16). The value itself is never
    returned, so a report cannot print it. A key-like value needs a digit (names such as LOOPSTER_WEB_TOKEN pass)."""
    out = []
    for n, ln in enumerate(text.split("\n"), 1):
        for kind, rx in SECRET_PATTERNS:
            if rx.search(ln):
                out.append((n, kind))
                break
    return out


# ---------------------------------------------------------------------------------------------- the brief file

class Source:
    __slots__ = ("key", "path", "part", "sha", "line_no")

    def __init__(self, key, path, part, sha, line_no=0):
        self.key, self.path, self.part, self.sha, self.line_no = key, path, part, sha, line_no

    def line(self):
        return f"- `{self.key}` · `{self.path}` · {self.part} · sha256:{self.sha}"


class Topic:
    __slots__ = ("id", "title", "text")

    def __init__(self, tid, title, text):
        self.id, self.title, self.text = tid, title, text


class Brief:
    def __init__(self):
        self.text, self.marker, self.slug, self.built = "", False, None, None
        self.sources, self.topics, self.sections = [], [], {}
        self.shared, self.not_applicable, self.problems = "", [], []

    def source(self, key):
        return next((s for s in self.sources if s.key == key), None)

    def topic(self, tid):
        return next((t for t in self.topics if t.id == tid), None)


def parse(text):
    """A Brief. Lines it cannot read go to `problems` (check reports them); never raises on content."""
    b = Brief()
    b.text = normalise(text)
    lines = b.text.split("\n")
    b.marker = bool(lines) and lines[0].strip() == MARKER
    for ln in lines[:6]:
        m = SLUG_RE.match(ln)
        if m:
            b.slug = m.group(1)
        if ln.startswith("Built: "):
            b.built = ln[len("Built: "):].split(" · ")[0].strip()
    h2 = [(i, t) for i, lvl, t in _headings(lines) if lvl == 2]
    for n, (i, t) in enumerate(h2):
        stop = h2[n + 1][0] if n + 1 < len(h2) else len(lines)
        body = lines[i:stop]
        tm = TOPIC_RE.match(lines[i])
        if tm:
            b.topics.append(Topic(tm.group(1), tm.group(2), normalise("\n".join(body))))
            continue
        b.sections.setdefault("## " + t, (i, stop))
    if "## Sources" in b.sections:
        i, stop = b.sections["## Sources"]
        for j in range(i + 1, stop):
            ln = lines[j]
            if not ln.strip():
                continue
            m = SOURCE_RE.match(ln)
            if m:
                b.sources.append(Source(m.group(1), m.group(2), m.group(3).strip(), m.group(4), j + 1))
            else:
                b.problems.append(f"line {j + 1}: not a source line: {ln[:80]}")
    if "## Shared" in b.sections:
        i, stop = b.sections["## Shared"]
        b.shared = normalise("\n".join(lines[i:stop]))
    if "## Not applicable" in b.sections:
        i, stop = b.sections["## Not applicable"]
        for j in range(i + 1, stop):
            ln = lines[j]
            if not ln.strip():
                continue
            m = NA_RE.match(ln)
            if m:
                b.not_applicable.append((j + 1, m.group(1), m.group(2), m.group(3), m.group(4).strip()))
            elif ln.startswith("- "):
                b.problems.append(f"line {j + 1}: not a not-applicable line: {ln[:80]}")
    return b


# ---------------------------------------------------------------------------------------------- steps files

def steps_topics(steps_text):
    """[(topic id, title, [steps])] of the `## ` sections that hold steps (§ 15: topic)."""
    out, n = [], 0
    by_section = {}
    for s in common.parse_tasks(steps_text):
        by_section.setdefault(s.section, []).append(s)
    for sec, steps in by_section.items():
        n += 1
        first = (sec or "").split()[0] if (sec or "").split() else ""
        tid = first if TOPIC_ID_RE.match(first) else f"X{n}"
        title = sec or "(no section)"
        if tid == first:
            rest = title[len(first):].strip()
            title = rest[1:].strip() if rest[:1] in ("—", "-", ":") else rest or title
        out.append((tid, title, steps))
    return out


def step_topic(steps_text, sid):
    for tid, _title, steps in steps_topics(steps_text):
        if any(s.id == sid for s in steps):
            return tid
    return None


def _kit_version():
    here = Path(__file__).resolve().parent
    for p in (here.parent / "KIT_VERSION", here.parent / "VERSION", here.parent.parent / "VERSION"):
        try:
            v = p.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if v:
            return v
    return "?"


def _unique_key(key, used):
    k, n = key, 2
    while k in used:
        k, n = f"{key}-{n}", n + 1
    used.add(k)
    return k


def _required(ctx, steps_text):
    """[(key, path, part)] of the required sources that exist on this machine."""
    out = [("rules", "loopster/RULES.md", "whole"), ("tasks-header", "loopster/TASKS.md", "header")]
    for rel in ("CLAUDE.md", ".claude/CLAUDE.md"):
        if ctx.path(rel).is_file():
            out.append(("claude-repo", rel, "whole"))
            break
    if read_part(ctx, USER_CLAUDE, USER_PART) is not None:
        out.append(("claude-user", USER_CLAUDE, USER_PART))
    out.append(("prompt", "loopster/PROMPT.md", "whole"))
    return out


def _quote(items, item):
    """The shortest start of ITEM's text (at least 5 words, else the whole text) that no other item of its
    section starts with."""
    words = item.text.split()
    peers = [i.text for i in items if i is not item and i.heading == item.heading]
    for n in range(min(5, len(words)), len(words) + 1):
        q = " ".join(words[:n])
        if not any(p.startswith(q) for p in peers):
            return q
    return item.text


def _covered(b, key, items):
    """The items of rule source KEY that the brief neither copies nor lists, and the not-applicable errors."""
    body = _collapse("\n".join([b.shared] + [t.text for t in b.topics]))
    missing, errors, listed = [], [], set()
    for ln_no, k, heading, quote, reason in b.not_applicable:
        if k != key:
            continue
        if quote is None:
            hit = [n for n, it in enumerate(items) if heading in it.headings]
            if not hit:
                errors.append(f'not applicable line {ln_no}: {key} § "{heading}" matches no section')
            listed.update(hit)
            continue
        q = _collapse(quote)
        hit = [n for n, it in enumerate(items) if it.heading == heading and it.text.startswith(q)]
        if len(q.split()) < 5 and not any(items[n].text == q for n in hit):
            errors.append(f'not applicable line {ln_no}: the quote "{quote}" needs at least 5 words')
        elif not hit:
            errors.append(f'not applicable line {ln_no}: {key} § "{heading}" "{quote}" matches no item')
        elif len(hit) > 1:
            errors.append(f'not applicable line {ln_no}: {key} § "{heading}" "{quote}" matches {len(hit)} items')
        else:
            listed.update(hit)
    for n, it in enumerate(items):
        if n not in listed and it.text not in body:
            missing.append(it)
    return missing, errors


def skeleton(ctx, steps_text, slug=None, now=None):
    """§ 15.4 step 2: the brief to fill in for STEPS_TEXT."""
    steps_text = normalise(steps_text)
    slug = slug or common.program_slug(steps_text)
    topics = steps_topics(steps_text)
    used, sources = set(), []
    for key, path, part in _required(ctx, steps_text):
        used.add(key)
        text = part_text(steps_text, "header") if key == "tasks-header" else read_part(ctx, path, part)
        sources.append(Source(key, path, part, fingerprint(text if text is not None else "")))
    for ln in steps_text.split("\n"):
        if ln.startswith("Spec / plan:"):
            for rel in re.findall(r"`([^`]+)`", ln):
                try:
                    p = ctx.path(rel)
                except ValueError:
                    continue
                if p.is_file():
                    key = _unique_key("spec-" + (re.sub(r"[^a-z0-9]+", "-", p.stem.lower()).strip("-") or "doc"), used)
                    sources.append(Source(key, rel, "whole", fingerprint(read_part(ctx, rel, "whole"))))
            break
    now = now or datetime.datetime.now(datetime.timezone.utc)
    n_steps = sum(len(s) for _, _, s in topics)
    out = [MARKER, f"# Brief: {slug}", "",
           f"Built: {now:%Y-%m-%d %H:%M} UTC · kit {_kit_version()} · {n_steps} steps · topics "
           + ", ".join(t for t, _, _ in topics), "", "## Sources", ""]
    out += [s.line() for s in sources]
    out += ["", "## Shared", ""]
    for sub in SHARED_SUBS:
        out += [f"### {sub}", ""]
    for tid, title, steps in topics:
        out += [f"## Topic {tid} — {title}", "", "### Files", ""]
        seen = []
        for s in steps:
            m = re.search(r"\bFiles:(.*?)(?:\bVerify:|$)", s.line)
            for rel in re.findall(r"`([^`]+)`", m.group(1)) if m else []:
                if rel not in seen and ("/" in rel or "." in rel) and " " not in rel:
                    seen.append(rel)
        for rel in seen:
            try:
                exists = ctx.path(rel).exists()
            except ValueError:
                exists = False
            out.append(f"- `{rel}`" + ("" if exists or any(c in rel for c in "*?") else " (new)") + " — TODO")
        if seen:
            out.append("")
        for sub in TOPIC_SUBS[1:]:
            out += [f"### {sub}", ""]
    out += ["## Not applicable", ""]
    for s in sources:
        if s.key in RULE_KEYS:
            items = rule_items(read_part(ctx, s.path, s.part) or "")
            for it in items:
                out.append(f'- `{s.key}` § "{it.heading}" "{_quote(items, it)}": TODO')
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------------------------- check

class Result:
    def __init__(self):
        self.errors, self.warnings, self.stale = [], [], []

    @property
    def ok(self):
        return not self.errors

    def as_dict(self):
        return {"ok": self.ok, "errors": self.errors, "warnings": self.warnings, "stale": self.stale}


def _tokens(text):
    return len(text) // 4


def _subsections(text):
    lines = text.split("\n")
    return {t for _i, lvl, t in _headings(lines) if lvl == 3}


def _sub_lines(text, name):
    lines = text.split("\n")
    heads = _headings(lines)
    for n, (i, lvl, t) in enumerate(heads):
        if lvl == 3 and t == name:
            stop = next((j for j, l2, _ in heads[n + 1:] if l2 <= 3), len(lines))
            return lines[i + 1:stop]
    return []


def check(ctx, text, steps_text=None):
    """§ 15.4 `brief check`. STEPS_TEXT: the steps file the brief is built for (its header is `tasks-header`)."""
    r = Result()
    b = parse(text)
    if not b.marker:
        r.errors.append(f"marker line missing: the first line must be {MARKER}")
    if not b.slug:
        r.errors.append("title line missing: # Brief: <slug>")
    for sec in FIXED:
        if sec not in b.sections:
            r.errors.append(f"section missing: {sec}")
    if "## Shared" in b.sections:
        have = _subsections(b.shared)
        for sub in SHARED_SUBS:
            if sub not in have:
                r.errors.append(f"section missing: ### {sub} (in ## Shared)")
    r.errors += b.problems
    keys = [s.key for s in b.sources]
    for k in sorted({k for k in keys if keys.count(k) > 1}):
        r.errors.append(f"duplicate source key: {k}")
    if steps_text is None:
        try:
            tasks_text = ctx.tasks.read_text(encoding="utf-8", errors="replace")
        except OSError:
            tasks_text = None
    else:
        tasks_text = normalise(steps_text)
    for key, path, part in _required(ctx, tasks_text or ""):
        if key not in keys:
            r.errors.append(f"required source missing: {key}")
    texts = {}
    for s in b.sources:
        try:
            if s.key == "tasks-header" and tasks_text is not None:
                cur = part_text(tasks_text, s.part)
            else:
                if not ctx.path(s.path).is_file():
                    r.errors.append(f"source {s.key}: {s.path} does not exist")
                    continue
                cur = read_part(ctx, s.path, s.part)
        except ValueError as e:
            r.errors.append(f"source {s.key}: {e}")
            continue
        if cur is None:
            r.errors.append(f"source {s.key}: {s.part} not found in {s.path}")
            continue
        texts[s.key] = cur
        if fingerprint(cur) != s.sha:
            r.stale.append(s.key)
    if r.stale:
        r.errors.append(f"stale: {', '.join(r.stale)}; reconcile the brief, then run brief stamp")
    for s in b.sources:
        if s.key in RULE_KEYS and s.key in texts:
            missing, errs = _covered(b, s.key, rule_items(texts[s.key]))
            r.errors += errs
            r.errors += [f'not covered: {s.key} § "{it.heading}" "{" ".join(it.text.split()[:5])}"' for it in missing]
    for ln_no, k, *_ in b.not_applicable:
        if k not in RULE_KEYS or k not in keys:
            r.errors.append(f"not applicable line {ln_no}: `{k}` is not a rule source of this brief")
    for n, ln in enumerate(b.text.split("\n"), 1):
        if TODO_RE.search(ln):
            r.errors.append(f"line {n}: TODO left")
    if steps_text is not None:
        want = steps_topics(tasks_text)
        have = {t.id for t in b.topics}
        for tid, title, _ in want:
            if tid not in have:
                r.errors.append(f"topic {tid} ({title}) has no section")
        for t in b.topics:
            if t.id not in {w[0] for w in want}:
                r.warnings.append(f"topic section {t.id} has no topic in the steps file")
    for t in b.topics:
        for ln in _sub_lines(t.text, "Skills"):
            m = SKILL_PTR_RE.match(ln)
            if m and f"skill-{m.group(1)}" not in keys:
                r.errors.append(f"skill pointer without its source: skill-{m.group(1)}")
    for s in b.sources:
        if s.key.startswith("skill-") and s.key in texts:
            hit = copied_text(texts[s.key], b.text)
            if hit:
                r.errors.append(f"skill text copied from {s.key} (\"{hit[:40]}…\"): point to it instead")
    errs, warns = knowledge_pointer_problems(ctx.repo, b.text)
    r.errors += errs
    r.warnings += warns
    if pointers_present(b.text) and (ctx.repo / "loopster" / "knowledge").is_dir():
        import knowledge
        k = knowledge.load(ctx.repo)
        for t in b.topics:
            if k and knowledge.pointers(t.text):
                total = _tokens(t.text) + sum(_tokens(knowledge.section(k, a, f) or "")
                                              for f, a in knowledge.pointers(t.text))
                if total > KNOWLEDGE_TOPIC_BUDGET:
                    r.warnings.append(f"topic {t.id} with the knowledge sections it points to is about {total} "
                                      f"tokens (budget about 6,000)")
    for n, kind in secret_findings(b.text):
        r.errors.append(f"line {n}: secret-looking value ({kind}); never put secret values in a brief")
    if _tokens(b.shared) > TOKEN_BUDGET:
        r.warnings.append(f"shared part is about {_tokens(b.shared)} tokens (budget about 3,000)")
    for t in b.topics:
        if _tokens(t.text) > TOKEN_BUDGET:
            r.warnings.append(f"topic {t.id} is about {_tokens(t.text)} tokens (budget about 3,000)")
        missing_subs = [s for s in TOPIC_SUBS if s not in _subsections(t.text)]
        if missing_subs:
            r.warnings.append(f"topic {t.id}: subsection missing: " + ", ".join(missing_subs))
        for ln in _sub_lines(t.text, "Files"):
            m = FILE_LINE_RE.match(ln)
            if not m or "(new)" in m.group(2).split("—")[0] or any(c in m.group(1) for c in "*?"):
                continue
            try:
                ok = ctx.path(m.group(1)).exists()
            except ValueError:
                ok = False
            if not ok:
                r.warnings.append(f"topic {t.id}: file map path does not exist and is not marked (new): {m.group(1)}")
    return r


# ---------------------------------------------------------------------------------------------- stale, snapshots

def snap_dir(ctx, slug):
    return ctx.repo / "loopster" / ".state" / "brief-snap" / slug


def _current(ctx, s, tasks_text=None):
    try:
        if s.key == "tasks-header" and tasks_text is not None:
            return part_text(tasks_text, s.part)
        return read_part(ctx, s.path, s.part)
    except ValueError:
        return None


def write_snapshots(ctx, b, tasks_text=None):
    """Snapshot every source whose current text matches its recorded fingerprint; returns the keys written."""
    d = snap_dir(ctx, b.slug or "program")
    d.mkdir(parents=True, exist_ok=True)
    done = []
    for s in b.sources:
        cur = _current(ctx, s, tasks_text)
        if cur is not None and fingerprint(cur) == s.sha:
            (d / f"{s.key}.txt").write_text(cur + "\n", encoding="utf-8", newline="\n")
            done.append(s.key)
    return done


def _old_text(ctx, b, s):
    try:
        old = (snap_dir(ctx, b.slug or "program") / f"{s.key}.txt").read_bytes()
    except OSError:
        return None
    return normalise(old) if fingerprint(old) == s.sha else None


def stale(ctx, b, step=None, tasks_text=False, knowledge=False):
    """§ 15.3: {"state", "topic", "stale": [...], "report"} (report "" when fresh). TASKS_TEXT: the program's
    steps file text (a queued or archived program); default: loopster/TASKS.md. KNOWLEDGE (§ 16.4): also check the
    knowledge entries the shared part and the step's topic section point to (all topics without a step); the
    result then has a "knowledge" list and the report a second block."""
    res = _brief_stale(ctx, b, step, tasks_text)
    if not knowledge:
        return res
    rows, total = _knowledge_stale(ctx, b, res["topic"] if step else None, bool(step))
    res["knowledge"] = rows
    if rows:
        block = "\n".join([f"Knowledge stale: {len(rows)} of {total} sections this step reads have changed sources."]
                          + [_krow(r) for r in rows]
                          + ["Check these sections against the files named: the files win over the knowledge."]) + "\n"
        res["state"] = "stale"
        res["report"] = (res["report"] + block) if res["report"] else block
    return res


def _krow(r):
    import knowledge
    return knowledge.row_line(r)


def _knowledge_stale(ctx, b, tid, by_step):
    """(stale rows, number of entries read) of the entries the brief points to (§ 16.4)."""
    import knowledge
    if not knowledge.in_use(ctx.repo):
        return [], 0
    k = knowledge.load(ctx.repo)
    if k is None:
        return [], 0
    if by_step:
        t = b.topic(tid) if tid else None
        texts = [b.shared] + ([t.text] if t else [])
    else:
        texts = [b.shared] + [t.text for t in b.topics]
    sel = knowledge.pointed_entries(k, texts)
    return knowledge.stale_rows(ctx.repo, sel), len(sel)


def _brief_stale(ctx, b, step=None, tasks_text=False):
    if tasks_text is False:
        try:
            tasks_text = ctx.tasks.read_text(encoding="utf-8", errors="replace")
        except OSError:
            tasks_text = None
    topic = step_topic(tasks_text, step) if step and tasks_text else None
    rows, body, budget = [], [], ALL_LINES
    for s in b.sources:
        cur = _current(ctx, s, tasks_text)
        where = f"{s.key} ({s.path}, {s.part})"
        if cur is None:
            rows.append({"key": s.key, "path": s.path, "part": s.part, "change": "missing", "old": "none", "lines": 0})
            body.append(f"- {where}: missing on this machine; the brief's copy stands")
            continue
        if fingerprint(cur) == s.sha:
            continue
        old = _old_text(ctx, b, s)
        row = {"key": s.key, "path": s.path, "part": s.part, "change": "changed",
               "old": "snapshot" if old is not None else "none", "lines": 0}
        rows.append(row)
        if s.key == "prompt":
            body.append(f"- {where}: changed; it is your prompt already, nothing to read")
            if old is not None:
                row["lines"] = len(_diff(old, cur))
            continue
        if old is None:
            body.append(f"- {where}: changed; old text not available: read this part")
            continue
        diff = _diff(old, cur)
        row["lines"] = len(diff)
        body.append(f"- {where}: changed")
        show = diff[:min(PER_SOURCE_LINES, budget)]
        budget -= len(show)
        body += [f"  {d[0]} {d[1:]}".rstrip() if d[1:] else f"  {d[0]}" for d in show]
        if len(diff) > len(show):
            body.append(f"  … {len(diff) - len(show)} more changed lines: read {s.path}, {s.part}")
    if not rows:
        return {"state": "fresh", "topic": topic, "stale": [], "report": ""}
    head = (f"Brief stale: {len(rows)} of {len(b.sources)} sources changed since the brief was built"
            + (f" ({b.built})." if b.built else "."))
    report = "\n".join([head] + body + ["The changed lines above win over the brief."]) + "\n"
    return {"state": "stale", "topic": topic, "stale": rows, "report": report}


def _diff(old, new):
    return [d for d in difflib.unified_diff(old.split("\n"), new.split("\n"), n=0, lineterm="")
            if not d.startswith(("---", "+++", "@@"))]


def topic_text(ctx, b, step):
    """§ 15.2: the shared part, the step's topic section (or the missing-topic line) and the stale report."""
    try:
        tasks_text = ctx.tasks.read_text(encoding="utf-8", errors="replace")
    except OSError:
        tasks_text = ""
    tid = step_topic(tasks_text, step)
    parts = [b.shared]
    t = b.topic(tid) if tid else None
    parts.append(t.text if t else NO_TOPIC.format(tid or f"the topic of {step}"))
    import knowledge
    if knowledge.in_use(ctx.repo):
        parts.append(knowledge.inline_block(ctx.repo, [b.shared] + ([t.text] if t else [])).rstrip("\n"))
    try:
        rep = (ctx.repo / "loopster" / ".state" / "brief-stale").read_text(encoding="utf-8").strip()
    except OSError:
        rep = ""
    if rep:
        parts.append(rep)
    return "\n\n".join(p for p in parts if p) + "\n"


def stamp(ctx, b, tasks_text=None):
    """The brief text with every fingerprint renewed; the caller has checked that nothing but staleness is wrong."""
    lines = b.text.split("\n")
    for s in b.sources:
        cur = _current(ctx, s, tasks_text)
        s.sha = fingerprint(cur if cur is not None else "")
        lines[s.line_no - 1] = s.line()
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------------------------- views (§ 15.5)

def brief_rel(tasks_text):
    """The brief path the `Brief:` line of a TASKS header names (relative to the repository), else None."""
    for ln in part_text(tasks_text or "", "whole").split("\n"):
        m = BRIEF_LINE_RE.match(ln)
        if m:
            return m.group(1)
    return None


def program_state(repo, enabled=True, tasks_path=None):
    """§ 15.5 status object of the program whose TASKS header has a `Brief:` line, None without one:
    {"state": "on|off|stale", "file", "stale": [source keys], "reason": why off or None}. Same states as the
    runner's brief_prepare: LOOPSTER_BRIEF=0 and a missing or unreadable brief are `off`."""
    ctx = Ctx(repo)
    try:
        text = Path(tasks_path or ctx.tasks).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    rel = brief_rel(text)
    if not rel:
        return None
    out = {"state": "off", "file": rel, "stale": [], "reason": None}
    if not enabled:
        out["reason"] = "LOOPSTER_BRIEF=0"
        return out
    try:
        b = parse(ctx.path(rel).read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        out["reason"] = f"missing {rel}"
        return out
    if not b.marker or not b.slug:
        out["reason"] = f"{rel} missing or not a brief"
        return out
    res = stale(ctx, b)
    out["state"] = "on" if res["state"] == "fresh" else "stale"
    out["stale"] = [r["key"] for r in res["stale"]]
    return out


def state_line(st):
    """`brief: on`, `brief: off (LOOPSTER_BRIEF=0)`, `brief: stale (rules, spec-15)`; "" for None."""
    if not st:
        return ""
    if st["state"] == "stale":
        return "brief: stale (%s)" % ", ".join(st["stale"])
    if st["state"] == "off":
        return "brief: off" + (" (%s)" % st["reason"] if st.get("reason") else "")
    return "brief: on"


def program_brief(repo, tasks_path, origin):
    """(brief path, path shown) of a program's brief, or None: the active program's `Brief:` line, a queued
    program's loopster/queue/briefs/<slug>.md, an archived program's <archive dir>/brief.md (§ 15.1)."""
    repo = Path(repo)
    try:
        text = Path(tasks_path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if origin == "archived":
        p = Path(tasks_path).parent / "brief.md"
    elif origin == "queued":
        slug = next((m.group(1) for m in (common.PROGRAM_RE.match(ln.strip()) for ln in text.split("\n")[:5]) if m),
                    None)
        if not slug:
            return None
        p = repo / "loopster" / "queue" / "briefs" / f"{slug}.md"
    else:
        rel = brief_rel(text)
        if not rel:
            return None
        try:
            p = Ctx(repo).path(rel)
        except ValueError:
            return None
    if not p.is_file():
        return None
    try:
        shown = p.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        shown = p.name
    return p, shown


def view(ctx, b, brief_file, tasks_text=None):
    """§ 15.5 GET /api/brief body (unmasked; the web server masks every text): build line, sources with their
    state, shared part, topics (the topic of the program's first open step in `current_topic`), not-applicable
    lines. TASKS_TEXT: the program's steps file (its `tasks-header` source and current topic)."""
    changed = {r["key"]: r["change"] for r in stale(ctx, b, tasks_text=tasks_text)["stale"]}
    step = next((st.id for st in common.parse_tasks(tasks_text) if st.state == "open"), None) if tasks_text else None
    lines = b.text.split("\n")
    na = []
    if "## Not applicable" in b.sections:
        i, stop = b.sections["## Not applicable"]
        na = [ln for ln in lines[i + 1:stop] if ln.strip()]
    built = next((ln for ln in lines[:8] if ln.startswith("Built: ")), "")
    stale_keys = list(changed)
    return {
        "version": 1, "slug": b.slug, "file": brief_file, "built": built,
        "state": "stale" if stale_keys else "on", "stale": stale_keys,
        "sources": [{"key": s.key, "path": s.path, "part": s.part,
                     "state": {"changed": "stale", "missing": "missing"}.get(changed.get(s.key), "fresh")}
                    for s in b.sources],
        "shared": b.shared,
        "topics": [{"id": t.id, "title": t.title, "text": t.text} for t in b.topics],
        "current_topic": step_topic(tasks_text, step) if step and tasks_text else None,
        "not_applicable": na,
    }


# ---------------------------------------------------------------------------------------------- gain (§ 15.5)

GAIN_MIN_ROWS = 5
GAIN_FIELDS = ("num_turns", "tokens_total", "secs")


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    return None if not n else (xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2)


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def gain_rows(loop_dir):
    """First attempts that ended `done`, from loopster/metrics.jsonl and loopster/archive/*/metrics.jsonl."""
    import glob
    import json
    files = [os.path.join(loop_dir, "metrics.jsonl")] + sorted(glob.glob(os.path.join(loop_dir, "archive", "*",
                                                                                     "metrics.jsonl")))
    rows = []
    for f in files:
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                for ln in fh:
                    try:
                        r = json.loads(ln)
                    except ValueError:
                        continue
                    if not isinstance(r, dict) or r.get("outcome") != "done" or str(r.get("attempt", "1")) != "1":
                        continue
                    if r.get("kind") not in (None, "step"):
                        continue
                    rows.append(r)
        except OSError:
            continue
    return rows


def gain(loop_dir):
    """Per rung: the `none` (no brief field), `on` and `stale` sides with count, median and mean of turns,
    tokens and seconds, and the change of the `on` side against `none` in % (negative = fewer). `off` rows are
    left out; a side with fewer than GAIN_MIN_ROWS rows has no figures (`enough`: false)."""
    by = {}
    for r in gain_rows(loop_dir):
        side = r.get("brief") or "none"
        if side not in ("none", "on", "stale"):
            continue
        by.setdefault(r.get("rung") or "?", {}).setdefault(side, []).append(r)
    out = []
    for rung in sorted(by):
        row = {"rung": rung, "sides": {}, "change_pct": {}}
        for side in ("none", "on", "stale"):
            rs = by[rung].get(side, [])
            d = {"count": len(rs), "enough": len(rs) >= GAIN_MIN_ROWS}
            for fld in GAIN_FIELDS:
                xs = [x for x in (_num(r.get(fld)) for r in rs) if x is not None]
                d[fld] = {"median": _median(xs), "mean": (sum(xs) / len(xs)) if xs else None} if d["enough"] else None
            row["sides"][side] = d
        a, b = row["sides"]["none"], row["sides"]["on"]
        for fld in GAIN_FIELDS:
            am = a[fld]["median"] if a["enough"] and a[fld] else None
            bm = b[fld]["median"] if b["enough"] and b[fld] else None
            row["change_pct"][fld] = ((bm - am) / am * 100) if am and bm is not None else None
        out.append(row)
    return {"version": 1, "rungs": out}


def gain_text(g):
    if not g["rungs"]:
        return "brief gain: no finished first attempts in the metrics yet"
    out = ["brief gain: first attempts that ended done, per rung (median / mean; change = brief on vs no brief)"]
    for row in g["rungs"]:
        out.append(f"{row['rung']}:")
        for side, label in (("none", "no brief"), ("on", "brief on"), ("stale", "brief stale")):
            d = row["sides"][side]
            if not d["count"] and side == "stale":
                continue
            if not d["enough"]:
                out.append(f"  {label:<11} {d['count']:>4} rows: not enough data")
                continue
            cells = []
            for fld in GAIN_FIELDS:
                m = d[fld]
                cells.append(f"{fld} {m['median']:.0f} / {m['mean']:.0f}" if m["median"] is not None else f"{fld} n/a")
            out.append(f"  {label:<11} {d['count']:>4} rows: " + " · ".join(cells))
        ch = [f"{fld} {v:+.0f}%" for fld, v in row["change_pct"].items() if v is not None]
        out.append("  change      " + (" · ".join(ch) if ch else "not enough data"))
    return "\n".join(out)


# ---------------------------------------------------------------------------------------------- CLI

class _Usage(Exception):
    pass


class _Refused(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _Usage(message)


def _read(path, what="brief"):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        raise _Refused(f"cannot read {what} {path}: {e.strerror or e}")


def _brief_path(ctx, given):
    if given:
        return Path(given)
    try:
        text = ctx.tasks.read_text(encoding="utf-8", errors="replace")
    except OSError:
        raise _Refused(f"no brief given and {ctx.tasks} cannot be read")
    for ln in part_text(text, "whole").split("\n"):
        m = BRIEF_LINE_RE.match(ln)
        if m:
            return ctx.repo / m.group(1)
    raise _Refused("this program has no brief (no Brief: line in loopster/TASKS.md)")


def _load(ctx, given):
    p = _brief_path(ctx, given)
    b = parse(_read(p))
    if not b.marker or not b.slug:
        raise _Refused(f"{p} is not a brief (marker or title line missing)")
    return p, b


def _queued_steps(ctx, brief_path):
    """The text of the queued program file a brief in loopster/queue/briefs/<slug>.md is built for (its first line
    `<!-- program: <slug> -->`), or None for any other brief (S039: check, stamp and stale default to it)."""
    bp = Path(brief_path)
    qdir = ctx.repo / "loopster" / "queue"
    try:
        if bp.resolve().parent != (qdir / "briefs").resolve():
            return None
    except OSError:
        return None
    for q in sorted(qdir.glob("*.md")):
        try:
            text = q.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        m = common.PROGRAM_RE.match(text.split("\n", 1)[0].strip())
        if m and m.group(1) == bp.stem:
            return normalise(text)
    return None


def cmd_skeleton(a, ctx):
    text = skeleton(ctx, _read(a.steps, "steps file"), slug=a.slug)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {a.out}")
    else:
        sys.stdout.write(text)
    return common.OK


def cmd_check(a, ctx):
    p = _brief_path(ctx, a.brief)
    steps = _read(a.steps, "steps file") if a.steps else _queued_steps(ctx, p)
    r = check(ctx, _read(p), steps_text=steps)
    lines = [f"error: {e}" for e in r.errors] + [f"warning: {w}" for w in r.warnings]
    lines.append(f"{p}: {'ok' if r.ok else 'failed'} ({len(r.errors)} errors, {len(r.warnings)} warnings)")
    common.emit(r.as_dict(), a.json, "\n".join(lines))
    return common.OK if r.ok else common.FAILED


def cmd_stale(a, ctx):
    p, b = _load(ctx, a.brief)
    q = _queued_steps(ctx, p)
    res = stale(ctx, b, step=a.step, tasks_text=False if q is None else q, knowledge=not a.no_knowledge)
    if a.write:
        w = Path(a.write)
        if res["state"] == "stale":
            w.parent.mkdir(parents=True, exist_ok=True)
            w.write_text(res["report"], encoding="utf-8", newline="\n")
        elif w.exists():
            w.unlink()
    obj = {k: res[k] for k in ("state", "topic", "stale", "knowledge") if k in res}
    common.emit(obj, a.json, res["report"] or "brief: fresh")
    return common.OK if res["state"] == "fresh" else common.FAILED


def cmd_topic(a, ctx):
    if not common.STEP_LINE_RE.match(f"- [ ] **{a.step}**"):
        raise _Usage(f"not a step id: {a.step}")
    _p, b = _load(ctx, a.brief)
    sys.stdout.write(topic_text(ctx, b, a.step))
    return common.OK


def cmd_stamp(a, ctx):
    p, b = _load(ctx, a.brief)
    steps = normalise(_read(a.steps, "steps file")) if a.steps else _queued_steps(ctx, p)
    r = check(ctx, b.text, steps_text=steps)
    other = [e for e in r.errors if not e.startswith("stale: ")]
    if other:
        sys.stderr.write("brief.py: stamp refused: check reports errors besides stale fingerprints:\n"
                         + "".join(f"  {e}\n" for e in other))
        return common.REFUSED
    text = stamp(ctx, b, steps)
    p.write_text(text, encoding="utf-8", newline="\n")
    write_snapshots(ctx, parse(text), steps)
    print(f"stamped {p}" + (f" (was stale: {', '.join(r.stale)})" if r.stale else ""))
    return common.OK


def cmd_gain(a, ctx):
    loop_dir = a.loop_dir or str(ctx.repo / "loopster")
    g = gain(loop_dir)
    common.emit(g, a.json, gain_text(g))
    return common.OK


def cmd_snapshot(a, ctx):
    _p, b = _load(ctx, a.brief)
    keys = write_snapshots(ctx, b)
    common.emit({"slug": b.slug, "written": keys}, a.json, f"snapshots of {b.slug}: {', '.join(keys) or 'none'}")
    return common.OK


def main(argv=None):
    p = _Parser(prog="brief.py", description="Program briefs (FEATURES § 15).")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("skeleton", help="the brief to fill in for a steps file")
    s.add_argument("steps")
    s.add_argument("--out")
    s.add_argument("--slug")
    c = sub.add_parser("check", help="format, fingerprints, coverage, skill text, secrets")
    c.add_argument("brief", nargs="?")
    c.add_argument("--steps")
    st = sub.add_parser("stale", help="the sources changed since the brief was built, with their changed lines")
    st.add_argument("--brief")
    st.add_argument("--step")
    st.add_argument("--write")
    st.add_argument("--no-knowledge", action="store_true", help="leave the knowledge files out (LOOPSTER_KNOWLEDGE=0)")
    t = sub.add_parser("topic", help="what a worker reads: shared part, its topic section, the stale report")
    t.add_argument("step")
    t.add_argument("--brief")
    sp = sub.add_parser("stamp", help="renew the fingerprints and snapshots after reconciling the brief")
    sp.add_argument("brief", nargs="?")
    sp.add_argument("--steps")
    sn = sub.add_parser("snapshot", help="write the source snapshots (new_program after installing a brief)")
    sn.add_argument("brief", nargs="?")
    g = sub.add_parser("gain", help="turns, tokens and time per rung with and without a brief (metrics)")
    g.add_argument("--loop-dir")
    for x in (s, c, st, t, sp, sn, g):
        x.add_argument("--repo", default=".")
        x.add_argument("--json", action="store_true")
    try:
        a = p.parse_args(argv)
        if a.cmd is None:
            raise _Usage("subcommand: skeleton | check | stale | topic | stamp | snapshot | gain")
        ctx = Ctx(a.repo)
        return {"skeleton": cmd_skeleton, "check": cmd_check, "stale": cmd_stale, "topic": cmd_topic,
                "stamp": cmd_stamp, "snapshot": cmd_snapshot, "gain": cmd_gain}[a.cmd](a, ctx)
    except _Usage as e:
        sys.stderr.write(f"brief.py: {e}\n")
        return common.USAGE
    except _Refused as e:
        sys.stderr.write(f"brief.py: {e}\n")
        return common.REFUSED
    except Exception as e:   # noqa: BLE001 — § 0.2: a crash is exit 4, never a traceback the runner must parse
        sys.stderr.write(f"brief.py: internal error: {e}\n")
        return common.INTERNAL


if __name__ == "__main__":
    common.utf8_stdio()
    sys.exit(main())
