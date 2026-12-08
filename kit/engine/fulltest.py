"""Scheduled full test step (OWNER-UX § 6n.1 item 5, 4.7 S008b).

    python3 -B loopster/engine/fulltest.py insert <steps-file> [--mode off|program|build] [--rung <rung>]
                                              [--queue-dir loopster/queue]

LOOPSTER_TESTS_FINAL (`off` default, `program`, `build`) and LOOPSTER_TESTS_FINAL_RUNG (default opus-high): new_program
(bash and PowerShell, at install and at queue time) calls this on the stamped program file. It inserts one "Full
test" step `S<n>ft` (n = the number of the last step before it) directly before the program's docs or release topic
(the first `## ` heading after a step that names docs, documentation or release), else after the last step. The step
runs every suite in full ({tests:full}), reruns a failing section alone once, fixes small failures, otherwise inserts
fix steps after itself and then a rerun step. It has no `after:` list: like a review step it waits for every earlier
step. This pairs with LOOPSTER_TESTS=changed: changed tests per step, a full test at the end.

`program` inserts it into every program; `build` only into a program handed over while no other program waits in
the queue (--queue-dir has no `*.md`): with several programs queued at once, the later ones get none. A program
that already has a full test step (an id ending in `ft`) gets no second. Prints `fulltest: inserted <id> (<rung>)`
or why not; exit 0, 2 = usage or unreadable file. Python 3 standard library only."""
import argparse
import os
import re
import sys

sys.dont_write_bytecode = True

MODES = ("off", "program", "build")
DEFAULT_RUNG = "opus-high"
STEP_RE = re.compile(r"^- \[[ x~]\] \*\*S(\d+)[0-9a-z]*\*\*", re.M)
HAS_FT_RE = re.compile(r"^- \[[ x~]\] \*\*S\d+ft\*\*", re.M)
TOPIC_RE = re.compile(r"\b(?:docs?|documentation|release[sd]?)\b", re.I)
STEP_TEXT = (
    "- [ ] **{id}** {{rung:{rung} est:20m tok:5M tests:full}} Full test: run every test suite of the project in "
    "full. Use the commands in `loopster/RULES.md` (long runs detached), whatever the step-by-step tests level was. Rerun a "
    "failing section alone once before you count it. Fix failures that take under 5 minutes (test first); for "
    "bigger ones insert fix steps directly after this step ({id}a, {id}b, …), then one step that reruns this full "
    "test. May insert follow-up steps. The PROGRESS entry lists every suite run, what failed and what was fixed or "
    "inserted. Verify: every suite passes in full, or the fix steps and the rerun step are inserted.")


def step_line(sid, rung=DEFAULT_RUNG):
    return STEP_TEXT.format(id=sid, rung=rung)


def position(text):
    """(offset, number) where the full test step goes: before the first docs or release `## ` heading that follows
    a step, else after the last step's block (its indented lines). None when the text has no step."""
    steps = list(STEP_RE.finditer(text))
    if not steps:
        return None
    first = steps[0].start()
    for m in re.finditer(r"^## (.*)$", text[first:], re.M):
        if TOPIC_RE.search(m.group(1)):
            pos = first + m.start()
            before = [s for s in steps if s.start() < pos]
            return pos, before[-1].group(1)
    last = steps[-1]
    end = text.find("\n", last.end())
    end = len(text) if end < 0 else end + 1
    while end < len(text):
        nl = text.find("\n", end)
        line = text[end:] if nl < 0 else text[end:nl]
        if not line[:1] in (" ", "\t") or not line.strip():
            break
        end = len(text) if nl < 0 else nl + 1
    return end, last.group(1)


def insert(text, rung=DEFAULT_RUNG):
    """(new text, inserted id) or (text, None) when the program already has a full test step or no step."""
    if HAS_FT_RE.search(text):
        return text, None
    p = position(text)
    if p is None:
        return text, None
    pos, num = p
    sid = f"S{num}ft"
    head, tail = text[:pos], text[pos:]
    if head and not head.endswith("\n"):
        head += "\n"
    if tail.startswith("## "):                      # before a heading: keep a blank line on both sides
        if not head.endswith("\n\n"):
            head += "\n"
        return head + step_line(sid, rung) + "\n\n" + tail, sid
    return head + step_line(sid, rung) + "\n" + tail, sid


def queue_busy(queue_dir):
    try:
        return any(n.endswith(".md") for n in os.listdir(queue_dir))
    except OSError:
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fulltest.py", description="Insert the scheduled full test step "
                                 "(OWNER-UX § 6n.1 item 5).")
    sub = ap.add_subparsers(dest="cmd")
    c = sub.add_parser("insert")
    c.add_argument("file")
    c.add_argument("--mode", default="program")
    c.add_argument("--rung", default=DEFAULT_RUNG)
    c.add_argument("--queue-dir", default="")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if a.cmd != "insert" or a.mode not in MODES or not re.match(r"^[A-Za-z0-9:-]+$", a.rung or ""):
        ap.print_usage(sys.stderr)
        return 2
    if a.mode == "off":
        print("fulltest: LOOPSTER_TESTS_FINAL=off, nothing inserted")
        return 0
    if a.mode == "build" and a.queue_dir and queue_busy(a.queue_dir):
        print("fulltest: LOOPSTER_TESTS_FINAL=build and other programs wait in the queue, nothing inserted")
        return 0
    try:
        with open(a.file, encoding="utf-8", newline="") as f:
            text = f.read()
    except OSError as e:
        sys.stderr.write(f"fulltest: cannot read {a.file}: {e.strerror}\n")
        return 2
    out, sid = insert(text, rung=a.rung)
    if sid is None:
        print(f"fulltest: {a.file} already has a full test step" if HAS_FT_RE.search(text)
              else f"fulltest: {a.file} has no steps")
        return 0
    with open(a.file, "w", encoding="utf-8", newline="") as f:
        f.write(out)
    print(f"fulltest: inserted {sid} ({a.rung})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
