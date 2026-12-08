# The hub

The hub is a web dashboard that also shows the Loopster projects of your other computers. You see a server at home, a laptop and a cloud machine on one page. It reaches them over SSH and only reads, unless both sides agree to more. This page explains the hosts file, the SSH keys from Linux, macOS and Windows, the read-only default, the control levels and the remote buttons.

Before you start: Loopster installed on this computer and on every other computer ([Install](install.md)), and an SSH server on the other computers. Read [Tokens and permissions](tokens.md) if other people will use the hub.

Contents: [How it works](#how-it-works) · [Create the hub key](#create-the-hub-key) · [Put the key on the other computer](#put-the-key-on-the-other-computer) · [The hosts file](#the-hosts-file) · [Test and start](#test-and-start) · [Read-only by default](#read-only-by-default) · [Control levels](#control-levels) · [The remote's own limit](#the-remotes-own-limit) · [The remote buttons](#the-remote-buttons) · [If something goes wrong](#if-something-goes-wrong)

## How it works

The computer that shows the page is the **hub**. Each other computer is a **host** (also called a remote). Every 15 seconds, the hub opens an SSH connection to each host and asks for a summary of its projects. The host's Loopster answers and the connection closes.

The hub uses its own SSH key, made only for this. On the host, that key may run one command: the summary. It cannot open a shell, copy files or forward ports. If a host does not answer, the hub keeps showing the last good data with its time and asks less often.

## Create the hub key

On the hub computer, run:

```bash
loopster hub key
```

```powershell
loopster hub key
```

This makes the key `~/.ssh/loop_hub_ed25519` (no passphrase, used only by the hub). It prints one line for Linux and macOS hosts and one for Windows hosts. The line starts with `command="…",restrict`, which allows only the summary command. Add `--remote-os posix` or `--remote-os windows` to print only one of them.

It needs `ssh-keygen`. Linux and macOS have it. On Windows, install the optional feature "OpenSSH Client".

## Put the key on the other computer

Copy the whole printed line, unchanged, to the host.

- **Linux or macOS host:** add it as a new line to `~/.ssh/authorized_keys` of the user who runs Loopster there.
- **Windows host:** turn on the optional feature "OpenSSH Server". Add the line to `%USERPROFILE%\.ssh\authorized_keys`. For a user who is an administrator, Windows reads `%PROGRAMDATA%\ssh\administrators_authorized_keys` instead.

Then connect once by hand from the hub, so SSH learns the host's key: `ssh -i ~/.ssh/loop_hub_ed25519 me@server.example`. Answer yes to the question about the host's key. The hub accepts only hosts that SSH already knows.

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
| `control` | `off` | How much the hub may change there: `off`, `actions` or `full` ([Control levels](#control-levels)). |
| `control_identity` | `~/.ssh/loop_hub_ctl_ed25519` | The second key, used only for control. |

Lines starting with `#` are comments. The file allows at most 20 hosts. A file with any wrong line shows no host at all; `loopster hub test` names the line.

## Test and start

```bash
loopster hub test       # one line per host: ok, or why it failed
loopster hub start      # start the web dashboard as a hub
```

![The Overview page of a hub: project cards from this machine and two demo servers, and a card per server with its kit version and runners](images/web-hub.png)

```powershell
loopster hub test
loopster hub start
```

The hub page opens at the same address as the [web dashboard](web-dashboard.md). Its Overview shows this computer and one card per host, with each project's state and problem count. Click a project to see its steps, read only. A host with a Loopster older than 4.8 shows no statistics. The hub page has no Docs viewer, so its tips have no "Learn more" link; read this page instead.

## Read-only by default

With the setup above, the hub can only read. Every host has `control = off`, and the key may only run the summary command. Nobody on the hub page can pause, change or start anything on another computer.

## Control levels

You can let the hub act on a host. There are three levels:

- **`off`** (default): read only.
- **`actions`**: the runner buttons (pause, resume, stop, stop after the program, kill) and scheduled controls. These act only on the work already planned. They cannot add work.
- **`full`**: also the settings, notes, new steps, deferrals, the queue, the program editor, upgrades, start at boot and the notification test.

**Warning.** Whoever holds this hub's write token can run code on every host at `full`. A new step or a new program gives that host's workers new instructions, and they carry them out with that host's permissions. Set `full` only for computers whose owner trusts everyone who holds the hub token. Scoped tokens can limit this ([Tokens and the hub](tokens.md#tokens-and-the-hub)).

To turn control on for a host:

1. On the hub, create the second key: `loopster hub key --control`. It prints a line that allows only control requests.
2. Add that line to the host's `authorized_keys`, as before.
3. In `hosts.conf`, under that host, add `control = actions` (or `full`) and `control_identity = ~/.ssh/loop_hub_ctl_ed25519`.
4. On the host, its owner allows it too (see the next part).

Chat, the machine policy, tokens, accounts, sessions and cloud sessions never work through the hub.

## The remote's own limit

Each host decides how much control it accepts, whatever the hub says. This is the machine policy key `remote_control`: `off` (default), `actions` or `full`. Only someone on the host itself can set it; a hub never can.

```bash
python3 loopster/controls.py policy set remote_control actions
```

```powershell
python loopster\controls.py policy set remote_control actions
```

The hub then uses the lower of the two levels. A hub at `full` and a host at `actions` gives `actions`. A host that does not report its limit counts as `off`.

## The remote buttons

On the hub page, open a project of a host and unlock the page with the hub's write token. The panel **Controls on <host>** shows the buttons the effective level allows. Each card shows its level, and a disabled button says why.

A button sends one request over SSH. The host's runner applies it between attempts, or at once when no runner is active. Notes, new steps and deferrals are committed by the host's runner. Every request is written to the host's audit log, and the hub allows at most 30 actions a minute. **Refresh** reads the host's controls again.

## If something goes wrong

- **`hub test` says permission denied.** The hub key is not in the host's `authorized_keys`, or the line was changed. Copy it again from `loopster hub key`.
- **`hub test` says host key verification failed.** SSH does not know the host yet. Connect once by hand from the hub.
- **A Windows host does not answer.** Check that OpenSSH Server runs, and for an administrator use `administrators_authorized_keys`. Set `os = windows` in `hosts.conf`.
- **The buttons stay disabled.** Unlock the page with the write token. Then check both levels: `control` in `hosts.conf` and `remote_control` on the host.
- **A host shows old data.** It did not answer; the card shows since when. The hub tries again with growing gaps, up to five minutes.

Next: [Tokens and permissions](tokens.md) · [Web dashboard](web-dashboard.md) · [Documentation home](README.md)
