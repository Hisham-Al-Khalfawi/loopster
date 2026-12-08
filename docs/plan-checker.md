# Plan checker

Every new phase is checked before it is installed, queued or appended to: a broken step line, a missing `Verify:` clause or an unknown rung is caught before a worker spends tokens on it. The checker is always on; errors block, warnings only print. An optional **plan review** step goes one further and has a strong model read the whole plan first. The short version is in [Concepts](concepts.md#plan-checker-and-undo); the step format is in [Writing phases](writing-programs.md).

Before you start: read [Writing phases](writing-programs.md). Words in bold are defined in the [Glossary](glossary.md).

## What it checks

**Errors** (the phase is refused, nothing changes):

| Id | Rule |
|---|---|
| E1 | A step line that does not parse (`- [ ] **S…**` with no id, a tag `{…` without `}`). |
| E2 | Two steps with the same id. |
| E3 | A step without a `Verify:` clause. |
| E4 | A step without a `{rung:…}` or `{tier:…}` tag (in new phases; installed phases keep running). |
| E5 | A rung that is not on the ladder, or `max` effort (never a rung). |
| E6 | `after:` names a step that does not exist or comes later in the file. |
| E7 | A malformed tag value: `est:` that is not a duration, `tok:` that is not `<n>[kMG]`, an unknown tag key. |
| E8 | A stage gate it cannot read: no question line, a question line that does not parse, two questions with the same id, an empty option, fewer than 2 or more than 6 options, or not exactly one option marked `(recommended)`. |
| E9 | A gate question whose `affects:` names a step that does not exist, comes at or before the gate, is another gate, or is already done or deferred. |
| E10 | A tier it does not know (only `t1` to `t6`, with an optional effort), a tag with both `tier:` and `rung:`, or a tier whose Claude model is not on your ladder. |
| E11 | `vendors:` names an agent that is not defined or not installed on this computer, or none of its agents can run the tier. |
| E12 | `local-only`, but no agent that runs on this computer can run the tier. |
| E13 | `caps:` asks for an ability that no allowed agent has at the tier or above. |

**Warnings** (printed, never block):

| Id | Rule |
|---|---|
| W1 | `est:` or `tok:` outside the rung's usual range (p25–p75 of this project's own done steps; needs 5 done steps on that rung). |
| W2 | `est:` above 30 minutes, or step text above 1 500 characters: probably more than one step. |
| W3 | A topic (`## T…`) with 4 or more steps and no review step. |
| W4 | The last step is not a record step (its text has no `record`, `release` or `archive`). |
| W5 | Two steps that may run at once name a common file in `Files:`. |
| W6 | A step that may insert steps (planning, review) carries `{par}` or `after:`. |
| W7 | A `Verify:` clause with no runnable command: [verification](verification.md) can check it only with `LOOPSTER_VERIFY=full`. |
| W8 | A step without `est:` or `tok:` (estimates fall back to calibration). |
| W9 | An ordinary step without `after:` or `par`: it waits for every earlier step, so Loopster cannot skip past it. Review, release, install, record and planning steps are left out. |
| W10 | A stage gate whose questions affect no open step: it would ask for nothing. |
| W11 | A stage gate in a phase whose header says `Questions: upfront`. |
| W12 | A `needs:` item of a kind it does not know. The item is skipped and never blocks the step. |
| W13 | A `caps:` ability it does not know. |
| W14 | A step title that is not plain: its first sentence is over 70 characters, or holds a `§` sign, a backtick, a step id or a file path. |

