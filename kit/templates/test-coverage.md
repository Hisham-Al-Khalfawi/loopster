# Loopster tasks — Test coverage: {{TITLE}}

Program: {{GOAL}}
Area: `{{AREA}}`; target {{TARGET_PERCENT}}% line coverage. Tests only: a bug found on the way gets a failing test marked as expected-to-fail and a line in `{{PLAN_FILE}}`, not a fix. Owner decisions: none needed.
One worker session does exactly one step (see `loopster/PROMPT.md`). Steps run top to bottom.

## Context loading

- `cat loopster/RULES.md`. Read `{{PLAN_FILE}}` once S001 has written it, then only the module your step names.
- Tests: `{{TEST_CMD}}`; coverage: `{{COVERAGE_CMD}}`. Tests check behaviour, not implementation details; no sleeps, no network.
- File paths in steps are starting points. Confirm with `grep -rn` before editing. If a named file or function does not exist, find the real one; do not create a parallel copy.

## Project rules

See `loopster/RULES.md` (shared by every program in this repo): build/test commands and shorthands, long-running jobs, review steps, inserting steps.

## Step format

`- [ ] **S000** [refs] {rung:opus-medium est:7m tok:2.2M} What to do. Files: starting points. Verify: commands that must pass.`

---
## T1 — Measure and add tests

Context: `{{AREA}}`.

- [ ] **S001** {rung:sonnet-high est:8m tok:1.1M} Plan which tests to add. Measure coverage of `{{AREA}}` and write `{{PLAN_FILE}}`: the coverage per module, the untested behaviours worth testing ranked by risk, the fixtures to reuse. Files: `{{PLAN_FILE}}`. Verify: `{{COVERAGE_CMD}}` runs and `test -s {{PLAN_FILE}}`.
- [ ] **S002** {rung:sonnet-high est:8m tok:1.1M} Plan one test step per module. Insert one step per module or behaviour group from the plan after this one (`loopster/RULES.md` § Planning, expansion and follow-up steps), riskiest first, each verified with `{{TEST_CMD}}`; a review step after every 6. Files: `loopster/TASKS.md`. Verify: `grep -c '^- \[ \] \*\*S002' loopster/TASKS.md` shows the new steps.
- [ ] **S003** {rung:sonnet-high est:8m tok:1.1M} Close the biggest testing gap left. Measure again and close the biggest gap left if under {{TARGET_PERCENT}}%. Files: the tests for `{{AREA}}`. Verify: `{{COVERAGE_CMD}}` reports the new figure and `{{TEST_CMD}}` passes.
- [ ] **S004** {rung:opus-medium est:7m tok:2.2M} Review the new tests. Review of the new tests (first step S001): each would fail if its behaviour broke, none is flaky or slow. May insert follow-up steps. Files: the program's diff. Verify: `{{TEST_CMD}}` passes twice in a row.

## T2 — Record

Context: `{{PLAN_FILE}}`; `loopster/PROGRESS.md`.

- [ ] **S005** {rung:sonnet-medium est:6m tok:500k} Record the coverage before and after. Record: coverage before and after and the expected-to-fail tests (bugs found) in `{{PLAN_FILE}}`. Files: `{{PLAN_FILE}}`. Verify: `grep -n 'after' {{PLAN_FILE}}` shows the figures.
