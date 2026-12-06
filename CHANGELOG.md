# Changelog

All notable changes to Loopster are listed here, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## 4.1.0 — 2026-12-06

Six optional features, all off by default, plus sessions, accounts, scheduled controls, chat and scoped tokens. A loop that changes no setting behaves exactly as in 4.0.

### Added

- **Parallel steps** (`LOOP_PARALLEL`, default 1). Steps that do not depend on each other run side by side, each in its own git worktree, and are merged back in order. A step names what it needs with `after:` in its tag. A merge conflict puts the step back in the queue. The status views, dashboards and web page show several running steps, a "finishing" state, a kill button per step and one lane per worker in the Gantt chart.
- **Other agents as rungs.** A rung can name Codex CLI, Gemini CLI or any command you configure (an OpenCode and Ollama example is included), not only Claude. `LOOP_LIMIT_FALLBACK` moves a step to another agent when a usage limit is reached. Status, dashboards and the web page show the agent of each attempt.
- **Notifications.** Send loop events to a desktop notification, a webhook, ntfy, Telegram or e-mail, with a rate limit and a digest. Secrets are masked. Set them up in the Notifications panel or with `loop-kit notify setup`. Both runners fire them.
- **Browser alerts.** Pop-ups, sound, a mute button, quiet hours and repeats for urgent alerts, per event type, while a tab of the page is open.
- **Onboarding.** `loop-kit init` (guided set-up), `loop-kit doctor` (machine checks with a fix line for your system), `loop-kit new` and `loop-kit templates` (program templates, checked by the plan checker), and `loop-kit` as a command on your PATH.
- **Program editor in the browser.** Create or edit a program as a draft: reorder steps, see lint results and the time and token estimate as you type, import a plan, start from a template, then submit it to the queue.
- **Multi-server hub.** One page with a card for each machine, a progress chart across machines and a read-only drill-down, over SSH. Each host has a control level (`off`, `actions` or `full`) in `hosts.conf`; a remote loop can then be started, stopped, scheduled, configured and edited from the hub. Whoever holds the hub token can run code on every `full` host.
- **Accounts and sessions.** Several Claude accounts, their Claude Code sessions (live events through hooks) and per-account plan usage on one page and in `loop-kit accounts` and `loop-kit sessions`. Claude Code on the web (claude.ai/code) sessions can be created, registered and opened with `loop-kit cloud`.
- **Scheduled controls.** Run a control at a time, after a usage limit ends, or when another loop stops (`start-at`, `resume-at`, `resume-after`). A small machine scheduler (`loop-kit scheduler`) fires them for stopped runners. A Schedule panel in the Controls drawer shows them.
- **Chat.** Send a message to the next worker as a note, to a background session or to a cloud session, with a log (`loop-kit chat`). An optional preview channel reaches terminal sessions; it is off until you turn it on with the token.
- **Admin and scoped tokens.** The admin token keeps every permission. Create other tokens with a chosen set of permissions from a catalogue, limit them to some projects or hosts, give them an expiry, and revoke them at any time, from `loop-kit token` or the Tokens panel. A page unlocked with a scoped token greys out what it cannot do and says why. A token with a "runs code" permission can make workers run code.
- **Phases, topics and steps table.** A time-weighted % column: a step weighs the larger of its expected and actual time.
- **Faster tests.** The Python unit tests run in parallel and have a `--changed` mode.
- The page and the dashboard show the Loopster version next to the title.

### Changed

- Every write route, stream and token-only read route now needs the matching permission. With the admin token nothing changes.
- Time spent on launches that failed while waiting for a usage limit is no longer counted as step time.

## 4.0.0 — 2026-12-02

Loopster is now a general tool: it runs on Linux, macOS and native Windows, nothing in it is tied to one machine or one person, and every part is documented in [`docs/`](docs/README.md).

### Added

