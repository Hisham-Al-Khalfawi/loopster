# Loopster tasks — Migration: {{TITLE}}

Program: {{GOAL}}
From {{FROM}} to {{TO}}, in reversible steps: each step keeps the old path working until the switch-over step. Owner decisions: none needed (workers take the reversible option and record it).
One worker session does exactly one step (see `loopster/PROMPT.md`). Steps run top to bottom.

## Context loading

- `cat loopster/RULES.md` (build and test commands). Read `{{PLAN_FILE}}` once S001 has written it, then only the files your step names under `{{AREA}}`.
- Tests: `{{TEST_CMD}}`. Never delete data a step cannot restore; back it up first and say where.
- File paths in steps are starting points. Confirm with `grep -rn` before editing. If a named file or function does not exist, find the real one; do not create a parallel copy.

## Project rules

See `loopster/RULES.md` (shared by every program in this repo): build/test commands and shorthands, long-running jobs, review steps, inserting steps.

## Step format

`- [ ] **S000** [refs] {rung:opus-medium est:7m tok:2.2M} What to do. Files: starting points. Verify: commands that must pass.`

---
## T1 — Prepare and migrate

Context: `{{AREA}}`; {{FROM}}; {{TO}}.

- [ ] **S001** {rung:opus-high est:10m tok:2.6M} Plan the move to the new way. Inventory every use of {{FROM}} in `{{AREA}}` and write the migration plan to `{{PLAN_FILE}}`: order of moves, compatibility layer, backup and rollback for each data change, the switch-over and the removal of {{FROM}}. Files: `{{PLAN_FILE}}`. Verify: `test -s {{PLAN_FILE}}` and the plan has a rollback line per data change.
- [ ] **S002** {rung:opus-medium est:7m tok:2.2M after:S001} Add the new way beside the old one. Add {{TO}} beside {{FROM}} (both work; nothing switched yet) with tests for the new path. Files: `{{AREA}}`. Verify: `{{TEST_CMD}}` passes.
- [ ] **S003** {rung:opus-medium est:7m tok:2.2M} Split the move into small steps. Expand the plan's moves into steps inserted after this one (`loopster/RULES.md` § Planning, expansion and follow-up steps), one move or one data change per step, each with its rollback in the step text and `{{TEST_CMD}}` in its Verify clause. Files: `loopster/TASKS.md`. Verify: `grep -c '^- \[ \] \*\*S003' loopster/TASKS.md` shows the new steps.
- [ ] **S004** {rung:opus-high est:10m tok:2.6M} Review the moves so far. Review of the moves (first step S001): no data lost, every rollback still described, both paths still work. May insert follow-up steps. Files: the program's diff. Verify: `{{TEST_CMD}}` passes.

## T2 — Switch over

Context: `{{PLAN_FILE}}`; `{{AREA}}`.

<!-- A stage gate (kit 4.7): with `LOOPSTER_QUESTIONS=gates` the planner asks these questions here, when Loopster reaches the switch-over, instead of before the program starts. Loopster takes the answers from the web Questions panel, `loopster gate answer`, or "loopster questions" in Claude Code; they become notes under the affected steps. With `upfront` (the default), ask them before the program starts and delete the gate step. -->
- [ ] **S005** {gate} Stage gate for T2 — Switch over.
  - Q1: What happens to the old path after the switch-over? | options: Remove it and the compatibility layer (recommended) / Keep it for one more release as a fallback | affects: S006, S007
  - Q2: Keep the backups taken during the moves? | options: Keep them (recommended) / Delete them after the review | affects: S007
- [ ] **S006** {rung:opus-high est:10m tok:2.6M after:S004} Switch over to the new way. Switch over to {{TO}} and remove {{FROM}} and the compatibility layer (or keep them, as the stage gate's note says); the rollback is the commit before this one. Files: `{{AREA}}`. Verify: `{{TEST_CMD}}` passes and `grep -rn` finds no use of {{FROM}} left (unless it is kept).
- [ ] **S007** {rung:opus-high est:10m tok:2.6M} Review the whole migration. Review of the migration (first step S001): no data lost, every rollback still described, no old path left unless kept, the backups as the stage gate's note says. May insert follow-up steps. Files: the program's diff. Verify: `{{TEST_CMD}}` passes.

## T3 — Record

Context: `{{PLAN_FILE}}`; `loopster/PROGRESS.md`.

- [ ] **S008** {rung:sonnet-medium est:6m tok:500k} Record what moved and how to undo it. Record: what moved, the backups kept and where, the stage gate's answers, and how to roll back, in `{{PLAN_FILE}}` (and the changelog if the project has one). Files: `{{PLAN_FILE}}`. Verify: `grep -n 'Rollback' {{PLAN_FILE}}` shows the section.
