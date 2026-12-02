# Concepts

This page explains the ideas behind Loopster: what a project, phase, topic and step are, how one step runs, what happens when a step fails or a usage limit hits, and how the runner keeps going without you. Read it once before you start your first loop. Commands are given for **Linux / macOS (bash)** first and **Windows (PowerShell 7)** second; run them from the project's root folder.

Before you start: Loopster is installed ([Install](install.md)). The words in bold are defined in the [Glossary](glossary.md).

Contents: [Project, phase, topic, step](#project-phase-topic-step) · [One fresh session per step](#one-fresh-session-per-step) · [The life of one step](#the-life-of-one-step) · [Rungs and the ladder](#rungs-and-the-ladder) · [Escalation and retries](#escalation-and-retries) · [Diagnose steps, deferral and the owner queue](#diagnose-steps-deferral-and-the-owner-queue) · [Never-stop behaviour](#never-stop-behaviour) · [Queue and archive](#queue-and-archive) · [Metrics and calibration](#metrics-and-calibration) · [One loop per project](#one-loop-per-project) · [Sandbox](#sandbox) · [Verification](#verification) · [Plan checker and undo](#plan-checker-and-undo)

## Project, phase, topic, step

- A **project** is one git repository with its own loop in a `loop/` folder. (The code and some file names call it a *platform*.)
- A **phase** is one list of steps with a goal, for example "add CSV export". It lives in `loop/TASKS.md` while it runs. (The code calls it a *program*.)
- A **topic** is a `## ` section of a phase that groups related steps, for example "T1 — Export".
- A **step** is one checkbox line in `loop/TASKS.md`, sized for about 15 minutes of work, that ends with a `Verify:` clause: the commands that prove it is done.

```text
- [ ] **S003** {rung:sonnet-high est:12m tok:2.0M} Add the CSV writer and its unit test. Files: src/export/csv.py, tests/test_csv.py. Verify: pytest tests/test_csv.py passes.
```

The runner works through the unchecked steps from top to bottom. Each finished step is one commit whose subject ends with the step id, for example `feat(export): CSV writer [S003]`, and one entry in `loop/PROGRESS.md`. See your project's phase in short form:

**Linux / macOS (bash)**

```bash
loop/start.sh --steps        # finished, running and remaining steps
```

**Windows (PowerShell 7)**

```powershell
.\loop\start.ps1 -Steps
```

## One fresh session per step

Each step runs in a new, non-interactive Claude Code session (`claude -p`), called a **worker**. The worker reads the project rules (`loop/RULES.md`), the phase header and its one step, does it, runs the `Verify:` commands, ticks the box, writes a `PROGRESS.md` entry, commits and exits. The next step starts in another fresh session.

Why: one long session slowly fills its context with old output, gets slower and more expensive with every turn, and stops when the session or the chat ends. Small fresh sessions keep every step's context small and cheap, and nothing depends on a session's memory: everything the next step needs is in git, in `loop/TASKS.md` (as `Note from …` lines under later steps) or in `loop/PROGRESS.md`. A worker never asks a question, because nobody is there to answer it (see [Diagnose steps, deferral and the owner queue](#diagnose-steps-deferral-and-the-owner-queue)).

A step that needs a bit more than 15 minutes is allowed to finish. Only a hung session is stopped, at a safety cap of 60 minutes (`ITERATION_TIMEOUT`).

## The life of one step

```text
 runner picks the first "- [ ]" step
        │
        ▼
 choose the rung ── tag {rung:…}, else LOOP_DEFAULT_RUNG; one rung higher on a retry
        │
        ▼
 start a worker:  claude -p  --model <model>  --effort <effort>   (inside the sandbox if LOOP_SANDBOX is on)
        │
        ▼
 worker: read rules + step → do it → run Verify: → tick [x] → PROGRESS entry → commit "… [S003]"
        │
        ├── STEP_DONE ──────────► (LOOP_VERIFY on: runner re-checks Verify:, reopens a false tick)
        │                          record metrics → next step
        ├── INCOMPLETE / FAILED ─► retry one rung higher (escalation)
        ├── CONTINUE ────────────► fresh session, same rung (turn budget reached; not a failure)
        ├── WAITING ─────────────► same rung later (a background job is still running)
        ├── ENV_FAULT ───────────► wait 1, 2, 4 … minutes, run the probe, retry (no attempt used)
        ├── usage limit ─────────► wait until the reset, retry the same step
        └── stuck ───────────────► diagnose step <id>dx, one more try, else defer to the owner queue
```

When the machine reboots or the runner is killed mid-step, the next start resumes: it kills an orphan worker, writes a resume note that separates the attempt's files from files that were already changed, and runs the step again from the last commit. The first interruption of a step is free; later ones count as failed attempts. With [autostart](autostart.md) enabled, the runner comes back by itself after a reboot.

See where the runner is now:

**Linux / macOS (bash)**

```bash
loop/start.sh --status
tail -n 20 loop/loop.log
```

**Windows (PowerShell 7)**

```powershell
.\loop\start.ps1 -Status
Get-Content .\loop\loop.log -Tail 20
```

## Rungs and the ladder

A **rung** is a model and an effort level, written `<model>-<effort>`, for example `sonnet-high`. The **ladder** is the list of rungs from cheapest to strongest (`LOOP_LADDER` in `loop/models.conf`):

```text
haiku-low → sonnet-medium → sonnet-high → sonnet-xhigh → opus-medium → opus-high → opus-xhigh → fable-high
```

Each step's tag names its rung: the cheapest one that does the step reliably. A mechanical edit gets `haiku-low` or `sonnet-medium`; design, tricky code and reviews get an Opus rung. A step without a tag runs on `LOOP_DEFAULT_RUNG` (`opus-medium`). `LOOP_FLOOR_RUNG` sets a lowest rung for every step. `max` effort is never on the ladder and never chosen automatically. When the top model hits its usage limit, the same session continues at once on `LOOP_FABLE_FALLBACK` (`opus-xhigh`) until the limit resets. `LOOP_MODEL_SELECTION=0` passes no model at all, for accounts without these models.

See and change the ladder settings (changes apply from the next step):

**Linux / macOS (bash)**

```bash
python3 loop/controls.py show
python3 loop/controls.py set LOOP_FLOOR_RUNG sonnet-medium
```

**Windows (PowerShell 7)**

```powershell
py -3 loop\controls.py show
py -3 loop\controls.py set LOOP_FLOOR_RUNG sonnet-medium
```

Every key is listed in [Controls](controls.md); the files are described in [Configuration](configuration.md).

## Escalation and retries

An attempt that ends without the step ticked (the worker handed off with `INCOMPLETE`, wrote `FAILED`, made no progress or was killed at the safety cap) is retried **one rung higher** (`LOOP_ESCALATE=1`, the default). A retry reads the earlier attempts' handoff notes in `PROGRESS.md` and takes a different approach where they failed.

Not every unfinished attempt is a failure:

- `CONTINUE`: the worker reached its turn budget (`LOOP_TURN_BUDGET`, 50 turns) and handed off cleanly. A fresh session continues on the same rung, at most `LOOP_MAX_CONTINUES` (4) times per step.
- `WAITING`: the step waits for a long background job (a build, a test suite). It keeps its rung; at most 8 waits per step.
- `ENV_FAULT` and usage limits cost no attempt and no escalation (see [Never-stop behaviour](#never-stop-behaviour)).

`LOOP_ESCALATE=0` keeps every retry on the planned rung. Read a step's attempts:

**Linux / macOS (bash)**

```bash
grep -n 'S003' loop/PROGRESS.md
```

**Windows (PowerShell 7)**

```powershell
Select-String -Path .\loop\PROGRESS.md -Pattern 'S003'
```

## Diagnose steps, deferral and the owner queue

A step is **stuck** when an attempt on the top rung ends unticked, when `STALL_LIMIT` (3) attempts in a row make no progress, when the worker reports its own attempt cap (3 failed attempts), or after more than 8 waits. The runner then:

1. inserts a **diagnose step** `<id>dx` directly before it, on the top rung. It finds out why the step keeps failing, fixes what it can, and writes a note under the step;
2. gives the step one more attempt on the top rung;
3. if that also fails, **defers** the step: its box becomes `- [~]` with a `Deferred <date>: <reason>` line, the steps that depend on it are deferred with it, one line goes to the owner queue, and the runner carries on with the rest of the phase.

The **owner queue** (`loop/OWNER_QUEUE.md`, setting `LOOP_OWNER_QUEUE`) is the list of things waiting for you. The loop only appends to it:

- deferred steps;
- decisions a worker had to take without you (`Decision (Claude-chosen): …`): it takes the recommended or safest reversible option, builds on it, and asks you to confirm or change it;
- credentials or outside parties it worked around: it builds against a mock, fixture or sandbox account, never a production secret, and asks you to provide the real one.

Read it now and then, act on each line, and delete the lines you have handled. To retry a deferred step, change its `[~]` back to `[ ]` and start the runner.

**Linux / macOS (bash)**

```bash
cat loop/OWNER_QUEUE.md
loop/start.sh                 # after changing a [~] back to [ ]
```

**Windows (PowerShell 7)**

```powershell
Get-Content .\loop\OWNER_QUEUE.md
.\loop\start.ps1              # after changing a [~] back to [ ]
```

## Never-stop behaviour

The runner never stops to wait for you. It ends only when nothing is left (no unchecked step and an empty queue), when you stop it, or on a signal. Everything else is waited out or worked around:

| Event | What the runner does |
|---|---|
| Usage limit ("You've hit your … limit · resets …") | Waits until the reset time, then retries the same step. No cap by default (`LIMIT_MAX_WAITS=0`). |
| Environment fault (network or API error, `claude` not runnable, disk below `LOOP_MIN_FREE_MB`, or a worker reports `LOOP_ENV_FAULT`) | Waits with back-off (1, 2, 4 … minutes, at most `ENV_BACKOFF_MAX`, 30 minutes). Runs the entry's `- Probe:` command after each wait and starts the step again once it passes. |
| A decision, a credential or another person is missing | The worker takes the recommended option or builds a stand-in, and writes it to the owner queue. |
| A step keeps failing | Diagnose step, then deferral (above). |
| Reboot, crash, killed runner | Resumes the step at the next start; autostart restarts it after a reboot. |

Stopping is your switch. `loop/start.sh --stop` sets a stop flag: the current step finishes first, and no watchdog or autostart restarts the runner while the flag is set. A plain `loop/start.sh` clears it and starts again.

**Linux / macOS (bash)**

```bash
loop/start.sh --stop          # finish the current step, then stop
loop/start.sh                 # clear the stop flag and start
```

**Windows (PowerShell 7)**

```powershell
.\loop\start.ps1 -Stop
.\loop\start.ps1
```

The runner's exit codes, the watchdog and the boot hook are in [Command line](cli.md) and [Autostart](autostart.md).

## Queue and archive

A project runs one phase at a time. A new phase is checked and then either installed (when no phase is active) or **queued** in `loop/queue/`, and starts automatically when the current one ends. When a phase has no unchecked steps left (or only deferred ones), the runner **archives** it: its `TASKS.md`, `PROGRESS.md` and metrics move to `loop/archive/<date>-<slug>/` and are committed, and the next queued phase starts.

**Linux / macOS (bash)**

```bash
loop/new_program.sh --check my-phase.md      # check only; installs and queues nothing
loop/new_program.sh csv-export my-phase.md   # install or queue it, and start the runner
ls loop/queue/ loop/archive/
```

**Windows (PowerShell 7)**

```powershell
.\loop\new_program.ps1 -Check my-phase.md
.\loop\new_program.ps1 csv-export my-phase.md
Get-ChildItem .\loop\queue, .\loop\archive -Name
```

How to write a phase by hand: [Writing programs](writing-programs.md). From Claude Code, the `loop-program` skill writes and queues it for you: [Claude Code](claude-code.md).

## Metrics and calibration

Each step's tag also carries two estimates: `est:` (expected minutes) and `tok:` (expected tokens, for example `2.0M`). Every attempt is recorded as one line in `loop/metrics.jsonl` (rung, minutes, tokens, turns, outcome) and archived with its phase. The status table compares actual and expected time and tokens, shows the pace (expected ÷ actual), the share of tokens and cost per rung, and a projected finish.

**Calibration** turns finished steps into averages per rung (minutes, tokens and turns), so the next phase's `est:` and `tok:` values match how your project really runs. Review and fix steps add `Defect:` lines, and the status report shows quality per rung, so you can see whether a cheaper rung is good enough.

**Linux / macOS (bash)**

```bash
python3 loop/status.py                  # the full status table
python3 loop/status.py --calibration    # minutes, tokens and turns per rung
```

**Windows (PowerShell 7)**

```powershell
py -3 loop\status.py
py -3 loop\status.py --calibration
```

## One loop per project

Every project has its own loop: its own `loop/` folder, rules, tasks, progress, queue, archive, lock and runner. Loops never share state, and a phase changes only its own repository. Work that spans two repositories is two phases, one in each project's loop. Only one runner can run in a project at a time (a second one exits with code 5).

The machine install (`<kit home>`) holds only the generic kit. A project gets a newer kit only when you install it into that project, never while its runner is running (see [Update](install.md#update)). The web dashboard shows every loop on the machine on one page.

**Linux / macOS (bash)**

```bash
~/.claude/loop-kit/install.sh <repo>     # give another project its own loop
```

**Windows (PowerShell 7)**

```powershell
pwsh -NoProfile -ExecutionPolicy Bypass -File "$HOME\.claude\loop-kit\install.ps1" <repo>
```

## Sandbox

By default (`LOOP_SANDBOX=off`) workers run with `--dangerously-skip-permissions`: they can do anything your user account can do. A **sandbox** confines them:

| Mode | What it confines |
|---|---|
| `off` (default) | Nothing. |
| `repo` | Claude Code's sandbox: shell commands write only to the repository and temp folders; network only to the allowlist (`LOOP_SANDBOX_NET`). |
| `strict` | As `repo`, and reads are limited to the working folders, `LOOP_SANDBOX_READ` and system paths. |
| `process` | The whole worker process under Anthropic's sandbox runtime (`srt`). |
| `container` (experimental) | The whole worker in a Docker or Podman container. |

The loop's own scripts stay read-only to the worker in every mode. If the sandbox cannot run, the loop waits as for an environment fault; it never runs a worker unconfined instead. `repo`, `strict` and `process` work on Linux, macOS and WSL2; on native Windows only `container` works, because Claude Code's sandbox does not run there.

**Linux / macOS (bash)**

```bash
python3 loop/controls.py set LOOP_SANDBOX repo
```

**Windows (PowerShell 7)**

```powershell
py -3 loop\controls.py set LOOP_SANDBOX container    # native Windows: container only
```

Set-up, allowlists and limits per OS: [Sandbox](sandbox.md) and [Security](security.md).

## Verification

A worker ticks its own box. With **runner verification** on, the runner checks that claim after the worker exits: `LOOP_VERIFY=commands` re-runs the step's `Verify:` commands itself; `full` also has a cheap verifier session judge the prose checks. A step that was marked done but fails the check is reopened and retried like a failed attempt. The default `off` trusts the worker, as before.

**Linux / macOS (bash)**

```bash
python3 loop/controls.py set LOOP_VERIFY commands
```

**Windows (PowerShell 7)**

```powershell
py -3 loop\controls.py set LOOP_VERIFY commands
```

Details: [Verification](verification.md).

## Plan checker and undo

- **Plan checker.** Every new phase is checked before it is installed or queued: step format, ids, rungs on the ladder, a `Verify:` clause in every step. Errors block it; warnings are shown. `LOOP_PLAN_REVIEW=on` adds a plan review step that has a strong model review the plan first (default `off`). See [Plan checker](plan-checker.md).
- **Undo.** Reverts a done step's commits and puts the step back in the list, so the runner does it again. See [Undo](undo.md).

**Linux / macOS (bash)**

```bash
loop/new_program.sh --check my-phase.md
loop/start.sh --undo S004
```

**Windows (PowerShell 7)**

```powershell
.\loop\new_program.ps1 -Check my-phase.md
.\loop\start.ps1 -Undo S004
```

Next: [Use it from Claude Code](claude-code.md) · [Command line](cli.md) · [Writing programs](writing-programs.md) · [Glossary](glossary.md)
