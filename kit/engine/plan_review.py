"""Optional plan review step (FEATURES § 3.4, S032).

    python3 loopster/engine/plan_review.py insert <steps-file> [--rung <rung>]

With LOOPSTER_PLAN_REVIEW=on, new_program (bash and PowerShell, at install and at queue time) calls this on the stamped
program file: it inserts, before the first step, a section `## T0 — Plan review` with one step S000r on
LOOPSTER_PLAN_REVIEW_RUNG (default opus-high). A program that already has a step S000r is left alone. The runner needs
no change: S000r is an ordinary step. Prints `plan_review: inserted S000r (<rung>)` or
`plan_review: <file> already has S000r`; exit 0, 2 = usage or unreadable file. Python 3 standard library only."""
import argparse
import re
import sys

sys.dont_write_bytecode = True

DEFAULT_RUNG = "opus-high"
HEADING = "## T0 — Plan review"
STEP_RE = re.compile(r"^- \[[ x~]\] \*\*S", re.M)
HAS_REVIEW_RE = re.compile(r"^- \[[ x~]\] \*\*S000r\*\*", re.M)
STEP_TEXT = (
    "- [ ] **S000r** {{rung:{rung} est:10m tok:2.2M}} Plan review: check the plan before the work starts. Read the program header and every step; run "
    "`python3 -B loopster/engine/plan_lint.py check loopster/TASKS.md`; check that each step fits about 15 minutes, has a "
    "checkable Verify: clause and a fitting rung, and that the steps together reach the program's goal. Add "
    "`Note from S000r` lines under steps that need them and insert missing steps (ids S000ra, S000rb, … or "
    "<step>a after the step concerned); never reword, reorder or delete steps. "
    "Verify: `python3 -B loopster/engine/plan_lint.py check loopster/TASKS.md` exits 0.")


def section(rung=DEFAULT_RUNG):
    """The inserted text: heading, blank line, the step, blank line."""
    return f"{HEADING}\n\n{STEP_TEXT.format(rung=rung)}\n\n"


def insert(text, rung=DEFAULT_RUNG, strict=False):
    """TEXT with the review section before the first step's `## ` section (or directly before the first step when
    it sits under no section heading after `## Context loading`). Unchanged (None with STRICT) when S000r exists
    or there is no step."""
    if HAS_REVIEW_RE.search(text):
        return None if strict else text
    m = STEP_RE.search(text)
    if not m:
        return None if strict else text
    lines = text[:m.start()].splitlines(keepends=True)
    pos = m.start()
    off = m.start()
    for ln in reversed(lines):
        off -= len(ln)
        if ln.startswith("## "):
            if not ln.startswith("## Context loading"):
                pos = off
            break
    return text[:pos] + section(rung) + text[pos:]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="plan_review.py", description="Insert the S000r plan review step (FEATURES § 3.4).")
    sub = ap.add_subparsers(dest="cmd")
    c = sub.add_parser("insert")
    c.add_argument("file")
    c.add_argument("--rung", default=DEFAULT_RUNG)
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if a.cmd != "insert" or not re.match(r"^[A-Za-z0-9:-]+$", a.rung or ""):
        ap.print_usage(sys.stderr)
        return 2
    try:
        with open(a.file, encoding="utf-8", newline="") as f:
            text = f.read()
    except OSError as e:
        sys.stderr.write(f"plan_review: cannot read {a.file}: {e.strerror}\n")
        return 2
    out = insert(text, rung=a.rung, strict=True)
    if out is None:
        print(f"plan_review: {a.file} already has S000r" if HAS_REVIEW_RE.search(text)
              else f"plan_review: {a.file} has no steps")
        return 0
    with open(a.file, "w", encoding="utf-8", newline="") as f:
        f.write(out)
    print(f"plan_review: inserted S000r ({a.rung})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
