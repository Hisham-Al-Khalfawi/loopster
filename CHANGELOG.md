# Changelog

All notable changes to Loopster are listed here, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## 4.13.0 — 2026-12-17

Loopster now looks at the computer before it starts each step, and runs as many independent steps side by side as there is room for.

**What an existing project notices.** Steps at once is now automatic. Until now a project without its own number ran one step after the other; from its next start, its independent steps run side by side when there is room. A project that has its own number keeps it, also a `1`. To keep one at a time: `python3 loopster/controls.py set LOOPSTER_PARALLEL 1`. Steps that depend on each other still wait for each other. More steps at once use the plan allowance faster.

### Added

- **Automatic steps at once.** Before each start the runner looks at free memory, the processors and free disk space. It starts another step only when there is room, and counts the memory that running steps and jobs will still need. Part of the memory always stays free. It never stops a running step to make room, and one step can always run. When the computer's figures cannot be read, steps run one at a time. All projects on the computer are counted together. See [Parallel steps](docs/parallel.md).
- **A gate for heavy jobs.** `loopster/heavy.sh shared|solo <command>` (Windows: `heavy.ps1`) starts a big job, such as a test run or a build, when the computer has room for it. `shared` jobs run side by side as far as they fit; `solo` jobs take turns within a project. `-w <seconds>` limits the wait (exit code 75: no room came and nothing was started). `--mem <size>` says how much memory the job needs; without it, Loopster learns that from earlier runs. On Linux with systemd, a job that runs out of memory ends alone and does not take the runner with it. See [Heavy jobs](docs/heavy-jobs.md).
- **`loopster capacity`.** Shows how many more steps and heavy jobs fit now, what holds back more, and what is running. `loopster capacity fit --mem <size> --max <n>` tells a script how many copies it may start.
- **The same answer everywhere.** The status, the terminal dashboard and the web page have the lines "Steps at once" and "Heavy jobs", with the reason when no more fit. `loopster doctor` has a row for it, and the runner's log says when the answer changes.
- **Two machine policy settings.** **Memory to keep free** (`keep_free_memory_gb`; without it 20 % of the memory, at least 1 GB and at most 8 GB) and **Load that stops new starts** (`start_max_load_per_cpu`, 1.25 for each processor). The new permission `policy.capacity` lets a token change them.

### Changed

- **The setting Steps at once** (`LOOPSTER_PARALLEL`) takes `auto`, the new default, or a number from 1 to 64 (before: 1 to 8, default 1). A number is the most at once; the computer is still checked below it. The web page offers "Automatic" or "A number".
- **Planning and worker instructions.** New programs mark the steps that do not depend on each other, so they can run side by side. Workers start big jobs through the gate.
- **An upgrade says what is new.** A project without its own number gets one line, once: independent steps now run side by side, and how to keep one at a time. A project's own `loopster/heavy.sh` is kept as `loopster/heavy.project.sh`.

### Fixed

- **The one-file installer works for projects again.** Since 4.10 some files were missing from `bootstrap.sh`, so installing Loopster into a project stopped with an error.

## 4.12.1 — 2026-12-13

Steps that run every test suite in full can now have their own, longer time limit.

### Added

- **A longer time limit for full-test steps.** The new setting **Full test time limit** (`LOOPSTER_FULL_TEST_TIMEOUT`, 5 minutes to 24 hours, empty by default) is the safety cap of an attempt that runs every test suite in full: a `{tests:full}` step, a review step under `LOOPSTER_TESTS_AT_REVIEW=full`, or an owner override to `full`. Such an attempt is killed only at this limit, and the relative cap and the token cap per step leave it alone. Empty keeps `ITERATION_TIMEOUT` for every attempt, as before, and the setting may never be below `ITERATION_TIMEOUT`. The runner writes `full-test step <id>: safety cap <duration> (LOOPSTER_FULL_TEST_TIMEOUT)` when such an attempt starts. Workers on such a step wait for their long test suites in the same session instead of handing off. Linux, macOS and Windows runners.

### Fixed

- **The terminal dashboard no longer says "between steps" when the runner is stopped.** With no runner, the Step line now says `runner stopped — next <step>`, `runner stopped — <n> programs queued` or `nothing left to run`, and a set stop flag reads "loopster/start.sh clears it" instead of "stops after this step".

## 4.12.0 — 2026-12-12

One hub tab now shows every machine's Loopster projects with everything the local page offers, the hub finds your other machines by itself from your open SSH sessions, and every page shows this computer's health in the top bar.

### Added

