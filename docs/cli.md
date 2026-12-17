# Command line

This page lists every Loopster script and every flag, for using Loopster from a terminal without Claude Code: starting and stopping the [runner](glossary.md), handing it a [phase](glossary.md), the status views, the dashboards, the controls, autostart, setup, uninstall and the demo.

The first part shows the common tasks for Linux / macOS and for Windows. The [reference](#reference) at the end is generated from the scripts' own usage texts by `tools/gen_cli_ref.py`, so it always matches the version you have.

**Before you start**

- Loopster is installed on the machine ([Install](install.md)) and, for the per-project scripts, Loopster is installed in the repository (`install.sh` / `install.ps1`, below).
- Run the per-project scripts from the repository root (`<repo>`). Each project has its own copy in `<repo>/loopster/`.
- `<kit home>` is Loopster's install directory: `~/.claude/loopster` (Windows: `$HOME\.claude\loopster`), or `loopster` under `CLAUDE_CONFIG_DIR` when that is set.

## Where each command lives

| Command | Linux / macOS | Windows (PowerShell 7) | What it does |
|---|---|---|---|
| start | `loopster/start.sh` | `loopster\start.ps1` | Start the runner, stop it, status, controls, undo |
| new_program | `loopster/new_program.sh` | `loopster\new_program.ps1` | Check a steps file, then install or queue it as a phase |
| install | `<kit home>/install.sh` | `<kit home>\install.ps1` | Install or upgrade `loopster/` in a repository |
| status | `python3 loopster/status.py` | `python loopster\status.py` | The status tables (full view and short view) |
| dashboard | `python3 loopster/dashboard.py` | `python loopster\dashboard.py` | The [terminal dashboard](terminal-dashboard.md) |
| controls | `python3 loopster/controls.py` | `python loopster\controls.py` | Settings, runner actions and requests ([Controls](controls.md)) |
| web | `python3 <kit home>/web/server.py` | `python <kit home>\web\server.py` | The [web dashboard](web-dashboard.md) server |
| autostart | `loopster/autostart.sh` | `loopster\autostart.ps1` | Start Loopster at boot (cron) or at logon (Task Scheduler) ([Autostart](autostart.md)) |
| setup | `./setup.sh` | `.\setup.ps1` | Install or update Loopster on this machine |
| uninstall | `<kit home>/uninstall.sh` | `<kit home>\uninstall.ps1` | Remove Loopster from this machine |
| loopster | `<kit home>/bin/loopster` | `<kit home>\bin\loopster.ps1` | One command for all of these, machine and project tasks ([The loopster command](loopster-cli.md)) |
| demo | `<kit home>/bin/loopster demo` | `<kit home>\bin\loopster.ps1 demo` | Fictional projects and a stand-in runner, to try the dashboards |

On Windows, `python` can also be `py -3`; Loopster's own scripts look for Python in the order `LOOPSTER_PYTHON`, `py -3`, `python`, `python3` ([Install](install.md#windows)). The PowerShell scripts take PowerShell-style switches (`-Status`, `-NoStart`); `new_program.ps1` also accepts the bash spellings `--check` and `--no-start`. Python tools take the same `--flags` on every system.

`loopster/start.sh --help` and `loopster\start.ps1 -Help` print the usage text. Any other unknown option is refused with exit code 64 and starts nothing.

## Start, stop and check the runner

The runner starts in the background (a `tmux` session on Linux and macOS, a hidden process on Windows) and keeps going after you close the terminal. Starting when a runner is already active does nothing.

**Linux / macOS (bash)**

```bash
loopster/start.sh              # clear the stop flag and start the runner if it is not running
loopster/start.sh --status     # is a runner active, which phase and step, waits, deferred steps
loopster/start.sh --steps      # short view: steps finished, the running step, the remaining steps
loopster/start.sh --table      # full status table (time, tokens, pace, per model and effort)
loopster/start.sh --stop       # finish the current step, then stop; stays stopped until loopster/start.sh
```

**Windows (PowerShell 7)**

```powershell
.\loopster\start.ps1
.\loopster\start.ps1 -Status
.\loopster\start.ps1 -Steps
.\loopster\start.ps1 -Table
.\loopster\start.ps1 -Stop
```

`--table` and `-Table` pass further arguments to `status.py`, for example `--all-steps`, `--program <slug>` or `--json`.

## Hand a phase to Loopster

A phase is a steps file in the format of [Writing programs](writing-programs.md). Check it first; `new_program` then makes it the active phase (or queues it behind the running one) and starts the runner.

**Linux / macOS (bash)**

```bash
loopster/new_program.sh --check my-phase.md           # validate only; installs and queues nothing
loopster/new_program.sh csv-export my-phase.md        # install or queue it, then start the runner
loopster/new_program.sh csv-export my-phase.md --no-start
```

**Windows (PowerShell 7)**

```powershell
.\loopster\new_program.ps1 -Check my-phase.md
.\loopster\new_program.ps1 csv-export my-phase.md
.\loopster\new_program.ps1 csv-export my-phase.md -NoStart
```

## Install Loopster into a repository

The folder must be a git repository (`git init` is enough); install records its files in one commit. Installing again upgrades the scripts and keeps your tasks, progress, archive and `RULES.md`. It refuses while that repository's runner is active.

**Linux / macOS (bash)**

```bash
~/.claude/loopster/install.sh <repo>
```

**Windows (PowerShell 7)**

```powershell
pwsh -NoProfile -File "$HOME\.claude\loopster\install.ps1" <repo>
```

## Status and dashboards

**Linux / macOS (bash)**

```bash
python3 loopster/status.py --steps                       # the short view
python3 loopster/status.py --calibration                 # measured minutes and tokens per rung
python3 loopster/dashboard.py                            # live terminal dashboard (q quits)
python3 loopster/dashboard.py --once                     # one frame, then exit
python3 ~/.claude/loopster/web/server.py --start   # web dashboard in the background; prints the address
python3 ~/.claude/loopster/web/server.py --status  # exit 0 running, 3 stopped
python3 ~/.claude/loopster/web/server.py --stop
```

**Windows (PowerShell 7)**

```powershell
python loopster\status.py --steps
python loopster\status.py --calibration
python loopster\dashboard.py
python loopster\dashboard.py --once
python "$HOME\.claude\loopster\web\server.py" --start
python "$HOME\.claude\loopster\web\server.py" --status
python "$HOME\.claude\loopster\web\server.py" --stop
```

![loopster steps in a terminal: the problems at the top in red and yellow, then the finished steps in green with their provider, the remaining steps with their model, effort and expected time, and the deferred steps.](images/cli-steps.png)

![loopster status in a terminal: problems and warnings at the top, then the tables of done steps, work per provider, model and account, plan usage, each finished step, the remaining steps and quality.](images/cli-status.png)

## Controls

`controls.py` reads and changes the project's settings and queues requests that the runner applies between steps. Every key and request is on [Controls](controls.md).

**Linux / macOS (bash)**

```bash
python3 loopster/controls.py show                          # every setting, its value and where it comes from
python3 loopster/controls.py set LOOPSTER_VERIFY commands      # change one setting (validated)
python3 loopster/controls.py pause --hours 2               # no new step starts for two hours
python3 loopster/controls.py release                       # end the pause
python3 loopster/controls.py undo-plan --step S004         # dry run of undoing a done step
loopster/start.sh --undo S004 --reason "wrong approach"    # undo it: revert its commits, queue it again
```

**Windows (PowerShell 7)**

```powershell
python loopster\controls.py show
python loopster\controls.py set LOOPSTER_VERIFY commands
python loopster\controls.py pause --hours 2
python loopster\controls.py release
python loopster\controls.py undo-plan --step S004
.\loopster\start.ps1 -Undo S004 --reason "wrong approach"
```

![controls.py show in a terminal: every setting with where its value comes from (default or models.conf) and the value; settings with a label show the label first and the key after it.](images/cli-controls-show.png)

## What a step did or is doing

`status.py --step <id>` shows one step's work from Loopster's own records. Nothing is guessed and no AI is asked. It shows:

- the step's state, its tests level and what set that level;
- its progress entry: what it did, the check results, the decisions it took for you and its handoff;
- each try: the model and effort, minutes, tokens, and whether its session record was kept;
- the files its commits changed, the worker's final message and how the step went.

Add `--follow` for a step that is running. It prints the last 20 events, then each new one as it arrives. A new try shows as it starts. Press Ctrl+C to leave.

- `--tail N` prints the last N events first (`--tail all` prints every one).
- `--for SECS` leaves by itself after that many seconds. `--for 0` prints and leaves at once.
- `--full` adds each event's text, not only its one-line summary.

Passwords, keys and tokens in the records are masked. None of this needs the web token. Add `--json` for scripts, and `--program <slug>` for a step of a finished phase.

**Linux / macOS (bash)**

```bash
python3 loopster/status.py --step S027                     # what S027 did
python3 loopster/status.py --step S028 --follow            # what S028 is doing now (Ctrl+C leaves)
python3 loopster/status.py --step S028 --follow --tail 30 --for 0   # the last 30 events, then leave
python3 loopster/status.py --report S027                   # how S027 went
```

**Windows (PowerShell 7)**

```powershell
py -3 loopster\status.py --step S027
py -3 loopster\status.py --step S028 --follow
py -3 loopster\status.py --step S028 --follow --tail 30 --for 0
py -3 loopster\status.py --report S027
```

`--report <id>` answers "how did it go": a verdict (early, on time or late), the reasons, each try, the waits and where the time went. It is the same report as the How it went tab of the [web dashboard](web-dashboard.md#how-it-went). Add `--json` for the report as data.

![status.py --step for a finished step in a terminal: its state and Verify line, what it did, and how it went: late ×2.3 because the first attempt on opus-medium made no progress and the second on opus-high finished.](images/cli-step.png)

## Who did the work: providers, accounts and people

`loopster status` (and `status.py` without options) has four tables about who did the work:

| Table | One row per | Shows |
|---|---|---|
| Done by provider | AI company that ran the steps (`claude`, `openai`, `local` …) | tries, steps, Success %, Retry %, time, tokens, cost, reading share |
| Done by provider · model · effort | model and effort level | the same, plus the share of tokens and cost and the usual context size |
| Done by account | sign-in account that ran the steps | its provider, then the same figures |
| Done by person | the person who queued the phase or sent a control | the same figures, plus the number of controls they sent |

**Success %** is the share of tries that finished their step. **Retry %** is the share of finished steps that needed more than one try. **Cost** is what the tokens would cost at the company's list prices, not a bill. `n/a` means no price is known, and `*` means some tries had no price. A person is the user who queued the phase (the `Queued-by:` line of the steps file) or who sent a control. The [Overview](overview.md) page shows the same figures across all your projects.

`status.py --json` prints every figure as data. Besides the step lists and totals, it has the keys `providers`, `accounts` and `people`, with one object per table row. The key `rungs` has one object per model and effort: its provider, tries, steps done, time, tokens and cost. Scripts should read these keys, not the printed tables.

## Explain a setting

`controls.py explain <name>` prints the help of one setting, runner action, request, preset or policy: what it does, its values and its default. A setting with a plain name shows that name first and its key after it, for example `Live screen (LOOPSTER_LIVE_VIEW) — setting (Runner)`. `controls.py show --hints` lists every setting with a one-line explanation under each. Scripts should match the key, not the start of the row.

**Linux / macOS (bash)**

```bash
python3 loopster/controls.py explain LOOPSTER_LIVE_VIEW
python3 loopster/controls.py show --hints
```

**Windows (PowerShell 7)**

```powershell
py -3 loopster\controls.py explain LOOPSTER_LIVE_VIEW
py -3 loopster\controls.py show --hints
```

The text is the same as the ⓘ tips of the web dashboard and the [Controls](controls.md) reference.

![controls.py explain LOOPSTER_LIVE_VIEW in a terminal: the setting's label and group, what it does, when to use it, its effect, default, allowed values, an example and a caution.](images/cli-controls-explain.png)

## Answer stage gate questions

A stage gate is a step that holds questions for a later stage of a phase. Loopster asks them when it reaches that stage ([Writing programs](writing-programs.md#stage-gates)). You can answer from the terminal:

1. `controls.py gate list` lists the gates: open, answered ahead, coming up, answered, or answered with the defaults. Each line ends with its state mark and shows the time left before Loopster takes the recommended answers.
2. `controls.py gate show <id>` prints one gate's questions with their numbered options. The recommended option is marked.
3. `controls.py gate answer <id> Q1=2 Q2=1` sends your answers by option number. For your own text, write `Q1="semicolon" --other Q1`.

You see a line saying the answers were applied, or handed to the runner, which applies them between steps. Questions you leave out stay open. To change an answer before the steps it affects have started, add `--amend`.

**Linux / macOS (bash)**

```bash
python3 loopster/controls.py gate list
python3 loopster/controls.py gate show S010
python3 loopster/controls.py gate answer S010 Q1=2 Q2=1
```

**Windows (PowerShell 7)**

```powershell
py -3 loopster\controls.py gate list
py -3 loopster\controls.py gate show S010
py -3 loopster\controls.py gate answer S010 Q1=2 Q2=1
```

If something goes wrong: `gate answer --amend` refuses once an affected step has started, and says which. A gate in a phase needs Loopster 4.7 or newer in that project. The Questions panel of the [web dashboard](web-dashboard.md) and the `loopster questions` request in [Claude Code](claude-code.md#stage-gate-questions) do the same.

![loopster gate list in a terminal: one open stage gate with 1 question, in the topic Checkout flow.](images/cli-gate-list.png)

## Autostart, setup, uninstall and demo

**Linux / macOS (bash)**

```bash
loopster/autostart.sh enable          # cron: start at boot, check every 5 minutes
loopster/autostart.sh status
./setup.sh --dry-run              # in the unpacked release: show what setup would write
./setup.sh                        # install or update, then run the self-test
~/.claude/loopster/uninstall.sh   # lists what goes and asks first
~/.claude/loopster/bin/loopster demo --port 8799
```

**Windows (PowerShell 7)**

```powershell
.\loopster\autostart.ps1 enable       # Task Scheduler: start at logon, check every 5 minutes
.\loopster\autostart.ps1 status
.\setup.ps1 -DryRun
.\setup.ps1
& "$HOME\.claude\loopster\uninstall.ps1"
& "$HOME\.claude\loopster\bin\loopster.ps1" demo --port 8799
```

## Exit codes

Every command exits 0 on success. The other codes:

| Command | Code | Meaning |
|---|---|---|
| start | 1 | the stop flag could not be written, or another start holds the start lock |
| start | 2 | `--undo` / `-Undo` without a step id |
| start | 64 | unknown option (nothing is started) |
| start | other | `--table`, `--steps`, `--controls` and `--undo` return the code of `status.py` or `controls.py` |
| new_program | 64 | wrong arguments |
| new_program | 65 | the steps file is not valid: bad slug, no `## Context loading`, no unchecked steps, duplicate ids, a step without `Verify:`, a rung not on the ladder, or a [plan checker](plan-checker.md) error |
| new_program | 66 | the steps file does not exist |
| install | 2 | not a git repository, or the home folder or the file-system root |
| install | 3 | `loopster/` exists and is not a Loopster folder |
| install | 4 | a runner is active or a start is in progress in that repository |
| controls.py | 1, 2, 3 | refused change, bad value or argument, or a request that cannot be applied (for example an undo the plan refuses); the message says which |
| server.py | 3 | `--status`: the server is not running |
| autostart | 1 | the crontab or the scheduled task could not be read or written |
| autostart | 2 | the repository path cannot be used in cron or a task (it contains `'`, `%`, `"` or a newline) |
| autostart | 3 | no `crontab` command (Linux / macOS), no Task Scheduler (`autostart.ps1` outside Windows) |
| autostart | 64 | wrong arguments |
| setup | 64 | wrong arguments (`--repo` without a directory) |
| setup | other | a failed self-test or copy returns its own non-zero code |
| runner | 7 | the runner stopped because of the stop flag (`--stop`) |

## Reference

Each tool's usage text, exactly as the tool prints it or as it stands at the top of the script. Regenerate this part with `python3 tools/gen_cli_ref.py` after changing a script; `python3 tools/gen_cli_ref.py --check` fails when it is out of date or when a flag is missing from this page.

<!-- gen_cli_ref:begin (generated by tools/gen_cli_ref.py; do not edit by hand) -->

### start: start, stop and inspect the runner

Usage text at the top of `kit/start.sh`:

```text
Start loopster/runner.sh detached (tmux session if tmux exists, else loopster/detach.sh).
Safe to call any time: does nothing when a runner is already active (it picks up queued
programs by itself).

  loopster/start.sh            clear the stop flag, then start if not running
  loopster/start.sh --status   print whether a runner is active, the active program/step and progress, the
                           stop flag, autostart, deferred steps, the current wait, the owner-queue line
                           count and an interrupted step
  loopster/start.sh --table    the full status table (loopster/status.py: build, done, current and remaining; time,
                           tokens, pace, per model · effort). Options go to status.py: --all-steps,
                           --program SLUG, --build PREFIX, --json
  loopster/start.sh --steps    the short view (loopster/status.py --steps): steps finished, the running step, the
                           remaining steps (first 10; --all-steps lists every one)
  loopster/start.sh --controls every control with its effective value and source (loopster/controls.py show;
                           --json for the machine form)
  loopster/start.sh --undo ID [--force] [--reason TEXT]
                           undo a done step (loopster/controls.py request undo-step): revert its commits as one
                           commit and queue it again; loopster/controls.py undo-plan --step ID shows the dry run
  loopster/start.sh --stop     set the stop flag: the runner finishes the current step, then exits (code 7);
                           the flag stays set (the watchdog and new_program.sh start nothing) until a
                           plain loopster/start.sh clears it
  loopster/start.sh --help     this text (any other option is refused with exit 64)
LOOPSTER_FROM_WATCHDOG=1 loopster/start.sh: never clears the flag; starts nothing while it is set, nor while a kit
upgrade is in progress (loopster/.state/upgrade-pending younger than 15 min; loopster/upgrade_helper.sh restarts).
```

Usage text at the top of `kit/win/start.ps1`:

```text
Start loopster/runner.ps1 detached and hidden (kit 4.0): the counterpart of loopster/start.sh.
Safe to call any time: does nothing when a runner is already active (it picks up queued programs by itself).

  loopster/start.ps1             clear the stop flag, then start if not running
  loopster/start.ps1 -Status     whether a runner is active, the active program/step and progress, the stop flag,
                             autostart, deferred steps, the current wait, the owner-queue line count, an
                             interrupted step, and how to watch the log
  loopster/start.ps1 -Table      the full status table (loopster/status.py; further arguments go to status.py:
                             --all-steps, --program SLUG, --build PREFIX, --json)
  loopster/start.ps1 -Steps      the short view (loopster/status.py --steps)
  loopster/start.ps1 -Controls   every control with its effective value and source (loopster/controls.py show)
  loopster/start.ps1 -Undo ID [-Force] [--reason TEXT]
                             undo a done step (loopster/controls.py request undo-step): revert its commits as one
                             commit and queue it again; loopster/controls.py undo-plan --step ID shows the dry run
  loopster/start.ps1 -Stop       set the stop flag: the runner finishes the current step, then exits (code 7); the
                             flag stays set until a plain loopster/start.ps1 clears it
  loopster/start.ps1 -Help       this text (an unknown argument without a mode is refused with exit 64)
$env:LOOPSTER_FROM_WATCHDOG = '1': never clears the flag; starts nothing while it is set, nor while a kit upgrade
is in progress (loopster/.state/upgrade-pending younger than 15 min).

Windows: the runner is created through CIM Win32_Process.Create (not a child of this shell, so it outlives the
terminal and the Claude Code session), hidden, with its output in loopster/.state/runner.out. A CIM child does not
inherit this environment, so loopster/.state/start-env carries PATH and the loop settings (KEY=value lines).
Linux/macOS (tests): setsid. ASCII only.
```

### new_program: hand a phase to Loopster

Usage text at the top of `kit/new_program.sh`:

```text
Hand a new program (a steps file) to the autonomous loop, then make sure the runner is going.

  loopster/new_program.sh <slug> <steps-file> [--no-start] [--brief <file>]
  loopster/new_program.sh --check <steps-file> [--brief <file>]     (kit 3.7: validate only; installs and queues nothing)

<slug>        kebab-case program name (archive folder name, commit messages)
<steps-file>  markdown in the loopster/TASKS.template.md format (header + `- [ ] **S001** …` steps)

No active program (or the active one is finished): the file becomes loopster/TASKS.md with a fresh
loopster/PROGRESS.md, committed. Otherwise it is queued in loopster/queue/ and starts automatically
when the programs before it finish. Then loopster/start.sh runs unless --no-start.
--brief <file> (kit 4.2): the program's brief, checked by loopster/engine/brief.py check; it goes
to loopster/briefs/<slug>.md (queued: loopster/queue/briefs/<slug>.md) and a `Brief:` line into the TASKS header.
```

Usage text at the top of `kit/win/new_program.ps1`:

```text
Hand a new program (a steps file) to the autonomous loop, then make sure the runner is going (kit 4.0):
the counterpart of loopster/new_program.sh, with the same messages and exit codes.

  loopster/new_program.ps1 <slug> <steps-file> [-NoStart] [-Brief <file>]
  loopster/new_program.ps1 -Check <steps-file> [-Brief <file>]      (validate only; installs and queues nothing)

No active program (or the active one is finished): the file becomes loopster/TASKS.md with a fresh
loopster/PROGRESS.md, committed. Otherwise it is queued in loopster/queue/ and starts automatically when the programs
before it finish. Then loopster/start.ps1 runs unless -NoStart. The bash spellings --check, --no-start and --brief
work too. -Brief <file> (kit 4.2): the program's brief, checked by loopster/engine/brief.py check; it goes
to loopster/briefs/<slug>.md (queued: loopster/queue/briefs/<slug>.md) and a `Brief:` line into the TASKS header.
ASCII only.
```

### install: put Loopster into a repository

Usage text at the top of `kit/install.sh`:

```text
Install (or upgrade) the autonomous loop kit into a git repository's loopster/ directory.

  ~/.claude/loopster/install.sh [dir]     dir defaults to the current directory

Copies the generic scripts/prompt/templates (overwriting older kit copies = upgrade), creates
loopster/RULES.md from the template only when it is missing (the first program's first step fills its
project-specific section), adds the runtime files to .gitignore, and commits exactly those paths.
Never ships or overwrites loopster/on_boot.sh / on_boot.ps1 (platform-owned hooks of the watchdog's boot run).
Also copies the PowerShell set (kit 4.0) and adds `loopster/** text eol=lf` to .gitattributes.
Refuses while a runner is active in that repo, outside a git repo, in $HOME or /, and when loopster/
already exists for something else.
```

Usage text at the top of `kit/win/install.ps1`:

```text
Install (or upgrade) the autonomous loop kit into a git repository's loopster/ directory (kit 4.0):
the counterpart of install.sh.

  pwsh -NoProfile -File <kit home>\install.ps1 [dir]     dir defaults to the current directory

Same rules as install.sh: copies the kit files (the bash and Python set AND the PowerShell set, so one loopster/
serves every OS; older kit copies are overwritten = upgrade) through a staging folder, creates loopster/RULES.md
and loopster/models.conf only when missing, adds the runtime lines to .gitignore and `loopster/** text eol=lf`
to .gitattributes (`loopster/** text eol=lf`, after a `# loopster` comment line), stages the .sh/.py files executable (git update-index --chmod=+x: core.fileMode is false on
Windows) and commits exactly those paths. Never ships or overwrites loopster/on_boot.ps1 or loopster/on_boot.sh.
Refuses (exit 2) outside a git repo, in the home folder or a drive root; (exit 3) when loopster/ exists for
something else; (exit 4) while a runner is active or a start is in progress. ASCII only.
```

### status.py: the status tables

Usage text at the top of `kit/status.py`:

```text
Loopster status table (kit 3.0). Prints Markdown for the active program of this platform's Loopster.

  python3 loopster/status.py                 active program (or the last archived one when nothing is active)
  python3 loopster/status.py --program SLUG  an archived program
  python3 loopster/status.py --json          the same numbers as JSON
  python3 loopster/status.py --build PREFIX  the build: archived programs whose slug starts with PREFIX (default: the
                                         active slug up to and including its first "-"; '' = none), the active
                                         program and every queued program
  python3 loopster/status.py --all-steps      every done step (default: the last 15 rows)
  python3 loopster/status.py --steps         the short view: steps finished, the running step, the remaining steps
                                         (first 10; with --all-steps every one)
  python3 loopster/status.py --calibration   measured minutes, tokens and turns per finished step by rung (median,
                                         75th percentile) over this project's whole history; with --json a list
  python3 loopster/status.py --report ID     how step ID went: verdict, reasons, attempts, waits, where
                                         the time went; with --json the report as JSON
  python3 loopster/status.py --step ID       what step ID did or is doing: state, tests level and its
                                         source, PROGRESS fields (Did, Verify results, Decisions, Handoff), attempts,
                                         files changed by its commits, final message and how it went; --json as JSON
  python3 loopster/status.py --step ID --follow [--tail N|all] [--for SECS] [--full]
                                         the step's live feed (Ctrl+C to leave): its last N events (default 20), then
                                         each new one as it arrives, a new attempt included; --for leaves after SECS
                                         (0 = print and leave); --full adds each event's text. Credentials masked.
  python3 loopster/status.py --loop DIR      read the Loopster folder DIR instead of this script's own folder (read-only)
```

### dashboard.py: the terminal dashboard

`dashboard.py --help`:

```text
usage: dashboard.py [-h] [--version] [--repo REPO] [--prefix PREFIX] [--data-every DATA_EVERY]
                    [--once] [--pending] [--color {auto,always,never}] [--theme {auto,dark,light}]
                    [--tz TZ]

Loopster: live monitor of a repository's Loopster. Press ? in the live screen for the keys. By
Hisham Al-Khalfawi.

options:
  -h, --help            show this help message and exit
  --version             show program's version number and exit
  --repo REPO           repository with loopster/ (default: this loopster/'s repository, else the
                        current git repository)
  --prefix PREFIX       build prefix (default: the one loopster/status.py reports)
  --data-every DATA_EVERY
                        seconds between reads of loopster/status.py
  --once                print one frame and exit
  --pending             start in (with --once: print) the pending-steps view
  --color, --colour {auto,always,never}
                        colour: auto (only on a terminal; NO_COLOR turns it off, FORCE_COLOR on),
                        always or never
  --theme {auto,dark,light}
                        screen colours: dark or auto (today's colours), light (darker colours for
                        white backgrounds)
  --tz TZ               zone of shown times: local, a zone name, +3, +05:30 or hours (default: the
                        machine's LOOPSTER_TZ, else the system zone)
```

### controls.py: settings, runner actions and requests

`controls.py --help`:

```text
usage: controls.py [-h] [--loop-dir LOOP_DIR] [--source {web,cli,hub}] [--actor G_ACTOR]
                   get|set|unset|reset|undo|log|preset|show|explain|env|rung|window-next|override|request|apply|undo-plan|request-cancel|whatif|policy|resume|stop-after-program|pause|release|kill|upgrade|schedule ...

Loopster controls: owner settings in loopster/.state/controls.json (overlay). Precedence: default
< env < models.conf < overlay.

positional arguments:
  get|set|unset|reset|undo|log|preset|show|explain|env|rung|window-next|override|request|apply|undo-plan|request-cancel|whatif|policy|resume|stop-after-program|pause|release|kill|upgrade|schedule
    resume              before loopster/start.sh: refused during a kit upgrade; drops stop-after-
                        program
    stop-after-program  stop the runner once this program is archived
    pause               hold the runner (no new step starts) until a time, for N hours or until
                        released
    release             end a pause
    kill                kill the running step now
    upgrade             install the newer machine kit at the next step or program boundary
    schedule            pause, stop, resume or start the runner at a time or after a step, or
                        retry, resolve or skip a blocked step at a time: add|list|cancel|due
                        (schedule --help)
    get                 print the effective value of KEY
    set                 set KEY to VALUE in the overlay (validated)
    unset               remove KEY from the overlay
    reset               clear every overlay value (rung overrides are kept)
    show                every key with its effective value and source
    explain             the help record of a setting key, runner action, request, preset or policy
                        key
    undo                revert the last overlay change not yet undone
    log                 the last audit lines of loopster/.state/controls.log
    preset              list|apply NAME|save NAME|delete NAME
    env                 KEY=VALUE lines for the runner (raw values, catalogue keys only)
    request             queue an owner action on loopster/TASKS.md, then apply it unless a runner
                        is active (it applies it between attempts)
    gate                stage gates (questions asked when a stage starts): list | show <id> |
                        answer <id> Q1=<n|text> …
    draft               program editor drafts in loopster/.state/drafts/: list | get ID | save
                        FILE (JSON; no id = new) | delete ID
    override            rung or tests override for a pending step, phase or program:
                        set|list|clear
    tiers               the tier map loopster/tiers.conf: show | set <tier> <candidate>… | reset
                        [<tier>] (validated, audited, next attempt)
    apply               apply pending requests (needs the Loopster lock; busy = left for the
                        runner)
    window-next         0 when now is inside a run window (or none is set), else the epoch of the
                        next window start (effective LOOPSTER_RUN_WINDOWS / LOOPSTER_RUN_TZ)
    rung                the model policy for one attempt: base=, planned=, rung=, top=, fallback=,
                        up= and log= lines for runner.sh choose_rung
    whatif              projected remaining time, tokens, cost and finish with proposed settings
                        (JSON file: values, unset, preset, overrides); writes nothing
    undo-plan           dry run of request undo-step: the commits and files it reverts, refusals
                        and the warnings --force overrides
    request-cancel      cancel a pending request
    policy              machine policy (LOOPSTER_POLICY, default <kit home>/policy.json): show |
                        set KEY VALUE… | set --object JSON | unset KEY | log | runner

options:
  -h, --help            show this help message and exit
  --loop-dir LOOP_DIR   the platform's loopster/ directory
  --source {web,cli,hub}
                        audit source of every change this call makes (default cli; hub = a remote
                        control request from the hub)
  --actor G_ACTOR       audit actor (default the OS user; the web server passes web:<6 hex>)
```

`controls.py get --help`:

```text
usage: controls.py get [-h] key

positional arguments:
  key

options:
  -h, --help  show this help message and exit
```

`controls.py set --help`:

```text
usage: controls.py set [-h] key value

positional arguments:
  key
  value

options:
  -h, --help  show this help message and exit
```

`controls.py unset --help`:

```text
usage: controls.py unset [-h] key

positional arguments:
  key

options:
  -h, --help  show this help message and exit
```

`controls.py reset --help`:

```text
usage: controls.py reset [-h]

options:
  -h, --help  show this help message and exit
```

`controls.py undo --help`:

```text
usage: controls.py undo [-h]

options:
  -h, --help  show this help message and exit
```

`controls.py log --help`:

```text
usage: controls.py log [-h] [--n N] [--json]

options:
  -h, --help  show this help message and exit
  --n N
  --json
```

`controls.py preset --help`:

```text
usage: controls.py preset [-h] [--json] {list,apply,save,delete} [name]

positional arguments:
  {list,apply,save,delete}
  name

options:
  -h, --help            show this help message and exit
  --json
```

`controls.py show --help`:

```text
usage: controls.py show [-h] [--json] [--full] [--hints]

options:
  -h, --help  show this help message and exit
  --json
  --full      with --json: catalogue, state, requests, audit, presets
  --hints     a one-line explanation under each setting
```

`controls.py explain --help`:

```text
usage: controls.py explain [-h] name

positional arguments:
  name

options:
  -h, --help  show this help message and exit
```

`controls.py env --help`:

```text
usage: controls.py env [-h]

options:
  -h, --help  show this help message and exit
```

`controls.py rung --help`:

```text
usage: controls.py rung [-h] [--program PROGRAM] [--step STEP] [--tag TAG] [--trial TRIAL]
                        [--counted COUNTED] [--last LAST] [--diagnosed DIAGNOSED]
                        [--fable-blocked FABLE_BLOCKED] [--up UP]

options:
  -h, --help            show this help message and exit
  --program PROGRAM
  --step STEP
  --tag TAG             rule 1: the step's tag rung, else LOOPSTER_DEFAULT_RUNG
  --trial TRIAL         the step's trial arm (shifted shifts one allowed rung down)
  --counted COUNTED
  --last LAST
  --diagnosed DIAGNOSED
  --fable-blocked FABLE_BLOCKED
  --up UP               also print up=: where an escalation from this rung goes
```

`controls.py window-next --help`:

```text
usage: controls.py window-next [-h] [--windows WINDOWS] [--tz TZ] [--now NOW]

options:
  -h, --help         show this help message and exit
  --windows WINDOWS  windows to read instead of the effective LOOPSTER_RUN_WINDOWS
  --tz TZ            zone to read instead of the effective LOOPSTER_RUN_TZ
  --now NOW          epoch to evaluate (default: now)
```

`controls.py override --help`:

```text
usage: controls.py override [-h] [--program PROGRAM] [--target TARGET] [--rung [RUNG]]
                            [--tests [TESTS]] [--all] [--json]
                            {set,list,clear}

positional arguments:
  {set,list,clear}

options:
  -h, --help         show this help message and exit
  --program PROGRAM
  --target TARGET    step id (S012), phase/topic id (T3) or, --tests only, the program slug
  --rung [RUNG]      set: the rung; clear: a bare --rung clears only the rung override
  --tests [TESTS]    set: the tests level (full, smart, changed, fast, off); clear: a bare --tests
                     clears only the tests override
  --all              clear: every override (of --rung or --tests only)
  --json             list: JSON {rung, tests}
```

`controls.py request --help`:

```text
usage: controls.py request [-h] [--step STEP] [--order ORDER [ORDER ...]] [--entry ENTRY]
                           [--slug SLUG] [--keys KEYS [KEYS ...]] [--sha256 SHA256] [--context]
                           [--text TEXT] [--text-file TEXT_FILE] [--reason REASON] [--force]
                           [--answer Q1=<n|text>] [--other Q1] [--amend] [--via {web,cli,chat}]
                           [--source {web,cli}] [--actor ACTOR] [--no-apply] [--json]
                           {note,append-step,defer,undefer,undo-step,gate-answer,queue-reorder,queue-hold,queue-release,queue-remove,queue-restore,queue-program,queue-edit,save-defaults,retry-now,resolve,skip}

positional arguments:
  {note,append-step,defer,undefer,undo-step,gate-answer,queue-reorder,queue-hold,queue-release,queue-remove,queue-restore,queue-program,queue-edit,save-defaults,retry-now,resolve,skip}

options:
  -h, --help            show this help message and exit
  --step STEP           step id (note, defer, undefer, retry-now, resolve, skip)
  --order ORDER [ORDER ...]
                        queue-reorder: every queued entry, in the new order
  --entry ENTRY         queue-hold|release|remove|restore: the queue file name
  --slug SLUG           queue-program: the new program's slug (steps via --text/--text-file/stdin)
  --keys KEYS [KEYS ...]
                        save-defaults: only these overlay keys (default: all)
  --sha256 SHA256       queue-edit: SHA-256 of the queued file the new text was based on
  --context             note: at the end of '## Context loading'
  --text TEXT           note or step text (else --text-file, else stdin)
  --text-file TEXT_FILE
  --reason REASON       defer, undo-step, resolve, skip: why (at most 200 characters)
  --force               undo-step: override the refusals for later steps on the same files and
                        done inserted steps
  --answer Q1=<n|text>  gate-answer: one answer (repeat for more questions)
  --other Q1            gate-answer: this question's answer is your own text, not an option
  --amend               gate-answer: change an answer already applied
  --via {web,cli,chat}  gate-answer: where the answer came from (default: the source)
  --source {web,cli}
  --actor ACTOR
  --no-apply            only queue it
  --json
```

`controls.py apply --help`:

```text
usage: controls.py apply [-h] [--as-runner] [--json]

options:
  -h, --help   show this help message and exit
  --as-runner  called by runner.sh, which holds the Loopster lock
  --json
```

`controls.py undo-plan --help`:

```text
usage: controls.py undo-plan [-h] --step STEP [--json]

options:
  -h, --help   show this help message and exit
  --step STEP
  --json
```

`controls.py request-cancel --help`:

```text
usage: controls.py request-cancel [-h] --id ID [--source {web,cli}]

options:
  -h, --help          show this help message and exit
  --id ID
  --source {web,cli}
```

`controls.py whatif --help`:

```text
usage: controls.py whatif [-h] --json FILE

options:
  -h, --help   show this help message and exit
  --json FILE  the proposal file ('-' = stdin)
```

`controls.py policy --help`:

```text
usage: controls.py policy [-h] [--object OBJECT] [--platform PLATFORM] [--n N]
                          [--source {web,cli}] [--json]
                          {show,set,unset,log,runner} [key] [values ...]

positional arguments:
  {show,set,unset,log,runner}
  key                   max_active_workers | priority | plan_guard.weekly | plan_guard.five_hour |
                        remote_control (off|view|actions|full) | channel (off|on) | warn_usage_pct
                        (50-99, default 90) | warn_load_per_cpu | warn_cpu_pressure_pct |
                        warn_cpu_busy_pct | warn_free_memory_pct | warn_free_disk_gb |
                        keep_free_memory_gb | start_max_load_per_cpu
  values                set: the value (priority: platform ids, best first; none = empty)

options:
  -h, --help            show this help message and exit
  --object OBJECT       set: a partial policy object; null removes a key
  --platform PLATFORM   runner: this platform's id (<basename>-<path hash>)
  --n N
  --source {web,cli}
  --json
```

`controls.py resume --help`:

```text
usage: controls.py resume [-h]

options:
  -h, --help  show this help message and exit
```

`controls.py stop-after-program --help`:

```text
usage: controls.py stop-after-program [-h] [--program PROGRAM] [--cancel] [--stay]

options:
  -h, --help         show this help message and exit
  --program PROGRAM  the active program's slug, or current
  --cancel
  --stay             stay stopped: set the stop flag when the program ends, so the watchdog does
                     not restart it
```

`controls.py pause --help`:

```text
usage: controls.py pause [-h] [--until UNTIL] [--hours HOURS] [--indefinite] [--reason REASON]

options:
  -h, --help       show this help message and exit
  --until UNTIL    ISO 8601 with a zone, or an epoch (at most 30 days ahead)
  --hours HOURS    0.25-720
  --indefinite
  --reason REASON
```

`controls.py release --help`:

```text
usage: controls.py release [-h]

options:
  -h, --help  show this help message and exit
```

`controls.py kill --help`:

```text
usage: controls.py kill [-h] --mode {retry,escalate,defer,stop} --step STEP

options:
  -h, --help            show this help message and exit
  --mode {retry,escalate,defer,stop}
  --step STEP           the running step's id (confirmation)
```

`controls.py upgrade --help`:

```text
usage: controls.py upgrade [-h] [--at {step,program}] [--cancel]

options:
  -h, --help           show this help message and exit
  --at {step,program}
  --cancel
```

`controls.py schedule --help`:

```text
usage: controls.py schedule [-h] add|list|cancel|due ...

Scheduled controls: pause, stop, resume or start the runner later; retry, resolve or skip a
blocked step at a time.

positional arguments:
  add|list|cancel|due
    add                add a rule: pause-at | pause-after-step | stop-after-step | resume-at |
                       start-at | resume-after | retry-now | resolve | skip
    list               pending rules (--all: also fired, failed, cancelled, expired, missed)
    cancel             cancel a pending rule (or --all)
    due                the due rules (runner and tests); --fire fires them

options:
  -h, --help           show this help message and exit
```

### server.py: the web dashboard server

`server.py --help`:

```text
usage: server.py [-h] [--port PORT] [--root ROOT] [--start | --stop | --status | --token]
                 [--read-only] [--hub [HOSTS_CONF]] [--dump [SCOPE ...]] [--remote-action]
                 [--user ACCOUNT]

Loopster web dashboard (127.0.0.1 only; writes need the token).

options:
  -h, --help          show this help message and exit
  --port PORT
  --root ROOT         platform repository root (repeatable; default: discovery)
  --start             run detached (tmux session loopster-web; Windows: a detached process)
  --stop              end the detached server
  --status            say whether it runs (exit 3 = stopped)
  --token             print the URL with the write token again
  --read-only         no write route at all, no token
  --hub [HOSTS_CONF]  also show other machines' projects read-only over SSH (default <kit
                      home>/hosts.conf)
  --dump [SCOPE ...]  print one JSON dump and exit: summary (default) or platform <id>; read by a
                      hub over SSH
  --remote-action     run one hub control request read from stdin and exit (the control key's
                      forced command)
  --user ACCOUNT      with --dump or --remote-action: refuse to run under any other account than
                      this one
```

### autostart: start Loopster at boot or logon

Usage text at the top of `kit/autostart.sh`:

```text
Start this repository's loop at boot and keep it running (kit 3.0): manage this repo's lines in
the user crontab. A platform opts in; install.sh never enables it.

  loopster/autostart.sh enable    add (or refresh) our two cron lines and write loopster/.state/env:
                                @reboot     → loopster/watchdog.sh --boot (after 60 s)
                                every 5 min → loopster/watchdog.sh
  loopster/autostart.sh disable   remove our cron lines (loopster/.state/env stays; it is harmless)
  loopster/autostart.sh status    print `autostart: enabled|disabled` and our lines

Our lines end with `# loopster <path hash> <repo path>`; a line is ours only when hash AND exact
path match, so another platform's lines and every other line stay byte for byte. Idempotent. Lines with the
4.x tag `# loop-kit <hash> <path>` count as ours too until 5.0 (enable replaces them, disable removes them).  # names: old
loopster/.state/env holds only PATH (directories of claude, git, tmux, python3, node, flock, timeout,
then the enabling shell's PATH, then the system dirs; prepended to the PATH of whoever sources it)
and HOME: cron has a minimal environment. Never a secret.
Exit: 0 ok, 2 repo path unusable in cron (contains ', % or a newline), 3 no crontab command,
1 crontab could not be read or written, 64 usage. LOOPSTER_CRONTAB_BIN overrides the command (tests).
```

Usage text at the top of `kit/win/autostart.ps1`:

```text
Start this repository's loop at logon and keep it running (kit 4.0): the counterpart of
autostart.sh, with Task Scheduler instead of crontab. A platform opts in; install.ps1 never enables it.

  loopster/autostart.ps1 enable    write (or refresh) our task \loopster\<runner name> and loopster/.state/start-env:
                                 at logon of this user (after 60 s) and every 5 minutes -> loopster/watchdog.ps1
  loopster/autostart.ps1 disable   remove our task (loopster/.state/start-env stays; it is harmless)
  loopster/autostart.ps1 status    print `autostart: enabled|disabled` and our task's triggers

Ours = the exact task path and name AND a description equal to the repository path; every other task stays
untouched. The 4.x task \loop-kit\loop-<name>-<hash> with our description counts as ours until 5.0: enable  # names: old
replaces it, disable removes it, status reports it. One action serves both triggers: the watchdog runs loopster/on_boot.ps1 once per boot. The task runs only
while the user is logged on (no stored password); a machine that must run loops with nobody logged on uses WSL2
or a task with stored credentials (documented, not automated).
Exit: 0 ok, 2 repo path unusable in a task (contains " or a newline), 3 no Task Scheduler, 1 the task could not
be read or written, 64 usage. LOOPSTER_SCHTASKS_FAKE=<dir> replaces Task Scheduler with JSON files (tests). ASCII only.
```

### setup: install Loopster on this machine

Usage text at the top of `setup.sh`:

```text
Install or update Loopster for Claude Code on THIS machine, from this repository or an unpacked bundle.

  ./setup.sh               install/update ~/.claude (or $CLAUDE_CONFIG_DIR), then run the kit self-test
  ./setup.sh --no-test     skip the self-test
  ./setup.sh --repo DIR    also install/upgrade the kit in a project repository (repeatable; refused while its runner runs)
  ./setup.sh --dry-run     write nothing: print the config.env it would write and the CLAUDE.md block diff
  ./setup.sh --from-plugin everything except the skills, which the Claude Code plugin provides (run by /loopster:setup)

Writes: <claude home>/loopster/ (kit, the Windows .ps1 set, uninstall.sh/.ps1, web/ dashboard with its chart module charts.js + VERSION), <claude home>/skills/loopster-program/ and skills/loopster-status/ (plus the old-name redirect skills until 5.0), and the
block between <!-- loopster:begin --> and <!-- loopster:end --> (an older Loopster block is replaced) in <claude home>/CLAUDE.md (everything else in that
file is kept; a backup is written first). Idempotent. Remove it all with uninstall.sh (Windows: install with setup.ps1, remove with uninstall.ps1). Nothing here is specific to one machine, user or project.
Machine config (kit 4.0): <claude home>/loopster/config.env is never overwritten. An upgrade from a 3.x kit
that has none gets one (mode 0600) holding only the 3.x defaults that 4.0 changes; a fresh install gets none.
Kit home (4.9): LOOPSTER_HOME (or its old name), else <claude home>/loopster. An old
kit home folder from before 4.9 is moved there once and left as a link (the old path works until Loopster 5.0).
```

Usage text at the top of `setup.ps1`:

```text
Install or update Loopster for Claude Code on THIS machine (PowerShell 7: Windows, also Linux/macOS),
from this repository or an unpacked bundle. Linux/macOS users normally run setup.sh; both install the same files.

  pwsh -NoProfile -File setup.ps1               install/update %USERPROFILE%\.claude (or $env:CLAUDE_CONFIG_DIR), then run the self-test
  pwsh -NoProfile -File setup.ps1 -NoTest       skip the self-test
  pwsh -NoProfile -File setup.ps1 -Repo DIR     also install/upgrade the kit in a project repository (repeatable: -Repo A,B)
  pwsh -NoProfile -File setup.ps1 -DryRun       write nothing: print the config.env it would write and the CLAUDE.md block diff
  pwsh -NoProfile -File setup.ps1 -FromPlugin   everything except the skills, which the Claude Code plugin provides (/loopster:setup)

Writes: <claude home>\loopster\ (the bash/Python kit, the .ps1 set flat beside it, uninstall.sh/.ps1, web\ dashboard,
VERSION), <claude home>\skills\loopster-program\ and skills\loopster-status\ (and the old-name redirect skills until 5.0), and the block between
<!-- loopster:begin --> and <!-- loopster:end --> (an older Loopster block is replaced) in <claude home>\CLAUDE.md (everything else in that file is kept; a backup is written first).
Idempotent. Remove it all with uninstall.ps1. Nothing here is specific to one machine, user or project.
Machine config: <claude home>\loopster\config.env is never overwritten. When it is missing, setup writes one with the
3.x defaults that 4.0 changes (upgrade from 3.x only) and, on Windows, LOOPSTER_PYTHON = the Python it resolved.
```

### uninstall: remove Loopster from this machine

Usage text at the top of `uninstall.sh`:

```text
Remove Loopster from THIS machine (Linux, macOS; Windows: uninstall.ps1).

  ./uninstall.sh          list what goes, ask, then remove it
  ./uninstall.sh --yes    remove without asking (also the kit's CLAUDE.md backups and config.env)

Removes: <claude home>/loopster/ (kit, its old-path link, web dashboard, config.env), <claude home>/skills/loopster-program/,
skills/loopster-status/ and the old-name redirect skills, and the block between <!-- loopster:begin --> and <!-- loopster:end --> in
<claude home>/CLAUDE.md (everything else in that file is kept; the file is removed only when setup created it and
nothing else is left). <claude home> = $CLAUDE_CONFIG_DIR or ~/.claude.
Keeps: every project's loopster/ folder (its runner, tasks, progress and autostart entry keep working on their own copy).
Asks separately before removing config.env (your settings) and the CLAUDE.md.bak-loopster-* backups (and those of older kits).
```

Usage text at the top of `uninstall.ps1`:

```text
Remove Loopster from THIS machine (PowerShell 7: Windows, also Linux/macOS; bash: uninstall.sh).

  pwsh -NoProfile -File uninstall.ps1          list what goes, ask, then remove it
  pwsh -NoProfile -File uninstall.ps1 -Yes     remove without asking (also the kit's CLAUDE.md backups and config.env)

Removes: <claude home>\loopster\ (kit, its old-path link, web dashboard, config.env), <claude home>\skills\loopster-program\,
skills\loopster-status\ and the old-name redirect skills, and the block between <!-- loopster:begin --> and <!-- loopster:end --> in <claude home>\CLAUDE.md
(everything else in that file is kept; the file is removed only when setup created it and nothing else is left).
<claude home> = $env:CLAUDE_CONFIG_DIR or %USERPROFILE%\.claude.
Keeps: every project's loopster\ folder (its runner, tasks, progress and scheduled task keep working on their own copy).
Asks separately before removing config.env (your settings) and the CLAUDE.md.bak-loopster-* backups (and those of older kits).
```

### loopster: the Loopster command (bash `loopster`, PowerShell `loopster.ps1`; the old name `loop-kit` works until 5.0)

`cli.py --help`:

```text
usage: loopster <subcommand> [args…]

Platform subcommands work on the git repository you are in, or the one given with --repo <path>.

Subcommands:
  doctor [--json] [--needs <a,b>]                                    check this machine for what Loopster needs (or only those step prerequisites)
  capacity [--json]                                                  how many more steps and heavy jobs this computer has room for now, and why no more
  init [<repo>] [--yes …]                                            set up a repository for Loopster (wizard)
  new [--template <t>] [--set K=V …] [--out <f>] [--queue]           write a steps file from a template
  templates [show <t>]                                               list the templates, or print one
  demo [--port 8799] [build]                                         try the dashboards on fictional demo platforms
  web [start|stop|status|token] [--read-only]                        the web dashboard (foreground without an action)
  hub key [--control]|test|start [<hosts.conf>]|allow|forget         other machines' Loopster projects over SSH; on a machine, `allow` lets a hub in and `forget` takes it off again
  accounts list|add|remove|test [<label>]                            accounts of every agent and their plan usage
  prices [--json]                                                    the price table per provider and model (built-in, prices.conf, LOOPSTER_AGENT_PRICES)
  sessions [hooks install|remove] [--account <a>] [--json]           Claude Code sessions of every account (view); hooks: live events
  cloud new|add|list|send|remove                                     Claude Code cloud sessions on claude.ai/code
  chat send|targets|log [--project <path>]                           a message to a Loopster step, a background or cloud session of one project
  token create|list|show|revoke|revoke-all|catalog                   scoped tokens for loopster web (admin): create, list, revoke; the permission catalogue
  start [--repo <path>]                                              start the platform's runner
  stop [--repo <path>]                                               stop the runner after the current step
  status [--repo <path>] [--json]                                    the detailed status table
  steps [--repo <path>]                                              the short view: done, running and remaining steps
  problems [--repo <path>] [--json]                                  every problem of this project's Loopster (blocked, waits, stuck, deferred …) with the owner's commands
  gate list|show <id>|answer <id> Q1=<n> … [--repo <path>]           stage gates: the questions a program asks at a stage, and your answers
  deps [--repo <path>] [--step <id>] [--json]                        step dependencies with their states (--program, --depth: see deps --help)
  brief skeleton|check|stale|topic|stamp|gain [--repo <path>]        program briefs: build, check, stale sources, what a step reads (see brief --help)
  knowledge skeleton|check|stale|section|stamp [--repo <path>]       project knowledge files: build, check, stale entries, read a section (see knowledge --help)
  adopt plan|knowledge-program|brief-step [--repo <path>]            adopting older projects: what the next program start adds (knowledge files, a brief-writing step)
  pitfalls list|candidates|apply|drop|propose [--repo <path>]        learned pitfalls: mistakes Loopster saw in 3 attempts and the fix that worked (see pitfalls --help)
  dashboard [--repo <path>] [--once]                                 the terminal dashboard
  controls <args> [--repo <path>]                                    show or change settings, send requests
  tiers show|set <tier> <candidate>…|reset [<tier>] [--repo <path>]  the tier map: which agents and models run each tier (same as controls tiers)
  schedule add|list|cancel|due [--project <path>]                    pause, stop, resume or start the runner at a time or after a step
  scheduler start|stop|status|boot on|off                            the machine scheduler: starts stopped runners for scheduled resume and start rules
  notify setup|test|status [<channel>]                               notification channels
  sandbox build|check [--repo <path>]                                the worker sandbox: container image and checks
  update [--from <folder|tarball>]                                   reinstall the kit from its source or a release
  uninstall [--yes]                                                  remove the kit from this machine (asks first)
  version [--repo <path>]                                            the kit version and this platform's Loopster version

loopster <subcommand> --help shows the options of the script it runs.
```

### demo: try the dashboards without Claude

Usage text at the top of `kit/demo/make_demo.py`:

```text
Loopster demo: fictional platforms for trying the dashboards without Claude.

  python3 make_demo.py [--out DIR] [--state mid|editor|hub] [--now T] [--version V]
                                                                  build the demo platforms, print where they are
  python3 make_demo.py run --loop DIR/acme-shop/loopster [--interval S] [--steps N]
                                                                  stand-in runner: finishes a step every S seconds
  python3 make_demo.py serve [--out DIR] [--port 8799] [--interval S] [--version V] [--state S]
                                                                  build, start the stand-in runner and open
                                                                  `loopster web --read-only` on the demo (Ctrl+C ends both)
```

`make_demo.py build --help`:

```text
usage: make_demo.py build [-h] [--out OUT] [--state STATE] [--now NOW] [--version VERSION]

Loopster demo: fictional platforms for trying the dashboards without Claude.

options:
  -h, --help         show this help message and exit
  --out OUT          folder for the demo platforms (default: a new temporary folder)
  --state STATE      demo state: mid, editor, hub
  --now NOW          the demo's clock: epoch seconds or ISO 8601 UTC (default $LOOPSTER_DEMO_NOW,
                     else now)
  --version VERSION  kit version the demo shows (default: the kit's VERSION)
```

`make_demo.py run --help`:

```text
usage: make_demo.py run [-h] --loop LOOP [--interval INTERVAL] [--steps STEPS]

Loopster demo: fictional platforms for trying the dashboards without Claude.

options:
  -h, --help           show this help message and exit
  --loop LOOP          the demo platform's Loopster folder
  --interval INTERVAL  seconds per step (default 5)
  --steps STEPS        stop after this many steps
```

`make_demo.py serve --help`:

```text
usage: make_demo.py serve [-h] [--out OUT] [--port PORT] [--interval INTERVAL] [--version VERSION]
                          [--state STATE]

Loopster demo: fictional platforms for trying the dashboards without Claude.

options:
  -h, --help           show this help message and exit
  --out OUT            folder for the demo platforms (default: a new temporary folder)
  --port PORT
  --interval INTERVAL
  --version VERSION    kit version the demo shows (default: the kit's VERSION)
  --state STATE        demo state: mid, editor, hub
```

<!-- gen_cli_ref:end -->

Next: [Claude Code](claude-code.md) · [Controls](controls.md) · [Configuration](configuration.md) · [Troubleshooting](troubleshooting.md)
