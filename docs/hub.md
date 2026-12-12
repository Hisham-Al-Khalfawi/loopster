# The hub

The hub is a web dashboard that also shows the Loopster projects of your other computers, all in one browser tab. You see a server at home, a laptop and a cloud machine side by side. For a project on another computer you get the same page as for a local one: its steps, the Live screen, chat, sessions, accounts, plan usage, cloud sessions and controls. The hub reaches the other computers over SSH (the secure connection you use to log in to them), so they do not need their own web dashboard running.

The hub finds a computer by itself when you open an SSH session to it from the hub computer. You allow it once by pasting one line into that session. Nothing reaches a computer until you do, and each computer decides how much the hub may do there.

Before you start: Loopster installed on this computer and on every other computer ([Install](install.md)), and an SSH server on the other computers. Read [Tokens and permissions](tokens.md) if other people will use the hub.

Contents: [How it works](#how-it-works) · [Start the hub](#start-the-hub) · [Find a machine through an SSH session](#find-a-machine-through-an-ssh-session) · [Remembered machines](#remembered-machines) · [Remove a machine](#remove-a-machine) · [Everything a project on another machine offers](#everything-a-project-on-another-machine-offers) · [Levels on both sides](#levels-on-both-sides) · [Change a machine's own level](#change-a-machines-own-level) · [Machines with an older Loopster](#machines-with-an-older-loopster) · [Set up a Windows hub](#set-up-a-windows-hub) · [Add a machine by hand](#add-a-machine-by-hand) · [The hosts file](#the-hosts-file) · [The remote buttons](#the-remote-buttons) · [Permissions](#permissions) · [If something goes wrong](#if-something-goes-wrong)

## How it works

The computer that shows the page is the **hub**. Each other computer is a **machine** (also called a host or a remote). The hub has two SSH keys made only for this: a **read key** and a **control key**. On each machine, these keys may run only Loopster's own commands. They cannot open a shell, copy files or forward ports.

Every 15 seconds or so, the hub connects to each machine with its read key and asks for a summary of its projects. When you open a project of that machine, the hub also reads its details, as far as the machine allows. A button you press goes over the control key. The hub never uses your SSH connection sharing. A machine it found by itself is reached only with the hub's keys, never your own SSH keys or agent. A machine you add by hand uses the key its hosts file entry names, or your usual key when it names none. If a machine does not answer, the hub keeps showing the last good data with its time and asks less often.

A machine can join in two ways:

- **Found by itself** (Loopster 4.12 on both computers): open an SSH session from the hub computer to the machine, and paste the line the hub shows. This is the easy way, explained below.
- **By hand:** write the machine into the hub's hosts file ([Add a machine by hand](#add-a-machine-by-hand)). Use it for a machine reached through another computer (a jump host), or with an older Loopster.

## Start the hub

On the hub computer, run:

```bash
loopster hub start
```

```powershell
loopster hub start
```

What you see: the address of the page, the same one as the [web dashboard](web-dashboard.md). Open it in your browser and unlock it with the write token. The hub looks for new machines only while it runs as a hub. A plain `loopster web` never reads your SSH sessions.

![The Overview page of a hub: project cards from this machine and two demo servers, and a card per server with its kit version and runners](images/web-hub.png)

## Find a machine through an SSH session

1. On the hub computer, open an SSH session to the machine the way you always do, for example `ssh me@server.example`. Keep it open.

   ```bash
   ssh me@server.example
   ```

   ```powershell
   ssh me@server.example
   ```

   The machine must already be in your `known_hosts` file: SSH asks you about its key the first time you connect. The hub never accepts a machine that SSH does not know.

2. Within about 15 seconds, the hub notices the session. Beside the **Machine** picker you see "1 new machine found". Click it: the Overview page shows a **New machine found** card for `me@server.example`.

3. On the card, choose how much this hub may do on that machine. The default is "See everything, change nothing". The levels are explained in [Levels on both sides](#levels-on-both-sides).

4. If the card shows **Create the hub keys**, press it once. The hub makes its two keys in your `.ssh` folder. It never replaces keys that exist.

5. The card shows one line for the machine's system, with tabs for the others. Press **Copy**, paste the line into your open SSH session on that machine and press Enter. On Linux or macOS the line looks like this:

   ```bash
   ~/.claude/loopster/bin/loopster hub allow --hub my-pc --level view --read AAAA… --control AAAA…
   ```

   On a Windows machine, the card offers a line for the Command Prompt and one for PowerShell:

   ```powershell
   & "$env:USERPROFILE\.claude\loopster\bin\loopster.cmd" hub allow --hub my-pc --level view --read AAAA… --control AAAA…
   ```

   What you see on the machine: what it did in plain words, the level before and after, and how to undo it. The line adds the hub's two keys to that machine's `authorized_keys` file, each limited to Loopster's commands. With `--level`, it also sets the machine's own level.

6. Press **Check now** on the card. The card goes away and the machine's projects show in the **Project** picker and on the Overview.

**Not now** hides the card for a day. **Remove** forgets the machine (see [Remove a machine](#remove-a-machine)).

Loopster installed somewhere else on that machine? Run `loopster hub allow` there with the same words. A machine with an older Loopster cannot run the line: update it first, or add it by hand.

When you choose "Full control" on the card, the card shows the security warning of [Levels on both sides](#levels-on-both-sides) beside the line. Read it before you paste.

## Remembered machines

The hub remembers every machine you allowed, in `hub-machines.json` in the kit home (Loopster's install folder, readable only by you). It keeps reading a remembered machine with no SSH session open, after a restart too, until you remove it. A machine that was found but never allowed is dropped 10 minutes after its last SSH session closes.

The hub keeps at most 30 remembered machines. When more are found, the page says "More machines found than the hub keeps: remove one to add another."

A remembered machine shows on the Overview as a server card, like a machine from the hosts file. Your hosts file is never changed.

## Remove a machine

1. On the Overview page, find the machine's server card and press **Remove from this hub**.
2. The machine leaves the pickers and the Overview. A session that is still open does not bring it back; a new SSH session finds it again.
3. The page shows one line to take the hub's keys off the machine too. Run it there:

   ```bash
   loopster hub forget --hub my-pc
   ```

   ```powershell
   loopster hub forget --hub my-pc
   ```

   What you see: the two key lines of that hub removed from the machine's `authorized_keys`. Until you run it, the keys still work there, but the hub no longer uses them.

## Everything a project on another machine offers

On the main page, the header has a **Machine** picker: "This machine", then each remembered machine and host, with a dot for its state and its level. The **Project** picker then lists that machine's projects. You can bookmark a project on another machine: its address is `/#h=<machine>&p=<project>`.

A line under the header says where you are, for example "demo-shop on build-box · See everything, change nothing · updated 5 s ago". Then the page works as for a local project:

- the steps, their details and reports, the charts, warnings and problems;
- the Live screen, following the running step as it works;
- the chat box: the machine's targets and conversation ([Chat](chat.md#chat-with-another-machine));
- the controls: runner buttons, the schedule, settings, notes, new steps, the queue and the program editor, as far as the level allows;
- stage gate questions and blocked steps: retry, resolve or skip.

The **Accounts and sessions** page has the same Machine picker. For another machine it shows its accounts with plan usage, its sessions with their live events, and its cloud sessions ([Accounts and sessions](sessions.md#sessions-on-other-machines)).

Some things stay on the hub and are never sent to the machine. These are the ◉ Monitor switch, the "seen" mark of the owner queue and the Live screen layout. The hub keeps them per machine and project.

A few things are never done through the hub, at any level. Accounts are added or removed, and hooks installed or removed, only in a terminal on that machine: the page shows the exact command with a **Copy** button. The machine's web tokens belong to that machine alone. Two machine settings, the remote level itself and the terminal chat channel, can be changed only by someone on that machine.

A part the level does not allow shows one lock line instead, such as "Needs 'Runner buttons' on both sides". The line gives the command to raise the level on the machine, and the card to raise it on the hub.

## Levels on both sides

The hub may do only what both sides allow. There are four levels:

| Level | What the page calls it | What the hub may do |
|---|---|---|
| `off` | Summary only | The projects' progress and their steps, read only. Nothing else. |
| `view` | See everything, change nothing | Also read the Live screen, sessions, accounts, plan usage, chat, cloud sessions, controls, stage gates and problems. |
| `actions` | Runner buttons | Also pause, resume, stop and kill runners, retry a blocked step, and set the schedule. |
| `full` | Full control | Also chat messages, cloud sessions, settings, notes, new steps, the queue, the program editor, upgrades, start at boot, stage gate answers and starting the machine scheduler. |

The **hub's side** is set per machine: on the found card, or later on the machine's server card (for a machine in the hosts file, the `control` key). The **machine's side** is its own setting `remote_control`, the same for every hub. The hub uses the lower of the two. A machine that does not say counts as `off`, and the machine checks its own level again on every request.

**Security warning.** A machine shows on this hub only after you paste one line into an SSH session on it. The hub then reads it with its own key, never with your SSH keys or agent. What the hub may do there is the lower of two levels: the one you set for the machine on this hub, and the one set on the machine itself. "See everything" lets it read the Live screen, sessions and chat. "Runner buttons" adds pause, stop and the schedule. "Full control" adds chat messages, cloud sessions, new steps and settings. With full control, Claude on that machine follows the hub's instructions and can do anything you can do there. Give it only to a hub you trust as much as that machine. Anyone who holds this hub's full token, or can read its keys, gets the same power. The machine's owner can lower the level at any time with one command there, and the hub can never raise it.

The hub's keys have no passphrase, because the hub reads without you. They sit in your `.ssh` folder, readable only by you. Whoever can read your files there can use them. Scoped tokens can limit what each person on the hub may do ([Tokens and the hub](tokens.md#tokens-and-the-hub)).

## Change a machine's own level

Only someone on the machine can set its level; a hub never can. On the machine, run:

```bash
python3 loopster/controls.py policy set remote_control view
```

```powershell
python loopster\controls.py policy set remote_control view
```

Use `off`, `view`, `actions` or `full`. Pasting a `hub allow` line with `--level` sets the same value. Lowering it takes effect at the hub's next request, for every hub.

## Machines with an older Loopster

A machine with Loopster 4.11 or older still works on the hub, as before: its projects in the picker, their progress and steps, and the runner buttons at its level. The parts that are new in 4.12 (the Live screen, sessions, chat, the new reads and buttons) show "Needs Loopster 4.12 on <machine>: run `loopster update` there." Update it, and the parts appear at the next refresh. A machine older than 4.0 shows an error. A machine with an older Loopster cannot run the pasted line: add it by hand.

## Set up a Windows hub

A Windows computer can be the hub too. It needs the SSH client that comes with Windows.

1. Open **Settings › System › Optional features** and check that **OpenSSH Client** is installed. Add it if it is missing.
2. In PowerShell, check it works:

   ```powershell
   ssh -V
   ```

   What you see: a version line such as `OpenSSH_for_Windows_9.5`.
3. Start the hub with `loopster hub start`, then open your SSH sessions from a PowerShell or Command Prompt window as usual.

On Windows the hub finds your SSH sessions a little slower on some computers (up to a minute). Windows cannot share SSH connections, so the hub opens a few connections of its own to each machine; it keeps them to about four at a time. Linux and macOS hubs need nothing extra.

## Add a machine by hand

Use this for a machine you reach through another computer (a jump host), which the hub never finds by itself, or for a machine with an older Loopster.

### Create the hub key

On the hub computer, run:

```bash
loopster hub key
```

```powershell
loopster hub key
```

This makes the key `~/.ssh/loop_hub_ed25519` (no passphrase, used only by the hub). It prints one line for Linux and macOS machines and one for Windows machines. The line starts with `command="…",restrict`, which allows only the summary command. Add `--remote-os posix` or `--remote-os windows` to print only one of them.

It needs `ssh-keygen`. Linux and macOS have it. On Windows, install the optional feature "OpenSSH Client".

### Put the key on the other computer

Copy the whole printed line, unchanged, to the machine.

- **Linux or macOS machine:** add it as a new line to `~/.ssh/authorized_keys` of the user who runs Loopster there.
- **Windows machine:** turn on the optional feature "OpenSSH Server". Add the line to `%USERPROFILE%\.ssh\authorized_keys`. For a user who is an administrator, Windows reads `%PROGRAMDATA%\ssh\administrators_authorized_keys` instead.

Then connect once by hand from the hub, so SSH learns the machine's key: `ssh -i ~/.ssh/loop_hub_ed25519 me@server.example`. Answer yes to the question about the machine's key.

For the buttons, create the second key with `loopster hub key --control`, add its line the same way, and set `control` and `control_identity` in the hosts file. On the machine, its owner sets its own level ([Change a machine's own level](#change-a-machines-own-level)).

### Test it

```bash
loopster hub test       # one line per host: ok, or why it failed
```

```powershell
loopster hub test
```

## The hosts file

The hub reads the list of hosts from `hosts.conf` in the kit home (Loopster's install folder, see [Install](install.md)). Each host is a name in brackets, then its lines:

```ini
[home-server]
ssh = me@server.example
identity = ~/.ssh/loop_hub_ed25519

[laptop]
ssh = me@laptop.local
port = 2222
os = windows
identity = ~/.ssh/loop_hub_ed25519
interval = 30
```

| Key | Default | What it means |
|---|---|---|
| `ssh` | needed | `user@host`, or a `Host` name from your SSH config. |
| `port` | `22` | The SSH port. |
| `identity` | your usual SSH key | The key file to use. Give the hub key here. |
| `os` | `auto` | `posix` (Linux, macOS), `windows`, or `auto` to find out. |
| `interval` | `15s` | How often to ask, from 5 seconds to a day. |
| `timeout` | `10s` | How long to wait for an answer, 1 to 120 seconds. |
| `control` | `off` | How much the hub may do there: `off`, `view`, `actions` or `full` ([Levels on both sides](#levels-on-both-sides)). |
| `control_identity` | `~/.ssh/loop_hub_ctl_ed25519` | The second key, used only for control. |

Lines starting with `#` are comments. The file allows at most 20 hosts. A file with any wrong line shows no host at all; `loopster hub test` names the line.

A machine in the hosts file uses your SSH config, so its `Host` names work. A machine found by itself ignores your SSH config and uses only the hub's keys.

## The remote buttons

On the hub page, open a project of another machine and unlock the page with the hub's write token. The controls show the buttons the level allows. A disabled button or a lock line says why.

A button sends one request over SSH. The machine's runner applies it between attempts, or at once when no runner is active. Notes, new steps and deferrals are committed by the machine's runner. Every request is written to the audit log on both sides (`hub-actions.log` and `remote-actions.log`), never with message text or setting values. The hub sends one request at a time per machine and at most 30 a minute. **Refresh** reads the machine's controls again.

## Permissions

A hub with scoped tokens checks each person's token before it acts. The found-machine cards need "see machines found from your SSH sessions, create the hub keys, hide or remove machines" (`hub.machines`). The same permission creates the hub keys and hides or removes a machine. Setting the hub's side of a machine's level needs "set how much this hub may do on a found machine" (`hub.levels`), marked as able to run code. Without it, the found card shows no level choice and the line leaves the machine's own level as it is. A token can also be limited to some machines. See [Tokens and the hub](tokens.md#tokens-and-the-hub).

## If something goes wrong

- **No "New machine found" card.** Check that the server runs as a hub (`loopster hub start`). Open the SSH session from the hub computer, as your own user, to a machine in your `known_hosts` file. Copying files with `scp`, `rsync` or `git` does not count, and a session through a jump host is never found: add that machine by hand.
- **The card stays after you pasted the line.** Read what the line printed on the machine. "This key is already allowed without the hub's limits" means an older line with that key is in `authorized_keys`: remove that line and paste again. Then press **Check now**.
- **"The hub key works on <machine> without its limits".** Someone added the hub key without its command limit, so it could open a shell there. The hub then reads only the summary and sends no action. Run the `hub allow` line there again, or remove that line.
- **A part of the page says "Needs Loopster 4.12".** Run `loopster update` on that machine.
- **A part shows a lock line.** Raise the level on both sides. On the machine, see [Change a machine's own level](#change-a-machines-own-level). On the hub, use the machine's card, or `control` in the hosts file.
- **`hub test` says permission denied.** The hub key is not in the machine's `authorized_keys`, or the line was changed. Copy it again from `loopster hub key`.
- **`hub test` says host key verification failed.** SSH does not know the machine yet. Connect once by hand from the hub.
- **A Windows machine does not answer.** Check that OpenSSH Server runs, and for an administrator use `administrators_authorized_keys`. Set `os = windows` in the hosts file. When the pasted line could not write the administrators file, it prints the two commands to run in an administrator terminal.
- **A Windows hub finds nothing.** Check that OpenSSH Client is installed (`ssh -V`) and that you opened the session with that `ssh`.
- **The buttons stay disabled.** Unlock the page with the write token. Then check both levels.
- **A machine shows old data.** It did not answer; the card shows since when. The hub tries again with growing gaps, up to five minutes.

Next: [Tokens and permissions](tokens.md) · [Web dashboard](web-dashboard.md) · [Documentation home](README.md)
