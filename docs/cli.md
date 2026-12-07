# Command line

This page lists every Loopster script and every flag, for using the loop from a terminal without Claude Code: starting and stopping the [runner](glossary.md), handing it a [phase](glossary.md), the status views, the dashboards, the controls, autostart, setup, uninstall and the demo.

The first part shows the common tasks for Linux / macOS and for Windows. The [reference](#reference) at the end is generated from the scripts' own usage texts by `tools/gen_cli_ref.py`, so it always matches the version you have.

**Before you start**

- Loopster is installed on the machine ([Install](install.md)) and, for the per-project scripts, a loop is installed in the repository (`install.sh` / `install.ps1`, below).
- Run the per-project scripts from the repository root (`<repo>`). Each project has its own copy in `<repo>/loop/`.
- `<kit home>` is Loopster's install directory: `~/.claude/loop-kit` (Windows: `$HOME\.claude\loop-kit`), or `loop-kit` under `CLAUDE_CONFIG_DIR` when that is set.

## Where each command lives

| Command | Linux / macOS | Windows (PowerShell 7) | What it does |
|---|---|---|---|
| start | `loop/start.sh` | `loop\start.ps1` | Start the runner, stop it, status, controls, undo |
| new_program | `loop/new_program.sh` | `loop\new_program.ps1` | Check a steps file, then install or queue it as a phase |
| install | `<kit home>/install.sh` | `<kit home>\install.ps1` | Install or upgrade `loop/` in a repository |
| status | `python3 loop/status.py` | `python loop\status.py` | The status tables (full view and short view) |
| dashboard | `python3 loop/dashboard.py` | `python loop\dashboard.py` | The [terminal dashboard](terminal-dashboard.md) |
| controls | `python3 loop/controls.py` | `python loop\controls.py` | Settings, runner actions and requests ([Controls](controls.md)) |
| web | `python3 <kit home>/web/loop_web.py` | `python <kit home>\web\loop_web.py` | The [web dashboard](web-dashboard.md) server |
| autostart | `loop/autostart.sh` | `loop\autostart.ps1` | Start the loop at boot (cron) or at logon (Task Scheduler) ([Autostart](autostart.md)) |
| setup | `./setup.sh` | `.\setup.ps1` | Install or update Loopster on this machine |
| uninstall | `<kit home>/uninstall.sh` | `<kit home>\uninstall.ps1` | Remove Loopster from this machine |
| demo | `<kit home>/bin/loop-kit demo` | `<kit home>\bin\loop-kit.ps1 demo` | Fictional projects and a stand-in runner, to try the dashboards |

On Windows, `python` can also be `py -3`; Loopster's own scripts look for Python in the order `LOOP_PYTHON`, `py -3`, `python`, `python3` ([Install](install.md#windows)). The PowerShell scripts take PowerShell-style switches (`-Status`, `-NoStart`); `new_program.ps1` also accepts the bash spellings `--check` and `--no-start`. Python tools take the same `--flags` on every system.

`loop/start.sh --help` and `loop\start.ps1 -Help` print the usage text. Any other unknown option is refused with exit code 64 and starts nothing.

## Start, stop and check the runner

The runner starts in the background (a `tmux` session on Linux and macOS, a hidden process on Windows) and keeps going after you close the terminal. Starting when a runner is already active does nothing.

**Linux / macOS (bash)**

```bash
loop/start.sh              # clear the stop flag and start the runner if it is not running
loop/start.sh --status     # is a runner active, which phase and step, waits, deferred steps
loop/start.sh --steps      # short view: steps finished, the running step, the remaining steps
loop/start.sh --table      # full status table (time, tokens, pace, per model and effort)
loop/start.sh --stop       # finish the current step, then stop; stays stopped until loop/start.sh
```

**Windows (PowerShell 7)**

```powershell
.\loop\start.ps1
.\loop\start.ps1 -Status
.\loop\start.ps1 -Steps
.\loop\start.ps1 -Table
.\loop\start.ps1 -Stop
```

`--table` and `-Table` pass further arguments to `status.py`, for example `--all-steps`, `--program <slug>` or `--json`.

## Hand a phase to the loop

A phase is a steps file in the format of [Writing programs](writing-programs.md). Check it first; `new_program` then makes it the active phase (or queues it behind the running one) and starts the runner.

**Linux / macOS (bash)**

```bash
loop/new_program.sh --check my-phase.md           # validate only; installs and queues nothing
loop/new_program.sh csv-export my-phase.md        # install or queue it, then start the runner
loop/new_program.sh csv-export my-phase.md --no-start
```

**Windows (PowerShell 7)**

```powershell
.\loop\new_program.ps1 -Check my-phase.md
.\loop\new_program.ps1 csv-export my-phase.md
.\loop\new_program.ps1 csv-export my-phase.md -NoStart
```

## Install the loop into a repository

The repository must be a git repository with at least one commit. Installing again upgrades the scripts and keeps your tasks, progress, archive and `RULES.md`. It refuses while that repository's runner is active.

**Linux / macOS (bash)**

```bash
~/.claude/loop-kit/install.sh <repo>
```

**Windows (PowerShell 7)**

```powershell
pwsh -NoProfile -File "$HOME\.claude\loop-kit\install.ps1" <repo>
```

## Status and dashboards

**Linux / macOS (bash)**

```bash
python3 loop/status.py --steps                       # the short view
python3 loop/status.py --calibration                 # measured minutes and tokens per rung
python3 loop/dashboard.py                            # live terminal dashboard (q quits)
python3 loop/dashboard.py --once                     # one frame, then exit
python3 ~/.claude/loop-kit/web/loop_web.py --start   # web dashboard in the background; prints the address
python3 ~/.claude/loop-kit/web/loop_web.py --status  # exit 0 running, 3 stopped
python3 ~/.claude/loop-kit/web/loop_web.py --stop
```

**Windows (PowerShell 7)**

```powershell
python loop\status.py --steps
python loop\status.py --calibration
python loop\dashboard.py
python loop\dashboard.py --once
python "$HOME\.claude\loop-kit\web\loop_web.py" --start
python "$HOME\.claude\loop-kit\web\loop_web.py" --status
python "$HOME\.claude\loop-kit\web\loop_web.py" --stop
```

## Controls

`controls.py` reads and changes the loop's settings and queues requests that the runner applies between steps. Every key and request is on [Controls](controls.md).

**Linux / macOS (bash)**

```bash
python3 loop/controls.py show                          # every setting, its value and where it comes from
python3 loop/controls.py set LOOP_VERIFY commands      # change one setting (validated)
python3 loop/controls.py pause --hours 2               # no new step starts for two hours
python3 loop/controls.py release                       # end the pause
python3 loop/controls.py undo-plan --step S004         # dry run of undoing a done step
loop/start.sh --undo S004 --reason "wrong approach"    # undo it: revert its commits, queue it again
```

**Windows (PowerShell 7)**

```powershell
python loop\controls.py show
python loop\controls.py set LOOP_VERIFY commands
python loop\controls.py pause --hours 2
python loop\controls.py release
python loop\controls.py undo-plan --step S004
.\loop\start.ps1 -Undo S004 --reason "wrong approach"
```

## Autostart, setup, uninstall and demo

**Linux / macOS (bash)**

```bash
loop/autostart.sh enable          # cron: start at boot, check every 5 minutes
loop/autostart.sh status
./setup.sh --dry-run              # in the unpacked release: show what setup would write
./setup.sh                        # install or update, then run the self-test
~/.claude/loop-kit/uninstall.sh   # lists what goes and asks first
~/.claude/loop-kit/bin/loop-kit demo --port 8799
```

**Windows (PowerShell 7)**

```powershell
.\loop\autostart.ps1 enable       # Task Scheduler: start at logon, check every 5 minutes
.\loop\autostart.ps1 status
.\setup.ps1 -DryRun
.\setup.ps1
& "$HOME\.claude\loop-kit\uninstall.ps1"
& "$HOME\.claude\loop-kit\bin\loop-kit.ps1" demo --port 8799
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
| install | 3 | `loop/` exists and is not a Loopster loop |
| install | 4 | a runner is active or a start is in progress in that repository |
| controls.py | 1, 2, 3 | refused change, bad value or argument, or a request that cannot be applied (for example an undo the plan refuses); the message says which |
| loop_web.py | 3 | `--status`: the server is not running |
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
Start loop/run_loop.sh detached (tmux session if tmux exists, else loop/detach.sh).
Safe to call any time: does nothing when a runner is already active (it picks up queued
programs by itself).

  loop/start.sh            clear the stop flag, then start if not running
  loop/start.sh --status   print whether a runner is active, the active program/step and progress, the
                           stop flag, autostart, deferred steps, the current wait, the owner-queue line
                           count and an interrupted step
  loop/start.sh --table    the full status table (loop/status.py: build, done, current and remaining; time,
                           tokens, pace, per model · effort). Options go to status.py: --all-steps,
                           --program SLUG, --build PREFIX, --json
  loop/start.sh --steps    the short view (loop/status.py --steps): steps finished, the running step, the
                           remaining steps (first 10; --all-steps lists every one)
  loop/start.sh --controls every control with its effective value and source (loop/controls.py show;
                           --json for the machine form)
  loop/start.sh --undo ID [--force] [--reason TEXT]
                           undo a done step (loop/controls.py request undo-step): revert its commits as one
                           commit and queue it again; loop/controls.py undo-plan --step ID shows the dry run
  loop/start.sh --stop     set the stop flag: the runner finishes the current step, then exits (code 7);
                           the flag stays set (the watchdog and new_program.sh start nothing) until a
                           plain loop/start.sh clears it
  loop/start.sh --help     this text (any other option is refused with exit 64)
LOOP_FROM_WATCHDOG=1 loop/start.sh: never clears the flag; starts nothing while it is set, nor while a kit
upgrade is in progress (loop/.state/upgrade-pending younger than 15 min; loop/upgrade_helper.sh restarts).
```

Usage text at the top of `kit/win/start.ps1`:

```text
Start loop/run_loop.ps1 detached and hidden (kit 4.0): the counterpart of loop/start.sh.
Safe to call any time: does nothing when a runner is already active (it picks up queued programs by itself).

  loop/start.ps1             clear the stop flag, then start if not running
  loop/start.ps1 -Status     whether a runner is active, the active program/step and progress, the stop flag,
                             autostart, deferred steps, the current wait, the owner-queue line count, an
                             interrupted step, and how to watch the log
  loop/start.ps1 -Table      the full status table (loop/status.py; further arguments go to status.py:
                             --all-steps, --program SLUG, --build PREFIX, --json)
  loop/start.ps1 -Steps      the short view (loop/status.py --steps)
  loop/start.ps1 -Controls   every control with its effective value and source (loop/controls.py show)
  loop/start.ps1 -Undo ID [-Force] [--reason TEXT]
                             undo a done step (loop/controls.py request undo-step): revert its commits as one
                             commit and queue it again; loop/controls.py undo-plan --step ID shows the dry run
  loop/start.ps1 -Stop       set the stop flag: the runner finishes the current step, then exits (code 7); the
                             flag stays set until a plain loop/start.ps1 clears it
  loop/start.ps1 -Help       this text (an unknown argument without a mode is refused with exit 64)
$env:LOOP_FROM_WATCHDOG = '1': never clears the flag; starts nothing while it is set, nor while a kit upgrade
is in progress (loop/.state/upgrade-pending younger than 15 min).

Windows: the runner is created through CIM Win32_Process.Create (not a child of this shell, so it outlives the
terminal and the Claude Code session), hidden, with its output in loop/.state/runner.out. A CIM child does not
inherit this environment, so loop/.state/start-env carries PATH and the loop settings (KEY=value lines).
Linux/macOS (tests): setsid. ASCII only.
```

### new_program: hand a phase to the loop

Usage text at the top of `kit/new_program.sh`:

```text
Hand a new program (a steps file) to the autonomous loop, then make sure the runner is going.

  loop/new_program.sh <slug> <steps-file> [--no-start] [--brief <file>]
  loop/new_program.sh --check <steps-file> [--brief <file>]     (kit 3.7: validate only; installs and queues nothing)

<slug>        kebab-case program name (archive folder name, commit messages)
<steps-file>  markdown in the loop/TASKS.template.md format (header + `- [ ] **S001** …` steps)

No active program (or the active one is finished): the file becomes loop/TASKS.md with a fresh
loop/PROGRESS.md, committed. Otherwise it is queued in loop/queue/ and starts automatically
when the programs before it finish. Then loop/start.sh runs unless --no-start.
--brief <file> (kit 4.2, FEATURES § 15.3): the program's brief, checked by loop/engine/brief.py check; it goes
to loop/briefs/<slug>.md (queued: loop/queue/briefs/<slug>.md) and a `Brief:` line into the TASKS header.
```

Usage text at the top of `kit/win/new_program.ps1`:

```text
Hand a new program (a steps file) to the autonomous loop, then make sure the runner is going (kit 4.0):
the counterpart of loop/new_program.sh, with the same messages and exit codes.

  loop/new_program.ps1 <slug> <steps-file> [-NoStart] [-Brief <file>]
  loop/new_program.ps1 -Check <steps-file> [-Brief <file>]      (validate only; installs and queues nothing)

No active program (or the active one is finished): the file becomes loop/TASKS.md with a fresh
loop/PROGRESS.md, committed. Otherwise it is queued in loop/queue/ and starts automatically when the programs
before it finish. Then loop/start.ps1 runs unless -NoStart. The bash spellings --check, --no-start and --brief
work too. -Brief <file> (kit 4.2, FEATURES 15.3): the program's brief, checked by loop/engine/brief.py check; it goes
to loop/briefs/<slug>.md (queued: loop/queue/briefs/<slug>.md) and a `Brief:` line into the TASKS header.
ASCII only.
```

### install: put the loop into a repository

Usage text at the top of `kit/install.sh`:

```text
Install (or upgrade) the autonomous loop kit into a git repository's loop/ directory.

  ~/.claude/loop-kit/install.sh [dir]     dir defaults to the current directory

Copies the generic scripts/prompt/templates (overwriting older kit copies = upgrade), creates
loop/RULES.md from the template only when it is missing (the first program's S000 step fills its
project-specific section), adds the runtime files to .gitignore, and commits exactly those paths.
Never ships or overwrites loop/on_boot.sh / on_boot.ps1 (platform-owned hooks of the watchdog's boot run).
Also copies the PowerShell set (kit 4.0) and adds `loop/** text eol=lf` to .gitattributes.
Refuses while a runner is active in that repo, outside a git repo, in $HOME or /, and when loop/
already exists for something else.
```

Usage text at the top of `kit/win/install.ps1`:

```text
Install (or upgrade) the autonomous loop kit into a git repository's loop/ directory (kit 4.0):
the counterpart of install.sh.

  pwsh -NoProfile -File <kit home>\install.ps1 [dir]     dir defaults to the current directory

Same rules as install.sh: copies the kit files (the bash and Python set AND the PowerShell set, so one loop/
serves every OS; older kit copies are overwritten = upgrade) through a staging folder, creates loop/RULES.md
and loop/models.conf only when missing, adds the runtime lines to .gitignore and `loop/** text eol=lf`
to .gitattributes (`loop/** text eol=lf`, after a `# loop-kit` comment line), stages the .sh/.py files executable (git update-index --chmod=+x: core.fileMode is false on
Windows) and commits exactly those paths. Never ships or overwrites loop/on_boot.ps1 or loop/on_boot.sh.
Refuses (exit 2) outside a git repo, in the home folder or a drive root; (exit 3) when loop/ exists for
something else; (exit 4) while a runner is active or a start is in progress. ASCII only.
```

### status.py: the status tables

Usage text at the top of `kit/status.py`:

```text
Loop status table (kit 3.0). Prints Markdown for the active program of this platform's loop.

  python3 loop/status.py                 active program (or the last archived one when nothing is active)
  python3 loop/status.py --program SLUG  an archived program
  python3 loop/status.py --json          the same numbers as JSON
  python3 loop/status.py --build PREFIX  the build: archived programs whose slug starts with PREFIX (default: the
                                         active slug up to and including its first "-"; '' = none), the active
                                         program and every queued program
  python3 loop/status.py --all-steps      every done step (default: the last 15 rows)
  python3 loop/status.py --steps         the short view: steps finished, the running step, the remaining steps
                                         (first 10; with --all-steps every one)
  python3 loop/status.py --calibration   measured minutes, tokens and turns per finished step by rung (median,
                                         75th percentile) over this loop's whole history; with --json a list
  python3 loop/status.py --report ID     how step ID went (OWNER-UX § 6f.1): verdict, reasons, attempts, waits, where
                                         the time went; with --json the report as JSON
  python3 loop/status.py --loop DIR      read the loop folder DIR instead of this script's own folder (read-only)
```

### dashboard.py: the terminal dashboard

`dashboard.py --help`:

```text
usage: dashboard.py [-h] [--version] [--repo REPO] [--prefix PREFIX] [--data-every DATA_EVERY]
                    [--once] [--pending] [--tz TZ]

Loopster: live monitor of a repository's autonomous loop. Press ? in the live screen for the keys.
By Hisham Al-Khalfawi.

options:
  -h, --help            show this help message and exit
  --version             show program's version number and exit
  --repo REPO           repository with loop/ (default: this loop/'s repository, else the current
                        git repository)
  --prefix PREFIX       build prefix (default: the one loop/status.py reports)
  --data-every DATA_EVERY
                        seconds between reads of loop/status.py
  --once                print one frame and exit
  --pending             start in (with --once: print) the pending-steps view
  --tz TZ               zone of shown times: local, a zone name, +3, +05:30 or hours (default: the
                        machine's LOOP_TZ, else the system zone)
```

### controls.py: settings, runner actions and requests

`controls.py --help`:

```text
usage: controls.py [-h] [--loop-dir LOOP_DIR] [--source {web,cli,hub}] [--actor G_ACTOR]
                   get|set|unset|reset|undo|log|preset|show|explain|env|rung|window-next|override|request|apply|undo-plan|request-cancel|whatif|policy|resume|stop-after-program|pause|release|kill|upgrade|schedule ...

Loop controls: owner settings in loop/.state/controls.json (overlay). Precedence: default < env <
models.conf < overlay.

positional arguments:
  get|set|unset|reset|undo|log|preset|show|explain|env|rung|window-next|override|request|apply|undo-plan|request-cancel|whatif|policy|resume|stop-after-program|pause|release|kill|upgrade|schedule
    resume              before loop/start.sh: refused during a kit upgrade; drops stop-after-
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
    log                 the last audit lines of loop/.state/controls.log
    preset              list|apply NAME|save NAME|delete NAME
    env                 KEY=VALUE lines for the runner (raw values, catalogue keys only)
    request             queue an owner action on loop/TASKS.md, then apply it unless a runner is
                        active (it applies it between attempts)
    gate                stage gates (OWNER-UX § 6.7): list | show <id> | answer <id> Q1=<n|text> …
    draft               program editor drafts in loop/.state/drafts/: list | get ID | save FILE
                        (JSON; no id = new) | delete ID
    override            rung or tests override for a pending step, phase or program:
                        set|list|clear
    tiers               the tier map loop/tiers.conf: show | set <tier> <candidate>… | reset
                        [<tier>] (validated, audited, next attempt)
    apply               apply pending requests (needs the loop lock; busy = left for the runner)
    window-next         0 when now is inside a run window (or none is set), else the epoch of the
                        next window start (effective LOOP_RUN_WINDOWS / LOOP_RUN_TZ)
    rung                the model policy for one attempt: base=, planned=, rung=, top=, fallback=,
                        up= and log= lines for run_loop.sh choose_rung
    whatif              projected remaining time, tokens, cost and finish with proposed settings
                        (JSON file: values, unset, preset, overrides); writes nothing
    undo-plan           dry run of request undo-step: the commits and files it reverts, refusals
                        and the warnings --force overrides
    request-cancel      cancel a pending request
    policy              machine policy (LOOP_POLICY, default <kit home>/policy.json): show | set
                        KEY VALUE… | set --object JSON | unset KEY | log | runner

options:
  -h, --help            show this help message and exit
  --loop-dir LOOP_DIR   the platform's loop/ directory
  --source {web,cli,hub}
                        audit source of every change this call makes (default cli; hub = a remote
                        control request, FEATURES § 12.7)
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
  --hints     a one-line what under each setting (OWNER-UX § 6b)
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
  --tag TAG             rule 1: the step's tag rung, else LOOP_DEFAULT_RUNG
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
  --windows WINDOWS  windows to read instead of the effective LOOP_RUN_WINDOWS
  --tz TZ            zone to read instead of the effective LOOP_RUN_TZ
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
  --as-runner  called by run_loop.sh, which holds the loop lock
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
                        remote_control (off|actions|full) | channel (off|on) | warn_usage_pct
                        (50-99, default 90)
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

### loop_web.py: the web dashboard server

`loop_web.py --help`:

```text
usage: loop_web.py [-h] [--port PORT] [--root ROOT] [--start | --stop | --status | --token]
                   [--read-only] [--hub [HOSTS_CONF]] [--dump [SCOPE ...]] [--remote-action]

Loop web dashboard (127.0.0.1 only; writes need the token).

options:
  -h, --help          show this help message and exit
  --port PORT
  --root ROOT         platform repository root (repeatable; default: discovery)
  --start             run detached (tmux session loop-web; Windows: a detached process)
  --stop              end the detached server
  --status            say whether it runs (exit 3 = stopped)
  --token             print the URL with the write token again
  --read-only         no write route at all, no token
  --hub [HOSTS_CONF]  also show other machines' loops read-only over SSH (default <kit
                      home>/hosts.conf)
  --dump [SCOPE ...]  print one JSON dump and exit: summary (default) or platform <id>; read by a
                      hub over SSH
  --remote-action     run one hub control request read from stdin and exit (the control key's
                      forced command)
```

### autostart: start the loop at boot or logon

Usage text at the top of `kit/autostart.sh`:

```text
Start this repository's loop at boot and keep it running (kit 3.0): manage this repo's lines in
the user crontab. A platform opts in; install.sh never enables it.

  loop/autostart.sh enable    add (or refresh) our two cron lines and write loop/.state/env:
                                @reboot     → loop/watchdog.sh --boot (after 60 s)
                                every 5 min → loop/watchdog.sh
  loop/autostart.sh disable   remove our cron lines (loop/.state/env stays; it is harmless)
  loop/autostart.sh status    print `autostart: enabled|disabled` and our lines

Our lines end with `# loop-kit <path hash> <repo path>`; a line is ours only when hash AND exact
path match, so another platform's lines and every other line stay byte for byte. Idempotent.
loop/.state/env holds only PATH (directories of claude, git, tmux, python3, node, flock, timeout,
then the enabling shell's PATH, then the system dirs; prepended to the PATH of whoever sources it)
and HOME: cron has a minimal environment. Never a secret.
Exit: 0 ok, 2 repo path unusable in cron (contains ', % or a newline), 3 no crontab command,
1 crontab could not be read or written, 64 usage. LOOP_CRONTAB_BIN overrides the command (tests).
```

Usage text at the top of `kit/win/autostart.ps1`:

```text
Start this repository's loop at logon and keep it running (kit 4.0): the counterpart of
autostart.sh, with Task Scheduler instead of crontab. A platform opts in; install.ps1 never enables it.

  loop/autostart.ps1 enable    write (or refresh) our task \loop-kit\<runner name> and loop/.state/start-env:
                                 at logon of this user (after 60 s) and every 5 minutes -> loop/watchdog.ps1
  loop/autostart.ps1 disable   remove our task (loop/.state/start-env stays; it is harmless)
  loop/autostart.ps1 status    print `autostart: enabled|disabled` and our task's triggers

Ours = the exact task path and name AND a description equal to the repository path; every other task stays
untouched. One action serves both triggers: the watchdog runs loop/on_boot.ps1 once per boot. The task runs only
while the user is logged on (no stored password); a machine that must run loops with nobody logged on uses WSL2
or a task with stored credentials (documented, not automated).
Exit: 0 ok, 2 repo path unusable in a task (contains " or a newline), 3 no Task Scheduler, 1 the task could not
be read or written, 64 usage. LOOP_SCHTASKS_FAKE=<dir> replaces Task Scheduler with JSON files (tests). ASCII only.
```

### setup: install Loopster on this machine

Usage text at the top of `setup.sh`:

```text
Install or update Loopster (the autonomous loop kit for Claude Code) on THIS machine, from this repository or an unpacked bundle.

  ./setup.sh               install/update ~/.claude (or $CLAUDE_CONFIG_DIR), then run the kit self-test
  ./setup.sh --no-test     skip the self-test
  ./setup.sh --repo DIR    also install/upgrade the kit in a project repository (repeatable; refused while its runner runs)
  ./setup.sh --dry-run     write nothing: print the config.env it would write and the CLAUDE.md block diff
  ./setup.sh --from-plugin everything except the skills, which the Claude Code plugin provides (run by /loopster:setup)

Writes: <claude home>/loop-kit/ (kit, the Windows .ps1 set, uninstall.sh/.ps1, web/ dashboard with its chart module charts.js + VERSION), <claude home>/skills/loop-program/ and skills/loop-status/, and the
block between <!-- loop-kit:begin --> and <!-- loop-kit:end --> in <claude home>/CLAUDE.md (everything else in that
file is kept; a backup is written first). Idempotent. Remove it all with uninstall.sh (Windows: install with setup.ps1, remove with uninstall.ps1). Nothing here is specific to one machine, user or project.
Machine config (kit 4.0): <claude home>/loop-kit/config.env is never overwritten. An upgrade from a 3.x kit
that has none gets one (mode 0600) holding only the 3.x defaults that 4.0 changes; a fresh install gets none.
```

Usage text at the top of `setup.ps1`:

```text
Install or update Loopster (the autonomous loop kit for Claude Code) on THIS machine (PowerShell 7: Windows, also Linux/macOS),
from this repository or an unpacked bundle. Linux/macOS users normally run setup.sh; both install the same files.

  pwsh -NoProfile -File setup.ps1               install/update %USERPROFILE%\.claude (or $env:CLAUDE_CONFIG_DIR), then run the self-test
  pwsh -NoProfile -File setup.ps1 -NoTest       skip the self-test
  pwsh -NoProfile -File setup.ps1 -Repo DIR     also install/upgrade the kit in a project repository (repeatable: -Repo A,B)
  pwsh -NoProfile -File setup.ps1 -DryRun       write nothing: print the config.env it would write and the CLAUDE.md block diff
  pwsh -NoProfile -File setup.ps1 -FromPlugin   everything except the skills, which the Claude Code plugin provides (/loopster:setup)

Writes: <claude home>\loop-kit\ (the bash/Python kit, the .ps1 set flat beside it, uninstall.sh/.ps1, web\ dashboard,
VERSION), <claude home>\skills\loop-program\ and skills\loop-status\, and the block between <!-- loop-kit:begin --> and
<!-- loop-kit:end --> in <claude home>\CLAUDE.md (everything else in that file is kept; a backup is written first).
Idempotent. Remove it all with uninstall.ps1. Nothing here is specific to one machine, user or project.
Machine config: <claude home>\loop-kit\config.env is never overwritten. When it is missing, setup writes one with the
3.x defaults that 4.0 changes (upgrade from 3.x only) and, on Windows, LOOP_PYTHON = the Python it resolved.
```

### uninstall: remove Loopster from this machine

Usage text at the top of `uninstall.sh`:

```text
Remove Loopster (the autonomous loop kit) from THIS machine (Linux, macOS; Windows: uninstall.ps1).

  ./uninstall.sh          list what goes, ask, then remove it
  ./uninstall.sh --yes    remove without asking (also the kit's CLAUDE.md backups and config.env)

Removes: <claude home>/loop-kit/ (kit, web dashboard, config.env), <claude home>/skills/loop-program/ and
skills/loop-status/, and the block between <!-- loop-kit:begin --> and <!-- loop-kit:end --> in
<claude home>/CLAUDE.md (everything else in that file is kept; the file is removed only when setup created it and
nothing else is left). <claude home> = $CLAUDE_CONFIG_DIR or ~/.claude.
Keeps: every project's loop/ folder (its runner, tasks, progress and autostart entry keep working on their own copy).
Asks separately before removing config.env (your settings) and the CLAUDE.md.bak-loopkit-* backups.
```

Usage text at the top of `uninstall.ps1`:

```text
Remove Loopster (the autonomous loop kit) from THIS machine (PowerShell 7: Windows, also Linux/macOS; bash: uninstall.sh).

  pwsh -NoProfile -File uninstall.ps1          list what goes, ask, then remove it
  pwsh -NoProfile -File uninstall.ps1 -Yes     remove without asking (also the kit's CLAUDE.md backups and config.env)

Removes: <claude home>\loop-kit\ (kit, web dashboard, config.env), <claude home>\skills\loop-program\ and
skills\loop-status\, and the block between <!-- loop-kit:begin --> and <!-- loop-kit:end --> in <claude home>\CLAUDE.md
(everything else in that file is kept; the file is removed only when setup created it and nothing else is left).
<claude home> = $env:CLAUDE_CONFIG_DIR or %USERPROFILE%\.claude.
Keeps: every project's loop\ folder (its runner, tasks, progress and scheduled task keep working on their own copy).
Asks separately before removing config.env (your settings) and the CLAUDE.md.bak-loopkit-* backups.
```

### loop-kit: the Loopster command (bash `loop-kit`, PowerShell `loop-kit.ps1`)

`loopkit.py --help`:

```text
usage: loop-kit <subcommand> [args…]

Platform subcommands work on the git repository you are in, or the one given with --repo <path>.

Subcommands:
  doctor [--json] [--needs <a,b>]                                    check this machine for what the loop needs (or only those step prerequisites)
  init [<repo>] [--yes …]                                            set up a repository for the loop (wizard)
  new [--template <t>] [--set K=V …] [--out <f>] [--queue]           write a steps file from a template
  templates [show <t>]                                               list the templates, or print one
  demo [--port 8799] [build]                                         try the dashboards on fictional demo platforms
  web [start|stop|status|token] [--read-only]                        the web dashboard (foreground without an action)
  hub key [--control]|test|start [<hosts.conf>]                      other machines' loops over SSH (read-only; control only where both sides allow it)
  accounts list|add|remove|test [<label>]                            accounts of every agent and their plan usage
  prices [--json]                                                    the price table per provider and model (built-in, prices.conf, LOOP_AGENT_PRICES)
  sessions [hooks install|remove] [--account <a>] [--json]           Claude Code sessions of every account (view); hooks: live events
  cloud new|add|list|send|remove                                     Claude Code cloud sessions on claude.ai/code
  chat send|targets|log [--project <path>]                           a message to a loop step, a background or cloud session of one project
  token create|list|show|revoke|revoke-all|catalog                   scoped tokens for loop web (admin): create, list, revoke; the permission catalogue
  start [--repo <path>]                                              start the platform's runner
  stop [--repo <path>]                                               stop the runner after the current step
  status [--repo <path>] [--json]                                    the detailed status table
  steps [--repo <path>]                                              the short view: done, running and remaining steps
  problems [--repo <path>] [--json]                                  every problem of the loop (blocked, waits, stuck, deferred …) with the owner's commands
  gate list|show <id>|answer <id> Q1=<n> … [--repo <path>]           stage gates: the questions a program asks at a stage, and your answers
  deps [--repo <path>] [--step <id>] [--json]                        step dependencies with their states (--program, --depth: see deps --help)
  brief skeleton|check|stale|topic|stamp|gain [--repo <path>]        program briefs: build, check, stale sources, what a step reads (see brief --help)
  knowledge skeleton|check|stale|section|stamp [--repo <path>]       project knowledge files: build, check, stale entries, read a section (see knowledge --help)
  pitfalls list|candidates|apply|drop|propose [--repo <path>]        learned pitfalls: mistakes the loop saw in 3 attempts and the fix that worked (see pitfalls --help)
  dashboard [--repo <path>] [--once]                                 the terminal dashboard
  controls <args> [--repo <path>]                                    show or change settings, send requests
  tiers show|set <tier> <candidate>…|reset [<tier>] [--repo <path>]  the tier map: which agents and models run each tier (same as controls tiers)
  schedule add|list|cancel|due [--project <path>]                    pause, stop, resume or start the runner at a time or after a step
  scheduler start|stop|status|boot on|off                            the machine scheduler: starts stopped runners for scheduled resume and start rules
  notify setup|test|status [<channel>]                               notification channels
  sandbox build|check [--repo <path>]                                the worker sandbox: container image and checks
  update [--from <folder|tarball>]                                   reinstall the kit from its source or a release
  uninstall [--yes]                                                  remove the kit from this machine (asks first)
  version [--repo <path>]                                            the kit version and this platform's loop version

loop-kit <subcommand> --help shows the options of the script it runs.
```

### demo: try the dashboards without Claude

Usage text at the top of `kit/demo/make_demo.py`:

```text
Loopster demo: fictional platforms for trying the dashboards without Claude.

  python3 make_demo.py [--out DIR] [--state mid] [--now T]       build the demo platforms, print where they are
  python3 make_demo.py run --loop DIR/acme-shop/loop [--interval S] [--steps N]
                                                                  stand-in runner: finishes a step every S seconds
  python3 make_demo.py serve [--out DIR] [--port 8799] [--interval S]
                                                                  build, start the stand-in runner and open
                                                                  `loop web --read-only` on the demo (Ctrl+C ends both)
```

`make_demo.py build --help`:

```text
usage: make_demo.py build [-h] [--out OUT] [--state STATE] [--now NOW]

Loopster demo: fictional platforms for trying the dashboards without Claude.

options:
  -h, --help     show this help message and exit
  --out OUT      folder for the demo platforms (default: a new temporary folder)
  --state STATE  demo state (this version: mid)
  --now NOW      the demo's clock: epoch seconds or ISO 8601 UTC (default $LOOP_DEMO_NOW, else
                 now)
```

`make_demo.py run --help`:

```text
usage: make_demo.py run [-h] --loop LOOP [--interval INTERVAL] [--steps STEPS]

Loopster demo: fictional platforms for trying the dashboards without Claude.

options:
  -h, --help           show this help message and exit
  --loop LOOP          the demo platform's loop folder
  --interval INTERVAL  seconds per step (default 5)
  --steps STEPS        stop after this many steps
```

`make_demo.py serve --help`:

```text
usage: make_demo.py serve [-h] [--out OUT] [--port PORT] [--interval INTERVAL]

Loopster demo: fictional platforms for trying the dashboards without Claude.

options:
  -h, --help           show this help message and exit
  --out OUT            folder for the demo platforms (default: a new temporary folder)
  --port PORT
  --interval INTERVAL
```

<!-- gen_cli_ref:end -->

Next: [Claude Code](claude-code.md) · [Controls](controls.md) · [Configuration](configuration.md) · [Troubleshooting](troubleshooting.md)
