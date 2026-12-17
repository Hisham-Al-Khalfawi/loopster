# Loopster tasks — <program title>

Program: <one or two sentences: the outcome the user asked for>.
Spec / plan: <path under docs/ — or "S001 writes it">. Owner decisions: <list them, or "none needed">.
<!-- Brief (kit 4.2): the planner also compiles the program's brief (`loopster brief skeleton <this file> --out <brief>`, fill it, `loopster brief check <brief> --steps <this file>` exits 0) and hands off with `new_program --brief <brief>`, which adds the `Brief:` line here. Do not write that line yourself. -->
One worker session does exactly one step (see `loopster/PROMPT.md`). Steps run top to bottom; independent ones run side by side when the computer has room.

## Context loading

- <the exact commands a fresh worker runs to read only what it needs: plan sections, records, code areas>
- File paths in steps are starting points. Confirm with `grep -rn` before editing. If a named file or function does not exist, find the real one; do not create a parallel copy.

## Project rules

See `loopster/RULES.md` (shared by every program in this repo): build/test commands and shorthands, long-running jobs, review steps, inserting steps. With a brief (`Brief:` line above), workers read these rules and the Context loading through the brief (`loopster/PROMPT.md` § Brief mode); the review step of each topic refreshes that topic's part of the brief.

## Step format

`- [ ] **S000** [refs] {rung:opus-medium est:12m tok:2M} What to do. Files: starting points. Verify: commands that must pass.`

Start the step's text with a plain title: its first sentence is the title on the dashboard and in the status table (cut at 70 characters). Write it for someone who has never seen the code and may not be a programmer: about 10 words at most, what the step gives the user, everyday words; no step ids, `§`, backticks, paths or setting keys. The technical details follow it. Example: `` - [ ] **S004** {tier:t4 est:12m tok:3M after:S003} Show the opening hours on the home page. Add the hours to `web/home.js` … Files: … Verify: … ``. A review step's title is "Review the …", with "First step S001" after it. `loopster/new_program.sh --check` warns on a title that is too long or technical (W14).

The `{…}` tag picks the model and effort the runner uses for the step (`loopster/models.conf`) and states what the step is expected to cost; it feeds `loopster/status.py`. Choose the cheapest rung that will do the step reliably:

| Rung | Use for |
|---|---|
| `haiku-low` | mechanical edits with an exact recipe: renames, version bumps, moving text, ticking lists |
| `sonnet-medium` | routine code or docs following an existing pattern; small tests; records and notes |
| `sonnet-high` | routine work with several files or a fiddly verification |
| `sonnet-xhigh` | well-specified work that needs careful reasoning (tricky logic, long or exacting verification) but no design judgement; cheaper than opus |
| `opus-medium` | default: ordinary feature steps, migrations with code, reviews of a small task |
| `opus-high` | cross-cutting design, tricky bugs, security-sensitive code, reviews of a large task |
| `opus-xhigh` | the hardest reasoning: concurrency, data-loss risk, deep debugging, architecture decisions |
| `fable-high` | only steps judged hardest of all (Fable shares the weekly allowance; it falls back to opus-xhigh at its limit) |

`est:` is the expected minutes (`12m`, `1h`), `tok:` the expected tokens (`800k`, `2M`; all tokens a session processes, cache reads included). Leave either out and the runner uses the median of finished steps on that rung (or a default). `max` effort is never used. A step that fails or makes no progress is retried one rung higher.

Size a step for about 15 minutes of work, but take its `est:` and `tok:` from `python3 loopster/status.py --calibration` for the rung you tag: the median, or the 75th percentile for a step bigger than usual. Never write `est:15m` because 15 minutes is the size target. Rungs marked `few data` or missing: use the defaults below (or the nearest calibrated rung) and round up.

