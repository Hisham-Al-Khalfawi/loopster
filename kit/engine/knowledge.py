"""Project knowledge files (FEATURES § 16; S036): `loopster/knowledge/map.md`, `facts.md` and `contracts.md`, the lasting
map / facts / contracts of a project, read in slices by anchor and kept current by per-source fingerprints.

    python3 -B loopster/engine/knowledge.py stale    [<anchor>…] [--repo <dir>] [--json]
    python3 -B loopster/engine/knowledge.py stamp    <anchor>… | --all [--repo <dir>]
    python3 -B loopster/engine/knowledge.py section  <anchor> [--repo <dir>] [--json]
    python3 -B loopster/engine/knowledge.py check    [--repo <dir>] [--json]
    python3 -B loopster/engine/knowledge.py skeleton [--repo <dir>] [--out-dir <dir>]

`--repo` defaults to the current folder; the files are read from <repo>/loopster/knowledge/. Source paths are relative
to the repository; the § 15.1 normalising and the first 12 hex digits of SHA-256 give the fingerprints.

Exit codes (§ 0.2): 0 ok / fresh, 1 check failed / stale, 2 usage error, 3 refused (no knowledge files, unknown
anchor, a missing source on stamp, skeleton over an existing file), 4 internal error."""
import argparse
import datetime
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import brief   # noqa: E402
import common  # noqa: E402

MARKER = "<!-- loop-" + "knowledge: 1 -->"   # built, so this public file holds no marker line (privacy_scan)
FILES = ("map.md", "facts.md", "contracts.md")
ANCHOR_TAIL_RE = re.compile(r"\s*\{#([^}]*)\}\s*$")
ANCHOR_ID_RE = re.compile(r"^k-([a-z0-9]+(?:-[a-z0-9]+)*)\Z")
SOURCES_PREFIX = "Sources:"
# § 18.1: learned pitfalls live in one area of facts.md, written only by pitfalls.py through learned_put/remove
PITFALL_AREA = "k-pitfalls"
PITFALL_HEADING = "## Learned pitfalls {#k-pitfalls}"
PITFALL_LEAD = ("Learned by Loopster from failed attempts (`loopster pitfalls list`); written and removed by Loopster; "
                "drop one with `loopster pitfalls drop <anchor>`.")
PITFALL_ENTRY_MAX = 150
LEARNED_PREFIX = "Learned:"
LEARNED_RE = re.compile(r"^Learned: \d{4}-\d{2}-\d{2} · confirmations \d+ · evidence [a-z0-9][a-z0-9-]* S[0-9][0-9a-z]*/\d+"
                        r"(?:(?:, |; [a-z0-9][a-z0-9-]* )S[0-9][0-9a-z]*/\d+)*(?: \+\d+ more)?$")
SOURCE_RE = re.compile(r'`([^`]+)`(?: (whole|outline|section "[^"]*"|block [A-Za-z0-9_.-]+))? @([0-9a-f]{12})')
LINK_RE = re.compile(r"\]\(((?:map|facts|contracts)\.md)?#(k-[^)\s]*)\)")
POINTER_RE = re.compile(r"^\s*- knowledge: ((?:map|facts|contracts)\.md)#(k-[a-z0-9-]+)(?:\s+—.*)?\s*$")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)\b")
EMAIL_OK = ("example.com", "example.org", "example.net")
HOME_RE = re.compile(r"(?:/home/|/Users/)[A-Za-z0-9._-]+/|\b[A-Za-z]:[\\/][Uu][Ss][Ee][Rr][Ss][\\/][A-Za-z0-9._ -]+[\\/]")
RULE_FILES = ("loopster/RULES.md", "CLAUDE.md", ".claude/CLAUDE.md")
ENTRY_WARN, ENTRY_MAX, AREA_WARN, FILE_WARN = 500, 1000, 3000, 15000
INLINE_HEAD = "## Knowledge (inlined from loopster/knowledge/)"

OUTLINE = {
    ".py": [r"^\s*(async\s+)?def \w+", r"^\s*class \w+", r"^[A-Z][A-Z0-9_]* *="],
    ".sh": [r"^\s*(function\s+)?[A-Za-z_][A-Za-z0-9_:-]*\s*\(\)"],
    ".ps1": [r"^\s*function\s+[\w-]+"],
    ".js": [r"^\s*(export\s+)?(default\s+)?(async\s+)?function\b", r"^\s*(export\s+)?class\b",
            r"^\s*(export\s+)?(const|let)\s+\w+\s*=\s*(async\s*)?(\(|function\b)"],
}
for _a, _b in ((".bash", ".sh"), (".psm1", ".ps1"), (".mjs", ".js"), (".cjs", ".js"), (".ts", ".js"), (".tsx", ".js")):
    OUTLINE[_a] = OUTLINE[_b]
OUTLINE_RE = {ext: [re.compile(p) for p in pats] for ext, pats in OUTLINE.items()}

