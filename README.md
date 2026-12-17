# Loopster

[![CI](https://github.com/halkhalfawi-cpu/loopster/actions/workflows/ci.yml/badge.svg)](https://github.com/halkhalfawi-cpu/loopster/actions/workflows/ci.yml)
[![License: All Rights Reserved](https://shields.io)](LICENSE)

**Plan, run and watch long coding work, one small checked step at a time, on Claude Code or other coding agents.**

Loopster turns a big piece of software work into a plan of small steps and runs them for hours without anyone watching. Each step gets a fresh session of a coding agent, which does the step, checks it, commits it and exits. When something goes wrong, Loopster retries on a stronger model, waits out usage limits and keeps the other work going.

Created by Hisham Al-Khalfawi.

What it covers:

- **Planning.** Ask Claude Code for the work, and the [loopster-program skill](docs/claude-code.md) asks your decisions once, then writes the steps with an expected time and size each. Or [write the plan yourself](docs/writing-programs.md), start from a [template](docs/templates.md) or use the [Program editor](docs/program-editor.md) in the browser. A [plan checker](docs/plan-checker.md) catches mistakes before a plan runs.
- **Running.** A runner starts [one fresh session per step](docs/concepts.md#one-fresh-session-per-step) and retries a failed step [one level stronger](docs/concepts.md#escalation-and-retries). It resumes after a reboot, runs [independent steps in parallel](docs/parallel.md), as many as the computer has room for, and [sets a blocked step aside](docs/dependencies.md) while the others go on. It never stops to ask you anything.
- **Agents and tiers.** Steps run on [Claude Code, OpenAI Codex CLI, Gemini CLI, Qwen Code, any OpenAI-compatible provider or a local model](docs/agents.md). A plan names a tier (how hard a step is), and each project decides which agent and model does each tier. Another agent can take over when one hits its usage limit. [Costs](docs/costs.md) shows what each step would cost.
- **Knowledge and briefs.** [Knowledge files and briefs](docs/briefs-and-knowledge.md) describe the project and the plan, so each fresh session starts faster. Loopster writes them by itself for older projects, and remembers mistakes that happened more than once.
- **Safety and verification.** Workers can run [in a sandbox](docs/sandbox.md) that keeps them inside the project. The runner can [check each step's proof itself](docs/verification.md), and you can [undo a step](docs/undo.md). [Tokens](docs/tokens.md) let other people do only what you allow.
- **Dashboards and hub.** A [web dashboard](docs/web-dashboard.md) and a [terminal dashboard](docs/terminal-dashboard.md) show progress, time, tokens and which AI did each step. [Controls](docs/controls.md), [notifications](docs/notifications.md), [scheduled controls](docs/scheduled-controls.md) and [chat](docs/chat.md) let you steer from anywhere, and [the hub](docs/hub.md) shows the projects of your other computers.
- **Platforms.** Linux, macOS, native Windows (PowerShell 7) and WSL2: the same Loopster on each, with bash or PowerShell scripts. Each project has its own Loopster; projects never share state.

## Why

One long Claude Code session is a poor fit for work that takes hours. The context fills up, earlier decisions fade, a usage limit or a reboot stops the work, and somebody has to sit there to answer questions and type "continue".

Loopster splits the work into a **phase** of **steps** of about 15 minutes each. A runner starts one fresh worker session per step. The worker reads the plan and the progress notes, does exactly one step, checks it, commits it and exits. Everything the next session needs is in git. The runner never stops to ask you anything: it retries a failed step on a stronger model, waits out usage limits and broken environments, resumes after a reboot, and parks a step that stays stuck in a list for you (the **owner queue**) while the rest of the work goes on.

## Screenshots

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/web-overview-dark.png">
  <img alt="Web dashboard overview: status cards for a demo project, view chips and the live progress graph" src="docs/images/web-overview-light.png">
</picture>

The [web dashboard](docs/web-dashboard.md) in light and dark: every project, its progress and what runs now.

| | |
|---|---|
| [![Step details of a step that was retried on a stronger model: attempts, progress entries and commits](docs/images/web-step-details.png)](docs/web-dashboard.md#step-details) | [![The chart grid: steps done, time and tokens per model and effort](docs/images/web-charts.png)](docs/web-dashboard.md#charts) |
| [Step details](docs/web-dashboard.md#step-details): each attempt of a step, what it wrote and what it committed. | [Charts](docs/web-dashboard.md#charts): time, tokens and cost by model and effort. |
| [![Terminal dashboard output, demo data](docs/images/term-dashboard.png)](docs/terminal-dashboard.md) | [![Status table printed by status.py: steps done, pace, tokens and the next steps](docs/images/term-status.png)](docs/claude-code.md#status-views) |
| [Terminal dashboard](docs/terminal-dashboard.md): the same view in a terminal, redrawn every second. | [Status table](docs/claude-code.md#status-views): what Claude Code posts when you ask for Loopster's status. |
| [![loopster doctor in a terminal: one line per check, each marked ok](docs/images/cli-doctor.png)](docs/install.md#check-the-install) | [![The adoption notice: an older project gets its knowledge files at the next phase start](docs/images/cli-adopt-notice.png)](docs/concepts.md#older-projects-are-adopted-automatically) |
| [`loopster doctor`](docs/install.md#check-the-install): checks the machine, Claude Code and the project in one command. | [Older projects adopted](docs/concepts.md#older-projects-are-adopted-automatically): knowledge files and a brief are added when a phase starts. |

More screenshots: every page of the [documentation](docs/README.md) shows its own, and all images are in [`docs/images`](docs/images/). All screenshots show the built-in demo (fictional projects `acme-shop` and `acme-api`). Terminal images are real output, rendered.

## Features

The base:

- **[One fresh session per step](docs/concepts.md#one-fresh-session-per-step).** Small steps of about 15 minutes, each in a new `claude -p` session, so the context stays small and nothing depends on a session's memory.
- **[Model ladder](docs/concepts.md).** Each step is tagged with a **rung** (`model-effort`, for example `sonnet-high`) and expected time and tokens. A retry runs one rung stronger.
- **[Never stops for you](docs/concepts.md).** Usage limits, environment faults and interrupted steps are waited out or resumed; a step that keeps failing gets a diagnose step, then is deferred to the owner queue.
- **[One Loopster per project](docs/concepts.md#project-phase-topic-step).** Each repository has its own `loopster/` folder, queue, archive and runner. Projects never share state.
- **Status and dashboards** ([web](docs/web-dashboard.md), [terminal](docs/terminal-dashboard.md)). A status table, a short steps view, a terminal dashboard, and a web dashboard of every project on the machine with charts, a timeline and an activity feed.
- **[Controls](docs/controls.md).** Pause, resume, stop, change time limits, budgets and the ladder, append steps or queue phases, from the web or the command line. Changes apply from the next step.
- **[Native Windows](docs/install.md#windows).** PowerShell 7 scripts beside the bash ones: the same Loopster runs on Linux, macOS and Windows.

New in 4.0. Each is a setting whose default keeps the earlier behaviour, so nothing changes until you turn it on:

- **[Sandboxed workers](docs/sandbox.md)** (`LOOPSTER_SANDBOX`, default `off`): workers confined to the repository with an optional network allowlist, through Claude Code's sandbox (`repo`, `strict`, `process`) or a container (`container`, experimental). If the sandbox cannot run, Loopster waits; it never runs a worker unconfined instead.
- **[Runner verification](docs/verification.md)** (`LOOPSTER_VERIFY`, default `off`): after a worker marks a step done, the runner runs the step's `Verify:` commands itself (`commands`), or also checks the prose checks with a cheap verifier session (`full`), and reopens a step that was marked done falsely.
- **[Plan checker](docs/plan-checker.md)**: every new phase is checked before it is queued (errors block it, warnings are shown). An optional plan review step (`LOOPSTER_PLAN_REVIEW`, default `off`) has a strong model review the plan first.
- **[Undo step](docs/undo.md)**: revert a done step's commits and put the step back in the queue (`loopster/start.sh --undo S004`, or from the web).

Added in 4.1–4.10:

- **[Other AI agents](docs/agents.md)**: Codex CLI, Gemini CLI, Qwen Code or a local model can run steps by tier, and take over when your Claude plan hits a usage limit. [Costs and prices](docs/costs.md) shows what each step would cost at public prices.
- **[Parallel steps](docs/parallel.md)**: independent steps run at the same time, each in its own git worktree. Before each one, Loopster checks memory, processors and disk and starts as many as fit.
- **[Heavy jobs](docs/heavy-jobs.md)**: big test runs and builds wait until the computer has room, so they do not push each other out of memory.
- **[Step order and blocked steps](docs/dependencies.md)**: steps name what they depend on (`after:`); a step with a problem of its own is set aside while the others go on, with a problems list and a dependency map.
- **[Briefs and knowledge files](docs/briefs-and-knowledge.md)**: short notes about the phase and the project so each fresh session starts faster, written by Loopster itself for older projects, plus learned pitfalls.
- **[The Overview](docs/overview.md)**: every project, server, account, model and person on one page, and a badge on each step for the AI that did it.
- **[Notifications](docs/notifications.md)**: ntfy, Telegram, e-mail, desktop or webhook messages for every event.
- **[The hub](docs/hub.md)**: see and control the projects of your other computers over SSH.
- **[Accounts and sessions](docs/sessions.md)**: several Claude accounts, plan usage, and every Claude Code session they run.
- **[Scheduled controls](docs/scheduled-controls.md)** and **[Chat](docs/chat.md)**: pause or start later, or after another project; send a message to a running step or session.
- **[Tokens and permissions](docs/tokens.md)**: give other people a token that can do only what you allow.
- **[Templates](docs/templates.md)**, the **[Program editor](docs/program-editor.md)** and the **[`loopster` command](docs/loopster-cli.md)**: start a phase from a ready-made one, write it in the browser, or do everything from one command.

## Quick start

Try the demo first: it shows the dashboards with fictional projects and a stand-in runner, and does not call Claude. Then use it on a real project.

### Linux and macOS

```bash
git clone https://github.com/halkhalfawi-cpu/loopster.git
cd loopster
./setup.sh                                  # installs into ~/.claude/loopster/, runs the self-test
~/.claude/loopster/bin/loopster demo        # open the address it prints; Ctrl+C ends the demo
```

On macOS, install the GNU tools first (system bash is 3.2): `brew install bash coreutils flock tmux util-linux`. [Install](docs/install.md#macos) gives the exact `PATH` lines.

### Windows (PowerShell 7)

```powershell
git clone https://github.com/halkhalfawi-cpu/loopster.git
cd loopster
pwsh -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1      # installs into $HOME\.claude\loopster\
& "$HOME\.claude\loopster\bin\loopster.ps1" demo                 # open the address it prints; Ctrl+C ends the demo
```

[Install](docs/install.md#windows) has the `winget` lines for PowerShell 7, Git, Python and Claude Code.

### WSL2

Inside a WSL2 distribution, follow the Linux steps. Keep the repositories in the Linux file system (`~/…`, not `/mnt/c/…`), and do not run a Windows runner and a WSL runner on the same checkout. The web dashboard opens from the Windows browser at the `127.0.0.1` address it prints.

Setup writes three things: Loopster's install directory (`~/.claude/loopster/`), Loopster's skills `loopster-program` and `loopster-status` in `~/.claude/skills/`, and a marked block in `~/.claude/CLAUDE.md` (the rest of that file is kept and a backup is made). It honours `CLAUDE_CONFIG_DIR`. It does not touch any repository until Loopster is installed into it. Update with `git pull` and setup again; remove with `uninstall.sh` / `uninstall.ps1`.

## Use it from Claude Code

Open Claude Code in your project and ask for the work, as you would for any task. Work that takes more than about 15 minutes goes to Loopster; smaller work stays in the chat.

> Add CSV export to the reports page, with tests and docs.

The `loopster-program` skill asks the decisions it needs once, up front (workers cannot ask anything later). Then it installs `loopster/` into the repository if it is missing, writes the steps with their rungs and estimates, and starts the runner. You can close the chat; Loopster keeps running.

Ask how it goes in any session: "loopster status" (full table), "steps status" (short list), "watch Loopster" (a table after every step, in that session), "loopster web" (the web dashboard), "loopster dashboard" (the command for the terminal dashboard). See [Claude Code](docs/claude-code.md).

## Use it without Claude Code

Everything the skill does is a script you can run yourself. Write a phase by hand ([Writing programs](docs/writing-programs.md)):

```markdown
# Phase: csv-export

Goal: users can export any report as CSV.

## Context loading

- Read `reports/export.py` and `tests/test_export.py` first.

## T1 — Export

- [ ] **S001** {rung:sonnet-high est:12m tok:1.5M} Add `export_csv()` to `reports/export.py` with a unit test. Verify: `pytest tests/test_export.py` passes.
- [ ] **S002** {rung:sonnet-medium est:8m tok:0.8M} Add the "Export CSV" button to the reports page. Verify: `npm test -- reports` passes.
- [ ] **S003** {rung:haiku-low est:4m tok:0.3M} Record the phase in `CHANGELOG.md`. Verify: `grep -c "CSV export" CHANGELOG.md` prints 1 or more.
```

Each step names its rung, expected minutes and tokens, and ends with a `Verify:` clause the worker must pass.

Then install Loopster into the repository, hand it the phase and watch it:

**Linux / macOS (bash)**

```bash
~/.claude/loopster/install.sh ~/code/my-app
cd ~/code/my-app
loopster/new_program.sh --check steps.md          # plan checker only
loopster/new_program.sh csv-export steps.md       # queue it and start the runner
loopster/start.sh --table                         # status table
python3 loopster/dashboard.py                     # terminal dashboard (q quits)
```

**Windows (PowerShell 7)**

```powershell
& "$HOME\.claude\loopster\install.ps1" C:\code\my-app
cd C:\code\my-app
loopster\new_program.ps1 -Check steps.md
loopster\new_program.ps1 csv-export steps.md
loopster\start.ps1 -Table
python loopster\dashboard.py
```

Stop the runner with `loopster/start.sh --stop` (`loopster\start.ps1 -Stop`). Every script and flag: [Command line](docs/cli.md).

## Web dashboard

`python3 ~/.claude/loopster/web/server.py --start` (on Windows `python "$HOME\.claude\loopster\web\server.py" --start`) serves one page with every project on the machine: progress, charts, the step tree, step details, timeline and activity, and a Controls drawer. It listens on `127.0.0.1` only; reach it from another machine through an SSH tunnel. Viewing needs no token, every change does, and `--read-only` serves no write route at all. See [Web dashboard](docs/web-dashboard.md).

## Requirements

- **Claude Code** (the `claude` CLI) with a Claude subscription or an API account. Every step is a real Claude Code session and uses your plan's limits or API credits, unless you let [another agent](docs/agents.md) run it.
- **Linux / macOS:** `bash` 4 or later, `git`, `python3` (3.9 or later), `tmux`, `flock` and `setsid` (util-linux), `timeout` (coreutils).
- **Windows:** PowerShell 7.2 or later, Git for Windows, Python 3.
- **Sandbox (optional):** Claude Code's sandbox (`bwrap` and `socat` on Linux), or Docker / Podman for `container` mode. See [Sandbox](docs/sandbox.md).

Workers run unattended. With `LOOPSTER_SANDBOX=off` (the default) they run with `--dangerously-skip-permissions`, so they can do anything your user account can do. Read [Security](docs/security.md) before you point Loopster at a machine that matters.

## Documentation

| Page | What it covers |
|---|---|
| [Docs home](docs/README.md) | Where to start: new user, daily use, administrator |
| [Install](docs/install.md) | Per-OS install, update, uninstall, checking the install |
| [Concepts](docs/concepts.md) | Projects, phases, steps, rungs, escalation, the owner queue, never-stop behaviour |
| [Claude Code](docs/claude-code.md) | What to ask, status views, watch mode, controls by chat |
| [Command line](docs/cli.md) | Every script and flag, Linux and Windows forms, exit codes |
| [Web dashboard](docs/web-dashboard.md) | Every card, chart and panel; tokens; SSH tunnels |
| [Terminal dashboard](docs/terminal-dashboard.md) | Keys and lines of `dashboard.py` |
| [Controls](docs/controls.md) | Every setting, action and request |
| [Configuration](docs/configuration.md) | Config files, environment variables, step tags |
| [Writing programs](docs/writing-programs.md) | The steps file format and a worked example |
| [Autostart](docs/autostart.md) | Restart at boot: systemd, cron, launchd, Task Scheduler |
| [Sandbox](docs/sandbox.md) · [Verification](docs/verification.md) · [Plan checker](docs/plan-checker.md) · [Undo](docs/undo.md) | The 4.0 features |
| [Security](docs/security.md) | What an unattended worker can do, and how to limit it |
| [Troubleshooting](docs/troubleshooting.md) | Symptoms, checks and fixes |
| [Alternatives](docs/alternatives.md) | Other tools and when they fit better |
| [Other AI agents](docs/agents.md) · [Costs and prices](docs/costs.md) | Codex, Gemini, Qwen, local models; tiers, fallback, prices |
| [Step order and blocked steps](docs/dependencies.md) | Dependencies, blocked and parked steps, problems, the dependency map |
| [Briefs and knowledge files](docs/briefs-and-knowledge.md) | Briefs, knowledge files, learned pitfalls |
| [Overview](docs/overview.md) · [Parallel steps](docs/parallel.md) · [Heavy jobs](docs/heavy-jobs.md) · [Hub](docs/hub.md) | Every project on one page, steps at the same time, big tests and builds, other computers |
| [Notifications](docs/notifications.md) · [Scheduled controls](docs/scheduled-controls.md) · [Chat](docs/chat.md) | Messages, controls later, messages to running work |
| [Accounts and sessions](docs/sessions.md) · [Tokens and permissions](docs/tokens.md) | Several accounts, sessions, scoped tokens |
| [Templates](docs/templates.md) · [Program editor](docs/program-editor.md) · [The loopster command](docs/loopster-cli.md) | Ready-made phases, writing in the browser, every subcommand |
| [Glossary](docs/glossary.md) | Every term |

[Contributing](CONTRIBUTING.md) · [Security policy](SECURITY.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Changelog](CHANGELOG.md)

## Alternatives

- The official `ralph-loop` plugin and Ralph-style scripts re-run one prompt over and over until it is done: simpler, with no plan, ladder or dashboard.
- Multi-session plan skills run a plan inside your interactive session, where you can answer questions as they come up.
- Task boards for coding agents (such as vibe-kanban) let you run and review many agent tasks by hand.

[Alternatives](docs/alternatives.md) compares them in detail.

## Name

Versions before 4.9 had another name. The old names keep working until 5.0: [Upgrading from older versions](docs/install.md#upgrading-from-older-versions) lists them and how a project moves. Unrelated products and repositories also use the name "Loopster"; this project is not connected with them.

## License

Copyright (c) 2026 Hisham Al-Khalfawi. All Rights Reserved.

This software is free for personal, non-commercial use. Modification, redistribution, and commercial sale are strictly prohibited without prior written permission. See the [LICENSE](LICENSE) file for full details.

