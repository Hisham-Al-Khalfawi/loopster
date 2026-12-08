# Loopster tasks — Refactor: {{TITLE}}

Program: {{GOAL}}
Behaviour must not change: every step keeps `{{TEST_CMD}}` green. Owner decisions: none needed.
One worker session does exactly one step (see `loopster/PROMPT.md`). Steps run top to bottom.

## Context loading

- `cat loopster/RULES.md` (build and test commands). Read `{{PLAN_FILE}}` once S001 has written it, then only the files your step names under `{{TARGET}}`.
- Tests: `{{TEST_CMD}}`. A refactor step changes structure only; a behaviour change is a defect.
- File paths in steps are starting points. Confirm with `grep -rn` before editing. If a named file or function does not exist, find the real one; do not create a parallel copy.

## Project rules

See `loopster/RULES.md` (shared by every program in this repo): build/test commands and shorthands, long-running jobs, review steps, inserting steps.

## Step format

`- [ ] **S000** [refs] {rung:opus-medium est:7m tok:2.2M} What to do. Files: starting points. Verify: commands that must pass.`

---
## T1 — Safety net, moves and cleanup

Context: `{{TARGET}}`.

- [ ] **S001** {rung:opus-high est:10m tok:2.6M} Plan the cleanup of the code. Map `{{TARGET}}` (callers, public interface, tests that cover it) and write the refactor plan to `{{PLAN_FILE}}`: the end shape, the small moves in order, the gaps in test coverage. Files: `{{PLAN_FILE}}`. Verify: `test -s {{PLAN_FILE}}` and `{{TEST_CMD}}` passes.
- [ ] **S002** {rung:opus-medium est:7m tok:2.2M after:S001} Add tests that pin down how the code behaves today. Add characterization tests for the uncovered behaviour the plan names, so the moves below are checked. Files: the test folder for `{{TARGET}}`. Verify: `{{TEST_CMD}}` passes with the new tests.
- [ ] **S003** {rung:opus-medium est:7m tok:2.2M} Split the cleanup into small steps. Expand the plan's moves into steps inserted after this one (`loopster/RULES.md` § Planning, expansion and follow-up steps), one move per step, each verified with `{{TEST_CMD}}`; a review step after every 5 moves. Files: `loopster/TASKS.md`. Verify: `grep -c '^- \[ \] \*\*S003' loopster/TASKS.md` shows the new steps.

- [ ] **S004** {rung:sonnet-high est:8m tok:1.1M} Remove code that nothing uses any more. Remove what the refactor left unused (old helpers, shims, dead imports) and run the whole suite. Files: `{{TARGET}}`. Verify: `{{TEST_CMD}}` passes and `grep -rn` finds no caller of the removed names.
- [ ] **S005** {rung:opus-high est:10m tok:2.6M} Review the cleaned-up code. Review of the refactor (first step S001): structure matches the plan's end shape, no behaviour change, no test weakened. May insert follow-up steps. Files: the program's diff. Verify: `{{TEST_CMD}}` passes.

## T2 — Record

Context: `{{PLAN_FILE}}`; `loopster/PROGRESS.md`.

- [ ] **S006** {rung:sonnet-medium est:6m tok:500k} Record the final structure. Record: write the final structure and anything left for later into `{{PLAN_FILE}}`. Files: `{{PLAN_FILE}}`. Verify: `grep -n 'Result' {{PLAN_FILE}}` shows the section.
