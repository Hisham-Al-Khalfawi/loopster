# Security

This page states plainly what can go wrong when coding agents run unattended on your machine, what each sandbox mode limits, how the web dashboard and the loop's own files are protected, and how to report a vulnerability. Read it before you run a loop on a machine that holds anything you care about.

Before you start: read [Concepts](concepts.md). Words in bold are defined in the [Glossary](glossary.md).

Contents: [The risk in one paragraph](#the-risk-in-one-paragraph) · [What a worker can do in each sandbox mode](#what-a-worker-can-do-in-each-sandbox-mode) · [Permission modes](#permission-modes) · [The loop's own files](#the-loops-own-files) · [The push guard](#the-push-guard) · [Web dashboard](#web-dashboard) · [Secrets and file modes](#secrets-and-file-modes) · [Recommendations](#recommendations) · [Reporting a vulnerability](#reporting-a-vulnerability)

## The risk in one paragraph

Every **worker** is a Claude Code session that runs shell commands, edits files and may reach the network, with nobody watching and nobody approving each action. A model can misread a step, follow instructions it found in a web page, a dependency or a file in your repository (prompt injection), or run a command with side effects you did not expect. With the default setting, `LOOP_SANDBOX=off`, a worker can do anything **your user account** can do: read your SSH keys and cloud credentials, delete files outside the repository, push to remotes your credentials allow (see [the push guard](#the-push-guard)), and reach any host. Loopster does not make that safe by default; it keeps the 3.x behaviour unless you turn a sandbox on. Run loops under an account, a virtual machine or a container that holds only what the work needs, or turn on a sandbox mode.

## What a worker can do in each sandbox mode

| Mode | Files a worker can write | Files it can read | Network | Where it works |
|---|---|---|---|---|
| `off` (default) | everything your account can write | everything your account can read | any host | everywhere |
| `repo` | the repository, temp folders, `LOOP_SANDBOX_WRITE` | everything except secret folders (`~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.config/gh`, `~/.netrc`, `~/.docker/config.json`, `~/.kube`) and the kit's own token, config and secrets | only hosts in `LOOP_SANDBOX_NET` for shell commands | Linux, macOS, WSL2 |
| `strict` | as `repo` | the working folders, `LOOP_SANDBOX_READ` and system paths only | as `repo`; no MCP servers | Linux, macOS, WSL2 |
| `process` | as `repo` | as `repo` | Anthropic's API and `LOOP_SANDBOX_NET` | Linux, macOS, WSL2 (needs `srt`) |
| `container` (experimental) | the mounted repository | what is mounted | any host, or an allowlist with `LOOP_SANDBOX_FIREWALL=1` | Linux, macOS, Windows (Docker or Podman) |

In every mode except `off`, the loop's own scripts and state are read-only to the worker, and when the sandbox cannot start the runner **waits** (as for an environment fault); it never falls back to running a worker unconfined. Limits you should know:

- In `repo` mode, hooks and MCP servers that your Claude Code settings start run outside the sandbox.
- `repo`, `strict` and `process` need Linux user namespaces (bubblewrap) or macOS's sandbox. On Ubuntu 24.04 and later, the AppArmor restriction on unprivileged user namespaces stops them; `sandbox.py check` says so. The fix needs root.
- On native Windows only `container` works, because Claude Code's sandbox does not run there.

Settings, set-up and the full list of limits: [Sandboxed workers](sandbox.md).

## Permission modes

Workers cannot answer permission prompts, so they need a permission mode that never asks:

- **`--dangerously-skip-permissions`** (mode `off`): every tool call runs without a check. This is what makes the default mode equal to "your account".
- **`--permission-mode dontAsk`** (modes `repo` and `strict`): a tool call runs only when an allow rule covers it, every other call is refused without asking. Loopster writes the rules for the attempt: shell commands are allowed because the sandbox confines them (`allowUnsandboxedCommands` is off), writes outside the working folders are blocked, reads of the secret folders and edits of `~/.claude` are denied, and web tools are allowed only for the hosts in `LOOP_SANDBOX_NET`.

The runner's verifier sessions (with `LOOP_VERIFY=full`) always use `dontAsk` with a short list of read-only tools.

## The loop's own files

A worker could defeat the loop's checks by editing the loop itself, for example by ticking a box without doing the step. With a sandbox mode on, `loop/*.sh`, `loop/*.ps1`, `loop/*.py`, `loop/engine/`, `loop/models.conf` and the runner's state are read-only to workers. With `LOOP_SANDBOX=off`, runner verification ([Verification](verification.md)) guards against a worker's mistakes, not against a worker that edits the loop's own files.

## The push guard

While a runner runs, it sets `pushurl = no_push` for every remote of the repository, so a worker's `git push` fails; the original setting is restored when the runner exits. This stops accidental pushes. It does not stop a worker with `LOOP_SANDBOX=off` from changing the git configuration back, or from using other credentials it can read; a sandbox mode does (the network allowlist and the denied secret folders).

## Web dashboard

The web server binds to `127.0.0.1` only. Viewing needs no token; every change needs the write token, a fresh random 32-byte value per start stored in `<kit home>/web/state/token` with mode 0600. Each change request is checked for the route, the `Host` header (blocks DNS rebinding), the `Origin` header (blocks other web sites), the content type and size, a lock-out after repeated bad tokens, and then the token in constant time. Remote access goes through an SSH tunnel, never by opening the port. `--read-only` starts a server without any write route. Details: [Web dashboard, security model](web-dashboard.md#security-model).

## Secrets and file modes

- Loopster stores no API key of its own. Workers use your Claude Code login.
- `<kit home>/config.env` holds settings, never secrets.
- The container mode's Claude token (`sandbox.py token set`) is stored in `<kit home>/secrets/claude-token`, mode 0600, folder 0700; workers in the other sandbox modes cannot read the kit's `secrets`, `web` or `config.env`.
- `loop/.state/env` (Linux, macOS) and `loop\.state\start-env` (Windows) hold only `PATH`, `HOME` and loop settings for the watchdog, never a secret.
- On Windows the files sit in your user profile, which other standard users cannot read.

Never put tokens into `loop/TASKS.md`, `loop/RULES.md` or a step: those files are committed and every worker reads them.

## Recommendations

1. Try the demo first; it never calls Claude.
2. Run real loops on a machine, virtual machine or user account that holds only the project and the credentials it needs.
3. Turn on `LOOP_SANDBOX=repo` (or `strict`) on Linux and macOS, `container` on Windows, with the smallest `LOOP_SANDBOX_NET` your build needs (package registries, your git host).
4. Turn on `LOOP_VERIFY=commands`, so a step that only claims to be done is reopened.
5. Keep the repository's remote credentials read-only for the loop's account if you can; review the commits before you push.
6. Keep the web dashboard on `127.0.0.1` and reach it through SSH.

**Linux / macOS (bash)**

```bash
python3 loop/controls.py set LOOP_SANDBOX repo
python3 loop/controls.py set LOOP_SANDBOX_NET "pypi.org,files.pythonhosted.org,github.com"
python3 loop/controls.py set LOOP_VERIFY commands
```

**Windows (PowerShell 7)**

```powershell
py -3 loop\controls.py set LOOP_SANDBOX container
py -3 loop\controls.py set LOOP_SANDBOX_NET "pypi.org,files.pythonhosted.org,github.com"
py -3 loop\controls.py set LOOP_VERIFY commands
```

## Reporting a vulnerability

Report security problems privately through the repository's GitHub security advisories ("Security" tab → "Report a vulnerability"), not in a public issue. Say what you found, how to reproduce it, which version and system, and what an attacker gains. Answers are best effort. See `SECURITY.md` in the repository.

Next: [Sandboxed workers](sandbox.md) · [Verification](verification.md) · [Web dashboard](web-dashboard.md) · [Troubleshooting](troubleshooting.md)