# skeleton (§ 16.3); a folder walk outside git skips the same
LOCKFILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "Cargo.lock", "poetry.lock", "Pipfile.lock",
             "go.sum", "Gemfile.lock", "composer.lock"}
SKIP_DIRS = {"dist", "build", "out", "target", ".next", "coverage", "__pycache__", ".venv", "venv", "vendor",
             "third_party", "node_modules"}
CODE_EXT = set(OUTLINE) | {".go", ".rs", ".java", ".kt", ".rb", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".php",
                           ".swift", ".scala", ".lua", ".pl", ".sql", ".html", ".css", ".vue", ".svelte"}
MAX_CODE_PER_FOLDER, MAX_ENTRIES, MAX_BYTES = 20, 200, 1024 * 1024
FACT_AREAS = ("Stack", "Commands", "Environment", "Schemas", "Invariants")
CONTRACT_AREAS = ("Routes", "Data", "CLI", "Settings", "Boundaries")


# ---------------------------------------------------------------------------------------------- sources

class Src:
    __slots__ = ("path", "part", "fp")

    def __init__(self, path, part, fp):
        self.path, self.part, self.fp = path, part, fp

    @property
    def label(self):
        return self.path if self.part == "whole" or self.path.endswith("/") else f"{self.path} ({self.part.split()[0]})"

    def text(self):
        part = "" if self.part == "whole" else f" {self.part}"
        return f"`{self.path}`{part} @{self.fp}"


def parse_sources(rest):
    """The sources of a `Sources:` line (the text after the prefix); ValueError when it does not parse."""
    rest, out, pos = rest.strip(), [], 0
    while True:
        m = SOURCE_RE.match(rest, pos)
        if not m:
            raise ValueError(f"cannot parse the source at: {rest[pos:pos + 40] or '(end of line)'}")
        out.append(Src(m.group(1), m.group(2) or "whole", m.group(3)))
        pos = m.end()
        if pos == len(rest):
            return out
        if not rest.startswith(" · ", pos):
            raise ValueError(f"expected ' · ' between sources at: {rest[pos:pos + 40]}")
        pos += 3


def check_path(path):
    """ValueError unless PATH is relative to the repository, with forward slashes, inside it."""
    if (not path or path.startswith(("~", "/")) or "\\" in path or re.match(r"^[A-Za-z]:", path)
            or ".." in path.split("/")):
        raise ValueError(f"source path must be relative to the repository, with /, inside it: {path}")


def _skipped_name(name, is_dir):
    if is_dir:
        return name in SKIP_DIRS or (name.startswith(".") and name != ".github") or name in ("loopster", "loop")  # names: old (the link)
    return name in LOCKFILES


def walk_files(root, rel_dir="", top=True):
    """Sorted repository-relative paths under REL_DIR, skipping what skeleton skips (outside git)."""
    base = Path(root) / rel_dir if rel_dir else Path(root)
    out = []
    for cur, dirs, files in os.walk(base):
        rel_cur = os.path.relpath(cur, root).replace(os.sep, "/")
        rel_cur = "" if rel_cur == "." else rel_cur
        dirs[:] = sorted(d for d in dirs if not (_skipped_name(d, True) and (d not in ("loopster", "loop") or rel_cur == "")))  # names: old (the link)
        for f in files:
            if not _skipped_name(f, False):
                out.append(f"{rel_cur}/{f}" if rel_cur else f)
    return sorted(out)


def _git_files(root, rel_dir):
    try:
        p = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", rel_dir or "."],
                           capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    return sorted(x for x in p.stdout.decode("utf-8", "replace").split("\0") if x)


def _is_git(root):
    return (Path(root) / ".git").exists()


def folder_files(root, rel_dir):
    if _is_git(root):
        got = _git_files(root, rel_dir)
        if got is not None:
            return got
    return walk_files(root, rel_dir)


def outline(text, ext):
    """The definition lines of a code file (§ 16.1); ValueError for a type without an outline."""
    lines = brief.normalise(text).split("\n")
    if ext == ".md":
        return "\n".join(lines[i] for i, _lvl, _t in brief._headings(lines))
    pats = OUTLINE_RE.get(ext)
    if pats is None:
        raise ValueError(f"no outline for {ext or 'files without an extension'}: use whole or a block")
    return "\n".join(ln for ln in lines if any(p.match(ln) for p in pats))


def source_text(root, src):
    """The normalised text of a source (None when the file, folder or part is missing); ValueError for a bad path
    or part."""
    check_path(src.path)
    p = Path(root) / src.path
    if src.path.endswith("/"):
        if src.part != "whole":
            raise ValueError(f"a folder takes no part: {src.path}")
        if not p.is_dir():
            return None
        return "\n".join(folder_files(root, src.path.rstrip("/")))
    if src.part == "outline":
        ext = os.path.splitext(src.path)[1].lower()
        if ext != ".md" and ext not in OUTLINE_RE:
            raise ValueError(f"no outline for {ext or 'files without an extension'}: use whole or a block")
        try:
            return outline(p.read_bytes().decode("utf-8", "replace"), ext)
        except OSError:
            return None
    kind, _arg = brief.parse_part(src.part)
    if kind == "header":
        raise ValueError("part header is for briefs only")
    try:
        data = p.read_bytes()
    except OSError:
        return None
    return brief.part_text(brief.normalise(data), src.part)


