# Using Loopster from Claude Code

This page explains how to use Loopster by talking to Claude Code: what to ask for, what happens when you do, and how to follow, watch and change a running phase from the chat.

**Before you start**

- Loopster is installed on the machine ([Install](install.md)). Setup put Loopster's two skills (`loopster-program` and `loopster-status`) into Claude Code's skills folder and a short block of standing instructions into your `CLAUDE.md`. Those instructions are what make Claude Code send long work to Loopster without you asking.
- Your project is a git repository. Loopster records its progress as commits.
- The terms [project, phase, topic and step](concepts.md) are used as on the rest of the site; the [glossary](glossary.md) lists them.

## What to ask

Ask for the work in plain words, as you would for any task. You do not need to mention Loopster.

> Add CSV export to the reports page, with tests and docs.

Claude Code decides where the work runs, by size:

- **About 15 minutes or less** (a question, an explanation, a review you read in the chat, one small fix): Claude Code does it in the chat, as usual.
- **More than about 15 minutes, or anything that needs a plan** (a feature, a refactor, a migration, a sweep over many files, an approved plan): Claude Code turns it into a [phase](glossary.md) for Loopster and starts the runner. The chat does not implement it.

You can say it outright too: "run this through Loopster", or "do this inline, no Loopster".

Loopster never asks you anything once a phase runs. Each step is a fresh `claude -p` session with nobody watching. A worker that needs a decision takes the safest reversible option, writes it down and adds a line to the [owner queue](concepts.md#diagnose-steps-deferral-and-the-owner-queue) so you can confirm or change it later.

## What the `loopster-program` skill does

When the work goes to Loopster, Claude Code follows the `loopster-program` skill:

1. **Repository check.** If the folder is not a git repository, it asks which folder to use or whether to `git init` this one. If you have uncommitted changes, it asks whether to commit them first; workers never touch changes they did not make.
2. **Install Loopster** into the repository if `loopster/` is missing (`install.sh` / `install.ps1`, committed as one commit).
3. **The decisions round.** It finds the choices that are really yours (product behaviour, scope, anything destructive or outward-facing, credentials) and asks them all at once, in one round of questions, with the recommended option first. It decides everything else itself and writes those decisions into the phase. It does not ask you to approve the step list.
4. **Write the steps.** Each step is sized for about 15 minutes, names its starting files and ends with a `Verify:` clause (the commands that prove it is done). Each step carries a tag such as `{rung:sonnet-high est:9m tok:1.1M}`: the [rung](glossary.md) is the cheapest model and effort that does that step reliably, and `est` / `tok` are the expected minutes and tokens. Big or vague work starts with planning steps that write a plan file and expand it into more steps. The phase ends with a review, a check of the real application and a record step. [Writing programs](writing-programs.md) explains the format.
5. **Hand it to Loopster** with `loopster/new_program.sh` (`loopster\new_program.ps1` on Windows). The steps file is checked by the [plan checker](plan-checker.md). If no phase is running, it becomes the active phase and the runner starts; if one is running, the new phase waits in the queue and starts when the earlier ones finish.
6. **Tell you** in a few lines: the phase name, the number of steps, whether it runs or waits in the queue, and how to follow it.

You can close the chat at this point. The runner keeps going in the background (a `tmux` session on Linux and macOS, a hidden process on Windows), one step after the other, until the queue is empty.

## Status views

There are two views. The **short view** lists the steps finished, the running step and the steps still to come, and nothing else. The **detailed view** is the full table with times, tokens and pace. You can get either one once, or after every finished step (watch mode, below).

Ask in any Claude Code session opened in the project. Nothing is reported unless you ask; a status view shows only in the session where you asked for it.

| Say | You get |
|---|---|
| `steps status` | The short view: steps finished, the running step, the remaining steps |
| `loopster status` | The full table: steps done and %, progress by expected time, actual against expected time and tokens, pace, tokens and cost-equivalent per model and effort, the current step, the remaining steps with a projected finish, and a `Next:` line |
| `loopster dashboard` | The command that opens the live terminal dashboard in your own terminal |
| `loopster web` | Starts the web dashboard and replies with its address (with the write token) and the SSH tunnel command for remote access |
| `loopster web --read-only`, `loopster web token`, `loopster web status`, `loopster web stop` | The web dashboard without write controls, the token address again, whether it runs, stop it |

The same views work without Claude Code; see [Command line](cli.md#status-and-dashboards).

**Linux / macOS (bash)**

```bash
loopster/start.sh --steps      # what "steps status" shows
loopster/start.sh --table      # what "loopster status" shows
```

**Windows (PowerShell 7)**

```powershell
.\loopster\start.ps1 -Steps
.\loopster\start.ps1 -Table
```

## Watch mode

Say **`watch Loopster`** (or `/loopster-status watch`) to get the full table after every finished step, in this session. Say **`steps watch`** for the short view instead. Besides the tables, watch mode posts one line for each event that matters: a retry on a stronger rung, a usage-limit wait, an environment fault, a stuck or deferred step, the start or end of a phase, a stop.

- One watch per project per session. Asking for the other view replaces it.
- It ends by itself when the runner stops with nothing queued (the last report says why and ends with `No further updates`), or when you say **`steps stop`**, **`stop Loopster updates`** or `/loopster-status stop`.
- A watch lives only as long as its Claude Code session. A new session never starts one by itself.

## Ask about a step

Ask about any step by its id. Claude Code answers from Loopster's own records: the step's progress entry, its session records, the files its commits changed and its report. It does not guess and does not ask another AI. Passwords, keys and tokens are masked.

| Say | You get |
|---|---|
| "what did `S027` do" | What the step changed, its check results, the decisions it took for you, each try (model, minutes, tokens) and the files it changed |
| "what is `S028` doing", "show me `S028`'s work" | The running step's latest events (what it read, ran and wrote), how long the current try has run, and its earlier tries |
| "how did `S011` go", "why was `S003` late", "why did `S005` retry" | The step's report: early, on time or late, the reasons, each try and where the time went |

Claude Code runs `status.py --step <id>` and `status.py --report <id>` for this ([Command line](cli.md#what-a-step-did-or-is-doing)). For a running step it prints the latest events once and stops; it never waits on a live feed. To follow a step live, run `status.py --step <id> --follow` in your own terminal, or open the step in the [web dashboard](web-dashboard.md#the-work-tab).

**Example**

> **You:** what is `S028` doing
>
> **Claude Code:** `S028` (the export button, Sonnet · high) is on its first try, running 6 minutes of an expected 9. In the last minute it ran the unit tests (2 failed in `export.test.ts`), opened `ReportToolbar.tsx` and changed the button's click handler. It has used 0.8M of its expected 1.1M tokens.

## Stage gate questions

Most phases ask all their questions before they start. A phase can also leave some questions until a later stage, when the answers are easier to give. Loopster then stops at a stage gate and waits for your answers. Which way a phase asks is your choice, set once with `LOOPSTER_QUESTIONS`:

- **`upfront`** (the default): Claude Code asks every question in the chat before it hands the phase to Loopster. Nothing is asked later.
- **`gates`**: Claude Code asks only the questions the first stage needs. The rest wait in gate steps, and Loopster asks them when it reaches that stage.

When a gate opens, you get a notification (if you set one up) and the web dashboard shows the questions. What Loopster does until you answer is the gate strategy. By default it waits a while, then takes the recommended answers. It can also wait for you, or carry on with the steps the answers do not affect. [Writing programs](writing-programs.md#stage-gates) explains the settings.

Say **`loopster questions`** (or `/loopster-status questions`) in a Claude Code session opened in the project. Claude Code asks each open gate's questions, with the recommended answer first, and sends your answers to Loopster. Each answer becomes a note under the steps it affects, and those steps follow it. You can also answer gates that are still to come; Loopster keeps those answers until it gets there.

**Example: questions up front**

> **You:** Add a monthly invoice e-mail, with tests.
>
> **Claude Code:** Three questions before I hand this to Loopster: (1) Send on the 1st or on the customer's sign-up day? *The 1st (recommended)* / Sign-up day. (2) Attach a PDF? *Yes (recommended)* / No, a link only. (3) Which mail service? *The one the app already uses (recommended)* / Another one.
>
> **You:** The 1st, yes, the one we have.
>
> **Claude Code:** Phase `invoice-mail` handed to Loopster: 11 steps. The runner is going.

**Example: questions at a stage gate**

> **You:** loopster questions
>
> **Claude Code:** One gate is open: `S006`, before the e-mail design stage. Loopster takes the recommended answers in 3 hours and 40 minutes if you do not answer. (1) Plain text or designed e-mail? *Designed, with the logo (recommended)* / Plain text. (2) Who gets a copy? *Nobody (recommended)* / The accounts team.
>
> **You:** Designed, and copy the accounts team.
>
> **Claude Code:** Answers sent (`controls.py gate answer S006 Q1=1 Q2=2`); the runner applies them before the next step. Steps `S007`–`S009` will follow them.

Without Claude Code, answer from the terminal ([Command line](cli.md#answer-stage-gate-questions)) or in the web dashboard's Questions panel.

## Terminal dashboard

Say **`loopster dashboard`** and Claude Code replies with the command to run in your own terminal. It is a full-screen view that redraws every second: the phase, the running step and its clock, expected times and completion. Inside Claude Code it is only shown as a single frame, and only if you ask. Keys and the meaning of each line: [Terminal dashboard](terminal-dashboard.md).

**Linux / macOS (bash)**

```bash
python3 <repo>/loopster/dashboard.py
```

**Windows (PowerShell 7)**

```powershell
python <repo>\loopster\dashboard.py
```

## Web dashboard

Say **`loopster web`**. Claude Code starts the server (if it is not already running) and gives you its address with the write token. The page shows every project on the machine: progress, charts, the step tree, step details, the timeline, the activity feed and a Controls drawer. It listens on `127.0.0.1` only; from another machine you reach it through an SSH tunnel, and Claude Code gives you the tunnel command. Viewing needs no token; every change does. Everything about the page: [Web dashboard](web-dashboard.md).

## Controls by chat

Ask for a change in words; Claude Code runs the matching `loopster/controls.py` command in this project and tells you what changed and when it takes effect. Settings apply from the next attempt, without a restart.

| Say | Claude Code runs |
|---|---|
| "show the loopster controls" | `controls.py show` (every setting, its value and where it comes from) |
| "pause Loopster for two hours" | `controls.py pause --hours 2` (no new step starts; the running step finishes) |
| "resume Loopster" | `controls.py release`, or `loopster/start.sh` when the runner was stopped |
| "stop after the current step" | `loopster/start.sh --stop` |
| "stop when this phase is done" | `controls.py stop-after-program` |
| "turn on runner verification" | `controls.py set LOOPSTER_VERIFY commands` ([Verification](verification.md)) |
| "undo step `S004`" | `controls.py undo-plan --step S004` first (a dry run you can read), then `loopster/start.sh --undo S004` ([Undo](undo.md)) |
| "defer `S012`", "put `S012` back" | `controls.py request defer --step S012`, `request undefer --step S012` |
| "undo that setting change" | `controls.py undo` |

Claude Code changes only the Loopster of the project you are in, and changes machine-wide limits (`controls.py policy`) only when you ask for a machine-wide limit. Every key and request: [Controls](controls.md).

## Example conversations

**1. A feature goes to Loopster**

> **You:** Add CSV export to the reports page, with tests and docs.
>
> **Claude Code:** Two questions before I hand this to Loopster: (1) Export the filtered rows or all rows? *Filtered rows (recommended)* / All rows. (2) Column names: as on screen or the database names? *As on screen (recommended)* / Database names.
>
> **You:** Filtered rows, as on screen.
>
> **Claude Code:** Phase `csv-export` handed to Loopster: 9 steps in 3 topics (export endpoint, UI button, docs), ending with a review and a check in the running app. The runner is going; the first step is `S001` — the export endpoint with its test. Ask `steps status` or `loopster status` any time.

**2. Checking on it the next morning**

> **You:** loopster status
>
> **Claude Code:** *(the full table)* 7 of 9 steps done, 2% faster than expected; `S008` (review) is running for 6 minutes; projected finish in about 25 minutes. The owner queue has one line: `S004` chose a semicolon as the default separator for locales with a decimal comma (confirm or change).
>
> **You:** Use a comma everywhere. Add that as a note for the record step.
>
> **Claude Code:** Added a note under `S009` (`controls.py request note --step S009`); the worker that runs `S009` reads it.

**3. A small fix stays in the chat**

> **You:** The export button's tooltip says "Exprot". Fix it.
>
> **Claude Code:** *(fixes the typo in the chat and commits it; no phase, because it takes a minute)*

## If something goes wrong

- **Claude Code does long work in the chat instead of handing it to Loopster.** The standing instructions are missing from `CLAUDE.md`. Check with `grep -c 'loopster:begin' ~/.claude/CLAUDE.md` (it should print 1); if not, run setup again ([Install](install.md#check-the-install)). You can also say "run this through Loopster".
- **"loopster status" shows no phase.** Nothing was handed over in this project, or the phase finished and was archived. `loopster/start.sh --status` (`.\loopster\start.ps1 -Status`) says which.
- **The status shows a phase, but no step moves.** The runner is not running, paused or waiting. `loopster/start.sh --status` names the reason; `loopster/start.sh` starts the runner again.
- **A step keeps failing.** Ask "how did `S005` go" for its report, then see [Troubleshooting](troubleshooting.md#a-step-is-stuck-or-keeps-failing).

Next: [Command line](cli.md) · [Concepts](concepts.md) · [Web dashboard](web-dashboard.md) · [Writing programs](writing-programs.md)
