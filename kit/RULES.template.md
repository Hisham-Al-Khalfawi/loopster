# Loop worker rules — <project name> (all programs)

Every worker session reads this file. Program-specific context lives in the header of `loop/TASKS.md`.

This file belongs to THIS platform only (platform segregation rule). Lessons, commands and gotchas learned here are written here (and in this platform's own `CLAUDE.md` / memory), never into another platform's loop or the machine-wide kit. A program in this loop changes this repository only; work on another platform is a separate program in that platform's own loop.

<!-- PROJECT-SPECIFICS-PENDING: the first program's S000 step fills the "Project specifics" section and removes this line. -->

## General

- Work on the branch that is checked out. Never push (the runner also disables push while it runs). One commit per step, step id in brackets at the end of the subject, e.g. `fix(api): reject empty names [S004]`.
- Stage explicit paths only. Never `git add -A`, `git add .`, `git commit -a`, `git stash`, `git reset --hard`, `git clean`, `git rebase` or `--amend`.
- Do not reformat files you did not change (no repo-wide formatter runs). Do not touch files outside the step's scope.
- Never print secrets (`.env` files, credentials, tokens) into output, logs or files.
- Test first where the step names a test: write it, see it fail for the expected reason, then implement.
- Fast and slow test suites: run the fast suites (unit tests, syntax checks: the commands "Project specifics" lists as fast) in every step. An ordinary step runs a slow suite (a long self-test, an end-to-end suite) only for what its changes touch, with the suite's own selection where it has one (for example `--changed`, the sections the changed files touch, and `--jobs auto`, sections in parallel); a step that changes none of the slow suite's files skips it. Review and release steps run every suite in full. The PROGRESS entry names the suites that ran and the ones skipped, and why.
- Long-running jobs (builds, full test suites, data loads) must survive the session being killed at its time limit: start them with `loop/detach.sh <name> <command…>` (log `loop/<name>.log`, pid `loop/<name>.pid`) and wait with `loop/waitpid.sh <name> 600` (exit 0 = finished, read the log; 124 = still running → record `WAITING` and hand off). Never a bare `sleep`, never `pgrep -f` (it matches itself).
- Review steps read the task's diff with fresh eyes: `b="$(git log -1 --format=%h --grep='^chore(loop): start program')"; git diff "$(git log --format=%h --grep='\[<first step id>\]' ${b:+$b..}HEAD | tail -1)^" HEAD` (from this program's start commit, so an archived program's step of the same id is skipped). Fix Critical/Important defects that take under 5 minutes (test first); for bigger ones insert follow-up steps; anything a later (not the next) step must know goes under that step as a `Note from …` line (`loop/PROMPT.md` § Notes for later steps), and minor findings not fixed go as a note under the program's record step. Note Minor findings in the PROGRESS entry. Add one line per Critical or Important finding to that entry (also in any step that fixes a defect an earlier step left): `- Defect: <critical|important> in <step id> — <one line>`. `<step id>` is the step whose commit introduced the defect, found with `git log --format='%h %s' -- <file>` or `git blame` and the `[<id>]` tag at the end of the commit subject; `unknown` when it predates the program. Minor findings get no Defect line.

## Planning, expansion and follow-up steps

- A step may insert new steps only when its text says so (planning, "expand … into steps", review and verification steps). Insert them directly after the current step, ids `<current id>a`, `<current id>b`, … (an inserted step that inserts more uses `<its id>1`, `<its id>2`, …).
- Every inserted step follows the step format in the `loop/TASKS.md` header (including its `{rung:… est:… tok:…}` tag), names its starting files and ends with a `Verify:` line of commands that prove it. Size each so a fresh session can orient, do and verify it in about 15 minutes (a test + its change, a schema change, a page); split anything larger.
- Size each step for about 15 minutes, but take its `est:` and `tok:` from `python3 loop/status.py --calibration` for the rung you tag (median; 75th percentile for a bigger step), never from the 15-minute target. Rungs marked `few data` or missing: use the defaults in `loop/TASKS.template.md` § Step format (or the nearest calibrated rung) and round up.
- Write steps that keep the worker's context small: name the exact starting files and the `grep -n` anchors to read, so the worker reads slices, batches its reads and loads only the skills the step needs.
- A planning step writes its plan to a file in the repo (e.g. under `docs/`), never only into PROGRESS.md, so later steps can read it.

## Project specifics

<!-- Filled by S000 from the repository itself: language/stack; how to install deps; exact commands to build, run unit tests, run one test, run integration/e2e tests, lint and type-check (with short names for Verify lines); how to start the app and check it works; services or containers it needs; known slow or flaky things; directories not to touch. -->
