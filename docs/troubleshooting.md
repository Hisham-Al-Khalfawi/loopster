# Troubleshooting

This page answers the common problems by symptom. Each answer gives the cause, a command that checks it on Linux / macOS and on Windows, and the fix. Run the commands from the project's root folder.

Before you start: the first place to look is always the project's log, `loopster/loopster.log`, and the status view. Words in bold are defined in the [Glossary](glossary.md).

**Linux / macOS (bash)**

```bash
loopster/start.sh --status
tail -n 40 loopster/loopster.log
```

**Windows (PowerShell 7)**

```powershell
.\loopster\start.ps1 -Status
Get-Content loopster\loopster.log -Tail 40
```

Contents: [The runner does not start](#the-runner-does-not-start) · [A step is stuck or keeps failing](#a-step-is-stuck-or-keeps-failing) · [A step shows Looping](#a-step-shows-looping) · [Reading and working show n/a](#reading-and-working-show-na) · [Loopster waits for a usage limit](#loopster-waits-for-a-usage-limit) · [Loopster waits for an environment fault](#loopster-waits-for-an-environment-fault) · [The web page does not load](#the-web-page-does-not-load) · [No write controls on the web page](#no-write-controls-on-the-web-page) · [Windows: scripts are blocked](#windows-scripts-are-blocked) · [Windows: Python opens the Microsoft Store](#windows-python-opens-the-microsoft-store) · [Line endings (CRLF)](#line-endings-crlf) · [macOS: bash 3.2 errors](#macos-bash-32-errors) · [The runner stopped after a reboot](#the-runner-stopped-after-a-reboot) · [The computer is very busy](#the-computer-is-very-busy) · [A health chip in the top bar is amber or red](#a-health-chip-in-the-top-bar-is-amber-or-red) · [Only one step runs at a time](#only-one-step-runs-at-a-time) · [A heavy job waits](#a-heavy-job-waits) · [The sandbox cannot start](#the-sandbox-cannot-start)

## The runner does not start

**Cause.** One of: the stop flag is set (`loopster/start.sh --stop` was run), there is no unchecked step and no queued **phase**, another runner of the same project already runs, `claude` is not on `PATH` or not logged in, or (Linux, macOS) `tmux` is missing.

**Check.** The status line says `stop flag: set`, `no runner`, or names the active runner; the log's last lines give the reason.

**Linux / macOS (bash)**

```bash
loopster/start.sh --status
command -v claude tmux git python3 flock
claude -p "say ok" --max-turns 1
```

**Windows (PowerShell 7)**

```powershell
.\loopster\start.ps1 -Status
Get-Command claude, git, py
claude -p "say ok" --max-turns 1
```

**Fix.** A plain `loopster/start.sh` (`.\loopster\start.ps1`) clears the stop flag and starts the runner. Install what is missing ([Install](install.md)). Log in to Claude Code once in an interactive session. Without `tmux`, the runner starts as a detached background process instead.

## A step is stuck or keeps failing

**Cause.** A failed attempt is retried one **rung** stronger. After three failed attempts the runner inserts a diagnose step (`<id>dx`) that looks for the cause and buys one more attempt; a step that still fails is **deferred**: skipped, with a line in the **owner queue** (`loopster/OWNER_QUEUE.md`) saying what it needs from you. The runner goes on with the next step.

**Check.** The entries for the step in `loopster/PROGRESS.md` say what each attempt did and what is left.

**Linux / macOS (bash)**

```bash
grep -n -A6 'S012' loopster/PROGRESS.md | tail -n 40
cat loopster/OWNER_QUEUE.md
```

**Windows (PowerShell 7)**

```powershell
Select-String -Path loopster\PROGRESS.md -Pattern 'S012' -Context 0,6 | Select-Object -Last 6
Get-Content loopster\OWNER_QUEUE.md
```

**Fix.** Do what the owner-queue line asks (decide, fix the environment, give a credential), or correct the step: add an indented `  - Note from you: …` line under it in `loopster/TASKS.md` (a note wins over the step's wording), then requeue it from the web dashboard's Controls drawer or with `loopster/controls.py`. See [Concepts](concepts.md#diagnose-steps-deferral-and-the-owner-queue) and [Controls](controls.md).

## A step shows Looping

**Cause.** The **repeat guard** saw the worker go round in circles inside one attempt. It saw the same command failing the same way, a file edited back and forth, or many failed calls in a row. It gave the worker a note, and the pattern came back. By default the worker goes on; the next attempt is told that this one was repeating.

**Check.** The runner's log has a line starting with `repeat guard:` that names the pattern and how often it happened.

**Linux / macOS (bash)**

```bash
grep -n 'repeat guard:' loopster/loopster.log | tail -n 5
loopster problems
```

**Windows (PowerShell 7)**

```powershell
Select-String -Path loopster\loopster.log -Pattern 'repeat guard:' | Select-Object -Last 5
loopster problems
```

**Fix.** Usually nothing: the next attempt runs one rung stronger and takes another way. If the step repeats itself again, add a `  - Note from you: …` line under it in `loopster/TASKS.md` that says what to do instead. To end looping attempts early rather than at the safety cap, set `LOOPSTER_GUARD_STOP` to `on`. If the same mistake shows up across many steps, look at the [learned pitfalls](briefs-and-knowledge.md#learned-pitfalls). See [The repeat guard](concepts.md#the-repeat-guard).

## Reading and working show n/a

**Cause.** Loopster counts reading and working time from the session files Claude Code keeps on your machine. Claude Code deletes old session files after a while, and attempts on another machine have none here. Such an attempt shows "n/a", and a sum that misses some attempts ends in `*`.

**Check.** Fill in what can still be filled; it prints how many attempts had no session file left.

**Linux / macOS (bash)**

```bash
python3 loopster/metrics.py rw-backfill
```

**Windows (PowerShell 7)**

```powershell
py -3 loopster\metrics.py rw-backfill
```

**Fix.** None is needed: the other figures are complete, and new attempts are counted as they end. A missing session file cannot be brought back. See [Reading and working time](concepts.md#reading-and-working-time).

## Loopster waits for a usage limit

**Cause.** Your Claude plan's 5-hour or weekly limit was reached. The runner does not fail the step: it waits until the limit resets and runs the same step again on the same rung.

**Check.** `start.sh --status` shows the current wait and when it ends; the log has a `usage limit` line.

**Linux / macOS (bash)**

```bash
loopster/start.sh --status | grep -i wait
```

**Windows (PowerShell 7)**

```powershell
.\loopster\start.ps1 -Status | Select-String -Pattern wait
```

**Fix.** Nothing; it resumes by itself. To use fewer tokens, move routine steps to cheaper rungs ([Writing phases](writing-programs.md#choosing-a-rung)).

## Loopster waits for an environment fault

**Cause.** A worker found the environment broken (a database down, a full disk, no network) and recorded an `ENV_FAULT` entry, often with a probe command. The runner waits with back-off (1, 2, 4 … minutes), runs the probe after each wait, and retries the step once it passes. A disk with less than 2 GB free (`LOOPSTER_MIN_FREE_MB`) counts too.

**Check.** The last `ENV_FAULT` entry in `loopster/PROGRESS.md` names the error and the probe.

**Linux / macOS (bash)**

```bash
grep -n -A6 'ENV_FAULT' loopster/PROGRESS.md | tail -n 8
df -h .
```

**Windows (PowerShell 7)**

```powershell
Select-String -Path loopster\PROGRESS.md -Pattern 'ENV_FAULT' -Context 0,6 | Select-Object -Last 1
Get-PSDrive -PSProvider FileSystem
```

**Fix.** Repair what the entry names (start the service, free disk space). The next probe sees it and the step runs again. A file you left uncommitted in the repository that the step must change also counts: commit or revert it.

## The web page does not load

**Cause.** The server is not running, it runs on another port, or you opened it from another computer without an SSH tunnel (it binds `127.0.0.1` only).

**Check.**

**Linux / macOS (bash)**

```bash
python3 ~/.claude/loopster/web/server.py --status
```

**Windows (PowerShell 7)**

```powershell
python "$HOME\.claude\loopster\web\server.py" --status
```

**Fix.** Start it with `--start` and open the address it prints. From another computer use a tunnel with the **same** local port (the server accepts only `127.0.0.1:<its port>` and `localhost:<its port>`). See [Web dashboard, troubleshooting](web-dashboard.md#troubleshooting).

## No write controls on the web page

**Cause.** The page is locked (no token in this tab), the server runs with `--read-only`, or the token changed because the server restarted.

**Check.** The lock button in the top bar; a `read-only` label.

**Linux / macOS (bash)**

```bash
python3 ~/.claude/loopster/web/server.py --token
```

**Windows (PowerShell 7)**

```powershell
python "$HOME\.claude\loopster\web\server.py" --token
```

**Fix.** Open the printed address (it carries the token), or paste the token into the unlock dialog. Restart without `--read-only` to get write routes. Each tab unlocks on its own. See [The write token](web-dashboard.md#the-write-token).

## Windows: scripts are blocked

**Cause.** PowerShell's execution policy refuses unsigned scripts, or the files carry the "downloaded from the internet" mark from a `.zip`. The message says `running scripts is disabled on this system` or `is not digitally signed`.

**Check.**

**Windows (PowerShell 7)**

```powershell
Get-ExecutionPolicy -List
Get-Item .\loopster\start.ps1 -Stream Zone.Identifier -ErrorAction SilentlyContinue
```

**Fix.** Run scripts with `pwsh -NoProfile -ExecutionPolicy Bypass -File …` (that process only), or clear the mark: `Get-ChildItem -Recurse <folder> | Unblock-File`. This section is only on Windows; Linux and macOS have no execution policy.

## Windows: Python opens the Microsoft Store

**Cause.** `python.exe` under `…\WindowsApps\` is the Store stub, not Python. Loopster skips it, but your own commands may hit it.

**Check.**

**Windows (PowerShell 7)**

```powershell
Get-Command python -All | Select-Object Source
py -3 --version
```

**Fix.** Install Python with `winget install --id Python.Python.3.12 -e`, turn off the `python.exe` "App execution alias" (Settings → Apps → Advanced app settings), or set `LOOPSTER_PYTHON` to the real `python.exe` in `<kit home>\config.env`. This section is only on Windows.

## Line endings (CRLF)

**Cause.** Git for Windows with `core.autocrlf=true` checks text files out with CRLF line endings. Bash scripts then fail with `$'\r': command not found`, and Loopster's files can show changes on every line.

**Check.**

**Linux / macOS (bash)**

```bash
git config --get core.autocrlf
file loopster/runner.sh            # "with CRLF line terminators" means wrong
```

**Windows (PowerShell 7)**

```powershell
git config --get core.autocrlf
git ls-files --eol loopster/ | Select-String 'w/crlf'
```

**Fix.** The install adds `.gitattributes` lines that keep Loopster's files LF on every system. For an older checkout: `git add --renormalize loopster/` and commit, or set `git config core.autocrlf input` in that repository.

## macOS: bash 3.2 errors

**Cause.** macOS ships bash 3.2 and BSD tools; the scripts need bash 4 or later and GNU `coreutils`, `flock` and `setsid`. Errors look like `declare: -A: invalid option` or `flock: command not found`.

**Check.**

**Linux / macOS (bash)**

```bash
bash --version | head -n 1
command -v flock setsid timeout
```

**Fix.** `brew install bash coreutils flock tmux util-linux` and put the GNU folders first on `PATH` as [Install, macOS](install.md#macos) shows. This section is only on macOS.

## The runner stopped after a reboot

Loopster notices when a runner stopped without anyone asking it to. That happens when the computer restarted, the runner's window was closed, it crashed or something killed it. A stop you asked for is never reported: the stop flag, `loopster/start.sh --stop`, the web Stop button, or a runner that finished all its work.

**What you see.**

- `loopster/start.sh --status` and `status.py --steps` print a line such as "Runner: stopped unexpectedly at 09:14 (the computer restarted). Start it again: loopster/start.sh".
- `loopster doctor` shows a `runner <name>` line marked warn.
- The web page's Warnings list shows "Runner stopped unexpectedly" ([Web dashboard](web-dashboard.md#warnings)).
- One message, the `stopped_unexpectedly` event, if notifications are on ([Notifications](notifications.md#every-event)). It is sent once per stop.

The line also gives the reason. It is one of these: the computer restarted; its window was closed or the computer was shutting down; it gave up waiting for a usage limit; it stopped with an error; it was killed or crashed.

**Cause.** If the runner did not come back by itself, autostart may be off. It stays off until you turn it on for each project. Cron may also not be running, or (on Windows) nobody logged on.

**Check.**

**Linux / macOS (bash)**

```bash
loopster/start.sh --status
loopster/autostart.sh status
grep watchdog loopster/loopster.log | tail -n 5
```

**Windows (PowerShell 7)**

```powershell
.\loopster\start.ps1 -Status
.\loopster\autostart.ps1 status
Select-String -Path loopster\loopster.log -Pattern watchdog | Select-Object -Last 5
```

**Fix.**

1. Start it again: `loopster/start.sh` (`.\loopster\start.ps1`). The warning goes away as soon as the runner starts, and its log says "the runner stopped unexpectedly …; started again".
2. To have it start by itself after a restart: `loopster/autostart.sh enable` (`.\loopster\autostart.ps1 enable`); see [Start Loopster at boot](autostart.md).
3. If you want it to stay stopped, run `loopster/start.sh --stop` (`.\loopster\start.ps1 -Stop`). That clears the warning and says "the runner stays stopped, as you asked".

**The web dashboard stopped.** The same works for `loopster web` started in the background. `loopster web status` then says "stopped unexpectedly" with the time and the reason, and `loopster doctor` shows a `web dashboard` warn line. Start it again with `loopster web start`. Loopster never restarts the dashboard by itself. After it starts again, the Warnings list shows "Web dashboard had stopped" for 24 hours, for your information.

## The computer is very busy

Loopster watches how busy the computer is: the load on its processors, the memory and disk space still free, and (Linux) how long tasks wait for a processor. When a figure passes its warning level, it warns you. The warning itself stops nothing: running steps go on. Apart from the warning, Loopster starts no more steps side by side while the computer has no room ([Parallel steps](parallel.md#how-many-run-at-once)).

**What you see.** "Machine: very busy (…). Steps may run slowly." in `loopster/start.sh --status` and `status.py --steps`; a `machine` warn line in `loopster doctor`; "Machine overloaded" in the web page's Warnings list. The figures say which level was passed, for example "load 1.8 per processor (warning at 1.5)" or "6 % of memory free (warning below 10 %)".

**Fix.** Close programs you do not need, or let fewer steps run at once (`max_active_workers` in the [machine policy](controls.md#machine-policy)). If the warning comes too early or too late for your computer, change its level ([Machine-load warning levels](configuration.md#machine-load-warning-levels)).

## A health chip in the top bar is amber or red

The web page's top bar shows chips with this computer's health ([Health in the top bar](web-dashboard.md#health-in-the-top-bar)).

**What each chip means.** **Load** and **CPU pressure** (or **processors busy** on Windows) say how hard the processors work. **Memory** and **disk** say how much is still free. **Runners** says how many Loopster runners are running on this computer.

**Amber or red.** Amber means a figure passed its warning level; red means it is far past it. Loopster keeps running steps either way; they may run slowly. Close programs you do not need, free disk space, or let fewer steps run at once (see [The computer is very busy](#the-computer-is-very-busy)). The warning levels are in **⚙ Settings › Machine** ([Machine-load warning levels](configuration.md#machine-load-warning-levels)).

**A red runners chip** means a runner stopped unexpectedly, for example after a crash or a restart. Click the chip to see which project. Start its runner again in that project's folder:

```bash
loopster/start.sh
```

```powershell
.\loopster\start.ps1
```

## Only one step runs at a time

**Cause.** Either the steps need each other, or the computer has no room, or the project is set to one at a time.

**Check.** Run these in the project folder:

```bash
loopster capacity
python3 loopster/controls.py get LOOPSTER_PARALLEL
```

```powershell
loopster capacity
python loopster\controls.py get LOOPSTER_PARALLEL
```

**Fix.**

1. The second command prints `1`: the project runs one step at a time. Run `python3 loopster/controls.py set LOOPSTER_PARALLEL auto` to let Loopster decide.
2. The line "Steps:" says why no more fit, for example "the processors are busy". The table in [Parallel steps](parallel.md#see-how-many-fit-and-why-no-more) says what you can do for each reason. A program outside Loopster can be the cause.
3. The line says that more steps fit: the next steps wait for each other. A step without `after:` or `par` in its tag runs alone, and so do planning, review and release steps ([Which steps may run together](parallel.md#which-steps-may-run-together)).

## A heavy job waits

**Cause.** A test run or a build was started through `loopster/heavy.sh`, and the computer has no room for it yet. Or it is a `solo` job, and another `solo` job of the project still runs.

**Check.** The job prints the reason, for example `heavy: waiting for room: memory allows no more (2 heavy jobs running)`. `loopster capacity` lists the jobs that run and wait.

**Fix.** Usually nothing: it starts by itself when there is room. If it waits too long:

- Close programs that use a lot of memory.
- Say how much memory the job needs, for example `--mem 900M`. Without that, a job counts as 3 GB until it has run once ([How Loopster learns the size](heavy-jobs.md#how-loopster-learns-the-size)).
- Use `shared` instead of `solo` when the job shares no port, database or folder with others.

## The sandbox cannot start

**Cause.** With `LOOPSTER_SANDBOX` on, the runner checks the sandbox at start, after a mode change and after each wait, and waits when it cannot start (it never runs a worker unconfined). Common reasons: bubblewrap missing, Ubuntu's AppArmor restriction on user namespaces, `srt` missing for `process`, Docker or Podman missing for `container`, or a sandbox mode other than `container` on native Windows.

**Check.**

**Linux / macOS (bash)**

```bash
python3 -B loopster/engine/sandbox.py check
```

**Windows (PowerShell 7)**

```powershell
py -3 -B loopster\engine\sandbox.py check
```

**Fix.** Install what the check names, or switch the mode: `python3 loopster/controls.py set LOOPSTER_SANDBOX off` (`py -3 loopster\controls.py set LOOPSTER_SANDBOX off`). See [Sandboxed workers](sandbox.md).

Next: [Concepts](concepts.md) · [Command line](cli.md) · [Security](security.md) · [Glossary](glossary.md)