def short_fp(text):
    return brief.fingerprint(text)[:12]


# ---------------------------------------------------------------------------------------------- the files

class Entry:
    def __init__(self, file, anchor, heading, start):
        self.file, self.anchor, self.heading, self.start, self.end = file, anchor, heading, start, start + 1
        self.sources, self.sources_line, self.sources_error = [], None, None
        self.area, self.learned_line = None, None


class Area(Entry):
    def __init__(self, *a):
        super().__init__(*a)
        self.entries = []


class KFile:
    def __init__(self, name, text):
        self.name, self.text = name, brief.normalise(text)
        self.lines = self.text.split("\n")
        self.marker = self.lines[0].strip() == MARKER
        self.areas, self.entries, self.problems = [], [], []

    def section_text(self, e):
        return "\n".join(self.lines[e.start:e.end]).rstrip("\n")


class Knowledge:
    def __init__(self, root):
        self.root, self.files = Path(root), {}

    @property
    def entries(self):
        return [e for n in FILES if n in self.files for e in self.files[n].entries]

    def anchors(self):
        """{anchor: Entry or Area} of the first occurrence."""
        out = {}
        for n in FILES:
            if n in self.files:
                f = self.files[n]
                for x in f.areas + f.entries:
                    if x.anchor and x.anchor not in out:
                        out[x.anchor] = x
        return out

    def entry(self, anchor):
        return next((e for e in self.entries if e.anchor == anchor), None)

    def find(self, anchor, file=None):
        for n in ([file] if file else FILES):
            f = self.files.get(n)
            if f:
                for x in f.areas + f.entries:
                    if x.anchor == anchor:
                        return x
        return None

    def expand(self, anchor, file=None):
        """The entries an anchor names (an area names its entries); None when unknown."""
        x = self.find(anchor, file)
        if x is None:
            return None
        return list(x.entries) if isinstance(x, Area) else [x]


def parse_file(name, text):
    f = KFile(name, text)
    lines, heads = f.lines, brief._headings(f.lines)
    area = None
    for n, (i, lvl, title) in enumerate(heads):
        if lvl not in (2, 3):
            continue
        m = ANCHOR_TAIL_RE.search(title)
        anchor = None
        if not m:
            f.problems.append(f"{name} line {i + 1}: heading without an anchor {{#k-<id>}}: {lines[i][:60]}")
        else:
            idm = ANCHOR_ID_RE.match(m.group(1))
            if not idm or len(idm.group(1)) > 40:
                f.problems.append(f"{name} line {i + 1}: malformed anchor {{#{m.group(1)}}} (k-<id>, a-z 0-9 -, at most 40)")
            else:
                anchor = m.group(1)
        stop = next((j for j, l2, _ in heads[n + 1:] if l2 <= lvl), len(lines))
        if lvl == 2:
            area = Area(name, anchor, lines[i], i)
            area.end = stop
            f.areas.append(area)
            continue
        e = Entry(name, anchor, lines[i], i)
        e.end = next((j for j, l2, _ in heads[n + 1:] if l2 <= 3), len(lines))
        first = next((k for k in range(i + 1, e.end) if lines[k].strip()), None)
        e.area = area.anchor if area is not None else None
        if first is not None and lines[first].startswith(LEARNED_PREFIX):
            e.learned_line = first
        if first is not None and lines[first].startswith(SOURCES_PREFIX):
            e.sources_line = first
            try:
                e.sources = parse_sources(lines[first][len(SOURCES_PREFIX):])
            except ValueError as ex:
                e.sources_error = str(ex)
        if area is not None:
            area.entries.append(e)
        f.entries.append(e)
    return f


def knowledge_dir(root):
    return Path(root) / "loopster" / "knowledge"


def load(root):
    """The knowledge files of a project, or None when it has none of the three."""
    k = Knowledge(root)
    for n in FILES:
        p = knowledge_dir(root) / n
        try:
            k.files[n] = parse_file(n, p.read_bytes().decode("utf-8", "replace"))
        except OSError:
            continue
    return k if k.files else None


def in_use(root):
    """§ 16.5: the files are used when loopster/knowledge/map.md exists and LOOPSTER_KNOWLEDGE is not 0."""
    return os.environ.get("LOOPSTER_KNOWLEDGE", "1") != "0" and (knowledge_dir(root) / "map.md").is_file()


# ---------------------------------------------------------------------------------------------- stale, stamp

def entry_state(root, e):
    """(changed labels, missing paths) of an entry."""
    changed, missing = [], []
    for s in e.sources:
        try:
            cur = source_text(root, s)
        except ValueError:
            cur = None
        if cur is None:
            missing.append(s.path)
        elif short_fp(cur) != s.fp:
            changed.append(s.label)
    return changed, missing


