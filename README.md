# Loopster

[![CI](https://github.com/halkhalfawi-cpu/loopster/actions/workflows/ci.yml/badge.svg)](https://github.com/halkhalfawi-cpu/loopster/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Loopster runs long pieces of work for [Claude Code](https://code.claude.com/docs) as an autonomous loop of small steps. Each step is done by a fresh `claude -p` session on the model and effort that step needs. The loop keeps going on its own until the work is done.

Created by Hisham Al-Khalfawi.

## Why

One long Claude Code session is a poor fit for work that takes hours. The context fills up, earlier decisions fade, a usage limit or a reboot stops the work, and somebody has to sit there to answer questions and type "continue".

Loopster splits the work into a **phase** of **steps** of about 15 minutes each. A runner starts one fresh worker session per step. The worker reads the plan and the progress notes, does exactly one step, checks it, commits it and exits. Everything the next session needs is in git. The runner never stops to ask you anything: it retries a failed step on a stronger model, waits out usage limits and broken environments, resumes after a reboot, and parks a step that stays stuck in a list for you (the **owner queue**) while the rest of the work goes on.

## Screenshots

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/web-overview-dark.png">
  <img alt="Web dashboard overview: cards for two demo projects, status chips and the live progress line graph" src="docs/images/web-overview-light.png">
</picture>

| | |
|---|---|
| ![Step tree of the demo phase with the live time counter on the running step](docs/images/web-tree.png) | ![Timeline of the demo phase: one bar per step attempt](docs/images/web-timeline.png) |
| ![Controls drawer docked beside the dashboard, unlocked](docs/images/web-drawer.png) | ![Terminal dashboard output (dashboard.py --once), rendered](docs/images/term-dashboard.png) |
| ![The web dashboard on Windows, demo run by the PowerShell runner](docs/images/windows/win-web-overview.png) | ![Status table printed by status.py, rendered](docs/images/term-status.png) |

All screenshots show the built-in demo (fictional projects `acme-shop` and `acme-api`). Terminal images are real output, rendered.

## Features

The base:

- **One fresh session per step.** Small steps of about 15 minutes, each in a new `claude -p` session, so the context stays small and nothing depends on a session's memory.
- **Model ladder.** Each step is tagged with a **rung** (`model-effort`, for example `sonnet-high`) and expected time and tokens. A retry runs one rung stronger.
- **Never stops for you.** Usage limits, environment faults and interrupted steps are waited out or resumed; a step that keeps failing gets a diagnose step, then is deferred to the owner queue.
- **One loop per project.** Each repository has its own `loop/` folder, queue, archive and runner. Loops never share state.
- **Status and dashboards.** A status table, a short steps view, a terminal dashboard, and a web dashboard of every loop on the machine with charts, a timeline and an activity feed.
- **Controls.** Pause, resume, stop, change time limits, budgets and the ladder, append steps or queue phases, from the web or the command line. Changes apply from the next step.
- **Native Windows.** PowerShell 7 scripts beside the bash ones: the same loop runs on Linux, macOS and Windows.

New in 4.0. Each is a setting whose default keeps the earlier behaviour, so nothing changes until you turn it on:

- **Sandboxed workers** (`LOOP_SANDBOX`, default `off`): workers confined to the repository with an optional network allowlist, through Claude Code's sandbox (`repo`, `strict`, `process`) or a container (`container`, experimental). If the sandbox cannot run, the loop waits; it never runs a worker unconfined instead.
- **Runner verification** (`LOOP_VERIFY`, default `off`): after a worker marks a step done, the runner runs the step's `Verify:` commands itself (`commands`), or also checks the prose checks with a cheap verifier session (`full`), and reopens a step that was marked done falsely.
- **Plan checker**: every new phase is checked before it is queued (errors block it, warnings are shown). An optional plan review step (`LOOP_PLAN_REVIEW`, default `off`) has a strong model review the plan first.
- **Undo step**: revert a done step's commits and put the step back in the queue (`loop/start.sh --undo S004`, or from the web).

## Quick start

Try the demo first: it shows the dashboards with fictional projects and a stand-in runner, and does not call Claude. Then use it on a real project.

### Linux and macOS

```bash
git clone https://github.com/halkhalfawi-cpu/loopster.git
cd loopster
./setup.sh                                  # installs into ~/.claude/loop-kit/, runs the self-test
~/.claude/loop-kit/bin/loop-kit demo        # open the address it prints; Ctrl+C ends the demo
```

On macOS, install the GNU tools first (system bash is 3.2): `brew install bash coreutils flock tmux util-linux`. [Install](docs/install.md#macos) gives the exact `PATH` lines.

### Windows (PowerShell 7)

```powershell
git clone https://github.com/halkhalfawi-cpu/loopster.git
cd loopster
pwsh -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1      # installs into $HOME\.claude\loop-kit\
& "$HOME\.claude\loop-kit\bin\loop-kit.ps1" demo                 # open the address it prints; Ctrl+C ends the demo
```

[Install](docs/install.md#windows) has the `winget` lines for PowerShell 7, Git, Python and Claude Code.

### WSL2

Inside a WSL2 distribution, follow the Linux steps. Keep the repositories in the Linux file system (`~/…`, not `/mnt/c/…`), and do not run a Windows runner and a WSL runner on the same checkout. The web dashboard opens from the Windows browser at the `127.0.0.1` address it prints.

Setup writes three things: Loopster's install directory (`~/.claude/loop-kit/`), Loopster's skills `loop-program` and `loop-status` in `~/.claude/skills/`, and a marked block in `~/.claude/CLAUDE.md` (the rest of that file is kept and a backup is made). It honours `CLAUDE_CONFIG_DIR`. It does not touch any repository until a loop is installed into it. Update with `git pull` and setup again; remove with `uninstall.sh` / `uninstall.ps1`.

## Use it from Claude Code

Open Claude Code in your project and ask for the work, as you would for any task. Work that takes more than about 15 minutes goes to the loop; smaller work stays in the chat.

> Add CSV export to the reports page, with tests and docs.

The `loop-program` skill asks the decisions it needs once, up front (workers cannot ask anything later). Then it installs `loop/` into the repository if it is missing, writes the steps with their rungs and estimates, and starts the runner. You can close the chat; the loop keeps running.

Ask how it goes in any session: "loop status" (full table), "steps status" (short list), "watch the loop" (a table after every step, in that session), "loop web" (the web dashboard), "loop dashboard" (the command for the terminal dashboard). See [Claude Code](docs/claude-code.md).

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

Then install the loop into the repository, hand it the phase and watch it:

**Linux / macOS (bash)**

```bash
~/.claude/loop-kit/install.sh ~/code/my-app
cd ~/code/my-app
loop/new_program.sh --check steps.md          # plan checker only
loop/new_program.sh csv-export steps.md       # queue it and start the runner
loop/start.sh --table                         # status table
python3 loop/dashboard.py                     # terminal dashboard (q quits)
```

**Windows (PowerShell 7)**

```powershell
& "$HOME\.claude\loop-kit\install.ps1" C:\code\my-app
cd C:\code\my-app
loop\new_program.ps1 -Check steps.md
loop\new_program.ps1 csv-export steps.md
loop\start.ps1 -Table
python loop\dashboard.py
```

Stop the runner with `loop/start.sh --stop` (`loop\start.ps1 -Stop`). Every script and flag: [Command line](docs/cli.md).

## Web dashboard

`python3 ~/.claude/loop-kit/web/loop_web.py --start` (on Windows `python "$HOME\.claude\loop-kit\web\loop_web.py" --start`) serves one page with every loop on the machine: progress, charts, the step tree, step details, timeline and activity, and a Controls drawer. It listens on `127.0.0.1` only; reach it from another machine through an SSH tunnel. Viewing needs no token, every change does, and `--read-only` serves no write route at all. See [Web dashboard](docs/web-dashboard.md).

## Requirements

- **Claude Code** (the `claude` CLI) with a Claude subscription or an API account. Every step is a real Claude Code session and uses your plan's limits or API credits.
- **Linux / macOS:** `bash` 4 or later, `git`, `python3` (3.9 or later), `tmux`, `flock` and `setsid` (util-linux), `timeout` (coreutils).
- **Windows:** PowerShell 7.2 or later, Git for Windows, Python 3.
- **Sandbox (optional):** Claude Code's sandbox (`bwrap` and `socat` on Linux), or Docker / Podman for `container` mode. See [Sandbox](docs/sandbox.md).

Workers run unattended. With `LOOP_SANDBOX=off` (the default) they run with `--dangerously-skip-permissions`, so they can do anything your user account can do. Read [Security](docs/security.md) before you point the loop at a machine that matters.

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
| [Glossary](docs/glossary.md) | Every term |

[Contributing](CONTRIBUTING.md) · [Security policy](SECURITY.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Changelog](CHANGELOG.md)

## Alternatives

- The official `ralph-loop` plugin and Ralph-style scripts re-run one prompt in a loop until it is done: simpler, with no plan, ladder or dashboard.
- Multi-session plan skills run a plan inside your interactive session, where you can answer questions as they come up.
- Task boards for coding agents (such as vibe-kanban) let you run and review many agent tasks by hand.

[Alternatives](docs/alternatives.md) compares them in detail.

## Name

Earlier versions were called `claude-loop-kit`. Some parts keep that name so existing installs keep working: the install directory `~/.claude/loop-kit/`, the `loop-kit` command and the `loop-kit` markers in `CLAUDE.md`. Unrelated products and repositories also use the name "Loopster"; this project is not connected with them.

## License

[MIT](LICENSE). Copyright (c) 2026 Hisham Al-Khalfawi.
