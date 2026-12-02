# Changelog

All notable changes to Loopster are listed here, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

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