def stale_rows(root, entries):
    rows = []
    for e in entries:
        if not e.anchor or e.sources_error or not e.sources or e.area == PITFALL_AREA:
            continue
        ch, mi = entry_state(root, e)
        if ch or mi:
            rows.append({"anchor": e.anchor, "file": e.file, "changed": ch, "missing": mi})
    return rows


def row_line(r):
    bits = [f"{c} changed" for c in r["changed"]] + [f"{m} missing" for m in r["missing"]]
    return f"- {r['file']}#{r['anchor']}: " + "; ".join(bits)


def stale(root, k, anchors=None):
    """§ 16.2 `stale`: {"state", "entries", "total", "report"}; KeyError(anchor) for an unknown anchor."""
    if anchors:
        sel = []
        for a in anchors:
            got = k.expand(a)
            if got is None:
                raise KeyError(a)
            sel += [e for e in got if e not in sel]
    else:
        sel = k.entries
    rows = stale_rows(root, sel)
    if not rows:
        return {"state": "fresh", "entries": [], "total": len(sel),
                "report": f"Knowledge: fresh ({len(sel)} entries)."}
    report = "\n".join([f"Knowledge stale: {len(rows)} of {len(sel)} entries."] + [row_line(r) for r in rows])
    return {"state": "stale", "entries": rows, "total": len(sel), "report": report}


def stamp(root, k, anchors=(), all_entries=False):
    """Renew the fingerprints of the named entries (or all); writes the files and returns the anchors stamped.
    KeyError(anchor) for an unknown anchor; ValueError for an entry without parseable sources or with a missing one."""
    if all_entries:
        sel = [e for e in k.entries if e.area != PITFALL_AREA]
    else:
        sel = []
        for a in anchors:
            got = k.expand(a)
            if got is None:
                raise KeyError(a)
            sel += [e for e in got if e not in sel]
    new_lines = {}
    for e in sel:
        if e.area == PITFALL_AREA:
            raise ValueError(f"{e.file}#{e.anchor} is a learned pitfall: Loopster writes it, it is never stamped "
                             f"(drop it with loopster pitfalls drop {e.anchor})")
        if e.sources_line is None or e.sources_error or not e.sources:
            raise ValueError(f"{e.file}#{e.anchor}: no parseable Sources: line")
        srcs = []
        for s in e.sources:
            cur = source_text(root, s)
            if cur is None:
                raise ValueError(f"{e.file}#{e.anchor}: source {s.path} is missing: fix its Sources: line first")
            srcs.append(Src(s.path, s.part, short_fp(cur)))
        new_lines.setdefault(e.file, {})[e.sources_line] = SOURCES_PREFIX + " " + " · ".join(s.text() for s in srcs)
    for name, repl in new_lines.items():
        f = k.files[name]
        lines = list(f.lines)
        for i, ln in repl.items():
            lines[i] = ln
        (knowledge_dir(root) / name).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return [e.anchor for e in sel]


def section(k, anchor, file=None):
    x = k.find(anchor, file)
    if x is None:
        return None
    return k.files[x.file].section_text(x)


# ---------------------------------------------------------------------------------------------- check

def privacy_findings(root, text):
    """[(line, message)] of § 16.5: secret-looking values, e-mail addresses, home paths, copied rule text. Messages
    never hold the value."""
    out = [(n, f"secret-looking value ({kind}); list variables by name only") for n, kind in brief.secret_findings(text)]
    for n, ln in enumerate(text.split("\n"), 1):
        if any(m.group(1).lower() not in EMAIL_OK for m in EMAIL_RE.finditer(ln)):
            out.append((n, "e-mail address (personal data); only example.com/org/net may appear"))
        if HOME_RE.search(ln):
            out.append((n, "home path (personal data); write a repository-relative path or <home>/…"))
    for rel in RULE_FILES:
        try:
            src = (Path(root) / rel).read_bytes().decode("utf-8", "replace")
        except OSError:
            continue
        hit = brief.copied_text(src, text)
        if hit:
            out.append((0, f"text copied from {rel} (\"{hit[:40]}…\"): link to the rule instead"))
    return out


