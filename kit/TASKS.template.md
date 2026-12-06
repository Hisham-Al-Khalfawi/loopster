# Loop tasks — <program title>

Program: <one or two sentences: the outcome the user asked for>.
Spec / plan: <path under docs/ — or "S001 writes it">. Owner decisions: <list them, or "none needed">.
<!-- Brief (kit 4.2): the planner also compiles the program's brief (`loop-kit brief skeleton <this file> --out <brief>`, fill it, `loop-kit brief check <brief> --steps <this file>` exits 0) and hands off with `new_program --brief <brief>`, which adds the `Brief:` line here. Do not write that line yourself. -->
One worker session does exactly one step (see `loop/PROMPT.md`). Steps run top to bottom.

## Context loading

- <the exact commands a fresh worker runs to read only what it needs: plan sections, records, code areas>
- File paths in steps are starting points. Confirm with `grep -rn` before editing. If a named file or function does not exist, find the real one; do not create a parallel copy.

## Project rules

See `loop/RULES.md` (shared by every program in this repo): build/test commands and shorthands, long-running jobs, review steps, inserting steps. With a brief (`Brief:` line above), workers read these rules and the Context loading through the brief (`loop/PROMPT.md` § Brief mode); the review step of each topic refreshes that topic's part of the brief.

## Step format

`- [ ] **S000** [refs] {rung:opus-medium est:12m tok:2M} What to do. Files: starting points. Verify: commands that must pass.`

The `{…}` tag picks the model and effort the runner uses for the step (`loop/models.conf`) and states what the step is expected to cost; it feeds `loop/status.py`. Choose the cheapest rung that will do the step reliably:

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

Size a step for about 15 minutes of work, but take its `est:` and `tok:` from `python3 loop/status.py --calibration` for the rung you tag: the median, or the 75th percentile for a step bigger than usual. Never write `est:15m` because 15 minutes is the size target. Rungs marked `few data` or missing: use the defaults below (or the nearest calibrated rung) and round up.

Defaults (`est` / `tok`): `haiku-low` 4m / 600k; `sonnet-medium` 6m / 1.5M; `sonnet-high` 8m / 2M; `sonnet-xhigh` 10m / 2.5M; `opus-medium` 7m / 2M; `opus-high` 10m / 3M; `opus-xhigh` and `fable-high` 13m / 4M.

Dependencies: `after:S004,S005` in the tag is the step's dependency list, its real prerequisites (the earlier steps whose results it needs), at every `LOOP_PARALLEL`. Give every ordinary step after the first one an `after:` list; `par` means "only the nearest earlier untagged step". A step with neither depends on every earlier step and every later step depends on it (a barrier): when it is blocked or deferred, the loop cannot skip ahead past it to work that does not need it, and deferring it defers the rest of the program. Leave untagged only the steps that must stay barriers: the first step, planning, expansion, review, release, install and record steps, any step that inserts steps, and the wrap-up steps right after an expansion step (they wait for steps nobody can name yet). `loop/new_program.sh --check` warns about any other untagged step (W9).

Parallel steps (only with `LOOP_PARALLEL` above 1; otherwise the file order holds): `par`/`after:` steps may also run beside each other, each in its own worktree, once their dependencies are done. Two such steps whose `Files:` share a path conflict: make the later one depend on the earlier (add it to its `after:` list); `loop/new_program.sh --check` warns on overlaps (W5). Planning, expansion, review and record steps never carry `par`/`after:` (they run alone; W6).

Workers may add indented `  - Note from Sxxx: …` lines under later steps (and `- Note from …` lines at the end of `## Context loading`); a note wins over the step's wording. Interactive sessions correcting a running program do the same, right after an iteration starts.

---

## T1 — <first area>

Context: <plan section to read; code areas>.

- [ ] **S001** [<refs>] {rung:<rung> est:<n>m tok:<n>M} <one small piece of work a fresh session can orient on, do and verify in about 15 minutes>. Files: <…>. Verify: <commands + expected result>.
- [ ] **S002** … Verify: …
- [ ] **S003** {rung:opus-medium} T1 review (first step S001). Check the diff against the plan; re-run this task's tests. May insert follow-up steps.

<!--
Big or still-vague programs: start with planning steps instead of writing every step up front, e.g.
- [ ] **S001** Recon + write the plan to docs/<area>/<name>-plan.md (decisions, tasks, tests). Verify: file exists with a task list and named tests.
- [ ] **S002** Expand plan Task 1 into atomic steps inserted after this one (loop/RULES.md § Planning, expansion and follow-up steps). Verify: new unchecked steps S002a… exist, each with a Verify clause.
- [ ] **S003** Expand plan Task 2 … (one expansion step per plan task, placed where that task's work should start)
End every program with a regression step, an end-to-end check on the real running app (the way a user would use it) and a record step.
-->
