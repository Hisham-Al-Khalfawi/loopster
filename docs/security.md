# Security

This page states plainly what can go wrong when coding agents run unattended on your machine, what each sandbox mode limits, how the web dashboard and Loopster's own files are protected, and how to report a vulnerability. Read it before you run Loopster on a machine that holds anything you care about.

Before you start: read [Concepts](concepts.md). Words in bold are defined in the [Glossary](glossary.md).

Contents: [The risk in one paragraph](#the-risk-in-one-paragraph) · [What a worker can do in each sandbox mode](#what-a-worker-can-do-in-each-sandbox-mode) · [Permission modes](#permission-modes) · [Loopster's own files](#loopsters-own-files) · [The push guard](#the-push-guard) · [Web dashboard](#web-dashboard) · [Secrets and file modes](#secrets-and-file-modes) · [Recommendations](#recommendations) · [Reporting a vulnerability](#reporting-a-vulnerability)

## The risk in one paragraph

Every **worker** is a Claude Code session that runs shell commands, edits files and may reach the network, with nobody watching and nobody approving each action. A model can misread a step, follow instructions it found in a web page, a dependency or a file in your repository (prompt injection), or run a command with side effects you did not expect. With the default setting, `LOOPSTER_SANDBOX=off`, a worker can do anything **your user account** can do: read your SSH keys and cloud credentials, delete files outside the repository, push to remotes your credentials allow (see [the push guard](#the-push-guard)), and reach any host. Loopster does not make that safe by default; it keeps the 3.x behaviour unless you turn a sandbox on. Run Loopster under an account, a virtual machine or a container that holds only what the work needs, or turn on a sandbox mode.

## What a worker can do in each sandbox mode

| Mode | Files a worker can write | Files it can read | Network | Where it works |
|---|---|---|---|---|
| `off` (default) | everything your account can write | everything your account can read | any host | everywhere |
| `repo` | the repository, temp folders, `LOOPSTER_SANDBOX_WRITE` | everything except secret folders (`~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.config/gh`, `~/.netrc`, `~/.docker/config.json`, `~/.kube`) and the kit's own token, config and secrets | only hosts in `LOOPSTER_SANDBOX_NET` for shell commands | Linux, macOS, WSL2 |
| `strict` | as `repo` | the working folders, `LOOPSTER_SANDBOX_READ` and system paths only | as `repo`; no MCP servers | Linux, macOS, WSL2 |
| `process` | as `repo` | as `repo` | Anthropic's API and `LOOPSTER_SANDBOX_NET` | Linux, macOS, WSL2 (needs `srt`) |
| `container` (experimental) | the mounted repository | what is mounted | any host, or an allowlist with `LOOPSTER_SANDBOX_FIREWALL=1` | Linux, macOS, Windows (Docker or Podman) |

In every mode except `off`, Loopster's own scripts and state are read-only to the worker, and when the sandbox cannot start the runner **waits** (as for an environment fault); it never falls back to running a worker unconfined. Limits you should know:

- In `repo` mode, hooks and MCP servers that your Claude Code settings start run outside the sandbox.
- `repo`, `strict` and `process` need Linux user namespaces (bubblewrap) or macOS's sandbox. On Ubuntu 24.04 and later, the AppArmor restriction on unprivileged user namespaces stops them; `sandbox.py check` says so. The fix needs root.
- On native Windows only `container` works, because Claude Code's sandbox does not run there.

Settings, set-up and the full list of limits: [Sandboxed workers](sandbox.md).

## Permission modes

Workers cannot answer permission prompts, so they need a permission mode that never asks:

- **`--dangerously-skip-permissions`** (mode `off`): every tool call runs without a check. This is what makes the default mode equal to "your account".
- **`--permission-mode dontAsk`** (modes `repo` and `strict`): a tool call runs only when an allow rule covers it, every other call is refused without asking. Loopster writes the rules for the attempt: shell commands are allowed because the sandbox confines them (`allowUnsandboxedCommands` is off), writes outside the working folders are blocked, reads of the secret folders and edits of `~/.claude` are denied, and web tools are allowed only for the hosts in `LOOPSTER_SANDBOX_NET`.

The runner's verifier sessions (with `LOOPSTER_VERIFY=full`) always use `dontAsk` with a short list of read-only tools.

## Loopster's own files

A worker could defeat Loopster's checks by editing Loopster itself, for example by ticking a box without doing the step. With a sandbox mode on, `loopster/*.sh`, `loopster/*.ps1`, `loopster/*.py`, `loopster/engine/`, `loopster/models.conf` and the runner's state are read-only to workers. With `LOOPSTER_SANDBOX=off`, runner verification ([Verification](verification.md)) guards against a worker's mistakes, not against a worker that edits Loopster's own files.

## The push guard

While a runner runs, it sets `pushurl = no_push` for every remote of the repository, so a worker's `git push` fails; the original setting is restored when the runner exits. This stops accidental pushes. It does not stop a worker with `LOOPSTER_SANDBOX=off` from changing the git configuration back, or from using other credentials it can read; a sandbox mode does (the network allowlist and the denied secret folders).

## Web dashboard

The web server binds to `127.0.0.1` only. Viewing needs no token; every change needs a token. The admin token is a fresh random 32-byte value per start, stored in `<kit home>/web/state/token` with mode 0600. Each change request is checked for the route, the `Host` header (blocks DNS rebinding), the `Origin` header (blocks other web sites), the content type and size, a lock-out after repeated bad tokens, and then the token in constant time. Remote access goes through an SSH tunnel, never by opening the port. `--read-only` starts a server without any write route. Details: [Web dashboard, security model](web-dashboard.md#security-model).

The admin can also make scoped tokens that hold only some permissions, for some projects and some days; they are stored only as SHA-256 hashes in `<kit home>/tokens.json`, mode 0600. How to make, use and revoke them, and what each permission allows: [Tokens and permissions](tokens.md).

Some reads need a token too, because they show activity outside your projects:

- **Sessions and accounts.** Your Claude Code accounts, sessions, their live events and cloud sessions need `sessions.view`. They show folder names, session names, tool names and cloud task titles.
- **Chat.** Reading a project's chat log needs `chat.view`. Sending a chat message is as powerful as editing `loopster/TASKS.md` or typing into the session. A note to a step wins over the step's wording, and a message to a background, cloud or terminal session becomes a prompt. So every send permission (`chat.note`, `chat.background`, `chat.cloud`, `chat.channel`) is marked "runs code". The channel into terminal sessions is off until the admin turns it on (`policy.channel`).
- **Cloud sessions.** Creating a cloud session or sending it a message (`cloud.new`, `cloud.send`) runs code on your account.
- **Hub control.** A machine shows on a hub only after its user pastes one line into an SSH session on it. The hub then reads it with its own keys, never with the user's SSH keys or agent. The hub may do only the lower of two levels: its own level for that machine, and the machine's `remote_control` setting. A token adds its own `hub.*` permissions on top ([Tokens and the hub](tokens.md#tokens-and-the-hub)). The levels are explained in [Levels on both sides](hub.md#levels-on-both-sides).
- **Full control.** At `full`, the hub can send chat messages, create cloud sessions, add steps and change settings. Claude on that machine follows the hub's instructions. **So the hub can do anything the machine's user can do there**, even change the settings that only that user may set. Give full control only to a hub you trust as much as that machine. The machine's owner can lower its level at any time with one command there.
- **Never through the hub.** Accounts, hooks and the machine's own web tokens are never managed through the hub. The hub can never set a machine's `remote_control` or `channel`.
- **The hub's keys.** The hub keys have no passphrase, because the hub reads machines without you. They sit in the hub user's `.ssh` folder, readable only by that user (mode 0600, or an owner-only access list on Windows). Whoever can read that user's files can use them. Found machines are reached with the hub key only and ignore your SSH config (`-F none`), so no config key, proxy or command applies. Machines in the hosts file keep your SSH config, because their names may need it; the hub warns when a key there logs in without the hub's limits. The hub accepts only hosts already in `known_hosts` and never adds a host key.
- **The Overview page needs no token.** Anyone who can reach the dashboard sees its counts, account labels and the names of the people who queued programs. It never shows prompts, keys or paths. Keep the dashboard on `127.0.0.1` if those names are private.

Text that comes from outside (session names, hook data, cloud output, remote answers, replies in the channel) is shortened, cleaned of control characters and shown as plain text. It never becomes a link, a path Loopster opens, or part of a prompt.

## Secrets and file modes

- Loopster stores no API key of its own. Workers use your Claude Code login.
- `<kit home>/config.env` holds settings, never secrets.
- The container mode's Claude token (`sandbox.py token set`) is stored in `<kit home>/secrets/claude-token`, mode 0600, folder 0700; workers in the other sandbox modes cannot read the kit's `secrets`, `web` or `config.env`.
- `loopster/.state/env` (Linux, macOS) and `loopster\.state\start-env` (Windows) hold only `PATH`, `HOME` and Loopster settings for the watchdog, never a secret.
- On Windows the files sit in your user profile, which other standard users cannot read.

Never put tokens into `loopster/TASKS.md`, `loopster/RULES.md` or a step: those files are committed and every worker reads them.

## Recommendations

1. Try the demo first; it never calls Claude.
2. Run real phases on a machine, virtual machine or user account that holds only the project and the credentials it needs.
3. Turn on `LOOPSTER_SANDBOX=repo` (or `strict`) on Linux and macOS, `container` on Windows, with the smallest `LOOPSTER_SANDBOX_NET` your build needs (package registries, your git host).
4. Turn on `LOOPSTER_VERIFY=commands`, so a step that only claims to be done is reopened.
5. Keep the repository's remote credentials read-only for the account Loopster runs as if you can; review the commits before you push.
6. Keep the web dashboard on `127.0.0.1` and reach it through SSH.

**Linux / macOS (bash)**

```bash
python3 loopster/controls.py set LOOPSTER_SANDBOX repo
python3 loopster/controls.py set LOOPSTER_SANDBOX_NET "pypi.org,files.pythonhosted.org,github.com"
python3 loopster/controls.py set LOOPSTER_VERIFY commands
```

**Windows (PowerShell 7)**

```powershell
py -3 loopster\controls.py set LOOPSTER_SANDBOX container
py -3 loopster\controls.py set LOOPSTER_SANDBOX_NET "pypi.org,files.pythonhosted.org,github.com"
py -3 loopster\controls.py set LOOPSTER_VERIFY commands
```

## Reporting a vulnerability

Report security problems privately through the repository's GitHub security advisories ("Security" tab → "Report a vulnerability"), not in a public issue. Say what you found, how to reproduce it, which version and system, and what an attacker gains. Answers are best effort. See `SECURITY.md` in the repository.

Next: [Sandboxed workers](sandbox.md) · [Verification](verification.md) · [Web dashboard](web-dashboard.md) · [Troubleshooting](troubleshooting.md)
