"""Tests level of a step (OWNER-UX § 6n and § 6n.1, 4.7 S008/S008a): which tests a worker runs for one step.

    python3 -B loopster/engine/testlevel.py level  --tasks loopster/TASKS.md --step <id> [--setting <lvl>] [--at-review <lvl>]
                                               [--loop <loop dir>] [--program <slug>] [--json]
    python3 -B loopster/engine/testlevel.py prompt --tasks loopster/TASKS.md --step <id> [same options]

`level` prints `<level> <source>`; `prompt` prints the one line both runners append to the worker's prompt (they
also put the level in the worker's environment as LOOPSTER_TESTS_LEVEL). Levels (`kit/PROMPT.md` § "Tests level" says
what each runs): full, smart (default), changed, fast, off. The effective level, first match wins:

1. an owner override (`controls.py override set --program <slug> --target <id> --tests <level>`, stored in
   loopster/.state/controls.json under "tests_overrides" → {program: {target: level}}): the step's own id, else its
   topic (the `## Tn —` heading above it), else the program slug (source `override:<target>`). An override names
   one step exactly: S012's does not reach an inserted S012a, which follows its topic;
2. the step's `{tests:<level>}` tag (source `tag`);
3. a review or release step: LOOPSTER_TESTS_AT_REVIEW (default full; source `LOOPSTER_TESTS_AT_REVIEW`);
4. LOOPSTER_TESTS (default smart; source `LOOPSTER_TESTS`).

A review step says "may insert follow-up steps" or has "review" among the first words of its text; a release
step sits under a `## ` heading that names release, or has "release" among the first words of its text.
--setting / --at-review default to the environment's LOOPSTER_TESTS / LOOPSTER_TESTS_AT_REVIEW; --loop defaults to the
directory of --tasks, --program to the slug in its `<!-- program: … -->` line. A broken overlay means no overrides. An unknown value falls back
to the default; an unknown step uses LOOPSTER_TESTS. Exit 0, or 2 for usage. Python 3 standard library only."""
import argparse
import json
import os
import re
import sys

sys.dont_write_bytecode = True
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import common  # noqa: E402

LEVELS = ("full", "smart", "changed", "fast", "off")
DEFAULT, DEFAULT_AT_REVIEW = "smart", "full"
REDUCED = ("fast", "off")
REVIEW_RE = re.compile(r"\bmay insert follow-up steps\b", re.I)
RELEASE_SECTION_RE = re.compile(r"\brelease\b", re.I)
LEAD_RE = re.compile(r"^- \[[ x~]\] \*\*S[0-9a-z]+\*\*(?:\s*(?:\[[^\]]*\]|\{[^}]*\}))*")   # id, refs and tag
LEAD_WORDS = 4
TOPIC_RE = re.compile(r"^(T[0-9]{1,3}[a-z]?) —")     # controls.py PHASE_HEAD_RE without the leading "## "
OVERLAY = os.path.join(".state", "controls.json")    # controls.overlay_path


def _valid(v, dflt):
    v = (v or "").strip().lower()
    return v if v in LEVELS else dflt


def _lead(line):
    rest = LEAD_RE.sub("", line or "", count=1)
    return [re.sub(r"[^a-z]", "", w.lower()) for w in rest.split()[:LEAD_WORDS]]


def kind(step):
    """"review", "release" or None for a common.Step."""
    line = step.line or ""
    lead = _lead(line)
    if REVIEW_RE.search(line) or "review" in lead:
        return "review"
    if "release" in lead or RELEASE_SECTION_RE.search(step.section or ""):
        return "release"
    return None


def topic_of(step):
    """The topic id (`T3`) of the `## T3 — …` section STEP sits in, or ''."""
    m = TOPIC_RE.match((step.section or "") if step is not None else "")
    return m.group(1) if m else ""


def load_overrides(loop_dir, program):
    """{target: level} of PROGRAM from LOOPSTER_DIR/.state/controls.json ("tests_overrides"); {} when missing/broken."""
    try:
        with open(os.path.join(loop_dir, OVERLAY), encoding="utf-8") as f:
            data = json.load(f)
        mine = data.get("tests_overrides", {}).get(program) if isinstance(data, dict) else None
    except (OSError, ValueError, AttributeError):
        return {}
    return {k: v for k, v in mine.items() if isinstance(v, str)} if isinstance(mine, dict) else {}


def resolve(step, setting=None, at_review=None, overrides=None, program=None):
    """(level, source) of STEP (a common.Step or None) under the LOOPSTER_TESTS / LOOPSTER_TESTS_AT_REVIEW values and
    OVERRIDES ({target: level} of PROGRAM, the active program; load_overrides)."""
    ov = overrides if isinstance(overrides, dict) else {}
    if step is not None and ov:
        for target in (step.id, topic_of(step), program or ""):
            v = ov.get(target) if target else None
            if isinstance(v, str) and v.strip().lower() in LEVELS:
                return v.strip().lower(), f"override:{target}"
    tagged = ((step.tag if step is not None else None) or {}).get("tests")
    if tagged and tagged.strip().lower() in LEVELS:
        return tagged.strip().lower(), "tag"
    if step is not None and kind(step):
        return _valid(at_review, DEFAULT_AT_REVIEW), "LOOPSTER_TESTS_AT_REVIEW"
    return _valid(setting, DEFAULT), "LOOPSTER_TESTS"


def reduced(level):
    return level in REDUCED


def prompt_line(level, source):
    return (f"Tests for this step: {level} (set by {source}). "
            'loopster/PROMPT.md § "Tests level" says what each level runs.')


def main(argv=None):
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="testlevel.py", description="Tests level of a step (OWNER-UX § 6n).")
    ap.add_argument("cmd", choices=("level", "prompt"))
    ap.add_argument("--tasks", required=True)
    ap.add_argument("--step", required=True)
    ap.add_argument("--setting", default=None)
    ap.add_argument("--at-review", default=None)
    ap.add_argument("--loop", default=None, help="the Loopster directory (default: the directory of --tasks)")
    ap.add_argument("--program", default=None, help="the active program (default: the slug in --tasks)")
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return common.USAGE if e.code else common.OK
    setting = a.setting if a.setting is not None else os.environ.get("LOOPSTER_TESTS")
    at_review = a.at_review if a.at_review is not None else os.environ.get("LOOPSTER_TESTS_AT_REVIEW")
    text = ""
    try:
        with open(a.tasks, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        pass
    steps = common.parse_tasks(text) if text else []
    program = a.program or common.program_slug(text)
    loop_dir = a.loop or os.path.dirname(os.path.abspath(a.tasks))
    step = common.find_step(steps, a.step)
    level, source = resolve(step, setting, at_review, load_overrides(loop_dir, program), program)
    if a.cmd == "prompt":
        print(prompt_line(level, source))
    elif a.json:
        print(json.dumps({"step": a.step, "level": level, "from": source, "kind": kind(step) if step else None}))
    else:
        print(f"{level} {source}")
    return common.OK


if __name__ == "__main__":
    sys.exit(main())