def check(root, k):
    r = brief.Result()
    seen = {}
    for n in FILES:
        f = k.files.get(n)
        if f is None:
            r.warnings.append(f"{n} missing (the planner builds all three, § 16.3)")
            continue
        if not f.marker:
            r.errors.append(f"{n}: marker line missing: the first line must be {MARKER}")
        r.errors += f.problems
        for x in f.areas + f.entries:
            if x.anchor in seen:
                r.errors.append(f"duplicate anchor {x.anchor}: {seen[x.anchor]} and {n} line {x.start + 1}")
            elif x.anchor:
                seen[x.anchor] = f"{n} line {x.start + 1}"
        for e in f.entries:
            name = f"{n}#{e.anchor or 'line ' + str(e.start + 1)}"
            if e.area == PITFALL_AREA:
                if e.learned_line is None:
                    r.errors.append(f"{name}: no Learned: line (the first line after the heading of a learned pitfall)")
                elif not LEARNED_RE.match(f.lines[e.learned_line]):
                    r.errors.append(f"{name}: Learned: line does not parse (Learned: <YYYY-MM-DD> · confirmations <n> "
                                    f"· evidence <program> <step>/<n>, …)")
                tok = len(f.section_text(e)) // 4
                if tok > PITFALL_ENTRY_MAX:
                    r.errors.append(f"{name} is about {tok} tokens (a learned pitfall has at most {PITFALL_ENTRY_MAX})")
                continue
            if e.learned_line is not None:
                r.errors.append(f"{name}: Learned: only inside {PITFALL_AREA} (learned pitfalls); other entries carry "
                                f"Sources:")
            if e.sources_line is None:
                r.errors.append(f"{name}: no Sources: line (the first line after the heading)")
            elif e.sources_error:
                r.errors.append(f"{name}: Sources: {e.sources_error}")
            for s in e.sources:
                try:
                    check_path(s.path)
                    if s.part == "outline":
                        ext = os.path.splitext(s.path)[1].lower()
                        if ext != ".md" and ext not in OUTLINE_RE:
                            raise ValueError(f"no outline for {ext or 'files without an extension'}: use whole or a block")
                    if s.path.endswith("/") and s.part != "whole":
                        raise ValueError(f"a folder takes no part: {s.path}")
                    if s.part not in ("whole", "outline"):
                        kind, _ = brief.parse_part(s.part)
                        if kind == "header":
                            raise ValueError("part header is for briefs only")
                except ValueError as ex:
                    r.errors.append(f"{name}: {ex}")
                    continue
                p = Path(root) / s.path
                if not (p.is_dir() if s.path.endswith("/") else p.is_file()):
                    r.errors.append(f"{name}: source {s.path} does not exist")
                elif s.part not in ("whole", "outline") and source_text(root, s) is None:
                    r.errors.append(f"{name}: {s.part} not found in {s.path}")
            tok = len(f.section_text(e)) // 4
            if tok > ENTRY_MAX:
                r.errors.append(f"{name} is about {tok} tokens (at most 1,000): split it")
            elif tok > ENTRY_WARN:
                r.warnings.append(f"{name} is about {tok} tokens (budget about 400)")
        for a in f.areas:
            tok = len(f.section_text(a)) // 4
            if tok > AREA_WARN:
                r.warnings.append(f"{n}#{a.anchor} (area) is about {tok} tokens (budget about 3,000)")
            lead_end = a.entries[0].start if a.entries else a.end
            lead = [ln for ln in f.lines[a.start + 1:lead_end] if ln.strip()]
            if len(lead) > 2:
                r.warnings.append(f"{n}#{a.anchor}: the area lead has {len(lead)} lines (at most 2)")
        if len(f.text) // 4 > FILE_WARN:
            r.warnings.append(f"{n} is about {len(f.text) // 4} tokens (budget about 15,000)")
        for i, ln in enumerate(f.lines, 1):
            if brief.TODO_RE.search(ln):
                r.errors.append(f"{n} line {i}: TODO left")
        for line_no, msg in privacy_findings(root, f.text):
            r.errors.append(f"{n} line {line_no}: {msg}" if line_no else f"{n}: {msg}")
    for n, f in k.files.items():
        for i, ln in enumerate(f.lines, 1):
            for m in LINK_RE.finditer(ln):
                target = m.group(1) or n
                if k.find(m.group(2), target) is None:
                    r.errors.append(f"{n} line {i}: link to {target}#{m.group(2)}: anchor not found")
    rows = stale_rows(root, k.entries)
    if rows:
        r.stale = [x["anchor"] for x in rows]
        r.warnings.append(f"{len(rows)} entries have changed sources: run knowledge stale (knowledge stale is a "
                          f"warning; refresh, then knowledge stamp)")
    return r


# ---------------------------------------------------------------------------------------------- briefs (§ 16.4)

def pointers(text):
    """[(file, anchor)] of the `- knowledge: <file>#<anchor>` lines of TEXT, in order."""
    return [(m.group(1), m.group(2)) for m in (POINTER_RE.match(ln) for ln in text.split("\n")) if m]


def inline_block(root, texts):
    """The `## Knowledge (inlined …)` block for the pointers of TEXTS (shared part first), each section once."""
    k = load(root)
    out, done = [INLINE_HEAD, ""], set()
    for text in texts:
        for file, anchor in pointers(text):
            if (file, anchor) in done:
                continue
            done.add((file, anchor))
            sec = section(k, anchor, file) if k else None
            if sec is None:
                out += [f"knowledge: {file}#{anchor} not found: search the code for this part", ""]
            else:
                out += [f"<!-- {file}#{anchor} -->", sec, ""]
    if k and ("facts.md", PITFALL_AREA) not in done:      # § 18.1: every topic carries the learned pitfalls
        sec = section(k, PITFALL_AREA, "facts.md")
        if sec is not None:
            out += [f"<!-- facts.md#{PITFALL_AREA} -->", sec, ""]
    if len(out) == 2:
        return ""
    return "\n".join(out).rstrip("\n") + "\n"


