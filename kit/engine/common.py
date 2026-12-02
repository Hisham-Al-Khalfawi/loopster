"""Shared helpers of the 4.0 engine modules (FEATURES § 0.1, § 0.2): the one TASKS.md parser, JSON output,
exit codes and the platform flag.

Python 3 standard library only. Installed flat as loop/engine/common.py; the modules beside it import it as
`common` (their own folder is first on sys.path when they run as scripts)."""
import json
import os
import re
import sys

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
    """The first `{…}` of TEXT as {rung, est, tok, par, after}; None without a tag. Unknown words are ignored."""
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
        elif sep and key == "after":
            ids = [x for x in val.split(",") if x]
            # `after:S1 S2` – following bare step ids belong to the same list
            while i + 1 < len(words) and re.match(r"^S[0-9a-z]+,?$", words[i + 1]):
                i += 1
                ids += [x for x in words[i].split(",") if x]
            tag["after"] = ids
        elif sep and key in ("rung", "est", "tok"):
            tag[key] = val
        i += 1
    return tag


def _lines(text):
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def program_slug(text):
    first = _lines(text)[0] if text else ""
    m = PROGRAM_RE.match(first)
    return m.group(1) if m else "program"


def parse_tasks(text):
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
    """Windows: stdout/stderr that are pipes write UTF-8 (errors replaced), as loop_os.utf8_stdio: a cp1252
    pipe cannot encode the `→` and `—` of reasons, so the JSON was lost. POSIX and consoles: no-op."""
    if os.name != "nt":
        return
    for s in streams if streams is not None else (sys.stdout, sys.stderr):
        try:
            if s is not None and not s.isatty() and hasattr(s, "reconfigure"):
                s.reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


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
