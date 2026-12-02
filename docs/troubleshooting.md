# Troubleshooting

This page answers the common problems by symptom. Each answer gives the cause, a command that checks it on Linux / macOS and on Windows, and the fix. Run the commands from the project's root folder.

Before you start: the first place to look is always the project's log, `loop/loop.log`, and the status view. Words in bold are defined in the [Glossary](glossary.md).

**Linux / macOS (bash)**

```bash
loop/start.sh --status
tail -n 40 loop/loop.log
```

**Windows (PowerShell 7)**

```powershell
.\loop\start.ps1 -Status
Get-Content loop\loop.log -Tail 40
```

Contents: [The runner does not start](#the-runner-does-not-start) · [A step is stuck or keeps failing](#a-step-is-stuck-or-keeps-failing) · [The loop waits for a usage limit](#the-loop-waits-for-a-usage-limit) · [The loop waits for an environment fault](#the-loop-waits-for-an-environment-fault) · [The web page does not load](#the-web-page-does-not-load) · [No write controls on the web page](#no-write-controls-on-the-web-page) · [Windows: scripts are blocked](#windows-scripts-are-blocked) · [Windows: Python opens the Microsoft Store](#windows-python-opens-the-microsoft-store) · [Line endings (CRLF)](#line-endings-crlf) · [macOS: bash 3.2 errors](#macos-bash-32-errors) · [The runner stopped after a reboot](#the-runner-stopped-after-a-reboot) · [The sandbox cannot start](#the-sandbox-cannot-start)

## The runner does not start

**Cause.** One of: the stop flag is set (`loop/start.sh --stop` was run), there is no unchecked step and no queued **phase**, another runner of the same project already runs, `claude` is not on `PATH` or not logged in, or (Linux, macOS) `tmux` is missing.

**Check.** The status line says `stop flag: set`, `no runner`, or names the active runner; the log's last lines give the reason.

**Linux / macOS (bash)**

```bash
loop/start.sh --status
command -v claude tmux git python3 flock
claude -p "say ok" --max-turns 1
```

**Windows (PowerShell 7)**

```powershell
.\loop\start.ps1 -Status
Get-Command claude, git, py
claude -p "say ok" --max-turns 1
```

**Fix.** A plain `loop/start.sh` (`.\loop\start.ps1`) clears the stop flag and starts the runner. Install what is missing ([Install](install.md)). Log in to Claude Code once in an interactive session. Without `tmux`, the runner starts as a detached background process instead.

## A step is stuck or keeps failing

**Cause.** A failed attempt is retried one **rung** stronger. After three failed attempts the runner inserts a diagnose step (`<id>dx`) that looks for the cause and buys one more attempt; a step that still fails is **deferred**: skipped, with a line in the **owner queue** (`loop/OWNER_QUEUE.md`) saying what it needs from you. The runner goes on with the next step.

**Check.** The entries for the step in `loop/PROGRESS.md` say what each attempt did and what is left.

**Linux / macOS (bash)**

```bash
grep -n -A6 'S012' loop/PROGRESS.md | tail -n 40
cat loop/OWNER_QUEUE.md
```

**Windows (PowerShell 7)**

```powershell
Select-String -Path loop\PROGRESS.md -Pattern 'S012' -Context 0,6 | Select-Object -Last 6
Get-Content loop\OWNER_QUEUE.md
```

**Fix.** Do what the owner-queue line asks (decide, fix the environment, give a credential), or correct the step: add an indented `  - Note from you: …` line under it in `loop/TASKS.md` (a note wins over the step's wording), then requeue it from the web dashboard's Controls drawer or with `loop/controls.py`. See [Concepts](concepts.md#diagnose-steps-deferral-and-the-owner-queue) and [Controls](controls.md).

## The loop waits for a usage limit

**Cause.** Your Claude plan's 5-hour or weekly limit was reached. The runner does not fail the step: it waits until the limit resets and runs the same step again on the same rung.

**Check.** `start.sh --status` shows the current wait and when it ends; the log has a `usage limit` line.

**Linux / macOS (bash)**

```bash
loop/start.sh --status | grep -i wait
```

**Windows (PowerShell 7)**

```powershell
.\loop\start.ps1 -Status | Select-String -Pattern wait
```

**Fix.** Nothing; it resumes by itself. To use fewer tokens, move routine steps to cheaper rungs ([Writing phases](writing-programs.md#choosing-a-rung)).

## The loop waits for an environment fault

**Cause.** A worker found the environment broken (a database down, a full disk, no network) and recorded an `ENV_FAULT` entry, often with a probe command. The runner waits with back-off (1, 2, 4 … minutes), runs the probe after each wait, and retries the step once it passes. A disk with less than 2 GB free (`LOOP_MIN_FREE_MB`) counts too.

**Check.** The last `ENV_FAULT` entry in `loop/PROGRESS.md` names the error and the probe.

**Linux / macOS (bash)**

```bash
grep -n -A6 'ENV_FAULT' loop/PROGRESS.md | tail -n 8
df -h .
```

**Windows (PowerShell 7)**

```powershell
Select-String -Path loop\PROGRESS.md -Pattern 'ENV_FAULT' -Context 0,6 | Select-Object -Last 1
Get-PSDrive -PSProvider FileSystem
```

**Fix.** Repair what the entry names (start the service, free disk space). The next probe sees it and the step runs again. A file you left uncommitted in the repository that the step must change also counts: commit or revert it.

## The web page does not load

**Cause.** The server is not running, it runs on another port, or you opened it from another computer without an SSH tunnel (it binds `127.0.0.1` only).

**Check.**

**Linux / macOS (bash)**

```bash
python3 ~/.claude/loop-kit/web/loop_web.py --status
```

**Windows (PowerShell 7)**

```powershell
python "$HOME\.claude\loop-kit\web\loop_web.py" --status
```

**Fix.** Start it with `--start` and open the address it prints. From another computer use a tunnel with the **same** local port (the server accepts only `127.0.0.1:<its port>` and `localhost:<its port>`). See [Web dashboard, troubleshooting](web-dashboard.md#troubleshooting).

## No write controls on the web page

**Cause.** The page is locked (no token in this tab), the server runs with `--read-only`, or the token changed because the server restarted.

**Check.** The lock button in the top bar; a `read-only` label.

**Linux / macOS (bash)**

```bash
python3 ~/.claude/loop-kit/web/loop_web.py --token
```

**Windows (PowerShell 7)**

```powershell
python "$HOME\.claude\loop-kit\web\loop_web.py" --token
```

**Fix.** Open the printed address (it carries the token), or paste the token into the unlock dialog. Restart without `--read-only` to get write routes. Each tab unlocks on its own. See [The write token](web-dashboard.md#the-write-token).

## Windows: scripts are blocked

**Cause.** PowerShell's execution policy refuses unsigned scripts, or the files carry the "downloaded from the internet" mark from a `.zip`. The message says `running scripts is disabled on this system` or `is not digitally signed`.

**Check.**

**Windows (PowerShell 7)**

```powershell
Get-ExecutionPolicy -List
Get-Item .\loop\start.ps1 -Stream Zone.Identifier -ErrorAction SilentlyContinue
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

**Fix.** Install Python with `winget install --id Python.Python.3.12 -e`, turn off the `python.exe` "App execution alias" (Settings → Apps → Advanced app settings), or set `LOOP_PYTHON` to the real `python.exe` in `<kit home>\config.env`. This section is only on Windows.

## Line endings (CRLF)

**Cause.** Git for Windows with `core.autocrlf=true` checks text files out with CRLF line endings. Bash scripts then fail with `$'\r': command not found`, and loop files can show changes on every line.

**Check.**

**Linux / macOS (bash)**

```bash
git config --get core.autocrlf
file loop/run_loop.sh            # "with CRLF line terminators" means wrong
```

**Windows (PowerShell 7)**

```powershell
git config --get core.autocrlf
git ls-files --eol loop/ | Select-String 'w/crlf'
```

**Fix.** The install adds `.gitattributes` lines that keep the loop's files LF on every system. For an older checkout: `git add --renormalize loop/` and commit, or set `git config core.autocrlf input` in that repository.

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

**Cause.** Autostart is off (it is off until you turn it on per project), cron is not running, or (Windows) nobody logged on.

**Check.**

**Linux / macOS (bash)**

```bash
loop/autostart.sh status
grep watchdog loop/loop.log | tail -n 5
```

**Windows (PowerShell 7)**

```powershell
.\loop\autostart.ps1 status
Select-String -Path loop\loop.log -Pattern watchdog | Select-Object -Last 5
```

**Fix.** `loop/autostart.sh enable` (`.\loop\autostart.ps1 enable`); see [Start loops at boot](autostart.md).

## The sandbox cannot start

**Cause.** With `LOOP_SANDBOX` on, the runner checks the sandbox before each attempt and waits when it cannot start (it never runs a worker unconfined). Common reasons: bubblewrap missing, Ubuntu's AppArmor restriction on user namespaces, `srt` missing for `process`, Docker or Podman missing for `container`, or a sandbox mode other than `container` on native Windows.

**Check.**

**Linux / macOS (bash)**

```bash
python3 -B loop/engine/sandbox.py check
```

**Windows (PowerShell 7)**

```powershell
py -3 -B loop\engine\sandbox.py check
```

**Fix.** Install what the check names, or switch the mode: `python3 loop/controls.py set LOOP_SANDBOX off` (`py -3 loop\controls.py set LOOP_SANDBOX off`). See [Sandboxed workers](sandbox.md).

Next: [Concepts](concepts.md) · [Command line](cli.md) · [Security](security.md) · [Glossary](glossary.md)