# ---------------------------------------------------------------------------------------------- learned pitfalls

def _facts_lines(root):
    p = knowledge_dir(root) / "facts.md"
    return p, p.read_bytes().decode("utf-8", "replace").replace("\r\n", "\n").split("\n")


def _write_lines(p, lines):
    p.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8", newline="\n")


def learned_put(root, anchor, title, body):
    """Write (or replace) the learned pitfall ANCHOR in the k-pitfalls area of facts.md (§ 18.1), creating the area
    at the end of the file; nothing else in the file changes. BODY: the lines after the heading (Learned: first).
    OSError when facts.md is missing."""
    p, lines = _facts_lines(root)
    block = [f"### {title} {{#{anchor}}}", ""] + list(body)
    f = parse_file("facts.md", "\n".join(lines))
    area = next((a for a in f.areas if a.anchor == PITFALL_AREA), None)
    old = next((e for e in (area.entries if area else []) if e.anchor == anchor), None)
    if old is not None:
        lines[old.start:old.end] = block + [""]
    elif area is not None:
        pos = area.end
        while pos > area.start + 1 and not lines[pos - 1].strip():
            pos -= 1
        lines[pos:pos] = [""] + block + ([""] if pos < len(lines) and lines[pos].strip() else [])
    else:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", PITFALL_HEADING, "", PITFALL_LEAD, ""] + block
    _write_lines(p, lines)


def learned_remove(root, anchor):
    """Remove the learned pitfall ANCHOR (and the area when it was the last one); False when it is not there."""
    p, lines = _facts_lines(root)
    f = parse_file("facts.md", "\n".join(lines))
    area = next((a for a in f.areas if a.anchor == PITFALL_AREA), None)
    old = next((e for e in (area.entries if area else []) if e.anchor == anchor), None)
    if old is None:
        return False
    if len(area.entries) == 1:
        start = area.start
        while area.end >= len(lines) and start > 0 and not lines[start - 1].strip():
            start -= 1
        del lines[start:area.end]
    else:
        del lines[old.start:old.end]
    _write_lines(p, lines)
    return True


LEARNED_LINE_RE = re.compile(r"^Learned: (\d{4}-\d{2}-\d{2}) · confirmations (\d+) · evidence (.+)$")
_TASK_STEP_RE = re.compile(r"^- \[.\] \*\*(S[0-9][0-9a-z]*)\*\*")


def _topic_steps(tasks_text, step):
    """The step ids under the same `## ` heading of TASKS_TEXT as STEP (its brief topic); empty when not found."""
    groups, cur = [], []
    for line in (tasks_text or "").split("\n"):
        if line.startswith("## "):
            cur = []
            groups.append(cur)
            continue
        m = _TASK_STEP_RE.match(line)
        if m:
            cur.append(m.group(1))
    return next((set(g) for g in groups if step in g), set())


def _evidence_ids(text):
    """"prog S001/1, S002/1; prog2 S003/2 +4 more" → [(prog, step id)]."""
    out, prog = [], None
    for part in re.split(r"[,;]\s*", text.strip()):
        bits = part.strip().split(" ")
        if not bits[0] or bits[0].startswith("+"):
            continue
        if len(bits) == 2:
            prog, sid = bits
        elif prog:
            sid = bits[0]
        else:
            continue
        out.append((prog, sid.split("/")[0]))
    return out


def learned_list(root, program=None, step=None, tasks_text=None):
    """The written learned pitfalls (§ 18.3, the web's step details), read only: [{anchor, title, confirmations,
    learned, in_topic}], those whose evidence lies in STEP's topic (same `## ` section of the program PROGRAM's
    TASKS_TEXT) first; [] without knowledge files or pitfalls."""
    k = load(root)
    f = k.files.get("facts.md") if k else None
    area = next((a for a in f.areas if a.anchor == PITFALL_AREA), None) if f else None
    if area is None:
        return []
    topic = _topic_steps(tasks_text, step) if tasks_text and step else set()
    rows = []
    for e in area.entries:
        if not e.anchor:
            continue
        m = LEARNED_LINE_RE.match(f.lines[e.learned_line]) if e.learned_line is not None else None
        ev = _evidence_ids(m.group(3)) if m else []
        rows.append({"anchor": e.anchor, "title": ANCHOR_TAIL_RE.sub("", e.heading.lstrip("#")).strip(),
                     "confirmations": int(m.group(2)) if m else None, "learned": m.group(1) if m else None,
                     "in_topic": any(p == program and sid in topic for p, sid in ev)})
    rows.sort(key=lambda r: not r["in_topic"])
    return rows


