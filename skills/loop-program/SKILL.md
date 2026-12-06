---
name: loop-program
description: Use for ANY user request, in any project on this machine, that needs more than about 15 minutes — features, phases, programs, sweeps, refactors, migrations, multi-file fixes, "work out all of X", approved plans. Turns the request into atomic steps run by the autonomous loop (one fresh claude -p session per step of about 15 minutes) and starts it. Do not implement such work inline; work that fits in about 15 minutes is done inline. Not for loop worker sessions (those follow loop/PROMPT.md).
---

# Loop program (machine-wide)

Standing rule: every multi-step task runs through the autonomous loop — one fresh `claude -p` session per small step of about 15 minutes; the next session starts as soon as the previous one exits; a step running a bit past 15 minutes is allowed to finish (only a hung session is killed, at a 60-minute safety cap) — automatically, in every project, without the user having to ask, approve the step list, or start anything.

You are an interactive session. You do NOT implement the work. You turn it into a program for the loop and start it. Kit: `~/.claude/loop-kit/` (Windows: `<home>/.claude/loop-kit/`, see below).

## Every OS (Linux, macOS, Windows)

The kit runs on Linux, macOS and native Windows. Every `loop/` holds both script sets (`.sh` and `.ps1`), so a repository works on every OS. Commands in this skill are written in the Linux/macOS form; on Windows use the Windows form from the table below.

- **Detect Windows** before the first kit command. Bash tool: `uname -s` prints `MINGW…`, `MSYS…` or `CYGWIN…` (Git Bash), or `echo "$OS"` prints `Windows_NT`. PowerShell tool: `$IsWindows` is `True`. Anything else is Linux/macOS.
- **Claude Code on Windows** runs shell commands through Git Bash when Git for Windows is installed (or `CLAUDE_CODE_GIT_BASH_PATH` names its `bash.exe`); without Git Bash it uses its PowerShell tool. The kit itself needs Git for Windows and PowerShell 7.2+ (`pwsh`). The Windows forms below work unchanged in both shells: they use `pwsh` and `py`, and forward slashes, which Windows accepts.
- `.ps1` scripts run as `pwsh -NoProfile -File <script> <args>`. If PowerShell refuses a script (execution policy, files from a downloaded zip), add `-ExecutionPolicy Bypass` after `-NoProfile` (this process only; no machine setting changes).
- Python on Windows is `py -3` (the python.org launcher); without it use `python`, or the `LOOP_PYTHON` value in `<home>/.claude/loop-kit/config.env`. Never `python3` there: it may be the Microsoft Store stub. Python scripts take the same arguments on every OS.
- `<home>` = the absolute home folder (`$HOME`; on Windows `%USERPROFILE%`, written with forward slashes, e.g. `C:/Users/<you>`). If `CLAUDE_CONFIG_DIR` is set, it replaces `<home>/.claude`.
- Plain `git` and the POSIX tools (`grep`, `tail`) work as written in Git Bash. In the PowerShell tool use the PowerShell forms in the table.