- **Native Windows.** PowerShell 7 scripts sit beside the bash ones: runner, `start`, `new_program`, `install`, autostart through Task Scheduler, watchdog, `setup.ps1`, `uninstall.ps1` and a PowerShell self-test. The Python parts (status, metrics, controls, dashboards, web server) work without bash. WSL2 still works. See [Install](docs/install.md).
- **Machine config layer.** Time zone, web port, host hint, project roots and kit paths are settings in `<kit home>/config.env` with generic defaults, not constants. Upgrading from a 3.x kit keeps the 3.x values. See [Configuration](docs/configuration.md).
- **Sandboxed workers** (`LOOP_SANDBOX`, default off). Run each worker confined by bubblewrap on Linux and WSL2 or `sandbox-exec` on macOS, or in a container. The loop's own files are read-only to the worker. Container mode is experimental. See [Sandbox](docs/sandbox.md).
- **Runner verification** (`LOOP_VERIFY`, default off). After a worker ticks a step, the runner runs the step's `Verify:` commands itself, and a fresh verifier session checks the clause. A step that fails is reopened. See [Verification](docs/verification.md).
- **Plan checker.** `plan_lint.py` checks a program before it starts, runs from `new_program` and from append-step, and an optional plan-review step `S000r` (`LOOP_PLAN_REVIEW`) reviews the plan. See [Plan checker](docs/plan-checker.md).
- **Undo.** Undo a finished step from the command line or the web dashboard: a dry run lists the commits it would revert, and refuses when later steps depend on it unless forced. See [Undo](docs/undo.md).
- **Built-in demo.** `loop-kit demo` shows the dashboards with two fictional projects, a stand-in runner and no real `claude` call.
- **Public export, privacy scan and CI** for the project itself: a GitHub Actions matrix on Linux, macOS and Windows with a stub `claude` (the real one is never called), and a secrets scan.
- **Documentation.** A README and a docs set that gives every command for Linux / macOS (bash) and Windows (PowerShell): install, concepts, Claude Code use, command line, web dashboard, terminal dashboard, controls and configuration references (generated from the code, with a check that they are current), writing programs, autostart, security, troubleshooting, alternatives and a glossary. `tools/check_docs.py` checks links, anchors, images and both operating systems' commands.
- **Self-test options.** `selftest.sh` and `selftest.ps1` have sections, parallel jobs and `--changed`.

### Changed

- The product is named **Loopster**. The command stays `loop-kit`. The install folder `~/.claude/loop-kit/` and the skills `loop-program` and `loop-status` keep their names, so an existing install updates in place.
- Skills, the CLAUDE.md block, the worker prompt and the readmes use neutral wording and give both command forms.
- `start.sh` and `start.ps1` print usage for `--help`, and an unknown option exits 64 instead of starting a runner.

### Fixed

- Verifier-session tokens and cost are counted in totals and the model mix.
- Steps ticked by another step's worker, and worker-written `[~]` marks, are verified.
- Raw `os.open` writes are binary on Windows; Python 3.9, CRLF and UTF-8 pipe handling on Windows and macOS.

### Upgrading from 3.x

Run `./setup.sh` (Linux, macOS) or `./setup.ps1` (Windows) again. Setup keeps the 3.x defaults in `config.env`. Every new setting defaults to the earlier behaviour, so nothing changes until you change a setting. To update a project's own loop, run `install.sh` for it while its runner is idle (see [Install](docs/install.md#update)).

## 3.x — 2026-11-28 to 2026-12-01

The release line that made the loop self-managing and added the dashboards.

- **3.9** — controls drawer in the web dashboard: settings and write controls in a side drawer instead of far down the page.
- **3.8** — charts in the web dashboard: progress line graph with projection, overview charts, a chart in each details panel, timeline and activity views; every chart can export SVG and CSV. Hand-built SVG, no library.
- **3.7** — owner controls for a running loop in the web dashboard and on the command line: stop after a step, pause, kill, time and model settings, budgets, run windows, requests that the runner applies between attempts. A random write token protects every change; the server listens on `127.0.0.1` only.
- **3.6** — web dashboard: live project cards, statistics, step tree, alerts.
- **3.5, 3.4** — terminal dashboard and status line, richer status reports.
- **3.3** — live terminal dashboard (`dashboard.py`).
- **3.2, 3.1** — lean workers (`LOOP_WORKER_LEAN`: no MCP servers, memory or plugins in a worker), turn budget with continue handoffs, rung trial, quality tables.
- **3.0** — the runner never stops for a decision: persistent stop flag, restart with a watchdog and opt-in autostart, environment faults retried with back-off, stuck steps get a diagnose step and are then deferred to an owner queue. Fix in 3.0.1: a committed tick could look uncommitted in a large `TASKS.md`.

## 2.x — 2026-11-25 to 2026-11-28

- **2.1** — model ladder gains `sonnet-xhigh`.
- **2.0** — model ladder: each step runs on the model and effort in its `{rung:…}` tag, a failed attempt retries one rung higher, a Fable usage limit falls back to Opus. Per-attempt metrics, the status table, opt-in status reports.

## 1.0.0 — 2026-11-23

First version: one fresh `claude -p` session per step of about 15 minutes, a safety cap on hung sessions, a queue of programs, a push guard, usage-limit waits and graceful stop.