def pointed_entries(k, texts):
    sel = []
    for text in texts:
        for file, anchor in pointers(text):
            for e in k.expand(anchor, file) or []:
                if e not in sel:
                    sel.append(e)
    return sel


# ---------------------------------------------------------------------------------------------- skeleton

def _slug(rel):
    s = re.sub(r"[^a-z0-9]+", "-", rel.lower()).strip("-") or "root"
    return s[:40].strip("-")


def _anchor(rel, used):
    base = _slug(rel)
    a, n = base, 2
    while a in used:
        suf = f"-{n}"
        a, n = base[:40 - len(suf)].strip("-") + suf, n + 1
    used.add(a)
    return f"k-{a}"


def _code(rel):
    return os.path.splitext(rel)[1].lower() in CODE_EXT


def _file_entry(root, rel, used):
    ext = os.path.splitext(rel)[1].lower()
    part = "outline" if (ext in OUTLINE_RE or ext == ".md") else "whole"
    s = Src(rel, part, "0" * 12)
    try:
        s.fp = short_fp(source_text(root, s) or "")
    except ValueError:
        s.part, s.fp = "whole", short_fp(source_text(root, Src(rel, "whole", "")) or "")
    return [f"### `{rel}` — TODO {{#{_anchor(rel, used)}}}", "", f"{SOURCES_PREFIX} {s.text()}", "",
            "- For: TODO", "- Entry points: TODO", ""]


def _folder_entry(root, rel_dir, used):
    s = Src(rel_dir + "/", "whole", short_fp(source_text(root, Src(rel_dir + "/", "whole", "")) or ""))
    return [f"### `{rel_dir}/` — TODO {{#{_anchor(rel_dir + '-folder', used)}}}", "", f"{SOURCES_PREFIX} {s.text()}",
            "", "- For: TODO", ""]


def skeleton(root, out_dir=None, now=None):
    """§ 16.3: write map.md, facts.md and contracts.md with TODO placeholders; returns the paths written.
    FileExistsError when one of them exists."""
    root = Path(root)
    out = Path(out_dir) if out_dir else knowledge_dir(root)
    targets = [out / n for n in FILES]
    for t in targets:
        if t.exists():
            raise FileExistsError(str(t))
    files = [f for f in walk_files(root) if (root / f).stat().st_size <= MAX_BYTES and _text_file(root / f)]
    if _is_git(root):
        tracked = _git_files(root, "")
        if tracked is not None:
            keep = set(tracked)
            files = [f for f in files if f in keep]
    tops = sorted({f.split("/")[0] for f in files if "/" in f})
    name = root.resolve().name
    built = f"Built: {(now or datetime.datetime.now(datetime.timezone.utc)).strftime('%Y-%m-%d %H:%M UTC')} · kit {brief._kit_version()}"
    used, count = {"tree"}, 0
    head = [MARKER]
    tree = []
    for t in tops:
        tree.append(f"{t}/")
        for sub in sorted({f.split("/")[1] for f in files if f.startswith(t + "/") and f.count("/") >= 2}):
            tree.append(f"  {sub}/")
    m = head + [f"# Knowledge map: {name}", "", built, "", "## Tree {#k-tree}", "",
                f"### Folders {{#{_anchor('tree-folders', used)}}}", ""]
    m.append(SOURCES_PREFIX + " " + (" · ".join(
        Src(t + "/", "whole", short_fp(source_text(root, Src(t + "/", "whole", "")) or "")).text() for t in tops)
        if tops else "TODO"))
    m += ["", "```"] + (tree or ["(no folders)"]) + ["```", "", "- TODO: one purpose line per folder.", ""]
    roots = [f for f in files if "/" not in f and _code(f)]
    if roots:
        m += [f"## Root files {{#{_anchor('root-files', used)}}}", ""]
        for f in roots:
            if count < MAX_ENTRIES:
                m += _file_entry(root, f, used)
                count += 1
    for t in tops:
        code = [f for f in files if f.startswith(t + "/") and _code(f)]
        m += [f"## `{t}/` {{#{_anchor(t, used)}}}", ""]
        if not code:
            if count < MAX_ENTRIES:
                m += _folder_entry(root, t, used)
                count += 1
            continue
        if len(code) <= MAX_CODE_PER_FOLDER:
            pick = [f for f in code if f.count("/") <= 2]
            units = [("file", f) for f in pick]
            deeper = sorted({"/".join(f.split("/")[:3]) for f in code if f.count("/") > 2})
            units += [("folder", d) for d in deeper if not any(f.startswith(d + "/") for f in pick)]
        else:
            units = [("file", f) for f in code if f.count("/") == 1]
            units += [("folder", d) for d in sorted({"/".join(f.split("/")[:2]) for f in code if f.count("/") >= 2})]
        for kind, rel in units:
            if count >= MAX_ENTRIES:
                break
            m += _file_entry(root, rel, used) if kind == "file" else _folder_entry(root, rel, used)
            count += 1
    texts = {"map.md": m}
    for fname, title, areas in (("facts.md", "facts", FACT_AREAS), ("contracts.md", "contracts", CONTRACT_AREAS)):
        lines = head + [f"# Knowledge {title}: {name}", "", built, ""]
        for a in areas:
            aa = _anchor(a, used)
            lines += [f"## {a} {{#{aa}}}", "", f"### TODO {{#{_anchor(a + '-todo', used)}}}", "",
                      f"{SOURCES_PREFIX} TODO", "", "- TODO", ""]
        texts[fname] = lines
    out.mkdir(parents=True, exist_ok=True)
    for t in targets:
        t.write_text("\n".join(texts[t.name]).rstrip("\n") + "\n", encoding="utf-8", newline="\n")
    return targets


