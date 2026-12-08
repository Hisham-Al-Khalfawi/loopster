# Concepts

Loopster plans long coding work as small steps and runs each one in a fresh session of a coding agent, which does the step, checks it and commits it. Steps run on Claude Code by default, or on other agents you set up, and the runner keeps going on its own until the work is done.

This page explains the ideas behind Loopster: what a project, phase, topic and step are, how one step runs, what happens when a step fails or a usage limit hits, and how the runner keeps going without you. Read it once before you start your first phase. Commands are given for **Linux / macOS (bash)** first and **Windows (PowerShell 7)** second; run them from the project's root folder.

Before you start: Loopster is installed ([Install](install.md)). The words in bold are defined in the [Glossary](glossary.md).

Contents: [Project, phase, topic, step](#project-phase-topic-step) · [One fresh session per step](#one-fresh-session-per-step) · [The life of one step](#the-life-of-one-step) · [Plain reports from workers](#plain-reports-from-workers) · [Rungs and the ladder](#rungs-and-the-ladder) · [Escalation and retries](#escalation-and-retries) · [Diagnose steps, deferral and the owner queue](#diagnose-steps-deferral-and-the-owner-queue) · [Never-stop behaviour](#never-stop-behaviour) · [Queue and archive](#queue-and-archive) · [Metrics and calibration](#metrics-and-calibration) · [Reading and working time](#reading-and-working-time) · [The repeat guard](#the-repeat-guard) · [One Loopster per project](#one-loopster-per-project) · [Sandbox](#sandbox) · [Verification](#verification) · [Plan checker and undo](#plan-checker-and-undo) · [If something goes wrong](#if-something-goes-wrong)

## Project, phase, topic, step

- A **project** is one git repository with its own Loopster in a `loopster/` folder. (The code and some file names call it a *platform*.)
- A **phase** is one list of steps with a goal, for example "add CSV export". It lives in `loopster/TASKS.md` while it runs. (The code calls it a *program*.)
- A **topic** is a `## ` section of a phase that groups related steps, for example "T1 — Export".
- A **step** is one checkbox line in `loopster/TASKS.md`, sized for about 15 minutes of work, that ends with a `Verify:` clause: the commands that prove it is done.

```text
- [ ] **S003** {rung:sonnet-high est:12m tok:2.0M} Add the CSV writer and its unit test. Files: src/export/csv.py, tests/test_csv.py. Verify: pytest tests/test_csv.py passes.
```

The runner works through the unchecked steps from top to bottom. Each finished step is one commit whose subject ends with the step id, for example `feat(export): CSV writer [S003]`, and one entry in `loopster/PROGRESS.md`. See your project's phase in short form:

**Linux / macOS (bash)**

```bash
loopster/start.sh --steps        # finished, running and remaining steps
```

**Windows (PowerShell 7)**

```powershell
.\loopster\start.ps1 -Steps
```

## One fresh session per step

Each step runs in a new, non-interactive Claude Code session (`claude -p`), called a **worker**. The worker reads the project rules (`loopster/RULES.md`), the phase header and its one step, does it, runs the `Verify:` commands, ticks the box, writes a `PROGRESS.md` entry, commits and exits. The next step starts in another fresh session.

Why: one long session slowly fills its context with old output, gets slower and more expensive with every turn, and stops when the session or the chat ends. Small fresh sessions keep every step's context small and cheap, and nothing depends on a session's memory: everything the next step needs is in git, in `loopster/TASKS.md` (as `Note from …` lines under later steps) or in `loopster/PROGRESS.md`. A worker never asks a question, because nobody is there to answer it (see [Diagnose steps, deferral and the owner queue](#diagnose-steps-deferral-and-the-owner-queue)).

A step that needs a bit more than 15 minutes is allowed to finish. Only a hung session is stopped, at a safety cap of 60 minutes (`ITERATION_TIMEOUT`).

## The life of one step

```text
 runner picks the first "- [ ]" step
        │
        ▼
 choose the rung ── tag {rung:…}, else LOOPSTER_DEFAULT_RUNG; one rung higher on a retry
        │
        ▼
 start a worker:  claude -p  --model <model>  --effort <effort>   (inside the sandbox if LOOPSTER_SANDBOX is on)
        │
        ▼
 worker: read rules + step → do it → run Verify: → tick [x] → PROGRESS entry → commit "… [S003]"
        │
        ├── STEP_DONE ──────────► (LOOPSTER_VERIFY on: runner re-checks Verify:, reopens a false tick)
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
loopster/start.sh --status
tail -n 20 loopster/loopster.log
```

**Windows (PowerShell 7)**

```powershell
.\loopster\start.ps1 -Status
Get-Content .\loopster\loopster.log -Tail 20
```

## Plain reports from workers

You read what workers write without the code open, so they write it for you. Every entry in `loopster/PROGRESS.md` and every line in the **owner queue** (`loopster/OWNER_QUEUE.md`, the list of things only you can do) starts in plain words:

- The `Did:` line says first what changed for you: "Visitors now see the opening hours on the home page."
- A handoff says first what is done and what is left, in everyday words.
- A decision Claude took for you says the choice first, then why.
- An owner-queue line says what you must do and why, then what Loopster built meanwhile.

The technical details follow that first sentence: files, functions and commands. The first sentence has no step ids, file paths, setting keys or code.

The markers and field names stay exactly the same: `STEP_DONE`, `WAITING`, `Did:`, `Why:`, `owner:`, `meanwhile:`. Scripts and dashboards that read them keep working; only the free text after them reads differently. How to write step titles the same way: [Writing phases](writing-programs.md#plain-step-titles).

## Rungs and the ladder

A **rung** is a model and an effort level, written `<model>-<effort>`, for example `sonnet-high`. The **ladder** is the list of rungs from cheapest to strongest (`LOOPSTER_LADDER` in `loopster/models.conf`):

```text
haiku-low → sonnet-medium → sonnet-high → sonnet-xhigh → opus-medium → opus-high → opus-xhigh → fable-high
```

Each step's tag names its rung: the cheapest one that does the step reliably. A mechanical edit gets `haiku-low` or `sonnet-medium`; design, tricky code and reviews get an Opus rung. A step without a tag runs on `LOOPSTER_DEFAULT_RUNG` (`opus-medium`). `LOOPSTER_FLOOR_RUNG` sets a lowest rung for every step. `max` effort is never on the ladder and never chosen automatically. When the top model hits its usage limit, the same session continues at once on `LOOPSTER_FABLE_FALLBACK` (`opus-xhigh`) until the limit resets. `LOOPSTER_MODEL_SELECTION=0` passes no model at all, for accounts without these models.

See and change the ladder settings (changes apply from the next step):

**Linux / macOS (bash)**

```bash
python3 loopster/controls.py show
python3 loopster/controls.py set LOOPSTER_FLOOR_RUNG sonnet-medium
```

**Windows (PowerShell 7)**

```powershell
py -3 loopster\controls.py show
py -3 loopster\controls.py set LOOPSTER_FLOOR_RUNG sonnet-medium
```

Every key is listed in [Controls](controls.md); the files are described in [Configuration](configuration.md).

## Escalation and retries

An attempt that ends without the step ticked (the worker handed off with `INCOMPLETE`, wrote `FAILED`, made no progress or was killed at the safety cap) is retried **one rung higher** (`LOOPSTER_ESCALATE=1`, the default). A retry reads the earlier attempts' handoff notes in `PROGRESS.md` and takes a different approach where they failed.

Not every unfinished attempt is a failure:

- `CONTINUE`: the worker reached its turn budget (`LOOPSTER_TURN_BUDGET`, 50 turns) and handed off cleanly. A fresh session continues on the same rung, at most `LOOPSTER_MAX_CONTINUES` (4) times per step.
- `WAITING`: the step waits for a long background job (a build, a test suite). It keeps its rung; at most 8 waits per step.
- `ENV_FAULT` and usage limits cost no attempt and no escalation (see [Never-stop behaviour](#never-stop-behaviour)).

`LOOPSTER_ESCALATE=0` keeps every retry on the planned rung. Read a step's attempts:

**Linux / macOS (bash)**

```bash
grep -n 'S003' loopster/PROGRESS.md
```

**Windows (PowerShell 7)**

```powershell
Select-String -Path .\loopster\PROGRESS.md -Pattern 'S003'
```

## Diagnose steps, deferral and the owner queue

A step is **stuck** when an attempt on the top rung ends unticked, when `STALL_LIMIT` (3) attempts in a row make no progress, when the worker reports its own attempt cap (3 failed attempts), or after more than 8 waits. The runner then:

1. inserts a **diagnose step** `<id>dx` directly before it, on the top rung. It finds out why the step keeps failing, fixes what it can, and writes a note under the step;
2. gives the step one more attempt on the top rung;
3. if that also fails, **defers** the step: its box becomes `- [~]` with a `Deferred <date>: <reason>` line, the steps that depend on it are deferred with it, one line goes to the owner queue, and the runner carries on with the rest of the phase.

The **owner queue** (`loopster/OWNER_QUEUE.md`, setting `LOOPSTER_OWNER_QUEUE`) is the list of things waiting for you. Loopster only appends to it:

- deferred steps;
- decisions a worker had to take without you (`Decision (Claude-chosen): …`): it takes the recommended or safest reversible option, builds on it, and asks you to confirm or change it;
- credentials or outside parties it worked around: it builds against a mock, fixture or sandbox account, never a production secret, and asks you to provide the real one.

Read it now and then, act on each line, and delete the lines you have handled. To retry a deferred step, change its `[~]` back to `[ ]` and start the runner.

**Linux / macOS (bash)**

```bash
cat loopster/OWNER_QUEUE.md
loopster/start.sh                 # after changing a [~] back to [ ]
```

**Windows (PowerShell 7)**

```powershell
Get-Content .\loopster\OWNER_QUEUE.md
.\loopster\start.ps1              # after changing a [~] back to [ ]
```

## Never-stop behaviour

The runner never stops to wait for you. It ends only when nothing is left (no unchecked step and an empty queue), when you stop it, or on a signal. Everything else is waited out or worked around:

| Event | What the runner does |
|---|---|
| Usage limit ("You've hit your … limit · resets …") | Waits until the reset time, then retries the same step. No cap by default (`LIMIT_MAX_WAITS=0`). |
| Environment fault (network or API error, `claude` not runnable, disk below `LOOPSTER_MIN_FREE_MB`, or a worker reports `LOOPSTER_ENV_FAULT`) | Waits with back-off (1, 2, 4 … minutes, at most `ENV_BACKOFF_MAX`, 30 minutes). Runs the entry's `- Probe:` command after each wait and starts the step again once it passes. |
| A decision, a credential or another person is missing | The worker takes the recommended option or builds a stand-in, and writes it to the owner queue. |
| A step keeps failing | Diagnose step, then deferral (above). |
| Reboot, crash, killed runner | Resumes the step at the next start; autostart restarts it after a reboot. |

Stopping is your switch. `loopster/start.sh --stop` sets a stop flag: the current step finishes first, and no watchdog or autostart restarts the runner while the flag is set. A plain `loopster/start.sh` clears it and starts again.

**Linux / macOS (bash)**

```bash
loopster/start.sh --stop          # finish the current step, then stop
loopster/start.sh                 # clear the stop flag and start
```

**Windows (PowerShell 7)**

```powershell
.\loopster\start.ps1 -Stop
.\loopster\start.ps1
```

The runner's exit codes, the watchdog and the boot hook are in [Command line](cli.md) and [Autostart](autostart.md).

## Queue and archive

A project runs one phase at a time. A new phase is checked and then either installed (when no phase is active) or **queued** in `loopster/queue/`, and starts automatically when the current one ends. When a phase has no unchecked steps left (or only deferred ones), the runner **archives** it: its `TASKS.md`, `PROGRESS.md` and metrics move to `loopster/archive/<date>-<slug>/` and are committed, and the next queued phase starts.

**Linux / macOS (bash)**

```bash
loopster/new_program.sh --check my-phase.md      # check only; installs and queues nothing
loopster/new_program.sh csv-export my-phase.md   # install or queue it, and start the runner
ls loopster/queue/ loopster/archive/
```

**Windows (PowerShell 7)**

```powershell
.\loopster\new_program.ps1 -Check my-phase.md
.\loopster\new_program.ps1 csv-export my-phase.md
Get-ChildItem .\loopster\queue, .\loopster\archive -Name
```

How to write a phase by hand: [Writing programs](writing-programs.md). From Claude Code, the `loopster-program` skill writes and queues it for you: [Claude Code](claude-code.md).

## Older projects are adopted automatically

Since Loopster 4.10, a project gets **knowledge files** and **briefs** without anyone planning them. Knowledge files describe the project's code for every worker. A brief is a short summary of one phase's rules and files. Older projects, and phases written without them, are **adopted** when a phase starts.

What happens, and when:

- **Only at a phase start.** That is when a queued phase is promoted, or when the runner starts with no active phase. A running phase is never changed, not after an upgrade and not after a setting change.
- **Knowledge files first.** When any of `loopster/knowledge/map.md`, `facts.md` or `contracts.md` is missing, the runner first runs a generated phase called `knowledge-files`. The queued phase waits and starts right after it. It runs once per project.
- **A brief for larger phases.** A phase with no brief and at least 10 open steps gets one first step, `S000b`, that writes its brief. Smaller phases get none: there, a brief costs about as much as it saves.
- **Nothing for phases that already have them.** A phase with its own brief, or with its own "Knowledge files" topic, is left as it is.

The runner's log says what it did, with lines that start with `adopt:`. Three settings control it (group Worker, from the next phase start on):

| Setting | Default | What it does |
|---|---|---|
| `LOOPSTER_ADOPT` ("Set up older projects") | `on` | `off` turns adoption off: Loopster then behaves exactly as 4.9 did. |
| `LOOPSTER_ADOPT_BRIEF_MIN` ("Steps before a brief") | `10` | The smallest phase, in open steps, that gets a brief step; `0` means every phase. |
| `LOOPSTER_ADOPT_TIER` ("Brief writer tier") | `t5` | The tier (or rung) of the brief-writing step. |

See what the next phase start would do, or turn adoption off:

**Linux / macOS (bash)**

```bash
loopster adopt plan                                    # what the next phase start adds
python3 loopster/controls.py set LOOPSTER_ADOPT off    # turn it off for this project
python3 loopster/controls.py set LOOPSTER_ADOPT_BRIEF_MIN 0   # a brief for every phase
```

**Windows (PowerShell 7)**

```powershell
loopster adopt plan
py -3 loopster\controls.py set LOOPSTER_ADOPT off
py -3 loopster\controls.py set LOOPSTER_ADOPT_BRIEF_MIN 0
```

You can also change the three settings on the web page, under Settings › This project › Worker. `loopster doctor` shows whether adoption is on and what it would add.

## Metrics and calibration

Each step's tag also carries two estimates: `est:` (expected minutes) and `tok:` (expected tokens, for example `2.0M`). Every attempt is recorded as one line in `loopster/metrics.jsonl` (rung, minutes, tokens, turns, outcome) and archived with its phase. The status table compares actual and expected time and tokens, shows the pace (expected ÷ actual), the share of tokens and cost per rung, and a projected finish.

**Calibration** turns finished steps into averages per rung (minutes, tokens and turns), so the next phase's `est:` and `tok:` values match how your project really runs. Review and fix steps add `Defect:` lines, and the status report shows quality per rung, so you can see whether a cheaper rung is good enough.

**Linux / macOS (bash)**

```bash
python3 loopster/status.py                  # the full status table
python3 loopster/status.py --calibration    # minutes, tokens and turns per rung
```

**Windows (PowerShell 7)**

```powershell
py -3 loopster\status.py
py -3 loopster\status.py --calibration
```

## Reading and working time

A worker spends part of each step reading: opening files, searching, looking at the history. The rest is working: editing, testing, committing. Loopster splits every attempt into these two parts, so you can see where time and tokens go. A brief and the knowledge files ([Briefs, knowledge files and learned pitfalls](briefs-and-knowledge.md)) should make the reading part smaller.

How it is counted: each reply of the worker is one **turn**. A turn is **reading** when every tool it uses only reads: a file read, a search, or a shell command that changes nothing, such as `grep` or `git log`. Every other turn is **working**. The start of the attempt, before the worker first changes anything, is also shown on its own as **orientation**.

Where you see it:

- **On the web page**, the phases table has five columns in the "Reading & working" group. They are Reading (time), Working (time), Read % (the reading share, by time · by tokens), Read tokens and Work tokens. The "Reading & working" chip hides or shows them all. The step window shows the same per attempt, with the orientation and the turn counts.
- **In the terminal**, the status table shows reading and working time and tokens for done steps, per phase, per model and for the whole build.

Loopster reads these figures from the session files Claude Code keeps on your machine. It stores only the counts, never the text. Claude Code deletes old session files after a while. An attempt whose file is gone shows "n/a", and a sum that misses some attempts ends in `*`.

New attempts are counted automatically. For attempts that ran before Loopster 4.2, you can fill in the figures once, while their session files still exist:

**Linux / macOS (bash)**

```bash
python3 loopster/metrics.py rw-backfill
```

**Windows (PowerShell 7)**

```powershell
py -3 loopster\metrics.py rw-backfill
```

It prints how many attempts it filled, how many had no session file left, and how many were already known. Running it again adds nothing.

**Lean workers** are a separate way to save tokens. With `LOOPSTER_WORKER_LEAN` set to `1`, each worker starts with less: only the tool servers you list, and, if you choose, without your claude.ai connectors, memory, hooks or some plugins. A lean worker cannot use what it does not load, so it is off by default. The settings are in the Worker group of [Controls](controls.md).

## The repeat guard

Sometimes a worker goes round in circles inside one attempt. The **repeat guard** watches each attempt and notices three patterns:

1. **The same failure.** The same command fails with the same error 3 times, with no file change in between.
2. **Back and forth.** The same file is edited back and forth 3 times.
3. **Many errors in a row.** 6 tool calls fail one after the other. Failed reads do not count.

When one fires, the worker gets one short note: stop, read the last error again, and try another way. If the pattern fires again, the attempt counts as **looping**.

What happens next:

- The runner's log gets a line starting with `repeat guard:`. The step shows the problem "Looping" in the status view, in `loopster problems` and on the web page, and the "Step repeating" alert fires.
- By default the worker goes on until it finishes or hands off. With `LOOPSTER_GUARD_STOP` set to `on`, it is told to hand off at once. Its session ends 8 tool calls later, and the runner retries the step one rung stronger instead of waiting for the safety cap.
- The next attempt of the step is told that the last one was repeating, so it takes a different approach.

The guard follows fixed rules and uses no AI. It stores only counts and short codes, never commands or their output. Its settings, in the Worker group, apply from the next attempt on:

| Setting | Default | What it does |
|---|---|---|
| `LOOPSTER_GUARD` | `1` | `0` turns the repeat guard off. |
| `LOOPSTER_GUARD_REPEATS` | `3` | How many times the same thing must happen before the guard speaks (2 to 20). |
| `LOOPSTER_GUARD_NUDGES` | `1` | How many notes the worker gets before the attempt counts as looping (0 to 5). |
| `LOOPSTER_GUARD_STOP` | `off` | `on` ends a looping attempt early. |

The repeat guard is not the same as the usage guards `LOOPSTER_GUARD_WEEKLY` and `LOOPSTER_GUARD_5H`. Those stop new steps from starting while your plan's usage is high ([Controls](controls.md)). Mistakes that repeat across attempts are a different feature: [learned pitfalls](briefs-and-knowledge.md#learned-pitfalls).

## One Loopster per project

Every project has its own Loopster: its own `loopster/` folder, rules, tasks, progress, queue, archive, lock and runner. Projects never share state, and a phase changes only its own repository. Work that spans two repositories is two phases, one in each project's Loopster. Only one runner can run in a project at a time (a second one exits with code 5).

The machine install (`<kit home>`) holds only the generic kit. A project gets a newer kit only when you install it into that project, never while its runner is running (see [Update](install.md#update)). The web dashboard shows every project on the machine on one page.

**Linux / macOS (bash)**

```bash
~/.claude/loopster/install.sh <repo>     # give another project its own loop
```

**Windows (PowerShell 7)**

```powershell
pwsh -NoProfile -ExecutionPolicy Bypass -File "$HOME\.claude\loopster\install.ps1" <repo>
```

## Sandbox

By default (`LOOPSTER_SANDBOX=off`) workers run with `--dangerously-skip-permissions`: they can do anything your user account can do. A **sandbox** confines them:

| Mode | What it confines |
|---|---|
| `off` (default) | Nothing. |
| `repo` | Claude Code's sandbox: shell commands write only to the repository and temp folders; network only to the allowlist (`LOOPSTER_SANDBOX_NET`). |
| `strict` | As `repo`, and reads are limited to the working folders, `LOOPSTER_SANDBOX_READ` and system paths. |
| `process` | The whole worker process under Anthropic's sandbox runtime (`srt`). |
| `container` (experimental) | The whole worker in a Docker or Podman container. |

Loopster's own scripts stay read-only to the worker in every mode. If the sandbox cannot run, Loopster waits as for an environment fault; it never runs a worker unconfined instead. `repo`, `strict` and `process` work on Linux, macOS and WSL2; on native Windows only `container` works, because Claude Code's sandbox does not run there.

**Linux / macOS (bash)**

```bash
python3 loopster/controls.py set LOOPSTER_SANDBOX repo
```

**Windows (PowerShell 7)**

```powershell
py -3 loopster\controls.py set LOOPSTER_SANDBOX container    # native Windows: container only
```

Set-up, allowlists and limits per OS: [Sandbox](sandbox.md) and [Security](security.md).

## Verification

A worker ticks its own box. With **runner verification** on, the runner checks that claim after the worker exits: `LOOPSTER_VERIFY=commands` re-runs the step's `Verify:` commands itself; `full` also has a cheap verifier session judge the prose checks. A step that was marked done but fails the check is reopened and retried like a failed attempt. The default `off` trusts the worker, as before.

**Linux / macOS (bash)**

```bash
python3 loopster/controls.py set LOOPSTER_VERIFY commands
```

**Windows (PowerShell 7)**

```powershell
py -3 loopster\controls.py set LOOPSTER_VERIFY commands
```

Details: [Verification](verification.md).

## Plan checker and undo

- **Plan checker.** Every new phase is checked before it is installed or queued: step format, ids, rungs on the ladder, a `Verify:` clause in every step. Errors block it; warnings are shown. `LOOPSTER_PLAN_REVIEW=on` adds a plan review step that has a strong model review the plan first (default `off`). See [Plan checker](plan-checker.md).
- **Undo.** Reverts a done step's commits and puts the step back in the list, so the runner does it again. See [Undo](undo.md).

**Linux / macOS (bash)**

```bash
loopster/new_program.sh --check my-phase.md
loopster/start.sh --undo S004
```

**Windows (PowerShell 7)**

```powershell
.\loopster\new_program.ps1 -Check my-phase.md
.\loopster\start.ps1 -Undo S004
```

## If something goes wrong

Most problems sort themselves out: Loopster retries, waits or sets a step aside, as this page explains. When you want to know why something waits, run `loopster/start.sh --status` (`.\loopster\start.ps1 -Status`) or `loopster problems`. Each problem comes with the command that clears it. Answers by symptom: [Troubleshooting](troubleshooting.md).

Next: [Use it from Claude Code](claude-code.md) · [Command line](cli.md) · [Writing programs](writing-programs.md) · [Glossary](glossary.md)
