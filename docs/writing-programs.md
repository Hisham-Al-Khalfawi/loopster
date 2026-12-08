# Writing phases by hand

This page explains how to write a **phase** (the code calls it a *program*): the steps file the runner works through, how to size and tag each step, how to write `Verify:` clauses and notes, and how to hand the file to Loopster. It ends with a full worked example. You need it when you write a phase without Claude Code, or when you want to check or change what Claude Code wrote.

Before you start: Loopster is installed on the machine and in the project ([Install](install.md#install-loopster-into-a-project)). Read [Concepts](concepts.md) once. Words in bold are defined in the [Glossary](glossary.md).

Contents: [The steps file](#the-steps-file) · [Step lines](#step-lines) · [Plain step titles](#plain-step-titles) · [Sizing a step](#sizing-a-step) · [Choosing a rung](#choosing-a-rung) · [Expected time and tokens](#expected-time-and-tokens) · [Verify clauses](#verify-clauses) · [Notes for later steps](#notes-for-later-steps) · [What workers write back](#what-workers-write-back) · [Step order and after:](#step-order-and-after) · [Tiers and step keys](#tiers-and-step-keys) · [Prerequisites with needs:](#prerequisites-with-needs) · [Tests for each step](#tests-for-each-step) · [Stage gates](#stage-gates) · [Owner actions](#when-a-step-needs-you-owner-actions) · [Planning and review steps](#planning-and-review-steps) · [A worked example](#a-worked-example) · [Check and submit it](#check-and-submit-it) · [If something goes wrong](#if-something-goes-wrong)

## The steps file

A phase is one markdown file. Start from the template Loopster installed, `loopster/TASKS.template.md`. The parts, top to bottom:

| Part | What goes in it |
|---|---|
| `# Loop tasks — <title>` | The phase's title. |
| Header lines | `Program:` the outcome in one or two sentences; `Spec / plan:` the design file the steps follow (or which step writes it); your decisions, so workers never need to ask. |
| `## Context loading` | The exact commands a fresh worker runs to read only what it needs (plan sections, code areas). Keep it short: every worker reads it. |
| `## Project rules` | Usually one line pointing to `loopster/RULES.md`, which holds the project's build, test and run commands for every phase. |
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
| `{rung:… est:… tok:…}` | The tag: which **rung** runs the step and what it is expected to cost. The plan checker refuses an open step without a rung or a tier ([Tiers and step keys](#tiers-and-step-keys)). |
| What to do | One small piece of work, written so that a session that has never seen the project can do it. |
| `Files:` | Starting points. Workers confirm them with a search before editing. |
| `Verify:` | The commands, and their expected result, that prove the step is done. Required. |

Each finished step becomes one commit whose subject ends with the step id, for example `feat(export): CSV writer [S004]`.

## Plain step titles

The first sentence of a step is its **title**. The web page and `loopster steps` show it as the step's name. Many people read it who never open the code, so write it for them:

- About 10 words at most, and never more than 70 characters.
- Say what the step gives the user, in everyday words.
- No step ids, `§` signs, backticks, file paths or setting keys in the title.
- Put the technical details after the title, in the next sentences.

```text
- [ ] **S004** {tier:t4 est:12m tok:3M after:S003} Show the opening hours on the home page. Add the hours to `web/home.js` and its test. Files: … Verify: …
```

A review step's title is "Review the …", followed by "First step `S001`." The plan checker warns about a title that is too long or too technical (warning W14, see [Plan checker](plan-checker.md#what-it-checks)). It warns only when you hand a new phase to Loopster, never for a phase that runs already. The phase templates of `loopster new` follow this rule ([Templates](templates.md)).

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

`max` effort is never used. Your project's ladder and the model names behind each rung are in `loopster/models.conf` ([Configuration](configuration.md)).

## Expected time and tokens

`est:` is the expected minutes (`8m`, `1h`) and `tok:` the expected tokens (`800k`, `2M`; every token a session processes, cache reads included). The dashboards compare each step with them, so take them from what your project has measured, not from the 15-minute target:

**Linux / macOS (bash)**

```bash
python3 loopster/status.py --calibration
```

**Windows (PowerShell 7)**

```powershell
py -3 loopster\status.py --calibration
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
- Stay fast: a few minutes at most. A long build or test run belongs in `loopster/RULES.md` with the detached-job helpers (`loopster/detach.sh`, `loopster/waitpid.sh`).
- A check in words only (no command in backticks) is judged only when `LOOPSTER_VERIFY=full`; the plan checker warns about it.
- Never need a person: no "check by eye that…". A check that only a person can do goes to the end of the phase as a record for you.

Commands in a `Verify:` clause run in bash syntax on every system (on Windows through Git for Windows' bash), so one phase file works on Linux, macOS and Windows.

## Notes for later steps

When a worker learns something a later step must know (a renamed file, an extra service to restart, a decision it took), it adds an indented line under that step:

```text
- [ ] **S007** {rung:sonnet-medium est:6m tok:1.5M} Document the export in docs/export.md. Files: docs/export.md. Verify: the page names every CSV column.
  - Note from S004: the writer quotes every field; say so on the page.
```

A note wins over the step's wording. A note that applies to every remaining step goes at the end of `## Context loading` as `- Note from <id>: …`. You may add notes yourself, the same way, while the phase runs.

## What workers write back

Each worker writes an entry in `loopster/PROGRESS.md` when it finishes or hands off. Some steps also add a line to the **owner queue** (`loopster/OWNER_QUEUE.md`), the list of things only you can do. Both are written for you to read without the code open:

- The `Did:` line, each handoff, each decision Claude took for you and each owner-queue line start with one plain sentence. It says what changed for you, or what you must do and why.
- The files, functions and commands follow that sentence.

```text
- Did: Visitors now see the opening hours on the home page. Added `hours()` in `site/home.py` and its test.
```

The markers and field names never change (`STEP_DONE`, `WAITING`, `Did:`, `owner:`, `meanwhile:`), so scripts that read them keep working. Only the free text after them is plain. More about the entries: [Concepts](concepts.md#plain-reports-from-workers).

## Step order and `after:`

Give every ordinary step the steps it really needs: `after:S004,S005` in its tag. A step that needs only the last untagged step gets `par`. With these tags, Loopster can go on with other steps while one step waits on a problem ([Step order, blocked steps and problems](dependencies.md)). It can also run independent steps at the same time ([Parallel steps](parallel.md)).

```text
- [ ] **S005** {rung:sonnet-medium est:8m tok:2M after:S002,S004} Add the download link to the admin page. …
```

List only real prerequisites: a step whose code, files or decisions this step uses. Leave out a step just because it comes earlier.

Some steps stay **barriers** on purpose, with neither `after:` nor `par`. They wait for every step before them, and every later step waits for them. These are review, release, install and record steps, and steps that add new steps (planning and expansion). The plan checker warns about any other open step without `after:` or `par`: it depends on every earlier step, so Loopster cannot skip past it ([Plan checker](plan-checker.md)). The planner skill writes `after:` on every ordinary step it plans.

## Tiers and step keys

A **tier** says how strong a step needs to be, from `t1` (a recipe, no judgement) to `t6` (a step where a mistake costs the whole phase). Write it in the tag instead of a rung: `{tier:t4 est:12m tok:3M}`. Your project's tier map decides which agents and models run each tier, so the same phase runs on whichever AI agents you have. Add an effort to ask for more or less thinking: `tier:t5-xhigh`. The effort is one of `none`, `low`, `medium`, `high` or `xhigh`, never `max`.

A tag holds `tier:` or `rung:`, never both. Rung tags stay valid: a rung starts on itself. The six tiers, the tier map and how to change it are on [Other AI agents](agents.md#tiers).

Three **step keys** narrow which agent may run a step. Use them only when a step needs them:

| Key | Meaning | Example |
|---|---|---|
| `vendors:<agent>,…` | Only these agents may run the step. Name only agents installed here (`loopster doctor --json` lists them). | `vendors:claude,codex` |
| `local-only` | Private code: the step never leaves this computer, so only local agents may run it. | `local-only` |
| `caps:<ability>,…` | The agent must have these abilities: `browser`, `web`, `mcp`, `subagents`, `images`. | `caps:browser` |

```text
- [ ] **S006** {tier:t4 est:12m tok:3M after:S004 caps:browser} Check the order page in a real browser. …
```

A step that no allowed agent can run is set aside with a line in the owner queue. It never runs on a wrong agent. The plan checker catches the mistakes before the phase starts (errors E10 to E13, warning W13, see [Plan checker](plan-checker.md#what-it-checks)).

## Prerequisites with `needs:`

Some steps need something from your computer or from you, not from another step. For example, a program that must be installed, a sign-in, or a file you provide. Name it with `needs:` in the tag, items separated by commas. Another step goes in `after:`, never in `needs:`.

| Kind | Meaning | Example |
|---|---|---|
| a command name | A program on the PATH. | `needs:bwrap,socat` |
| `pkg:<package>` | A package of the operating system. | `needs:pkg:libpq-dev` |
| `gh` or `gh:<scope>` | The GitHub command `gh` signed in, with that permission. | `needs:gh:repo` |
| `docker` or `podman` | A container engine that answers (`docker` accepts podman too). | `needs:docker` |
| `signin` | Claude Code signed in. | `needs:signin` |
| `host:<name>[:<port>]` | A network host that answers (port 443 unless you name one). | `needs:host:api.github.com` |
| `env:<NAME>` | An environment variable that is set. Its value is never printed. | `needs:env:STRIPE_TEST_KEY` |
| `file:<path>` | A file you provide, relative to the project folder. | `needs:file:certs/dev.pem` |

```text
- [ ] **S008** {rung:opus-high est:10m tok:3M after:S004 needs:bwrap,gh:repo} Run the tests inside the sandbox. …
```

The runner checks the needs before it starts the step. When one is missing, it sets the step aside at once, without starting a session. The step shows as blocked with the kind `needs`. Steps that do not depend on it go on, and the runner checks again after every finished step ([Blocked steps](dependencies.md#blocked-steps)).

Check the needs yourself before you hand the phase over. The command prints what is missing and how to install it on this system:

**Linux / macOS (bash)**

```bash
loopster doctor --needs bwrap,gh:repo
```

**Windows (PowerShell 7)**

```powershell
loopster doctor --needs gh:repo,docker
```

The plan checker lists each step's needs (`plan_lint: note S008: needs: bwrap, gh:repo`). It warns about a kind it does not know (warning W12); such an item is skipped and never blocks a step.

## Tests for each step

The **tests level** says which test suites a worker runs in a step. The runner tells each worker its level. Your project's `loopster/RULES.md` lists the commands for each suite.

| Level | What the worker runs |
|---|---|
| `full` | Every suite, in full. |
| `smart` | The fast suites, and a slow suite only for what the step changed. The default. |
| `changed` | Only the tests for what the step changed. |
| `fast` | The fast suites only. |
| `off` | No test suite. The step's own `Verify:` commands still run. |

Set a level for one step with `tests:` in its tag: `{rung:opus-medium est:8m tok:2M after:S003 tests:full}`. Without it, the step uses the project's settings:

| Setting | Default | Used for |
|---|---|---|
| `LOOPSTER_TESTS` | `smart` | Ordinary steps. |
| `LOOPSTER_TESTS_AT_REVIEW` | `full` | Review steps and the steps of a release section. |
| `LOOPSTER_TESTS_FINAL` | `off` | `program` adds a "Full test" step to every new phase, before its docs or release steps. `build` adds it only to the last phase of a build. |
| `LOOPSTER_TESTS_FINAL_RUNG` | `opus-high` | The rung of that "Full test" step. |

`fast` and `off` let mistakes through until a review or release step runs the tests. The status table and the Settings page show them in amber. A good pair is `LOOPSTER_TESTS=changed` with `LOOPSTER_TESTS_FINAL=program`: each step tests what it changed, and one full test at the end proves the whole project.

You can change the level of a step, a topic or the whole phase while it runs, without editing the file. An **override** wins over the tag and the settings:

**Linux / macOS (bash)**

```bash
python3 loopster/controls.py override set --program order-export --target S012 --tests full
python3 loopster/controls.py override set --program order-export --target T2 --tests changed
python3 loopster/controls.py override list --program order-export
python3 loopster/controls.py override clear --program order-export --target S012 --tests
```

**Windows (PowerShell 7)**

```powershell
py -3 loopster\controls.py override set --program order-export --target S012 --tests full
py -3 loopster\controls.py override list --program order-export
py -3 loopster\controls.py override clear --program order-export --target S012 --tests
```

The target is a step id, a topic id such as `T2`, or the phase's name for the whole phase. The order, strongest first: an override, then the step's `tests:` tag, then `LOOPSTER_TESTS_AT_REVIEW` for review and release steps, then `LOOPSTER_TESTS`.

## Stage gates

Claude asks you its planning questions before a phase starts. With **stage gates**, it asks only what the first stage needs up front. The questions of a later stage wait until Loopster reaches that stage. Use gates when a later stage depends on what the earlier ones show. Turn them on with `LOOPSTER_QUESTIONS=gates` (default `upfront`), or for one phase with a header line.

A gate is the first step of a topic, tagged `{gate}`. It has no rung, `est:`, `tok:`, `Files:` or `Verify:`, and it never starts a worker. Its questions are lines indented two spaces under it:

```text
- [ ] **S020** {gate} Stage gate for T3 — Storage.
  - Q1: Which database? | options: SQLite (recommended) / PostgreSQL / Keep files | affects: S021, S022
```

Each question has 2 to 6 options separated by ` / `, and exactly one is marked `(recommended)`. `affects:` names the later open steps that need the answer.

When Loopster reaches the gate, it asks you. Answer on the web page (Questions panel), with `loopster gate answer` ([Loopster command](loopster-cli.md#gate)), or by saying "loopster questions" in Claude Code ([Claude Code](claude-code.md)). Your answers become notes under the affected steps, such as `Note from owner (gate S020): Which database? = SQLite`.

![The Questions panel with one open stage gate: the steps that wait for the answers, a question with its choices (one marked recommended), an Other field and the Answer button.](images/web-gate.png)

What Loopster does while the questions are open is the **gate strategy**:

| Strategy | What happens |
|---|---|
| `wait-then-default` | Waits for your answers. After the timeout it takes the recommended answers and adds a line to the owner queue for each. The default. |
| `wait` | Waits for your answers, however long it takes. |
| `continue` | Runs the steps the answers do not affect. When nothing else is left, the timeout clock starts, as with `wait-then-default`. |

The settings are `LOOPSTER_GATE_STRATEGY` (default `wait-then-default`) and `LOOPSTER_GATE_TIMEOUT` (default `12h`). Header lines above the first `## ` win over them for one phase:

```text
Questions: gates
Gate strategy: continue
Gate timeout: 6h
```

The plan checker checks gates: error E8 for a gate it cannot read, error E9 for an `affects:` that names a wrong step. It warns about a gate that affects no open step (W10) and about a gate in a phase whose header says `Questions: upfront` (W11). A phase with gates needs Loopster 4.7 or newer in the project.

![loopster gate list in a terminal: one open stage gate with 1 question, in the topic Checkout flow.](images/cli-gate-list.png)

## When a step needs you: owner actions

A worker never waits for an answer. When only a person can clear a problem, the worker records an **owner action** and Loopster goes on with other work. Examples are a package that needs `sudo`, a credential, a sign-in, a licence or a decision.

The worker writes an `ENV_FAULT` entry in `loopster/PROGRESS.md` with a `Kind:` line:

```text
- Kind: owner — install bubblewrap: sudo apt install bubblewrap
- Probe: `command -v bwrap`
```

- `- Kind: owner — <what you must do>` says that only you can fix it. The step is set aside at once, and steps that depend on it wait. The worker also adds a line to the owner queue, such as `- 2026-12-08 · bubblewrap missing · order-export S008 · owner: install bubblewrap: sudo apt install bubblewrap · meanwhile: nothing (the step waits)`.
- `- Kind: transient` says the problem may clear by itself, such as a network error. The runner retries the step after 1, 2, 4 … minutes.
- `- Probe:` is a command that tells when the problem is gone. The runner runs it between steps and starts the step again once it passes.

When you have done the action, tell Loopster. Use `retry-now` when the probe can see the fix, or `resolve` when it cannot. Both are buttons in the web page's Problems panel and commands of `controls.py request` ([What you can do](dependencies.md#what-you-can-do)). With a `needs:` item in the tag instead, the runner finds the problem before any session starts, which saves a whole attempt.

![The problems banner with an owner action line and the command that clears it, above the problem card of that step with what the owner must do and the Retry now, Mark resolved and Defer buttons.](images/web-owner-action.png)

## Planning and review steps

For a big or still-vague phase, do not write every step up front. Start with steps that plan and expand:

```text
- [ ] **S001** {rung:opus-high est:12m tok:3M} Recon and write the plan to docs/plans/export-plan.md (decisions, tasks, tests). Files: docs/plans/. Verify: the file exists with a task list and named tests.
- [ ] **S002** {rung:opus-medium est:8m tok:2M} Expand plan task 1 into steps inserted after this one (loopster/RULES.md, Planning and follow-up steps). Verify: new unchecked steps S002a… exist, each with a Verify clause.
```

A step may insert steps only when its wording says so (planning, "expand … into steps", review and verification steps). End each topic with a review step ("may insert follow-up steps") and the phase with a regression run, an end-to-end check of the real app and a record step.

Knowledge files and a brief are added for you. When the project has no knowledge files, Loopster runs a `knowledge-files` phase before yours. When your phase has 10 or more open steps and no brief, it gets a first step `S000b` that writes one. Both happen only when the phase starts. How it works and how to turn it off: [Older projects are adopted automatically](concepts.md#older-projects-are-adopted-automatically).

Install and upgrade print a notice when this will happen, and the runner log says what it did:

![The adoption notice in a terminal: at the next phase start the missing knowledge files map.md, facts.md and contracts.md are written by a generated knowledge-files phase first; the active phase is not changed, and the command that turns it off.](images/cli-adopt-notice.png)

![The adopt lines of loopster/loopster.log in a terminal: knowledge files first because map.md, facts.md and contracts.md were missing, and no brief step for a phase of 3 open steps (fewer than 10).](images/cli-adopt-log.png)

## A worked example

A complete phase for a fictional web shop, `acme-shop`, that adds an order export. Save it as `export-phase.md` in the project's root folder.

```markdown
# Loop tasks — Order export as CSV

Program: shop admins can download the orders of a date range as a CSV file from the admin page.
Spec / plan: docs/plans/export.md. Decisions: UTF-8 with a header row; dates in UTC; admins only.
One worker session does exactly one step (see `loopster/PROMPT.md`). Steps run top to bottom.

## Context loading

- `cat loopster/RULES.md`, then `sed -n 1,80p docs/plans/export.md`.
- File paths in steps are starting points. Confirm with `grep -rn` before editing.

## Project rules

See `loopster/RULES.md` (shared by every program in this repo): build/test commands and shorthands, long-running jobs, review steps, inserting steps.

## Step format

`- [ ] **S000** [refs] {rung:opus-medium est:12m tok:2M} What to do. Files: starting points. Verify: commands that must pass.`

---

## T1 — Export

Context: docs/plans/export.md sections 1 and 2; src/orders/.

- [ ] **S001** {rung:sonnet-medium est:6m tok:1.5M} Write the export plan. Put in docs/plans/export.md the columns, the date-range rules, the permission check and the tests. Files: docs/plans/export.md. Verify: `test -s docs/plans/export.md` passes and the file lists every column and names the tests.
- [ ] **S002** {rung:opus-medium est:7m tok:2M after:S001} Find the orders of a date range. Add the query with a unit test. Files: src/orders/query.py, tests/test_query.py. Verify: `python3 -m pytest tests/test_query.py -q` passes.
- [ ] **S003** {rung:sonnet-high est:8m tok:2M after:S001} Write orders as a CSV file. Add the CSV writer with quoting, and its unit test. Files: src/export/csv.py, tests/test_csv.py. Verify: `python3 -m pytest tests/test_csv.py -q` passes.
- [ ] **S004** {rung:opus-medium est:7m tok:2M after:S002,S003} Let admins download the orders. Add the admin-only endpoint GET /admin/orders.csv?from=&to=, with tests for admin, non-admin and a bad range. Files: src/admin/routes.py, tests/test_admin_export.py. Verify: `python3 -m pytest tests/test_admin_export.py -q` passes.
- [ ] **S005** {rung:opus-medium est:7m tok:2M} Review the export. First step `S001`. Read the topic's diff, re-run its tests, fix small defects. May insert follow-up steps. Verify: `python3 -m pytest -q` passes.

## T2 — Admin page and release

Context: src/admin/templates/.

- [ ] **S006** {rung:sonnet-medium est:6m tok:1.5M after:S004} Add a download button to the admin orders page. Add the date-range form and the button. Files: src/admin/templates/orders.html. Verify: `python3 -m pytest tests/test_admin_pages.py -q` passes.
- [ ] **S007** {rung:sonnet-medium est:6m tok:1.5M after:S006} Check the download in the running app. Start the app, log in as the test admin, download a range, compare with the fixture. Files: tests/e2e/test_export.py. Verify: `python3 -m pytest tests/e2e/test_export.py -q` passes.
- [ ] **S008** {rung:haiku-low est:4m tok:600k} Record the release. Add the changelog entry and docs/export.md for admins. Files: CHANGELOG.md, docs/export.md. Verify: `grep -q CSV CHANGELOG.md docs/export.md` exits 0.
```

Each step does one thing, names its files and ends with a command that proves it. Steps that only follow a pattern run on `sonnet` or `haiku`; the steps with design choices and the review run on `opus`.

## Check and submit it

Check the file first. The plan checker reports errors (which block the phase) and warnings; see [Plan checker](plan-checker.md).

**Linux / macOS (bash)**

```bash
loopster/new_program.sh --check export-phase.md
loopster/new_program.sh order-export export-phase.md      # install it (or queue it behind the running phase) and start the runner
```

**Windows (PowerShell 7)**

```powershell
.\loopster\new_program.ps1 -Check export-phase.md
.\loopster\new_program.ps1 order-export export-phase.md
```

The first argument is the phase's short name in kebab-case (used for the archive folder). With no phase running, the file becomes `loopster/TASKS.md` with a fresh `loopster/PROGRESS.md` and is committed; otherwise it waits in `loopster/queue/` and starts by itself when the phases before it finish. Add `--no-start` (`-NoStart`) to submit without starting the runner. Follow it with `loopster/start.sh --steps` or the [dashboards](terminal-dashboard.md).

## If something goes wrong

- **The plan checker reports an error.** Each line names the step and what is wrong, such as `error E3 S005: no 'Verify:' clause`. Fix that line and run `--check` again. [Plan checker](plan-checker.md#what-it-checks) lists every error and warning.
- **`new_program.sh` says `slug must be kebab-case`.** The short name may hold only small letters, digits and `-`, such as `order-export`.
- **A step keeps failing or is set aside.** Read its newest entry in `loopster/PROGRESS.md`, or run `loopster problems`. See [Step order, blocked steps and problems](dependencies.md) and [Troubleshooting](troubleshooting.md#a-step-is-stuck-or-keeps-failing).

Next: [Concepts](concepts.md) · [Command line](cli.md) · [Configuration](configuration.md) · [Plan checker](plan-checker.md)