def _text_file(p):
    try:
        with open(p, "rb") as f:
            return b"\0" not in f.read(8192)
    except OSError:
        return False


# ---------------------------------------------------------------------------------------------- CLI

class _Usage(Exception):
    pass


class _Refused(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _Usage(message)


def _need(root):
    k = load(root)
    if k is None:
        raise _Refused(f"no knowledge files in {knowledge_dir(root)} (build them with knowledge skeleton)")
    return k


def cmd_stale(a, root):
    k = _need(root)
    try:
        res = stale(root, k, a.anchors)
    except KeyError as e:
        raise _Refused(f"unknown anchor: {e.args[0]}")
    common.emit({"state": res["state"], "entries": res["entries"]}, a.json, res["report"])
    return common.OK if res["state"] == "fresh" else common.FAILED


def cmd_stamp(a, root):
    if not a.anchors and not a.all:
        raise _Usage("stamp needs <anchor>… or --all")
    k = _need(root)
    try:
        done = stamp(root, k, a.anchors, all_entries=a.all)
    except KeyError as e:
        raise _Refused(f"unknown anchor: {e.args[0]}")
    except ValueError as e:
        raise _Refused(str(e))
    print(f"stamped {len(done)} entries" + (f": {', '.join(done)}" if done and not a.all else ""))
    return common.OK


def cmd_section(a, root):
    k = _need(root)
    x = k.find(a.anchor)
    if x is None:
        raise _Refused(f"unknown anchor: {a.anchor}")
    text = section(k, a.anchor)
    rows = stale_rows(root, k.expand(a.anchor))
    common.emit({"anchor": a.anchor, "file": x.file, "text": text, "stale": rows}, a.json, text)
    return common.OK


def cmd_check(a, root):
    k = _need(root)
    r = check(root, k)
    lines = [f"error: {e}" for e in r.errors] + [f"warning: {w}" for w in r.warnings]
    lines.append(f"knowledge: {'ok' if r.ok else 'failed'} ({len(r.errors)} errors, {len(r.warnings)} warnings)")
    common.emit(r.as_dict(), a.json, "\n".join(lines))
    return common.OK if r.ok else common.FAILED


def cmd_skeleton(a, root):
    try:
        written = skeleton(root, a.out_dir)
    except FileExistsError as e:
        raise _Refused(f"{e.args[0]} exists: skeleton never overwrites (use --out-dir to compare)")
    for p in written:
        print(f"wrote {p}")
    return common.OK


def main(argv=None):
    p = _Parser(prog="knowledge.py", description="Project knowledge files (FEATURES § 16).")
    sub = p.add_subparsers(dest="cmd")
    st = sub.add_parser("stale", help="entries whose sources changed")
    st.add_argument("anchors", nargs="*")
    sp = sub.add_parser("stamp", help="renew the fingerprints of checked entries")
    sp.add_argument("anchors", nargs="*")
    sp.add_argument("--all", action="store_true")
    se = sub.add_parser("section", help="print an entry or an area")
    se.add_argument("anchor")
    c = sub.add_parser("check", help="format, anchors, sources, links, budgets, privacy")
    sk = sub.add_parser("skeleton", help="write the three files with TODO placeholders")
    sk.add_argument("--out-dir")
    for x in (st, sp, se, c, sk):
        x.add_argument("--repo", default=".")
        x.add_argument("--json", action="store_true")
    try:
        a = p.parse_args(argv)
        if a.cmd is None:
            raise _Usage("subcommand: stale | stamp | section | check | skeleton")
        return {"stale": cmd_stale, "stamp": cmd_stamp, "section": cmd_section, "check": cmd_check,
                "skeleton": cmd_skeleton}[a.cmd](a, Path(a.repo))
    except _Usage as e:
        sys.stderr.write(f"knowledge.py: {e}\n")
        return common.USAGE
    except _Refused as e:
        sys.stderr.write(f"knowledge.py: {e}\n")
        return common.REFUSED
    except Exception as e:   # noqa: BLE001 — § 0.2: a crash is exit 4, never a traceback
        sys.stderr.write(f"knowledge.py: internal error: {e}\n")
        return common.INTERNAL


if __name__ == "__main__":
    common.utf8_stdio()
    sys.exit(main())
