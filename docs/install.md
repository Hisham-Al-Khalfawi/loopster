# Install Loopster

This page installs Loopster on Linux, macOS, native Windows or WSL2, checks the install, updates it and removes it. Every command is given for **Linux / macOS (bash)** first and **Windows (PowerShell 7)** second.

Before you start:

- You need [Claude Code](https://code.claude.com/docs) (the `claude` command) and a Claude subscription or an API account. Every [step](glossary.md) Loopster runs is a real Claude Code session and uses your plan's limits or API credits, unless you let [another agent](agents.md) run it.
- You need a user account on the machine. Loopster installs into your own Claude Code configuration folder and needs no administrator rights (only the system packages below may need `sudo` or an elevated prompt).
- Read [Security](security.md) before you run Loopster on a machine that matters: workers run unattended.

Contents: [What setup writes](#what-setup-writes) · [Linux](#linux) · [macOS](#macos) · [Windows](#windows) · [WSL2](#wsl2) · [Claude Code plugin](#claude-code-plugin) · [Download a release](#download-a-release-and-check-it) · [Setup options](#setup-options) · [Check the install](#check-the-install) · [Install Loopster into a project](#install-loopster-into-a-project) · [Update](#update) · [Upgrading from older versions](#upgrading-from-older-versions) · [Uninstall](#uninstall) · [If something goes wrong](#if-something-goes-wrong)

## What setup writes

Setup (`setup.sh` on Linux and macOS, `setup.ps1` on Windows) writes into your Claude Code configuration folder, `<claude home>`: `~/.claude` on Linux and macOS, `$HOME\.claude` on Windows, or the folder in `CLAUDE_CONFIG_DIR` when that variable is set.

| What | Where | Notes |
|---|---|---|
| The kit (runner, scripts, web dashboard, demo, `bin/loopster`) | `<claude home>/loopster/` — Loopster's install directory, called `<kit home>` in these docs | Replaced on every update. The Windows `.ps1` scripts are installed on every OS. |
| The two skills `loopster-program` and `loopster-status` | `<claude home>/skills/` | Claude Code uses them when you ask for long work or for Loopster status. |
| A marked block of standing rules | `<claude home>/CLAUDE.md`, between `<!-- loopster:begin -->` and `<!-- loopster:end -->` | The rest of the file is kept, and a backup `CLAUDE.md.bak-loopster-<time>` is written first. |
| Machine settings | `<kit home>/config.env` | Only on an upgrade from a 3.x kit (it keeps the 3.x defaults). Never overwritten. A fresh install writes none; see `<kit home>/config.env.example`. |

Setup never touches a project. A project gets Loopster only when you (or Claude Code, through the `loopster-program` skill) install it there: see [Install Loopster into a project](#install-loopster-into-a-project).

Setup is idempotent: running it again updates the kit, the skills and the block, and keeps everything else.

## Linux

Requirements: `bash` 4 or later, `git`, `python3` 3.9 or later, `tmux`, `flock` and `setsid` (util-linux), `timeout` (coreutils). Most distributions have all of them except `tmux`.

**Debian, Ubuntu (bash)**

```bash
sudo apt update
sudo apt install -y git python3 tmux util-linux coreutils
```

**Fedora, RHEL, Rocky, Alma (bash)**

```bash
sudo dnf install -y git python3 tmux util-linux coreutils
```

**Arch, Manjaro (bash)**

```bash
sudo pacman -S --needed git python tmux util-linux coreutils
```

Optional, only for the [sandbox](sandbox.md) modes `repo` and `strict`: `bubblewrap` and `socat` (same package names in `apt`, `dnf` and `pacman`).

Install Claude Code and log in once (an unattended worker cannot answer a login prompt):

**Linux / macOS (bash)**

```bash
curl -fsSL https://claude.ai/install.sh | bash
claude              # log in once, then /exit
```

Install Loopster:

**Linux / macOS (bash)**

```bash
git clone https://github.com/halkhalfawi-cpu/loopster.git
cd loopster
./setup.sh          # installs into ~/.claude/loopster/ and runs the self-test (15 to 25 minutes)
```

This section is only on Linux; the Windows commands are in [Windows](#windows).

## macOS

macOS ships `bash` 3.2 and BSD tools. Loopster's shell scripts need `bash` 4 or later and the GNU tools, so install them with [Homebrew](https://brew.sh) and put them before the system's in `PATH`. The CI tests macOS this way.

**macOS (bash or zsh)**

```bash
brew install bash coreutils flock tmux util-linux git python
```

Add these lines to `~/.zshrc` (the default shell) or `~/.bash_profile`, then open a new terminal:

**macOS (bash or zsh)**

```bash
export PATH="$(brew --prefix coreutils)/libexec/gnubin:$(brew --prefix util-linux)/bin:$(brew --prefix util-linux)/sbin:$(brew --prefix)/bin:$PATH"
```

Check that the right tools come first:

**macOS (bash or zsh)**

```bash
bash --version | head -n 1        # GNU bash, version 5.x
command -v timeout flock setsid   # three paths under $(brew --prefix)
```

Then install Claude Code and Loopster with the Linux / macOS commands in [Linux](#linux) (`curl … install.sh`, `git clone`, `./setup.sh`). Claude Code also installs with `brew install --cask claude-code`.

Autostart on macOS uses `crontab`, like Linux (see [Autostart](autostart.md)). This section is only on macOS; the Windows commands are in [Windows](#windows).

## Windows

Loopster runs natively on Windows 10 1903 or later and Windows 11 with PowerShell 7. The PowerShell scripts sit beside the bash ones and keep the same files, so a repository works on both. Windows PowerShell 5.1 (the `powershell.exe` that ships with Windows) is not enough: every script needs PowerShell 7.2 or later (`pwsh.exe`).

Install the requirements with `winget` (in any PowerShell or Command Prompt window):

**Windows (PowerShell 7)**

```powershell
winget install --id Microsoft.PowerShell -e        # PowerShell 7 (pwsh)
winget install --id Git.Git -e                     # Git for Windows (its bash.exe runs Verify: lines in bash syntax)
winget install --id Python.Python.3.12 -e          # Python 3.9 or later, with the py launcher
winget install --id OpenJS.NodeJS.LTS -e           # optional: only for the web tests and screenshots
winget install --id Anthropic.ClaudeCode -e        # Claude Code
```

If `winget` has no Claude Code package on your machine, use the native installer instead: `irm https://claude.ai/install.ps1 | iex`.

Open a **new** PowerShell 7 window (`pwsh`) so the new `PATH` applies, log in to Claude Code once, and install Loopster:

**Windows (PowerShell 7)**

```powershell
claude                                                           # log in once, then /exit
git clone https://github.com/halkhalfawi-cpu/loopster.git
cd loopster
pwsh -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1        # installs into $HOME\.claude\loopster\ and runs the self-test
```

Notes for Windows:

- **Execution policy.** Run the scripts as shown, with `-ExecutionPolicy Bypass`: it applies to that one process and changes no machine policy. Every command Loopster writes itself (scheduled task, detached runner, hook) passes it too. Files unpacked from a downloaded `.zip` carry the "downloaded from the internet" mark, which the default `RemoteSigned` policy refuses; clear it with `Get-ChildItem -Recurse .\loopster-<version> | Unblock-File`.
- **Python.** Loopster finds Python in this order: `LOOPSTER_PYTHON` (environment or `config.env`), `py -3`, `python`, `python3`. It skips the Microsoft Store stub under `…\WindowsApps\`, which opens the Store instead of running Python. Named time zones (such as `Europe/Berlin`) need `py -3 -m pip install tzdata`; offsets such as `+3` and `UTC` work without it.
- **Paths.** Keep repositories on a local drive. Network drives and a checkout shared with WSL are not supported while Loopster runs.

This section is only on Windows; the Linux and macOS commands are in [Linux](#linux) and [macOS](#macos).

## WSL2

Inside a WSL2 distribution (for example Ubuntu), Loopster is the Linux version: follow [Linux](#linux) in the WSL terminal. WSL2 is also the way to get every [sandbox](sandbox.md) mode on a Windows PC, because Claude Code's own sandbox does not run on native Windows.

**WSL2 (bash, inside the distribution)**

```bash
sudo apt update && sudo apt install -y git python3 tmux util-linux coreutils
curl -fsSL https://claude.ai/install.sh | bash
git clone https://github.com/halkhalfawi-cpu/loopster.git ~/loopster
cd ~/loopster && ./setup.sh
```

From Windows, open a WSL terminal with:

**Windows (PowerShell 7)**

```powershell
wsl --install -d Ubuntu      # first time only, then restart if asked
wsl                          # opens the distribution's shell; run the bash lines above there
```

Rules for WSL2:

- Keep repositories in the Linux file system (`~/…`), not under `/mnt/c/…`: it is much faster and file locks work.
- Do not run a Windows runner and a WSL runner on the same checkout.
- The web dashboard listens on `127.0.0.1` inside WSL; WSL2 forwards it, so the Windows browser opens the address it prints.

## Claude Code plugin

Loopster is also a Claude Code plugin: an optional route for people who manage Claude Code extensions with `/plugin`. The plugin gives the two skills (named `loopster:program` and `loopster:status`) and a command `/loopster:setup` that runs setup for the rest (the install directory and the `CLAUDE.md` block). Setup through the script, above, stays the main route; use one route, not both.

**All systems (inside Claude Code)**

```text
/plugin marketplace add halkhalfawi-cpu/loopster
/plugin install loopster@loopster
/loopster:setup
```

The same from a shell:

**Linux / macOS (bash)**

```bash
claude plugin marketplace add halkhalfawi-cpu/loopster
claude plugin install loopster@loopster
claude "/loopster:setup"
```

**Windows (PowerShell 7)**

```powershell
claude plugin marketplace add halkhalfawi-cpu/loopster
claude plugin install loopster@loopster
claude "/loopster:setup"
```

`/loopster:setup` runs `setup.sh --from-plugin` (Linux, macOS) or `setup.ps1 -FromPlugin` (Windows): everything setup does, except copying the skills, which the plugin provides. After `/plugin update`, run `/loopster:setup` again to update the kit itself.

## Download a release and check it

Instead of `git clone`, you can download a release from the repository's Releases page: `loopster-<version>.tar.gz` (Linux, macOS) or `loopster-<version>.zip` (Windows), each with a `.sha256` file. Check the checksum before you run anything from it.

**Linux / macOS (bash)**

```bash
gh release download v4.10.1 -R halkhalfawi-cpu/loopster -p 'loopster-4.10.1.tar.gz*'   # or download both files in the browser
sha256sum -c loopster-4.10.1.tar.gz.sha256          # macOS without coreutils: shasum -a 256 -c loopster-4.10.1.tar.gz.sha256
tar xzf loopster-4.10.1.tar.gz
cd loopster-4.10.1 && ./setup.sh
```

**Windows (PowerShell 7)**

```powershell
gh release download v4.10.1 -R halkhalfawi-cpu/loopster -p 'loopster-4.10.1.zip*'      # or download both files in the browser
$want = (Get-Content .\loopster-4.10.1.zip.sha256).Split(' ')[0]
$got  = (Get-FileHash .\loopster-4.10.1.zip -Algorithm SHA256).Hash.ToLower()
if ($got -eq $want) { 'checksum OK' } else { throw 'checksum MISMATCH: do not use this file' }
Expand-Archive .\loopster-4.10.1.zip .
Get-ChildItem -Recurse .\loopster-4.10.1 | Unblock-File
cd .\loopster-4.10.1; pwsh -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
```

## Setup options

| Linux / macOS | Windows | What it does |
|---|---|---|
| `./setup.sh` | `.\setup.ps1` | Install or update, then run the self-test. |
| `./setup.sh --no-test` | `.\setup.ps1 -NoTest` | Install or update without the self-test. |
| `./setup.sh --dry-run` | `.\setup.ps1 -DryRun` | Write nothing: print the `config.env` it would write and the diff of the `CLAUDE.md` block. |
| `./setup.sh --from-plugin` | `.\setup.ps1 -FromPlugin` | Everything except the skills, which the [Claude Code plugin](#claude-code-plugin) provides; removes skill copies an earlier script install left. `/loopster:setup` runs this. |
| `./setup.sh --repo <repo>` | `.\setup.ps1 -Repo <repo>` | Also install or upgrade Loopster in that project (repeatable; refused while its runner runs). |
| `./setup.sh --help` | `.\setup.ps1 -Help` | Print the usage. |

Two environment variables change where things go:

- `CLAUDE_CONFIG_DIR`: Claude Code's own setting for its configuration folder. When it is set, setup installs into it instead of `~/.claude`, and the runner and every tool read the kit from there. Set it the same way for setup, for Claude Code and for Loopster.
- `LOOPSTER_HOME`: puts the kit somewhere else than `<claude home>/loopster`. Tools that look for the kit honour it; leave it unset unless you have a reason.

**Linux / macOS (bash)**

```bash
CLAUDE_CONFIG_DIR="$HOME/.claude-work" ./setup.sh --dry-run    # see what would change
CLAUDE_CONFIG_DIR="$HOME/.claude-work" ./setup.sh
```

**Windows (PowerShell 7)**

```powershell
$env:CLAUDE_CONFIG_DIR = "$HOME\.claude-work"
pwsh -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1 -DryRun   # see what would change
pwsh -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
```

## Check the install

The kit version, the skills and the `CLAUDE.md` block should all be there, and the self-test should end with `selftest: ALL PASS`. Setup runs the self-test itself unless you passed `--no-test` / `-NoTest`. The command `loopster doctor` checks the machine, Claude Code and the current project in one command; each line it prints is marked ok, warn or FAIL.

**Linux / macOS (bash)**

```bash
~/.claude/loopster/bin/loopster version
~/.claude/loopster/bin/loopster doctor             # one line per check, then the summary
ls ~/.claude/skills/ | grep loopster-              # loopster-program, loopster-status
grep -c 'loopster:begin' ~/.claude/CLAUDE.md       # 1
bash ~/.claude/loopster/selftest.sh | tail -n 1    # selftest: ALL PASS (15 to 25 minutes)
claude --version
```

**Windows (PowerShell 7)**

```powershell
& "$HOME\.claude\loopster\bin\loopster.ps1" version
& "$HOME\.claude\loopster\bin\loopster.ps1" doctor                        # one line per check, then the summary
Get-ChildItem "$HOME\.claude\skills" -Name | Select-String loopster-         # loopster-program, loopster-status
(Select-String -Path "$HOME\.claude\CLAUDE.md" -Pattern 'loopster:begin').Count   # 1
pwsh -NoProfile -ExecutionPolicy Bypass -File "$HOME\.claude\loopster\selftest.ps1"   # ends with selftest: ALL PASS
claude --version
```

Then try the demo. It builds two fictional projects, runs a stand-in runner (it does not call Claude) and opens the web dashboard read-only; open the address it prints and press Ctrl+C to end it.

**Linux / macOS (bash)**

```bash
~/.claude/loopster/bin/loopster demo
```

**Windows (PowerShell 7)**

```powershell
& "$HOME\.claude\loopster\bin\loopster.ps1" demo
```

![loopster doctor in a terminal: one line per check (shell, git, Python, Node, tmux, Claude Code, sign-in, the project, its settings, adoption, disk, web port), each marked ok, and the summary 0 FAIL, 0 warn, 18 checks.](images/cli-doctor.png)

## Install Loopster into a project

A project is a git repository with its own `loopster/` folder. Normally Claude Code installs it for you the first time you ask for long work in that repository (see [Claude Code](claude-code.md)). By hand:

**Linux / macOS (bash)**

```bash
~/.claude/loopster/install.sh <repo>
```

**Windows (PowerShell 7)**

```powershell
pwsh -NoProfile -ExecutionPolicy Bypass -File "$HOME\.claude\loopster\install.ps1" <repo>
```

It copies the scripts into `<repo>/loopster/`, creates `loopster/RULES.md` when it is missing, adds the runtime files to `.gitignore` and `.gitattributes`, and commits exactly those paths. It refuses outside a git repository, in your home folder or `/`, and while that project's runner is running. It never overwrites your `RULES.md`, tasks, progress or archive. See [Writing programs](writing-programs.md) for the first phase.

## Update

Update the machine install, then each project's Loopster. A project keeps running its own copy of the kit until you upgrade it, so an update never changes a running project.

**Linux / macOS (bash)**

```bash
cd loopster && git pull && ./setup.sh
# each project, when its runner is not running:
~/.claude/loopster/install.sh <repo>
# or let a running project upgrade itself at the next phase boundary:
cd <repo> && python3 loopster/controls.py upgrade --at program
```

**Windows (PowerShell 7)**

```powershell
cd loopster; git pull; pwsh -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
# each project, when its runner is not running:
pwsh -NoProfile -ExecutionPolicy Bypass -File "$HOME\.claude\loopster\install.ps1" <repo>
# or let a running project upgrade itself at the next phase boundary:
cd <repo>; py -3 loopster\controls.py upgrade --at program
```

With a release download, unpack the new version and run its setup the same way. With the plugin, run `/plugin update loopster@loopster`, then `/loopster:setup`. `upgrade --at step` upgrades at the next step boundary instead; `upgrade --cancel` drops a pending upgrade.

<!-- names: old-begin -->
## Upgrading from loop-kit

<a id="upgrading-from-older-versions"></a>

Versions before 4.9 were called loop-kit. Every old name still works until Loopster 5.0, and prints a one-line notice at most once a day that names the new one. Switch to the new names when it suits you.

| Old name | New name |
|---|---|
| the `loop-kit` command (`loop-kit doctor`, `loop-kit web`, …) | `loopster` (`loopster doctor`, `loopster web`, …) |
| the kit home `~/.claude/loop-kit/` | `~/.claude/loopster/` (setup leaves a `loop-kit` link) |
| a project's `loop/` folder, `loop/loop.log`, `loop/run_loop.sh` | `loopster/`, `loopster/loopster.log`, `loopster/runner.sh` (install leaves a `loop` link) |
| `LOOP_*` settings, such as `LOOP_SANDBOX` and `LOOP_KIT_HOME` | `LOOPSTER_*`, such as `LOOPSTER_SANDBOX`, and `LOOPSTER_HOME` |
| the skills `loop-program` and `loop-status` (plugin: `loopster:loop-program`, `loopster:loop-status`) | `loopster-program` and `loopster-status` (plugin: `loopster:program`, `loopster:status`) |
| "loop status", "watch the loop", "loop web", "loop dashboard", `/loop-status` | "loopster status", "watch Loopster", "loopster web", "loopster dashboard", `/loopster-status` |
| the markers `<!-- loop-kit:begin -->` and `<!-- loop-kit:end -->` in `CLAUDE.md` | `<!-- loopster:begin -->` and `<!-- loopster:end -->` |

When both an old and a new setting are set, the new one wins.

How a 4.x project moves to the new names:

1. Run setup of the new version (see [Update](#update)). It moves the kit home, rewrites the `LOOP_*` keys in `config.env`, installs the new skills and replaces the marked block in `CLAUDE.md`.
2. Stop the project's runner, then install the new kit into the project: `~/.claude/loopster/install.sh <repo>` (Windows: `pwsh -NoProfile -ExecutionPolicy Bypass -File "$HOME\.claude\loopster\install.ps1" <repo>`). It refuses while the runner runs.
3. Install moves `loop/` to `loopster/` with `git mv`, renames the log, rewrites the settings keys in `models.conf` and the controls overlay, updates `.gitignore`, `.gitattributes`, parked branches and the autostart entry, and leaves a `loop` link. It commits exactly those paths as `chore(loopster): move loop/ to loopster/`.
4. Start the runner again with `loopster/start.sh` (`.\loopster\start.ps1`) and check that `--status` shows the same phase and step.

Install never edits the text of your tasks, rules, progress or `CLAUDE.md` files. When they still name old paths, the owner queue gets a line with the exact replacement. A project with a pending upgrade (`controls.py upgrade --at program`) moves by itself at the next phase boundary.
<!-- names: old-end -->

## Uninstall

Uninstall removes the machine install: `<kit home>` (kit, web dashboard, `config.env`), the skills `loopster-program` and `loopster-status`, and the block in `<claude home>/CLAUDE.md` (the rest of that file is kept). It lists what goes and asks first; it asks separately before it removes `config.env` and the `CLAUDE.md` backups. `--yes` / `-Yes` removes without asking.

It keeps every project's `loopster/` folder: those projects keep working on their own copy of the kit, including their autostart entries. Stop a project's runner first if you want it gone too.

**Linux / macOS (bash)**

```bash
cd <repo> && loopster/start.sh --stop && loopster/autostart.sh disable     # for each project you want to stop
~/.claude/loopster/uninstall.sh
```

**Windows (PowerShell 7)**

```powershell
cd <repo>; .\loopster\start.ps1 -Stop; .\loopster\autostart.ps1 disable    # for each project you want to stop
pwsh -NoProfile -ExecutionPolicy Bypass -File "$HOME\.claude\loopster\uninstall.ps1"
```

To remove a project's Loopster as well, delete its `loopster/` folder and commit that in the project. With the plugin, also run `/plugin uninstall loopster@loopster`.

## If something goes wrong

- **Setup or the self-test fails.** Run `~/.claude/loopster/bin/loopster doctor` (Windows: `& "$HOME\.claude\loopster\bin\loopster.ps1" doctor`). Each line marked FAIL says what is missing, such as `tmux` or a Python that is too old. Install it and run setup again.
- **macOS prints bash errors such as `declare: -A: invalid option`.** The system bash 3.2 comes first in `PATH`. Add the `PATH` line in [macOS](#macos) and open a new terminal.
- **Windows refuses to run a script.** Run it with `-ExecutionPolicy Bypass` as shown, and unblock files from a downloaded `.zip`: see [Windows: scripts are blocked](troubleshooting.md#windows-scripts-are-blocked).
- **Install into a project is refused.** The folder is not a git repository, or that project's runner is running. Run `git init` first, or stop the runner with `loopster/start.sh --stop`.

More answers by symptom: [Troubleshooting](troubleshooting.md).

Next: [Concepts](concepts.md) · [Use it from Claude Code](claude-code.md) · [Command line](cli.md) · [Troubleshooting](troubleshooting.md)
