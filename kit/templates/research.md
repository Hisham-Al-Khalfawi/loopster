# Loopster tasks — Research: {{TITLE}}

Program: {{GOAL}}
Question: {{QUESTION}}. Output: a written report in `{{REPORT_FILE}}` with a recommendation; no product code changes (prototypes go under `{{SCRATCH_DIR}}`). Owner decisions: none needed.
One worker session does exactly one step (see `loopster/PROMPT.md`). Steps run top to bottom.

## Context loading

- `cat loopster/RULES.md`. Read `{{REPORT_FILE}}` (it grows step by step), then only the sources your step names.
- Every claim in the report names its source (a file and line, a command and its output, or a link). Measurements give the command that produced them.
- File paths in steps are starting points. Confirm with `grep -rn` before editing. If a named file or function does not exist, find the real one; do not create a parallel copy.

## Project rules

See `loopster/RULES.md` (shared by every program in this repo): build/test commands and shorthands, long-running jobs, review steps, inserting steps.

## Step format

`- [ ] **S000** [refs] {rung:opus-medium est:7m tok:2.2M} What to do. Files: starting points. Verify: commands that must pass.`

---
## T1 — Investigate

Context: {{QUESTION}}; `{{AREA}}`.

- [ ] **S001** {rung:opus-high est:10m tok:2.6M} Plan the question and how to judge the answers. Frame the question: what a good answer must decide, the options to compare, the criteria and how each is measured; write them as the first section of `{{REPORT_FILE}}`. Files: `{{REPORT_FILE}}`. Verify: `grep -n '## Criteria' {{REPORT_FILE}}` shows the section.
- [ ] **S002** {rung:opus-medium est:7m tok:2.2M} Plan one study step per option. Insert one step per option after this one (`loopster/RULES.md` § Planning, expansion and follow-up steps): read the sources, build a small prototype under `{{SCRATCH_DIR}}` where a criterion needs a measurement, add the findings to `{{REPORT_FILE}}`. Files: `loopster/TASKS.md`. Verify: `grep -c '^- \[ \] \*\*S002' loopster/TASKS.md` shows the new steps.
- [ ] **S003** {rung:opus-high est:10m tok:2.6M} Compare the options and recommend one. Compare the options against the criteria in a table and write the recommendation with its risks and the first steps to adopt it. Files: `{{REPORT_FILE}}`. Verify: `grep -n '## Recommendation' {{REPORT_FILE}}` shows the section.
- [ ] **S004** {rung:opus-high est:10m tok:2.6M} Review the research report. Review of the report (first step S001): every claim has a source, the measurements can be rerun, the recommendation follows from the table. May insert follow-up steps. Files: `{{REPORT_FILE}}`. Verify: `grep -c 'Source' {{REPORT_FILE}}` is at least the number of findings.

## T2 — Record

Context: `{{REPORT_FILE}}`; `loopster/PROGRESS.md`.

- [ ] **S005** {rung:sonnet-medium est:6m tok:500k} Record the answer and tidy up. Record: a short summary at the top of `{{REPORT_FILE}}` (question, answer, confidence) and the prototypes under `{{SCRATCH_DIR}}` listed or removed. Files: `{{REPORT_FILE}}`. Verify: `head -n 20 {{REPORT_FILE}}` shows the summary.