Defaults (`est` / `tok`): `haiku-low` 4m / 600k; `sonnet-medium` 6m / 1.5M; `sonnet-high` 8m / 2M; `sonnet-xhigh` 10m / 2.5M; `opus-medium` 7m / 2M; `opus-high` 10m / 3M; `opus-xhigh` and `fable-high` 13m / 4M.

Tiers (kit 4.8): instead of a rung, a tag may name a tier, `{tier:t4 est:12m tok:3M}`, so the program runs on whichever AI agents the platform has. There are six tiers; `loopster/tiers.conf` lists each tier's candidates in order (no file = the Claude-only map below, the same as the rungs above). `t<n>-<effort>` asks for that tier with another effort (`none low medium high xhigh`, never `max`): `t5-xhigh` is where older plans wrote `opus-xhigh`. A tag holds `tier:` or `rung:`, never both. Rung tags stay valid: a rung starts on itself and belongs to the tier that lists it (`sonnet-xhigh` → `t3`).

| Tier | Use it for | Default candidates (Claude only) |
|---|---|---|
| `t1` | **Mechanical recipe**: the exact change is written in the step (a version bump, a rename, regenerating a file); no judgement. | `haiku-low` |
| `t2` | **Simple edit**: one file or a few lines, a clear spec, low risk, one small test. | `sonnet-medium` |
| `t3` | **Ordinary step**: a normal change in known code with its test; the reasoning stays inside one module. | `sonnet-high` |
| `t4` | **The default for code and UI work**: a feature across several files, a page, tests first, code the session has not seen. | `opus-medium` |
| `t5` | **Hard reasoning or review**: specs and designs, reviews, security, concurrency, migrations, a failure nobody understands yet, diagnose steps. | `opus-high`, `opus-xhigh` |
| `t6` | **The hardest steps of a program**: the one or two steps where a mistake costs the whole program (the architecture, the final review of a large program). Rare: at most one step in ten. | `fable-high` |

`est:` is the time at the tier on whichever candidate runs it; `tok:` the tokens on the tier's first candidate (take both from `python3 loopster/status.py --calibration` for that candidate, else the defaults above). Step keys, only when a step needs them: `vendors:claude,codex` (only these agents may run it; name only agents that are installed: `loopster doctor --json`), `local-only` (private code: never leaves this machine; only local candidates), `caps:browser` (abilities the agent must have: `browser`, `web`, `mcp`, `subagents`, `images`), e.g. `{tier:t4 est:12m tok:3M after:S004 caps:browser}`. A step no candidate fits is set aside for the owner, never run on a wrong agent. `loopster/new_program.sh --check` checks them: E10 (unknown tier, `tier:` with `rung:`, a `t<n>-<effort>` whose Claude candidate is not on `LOOPSTER_LADDER`), E11 (`vendors:` agent not defined or not installed, or none of its candidates at the tier or above), E12 (`local-only` without a local candidate), E13 (`caps:` no allowed candidate has), W13 (an unknown `caps:` word).

Dependencies: `after:S004,S005` in the tag is the step's dependency list, its real prerequisites (the earlier steps whose results it needs), at every `LOOPSTER_PARALLEL`. Give every ordinary step after the first one an `after:` list; `par` means "only the nearest earlier untagged step". A step with neither depends on every earlier step and every later step depends on it (a barrier): when it is blocked or deferred, Loopster cannot skip ahead past it to work that does not need it, and deferring it defers the rest of the program. Leave untagged only the steps that must stay barriers: the first step, planning, expansion, review, release, install and record steps, any step that inserts steps, and the wrap-up steps right after an expansion step (they wait for steps nobody can name yet). `loopster/new_program.sh --check` warns about any other untagged step (W9).