| Action | Linux / macOS | Windows (Git Bash or PowerShell) |
|---|---|---|
| Install or upgrade the kit in this repository | `~/.claude/loop-kit/install.sh` (another repo: `~/.claude/loop-kit/install.sh <repo>`) | `pwsh -NoProfile -File <home>/.claude/loop-kit/install.ps1` (another repo: add `<repo>`) |
| Validate a steps file only | `loop/new_program.sh --check <steps-file>` | `pwsh -NoProfile -File loop/new_program.ps1 -Check <steps-file>` |
| Hand off a new program | `loop/new_program.sh <slug> <steps-file>` | `pwsh -NoProfile -File loop/new_program.ps1 <slug> <steps-file>` |
| Start or resume the runner | `loop/start.sh` | `pwsh -NoProfile -File loop/start.ps1` |
| Stop after the current step | `loop/start.sh --stop` | `pwsh -NoProfile -File loop/start.ps1 -Stop` |
| Status (runner, program, step, stop flag) | `loop/start.sh --status` | `pwsh -NoProfile -File loop/start.ps1 -Status` |
| Status table | `loop/start.sh --table` or `python3 loop/status.py [--program <slug>] [--json]` | `pwsh -NoProfile -File loop/start.ps1 -Table` or `py -3 loop/status.py [--program <slug>] [--json]` |
| Short view (steps) | `loop/start.sh --steps` | `pwsh -NoProfile -File loop/start.ps1 -Steps` |
| Rung calibration for `est:` / `tok:` | `python3 loop/status.py --calibration` | `py -3 loop/status.py --calibration` |
| Loop controls | `loop/start.sh --controls` or `python3 loop/controls.py show` | `pwsh -NoProfile -File loop/start.ps1 -Controls` or `py -3 loop/controls.py show` |
| Restart at boot or logon (opt-in) | `loop/autostart.sh enable` (`disable`, `status`; crontab) | `pwsh -NoProfile -File loop/autostart.ps1 enable` (`disable`, `status`; Task Scheduler, at logon) |
| Live dashboard (user's own terminal) | `python3 /abs/repo/loop/dashboard.py` | `py -3 C:/abs/repo/loop/dashboard.py` |
| Web dashboard | `python3 <home>/.claude/loop-kit/web/loop_web.py --start` | `py -3 <home>/.claude/loop-kit/web/loop_web.py --start` |
| Follow the log | `tail -f loop/loop.log` | Git Bash: the same; PowerShell: `Get-Content -Wait -Tail 20 loop/loop.log` |
| Latest iteration in the log | `grep -- '--- iteration' loop/loop.log \| tail -1` | Git Bash: the same; PowerShell: `Select-String -SimpleMatch -Pattern '--- iteration' loop/loop.log \| Select-Object -Last 1` |
| Install the kit machine-wide (kit source folder) | `./setup.sh` | `pwsh -NoProfile -File setup.ps1` |

On Windows the runner is a hidden background process, not a tmux session: `loop/start.ps1 -Status` names it, and the log shows its progress.

## When this applies

- Applies: anything needing more than about 15 minutes, or a plan.
- Does not apply: questions, explanations, reviews the user reads in chat, any task that fits in about 15 minutes (do it inline), edits to the loop files themselves.
- If your prompt is `loop/PROMPT.md`, you are a worker: ignore this skill.

## Procedure

1. **Repository.** The loop needs a git repo (commits are its progress record).
   - `git rev-parse --show-toplevel` fails, or the top level is `$HOME` or `/`: ask the user (one question) which project directory to use, or whether to `git init` the current one with an initial commit — genuine decision (it commits everything present).
   - Uncommitted changes the user made (`git status --short` not clean): ask once — commit them first (recommended), or leave them (workers never touch them; a step that must change such a file waits as an environment fault and adds an owner-queue line). Never stash or discard them.
2. **Kit.** If `loop/run_loop.sh` is missing, run `~/.claude/loop-kit/install.sh` (Windows: `pwsh -NoProfile -File <home>/.claude/loop-kit/install.ps1`; creates `loop/`, `loop/RULES.md` with project specifics pending, `loop/models.conf`, .gitignore entries; commits). If `loop/status.py` is missing the repo has a pre-2.0 kit: when no runner is active, upgrade it with the same command (it never touches RULES, tasks, progress or archive). A runner already active in the repo is fine — do not reinstall or upgrade under it.
3. **Decisions first.** Workers cannot ask questions. Find the choices that are genuinely the user's (product behaviour, scope, destructive or outward-facing actions, credentials) and ask them in ONE AskUserQuestion round, recommended option first. Decide everything with a sensible default yourself and write it into the steps file. Do not ask for approval of the plan or the step list.
4. **Write the steps file** in your scratchpad (not in `loop/`), from `loop/TASKS.template.md`:
   - Header: title, outcome, spec/plan path, owner decisions, `## Context loading` (exact read commands a fresh worker needs), `## Project rules` pointer to `loop/RULES.md`, step format.
   - Steps `- [ ] **S001** [refs] {rung:<model>-<effort> est:<n>m tok:<n>M} … Files: … Verify: …` — unique ids, every step has a `Verify:` clause with commands and a `{rung:…}` tag. Pick each rung with the guide in `loop/TASKS.template.md` § Step format: the cheapest rung that does the step reliably (`haiku-low` mechanical recipes … `opus-medium` default … `opus-xhigh` hardest reasoning); `fable-high` only for the steps you judge hardest of the program; never `max`. `est:` = expected minutes, `tok:` = expected tokens (all tokens, cache reads included; typical step 1–4M); they feed the user's status table, so estimate honestly. Size a step for about 15 minutes of work, but take its `est:` and `tok:` from `python3 loop/status.py --calibration` for the rung you tag: the median, or the 75th percentile for a step bigger than usual. Never write `est:15m` because 15 minutes is the size target. Rungs marked `few data` or missing: use the defaults in `loop/TASKS.template.md` § Step format (or the nearest calibrated rung) and round up. Size: about 15 minutes for a fresh session to orient, do and verify one step (a test + its change, a schema change with its code, a page, a recon file) — small, but not so small that orientation dominates. Long jobs become a launch step + a wait step (`loop/RULES.md`).
   - Parallel steps (kit 4.1, optional; they only run side by side when the user sets `LOOP_PARALLEL` above 1, otherwise in file order): a step that does not need the step just before it may carry `par` in its tag (it waits for the nearest earlier step without `par`/`after:`), or `after:S004,S005` (it waits for exactly those earlier steps; implies `par`), e.g. `{rung:opus-medium est:7m tok:2M after:S004,S005}`. Tag a step `par`/`after:` only when its `Files:` (paths in backticks, so the checker can compare them) share no path with any step that may run beside it (each runs in its own git worktree; overlapping edits conflict and the runner re-runs the later one alone). Never on planning, expansion, review, regression, record or release steps, or any step that inserts steps: those stay untagged so they run alone. Typical shape: a base step, then independent `after:<base>` steps on disjoint files, then a join step `after:<them>` or an untagged review. Run `loop/new_program.sh --check <steps-file>` and fix its errors (E6: an `after:` id that is unknown or later in the file); warning W5 (two steps that may run at once share a `Files:` path) or W6 (`par`/`after:` on a step that inserts steps) means drop that tag or split the files.
   - Sections `## T<n> — <area>` with a `Context:` line, each ending with a review step ("may insert follow-up steps"); the program ends with regression, a check on the real running app the way a user would use it, and a record/docs step (plus a memory update when the work is a tracked program).
   - Big or vague work: write planning steps (recon + plan file in the repo) and one "expand plan Task N into atomic steps" step per plan task; workers insert the detailed steps.
   - Apply the project's own standing rules (its `CLAUDE.md`, memory) inside the steps where they bite.
   - A freshly installed kit makes `new_program.sh` put `S000` (teach `loop/RULES.md` the project's build/test/run commands) at the top automatically — do not write it yourself.
5. **Hand off:** `loop/new_program.sh <kebab-slug> <steps-file>` (Windows: `pwsh -NoProfile -File loop/new_program.ps1 <kebab-slug> <steps-file>`) — validates, installs as `loop/TASKS.md` (committed, fresh `loop/PROGRESS.md`) or queues it in `loop/queue/` behind a running program, then runs `loop/start.sh` (detached tmux session named by `loop/start.sh --status`; no-op when a runner is active). While the stop flag is set, `new_program.sh` installs or queues but starts nothing: only the user's `loop/start.sh` resumes. Never start a second runner. Never reword, tick or delete steps of a running program; to correct or inform a later step, add an indented `  - Note from <who>: …` line under it (or a `- Note from …` line at the end of `## Context loading` for all remaining steps) — workers read notes under their step and notes win over the step's wording; new steps go only at the end. Edit right after an iteration starts (`grep -- '--- iteration' loop/loop.log | tail -1`, worker busy for minutes) and commit only `loop/TASKS.md` at once, so no worker sees a dirty tree.
6. **Check:** `loop/start.sh --status` (Windows: `pwsh -NoProfile -File loop/start.ps1 -Status`). If time allows, confirm the first iteration finished (`STEP_DONE` in `loop/loop.log`, a `[S00x]` commit).
7. **Tell the user** in a few lines: program, step count, running or queued, how to watch (`loop/start.sh --status` prints the tmux attach command, `tail -f loop/loop.log`; on Windows give the Windows forms from § Every OS: there is no tmux, the runner is a background process), push disabled while the loop runs. Do NOT arm a monitor: loop reports are opt-in (`~/.claude/CLAUDE.md` § Loop status reports). Mention once that they can say "watch the loop" (or `/loop-status watch`) in the session where they want a table after every step, or run `loop/start.sh --table` (Windows: `pwsh -NoProfile -File loop/start.ps1 -Table`) any time. End with the `Next: <step id> — <what it does>` line.

## Platform segregation

- One loop per platform (repository): its own `loop/` (RULES, TASKS, PROGRESS, queue, archive, lock, runner, tmux session `loop-<name>-<path hash>`). Never point a program at another platform's loop or run one runner for several repos.
- Project-specific rules and lessons go into that platform's `loop/RULES.md` / `CLAUDE.md` / memory only — never into `~/.claude/CLAUDE.md`, this skill, the kit, or another platform.
- A program edits only its own repo; multi-platform work = one program per platform, each handed to that platform's `loop/new_program.sh`.
- Kit upgrades are per platform (`install.sh <repo>`), never under a running runner, never touching RULES/TASKS/PROGRESS/archive. Generic improvements found in one platform go into `~/.claude/loop-kit/` deliberately, then each platform opts in.

## Handoffs that reach far-ahead steps

Workers read only the end of `loop/PROGRESS.md`. Anything a later (not the next) step must know lives under that step as a `Note from` line (`loop/PROMPT.md` § Notes for later steps); minor findings left unfixed go as notes under the record step. When you check on a running program, scan recent PROGRESS handoffs for notes that name far-ahead steps but were left only in the log, and attach them as above.

## Runner facts (to answer questions)

- Model ladder (kit 2.0, `loop/models.conf`): `haiku-low → sonnet-medium → sonnet-high → sonnet-xhigh → opus-medium → opus-high → opus-xhigh → fable-high`. A step runs on its `{rung:…}` tag (untagged: `LOOP_DEFAULT_RUNG`, opus-medium); an attempt that ends without the step ticked (no progress, handoff, safety-cap kill) retries one rung higher; a WAITING handoff keeps its rung. Fable hitting its usage limit (also mid-step) → the same session is resumed at once on opus-xhigh and Fable is skipped until its reset; any other usage limit is waited out. `max` effort is never used. Workers may record 3 INCOMPLETE/FAILED entries per step before the step counts as stuck.
- Metrics (kit 2.0, needs python3): workers run with `--output-format stream-json --verbose`; every attempt is one line in `loop/metrics.jsonl` (gitignored; moved into `loop/archive/<program>/metrics.jsonl` and committed when the program is archived): step, rung, attempt, outcome, seconds, expected seconds/tokens and their source, tokens (input + output + cache writes + cache reads, all models), list-price cost-equivalent. `python3 loop/status.py [--program <slug>] [--json]` (= `loop/start.sh --table`) prints the tables. Expected values: the step's `est:`/`tok:` tag, else the median of 5+ finished attempts on that rung across this platform's history, else a labelled default guess.

- Per iteration: `timeout --kill-after=30s 60m claude -p "$(cat loop/PROMPT.md)" --dangerously-skip-permissions --output-format stream-json --verbose --model <m> --effort <e>` in the background (gtimeout or a bash watchdog where GNU timeout is missing). Steps are sized for ~15 minutes; at `SOFT_LIMIT` (15m) the runner only logs "still running after 15m; letting it finish"; 60m is a safety cap for hung sessions. Next session 2 s after a worker exits. Each finished step logs `step done: <id> [<program>] — <done>/<total> steps (<pct>%), <secs>s; next: <id>`.
- Graceful stop: `loop/start.sh --stop` — the runner finishes the current step, then exits 7. The flag stays set, also with no runner active, until a plain `loop/start.sh`. SIGTERM to the runner stops it the same way but sets no flag. `loop/start.sh --status` prints progress. Kits installed before 2026-11-23 kill at 15m and have no `--stop`: upgrade with `install.sh` while the runner is idle (stop it first with SIGTERM to `run_loop.sh`, which also waits for the current step).
- Finished program → archived to `loop/archive/<date>-<slug>/` (committed) → next queued program starts; stops when the queue is empty.
- The runner stops only when nothing is left (exit 0) or on the stop flag or a signal (exit 7). It never stops for a decision, a stuck step, a usage limit or a broken environment (kit 3.0).
- Stuck step: a diagnose step `<id>dx` on the top rung is inserted before it; if the step still fails, it and its dependents are deferred (`- [~]`), recorded in the owner queue, and the runner continues. The user un-defers a step by changing `[~]` back to `[ ]` and running `loop/start.sh`.
- Owner queue (`LOOP_OWNER_QUEUE`, default `loop/OWNER_QUEUE.md`): deferred steps, decisions a worker took itself, credentials or outside parties it worked around.
- Environment faults (database down, full disk, network or API errors) are retried with back-off, with no limit.
- Account usage limits are waited out until the reset, with no limit (`LIMIT_MAX_WAITS` > 0 restores exit 6).
- An interrupted step (reboot, kill, crash) runs again at the next start; changes the loop did not make are never touched.
- Restart at boot and by a watchdog is opt-in per platform: `loop/autostart.sh enable` (`disable`, `status`); an executable `loop/on_boot.sh` runs first after a boot.
- Kits older than 3.0 stop on `LOOP_BLOCKED`, stalls and iteration caps: upgrade with `install.sh` while the runner is idle.
- One runner per repo (flock `loop/.lock`); loops in different repos run independently. `git push` disabled for every remote while it runs (pushurl `no_push`), restored on exit or next start.
- Upgrade a repo's kit after editing `~/.claude/loop-kit/`: `~/.claude/loop-kit/install.sh <repo>` (refused while that repo's runner is active).
- Windows (kit 4.0): `loop/run_loop.ps1` is the same runner in PowerShell (same files, log lines, exit codes and settings); it runs as a hidden background process instead of tmux, kills a hung worker with its process tree, and `loop/autostart.ps1` uses Task Scheduler (at logon, while the user is logged on) instead of crontab.
- Parallel steps (kit 4.1, opt-in): `LOOP_PARALLEL=<n>` (1–8, default 1) runs up to n ready `par`/`after:` steps at once, each in its own worktree `loop/.worktrees/<id>` on branch `loop/<id>`; only the runner writes `TASKS.md`/`PROGRESS.md` (from the worker's handoff file) and fast-forwards each finished branch; a merge conflict re-runs that step alone on the main tree (`merge conflict:` in the log, branch kept as `loop/conflict/<id>`). Steps without `par`/`after:` run alone. At 1 the tags are ignored and the order is as in 3.x.
- Plan review (kit 4.0, opt-in): `LOOP_PLAN_REVIEW=on` in `loop/models.conf` (or the environment, or the web drawer's Safety settings) makes `new_program` (`.sh` and `.ps1`, at install and at queue time) insert `## T0 — Plan review` with step `S000r` before the first step, on `LOOP_PLAN_REVIEW_RUNG` (default opus-high). S000r reads the program, runs `plan_lint.py`, adds `Note from S000r` lines and may insert missing steps; it never rewords, reorders or deletes steps. A program that already has S000r gets no second one. Default `off`: the installed file is as in 3.x. Both runners run S000r as an ordinary step.
- Tunables: `ITERATION_TIMEOUT`, `MAX_ITERATIONS`, `STALL_LIMIT`, `PAUSE_SECONDS`, `LIMIT_FALLBACK_WAIT`, `LIMIT_MAX_WAITS`, `ENV_BACKOFF_MAX`, `LOOP_MIN_FREE_MB`.
