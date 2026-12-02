# Using Loopster from Claude Code

This page explains how to use Loopster by talking to Claude Code: what to ask for, what happens when you do, and how to follow, watch and change a running loop from the chat.

**Before you start**

- Loopster is installed on the machine ([Install](install.md)). Setup put Loopster's two skills (`loop-program` and `loop-status`) into Claude Code's skills folder and a short block of standing instructions into your `CLAUDE.md`. Those instructions are what make Claude Code send long work to the loop without you asking.
- Your project is a git repository. The loop records its progress as commits.
- The terms [project, phase, topic and step](concepts.md) are used as on the rest of the site; the [glossary](glossary.md) lists them.

## What to ask

Ask for the work in plain words, as you would for any task. You do not need to mention the loop.

> Add CSV export to the reports page, with tests and docs.

Claude Code decides where the work runs, by size:

- **About 15 minutes or less** (a question, an explanation, a review you read in the chat, one small fix): Claude Code does it in the chat, as usual.
- **More than about 15 minutes, or anything that needs a plan** (a feature, a refactor, a migration, a sweep over many files, an approved plan): Claude Code turns it into a [phase](glossary.md) for the loop and starts the loop. The chat does not implement it.

You can say it outright too: "run this through the loop", or "do this inline, no loop".

The loop never asks you anything once a phase runs. Each step is a fresh `claude -p` session with nobody watching. A worker that needs a decision takes the safest reversible option, writes it down and adds a line to the [owner queue](concepts.md#diagnose-steps-deferral-and-the-owner-queue) so you can confirm or change it later.

## What the `loop-program` skill does

When the work goes to the loop, Claude Code follows the `loop-program` skill:

1. **Repository check.** If the folder is not a git repository, it asks which folder to use or whether to `git init` this one. If you have uncommitted changes, it asks whether to commit them first; workers never touch changes they did not make.
2. **Install the loop** into the repository if `loop/` is missing (`install.sh` / `install.ps1`, committed as one commit).
3. **The decisions round.** It finds the choices that are really yours (product behaviour, scope, anything destructive or outward-facing, credentials) and asks them all at once, in one round of questions, with the recommended option first. It decides everything else itself and writes those decisions into the phase. It does not ask you to approve the step list.
4. **Write the steps.** Each step is sized for about 15 minutes, names its starting files and ends with a `Verify:` clause (the commands that prove it is done). Each step carries a tag such as `{rung:sonnet-high est:9m tok:1.1M}`: the [rung](glossary.md) is the cheapest model and effort that does that step reliably, and `est` / `tok` are the expected minutes and tokens. Big or vague work starts with planning steps that write a plan file and expand it into more steps. The phase ends with a review, a check of the real application and a record step. [Writing programs](writing-programs.md) explains the format.
5. **Hand it to the loop** with `loop/new_program.sh` (`loop\new_program.ps1` on Windows). The steps file is checked by the [plan checker](plan-checker.md). If no phase is running, it becomes the active phase and the runner starts; if one is running, the new phase waits in the queue and starts when the earlier ones finish.
6. **Tell you** in a few lines: the phase name, the number of steps, whether it runs or waits in the queue, and how to follow it.

You can close the chat at this point. The runner keeps going in the background (a `tmux` session on Linux and macOS, a hidden process on Windows), one step after the other, until the queue is empty.

## Status views

Ask in any Claude Code session opened in the project. Nothing is reported unless you ask; a status view shows only in the session where you asked for it.

| Say | You get |
|---|---|
| `steps status` | The short view: steps finished, the running step, the remaining steps |
| `loop status` | The full table: steps done and %, progress by expected time, actual against expected time and tokens, pace, tokens and cost-equivalent per model and effort, the current step, the remaining steps with a projected finish, and a `Next:` line |
| `loop dashboard` | The command that opens the live terminal dashboard in your own terminal |
| `loop web` | Starts the web dashboard and replies with its address (with the write token) and the SSH tunnel command for remote access |
| `loop web --read-only`, `loop web token`, `loop web status`, `loop web stop` | The web dashboard without write controls, the token address again, whether it runs, stop it |

The same views work without Claude Code; see [Command line](cli.md#status-and-dashboards).

**Linux / macOS (bash)**

```bash
loop/start.sh --steps      # what "steps status" shows
loop/start.sh --table      # what "loop status" shows
```

**Windows (PowerShell 7)**

```powershell
.\loop\start.ps1 -Steps
.\loop\start.ps1 -Table
```

## Watch mode

Say **`watch the loop`** (or `/loop-status watch`) to get the full table after every finished step, in this session. Say **`steps watch`** for the short view instead. Besides the tables, watch mode posts one line for each event that matters: a retry on a stronger rung, a usage-limit wait, an environment fault, a stuck or deferred step, the start or end of a phase, a stop.

- One watch per project per session. Asking for the other view replaces it.
- It ends by itself when the runner stops with nothing queued (the last report says why and ends with `No further updates`), or when you say **`steps stop`** or **`stop loop updates`**.
- A watch lives only as long as its Claude Code session. A new session never starts one by itself.

## Terminal dashboard

Say **`loop dashboard`** and Claude Code replies with the command to run in your own terminal. It is a full-screen view that redraws every second: the phase, the running step and its clock, expected times and completion. Inside Claude Code it is only shown as a single frame, and only if you ask. Keys and the meaning of each line: [Terminal dashboard](terminal-dashboard.md).

**Linux / macOS (bash)**

```bash
python3 <repo>/loop/dashboard.py
```

**Windows (PowerShell 7)**

```powershell
python <repo>\loop\dashboard.py
```

## Web dashboard

Say **`loop web`**. Claude Code starts the server (if it is not already running) and gives you its address with the write token. The page shows every loop on the machine: progress, charts, the step tree, step details, the timeline, the activity feed and a Controls drawer. It listens on `127.0.0.1` only; from another machine you reach it through an SSH tunnel, and Claude Code gives you the tunnel command. Viewing needs no token; every change does. Everything about the page: [Web dashboard](web-dashboard.md).

## Controls by chat

Ask for a change in words; Claude Code runs the matching `loop/controls.py` command in this project and tells you what changed and when it takes effect. Settings apply from the next attempt, without a restart.

| Say | Claude Code runs |
|---|---|
| "show the loop controls" | `controls.py show` (every setting, its value and where it comes from) |
| "pause the loop for two hours" | `controls.py pause --hours 2` (no new step starts; the running step finishes) |
| "resume the loop" | `controls.py release`, or `loop/start.sh` when the runner was stopped |
| "stop after the current step" | `loop/start.sh --stop` |
| "stop when this phase is done" | `controls.py stop-after-program` |
| "turn on runner verification" | `controls.py set LOOP_VERIFY commands` ([Verification](verification.md)) |
| "undo step S004" | `controls.py undo-plan --step S004` first (a dry run you can read), then `loop/start.sh --undo S004` ([Undo](undo.md)) |
| "defer S012", "put S012 back" | `controls.py request defer --step S012`, `request undefer --step S012` |
| "undo that setting change" | `controls.py undo` |

Claude Code changes only the loop of the project you are in, and changes machine-wide limits (`controls.py policy`) only when you ask for a machine-wide limit. Every key and request: [Controls](controls.md).

## Example conversations

**1. A feature goes to the loop**

> **You:** Add CSV export to the reports page, with tests and docs.
>
> **Claude Code:** Two questions before I hand this to the loop: (1) Export the filtered rows or all rows? *Filtered rows (recommended)* / All rows. (2) Column names: as on screen or the database names? *As on screen (recommended)* / Database names.
>
> **You:** Filtered rows, as on screen.
>
> **Claude Code:** Phase `csv-export` handed to the loop: 9 steps in 3 topics (export endpoint, UI button, docs), ending with a review and a check in the running app. The runner is going; the first step is S001 — the export endpoint with its test. Ask `steps status` or `loop status` any time.

**2. Checking on it the next morning**

> **You:** loop status
>
> **Claude Code:** *(the full table)* 7 of 9 steps done, 2% faster than expected; S008 (review) is running for 6 minutes; projected finish in about 25 minutes. The owner queue has one line: S004 chose a semicolon as the default separator for locales with a decimal comma (confirm or change).
>
> **You:** Use a comma everywhere. Add that as a note for the record step.
>
> **Claude Code:** Added a note under S009 (`controls.py request note --step S009`); the worker that runs S009 reads it.

**3. A small fix stays in the chat**

> **You:** The export button's tooltip says "Exprot". Fix it.
>
> **Claude Code:** *(fixes the typo in the chat and commits it; no phase, because it takes a minute)*

Next: [Command line](cli.md) · [Concepts](concepts.md) · [Web dashboard](web-dashboard.md) · [Writing programs](writing-programs.md)