- **Every machine in one tab.** On a hub, the main page has a **Machine** picker beside the **Project** picker. A project on another machine opens in the same tab and works as a local one: steps, reports, charts, warnings, the Live screen following the running step, chat, controls, stage gates and blocked steps (retry, resolve, skip), as far as the levels allow. A line under the header says where the project runs and what may be done there. The Overview opens any machine's project in the same tab, and an address `/#h=<machine>&p=<project>` can be bookmarked. The ◉ Monitor switch, the owner queue's seen mark and the Live screen layout of a remote project are kept on the hub. See [Hub](docs/hub.md#everything-a-project-on-another-machine-offers).
- **Machines found by themselves.** The hub notices the SSH sessions you open from the hub computer (only hosts already in `known_hosts`) and shows a **New machine found** card with one line to paste into that session (Linux and macOS, Windows Command Prompt, Windows PowerShell). `loopster hub allow` on the machine adds the hub's two keys, each limited to Loopster's commands, and can set the machine's own level. The hub creates its keys on request, never replaces existing ones, uses only its own keys (never your SSH keys, agent or SSH config) and remembers allowed machines in `hub-machines.json`, apart from `hosts.conf`, until you press **Remove from this hub**. `loopster hub forget` takes the hub's keys off a machine. Machines reached through a jump host are added to `hosts.conf` by hand as before. See [Find a machine through an SSH session](docs/hub.md#find-a-machine-through-an-ssh-session).
- **A fourth level, "See everything, change nothing".** The machine's `remote_control` setting and the hub's level per machine now take `off`, `view`, `actions` or `full`; the hub uses the lower of the two. `view` reads the Live screen, sessions, accounts, plan usage, chat, cloud sessions, controls, stage gates and problems. `full` now also covers chat messages, cloud sessions, settings, notes, new steps, the queue, the program editor, upgrades, start at boot, stage gate answers, the machine policy (except `remote_control` and `channel`) and starting the machine scheduler. Accounts, hooks and web tokens are never managed through the hub. See [Levels on both sides](docs/hub.md#levels-on-both-sides).
- **Other machines' sessions.** The **Accounts and sessions** page has the Machine picker too: another machine's accounts with plan usage, its sessions with their live events and its cloud sessions, with the terminal commands (and a **Copy** button) for what only that machine can do.
- **Live screen and chat from another machine.** A machine streams its Live screen to the hub over one SSH connection, and the hub sends chat messages to its projects' notes, background sessions, cloud sessions and terminal sessions.
- **Machines that keep their web server off.** Terminal chat and the hooks that record live session events now work without the machine's `loopster web` running; live events are kept in a small ring file.
- **New permissions.** `hub.machines` (see found machines, create the hub keys, hide or remove machines) and `hub.levels` (set how much this hub may do on a found machine, marked "runs code"). `hub.view` and `hub.full` now cover the new reads and actions. See [Tokens and the hub](docs/tokens.md#tokens-and-the-hub).
- **Older machines.** A machine with Loopster 4.11 or older keeps what it had: its projects, their steps and the runner buttons. The new parts show "Needs Loopster 4.12 on <machine>".
- **Health in the top bar.** Every page (main page, Overview, Accounts and sessions) shows this computer's figures as small chips: load per processor, CPU pressure (Linux) or processor use (Windows), free memory, free disk, and a runners chip. A chip turns amber at its warning level and red far past it; the runners chip turns red when a runner stopped unexpectedly. Below 1024 px the chips fold into one dot. A click opens a popover with each figure's warning level, a 24-hour graph, every monitored runner and the dashboard's uptime. The server samples every 30 seconds in the background; `GET /api/health` (no token) returns the last sample and, with `?history=1`, the last 24 hours. The View setting **Health in the top bar** hides it. See [The top bar](docs/web-dashboard.md#the-top-bar).

### Fixed

- **A runner started from inside a Loopster step no longer passes that step's own settings on.** A runner (or a self-test, which starts runners) started inside a worker session gave its own workers the session's brief, step id, tests level, turn and guard state, so a test project saw a brief that was not its own. The bash and PowerShell runners now drop these per-step variables, under the new and old names, when they start; settings you set for a runner stay.
- **Plan usage no longer jumps back and forth.** Every open Claude Code session rewrote the plan-usage file, and an idle one still held old figures, so the page and the logo alternated between readings. The status line now keeps the higher figure within one usage window and a newer window wins.

### Security

- With full control on both sides, Claude on that machine follows the hub's instructions and can do anything the machine's user can do there. The hub's keys have no passphrase and sit in the hub user's `.ssh` folder. See [Security](docs/security.md) and [Levels on both sides](docs/hub.md#levels-on-both-sides).

### Changed

- **New licence.** Loopster is now free for personal, non-commercial use; copying, changing, publishing or selling it needs the copyright holder's written permission. It was MIT before. See [LICENSE](LICENSE).

## 4.11.0 — 2026-12-09

The web page is fast again on large projects, Loopster tells you when a runner or the web dashboard stopped without being asked and when the computer is very busy, and API-key agents that run out of credits wait for you instead of retrying.

### Changed

- **A much faster web page on large projects.** The server reads each program file once until it changes, reuses each queued or archived program's figures, keeps one shared snapshot per project state for every open tab, works out the Warnings list in the background and keeps its page files in memory. Measured with `tools/bench_web.py` on a large real project: the page's data warm 0.84 s → 0.011 s, cold 2.12 s → 1.09 s; over HTTP warm 0.46 s → 0.016 s; while other tabs refresh, 1.27 s → 0.044 s (median). A page file comes back in under 50 ms (95th percentile) while the data is being built. What the page and `status.py` show does not change. Right after the dashboard starts, the Warnings list may say "Loading…" for a moment.

### Added

- **Unexpected stops.** A runner that was killed, crashed or ended by a restart or shutdown leaves a marker. Its next start writes one log line and sends one "stopped unexpectedly" notification (new event `stopped_unexpectedly`); `start.sh --status`, `start.ps1 -Status` and `status.py --steps` show a line about it. An asked-for stop (`start.sh --stop`, the Stop button, the stop flag, a finished runner) never alerts. `loopster web` does the same for the dashboard itself: `--status` says when it stopped, and the next start says so once. The dashboard is never restarted by itself.
- **Machine load.** `loopster doctor` has rows for each runner, the web dashboard and the machine (load per processor, CPU pressure or processor use on Windows, free memory, free disk), with the command that starts a stopped runner again. `python3 -B ~/.claude/loopster/engine/health.py machine` prints the figures on Linux, macOS and Windows.
- **Health on the web page.** New Warnings: "Runner stopped unexpectedly", "Machine very busy" and, for a day, "Web dashboard had stopped". The Overview page's "This machine" card has a Machine line. A busy machine shows in the doctor, the status lines and the page but sends no notification.
- **Busy-machine levels.** Five machine policy settings with defaults: `warn_load_per_cpu` (1.5), `warn_cpu_pressure_pct` (40), `warn_cpu_busy_pct` (90, Windows), `warn_free_memory_pct` (10) and `warn_free_disk_gb` (5), changed with `controls.py policy set` and the new permission `policy.warn-health`.
- **Out-of-credits errors of API-key agents.** When an OpenRouter, OpenAI, DeepSeek, DashScope or Gemini agent stops because its account is out of credits or billing is off, both runners set the step aside at once as an owner action ("top up credits for <agent>") with one owner-queue line and the owner alert, and run the steps that do not depend on it. The step is not retried, escalated or waited out as a rate limit, and it runs again once you top up. On a limit-fallback attempt the step waits for Claude instead. The patterns come from each provider's documented error text; the first unrecognised failure of each agent is kept once, masked, in `loopster/.state/agent-errors/` for later tuning.
- **Model makers.** A model reached through OpenRouter shows who made it, as "OpenRouter · Anthropic", in the status table and on the web page (provider badge, tooltip, a step's attempts). Costs and accounts still group under OpenRouter, which bills them.
- **Health on the logo.** The lobster's body on the web page's logo shows the health of the computer and of Loopster, with the claws' colours and glow: amber when the computer is very busy or a disk is low, red when the project's runner stopped unexpectedly or waits for a problem on the computer to clear (the upper claw then turns red too and glows with it). Settings › Logo has a **Show on the body** row to turn either colour off.
- **OpenRouter prices.** An OpenRouter model with no price row of your own takes the maker's built-in list price (for example Claude Sonnet 4.5 at Anthropic's price), and its cost says so. Your `prices.conf` and `LOOPSTER_AGENT_PRICES` rows still win; models of other makers stay "n/a".

## 4.10.1 — 2026-12-08

The web page no longer repeats the project and phase name in titles and chart text, and upgrading a project whose runner has already finished works again.

### Changed

- **Shorter titles on the web page.** Card, step, Logs and Finished steps dialogs show only what they are about, without the project name or "phase <name>". The line under a chart's explanation keeps the zoom, time zone, clock and hidden views but no longer names the project or phase, and chart sentences say "this phase", "this topic" or "this step". A saved dependency map's title is "Dependencies" (or "Dependencies — topic T1" / "— step S003"); its file name still names the phase. Alerts, schedule and stop pickers, the Runner row "stops after phase …" and terminal reports still name the phase they mean.

### Fixed

- **Upgrading after a runner finished.** A finished runner leaves its terminal window open ("press Enter to close"). The installer and the automatic upgrade at a phase boundary counted that window as a running runner and refused with "stop the runner first". Now a tmux session counts as active only while the runner still runs in it; the automatic upgrade closes the leftover window first, so the restarted runner gets a fresh one. A machine that was restarted (no tmux at all) counts as idle. Windows checks the lock and the runner's process only and was not affected.
- **Release archives.** `.gitattributes` marks every file under a project's `loopster/` folder as `export-ignore`, so `git archive` leaves the project's own Loopster files out.

## 4.10.0 — 2026-12-08

Older projects now get knowledge files and briefs by themselves, each step says which AI did it when a project uses more than one, and new text Loopster writes is plainer. This is the first public release since 4.8.0: it also carries the changes of 4.9.0 below.

### Added

- **Older projects are adopted automatically.** At a program start, a project without knowledge files first runs a generated program `knowledge-files`. A program with no brief and 10 or more open steps gets a first step `S000b` that writes its brief. A running program is never changed. Three Worker settings: `LOOPSTER_ADOPT` (`on` by default; `off` behaves exactly as 4.9), `LOOPSTER_ADOPT_BRIEF_MIN` (default 10; 0 = every program) and `LOOPSTER_ADOPT_TIER` (default `t5`). `loopster adopt plan` shows what the next program start would add; the installers print it on an upgrade and `loopster doctor` has a row for it. See [Concepts](docs/concepts.md#older-projects-are-adopted-automatically).
- **Which AI did each step.** In a project whose steps ran on more than one provider, every step listed one by one carries a provider badge: the step tree, Finished steps (with a provider filter), the Timeline (colour by provider) and `status.py --steps`, `--step` and the status table. `LOOPSTER_PROVIDER_BADGES` is `auto` (only when more than one provider was used), `always` or `never`. A Claude-only project looks as before.
- **Plain step titles.** The plan checker warns (W14) when a new step's first sentence, its title on the page and in `status --steps`, is over 70 characters or holds a step id, `§`, backticks or a file path. The templates and the planner write plain titles.
- **Plain worker reports.** Workers open each `Did:` line, handoff, decision and owner-queue line with one plain sentence, then the technical details. Markers and field names do not change.
- **Human setting names.** A setting with a label shows the label first and its key after it, on the page and in `controls.py show` and `explain`. Scripts should match the key, not the start of the row.
- **Text checks for contributors.** `tools/check_ui_text.py` checks new page and terminal help text; `tools/check_docs.py` also checks that every command, setting and permission is documented, and flags technical wording.

## 4.9.0 — installed, never released on its own

4.9.0 was installed on the maintainer's machine but never published as a release of its own; its changes ship with 4.10.0. The product has one name now, Loopster, and the terminal shows more of what the web page shows.

### Changed

- **One name: Loopster.** The `loop-kit` command is now `loopster`, the kit home `~/.claude/loopster/`, a project's folder `loopster/`, the settings `LOOPSTER_*` and the skills `loopster-program` and `loopster-status`. The old names keep working as aliases with a notice until 5.0. `install.sh` and `install.ps1` move a project's `loop/` folder while its runner is stopped and leave a `loop` link, so old paths keep working. The HTTP API, its routes and the `X-Loop-Token` header do not change.

### Added

- **Coloured step lines in the terminal.** `loopster status --steps`, the terminal dashboard and `controls.py gate list` end each step line with its state (`[done]`, `[run]`, `[retry]`, `[halt]`, `[todo]`) in the state colour. `--color auto|always|never`, `--theme light`, `NO_COLOR` and `LOOPSTER_STATUS_COLORS` change it.
- **Plan usage and finish times in the terminal.** `loopster status` and the terminal dashboard show the plan usage block and each finished step's finish time; `LOOPSTER_CLOCK` picks a 24- or 12-hour clock.
- **Nested steps and live work time.** Inserted steps are indented under their parent, and a parent shows the work time of its whole family, the running attempt included.
- **A step's work in the terminal.** `loopster status --step <id>` shows what a step did or is doing; `--follow` is its live feed. In Claude Code, ask "what did `S027` do".
- **Terminal dashboard help.** The `?` key lists every key; `--theme dark|light|auto`.
- **Runner settings form** on the web page (Settings › This project), with the Live screen, partial messages and stage gate settings.

### Fixed

- **Web token check.** The dashboard, Overview and Sessions pages store a write token only when it has a shape the server issues (an admin token or a scoped `lt1.…` token), after trimming spaces. Anything else, such as the `…` of an example `#token=…` address or a smart quote, keeps the page Locked with "Not a token: it holds characters a token never has (paste only the part after #token=)" instead of showing Unlocked while every change failed in the browser. A stored token with a wrong shape is dropped when the page loads. The pasted text is never shown or logged.

## 4.8.0 — 2026-12-07

One Overview page now shows everything your dashboard watches: projects, servers, accounts, models, AI providers and people, with statistics and graphs. Loopster also stops assuming Claude. Every step attempt records which agent, provider, model, account and person it belongs to, costs come from one price table, and a step can name a tier instead of a Claude model, so any installed agent can run it. Without new settings a Claude-only machine runs exactly as in 4.7.

### Added

- **Overview page.** `/overview` replaces the hub page and is linked from every page's header (old `/hub` links open it). It shows a card per project in that project's own state colour, a card per server and per account, tables of models, providers, accounts and people (attempts, steps, success and retry rates, time, tokens, cost, reading vs working), and graphs of tokens, cost, steps, pace and plan usage. Filter by time range, server, provider and project; the filters stay in the address so a link reopens the same view. Projects whose monitoring is off are left out. On this page the logo always shows the brand colours, never a state.
- **Providers, Models and People on the project page.** Three new panels with tables and charts for one project. The Models view now shows provider · model · effort for every agent, not only Claude.
- **Providers, accounts and people in the command line.** `status.py` adds "Done by provider", "Done by account" and "Done by person" tables, and its model table gains a Provider column (all also in `--json`). The terminal dashboard shows a Providers line in its tokens panel.
- **One price table.** Each attempt's cost comes from one rule: the cost Claude Code reports, else the price of the provider and model, else "n/a". Local models cost nothing and show "local". `loop-kit prices` lists the built-in prices; `prices.conf` in the kit folder overrides them. The Cost column's tooltip says costs are list-price equivalents.
- **Accounts for every agent.** An account in `accounts.conf` can belong to Codex, Gemini CLI or Qwen Code, with its own settings folder or the name of the variable that holds its key (`loop-kit accounts add --agent --key-env`). `LOOP_ACCOUNTS` picks the account each agent uses in a project. Key values are never read into a file, log or page; only their names appear.
- **People.** A program records who queued it (`Queued-by:`: your user name, or the label of the web token that queued it), and its steps count for that person. Controls count for whoever sent them.
- **Qwen Code agent and OpenAI-compatible providers.** A built-in `qwen` agent runs Qwen Code. Ready-made sections in `agents.conf.example` reach DeepSeek, Qwen (DashScope), OpenRouter and a local model server through Qwen Code's OpenAI-compatible mode. Chat apps such as ChatGPT, the Gemini app, DeepSeek chat and Qwen chat cannot run steps; their models are reached through a command-line agent or an API key.
- **Tiers.** A step can say `{tier:t1 …}` to `{tier:t6 …}`, from mechanical recipes to the hardest steps, instead of naming a Claude model. Each project's `loop/tiers.conf` lists which agents and models run each tier. Claude rung tags keep working exactly as before. Edit the map with `loop-kit tiers show|set|reset` or in ⚙ Settings › Tiers and vendors.
- **One effort scale for every agent.** `none`, `low`, `medium`, `high` and `xhigh` work for Claude, Codex, Gemini CLI and Qwen Code. Each agent gets its nearest supported level, and the log says when it differs.
- **Vendor policy.** `LOOP_VENDOR_POLICY` decides where a retry goes: up the same vendor's models first (the default, as in 4.7), to another vendor of the same tier first, or never to another vendor. `LOOP_RUNG_TRIAL_VENDORS` lets the rung trial try another vendor of the step's tier. When a vendor hits its usage limit, the loop can try the tier's other vendors before waiting.
- **Step keys for vendors.** `vendors:` limits which agents may run a step, `local-only` keeps a step on this machine's local models, and `caps:` names what a step needs (such as a browser). A step that no agent can run is set aside with a note, never run on the wrong agent. The plan checker reports wrong tier tags and keys.

### Changed

- The hub page is now the Overview page; `/hub` redirects to `/overview`.
- New API route: `/api/overview` (read, like other data routes, so it needs no token). Account labels and people's names are visible to anyone who can reach the dashboard.
- `/api/accounts` adds each account's agent, provider and key variable name. The tier map is changed with the Throughput settings permission.
- Metrics lines gain provider, model id, account, person and tier. Older lines still read correctly.
- Like the 4.7 usage-limit fallback, trying another vendor during a usage limit runs only a step whose `Verify:` line has a command to check; other steps wait for Claude.

## 4.7.0 — 2026-12-07

The loop now asks for less of your time, and only when it has to. You choose whether Claude asks a new program's questions all at the start or stage by stage. A step that needs you to do something is set aside while the rest of the loop keeps going. Prerequisites are checked when the plan is written, and alerts reach you before a problem stops the loop. You can choose how much each step tests, and the loop learns from its own repeated mistakes. Every new setting keeps the earlier behaviour by default, except the loop guard and learned pitfalls, which are on.

### Added

- **Stage gates.** `LOOP_QUESTIONS` sets when Claude asks you a new program's planning questions: all at the start (`upfront`, the default), or the questions of each stage when the loop reaches that stage (`gates`). While a stage's questions are open, `LOOP_GATE_STRATEGY` decides what the loop does: wait, then take the recommended answers after `LOOP_GATE_TIMEOUT` (default 12 hours); wait as long as it takes; or keep running the steps that do not depend on the answers. Answer in the 🎛 Controls drawer's Questions panel, with `controls.py gate list|show|answer`, or by asking Claude for "loop questions". Open gates show in the step tree, the status table, the terminal dashboard and Problems. A program file can set these per program with `Questions:`, `Gate strategy:` and `Gate timeout:` lines.
- **Steps that wait for you are set aside.** When a step needs something only you can do (sign in, install a tool, provide a key), the worker marks it as an owner action. The loop sets the step aside at once, keeps its work, runs the steps that do not depend on it, and tells you what to do. It checks again by itself and brings the step back when the problem is solved; you can also retry or resolve it from the drawer or the command line.
- **Prerequisites at planning time.** A step can list what it needs with `needs:` in its tag: a command, a package, a GitHub sign-in, Docker or Podman, a Claude sign-in, a reachable host, an environment variable or a file. The plan checker reports unknown kinds, `loop-kit doctor --needs` checks them on this machine with a fix for your system, and the loop sets a step aside without starting a session when its prerequisites are missing.
- **Owner alerts.** New notifications for a step waiting for you, a stuck step, a deferred step and a Claude sign-in that expires within 3 days. The sign-in check runs once a day and shows a red banner that recommends `claude setup-token`. The set-up wizard recommends one notification channel.
- **Tests control.** `LOOP_TESTS` sets which tests workers run in each step: `full`, `smart` (the default: the fast suites plus the slow tests the step's changes touch), `changed`, `fast` or `off`. `LOOP_TESTS_AT_REVIEW` sets the level for review and release steps (default `full`). Reduced levels show in amber.
- **Test level per step.** Set the level for one step, a topic or a whole program with `controls.py override set --tests`, the drawer's Overrides panel, Step details, the program editor or a `tests:` tag in the plan. The tree shows a badge, the status table shows each step's level, and Step details says where the level came from.
- **Scheduled full test.** `LOOP_TESTS_FINAL` adds a "Full test" step that runs every test suite before a program's docs or release steps: never (the default), in every program, or only in the last program of a build. `LOOP_TESTS_FINAL_RUNG` picks its model and effort.
- **Learned pitfalls.** When a command fails the same way in 3 attempts and something else worked instead, the loop writes the pair into the project's knowledge, so later workers read it first. A pitfall that turns out wrong is dropped. See them with `loop-kit pitfalls`. `LOOP_PITFALLS` turns this off; `LOOP_PITFALLS_PROPOSE` lets review steps propose pitfalls too.
- **Loop guard.** A worker that repeats the same failing command, edits a file back and forth, or fails call after call gets one note telling it to stop and try another way. An attempt that keeps looping shows as "looping" in Problems, the step tree and Step details, with an alert. `LOOP_GUARD_STOP=on` ends a looping attempt early, so the step is retried on a stronger model instead of waiting for the safety limit. `LOOP_GUARD`, `LOOP_GUARD_REPEATS` and `LOOP_GUARD_NUDGES` tune it. The guard stores only counts and short signatures, never commands or output.

### Changed

- In the phases, topics and steps table, a running step's first attempt is teal, the fold triangles are twice as big, and each row's State word takes the colour of its dot or triangle.
- New API route: `/api/gates` (read). New permission: `request.gate-answer`; `settings.overrides` now also covers test-level overrides.
- A program with stage gates needs Loopster 4.7 or newer; older loops refuse it.

### Fixed

- With parallel steps, a step set aside for an owner action now keeps the check its worker wrote, so it comes back by itself once the problem is solved.

## 4.6.0 — 2026-12-07

The web dashboard explains itself. Every control has an ⓘ tip that says what it does, when to use it and what to watch out for, and the documentation opens inside the dashboard. The tips, the command line and the settings reference all read their text from one place, so they never disagree. Nothing changes how your loops run.

### Added

- **ⓘ tips.** An ⓘ button beside every control: the Controls drawer, the ⚙ Settings tabs, the chips, the time zone, the program editor, the hub, the alert events and the Warnings filters and actions. It opens a small box with what the control does, when to use it and its effect, and More shows the default, the allowed range, an example and any caution. A control you cannot use right now says why. Open a tip with Enter or a click, close it with Escape or a click elsewhere.
- **Docs in the dashboard.** A 📖 Docs item in the left panel opens the documentation in a dialog: a page list, a table of contents, search, links you can share, a switch between the Linux/macOS and the Windows commands, and the page's theme and text size. Tips and card dialogs have a "Learn more →" link to the matching page. Set-up installs the public documentation pages and images next to the kit, so the viewer works offline.
- **Help on the command line.** `controls.py explain <name>` prints the full help of a setting, runner action, request, preset or machine policy key, and `controls.py show --hints` adds a one-line description under each setting.

### Changed

- The settings reference (`docs/controls.md`) takes each setting's meaning and each preset's intent from the same help text as the tips.
- New API routes: `/api/docs`, `/api/docs/<page>` and `/docs/images/<file>` (read, no token needed; only the installed public pages). `/api/config` also carries the help text of runner actions, requests, presets and settings.

## 4.5.0 — 2026-12-07

Steps are easier to follow on the web page. You can see your plan usage like on claude.ai, when each step finished, steps inserted under other steps nested below them, live time counters, and coloured state dots. You can also see what a step is doing or did, how it went, and watch a running step live. A new Warnings section lists what may need you before it becomes a problem. Settings move into one ⚙ Settings dialog, the top bar stays fixed, and the logo is bigger, with more settings. Every new setting keeps the earlier behaviour by default. The Live screen is off until you turn it on.

### Added

- **Usage card.** The Plan limits card is now a Usage card like the one on claude.ai: a row with a bar and reset time for each usage window, the extra spend line, when it was last updated, and clear "out of date" and "not available" states. The status line keeps every usage window it is given.
- **Finish times.** Each step in the step tree shows when it finished, or when it started while it runs; hover for the full date. Step details show Started and Finished.
- **Nested steps.** A step inserted under another step (a fix, a follow-up) is shown under its parent, with a fold triangle, its path and a "runs in" label. A running sub-step opens its parents. Finished steps, the Timeline, the step dialogs and the program editor show the path too.
- **Live time counters.** The running step, its parent steps, its topic, its phase and the whole build count up together, and each parent always equals the sum of its rows. When steps run in parallel, the wall-clock time is shown beside the summed time.
- **State dots and triangles.** A coloured dot beside every step shows its state (fault, more than one attempt, running, finished), and phases, topics and parent steps get a larger coloured triangle for the worst state below them. Running states blink together, and stay steady when you prefer reduced motion. Click a dot to open the step.
- **Work tab.** Step details gain a Work tab: for a running step, a live feed of what the worker does (files touched, time and tokens against the estimate); for a finished step, what it did (its progress entry, each attempt, its final message, the changes with collapsible diffs); for a waiting step, the reason. Secrets are masked. It needs a token with the `view.work` permission; without one, only the progress entries and commit title show.
- **How it went.** Every finished step gets a short report: a verdict, why it was late, retried or moved to a stronger model, the time spent waiting, the attempts and anything you should know. It is a column and chips in Finished steps, a tab in Step details, a "How it went" column in the status table and `status.py --report <step>`. Workers now write `Why:`, `Delays:` and `Issues:` lines in their progress entries, and each attempt records why it ended.
- **Live screen** (`LOOP_LIVE_VIEW`, off by default). A full-screen, terminal-style view of the running step's session that moves to the next step by itself, with a picker or a grid for parallel steps and up to four pinned steps. Every step gets a screen button: live while it runs, and its whole history, attempt by attempt, once it has finished. It only watches; nothing can be typed into it. It needs a token with the `view.live` permission. `LOOP_LIVE_PARTIAL=on` shows text while it is being written. `LOOP_ACTIVITY_MAX_MB` and `LOOP_ACTIVITY_KEEP_DAYS` set how much session history is kept and for how long (`0` keeps it all).
- **Warnings.** A Warnings section in the left panel, between Logs and Problems, lists what may need you soon: a usage window near its limit, a step running long or using more tokens than planned, a loop paused or stopped with steps left, owner-queue items, and more. Each warning says why and what to do, can be marked as seen, and can be filtered by project, kind and severity. `status.py` and the terminal dashboard show them too. `LOOP_WARN_TIME_PCT` and `LOOP_WARN_TOKENS_PCT` set when a step counts as long or costly.
- **One usage warning level.** One machine-wide value (default 90%) decides when usage counts as high for the logo, the Usage card and the Warnings section. An earlier `LOOP_WARN_USAGE_PCT` is moved over once.
- **⚙ Settings.** One Settings dialog with the tabs Display, Time, Logo, Notifications, Warnings, This project, Machine and Access, a search box, a line saying where each setting is stored, and a reset with Undo for each tab. Every setting keeps its stored value. The 🎛 Controls drawer keeps only actions, and all notification settings are in the Notifications tab.
- **Fixed top bar and project dots.** The top bar stays in place at every width, and the left panel opens under it. The top-bar buttons move into the panel's Page group. The project picker sits at the right end of the bar, and each project in it has a dot in its state colour, with words saying why.
- **Logo.** The logo is twice as big, its glow wider and stronger. The upper claw shows the project on screen, the lower claw your other projects; the o's of the word follow the claws, and the claws glow in turn. ⚙ Settings › Logo gains Glow width, Glow intensity and Logo size. A new pink "stopping" state shows a loop that runs but is set to stop: a stop flag, a stop after its program, or a pending Loopster upgrade.
- **Sticky table headers.** On every table, on the page, pinned or in a dialog, the header row stays in place while you scroll the rows, and a live update keeps your place.

### Changed

- New API routes: `/api/activity`, `/api/diff`, `/api/live`, `/api/live-history`, `/api/live-follow`, `/api/step-report`, `/api/step-reports` and `/api/warnings` (read), and `POST /api/owner-queue/seen`. `/api/snapshot` and `/api/config` carry the usage view and the usage warning level; `/api/platforms` rows carry `stop_pending`.
- New permissions: `view.work` and `view.live` (in the `viewer` preset), `queue.seen` and `policy.warn-usage-pct`.

## 4.4.0 — 2026-12-07

The web dashboard gets a new layout. The home page holds the status cards and one Charts panel; everything else opens in a dialog from a left panel, and any dialog can be pinned onto the home page. Charts explain themselves, cards open a details dialog, and finished steps, step details and logs get filters. The logo now shows the project on screen and your other projects apart, a loop you paused yourself is grey instead of red, the dashboard's monitoring of a project can be switched off, and the dependency map can show a whole project.

### Added

- **One Charts panel.** Every chart (progress, time, tokens and usage, models, quality, Timeline, Activity) is now in one panel, in groups with a group menu at the top. The detail cards keep their text and tables, with a "See chart ↑" link. The chips still hide or show a group.
- **Chart explanations.** Every chart has a caption, a "How to read" text and a "Right now" text that follows what you see: the project, the scope, the zoom range, hidden series, the time zone and the clock. View › Explanations sets how much shows: Off, Short (the default) or Full.
- **Card details.** Click a status or detail card, or press Enter on it, to open a dialog with its full tables, an explanation, tips and links to its charts, the step and the controls. Long lines in cards end in "…" and show in full on hover. Dialogs fill the screen on a phone, close with Escape or ✕, and update live without losing their place.
- **Step, Finished steps and Logs dialogs.** Finished steps, step details and the log list moved off the home page into dialogs. The Step dialog has the tabs Overview, PROGRESS entries, Commits and Log, and goes back to Finished steps. Open them from a step row, a state badge, a Timeline bar, the Current step card, a log line, or the new Logs button in the top bar, which counts new problems. Each dialog has its own link you can share.
- **Filters.** Finished steps, Logs, the Step dialog's tabs and the step tree have filters with "Clear all" and "showing N of M". Your browser remembers them, and the page link keeps them. The tree filter keeps the parents of matching steps, and the Logs filter can fetch entries older than those loaded.
- **Left panel and pins.** A left panel lists every section (step tree, Finished steps, Logs, each detail card, the current step, Problems, Projects, Chat, Docs) as a button that opens its dialog. Fold it to icons, or on a phone open it with ☰. Pin a dialog with 📌 to keep it on the home page with its tab, filters and scroll position; unpin it, or open it full size with ⤢. Pins and the panel's state are remembered in your browser and in the page link. A pinned current step follows the running step.
- **Logo per project.** The lobster's body shows the project on screen, and its claws the worst state of your other monitored projects; with no other project the claws match the body. The body now changes colour and glows too. Hover the logo to read both reasons. The hub and sessions pages show every project of this machine.
- **Paused state.** A loop you stopped or paused yourself, with steps left, is grey without a glow instead of red. Red stays for errors, limits, blocked steps and crashes. Red wins over amber, amber over grey, grey over purple.
- **Logo switches.** View › Logo gains a Paused row and "Show on the body" / "Show on the claws" switches for running, paused, usage at 90% or more, and stopped. Logo settings saved by 4.3 still load.
- **Project monitoring.** A Monitor switch per project (project picker, Projects section, hub card) turns the dashboard's reading of that project off or on. While it is off, the page and the server read nothing from that loop and leave it out of the logo, totals and charts; the loop keeps running and recording, and turning monitoring on shows everything recorded meanwhile. The switch needs a token with the new `view.monitor` permission (in the `operator` preset); the server keeps the setting for every viewer.
- **Dependency map scopes.** Choose Project (every finished, active and queued program, in lanes per phase you can fold), Phase, Topic or Step (one step, what it needs and what needs it). Large projects show up to 400 steps, with a message. A step inserted under another step gets one more border per level and a 🧩 with "inserted under <step>". When more than one phase shows, each topic gets its own colour-blind-safe colour and a legend, kept in Export SVG; the CSV export gains program and topic columns.

### Changed

- By default the home page shows only the status cards and the Charts panel. The Details panel is a row of small tiles that open their card dialogs.
- `/api/log` accepts `since`, `until` and `kind`; `/api/deps` accepts `scope`, `topic`, `step` and `limit` (without `scope` it answers as before); new `POST /api/monitor`.

## 4.3.0 — 2026-12-06

The web dashboard gets its look: the Loopster name and logo, a lobster whose claws glow to show how your loops are doing, and a View menu where you choose how the page looks. Every new setting is kept in your browser only, and its default keeps the page as it was, apart from the new name and logo.

### Added

- **Loopster brand.** The web page, the terminal dashboard, the status table, the `loop-status` report and the set-up banner now say "Loopster", with the author credit "by Hisham Al-Khalfawi". The web page shows the lobster logo, a favicon and a touch icon. Click the logo for the About box (version, author, licence). The terminal dashboard has a `?` help screen and `--version`.
- **The logo shows your loops' state.** On the main page the claws stay plain when nothing runs and nothing needs you, glow purple while a loop runs, amber when a plan usage window is at 90% or more, and red when a loop stopped with steps left, a usage or budget limit was reached, the loop waits on a blocked step, or the connection to the page was lost. Red wins over amber, amber over purple. The glow fades in and out (2 seconds each by default) and stays steady when you prefer reduced motion. Hover the logo, or use its ⓘ button, to read the reason. The hub and sessions pages show the logo without a state.
- **View menu.** A "View" button in the top bar opens a menu with: Theme (System, Light, Dark; System follows your computer and is applied before the page appears), Text size, Density, Clock (24 h or 12 h, used by every time on the page), Motion (also follows your computer's reduced-motion setting), Explanations (Off, Short, Full; the explanations themselves arrive in a later version), Chart colours (Default or Colour-blind safe), Status colours for finished, running, retry and halted steps, and "Reset view". On a phone the menu opens as a sheet.
- **Logo settings.** A "Logo" section in the View menu: for each state, the claw colour, the glow colour, glow on or off, and the fade-in and fade-out times (0.5 to 10 seconds); a "Same timing for every state" switch; a live preview of the four states; "Reset logo"; and an ⓘ tip on every control.

### Fixed

- A first-time `./setup.sh` on a machine without a saved configuration stopped with an error before it installed the `loop-kit` command.
- In dark mode the column picker of the "Phases, topics and steps" table stayed white.

## 4.2.0 — 2026-12-06

Steps can depend on each other, and a step that cannot go on no longer stops the whole loop: after 5 minutes it is set aside and the loop works on steps that do not need it. Every problem is now shown with its reason and what you can do about it, on the command line and on the web page. Programs can also carry a brief, projects can keep knowledge files, and each step shows how much of its time and tokens went into reading versus working. A program that uses none of the new parts runs as in 4.1, except that a step blocked for 5 minutes is now set aside (`LOOP_BLOCK_AFTER=0` turns this off).

### Added

- **Step dependencies.** The `after:` list in a step's tag now names what the step depends on, whatever `LOOP_PARALLEL` is. A step without `after:` or `par` still waits for every step before it. When a step gets stuck and is deferred, the steps that depend on it are deferred with it; when you un-defer it, they come back too. The plan checker warns about steps with no `after:` (skip-ahead cannot pass them), and the planner skill writes `after:` lists. `loop-kit deps` prints a program's steps with their dependencies and states, or the trees above and below one step.
- **Blocked steps and skip-ahead** (`LOOP_BLOCK_AFTER`, default `5m`; `0` = off). A step that has not been able to go on for that long (for example an environment fault whose check keeps failing) is set aside as blocked, and the loop runs the next step that does not depend on anything unfinished. A lost connection, a usage limit, a step waiting on its own background job and a slow but running worker never count as blocked. The blocked step's half-done files are kept on a git branch (`loop/parked/<id>`) and put back when it runs again. After every finished step the loop checks the blocked steps again and runs the first one that is fine. When only blocked steps and the steps that need them are left, the loop waits and says so; it never moves to the next program while a step is blocked.
- **Problems on the command line.** `steps status` and the status table start with a Problems section when something is wrong (blocked, held up, stuck, diagnosing, deferred, environment fault, lost connection, usage limit, crash, merge conflict, escalation), with the reason, what the loop does now, the next check and ready-to-paste commands. Steps carry labels such as `[blocked, parked]` or `[held up by S010]`. `loop-kit problems` lists every problem in full. The terminal dashboard shows a problems line.
- **New owner actions.** `retry-now` (check a blocked step now), `resolve` (its problem is fixed, run it again) and `skip` (set a step aside now, with a reason), next to `defer`, `undefer` and `note`. Each has its own permission, can be sent from the command line or the web page, and can be scheduled for a later time.
- **Problems on the web page.** A red or amber banner while a problem exists, a Problems panel with the details and action buttons, labels on step rows, and "Depends on" / "Holds up" in step details. Hub host cards show the number of problems, and the drill-down lists them.
- **Dependency map.** A "Dependencies" button (top bar, program panel, step details) opens the program's dependency graph: steps coloured by state, the blocked chain highlighted, click a step for its details, hide done steps, search, zoom and pan, a list view, and SVG or CSV export.
- **Alerts and notifications** for a blocked step, a step back from blocked, skipping ahead and waiting on blocked steps. Blocked and waiting-on-blocked are urgent and on by default.
- **Program briefs** (`LOOP_BRIEF`, default on). The planner can write one brief per program: a shared part and one part per topic, with everything that topic's steps need. A worker then reads its part instead of all the rules and context. When a source of the brief changes, the worker is told what changed. `new_program --brief <file>` installs it, `loop-kit brief` builds, checks and measures briefs, and the web page has a read-only "Brief" view.
- **Project knowledge files** (`LOOP_KNOWLEDGE`, default on). `loop/knowledge/` holds a map, facts and contracts of the project, built once with `loop-kit knowledge skeleton`. Briefs point to their sections, workers are told when a section is out of date, and a step that changes the project's structure updates them. They never leave the repository.
- **Reading and working time.** Each attempt records how much time and how many tokens went into reading (looking at files, searching, read-only commands) and into working (everything else). The "Phases, topics and steps" table has the columns Reading, Working, Read %, Read tokens and Work tokens for every step, topic, phase and the build, with a Columns picker and a "Reading & working" chip; step details show them per attempt. `loop_metrics.py rw-backfill` fills them in for earlier attempts whose session logs still exist.

### Changed

- `LOOP_NOTIFY_EVENTS` gains `blocked`, `skip_ahead`, `unblocked` and `waiting_blocked`; `blocked` and `waiting_blocked` are in its default list (notifications stay off by default).
- The scheduler (`schedule add`) also accepts `retry-now`, `resolve` and `skip` for a step.
- Loopster's own development loop now runs with lean workers (`LOOP_WORKER_*`).

### Fixed

- **The web dashboard no longer shows old data as live.** When the connection to `loop web` silently dies (an SSH tunnel drops, the laptop sleeps, the network changes), the page used to keep its green "live" dot and frozen numbers. The server now sends a small "ping" every 15 seconds. After 40 seconds without any message the dot turns red ("connection lost"), a banner at the top says how old the data is and when it was last updated (in the display time zone), the page reconnects by itself, and the banner has a Reload button. The banner goes away as soon as fresh data arrives. If the pings keep coming but the server stops reading the loop's status for more than 60 seconds, the dot turns amber ("status not updating"). "Updated … ago" next to the dot now counts from the server's last status check. Coming back to the tab or getting the network back reconnects at once. The hosts page (hub) gets the same warning.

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
