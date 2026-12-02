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
| E4 | A step without a `{rung:…}` tag (in new phases; installed phases keep running). |
| E5 | A rung that is not on the ladder, or `max` effort (never a rung). |
| E6 | `after:` names a step that does not exist or comes later in the file. |
| E7 | A malformed tag value: `est:` that is not a duration, `tok:` that is not `<n>[kMG]`, an unknown tag key. |

**Warnings** (printed, never block):

| Id | Rule |
|---|---|
| W1 | `est:` or `tok:` outside the rung's usual range (p25–p75 of this project's own done steps; needs 5 done steps on that rung). |
| W2 | `est:` above 30 minutes, or step text above 1 500 characters: probably more than one step. |
| W3 | A topic (`## T…`) with 4 or more steps and no review step. |
| W4 | The last step is not a record step (its text has no `record`, `release` or `archive`). |
| W5 | Two steps that may run at once name a common file in `Files:`. |
| W6 | A step that may insert steps (planning, review) carries `{par}` or `after:`. |
| W7 | A `Verify:` clause with no runnable command: [verification](verification.md) can check it only with `LOOP_VERIFY=full`. |
| W8 | A step without `est:` or `tok:` (estimates fall back to calibration). |

Exit codes: 0 = no errors (warnings allowed), 65 = errors, 2 = usage.

## Where it runs

- `loop/new_program.sh` / `new_program.ps1`, when a phase is installed, queued, or only checked (`--check` / `-Check`).
- `controls.py request append-step` and `queue-program`, and the web drawer's **Append step** and **Queue phase**: a request with errors is refused (exit 3) and recorded in the audit log.
- The `loop-program` skill runs the check before it hands a phase to the loop, and fixes errors itself ([Claude Code](claude-code.md)).

Phases already installed or queued are never re-checked with blocking effect, so an older phase with an untagged step keeps running.

## Check a phase

**Linux / macOS (bash)**

```bash
loop/new_program.sh --check my-phase.md                     # the same check new_program runs before installing
python3 -B loop/engine/plan_lint.py check my-phase.md       # the checker alone; --json for machine output
python3 -B loop/engine/plan_lint.py check loop/TASKS.md --loop-dir loop   # W1 uses this project's calibration
```

**Windows (PowerShell 7)**

```powershell
.\loop\new_program.ps1 -Check my-phase.md
python loop\engine\plan_lint.py check my-phase.md
python loop\engine\plan_lint.py check loop\TASKS.md --loop-dir loop
```

Other options: `--ladder "<rungs>"` checks against another ladder, `--metrics <file>` reads calibration from a given `metrics.jsonl` (repeatable), `--allow-untagged` turns E4 off. Output for a phase with three problems:

```text
plan_lint: error E5 S002: rung sonnet-max: max effort is never a rung
plan_lint: warning W7 S003: Verify: clause has no runnable command (checked only with LOOP_VERIFY=full)
plan_lint: warning W8 S003: no tok: (estimates fall back to calibration)
plan_lint: warning W2 S003: est 45m above 30m
plan_lint: warning W4 S003: last step is not a record step (no 'record', 'release' or 'archive')
plan_lint: 1 errors, 4 warnings
```

Fix the errors and run the check again; warnings are advice.

## Plan review step

With `LOOP_PLAN_REVIEW=on`, every phase installed or queued from then on gets a first topic `## T0 — Plan review` with one step `S000r` on `LOOP_PLAN_REVIEW_RUNG`. That worker reads the header and every step, runs the checker, checks that each step fits about 15 minutes, has a checkable `Verify:` clause and a fitting rung, and that the steps together reach the phase's goal. It adds `Note from S000r` lines and inserts missing steps, but never rewords, reorders or deletes yours. A phase that already has `S000r` is left alone, and phases already installed are not changed.

Turn it on when phases come from short requests or from someone new to the format; it costs one step (about 10 minutes on `opus-high`).

**Linux / macOS (bash)**

```bash
python3 loop/controls.py set LOOP_PLAN_REVIEW on
python3 loop/controls.py set LOOP_PLAN_REVIEW_RUNG opus-medium    # optional, default opus-high
```

**Windows (PowerShell 7)**

```powershell
python loop\controls.py set LOOP_PLAN_REVIEW on
python loop\controls.py set LOOP_PLAN_REVIEW_RUNG opus-medium
```

## Settings

| Key | Default | Meaning |
|---|---|---|
| `LOOP_PLAN_REVIEW` | `off` | `on`: phases installed or queued from now on start with the plan review step `S000r`. |
| `LOOP_PLAN_REVIEW_RUNG` | `opus-high` | Rung of the plan review step (a rung off the ladder falls back to `opus-high` with a note). |

The checker itself has no setting. Both keys apply to the next phase. In the web dashboard they are shown read-only under **All settings**; change them from the command line.

## Limits

- The checker checks form, not content: a step that parses and has a `Verify:` clause can still be too big or check the wrong thing. That is what the plan review step and [verification](verification.md) are for.
- `est:` also accepts the older duration forms (`90s`, `1h30m`), not only `<n>m`.
- W1 needs calibration data: a new project gets no W1 warnings until 5 steps on a rung are done.

Next: [Undo](undo.md) · [Writing phases](writing-programs.md) · [Verification](verification.md)
