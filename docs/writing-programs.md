# Writing phases by hand

This page explains how to write a **phase** (the code calls it a *program*): the steps file the runner works through, how to size and tag each step, how to write `Verify:` clauses and notes, and how to hand the file to the loop. It ends with a full worked example. You need it when you write a phase without Claude Code, or when you want to check or change what Claude Code wrote.

Before you start: Loopster is installed and the project has a loop ([Install](install.md#install-a-loop-into-a-project)). Read [Concepts](concepts.md) once. Words in bold are defined in the [Glossary](glossary.md).

Contents: [The steps file](#the-steps-file) · [Step lines](#step-lines) · [Sizing a step](#sizing-a-step) · [Choosing a rung](#choosing-a-rung) · [Expected time and tokens](#expected-time-and-tokens) · [Verify clauses](#verify-clauses) · [Notes for later steps](#notes-for-later-steps) · [Planning and review steps](#planning-and-review-steps) · [A worked example](#a-worked-example) · [Check and submit it](#check-and-submit-it)

## The steps file

A phase is one markdown file. Start from the template the loop installed, `loop/TASKS.template.md`. The parts, top to bottom:

| Part | What goes in it |
|---|---|
| `# Loop tasks — <title>` | The phase's title. |
| Header lines | `Program:` the outcome in one or two sentences; `Spec / plan:` the design file the steps follow (or which step writes it); your decisions, so workers never need to ask. |
| `## Context loading` | The exact commands a fresh worker runs to read only what it needs (plan sections, code areas). Keep it short: every worker reads it. |
| `## Project rules` | Usually one line pointing to `loop/RULES.md`, which holds the project's build, test and run commands for every phase. |
| `## Step format` | The format line from the template (keep it). |
| `## T1 — <topic>` … | One `## ` section per **topic**, each with a `Context:` line and its steps. |

The runner does the unchecked steps (`- [ ]`) from top to bottom, one fresh worker per step, and ticks each box (`- [x]`) when the step is verified.

## Step lines

One step is one line, with optional indented note lines under it:

```text
- [ ] **S004** {rung:sonnet-high est:8m tok:2M} Add the CSV writer for orders and its unit test. Files: src/export/csv.py, tests/test_csv.py. Verify: `python3 -m pytest tests/test_csv.py -q` passes.
```

| Part | Rule |
|---|---|
| `**S004**` | The step id: unique in the phase, `S` and digits; inserted steps add letters or digits (`S004a`, `S004a1`). |
| `{rung:… est:… tok:…}` | The tag: which **rung** runs the step and what it is expected to cost. The plan checker refuses an open step without a rung. |
| What to do | One small piece of work, written so that a session that has never seen the project can do it. |
| `Files:` | Starting points. Workers confirm them with a search before editing. |
| `Verify:` | The commands, and their expected result, that prove the step is done. Required. |

Each finished step becomes one commit whose subject ends with the step id, for example `feat(export): CSV writer [S004]`.

## Sizing a step

Size each step for about **15 minutes** of work by a fresh session: it has to read the rules, find its place, do the work and verify it. Good sizes: one test and the change it tests; one schema change with its migration; one page of documentation; one review of a topic.

Split a step when it touches many unrelated files, when its `Verify:` needs a long build plus a manual check, or when you cannot say in one sentence what is done at the end. A step that runs a bit longer is allowed to finish; only a hung session is stopped (at 60 minutes).

## Choosing a rung

The rung is `<model>-<effort>`. Pick the cheapest one that will do the step reliably; a step that fails is retried one rung higher on its own.

| Rung | Use for |
|---|---|
| `haiku-low` | Mechanical edits with an exact recipe: renames, version bumps, moving text. |
| `sonnet-medium` | Routine code or docs that follow an existing pattern; small tests; records. |
| `sonnet-high` | Routine work across several files, or a fiddly verification. |
| `sonnet-xhigh` | Well-specified work that needs careful reasoning but no design judgement. |
| `opus-medium` | The default: ordinary feature steps, migrations with code, reviews of a small topic. |
| `opus-high` | Cross-cutting design, tricky bugs, security-sensitive code, reviews of a large topic. |
| `opus-xhigh` | The hardest reasoning: concurrency, data-loss risk, deep debugging, architecture. |
| `fable-high` | Only the very hardest steps; falls back to `opus-xhigh` at its usage limit. |

`max` effort is never used. Your project's ladder and the model names behind each rung are in `loop/models.conf` ([Configuration](configuration.md)).

## Expected time and tokens

`est:` is the expected minutes (`8m`, `1h`) and `tok:` the expected tokens (`800k`, `2M`; every token a session processes, cache reads included). The dashboards compare each step with them, so take them from what your project has measured, not from the 15-minute target:

**Linux / macOS (bash)**

```bash
python3 loop/status.py --calibration
```

**Windows (PowerShell 7)**

```powershell
py -3 loop\status.py --calibration
```

It prints, per rung, the median and 75th percentile of minutes, tokens and turns of the finished steps. Use the median, or the 75th percentile for a bigger step than usual. A rung marked `few data` or missing: use these defaults and round up.

| Rung | `est` | `tok` |
|---|---|---|
| `haiku-low` | 4m | 600k |
| `sonnet-medium` | 6m | 1.5M |
| `sonnet-high` | 8m | 2M |
| `sonnet-xhigh` | 10m | 2.5M |
| `opus-medium` | 7m | 2M |
| `opus-high` | 10m | 3M |
| `opus-xhigh`, `fable-high` | 13m | 4M |

Leave `est:` or `tok:` out and the runner uses the median of finished steps on that rung.

## Verify clauses

The `Verify:` clause is how a worker, and the runner with [verification](verification.md) turned on, knows the step is done. Good clauses:

- Name exact commands, each in backticks, and the expected result: `Verify: `python3 -m pytest tests/test_csv.py -q` passes; ruff check src/export exits 0.`
- Prove the behaviour, not only that files exist: a test that fails before the change, a request against the running app, a script check over the output.
- Stay fast: a few minutes at most. A long build or test run belongs in `loop/RULES.md` with the detached-job helpers (`loop/detach.sh`, `loop/waitpid.sh`).
- A check in words only (no command in backticks) is judged only when `LOOP_VERIFY=full`; the plan checker warns about it.
- Never need a person: no "check by eye that…". A check that only a person can do goes to the end of the phase as a record for you.

Commands in a `Verify:` clause run in bash syntax on every system (on Windows through Git for Windows' bash), so one phase file works on Linux, macOS and Windows.

## Notes for later steps

When a worker learns something a later step must know (a renamed file, an extra service to restart, a decision it took), it adds an indented line under that step:

```text
- [ ] **S007** {rung:sonnet-medium est:6m tok:1.5M} Document the export in docs/export.md. Files: docs/export.md. Verify: the page names every CSV column.
  - Note from S004: the writer quotes every field; say so on the page.
```

A note wins over the step's wording. A note that applies to every remaining step goes at the end of `## Context loading` as `- Note from <id>: …`. You may add notes yourself, the same way, while the phase runs.

## Planning and review steps

For a big or still-vague phase, do not write every step up front. Start with steps that plan and expand:

```text
- [ ] **S001** {rung:opus-high est:12m tok:3M} Recon and write the plan to docs/plans/export-plan.md (decisions, tasks, tests). Files: docs/plans/. Verify: the file exists with a task list and named tests.
- [ ] **S002** {rung:opus-medium est:8m tok:2M} Expand plan task 1 into steps inserted after this one (loop/RULES.md, Planning and follow-up steps). Verify: new unchecked steps S002a… exist, each with a Verify clause.
```

A step may insert steps only when its wording says so (planning, "expand … into steps", review and verification steps). End each topic with a review step ("may insert follow-up steps") and the phase with a regression run, an end-to-end check of the real app and a record step.

## A worked example

A complete phase for a fictional web shop, `acme-shop`, that adds an order export. Save it as `export-phase.md` in the project's root folder.

```markdown
# Loop tasks — Order export as CSV

Program: shop admins can download the orders of a date range as a CSV file from the admin page.
Spec / plan: docs/plans/export.md. Decisions: UTF-8 with a header row; dates in UTC; admins only.
One worker session does exactly one step (see `loop/PROMPT.md`). Steps run top to bottom.

## Context loading

- `cat loop/RULES.md`, then `sed -n 1,80p docs/plans/export.md`.
- File paths in steps are starting points. Confirm with `grep -rn` before editing.

## Project rules

See `loop/RULES.md` (shared by every program in this repo): build/test commands and shorthands, long-running jobs, review steps, inserting steps.

## Step format

`- [ ] **S000** [refs] {rung:opus-medium est:12m tok:2M} What to do. Files: starting points. Verify: commands that must pass.`

---

## T1 — Export

Context: docs/plans/export.md sections 1 and 2; src/orders/.

- [ ] **S001** {rung:sonnet-medium est:6m tok:1.5M} Write docs/plans/export.md: columns, date-range rules, permission check, tests. Files: docs/plans/export.md. Verify: `test -s docs/plans/export.md` passes and the file lists every column and names the tests.
- [ ] **S002** {rung:opus-medium est:7m tok:2M} Query for the orders of a date range, with a unit test. Files: src/orders/query.py, tests/test_query.py. Verify: `python3 -m pytest tests/test_query.py -q` passes.
- [ ] **S003** {rung:sonnet-high est:8m tok:2M} CSV writer for orders with quoting, and its unit test. Files: src/export/csv.py, tests/test_csv.py. Verify: `python3 -m pytest tests/test_csv.py -q` passes.
- [ ] **S004** {rung:opus-medium est:7m tok:2M} Admin-only download endpoint GET /admin/orders.csv?from=&to=, with tests for admin, non-admin and a bad range. Files: src/admin/routes.py, tests/test_admin_export.py. Verify: `python3 -m pytest tests/test_admin_export.py -q` passes.
- [ ] **S005** {rung:opus-medium est:7m tok:2M} T1 review: read the topic's diff, re-run its tests, fix small defects. May insert follow-up steps. Verify: `python3 -m pytest -q` passes.

## T2 — Admin page and release

Context: src/admin/templates/.

- [ ] **S006** {rung:sonnet-medium est:6m tok:1.5M} Date-range form and download button on the admin orders page. Files: src/admin/templates/orders.html. Verify: `python3 -m pytest tests/test_admin_pages.py -q` passes.
- [ ] **S007** {rung:sonnet-medium est:6m tok:1.5M} End-to-end check: start the app, log in as the test admin, download a range, compare with the fixture. Files: tests/e2e/test_export.py. Verify: `python3 -m pytest tests/e2e/test_export.py -q` passes.
- [ ] **S008** {rung:haiku-low est:4m tok:600k} Release record: changelog entry and docs/export.md for admins. Files: CHANGELOG.md, docs/export.md. Verify: `grep -q CSV CHANGELOG.md docs/export.md` exits 0.
```

Each step does one thing, names its files and ends with a command that proves it. Steps that only follow a pattern run on `sonnet` or `haiku`; the steps with design choices and the review run on `opus`.

## Check and submit it

Check the file first. The plan checker reports errors (which block the phase) and warnings; see [Plan checker](plan-checker.md).

**Linux / macOS (bash)**

```bash
loop/new_program.sh --check export-phase.md
loop/new_program.sh order-export export-phase.md      # install it (or queue it behind the running phase) and start the runner
```

**Windows (PowerShell 7)**

```powershell
.\loop\new_program.ps1 -Check export-phase.md
.\loop\new_program.ps1 order-export export-phase.md
```

The first argument is the phase's short name in kebab-case (used for the archive folder). With no phase running, the file becomes `loop/TASKS.md` with a fresh `loop/PROGRESS.md` and is committed; otherwise it waits in `loop/queue/` and starts by itself when the phases before it finish. Add `--no-start` (`-NoStart`) to submit without starting the runner. Follow it with `loop/start.sh --steps` or the [dashboards](terminal-dashboard.md).

Next: [Concepts](concepts.md) · [Command line](cli.md) · [Configuration](configuration.md) · [Plan checker](plan-checker.md)
