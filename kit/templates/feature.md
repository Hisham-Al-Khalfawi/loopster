# Loopster tasks — {{TITLE}}

Program: {{GOAL}}
Spec / plan: S001 writes it to `{{PLAN_FILE}}`. Owner decisions: none needed (workers take the recommended option and record it).
One worker session does exactly one step (see `loopster/PROMPT.md`). Steps run top to bottom.

## Context loading

- `cat loopster/RULES.md` (build and test commands). Read `{{PLAN_FILE}}` once S001 has written it, then only the files your step names under `{{AREA}}`.
- Tests: `{{TEST_CMD}}`.
- File paths in steps are starting points. Confirm with `grep -rn` before editing. If a named file or function does not exist, find the real one; do not create a parallel copy.

## Project rules

See `loopster/RULES.md` (shared by every program in this repo): build/test commands and shorthands, long-running jobs, review steps, inserting steps.

## Step format

`- [ ] **S000** [refs] {rung:opus-medium est:7m tok:2.2M} What to do. Files: starting points. Verify: commands that must pass.`

---
## T1 — Plan and build

Context: `{{AREA}}`.

- [ ] **S001** {rung:opus-high est:10m tok:2.6M} Plan the feature. Recon of `{{AREA}}` and write the plan for "{{GOAL}}" to `{{PLAN_FILE}}`: what changes, decisions with the recommended option, tasks, the tests each task adds. Files: `{{PLAN_FILE}}`. Verify: `test -s {{PLAN_FILE}}` and the plan lists tasks with named tests.
- [ ] **S002** {rung:opus-medium est:7m tok:2.2M} Split the plan into small steps. Expand the plan's tasks into atomic steps inserted after this one (`loopster/RULES.md` § Planning, expansion and follow-up steps), each with a tag, Files and a Verify clause; end every task with a review step. Files: `loopster/TASKS.md`. Verify: `grep -c '^- \[ \] \*\*S002' loopster/TASKS.md` shows the new steps.

- [ ] **S003** {rung:opus-medium est:7m tok:2.2M} Check that the whole feature works together. Run the whole test suite after the built steps and fix any regression they caused (test first). Files: `{{AREA}}`. Verify: `{{TEST_CMD}}` passes.
- [ ] **S004** {rung:opus-high est:10m tok:2.6M} Review the finished feature. Review of the feature (first step S001): read the program's diff against `{{PLAN_FILE}}`, fix Critical/Important defects under 5 minutes, insert follow-up steps for bigger ones. May insert follow-up steps. Files: the program's diff. Verify: `{{TEST_CMD}}` passes.

## T2 — Record

Context: `loopster/PROGRESS.md`; `{{PLAN_FILE}}`.

- [ ] **S005** {rung:sonnet-medium est:6m tok:500k} Record what was built. Record: add what was built, the decisions taken and the open follow-ups to `{{PLAN_FILE}}` (and the changelog if the project has one). Files: `{{PLAN_FILE}}`. Verify: `grep -n 'Decision' {{PLAN_FILE}}` shows the recorded decisions.
