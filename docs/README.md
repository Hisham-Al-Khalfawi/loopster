# Loopster documentation

This is the home page of Loopster's documentation: where to start, and every page with one line about it. Loopster plans long coding work as small checked steps and runs them for hours without anyone watching. Each step runs in a fresh session of a coding agent: Claude Code, OpenAI Codex CLI, Gemini CLI, Qwen Code or a local model. You follow and steer it from a web page or a terminal, on Linux, macOS and native Windows.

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
- [Templates](templates.md) and the [Program editor](program-editor.md): start a phase from a ready-made one, or write it in the browser.
- [Command line](cli.md): every script and flag, on Linux / macOS and Windows.
- [The loopster command](loopster-cli.md): every `loopster` subcommand, with an example.
- [Controls](controls.md): every setting and runner request.
- [Step order, blocked steps and problems](dependencies.md): what to do when a step cannot go on.
- [The Overview page](overview.md): every project, account, model and person, and which AI did each step.
- [Briefs, knowledge files and learned pitfalls](briefs-and-knowledge.md): the notes that help each step start faster.
- [Notifications](notifications.md), [Scheduled controls](scheduled-controls.md) and [Chat](chat.md): hear about events, pause or start later, send a message to running work.
- [Troubleshooting](troubleshooting.md): answers by symptom.

**Administrator** (a machine that runs Loopster for a long time):

- [Configuration](configuration.md): which file holds what, per machine and per project.
- [Start Loopster at boot](autostart.md): cron, systemd, launchd, Task Scheduler.
- [Sandboxed workers](sandbox.md), [Verification](verification.md), [Plan checker](plan-checker.md), [Undo](undo.md): the safety features, all off by default.
- [Other AI agents and providers](agents.md) and [Costs and prices](costs.md): let other agents run steps, and what each one costs.
- [Parallel steps](parallel.md): as many independent steps at once as the computer has room for.
- [Heavy jobs](heavy-jobs.md): run big tests and builds without running out of memory.
- [Accounts and sessions](sessions.md): several Claude accounts and their sessions.
- [Tokens and permissions](tokens.md) and [The hub](hub.md): what other people and other computers may do.

**Reference:** [Glossary](glossary.md) for every term, [Alternatives](alternatives.md) for other tools.

## Screenshots

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/web-overview-dark.png">
  <img alt="Web dashboard overview: status cards for a demo project, view chips and the live progress graph" src="images/web-overview-light.png">
</picture>

The [web dashboard](web-dashboard.md) in light and dark: every project, its progress and what runs now.

| | |
|---|---|
| [![Step details of a step that was retried on a stronger model: attempts, progress entries and commits](images/web-step-details.png)](web-dashboard.md#step-details) | [![The chart grid: steps done, time and tokens per model and effort](images/web-charts.png)](web-dashboard.md#charts) |
| [Step details](web-dashboard.md#step-details): each attempt of a step, what it wrote and what it committed. | [Charts](web-dashboard.md#charts): time, tokens and cost by model and effort. |
| [![Terminal dashboard output, demo data](images/term-dashboard.png)](terminal-dashboard.md) | [![Status table printed by status.py: steps done, pace, tokens and the next steps](images/term-status.png)](claude-code.md#status-views) |
| [Terminal dashboard](terminal-dashboard.md): the same view in a terminal, redrawn every second. | [Status table](claude-code.md#status-views): what Claude Code posts when you ask for Loopster's status. |
| [![loopster doctor in a terminal: one line per check, each marked ok](images/cli-doctor.png)](install.md#check-the-install) | [![The adoption notice: an older project gets its knowledge files at the next phase start](images/cli-adopt-notice.png)](concepts.md#older-projects-are-adopted-automatically) |
| [`loopster doctor`](install.md#check-the-install): checks the machine, Claude Code and the project in one command. | [Older projects adopted](concepts.md#older-projects-are-adopted-automatically): knowledge files and a brief are added when a phase starts. |

More screenshots: [every page](#every-page) below shows its own. All screenshots show the built-in demo (fictional projects `acme-shop` and `acme-api`). Terminal images are real output, rendered.

## Every page

| Page | What it is for |
|---|---|
| [Install](install.md) | Install on Linux, macOS, Windows or WSL2; check, update, uninstall. |
| [Concepts](concepts.md) | The ideas: project, phase, topic, step, rungs, escalation, never-stop, queue, metrics. |
| [Use it from Claude Code](claude-code.md) | Ask Claude Code for long work; status views, watch mode, controls by chat. |
| [Command line](cli.md) | Every script and flag without Claude Code; exit codes. |
| [The loopster command](loopster-cli.md) | Every `loopster` subcommand: what it is for, an example and what you see. |
| [Web dashboard](web-dashboard.md) | The browser view of every project: cards, charts, tree, Controls drawer, token, tunnels. |
| [Terminal dashboard](terminal-dashboard.md) | The live screen in a terminal: keys and every line. |
| [Controls](controls.md) | Every setting key, preset, runner action and request (generated). |
| [Configuration](configuration.md) | `config.env`, environment variables, `models.conf`, step tags, `RULES.md`, `PROMPT.md`. |
| [Writing phases by hand](writing-programs.md) | Write, size, tag, check and submit a phase. |
| [Templates](templates.md) | Ready-made phases for common work; fill in a few values. |
| [Program editor](program-editor.md) | Write, reorder and submit a phase in the browser; change a queued one. |
| [Start Loopster at boot](autostart.md) | Keep Loopster running across reboots on every system. |
| [Sandboxed workers](sandbox.md) | Confine workers to the repository and an allowed network. |
| [Verification](verification.md) | Have the runner re-check each step it is told is done. |
| [Plan checker](plan-checker.md) | Errors and warnings for a phase before it runs; optional plan review. |
| [Undo](undo.md) | Revert a done step and run it again. |
| [Other AI agents and providers](agents.md) | Let Codex CLI, Gemini CLI, Qwen Code or a local model run steps; tiers, effort, retries. |
| [Costs and prices](costs.md) | Where each cost comes from, the price table, your own prices. |
| [Step order, blocked steps and problems](dependencies.md) | What a step depends on, blocked steps, skip ahead, problems and the dependency map. |
| [Briefs, knowledge files and learned pitfalls](briefs-and-knowledge.md) | The notes that help each step start faster: phase briefs, project knowledge files, learned mistakes. |
| [The Overview page and which AI did each step](overview.md) | Every project, server, account, model and person on one page, and the provider badges on each step. |
| [Parallel steps](parallel.md) | How many independent steps run at once and why; your own number, kill one, merge conflicts. |
| [Heavy jobs](heavy-jobs.md) | Start big tests and builds when the computer has room for them. |
| [Notifications](notifications.md) | Messages by ntfy, Telegram, e-mail, desktop or webhook; every event. |
| [The hub](hub.md) | See and control the projects of your other computers over SSH. |
| [Accounts and sessions](sessions.md) | Several Claude accounts, plan usage, Claude Code and cloud sessions, who did what. |
| [Scheduled controls](scheduled-controls.md) | Pause, stop, resume or start later, also after another project. |
| [Chat](chat.md) | Send a message to a step, a background, cloud or terminal session. |
| [Tokens and permissions](tokens.md) | Give other people a token that can do only what you allow. |
| [Security](security.md) | Threat model, permission modes, push guard, web token, reporting. |
| [Troubleshooting](troubleshooting.md) | Common problems: cause, check, fix. |
| [Alternatives](alternatives.md) | Other tools, and when they fit better. |
| [Glossary](glossary.md) | Every term, and the name the code uses. |

Next: [Install](install.md)
