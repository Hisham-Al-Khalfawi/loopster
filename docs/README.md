# Loopster documentation

This is the home page of Loopster's documentation: where to start, and every page with one line about it. Loopster runs long coding work for Claude Code as a list of small steps, one fresh session per step, on Linux, macOS and native Windows.

Before you start: nothing. If you have never used Loopster, follow "New user" from the top.

## Reading paths

**New user** (about 30 minutes):

1. [Install](install.md): requirements and set-up per system, then the demo.
2. [Concepts](concepts.md): projects, phases, steps, rungs, and what happens when something goes wrong.
3. [Use it from Claude Code](claude-code.md): what to ask, and what you see while it runs.
4. [Web dashboard](web-dashboard.md) or [Terminal dashboard](terminal-dashboard.md): watch your first phase.
5. [Security](security.md): what an unattended worker can do, before you run a real project.

**Daily use:**

- [Writing phases by hand](writing-programs.md): the steps file, sizing, rungs, `Verify:` clauses, a worked example.
- [Command line](cli.md): every script and flag, on Linux / macOS and Windows.
- [Controls](controls.md): every setting and runner request.
- [Troubleshooting](troubleshooting.md): answers by symptom.

**Administrator** (a machine that runs loops for a long time):

- [Configuration](configuration.md): which file holds what, per machine and per project.
- [Start loops at boot](autostart.md): cron, systemd, launchd, Task Scheduler.
- [Sandboxed workers](sandbox.md), [Verification](verification.md), [Plan checker](plan-checker.md), [Undo](undo.md): the safety features, all off by default.

## Every page

| Page | What it is for |
|---|---|
| [Install](install.md) | Install on Linux, macOS, Windows or WSL2; check, update, uninstall. |
| [Concepts](concepts.md) | The ideas: project, phase, topic, step, rungs, escalation, never-stop, queue, metrics. |
| [Use it from Claude Code](claude-code.md) | Ask Claude Code for long work; status views, watch mode, controls by chat. |
| [Command line](cli.md) | Every script and flag without Claude Code; exit codes. |
| [Web dashboard](web-dashboard.md) | The browser view of every loop: cards, charts, tree, Controls drawer, token, tunnels. |
| [Terminal dashboard](terminal-dashboard.md) | The live screen in a terminal: keys and every line. |
| [Controls](controls.md) | Every setting key, preset, runner action and request (generated). |
| [Configuration](configuration.md) | `config.env`, environment variables, `models.conf`, step tags, `RULES.md`, `PROMPT.md`. |
| [Writing phases by hand](writing-programs.md) | Write, size, tag, check and submit a phase. |
| [Start loops at boot](autostart.md) | Keep loops running across reboots on every system. |
| [Sandboxed workers](sandbox.md) | Confine workers to the repository and an allowed network. |
| [Verification](verification.md) | Have the runner re-check each step it is told is done. |
| [Plan checker](plan-checker.md) | Errors and warnings for a phase before it runs; optional plan review. |
| [Undo](undo.md) | Revert a done step and run it again. |
| [Security](security.md) | Threat model, permission modes, push guard, web token, reporting. |
| [Troubleshooting](troubleshooting.md) | Common problems: cause, check, fix. |
| [Alternatives](alternatives.md) | Other tools, and when they fit better. |
| [Glossary](glossary.md) | Every term, and the name the code uses. |

Next: [Install](install.md)
