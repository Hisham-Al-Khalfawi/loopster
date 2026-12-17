# The loopster command

This page explains each subcommand of the `loopster` command: what it is for, how to run it on Linux / macOS and on Windows, an example and what you see. The examples use a made-up project in `~/projects/demo-shop`; your folders and numbers will differ.

Before you start: Loopster is installed on this machine ([Install](install.md)). For the options of one subcommand, run `loopster <subcommand> --help`.

Contents: [Run the command](#run-the-command) · [Machine commands](#machine-commands): [doctor](#doctor) · [capacity](#capacity) · [init](#init) · [new](#new) · [templates](#templates) · [demo](#demo) · [web](#web) · [hub](#hub) · [accounts](#accounts) · [prices](#prices) · [sessions](#sessions) · [cloud](#cloud) · [chat](#chat) · [token](#token) · [update](#update) · [uninstall](#uninstall) · [version](#version) · [Project commands](#project-commands): [start](#start) · [stop](#stop) · [status](#status) · [steps](#steps) · [problems](#problems) · [gate](#gate) · [deps](#deps) · [brief](#brief) · [knowledge](#knowledge) · [adopt](#adopt) · [pitfalls](#pitfalls) · [dashboard](#dashboard) · [controls](#controls) · [tiers](#tiers) · [schedule](#schedule) · [scheduler](#scheduler) · [notify](#notify) · [sandbox](#sandbox)

## Run the command

The command lives in the kit home. On Linux and macOS it is `~/.claude/loopster/bin/loopster`. On Windows it is `$HOME\.claude\loopster\bin\loopster.ps1`, run from PowerShell 7.

**Linux / macOS (bash)**

```bash
~/.claude/loopster/bin/loopster --help
export PATH="$HOME/.claude/loopster/bin:$PATH"   # optional: then type just `loopster`
```

**Windows (PowerShell 7)**

```powershell
& "$HOME\.claude\loopster\bin\loopster.ps1" --help
Set-Alias loopster "$HOME\.claude\loopster\bin\loopster.ps1"   # optional, for this window
```

The rest of this page writes just `loopster`. Every subcommand takes the same `--flags` on both systems.

There are two kinds of subcommand. Machine commands work on this computer as a whole. Project commands, such as `start`, `status` or `controls`, work on the git repository you are in, or on the one you name with `--repo <path>`.

`loopster --help` lists every subcommand with one line about it. `loopster <subcommand> --help` shows the options of the script it runs.

![The loopster --help output in a terminal: every subcommand with its options on the left and what it does on the right.](images/cli-help.png)

## Machine commands

### doctor

Checks that this machine has everything Loopster needs: the shell, git, Python, tmux, Claude Code and its sign-in, the settings file, the web port and the token files. Run it after installing, after an upgrade, or whenever something does not start.

```bash
loopster doctor
loopster doctor --repo ~/projects/demo-shop     # also check one project
```

```powershell
loopster doctor
loopster doctor --repo "$HOME\projects\demo-shop"
```

What you see: one line per check, then a total.

```text
ok    git: git 2.53.0
ok    python: Python 3.14.4
ok    claude sign-in: signed in (claude auth status)
ok    platforms: no platform found (pass --repo <path> to check one)
doctor: 0 FAIL, 0 warn, 17 checks
```

A `FAIL` line says what to do. `--json` prints the same checks for a script. `--needs <a,b>` checks only the prerequisites that some steps name in their tag.

![loopster doctor in a terminal: one line per check (shell, git, Python, Node, tmux, Claude Code, sign-in, the project, its settings, adoption, disk, web port), each marked ok, and the summary 0 FAIL, 0 warn, 18 checks.](images/cli-doctor.png)

### capacity

Shows how many more steps and heavy jobs this computer has room for right now, and what holds back more. It only looks: it starts and stops nothing. Use it when fewer steps run than you expect, or when a job waits.

```bash
loopster capacity
loopster capacity --json     # the same for a script
```

```powershell
loopster capacity
loopster capacity --json
```

What you see:

```text
Steps: 6 more fit now, then memory allows no more.
Heavy jobs: 1 more fits now, then memory allows no more.
Memory: 7.8 GB free of 15.1 GB. 3.0 GB stay free, 1.8 GB are set aside for running jobs.
Processors: 8, load 2.0 (no new start from 10), CPU pressure 12 % (no new start from 60 %).
Running: 6 steps, 0 heavy jobs. Waiting: none.
```

When jobs run or wait, one line for each follows. Run inside a project, the command also counts that project's own number. See [Parallel steps](parallel.md#see-how-many-fit-and-why-no-more) for every reason, and [Heavy jobs](heavy-jobs.md).

### init

Sets up a repository for Loopster with a short wizard. It can run `git init`, installs the `loopster/` folder and asks about the safety settings: sandbox, verification, notifications, start at boot and time zone.

```bash
loopster init ~/projects/demo-shop          # asks each question
loopster init ~/projects/demo-shop --yes    # takes the recommended answer for every question
```

```powershell
loopster init "$HOME\projects\demo-shop"
loopster init "$HOME\projects\demo-shop" --yes
```

What you see: each question with its recommended answer in brackets, then a summary of what was written. Each question also has an option, such as `--sandbox repo` or `--notify desktop`, so a script can answer it.

### new

Writes a steps file from a template, with your values filled in. With `--queue` it hands the file straight to the project's Loopster as a new phase.

```bash
loopster new --template feature --set GOAL="CSV export of orders" --out export-steps.md
loopster new --template bugfix-sweep --set GOAL="the open checkout bugs" --queue --repo ~/projects/demo-shop
```

```powershell
loopster new --template feature --set GOAL="CSV export of orders" --out export-steps.md
loopster new --template bugfix-sweep --set GOAL="the open checkout bugs" --queue --repo "$HOME\projects\demo-shop"
```

What you see: the path of the steps file it wrote. With `--queue`, also the plan checker's result and whether the phase was installed or queued. `--no-start` queues without starting the runner. More about phases: [Writing phases by hand](writing-programs.md).

### templates

Lists the templates that `loopster new` can use, or prints one with its placeholders. `templates check` fills each template with sample values and runs the plan checker on it.

```bash
loopster templates
loopster templates show feature
```

```powershell
loopster templates
loopster templates show feature
```

What you see:

```text
feature              5 steps  Feature: Plan, build, test and review one new feature.
bugfix-sweep         5 steps  Bug-fix sweep: Triage a list of bugs, then fix each with a failing test first.
refactor             6 steps  Refactor: Change the structure of code without changing what it does.
migration            8 steps  Migration: Move from one system, format or API to another in reversible steps.
docs                 5 steps  Documentation: Outline, write and check user documentation.
test-coverage        5 steps  Test coverage: Measure coverage and add tests, riskiest code first.
dependency-upgrade   5 steps  Dependency upgrade: Upgrade one dependency, one breaking change at a time.
research             5 steps  Research: Answer a question with sources, measurements and a recommendation.

Use: loopster templates show <name>   ·   loopster new --template <name> --set GOAL="…"
```

### demo

Starts the dashboards on made-up projects with a stand-in runner, so you can look around without Claude and without a real project. Nothing it does touches your projects.

```bash
loopster demo                  # open the address it prints; Ctrl+C ends the demo
loopster demo --port 8799
```

```powershell
loopster demo
loopster demo --port 8799
```

What you see: an address such as `http://127.0.0.1:8799/`. Open it in a browser: the demo projects run steps on their own. `loopster demo build` only writes the demo projects into a folder (`--out <folder>`).

### web

Runs the [web dashboard](web-dashboard.md), the browser view of every project on this machine. Without an action it runs in this terminal until you press Ctrl+C.

```bash
loopster web start           # in the background
loopster web token           # print the address with the write token again
loopster web status
loopster web stop
loopster web --read-only     # a view nobody can change anything from
```

```powershell
loopster web start
loopster web token
loopster web status
loopster web stop
```

What you see: `web start` prints an address like `http://127.0.0.1:8765/#token=…`. The part after `#token=` unlocks changes; keep it to yourself. Other people get a [scoped token](tokens.md) instead.

### hub

Shows the Loopster projects of other computers on your dashboard, over SSH. It is read-only, unless both sides allow control. The computers are listed in `hosts.conf` in the kit home.

```bash
loopster hub key                 # print the SSH key line to put on the other computer
loopster hub test                # try each computer in hosts.conf
loopster hub start               # start the web dashboard with the other computers in it
```

```powershell
loopster hub key
loopster hub test
loopster hub start
```

What you see: `hub test` prints one line per computer, with `ok` or the reason it failed. The key from `hub key --control` may also pause or resume the other computer's runners, if that computer allows it. More in [Tokens, the hub](tokens.md#tokens-and-the-hub).

### accounts

Lists the accounts of every agent Loopster may use, such as two Claude Code accounts, with the plan usage of each. The list is kept in `accounts.conf` in the kit home.

```bash
loopster accounts list
loopster accounts add work      # add an account labelled "work"
loopster accounts test          # check that each account signs in
loopster accounts remove work   # removes the entry, never the account's folder
```

```powershell
loopster accounts list
loopster accounts add work
loopster accounts test
```

What you see: one line per account with its label, its folder and how much of its plan it has used. The `accounts add` command also prints a line to paste into that account's Claude Code settings, so Loopster can read its usage.

### prices

Prints the price table Loopster uses to show what the steps would have cost at list price, per provider and model, in dollars per million tokens. It is not a bill: on a subscription you pay your plan.

```bash
loopster prices
loopster prices --json
```

```powershell
loopster prices
```

What you see:

```text
provider  model                         input   output   c.read  c.write  date       source
claude    claude-sonnet-4*                  3       15      0.3     3.75  2026-12-07 https://docs.claude.com/…
claude    claude-haiku-4-5*                 1        5      0.1     1.25  2026-12-07 https://docs.claude.com/…
```

`c.read` and `c.write` are the prices of cached input. Your own prices go in `prices.conf` in the kit home or in the `LOOPSTER_AGENT_PRICES` setting; they win over the built-in table.

### sessions

Lists the Claude Code sessions of every account: the ones you have open in a terminal, background sessions and Loopster's own workers. You can only look at interactive sessions and workers here.

```bash
loopster sessions
loopster sessions --account work --all     # one account, finished background sessions too
loopster sessions hooks install --account work
```

```powershell
loopster sessions
loopster sessions --account work --all
```

What you see: one block per account, then one line per session with its project, its state and how long ago it last did something. The `sessions hooks install` command adds hooks to that account's Claude Code settings, so the web dashboard shows the sessions' events live. The `hooks remove` command takes them out again.

### cloud

Keeps a list of your Claude Code cloud sessions (the ones on claude.ai/code) and sends them messages. Their status and replies are read on claude.ai.

```bash
loopster cloud new                      # create a cloud session for this project
loopster cloud add <session id or link> # add one you already have
loopster cloud list
loopster cloud send <id> "Please also update the changelog."
loopster cloud remove <id>              # removes it from the list; the session itself stays
```

```powershell
loopster cloud list
loopster cloud send <id> "Please also update the changelog."
```

What you see: `cloud list` prints each session with its id, project and link.

### chat

Sends one message from the terminal to a running piece of work in one project. The default target is a note under the next step, which the next worker reads. A background session or a cloud session can be a target too.

```bash
cd ~/projects/demo-shop
loopster chat targets                                  # what this project offers
loopster chat send "Use the existing CSV helper, do not add a library."
loopster chat send --target note:S004 "Keep the old column order."
loopster chat log
```

```powershell
Set-Location "$HOME\projects\demo-shop"
loopster chat targets
loopster chat send "Use the existing CSV helper, do not add a library."
loopster chat log
```

What you see: `chat send` says where the message went. `chat log` lists the last messages and whether each arrived. `--file <path>` reads a longer message from a file.

### token

Makes and manages scoped tokens for the web dashboard: tokens that can do only what you allow. Only the user who owns the kit can run it. The whole subject is on [Tokens and permissions](tokens.md).

```bash
loopster token catalog                                   # every permission and the presets
loopster token create --label "phone" --preset operator --expires 7d
loopster token list
loopster token revoke <id>
```

```powershell
loopster token catalog
loopster token create --label "phone" --preset operator --expires 7d
loopster token list
```

What you see: `token create` prints the new token's secret once; copy it then. `token list` shows each token's id, label, permissions, scope, dates and whether it still works.

### update

Installs the kit again from where it came from: the folder you first installed from, or a release file you give it. Your settings and projects are kept. Each project's `loopster/` folder is upgraded separately, with `install.sh`, when its runner is stopped.

```bash
loopster update
loopster update --from ~/Downloads/loopster-4.10.0.tar.gz
```

```powershell
loopster update
loopster update --from "$HOME\Downloads\loopster-4.10.0.zip"
```

What you see: the output of the setup script, ending with the new version. See also [Install, update](install.md).

### uninstall

Removes Loopster from this machine: the kit home, the skills and Loopster's part of your `CLAUDE.md`. It lists what goes and asks first. Each project's `loopster/` folder stays and keeps working on its own copy.

```bash
loopster uninstall
loopster uninstall --yes     # no questions
```

```powershell
loopster uninstall
loopster uninstall --yes
```

What you see: the list of what it removes, a question, then one line per removed item. It asks again before removing your settings file and the backups of `CLAUDE.md`.

### version

Prints the kit version on this machine. In a project, or with `--repo`, it also prints that project's Loopster version, and says when it is older than the kit.

```bash
loopster version --repo ~/projects/demo-shop
```

```powershell
loopster version --repo "$HOME\projects\demo-shop"
```

What you see:

```text
Loopster 4.10.0 (Hisham Al-Khalfawi)
/home/you/projects/demo-shop: Loopster 4.9.0  (older than the kit)
```

## Project commands

These commands work on one project: the git repository you are in, or the one you name with `--repo <path>`. The project needs Loopster installed in it ([Install Loopster into a project](install.md#install-loopster-into-a-project)). The `schedule` command takes `--project <path>` instead of `--repo`.

### start

Starts the project's runner in the background. The runner then works through the steps one fresh session at a time. It is safe to run at any time: when a runner is already active, nothing happens. It also clears a stop that you asked for earlier.

```bash
loopster start --repo ~/projects/demo-shop
```

```powershell
loopster start --repo "$HOME\projects\demo-shop"
```

What you see: one line saying the runner started, or that one is already running. Follow it with `loopster steps` or the [terminal dashboard](terminal-dashboard.md).

### stop

Asks the runner to stop after the step it is working on. The step finishes and is saved; nothing is cut off. The runner then stays stopped, also after a reboot, until you run `loopster start`.

```bash
loopster stop --repo ~/projects/demo-shop
```

```powershell
loopster stop --repo "$HOME\projects\demo-shop"
```

What you see:

```text
stop requested: the runner stops after the current step; it stays stopped until loopster start
```

The command takes no other option; `loopster stop --help` shows its usage and stops nothing. To stop the running step at once, use `loopster controls kill` ([Controls](controls.md)).

### status

Prints the detailed status table. It shows the steps done, expected and actual time, pace, tokens and cost, and the share of each model. It ends with the running step and the steps left, with a projected finish. Warnings come first, each with what to do.

```bash
loopster status --repo ~/projects/demo-shop
loopster status --repo ~/projects/demo-shop --json     # the same numbers for a script
```

```powershell
loopster status --repo "$HOME\projects\demo-shop"
```

What you see (the start of the table):

```text
**status · shop-export** · 2026-12-08 10:22 UTC · runner running

| Progress | Value |
|---|---|
| Steps done | 12 / 30 (40.0%) |
| Pace (expected ÷ actual) | 1.20x (20% faster than expected) |
```

See also [Metrics and calibration](concepts.md#metrics-and-calibration).

![loopster status in a terminal: problems and warnings at the top, then the tables of done steps, work per provider, model and account, plan usage, each finished step, the remaining steps and quality.](images/cli-status.png)

### steps

The short view: the steps finished, the step running now and the next steps. Use it for a quick look.

```bash
loopster steps --repo ~/projects/demo-shop
```

```powershell
loopster steps --repo "$HOME\projects\demo-shop"
```

What you see:

```text
- **Finished:** 12 / 30 (40%)
- **Running:** S013 — Export button on the orders page · opus · medium, attempt 1 · 4m of ~15m
- **Remaining:** 17 in this program after the running step
  - S014 — Admin page for exports (sonnet · high, ~12m, tests smart)
```

![loopster steps in a terminal: the problems at the top in red and yellow, then the finished steps in green with their provider, the remaining steps with their model, effort and expected time, and the deferred steps.](images/cli-steps.png)

### problems

Lists everything that holds the project up: blocked steps, waits for a usage limit or a broken service, stuck or set-aside steps, questions waiting for you. Each problem comes with the command that clears it.

```bash
loopster problems --repo ~/projects/demo-shop
```

```powershell
loopster problems --repo "$HOME\projects\demo-shop"
```

What you see: `No problems.`, or one block per problem with what happened and what you can do. `--json` prints the list for a script. See also [A step is stuck or keeps failing](troubleshooting.md#a-step-is-stuck-or-keeps-failing).

![loopster problems in a terminal: two blocked steps, a deferred step and a stage gate waiting for answers, each with since when, the reason, the steps it holds up and the commands that retry, resolve or defer it.](images/cli-problems.png)

### gate

Stage gates are points in a program where it asks you questions before a stage starts. The steps after a gate wait for your answers; other steps go on. This command lists the gates, shows a gate's questions and sends your answers.

```bash
loopster gate list --repo ~/projects/demo-shop
loopster gate show S020 --repo ~/projects/demo-shop
loopster gate answer S020 Q1=2 Q2="weekly" --other Q2 --repo ~/projects/demo-shop
```

```powershell
loopster gate list --repo "$HOME\projects\demo-shop"
loopster gate answer S020 Q1=2 --repo "$HOME\projects\demo-shop"
```

What you see: `gate list` gives each gate with its state. `gate show` prints the questions and their numbered options. `gate answer` confirms the answers and writes them under the steps they affect. An answer is an option number, the option's text, or your own text with `--other`. `--amend` changes an answer before the affected steps start.

![loopster gate list in a terminal: one open stage gate with 1 question, in the topic Checkout flow.](images/cli-gate-list.png)

### deps

Shows which steps a step waits for and which steps wait for it, with the state of each. Steps name what they wait for in their tag (`after:`). Without `--step` you get the whole program.

```bash
loopster deps --repo ~/projects/demo-shop --step S014
```

```powershell
loopster deps --repo "$HOME\projects\demo-shop" --step S014
```

What you see:

```text
S014  waiting — Admin page for exports
Depends on
  S013  running
Holds up (3 in all)
  S015  waiting
```

`--depth <n>` shows more levels, `--program <name>` a queued or archived program, `--json` the data for a script.

### brief

A brief is a short summary of the rules and files that one program needs, with a part for each topic. Workers read their part instead of every rules file, which saves time and tokens. This command builds, checks and reads briefs. Loopster runs most of it by itself; you need it mainly to look.

```bash
loopster brief topic S014 --repo ~/projects/demo-shop   # what the worker of S014 reads
loopster brief stale --repo ~/projects/demo-shop        # sources changed since the brief was written
loopster brief gain --repo ~/projects/demo-shop         # time and tokens with and without a brief
```

```powershell
loopster brief gain --repo "$HOME\projects\demo-shop"
```

What you see: the topic action prints the shared part, the step's topic part and any changed sources. The stale action lists the changed sources with their changed lines. The gain action compares turns, tokens and time per model with and without a brief. The other actions are `skeleton` (a brief to fill in), `check` and `stamp`. See also [Older projects are adopted automatically](concepts.md#older-projects-are-adopted-automatically).

![loopster brief gain in a terminal: for each model and effort, the finished first attempts without a brief and with one, and the change, which says not enough data while there are few runs.](images/cli-brief-gain.png)

### knowledge

Knowledge files are three short files in `loopster/knowledge/`: a map of the project's parts, facts such as the commands and settings, and the contracts such as routes and file formats. Workers look things up there before they search the code. This command checks and reads them.

```bash
loopster knowledge stale --repo ~/projects/demo-shop            # entries whose files changed
loopster knowledge section k-export --repo ~/projects/demo-shop # one entry
loopster knowledge check --repo ~/projects/demo-shop
```

```powershell
loopster knowledge stale --repo "$HOME\projects\demo-shop"
```

What you see: the stale action lists the entries whose source files changed since they were checked. The section action prints one entry. The check action reports format problems and ends with exit code 0 when there are none. The skeleton action writes the three files with placeholders, and the stamp action marks entries as checked.

![loopster knowledge stale in a terminal: 1 of 6 entries is stale because the file it describes, services/cart/cart.py, changed.](images/cli-knowledge-stale.png)

### adopt

Projects set up before briefs and knowledge files existed are adopted when their next program starts. Loopster adds the missing knowledge files and, for a large program, a step that writes its brief. This command shows what the next start will add.

```bash
loopster adopt plan --repo ~/projects/demo-shop
```

```powershell
loopster adopt plan --repo "$HOME\projects\demo-shop"
```

What you see: one line for the knowledge files and one for the brief, each with the reason.

```text
knowledge: needed (missing)
brief: needed (open-steps)
```

`knowledge-program` and `brief-step` print what adoption would add, so you can look at it first. To turn adoption off, see [Older projects (adoption)](configuration.md#older-projects-adoption).

![The adoption notice in a terminal: at the next phase start the missing knowledge files map.md, facts.md and contracts.md are written by a generated knowledge-files phase first; the active phase is not changed, and the command that turns it off.](images/cli-adopt-notice.png)

### pitfalls

When workers make the same mistake in three attempts and then find the fix, Loopster writes it down as a learned pitfall. Later workers read it and avoid the mistake. This command lists them and lets you drop one that is wrong.

```bash
loopster pitfalls list --repo ~/projects/demo-shop
loopster pitfalls drop k-pitfall-3 --reason "the build command changed" --repo ~/projects/demo-shop
```

```powershell
loopster pitfalls list --repo "$HOME\projects\demo-shop"
```

What you see: `list` gives each pitfall with the attempts that showed it. Nothing is printed when there are none. `candidates` lists mistakes seen fewer times. `apply` and `propose` are what the runner runs.

### dashboard

Opens the terminal dashboard: a still screen that redraws every second with the program, the running step, its clocks and the expected times. Press `?` in it for the keys and `q` to leave.

```bash
loopster dashboard --repo ~/projects/demo-shop
loopster dashboard --repo ~/projects/demo-shop --once    # print one screen and exit
```

```powershell
loopster dashboard --repo "$HOME\projects\demo-shop"
```

What you see: the live screen described on [Terminal dashboard](terminal-dashboard.md). `--pending` opens the list of steps still to run, and `--tz` sets the zone of the times.

![The terminal dashboard with the dark theme: program, step, totals and tokens sections with coloured figures, and the pending steps with their model, effort, expected time and state.](images/cli-dashboard-dark.png)

### controls

Shows and changes the project's settings, and sends requests to the runner: pause, kill the running step, retry, undo a step, upgrade. Every setting and request is on [Controls](controls.md).

```bash
loopster controls show --repo ~/projects/demo-shop
loopster controls explain LOOPSTER_TESTS --repo ~/projects/demo-shop
loopster controls pause --hours 2 --repo ~/projects/demo-shop
```

```powershell
loopster controls show --repo "$HOME\projects\demo-shop"
```

What you see: `show` prints each setting with its value and where the value comes from. `explain` describes one setting: what it does and when to change it. Every change is logged, and `controls undo` takes a change back.

![controls.py show in a terminal: every setting with where its value comes from (default or models.conf) and the value; settings with a label show the label first and the key after it.](images/cli-controls-show.png)

### tiers

A tier says how strong a step needs to be, from `t1` (simple) to `t6` (hardest). The tier map says which agent and model run each tier. This command shows and changes the map.

```bash
loopster tiers show --repo ~/projects/demo-shop
loopster tiers set t3 claude:sonnet-high --repo ~/projects/demo-shop
loopster tiers reset t3 --repo ~/projects/demo-shop
```

```powershell
loopster tiers show --repo "$HOME\projects\demo-shop"
```

What you see:

```text
t1 = haiku-low
t2 = sonnet-medium
t3 = sonnet-high
t4 = opus-medium
t5 = opus-high opus-xhigh
t6 = fable-high
LOOPSTER_VENDOR_POLICY=same-vendor-first  LOOPSTER_RUNG_TRIAL_VENDORS=0
```

When a tier names more than one model, the runner tries them in order. The last line shows the two settings that decide what happens when a tier lists [other AI agents](agents.md#tiers) too. See also [Choosing a rung](writing-programs.md#choosing-a-rung).

### schedule

Plans a control for later. It can pause or stop the runner at a time or after a step, or resume or start it at a time. It can also retry, resolve or skip a blocked step at a time. This command takes `--project <path>` instead of `--repo`.

```bash
loopster schedule add pause-at 22:00 --hours 8 --project ~/projects/demo-shop
loopster schedule add stop-after-step S020 --project ~/projects/demo-shop
loopster schedule list --project ~/projects/demo-shop
loopster schedule cancel <id> --project ~/projects/demo-shop
```

```powershell
loopster schedule add resume-at "2026-12-09 07:00" --project "$HOME\projects\demo-shop"
loopster schedule list --project "$HOME\projects\demo-shop"
```

What you see: `add` prints the new rule with its id. `list` shows the rules still waiting; `--all` also shows the ones that fired, failed or were cancelled. A rule that starts a stopped runner needs the machine scheduler (next section).

### scheduler

The machine scheduler is one small background process for the whole computer. It starts stopped runners when a `resume-at`, `start-at` or `resume-after` rule of `loopster schedule` is due. This is a machine command; it takes no `--repo`.

```bash
loopster scheduler start
loopster scheduler status
loopster scheduler boot on      # start it when the computer starts
```

```powershell
loopster scheduler start
loopster scheduler boot on      # start it when you log on (Task Scheduler)
```

What you see: `status` says whether it runs, whether it starts at boot, where its log is, and the waiting rules of each project.

```text
Machine scheduler: not running (start it with `loopster scheduler start`)
boot: off
```

### notify

Sends you a message when something needs you or a program finishes. The channels are ntfy, Telegram, e-mail, desktop notices and a webhook. This command sets a channel up, sends a test and shows which channels are on.

```bash
loopster notify setup ntfy --repo ~/projects/demo-shop
loopster notify test ntfy --repo ~/projects/demo-shop
loopster notify status --repo ~/projects/demo-shop
```

```powershell
loopster notify status --repo "$HOME\projects\demo-shop"
```

What you see: `setup` asks for the channel's details. `test` sends a test message. `status` prints one line per channel:

```text
ntfy: configured
telegram: not configured
email: not configured
```

### sandbox

The sandbox runs each worker in a container, so it can change only the project. This command builds the container image and checks that the sandbox works. The whole subject is on [Sandbox](sandbox.md).

```bash
loopster sandbox build --repo ~/projects/demo-shop
loopster sandbox check --repo ~/projects/demo-shop
```

```powershell
loopster sandbox check --repo "$HOME\projects\demo-shop"
```

What you see: `build` shows the image being built. `check` prints one line per check and what to do when one fails. If it cannot start, see [The sandbox cannot start](troubleshooting.md#the-sandbox-cannot-start).

Next: [Command line](cli.md)
