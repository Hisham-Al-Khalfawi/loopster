# Loop tasks — Migration: {{TITLE}}

Program: {{GOAL}}
From {{FROM}} to {{TO}}, in reversible steps: each step keeps the old path working until the switch-over step. Owner decisions: none needed (workers take the reversible option and record it).
One worker session does exactly one step (see `loop/PROMPT.md`). Steps run top to bottom.

## Context loading

- `cat loop/RULES.md` (build and test commands). Read `{{PLAN_FILE}}` once S001 has written it, then only the files your step names under `{{AREA}}`.
- Tests: `{{TEST_CMD}}`. Never delete data a step cannot restore; back it up first and say where.
- File paths in steps are starting points. Confirm with `grep -rn` before editing. If a named file or function does not exist, find the real one; do not create a parallel copy.

## Project rules

See `loop/RULES.md` (shared by every program in this repo): build/test commands and shorthands, long-running jobs, review steps, inserting steps.

## Step format

`- [ ] **S000** [refs] {rung:opus-medium est:7m tok:2.2M} What to do. Files: starting points. Verify: commands that must pass.`

---
## T1 — Prepare, migrate, switch over

Context: `{{AREA}}`; {{FROM}}; {{TO}}.

- [ ] **S001** {rung:opus-high est:10m tok:2.6M} Inventory every use of {{FROM}} in `{{AREA}}` and write the migration plan to `{{PLAN_FILE}}`: order of moves, compatibility layer, backup and rollback for each data change, the switch-over and the removal of {{FROM}}. Files: `{{PLAN_FILE}}`. Verify: `test -s {{PLAN_FILE}}` and the plan has a rollback line per data change.
- [ ] **S002** {rung:opus-medium est:7m tok:2.2M after:S001} Add {{TO}} beside {{FROM}} (both work; nothing switched yet) with tests for the new path. Files: `{{AREA}}`. Verify: `{{TEST_CMD}}` passes.
- [ ] **S003** {rung:opus-medium est:7m tok:2.2M} Expand the plan's moves into steps inserted after this one (`loop/RULES.md` § Planning, expansion and follow-up steps), one move or one data change per step, each with its rollback in the step text and `{{TEST_CMD}}` in its Verify clause. Files: `loop/TASKS.md`. Verify: `grep -c '^- \[ \] \*\*S003' loop/TASKS.md` shows the new steps.
- [ ] **S004** {rung:opus-high est:10m tok:2.6M} Switch over to {{TO}} and remove {{FROM}} and the compatibility layer; the rollback is the commit before this one. Files: `{{AREA}}`. Verify: `{{TEST_CMD}}` passes and `grep -rn` finds no use of {{FROM}} left.
- [ ] **S005** {rung:opus-high est:10m tok:2.6M} Review of the migration (first step S001): no data lost, every rollback still described, no old path left. May insert follow-up steps. Files: the program's diff. Verify: `{{TEST_CMD}}` passes.

## T2 — Record

Context: `{{PLAN_FILE}}`; `loop/PROGRESS.md`.

- [ ] **S006** {rung:sonnet-medium est:6m tok:500k} Record: what moved, the backups kept and where, and how to roll back, in `{{PLAN_FILE}}` (and the changelog if the project has one). Files: `{{PLAN_FILE}}`. Verify: `grep -n 'Rollback' {{PLAN_FILE}}` shows the section.
