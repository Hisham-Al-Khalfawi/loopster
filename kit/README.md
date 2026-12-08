# Loopster kit (machine-wide) — version in `VERSION`

Runs every multi-step task as a program of atomic steps, one fresh `claude -p` session per step (steps sized for about 15 minutes; a session that runs a bit longer is allowed to finish, only a hung one is killed at a 60-minute safety cap; the next session starts as soon as one exits; every finished step logs a `step done:` line with progress). One Loopster per platform (repository), never shared.

| Path | Role |
|---|---|
| `~/.claude/CLAUDE.md` (block between `loopster` markers) | Standing rule for every session: hand multi-step work to Loopster; platform segregation |
| `~/.claude/skills/loopster-program/SKILL.md` | Procedure an interactive session follows to turn a request into a Loopster program (incl. tagging each step's model · effort) |
| `~/.claude/skills/loopster-status/SKILL.md` | `/loopster-status [once\|watch\|stop]`: the status table once, or after every step in the asking session only |
| `~/.claude/loopster/install.sh [repo]` | Installs/upgrades `loopster/` in a repo (never under a running runner; never overwrites RULES/TASKS/PROGRESS/archive) |
| `loopster/runner.sh` | The runner: one session per step, archive + next queued program, push disabled while running, single runner per repo |
| `loopster/start.sh [--status\|--steps\|--table\|--controls\|--stop]` | Starts the runner detached (tmux `loop-<name>-<hash>`, else `detach.sh`) and clears the stop flag; short status; steps view; full table; effective settings; set the stop flag |
| `loopster/controls.py` | Loopster controls (3.7): settings overlay, pause, kill, task and queue requests, machine policy; validator for the runner, CLI and web page |
| `loopster/upgrade_helper.sh` | Detached helper of "upgrade at a boundary": waits for the runner to exit, runs `install.sh`, starts Loopster again |
| `~/.claude/loopster/web/server.py` | Web dashboard and controls of every project on this machine (`--start [--read-only]`, `--token`, `--status`, `--stop`); `127.0.0.1` only, changes need the token |
| `loopster/watchdog.sh [--boot]` | Starts the runner when it should be running (see "Restart") |
| `loopster/autostart.sh enable\|disable\|status` | Opt-in crontab lines for this repo: watchdog at boot and every 5 minutes |
| `loopster/on_boot.sh` | Optional platform-owned boot hook; never shipped or overwritten by the kit |
| `loopster/OWNER_QUEUE.md` | What Loopster could not settle, for you (path: `LOOPSTER_OWNER_QUEUE`) |
| `loopster/models.conf` | Per-platform model ladder (from `models.conf.template`; never overwritten): rungs, default rung, floor, escalation, Fable fallback |
| `loopster/metrics.py` | Worker JSON → text + usage; per-attempt records in `loopster/metrics.jsonl`; estimates (tag → calibration → default); archive |
| `loopster/status.py [--steps] [--program <slug>] [--build <prefix>] [--all-steps] [--json]` | Status tables; `--steps` the short view (see "Status") |
| `loopster/new_program.sh <slug> <steps.md>` | Validates a steps file (Verify clauses, rungs on the ladder), installs or queues it, starts the runner (not while the stop flag is set) |
| `loopster/PROMPT.md` | The worker contract (one step, verify, tick, log, commit, markers) |
| `loopster/RULES.md` | Per-platform rules (from `RULES.template.md`; S000 fills project specifics) |
| `loopster/turn_budget.sh` | Worker hook of the turn budget (see 3.1) |
| `loopster/detach.sh`, `loopster/waitpid.sh` | Portable long-job launch/wait for workers |
| `selftest.sh` | Stand-in-claude test of the whole machinery (temp dir only), in named sections: `--list`, `--only`/`--skip <section>`, `--jobs N\|auto` (sections in parallel), `--changed [<range>]` (only the sections the changed files touch) |
| `selftest.map` | Path patterns → sections of `selftest.sh`, of `win/selftest.ps1` and test files of `win/tests/run.ps1`, for `--changed` / `-Changed` (an unknown path runs everything) |
| `win/selftest.ps1`, `win/tests/run.ps1` | The PowerShell self-test (sections: `-List`, `-Only`/`-Skip`, `-Jobs N\|auto`, `-Changed [-Range <range>]`) and the PowerShell tests (`-Only <file>`, `-Jobs N\|auto`, `-Changed`, `-Timings`) |
| `make_bootstrap.sh` | Regenerates `bootstrap.sh` (one-file installer) and `LOOPSTER_SETUP_PROMPT.md` (paste-able installer prompt) from the files above |

Source of truth: the `loopster` git repository (`./setup.sh` installs it here, into Loopster's install directory `~/.claude/loopster/`; `make_bundle.sh` builds `loopster-<version>.tar.gz` and `.zip`). New machine: clone that repo and run `./setup.sh`, or unpack the bundle and run `./setup.sh`, or paste `LOOPSTER_SETUP_PROMPT.md` into Claude Code, or run `bash bootstrap.sh`. `setup.sh` regenerates the last two.

## Model ladder and metrics (2.0)

Each step runs on the rung in its `{rung:<model>-<effort> est:<n>m tok:<n>M}` tag (else `LOOPSTER_DEFAULT_RUNG`): `haiku-low → sonnet-medium → sonnet-high → sonnet-xhigh → opus-medium → opus-high → opus-xhigh → fable-high`; `max` effort is never used. An attempt that ends without the step ticked retries one rung higher. When Fable hits its usage limit (also mid-step), the runner resumes the same session at once on `LOOPSTER_FABLE_FALLBACK` (opus-xhigh) and skips Fable until its reset. With python3, workers run with `--output-format stream-json --verbose`; each attempt is one line in `loopster/metrics.jsonl`, archived and committed with its program; `loopster/status.py` turns them into your status table. Without python3 Loopster runs as before, without metrics.

## Lean workers, turn budget, calibration (3.1)

Keys go in `loopster/models.conf` (documented in `models.conf.template`) and are re-read on every iteration.

- **Worker launch.** With `LOOPSTER_WORKER_LEAN=1` (default 0) the runner starts workers with less context, as set by `LOOPSTER_WORKER_MCP`, `LOOPSTER_WORKER_CLAUDEAI`, `LOOPSTER_WORKER_MEMORY`, `LOOPSTER_WORKER_HOOKS` and `LOOPSTER_WORKER_PLUGINS_DROP`. It writes `loopster/.state/worker-settings.json` and passes it with `--settings`.
- **Turn budget.** `LOOPSTER_TURN_BUDGET` (50; 0 = off): `loopster/turn_budget.sh` tells the worker once to hand off. A `CONTINUE` entry starts a fresh session on the same rung, at most `LOOPSTER_MAX_CONTINUES` (4) times per step, and is not a failed attempt.
- **Calibration.** `loopster/status.py --calibration [--json]`: minutes, tokens and turns per rung from finished steps. Use it for `est:` and `tok:`.
- **Quality.** Review and fix steps write `- Defect: <critical|important> in <step id> — <text>` in PROGRESS. The status report shows Quality per model · effort.
- **Rung trial.** `LOOPSTER_RUNG_TRIAL` = `off` (default), `alternate` or `all`: eligible steps start one rung below their tag, never below `LOOPSTER_RUNG_TRIAL_FLOOR`. The word `pin` in a tag (`{rung:opus-high pin est:…}`) or a match of `LOOPSTER_RUNG_TRIAL_PIN_RE` keeps a step on its rung. The status report shows Trial per arm, and the runner turns a trial off when shifted steps show clearly more defects.

## A runner that never stops (3.0)

The runner ends only when nothing is left (no unchecked step, empty queue) or on the stop flag or a signal. It does not stop for a decision, a stuck step, a usage limit or a broken environment.

| Exit | Meaning |
|---|---|
| 0 | nothing left |
| 7 | stop flag (`loopster/start.sh --stop`) or SIGINT/SIGTERM; the current step finishes first |
| 5 | another runner holds the lock |
| 1 | internal error (missing tool or `loopster/PROMPT.md`) |
| 3 | only with `MAX_ITERATIONS` > 0: that many iterations reached |
| 6 | only with `LIMIT_MAX_WAITS` > 0: usage limit still in force after that many waits in a row |

**Stop flag.** `<git dir>/loop-stop` is a persistent switch for you. `loopster/start.sh --stop` sets it, with or without a runner. The runner, the watchdog and `new_program.sh` respect it, and none of them deletes it. Only a plain `loopster/start.sh` clears it. A signal stops the runner but sets no flag. Waits notice the flag within 15 s. Log lines: `stop requested by stop flag: …`, `stop requested by signal: …`.

**Usage limits.** An account usage limit ("You've hit your … limit · resets …") is waited out until the reset (`LIMIT_FALLBACK_WAIT` when the time is unreadable), then the same step is retried. No cap by default.

### Restart: watchdog, autostart, boot hook

- `loopster/watchdog.sh` runs `loopster/start.sh` when no stop flag is set, no runner is active and work is queued. Otherwise it does nothing. One watchdog per repo at a time. It logs actions to `loopster/loopster.log` as `watchdog: …`.
- `loopster/watchdog.sh --boot` first runs `loopster/on_boot.sh` when that file is executable (for example to start the platform's containers; limit 15 minutes, failure does not block the start). The first watchdog run after a reboot runs the hook even without `--boot`, once per boot id (`loopster/.state/boot-hook.done`).
- `loopster/autostart.sh enable` adds this repo's two crontab lines (`@reboot` after 60 s, and every 5 minutes) and writes `loopster/.state/env` (`PATH`, `HOME`; never a secret). `disable` removes only these lines; `status` shows them. Without `crontab` it prints what to install and exits 3. A platform opts in; `install.sh` never enables it.
- `loopster/.state/env` keeps the enabling shell's whole `PATH` (absolute directories) and is prepended to the `PATH` of whoever sources it. Re-run `loopster/autostart.sh enable` after installing a new toolchain.
- Cron does not have `ANTHROPIC_API_KEY`: log the account in with `claude login`.

### Resume

`loopster/.state/current` records the running attempt and survives an interruption (reboot, kill, crash, or a signal that ends runner and worker mid-step; the latter exits 7). At the next start the runner kills an orphan worker (same boot, worker command line), removes git locks older than 60 s, and writes `loopster/.state/resume-note`. The note separates the attempt's files from files dirty before the step (per-step baseline `loopster/.state/baseline.dirty`). The step runs again from the last commit; the worker may discard only attempt files that the step's work explains (`PROMPT.md` step 5). The first interruption of a step is free; later ones count as failed attempts. A tick that was never committed is undone.

### Environment faults

A fault is waited out with back-off (1, 2, 4 … minutes, at most `ENV_BACKOFF_MAX`, no limit on the number of waits). It costs no attempt and no escalation. Triggers: the worker prints `LOOPSTER_ENV_FAULT` (PROGRESS status `ENV_FAULT`); a failed session ending in a network or API error; the `claude` binary not runnable; free disk below `LOOPSTER_MIN_FREE_MB`. An `ENV_FAULT` entry may carry a line ``- Probe: `<command>` ``: it runs from the repo root under `timeout 60` after each wait, and a non-zero exit means another wait without starting a worker.

### Stuck and deferred steps

A step is stuck when any of these happens:

- an attempt planned on the top rung ends unticked;
- `STALL_LIMIT` attempts in a row make no progress;
- `STALL_LIMIT` attempts fail with escalation off;
- the worker prints `LOOPSTER_STUCK` (its attempt cap);
- the step records more than 8 `WAITING` outcomes.

The runner then inserts a diagnose-and-fix step `<id>dx` before `<id>`, on the top rung (commit `chore(loopster): diagnose <id>`). After it, `<id>` gets one more top-rung attempt. If that or the diagnosis fails, `<id>`, an unfinished `<id>dx` and the ids on its `Dependents:` line become `- [~]` with a `Deferred <date>: <reason>` line, one line goes to the owner queue (commit `chore(loopster): defer <id>`), and the runner carries on. A program with only deferred steps left is archived and the next queued program starts.

To un-defer a step, change its `[~]` back to `[ ]` and run `loopster/start.sh`. A program already archived with deferred steps needs them in a new program.

### When something is missing; the owner queue

Workers never block (`PROMPT.md` § "When something is missing"):

- A missing decision: the worker takes the recommended option, records `Decision (Claude-chosen): …` in PROGRESS and a note under the record step, and adds an owner-queue line (`owner: confirm or change …`).
- Missing credentials or an outside party: it builds the test or development equivalent and adds an owner-queue line (`owner: provide …` / `contact …`).
- A legacy `LOOPSTER_BLOCKED` counts as a failed attempt, never a stop.

The owner queue (`LOOPSTER_OWNER_QUEUE`, default `loopster/OWNER_QUEUE.md`) is only appended to by Loopster; delete or edit lines once handled. PROGRESS statuses: `DONE | INCOMPLETE | WAITING | FAILED | ENV_FAULT | STUCK`.

## Status

`loopster/start.sh --status` prints the runner, program and progress, plus the stop flag, autostart, deferred steps, current wait, owner-queue line count and an interrupted step.

`loopster/status.py --steps` (= `loopster/start.sh --steps`) is the short view: steps finished, the running step (model · effort, attempt, elapsed of expected time) and the remaining steps after it (the first 10; `--all-steps` lists every one), plus deferred steps when there are any; in a build of several programs also the build's steps finished / total and the steps left in queued programs. You ask for it with "steps status", or "steps watch" for it after every step (the `loopster-status` skill).

`loopster/status.py` (= `loopster/start.sh --table`) prints Markdown sections: Build (only with more than one program), Done, Done by provider, Done by provider · model · effort, Done by account, Done by person, Done steps (last 15; `--all-steps` for all), Current step, Remaining, Remaining by model · effort. `--build <prefix>` picks which archived programs count in the build; `--json` gives the same data. The running step's tokens are read live from the worker's stream. In `loopster/metrics.jsonl`, `tokens_source` is `result` for a finished session and `live` for one that ended without a result.

## Tunables

Environment or `loopster/models.conf`: `SOFT_LIMIT` (15m, logged only), `ITERATION_TIMEOUT` (60m safety cap), `MAX_ITERATIONS` (0 = no cap), `STALL_LIMIT` (3, no-progress attempts before a step is stuck), `PAUSE_SECONDS` (2), `LIMIT_FALLBACK_WAIT` (30m), `LIMIT_MAX_WAITS` (0 = no cap), `FABLE_FALLBACK_WAIT` (5h, Fable skip when its reset time is unreadable), `ENV_BACKOFF_MAX` (30m), `LOOPSTER_MIN_FREE_MB` (2048; 0 disables the disk check), `LOOPSTER_CLAUDE_BIN` (claude).
