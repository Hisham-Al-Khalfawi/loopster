# Loopster tasks — Upgrade {{DEPENDENCY}} to {{VERSION}}

Program: {{GOAL}}
Upgrade {{DEPENDENCY}} to {{VERSION}}, one breaking change per step, tests green after each. Owner decisions: none needed (workers keep current behaviour where the new version offers a choice, and record it).
One worker session does exactly one step (see `loopster/PROMPT.md`). Steps run top to bottom.

## Context loading

- `cat loopster/RULES.md`. Read `{{PLAN_FILE}}` once S001 has written it, then only the files your step names.
- Tests: `{{TEST_CMD}}`. The upstream release notes and migration guide are the source of truth; quote the line a change follows in the commit message.
- File paths in steps are starting points. Confirm with `grep -rn` before editing. If a named file or function does not exist, find the real one; do not create a parallel copy.

## Project rules

See `loopster/RULES.md` (shared by every program in this repo): build/test commands and shorthands, long-running jobs, review steps, inserting steps.

## Step format

`- [ ] **S000** [refs] {rung:opus-medium est:7m tok:2.2M} What to do. Files: starting points. Verify: commands that must pass.`

---
## T1 — Upgrade

Context: `{{AREA}}`; the release notes of {{DEPENDENCY}} up to {{VERSION}}.

- [ ] **S001** {rung:opus-medium est:7m tok:2.2M} Plan the upgrade from the release notes. Read the release notes of {{DEPENDENCY}} from the current version to {{VERSION}}, find every use in `{{AREA}}` that a breaking change touches, and write `{{PLAN_FILE}}`: the changes in order, the files each touches. Files: `{{PLAN_FILE}}`. Verify: `test -s {{PLAN_FILE}}` and `{{TEST_CMD}}` passes (baseline).
- [ ] **S002** {rung:sonnet-high est:8m tok:1.1M} Move to the new version and note what fails. Bump {{DEPENDENCY}} to {{VERSION}} in the manifest and lock file; record the failing tests in `{{PLAN_FILE}}`. Then insert one fix step per breaking change after this one (`loopster/RULES.md` § Planning, expansion and follow-up steps). Files: the manifest, the lock file, `loopster/TASKS.md`. Verify: `grep -n '{{VERSION}}'` finds the new version in the manifest.
- [ ] **S003** {rung:sonnet-high est:8m tok:1.1M} Remove the old version's warnings and workarounds. Remove deprecation warnings the new version prints and the workarounds the old one needed. Files: `{{AREA}}`. Verify: `{{TEST_CMD}}` passes with no deprecation warning from {{DEPENDENCY}}.
- [ ] **S004** {rung:opus-medium est:7m tok:2.2M} Review the upgrade. Review of the upgrade (first step S001): every breaking change handled, no test skipped or loosened to pass. May insert follow-up steps. Files: the program's diff. Verify: `{{TEST_CMD}}` passes.

## T2 — Record

Context: `{{PLAN_FILE}}`; `loopster/PROGRESS.md`.

- [ ] **S005** {rung:haiku-low est:4m tok:600k} Record the upgrade in the changelog. Record: the version change and the code changes it needed in the changelog (if the project has one) and `{{PLAN_FILE}}`. Files: `{{PLAN_FILE}}`. Verify: `grep -n '{{VERSION}}' {{PLAN_FILE}}` shows the record.
