# Start loops at boot

This page explains how to keep a project's loop running across reboots and crashes: what `autostart` sets up on each system (cron on Linux and macOS, Task Scheduler on Windows), how to turn it on, off and check it, and how to use a systemd user unit or launchd instead if you prefer them.

Before you start: Loopster is installed and the project has a loop ([Install](install.md#install-a-loop-into-a-project)). Words in bold are defined in the [Glossary](glossary.md).

Contents: [What it does](#what-it-does) · [Enable, disable, check](#enable-disable-check) · [Linux: cron](#linux-cron) · [Linux: systemd instead of cron](#linux-systemd-instead-of-cron) · [macOS: cron or launchd](#macos-cron-or-launchd) · [Windows: Task Scheduler](#windows-task-scheduler) · [The boot hook](#the-boot-hook)

## What it does

Autostart is off for every project until you turn it on; installing a loop never enables it. Each project opts in on its own, and its entries name only that project.

Turning it on registers two triggers that both run the project's **watchdog** (`loop/watchdog.sh`, `loop\watchdog.ps1`):

- **at boot** (Linux, macOS) or **at logon** (Windows), after 60 seconds;
- **every 5 minutes**.

The watchdog starts the **runner** only when all of these hold: no stop flag is set (`loop/start.sh --stop` sets one), no runner is active, no kit upgrade is in progress, and there is work (an unchecked step or a queued phase). Otherwise it does nothing and logs nothing. So a loop you stopped stays stopped, and a finished loop is not restarted.

| System | What `enable` uses | Runs while |
|---|---|---|
| Linux | your user crontab (`@reboot` + `*/5`) | the machine is up, logged on or not |
| macOS | your user crontab | the machine is up |
| Windows | a Task Scheduler task `\loop-kit\<runner name>` (at logon + every 5 minutes) | you are logged on |
| WSL2 | the Linux crontab inside the distribution | the distribution runs (see [WSL2](install.md#wsl2)) |

## Enable, disable, check

Run from the project's root folder.

**Linux / macOS (bash)**

```bash
loop/autostart.sh enable     # add (or refresh) this project's two cron lines
loop/autostart.sh status     # autostart: enabled|disabled, and the lines
loop/autostart.sh disable    # remove them
```

**Windows (PowerShell 7)**

```powershell
.\loop\autostart.ps1 enable      # create (or refresh) this project's scheduled task
.\loop\autostart.ps1 status      # autostart: enabled|disabled, and the triggers
.\loop\autostart.ps1 disable     # remove the task
```

`loop/start.sh --status` (`.\loop\start.ps1 -Status`) also shows whether autostart is on. Exit codes: 0 done, 1 the crontab or task could not be read or written, 2 the repository path cannot be used (see below), 3 no cron or no Task Scheduler, 64 wrong usage.

Watchdog actions go to `loop/loop.log` as lines starting with `watchdog:`.

## Linux: cron

`enable` adds two lines to your crontab, each ending with a comment that names the project (`# loop-kit <hash> <path>`); every other line of your crontab stays byte for byte. It also writes `loop/.state/env` with the `PATH` and `HOME` the watchdog needs, because cron starts jobs with an almost empty environment. That file never holds a secret.

The path of the repository must not contain `'`, `%` or a newline (cron turns `%` into a newline); `enable` refuses such a path with exit 2. Move the repository to a plain path.

If your system has no `crontab` command, install cron and enable its service, then run `enable` again:

**Linux / macOS (bash)**

```bash
sudo apt install cron && sudo systemctl enable --now cron            # Debian, Ubuntu
sudo dnf install cronie && sudo systemctl enable --now crond         # Fedora, RHEL
sudo pacman -S cronie && sudo systemctl enable --now cronie          # Arch
```

This section is only on Linux; Windows uses [Task Scheduler](#windows-task-scheduler).

## Linux: systemd instead of cron

If you prefer systemd, a user timer can run the same watchdog. Loopster does not write these files for you; `autostart.sh` manages cron only, so use one or the other, not both. A user unit runs at boot only when lingering is on for your user.

**Linux / macOS (bash)**

```bash
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/loop-acme-shop.service <<'EOF'
[Unit]
Description=Loopster watchdog for acme-shop

[Service]
Type=oneshot
ExecStart=/bin/bash <repo>/loop/watchdog.sh
EOF
cat > ~/.config/systemd/user/loop-acme-shop.timer <<'EOF'
[Unit]
Description=Run the Loopster watchdog for acme-shop

[Timer]
OnBootSec=60
OnUnitActiveSec=5min

[Install]
WantedBy=timers.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now loop-acme-shop.timer
sudo loginctl enable-linger "$USER"        # run at boot without a login
```

Replace `<repo>` with the repository's absolute path. A systemd service has a small `PATH`: run `loop/autostart.sh enable` once and then `disable` to have `loop/.state/env` written (the watchdog reads it), or add `Environment=PATH=…` with the folders of `claude`, `git`, `tmux` and `python3`. Check with `systemctl --user list-timers`. This section is only on Linux.

## macOS: cron or launchd

`loop/autostart.sh enable` works on macOS with the user crontab, as on Linux. macOS may ask you to allow `cron` "Full Disk Access" (System Settings → Privacy & Security) when your repository sits in a protected folder such as Documents or Desktop; a repository under your home folder outside those needs nothing.

If you prefer launchd, a user agent can run the watchdog every 5 minutes and at login. Loopster does not write it for you.

**Linux / macOS (bash)**

```bash
cat > ~/Library/LaunchAgents/dev.loopster.acme-shop.plist <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>dev.loopster.acme-shop</string>
  <key>ProgramArguments</key>
  <array><string>/bin/bash</string><string>-lc</string><string><repo>/loop/watchdog.sh</string></array>
  <key>RunAtLoad</key><true/>
  <key>StartInterval</key><integer>300</integer>
</dict>
</plist>
EOF
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.loopster.acme-shop.plist
launchctl print gui/$(id -u)/dev.loopster.acme-shop | head     # check
launchctl bootout gui/$(id -u)/dev.loopster.acme-shop          # remove
```

`bash -lc` loads your login shell's `PATH`, which must include the Homebrew GNU tools ([macOS install](install.md#macos)). This section is only on macOS.

## Windows: Task Scheduler

`.\loop\autostart.ps1 enable` creates one task, `\loop-kit\<runner name>`, whose description is the repository path. It has two triggers (at logon of your user after 60 seconds, and every 5 minutes) and one action that runs `loop\watchdog.ps1` with `pwsh -NoProfile -ExecutionPolicy Bypass`. It also writes `loop\.state\start-env` with the `PATH` the watchdog needs. No other task is touched.

The task runs **only while you are logged on**, so Loopster never stores your Windows password. Locking the screen is fine; signing out ends the runner, and the interrupted step is resumed at the next logon. To run loops with nobody logged on, use WSL2 with cron, or create a task "Run whether user is logged on or not" yourself in Task Scheduler (it stores your password; Loopster does not automate that).

Check it in Task Scheduler (`taskschd.msc`, folder `loop-kit`) or:

**Windows (PowerShell 7)**

```powershell
Get-ScheduledTask -TaskPath '\loop-kit\' | Format-Table TaskName, State
```

The repository path must not contain `"` or a newline (exit 2). This section is only on Windows.

## The boot hook

After a reboot, the first watchdog run starts `loop/on_boot.sh` (`loop\on_boot.ps1` on Windows) before the runner, once per boot, when that file exists. Use it to start what your steps need, such as a database container. Loopster never ships or overwrites it; its output goes to `loop/loop.log`.

**Linux / macOS (bash)**

```bash
printf '#!/usr/bin/env bash\ndocker compose up -d db\n' > loop/on_boot.sh
chmod +x loop/on_boot.sh
```

**Windows (PowerShell 7)**

```powershell
Set-Content loop\on_boot.ps1 'docker compose up -d db'
```

Next: [Command line](cli.md) · [Troubleshooting](troubleshooting.md) · [Concepts](concepts.md)