Prerequisites outside the plan (kit 4.7): `needs:` in the tag names what a step needs from the machine or the owner, never another step (that is `after:`): a command on PATH (`needs:bwrap,socat`), `pkg:<package>`, `gh` or `gh:<scope>`, `docker` (or podman) / `podman`, `signin` (Claude Code signed in), `host:<name>[:<port>]`, `env:<NAME>`, `file:<path>` (a file the owner provides), comma-separated, e.g. `{rung:opus-high est:10m tok:3M after:S004 needs:bwrap,gh:repo}`. The runner checks them before it starts the step; when one is missing it sets the step aside at once without a session (blocked, kind `needs`), runs the steps that do not depend on it, and re-checks after every finished step. `loopster/new_program.sh --check` lists them (`plan_lint: note S005: needs: bwrap`) and warns on an unknown kind (W12); `loopster doctor --needs <list>` checks them now and prints the install command for this OS.

Parallel steps (automatic, `LOOPSTER_PARALLEL=auto`): `par`/`after:` steps run beside each other, each in its own worktree, once their dependencies are done, as many as the computer has room for. So give every independent step its real `after:` list and its own `Files:`, and do not plan for a fixed number. (`1` keeps the file order; another number is an upper limit.) A worktree holds committed files only: a step that needs an untracked file (`.env`, installed packages) says how to get it, or stays untagged. Two such steps whose `Files:` share a path conflict: make the later one depend on the earlier (add it to its `after:` list); `loopster/new_program.sh --check` warns on overlaps (W5). Planning, expansion, review and record steps never carry `par`/`after:` (they run alone; W6).

Stage gates (kit 4.7; only when the planner asks questions at each stage, `LOOPSTER_QUESTIONS=gates` or a `Questions: gates` header line): a gate is the first step of a topic, tagged `{gate}`, with no rung, `est`, `tok`, `Files:` or `Verify:`; it starts no worker. Its questions are indented lines, 2–6 options separated by ` / `, exactly one marked `(recommended)`, and `affects:` names the later open steps that need the answer. A gate line `- [ ] **S020** {gate} Stage gate for T3 — Storage.` with the question line `  - Q1: Which database? | options: SQLite (recommended) / PostgreSQL / Keep files | affects: S021, S022` under it (indented two spaces).

When Loopster reaches the gate it asks the user (web Questions panel, `loopster gate answer`, or "loopster questions" in Claude Code) and, as `LOOPSTER_GATE_STRATEGY` says, waits, waits and then takes the recommended answers after `LOOPSTER_GATE_TIMEOUT`, or runs the steps the answers do not affect. The answers become `Note from owner (gate S020)` lines under the affected steps. Optional header lines above the first `## `: `Questions: gates|upfront`, `Gate strategy: wait-then-default|wait|continue`, `Gate timeout: 12h`. `loopster/new_program.sh --check` checks the syntax (E8, E9, W10, W11).

Workers may add indented `  - Note from Sxxx: …` lines under later steps (and `- Note from …` lines at the end of `## Context loading`); a note wins over the step's wording. Interactive sessions correcting a running program do the same, right after an iteration starts.

---

## T1 — <first area>

Context: <plan section to read; code areas>.

- [ ] **S001** [<refs>] {rung:<rung> est:<n>m tok:<n>M} <one small piece of work a fresh session can orient on, do and verify in about 15 minutes>. Files: <…>. Verify: <commands + expected result>.
- [ ] **S002** … Verify: …
- [ ] **S003** {rung:opus-medium} Review the first area. First step S001: check the diff against the plan; re-run this task's tests. May insert follow-up steps.

<!--
Big or still-vague programs: start with planning steps instead of writing every step up front, e.g.
- [ ] **S001** Recon + write the plan to docs/<area>/<name>-plan.md (decisions, tasks, tests). Verify: file exists with a task list and named tests.
- [ ] **S002** Expand plan Task 1 into atomic steps inserted after this one (loopster/RULES.md § Planning, expansion and follow-up steps). Verify: new unchecked steps S002a… exist, each with a Verify clause.
- [ ] **S003** Expand plan Task 2 … (one expansion step per plan task, placed where that task's work should start)
End every program with a regression step, an end-to-end check on the real running app (the way a user would use it) and a record step.
-->