A stage gate step needs no `Verify:` clause and no rung, so E3, E4, W7 and W8 never apply to it. How to write gates, tiers, step keys and `needs:`: [Writing phases](writing-programs.md#stage-gates).

**The tier codes in plain words.** E10 to E13 and W13 are about which AI agent may run a step.

- E10 means the tier is written wrong, or the tag also names a rung.
- E11 means the step asks for an agent this computer does not have.
- E12 means the step must stay on this computer, but no local agent is set up for its tier.
- E13 means no allowed agent can do what the step needs, such as drive a browser.
- W13 means an ability word is misspelt or unknown.

The fix is usually a different tier, another agent in the tier map, or one word less in the tag ([Other AI agents](agents.md#tiers)).

**Plain step titles (W14).** The first sentence of a step is its title on the web page and in `loopster status --steps`. W14 asks for a short title that someone who has never seen the code understands: about 10 words, what the step gives the user. Put file names, ids and commands in the sentences after it ([Plain step titles](writing-programs.md#plain-step-titles)). W14 shows only when a new phase is handed to Loopster, never for a phase that runs already or is done. Example:

```text
plan_lint: warning W14 S004: title (first sentence) is not plain: a backtick, a path; start with a short title a non-programmer understands, details after it
```

The needs of each open step are listed as notes, so you can check them before the phase starts: `plan_lint: note S008: needs: bwrap, gh:repo` (check them with `loopster doctor --needs bwrap,gh:repo`).

Exit codes: 0 = no errors (warnings allowed), 65 = errors, 2 = usage.

## Where it runs

- `loopster/new_program.sh` / `new_program.ps1`, when a phase is installed, queued, or only checked (`--check` / `-Check`).
- `controls.py request append-step` and `queue-program`, and the web drawer's **Append step** and **Queue phase**: a request with errors is refused (exit 3) and recorded in the audit log.
- The `loopster-program` skill runs the check before it hands a phase to Loopster, and fixes errors itself ([Claude Code](claude-code.md)).

Phases already installed or queued are never re-checked with blocking effect, so an older phase with an untagged step keeps running.

## Check a phase

**Linux / macOS (bash)**

```bash
loopster/new_program.sh --check my-phase.md                     # the same check new_program runs before installing
python3 -B loopster/engine/plan_lint.py check my-phase.md       # the checker alone; --json for machine output
python3 -B loopster/engine/plan_lint.py check loopster/TASKS.md --loop-dir loop   # W1 uses this project's calibration
```

**Windows (PowerShell 7)**

```powershell
.\loopster\new_program.ps1 -Check my-phase.md
python loopster\engine\plan_lint.py check my-phase.md
python loopster\engine\plan_lint.py check loopster\TASKS.md --loop-dir loop
```

Other options: `--ladder "<rungs>"` checks against another ladder, `--metrics <file>` reads calibration from a given `metrics.jsonl` (repeatable), `--allow-untagged` turns E4 off. Output for a phase with three problems:

```text
plan_lint: error E5 S002: rung sonnet-max: max effort is never a rung
plan_lint: warning W7 S003: Verify: clause has no runnable command (checked only with LOOPSTER_VERIFY=full)
plan_lint: warning W8 S003: no tok: (estimates fall back to calibration)
plan_lint: warning W2 S003: est 45m above 30m
plan_lint: warning W4 S003: last step is not a record step (no 'record', 'release' or 'archive')
plan_lint: 1 errors, 4 warnings
```

Fix the errors and run the check again; warnings are advice.

## Plan review step

With `LOOPSTER_PLAN_REVIEW=on`, every phase installed or queued from then on gets a first topic `## T0 — Plan review` with one step `S000r` on `LOOPSTER_PLAN_REVIEW_RUNG`. That worker reads the header and every step, runs the checker, checks that each step fits about 15 minutes, has a checkable `Verify:` clause and a fitting rung, and that the steps together reach the phase's goal. It adds `Note from S000r` lines and inserts missing steps, but never rewords, reorders or deletes yours. A phase that already has `S000r` is left alone, and phases already installed are not changed.

Turn it on when phases come from short requests or from someone new to the format; it costs one step (about 10 minutes on `opus-high`).

**Linux / macOS (bash)**

```bash
python3 loopster/controls.py set LOOPSTER_PLAN_REVIEW on
python3 loopster/controls.py set LOOPSTER_PLAN_REVIEW_RUNG opus-medium    # optional, default opus-high
```

**Windows (PowerShell 7)**

```powershell
python loopster\controls.py set LOOPSTER_PLAN_REVIEW on
python loopster\controls.py set LOOPSTER_PLAN_REVIEW_RUNG opus-medium
```

## Settings

| Key | Default | Meaning |
|---|---|---|
| `LOOPSTER_PLAN_REVIEW` | `off` | `on`: phases installed or queued from now on start with the plan review step `S000r`. |
| `LOOPSTER_PLAN_REVIEW_RUNG` | `opus-high` | Rung of the plan review step (a rung off the ladder falls back to `opus-high` with a note). |

The checker itself has no setting. Both keys apply to the next phase. In the web dashboard they are shown read-only under **All settings**; change them from the command line.

## If something goes wrong

- **`new_program.sh` refuses the phase.** It printed `plan_lint: error …` lines. Each names the step and the problem; fix them in your phase file and run `loopster/new_program.sh --check <file>` again until it reports 0 errors.
- **Too many warnings.** Warnings never block. Fix the ones that matter to you (a missing `Verify:` command, a big `est:`); leave the rest.
- **An older phase stops at E4 (no tag).** Add `--allow-untagged` to the `plan_lint.py check` command; an installed phase keeps running either way.

## Limits

- The checker checks form, not content: a step that parses and has a `Verify:` clause can still be too big or check the wrong thing. That is what the plan review step and [verification](verification.md) are for.
- `est:` also accepts the older duration forms (`90s`, `1h30m`), not only `<n>m`.
- W1 needs calibration data: a new project gets no W1 warnings until 5 steps on a rung are done.

Next: [Undo](undo.md) · [Writing phases](writing-programs.md) · [Verification](verification.md)
