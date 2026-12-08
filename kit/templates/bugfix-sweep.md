# Loopster tasks — Bug-fix sweep: {{TITLE}}

Program: {{GOAL}}
Bug list: {{BUG_SOURCE}}. Owner decisions: none needed (workers take the safest fix and record it).
One worker session does exactly one step (see `loopster/PROMPT.md`). Steps run top to bottom.

## Context loading

- `cat loopster/RULES.md` (build and test commands). Read `{{TRIAGE_FILE}}` once S001 has written it, then only the files the bug's step names under `{{AREA}}`.
- Tests: `{{TEST_CMD}}`. Every fix starts with a test that fails for the reported reason.
- File paths in steps are starting points. Confirm with `grep -rn` before editing. If a named file or function does not exist, find the real one; do not create a parallel copy.

## Project rules

See `loopster/RULES.md` (shared by every program in this repo): build/test commands and shorthands, long-running jobs, review steps, inserting steps.

## Step format

`- [ ] **S000** [refs] {rung:opus-medium est:7m tok:2.2M} What to do. Files: starting points. Verify: commands that must pass.`

---
## T1 — Triage and fix

Context: {{BUG_SOURCE}}; `{{AREA}}`.

- [ ] **S001** {rung:opus-medium est:7m tok:2.2M} Plan the sweep by reproducing and ranking the bugs. Triage {{BUG_SOURCE}}: reproduce each bug or mark it "cannot reproduce", rank by severity, note the suspected file, write the list to `{{TRIAGE_FILE}}`. Files: `{{TRIAGE_FILE}}`. Verify: `test -s {{TRIAGE_FILE}}` and every bug has a status.
- [ ] **S002** {rung:opus-medium est:7m tok:2.2M} Plan one fix for each bug found. Insert one fix step per reproduced bug after this one, most severe first (`loopster/RULES.md` § Planning, expansion and follow-up steps): each names the failing test to write, the files, and `{{TEST_CMD}}` in its Verify clause; split the list with a review step after every 5 fixes. Files: `loopster/TASKS.md`. Verify: `grep -c '^- \[ \] \*\*S002' loopster/TASKS.md` shows the new steps.

- [ ] **S003** {rung:sonnet-high est:8m tok:1.1M} Check that nothing else broke after the fixes. Regression run: the whole suite after the fixes; any new failure gets a test and a fix. Files: `{{AREA}}`. Verify: `{{TEST_CMD}}` passes.
- [ ] **S004** {rung:opus-high est:10m tok:2.6M} Review the bug fixes. Review of the sweep (first step S001): each fix has a test that failed before it, no fix hides a symptom. May insert follow-up steps. Files: the program's diff. Verify: `{{TEST_CMD}}` passes.

## T2 — Record

Context: `{{TRIAGE_FILE}}`; `loopster/PROGRESS.md`.

- [ ] **S005** {rung:sonnet-medium est:6m tok:500k} Record which bugs are fixed. Record: mark each bug fixed, not reproduced or deferred in `{{TRIAGE_FILE}}` with its commit, and close or update {{BUG_SOURCE}} where the project keeps it in the repository. Files: `{{TRIAGE_FILE}}`. Verify: `grep -c 'fixed' {{TRIAGE_FILE}}` matches the fixed bugs.
