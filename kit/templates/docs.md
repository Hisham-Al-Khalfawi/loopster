# Loopster tasks — Documentation: {{TITLE}}

Program: {{GOAL}}
Docs folder: `{{DOCS_DIR}}`. Readers: {{AUDIENCE}}. Owner decisions: none needed.
One worker session does exactly one step (see `loopster/PROMPT.md`). Steps run top to bottom.

## Context loading

- `cat loopster/RULES.md`. Read `{{DOCS_DIR}}/{{OUTLINE_FILE}}` once S001 has written it, then only the pages and code your step names.
- Write for {{AUDIENCE}}: short sentences, every term explained the first time, each task as numbered steps with what the reader sees and what to do when something goes wrong. Every command in the docs is one you ran.
- File paths in steps are starting points. Confirm with `grep -rn` before editing. If a named file or function does not exist, find the real one; do not create a parallel copy.

## Project rules

See `loopster/RULES.md` (shared by every program in this repo): build/test commands and shorthands, long-running jobs, review steps, inserting steps.

## Step format

`- [ ] **S000** [refs] {rung:opus-medium est:7m tok:2.2M} What to do. Files: starting points. Verify: commands that must pass.`

---
## T1 — Outline and write

Context: `{{DOCS_DIR}}`; `{{AREA}}`.

- [ ] **S001** {rung:opus-medium est:7m tok:2.2M} Plan the pages the user guide needs. Inventory what `{{AREA}}` offers a user (commands, settings, pages, errors) and what `{{DOCS_DIR}}` covers; write the outline of pages to `{{DOCS_DIR}}/{{OUTLINE_FILE}}`, each page with the items it must cover. Files: `{{DOCS_DIR}}/{{OUTLINE_FILE}}`. Verify: `test -s {{DOCS_DIR}}/{{OUTLINE_FILE}}` and every inventoried item is on a page.
- [ ] **S002** {rung:sonnet-high est:8m tok:1.1M} Plan one writing step per page. Insert one step per page of the outline after this one (`loopster/RULES.md` § Planning, expansion and follow-up steps), each naming its page and items, verified by running the commands the page shows. Files: `loopster/TASKS.md`. Verify: `grep -c '^- \[ \] \*\*S002' loopster/TASKS.md` shows the new steps.
- [ ] **S003** {rung:sonnet-high est:8m tok:1.1M} Check the links and that every item is covered. Links and coverage: every page linked from the index, no broken link, every outline item covered. Files: `{{DOCS_DIR}}`. Verify: `{{CHECK_CMD}}` passes.
- [ ] **S004** {rung:opus-medium est:7m tok:2.2M} Review the pages as a new reader. Review of the docs (first step S001): read every page start to end as {{AUDIENCE}} would, fix what is hard to follow or wrong. May insert follow-up steps. Files: `{{DOCS_DIR}}`. Verify: `{{CHECK_CMD}}` passes.

## T2 — Record

Context: `{{DOCS_DIR}}/{{OUTLINE_FILE}}`; `loopster/PROGRESS.md`.

- [ ] **S005** {rung:haiku-low est:4m tok:600k} Record which pages are done. Record: mark each outline page written in `{{DOCS_DIR}}/{{OUTLINE_FILE}}` and list what is left. Files: `{{DOCS_DIR}}/{{OUTLINE_FILE}}`. Verify: `grep -c 'written' {{DOCS_DIR}}/{{OUTLINE_FILE}}` matches the pages.
