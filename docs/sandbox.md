# Sandboxed workers

By default a worker runs with `--dangerously-skip-permissions`: it can read, write and reach on the network whatever your user account can. The **sandbox** setting confines workers to the repository and an allowed network. This page says what each mode does, when to turn it on, how to set it up on Linux, macOS and Windows, and its limits. The short version is in [Concepts](concepts.md#sandbox); every key with its default is in [Controls](controls.md#safety).

Before you start: read [Concepts](concepts.md). Words in bold are defined in the [Glossary](glossary.md).

## What it does

`LOOP_SANDBOX` chooses one of five modes. The default `off` changes nothing: the worker's command line is the same as in earlier versions.

| | `off` (default) | `repo` | `strict` | `process` | `container` (experimental) |
|---|---|---|---|---|---|
| Permission mode | `--dangerously-skip-permissions` | `--permission-mode dontAsk` with allow rules | as `repo` | `--dangerously-skip-permissions` inside the sandbox runtime | `--dangerously-skip-permissions` inside the container |
| Shell commands | not confined | Claude Code's sandbox: writes only in the repository, temp and `LOOP_SANDBOX_WRITE`; reads everything except the deny list; network only to `LOOP_SANDBOX_NET` | as `repo`, and reads only in the working folders, `LOOP_SANDBOX_READ` and system paths | the whole worker process under the sandbox runtime `srt` | the whole worker in a Docker or Podman container |
| File tools (Read, Edit, Write) | not confined | Edit and Write only in the working folders; protected paths (`.git`, `.claude`, …) refused; Read refused on the deny list | as `repo`, and Read only in the working folders | inside the runtime | inside the container (only the repository is mounted writable) |
| WebFetch, WebSearch | allowed | WebFetch only to allowlisted hosts; WebSearch allowed | both refused unless `LOOP_SANDBOX_NET=*` | network = allowlist | the container's network |
| Hooks, MCP servers | not confined | **not confined** (a limit, see below) | no MCP servers; only the kit's own turn-budget hook | inside the runtime | inside the container |

In every mode except `off` the loop's own machinery is read-only to the worker, so a confined worker cannot turn the sandbox off for its next attempt or plant code that the runner runs: `loop/models.conf`, `loop/.state/controls.json`, `loop/.state/requests/`, `loop/*.sh`, `loop/*.py`, `loop/*.ps1`, `loop/engine/`, `loop/__pycache__/`, `loop/PROMPT.md`, `loop/VERIFY_PROMPT.md`, `loop/verify.conf`, `.git/hooks/` and `.git/config`. The worker can still write what its step needs: `loop/TASKS.md`, `loop/PROGRESS.md`, the owner queue, `loop/.state/` handoff files and the logs of `loop/detach.sh` jobs.

The deny list for reads always holds `~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.config/gh`, `~/.netrc`, `~/.docker/config.json`, `~/.kube`, `~/.claude/.credentials.json`, the kit's web state and its `config.env`, plus `LOOP_SANDBOX_DENY`.

**Fail closed.** At runner start, after a mode change and before the first attempt after a wait, the runner runs `sandbox.py check`. When the mode cannot run here, no worker starts: the runner logs `sandbox: unavailable (<reason>); waiting`, waits with the environment-fault back-off, re-checks, and adds one line to the owner queue (`sandbox <mode> unavailable: <reason> · owner: install <what> or set LOOP_SANDBOX=off`). It never falls back to an unconfined worker. A worker that Claude Code refuses to start ("sandbox required but unavailable") counts as an environment fault, not a failed attempt. The log shows `sandbox: <mode>` once per runner start and whenever the mode changes.

## When to turn it on

- Turn it on when workers run code you did not write (dependencies, test suites from others), when the machine holds credentials a mistaken command could reach, or when you want a hard boundary around the network.
- `repo` suits most users on Linux and macOS.
- `process` suits users who run MCP servers or third-party hooks in workers, because `repo` leaves those unconfined.
- `strict` suits repositories that need nothing outside themselves; give extra read roots with `LOOP_SANDBOX_READ`.
- `container` is the only mode on native Windows. It is experimental in this version (see [Limits](#limits)). On Windows, WSL2 with `repo` is the simplest full option today.

| Mode | Linux | macOS | WSL2 | Native Windows |
|---|---|---|---|---|
| `repo`, `strict` | yes (`bwrap`, `socat`) | yes (Seatbelt, nothing to install) | yes (`bwrap`, `socat`) | no |
| `process` | yes (also `srt`, `rg`) | yes (also `srt`, `rg`) | yes (also `srt`, `rg`) | no |
| `container` | yes (Docker or Podman) | yes (Docker or Podman) | yes | yes (Docker Desktop, WSL2 back end) |

`repo`, `strict` and `process` need Claude Code 2.1.314 or later.

## Settings

| Key | Default | Meaning |
|---|---|---|
| `LOOP_SANDBOX` | `off` | Worker confinement: `off`, `repo`, `strict`, `process`, `container`. |
| `LOOP_SANDBOX_NET` | empty | Hosts shell commands may reach, separated by spaces (`*.example.org` allowed). Empty = no network for shell commands; `*` = any host (files confined, network not). A useful start: `github.com *.github.com *.githubusercontent.com registry.npmjs.org pypi.org files.pythonhosted.org`. |
| `LOOP_SANDBOX_READ` | empty | Extra readable folders in `strict` (also added in the other modes). |
| `LOOP_SANDBOX_WRITE` | empty | Extra writable folders (the runner creates missing ones). |
| `LOOP_SANDBOX_DENY` | empty | Extra folders a worker may not read, added to the built-in list. |
| `LOOP_SANDBOX_IMAGE` | `loop-kit-worker:4` | Container image of the `container` mode. |
| `LOOP_SANDBOX_ENGINE` | `auto` | Container engine of the `container` mode: `auto`, `docker`, `podman`. |
| `LOOP_SANDBOX_FIREWALL` | `0` | `1`: a default-deny firewall inside the container that lets through only the Claude API and `LOOP_SANDBOX_NET`. |

All keys apply at the next attempt start. In the web dashboard they are in the Controls drawer's **Worker settings** panel ([Web dashboard](web-dashboard.md#the-controls-drawer)).

## Turn it on: Linux and macOS

Install what the mode needs, check it, then set it. On Debian or Ubuntu:

**Linux / macOS (bash)**

```bash
sudo apt install bubblewrap socat                      # Linux only; macOS needs nothing for repo/strict
npm install -g @anthropic-ai/sandbox-runtime           # process mode only (also needs ripgrep: rg)
python3 -B loop/engine/sandbox.py check --mode repo --loop-dir loop
python3 loop/controls.py set LOOP_SANDBOX_NET "github.com *.github.com pypi.org files.pythonhosted.org"
python3 loop/controls.py set LOOP_SANDBOX repo
```

A passing check prints `sandbox repo: ok` and exits 0; a failing one prints the reason and exits 1, for example:

```text
sandbox repo: unavailable (bubblewrap not installed)
```

To keep the setting for good, save it into `loop/models.conf` with the drawer's **Save as defaults…** or the `save-defaults` request ([Controls](controls.md#send-a-request)).

On Windows, the same commands run inside WSL2. Native Windows uses the `container` mode below.

**Windows (PowerShell 7)**

```powershell
wsl -d Ubuntu -- sudo apt install bubblewrap socat     # repo/strict/process run only inside WSL2
```

### Ubuntu 24.04 and later

This section is only on Linux. Ubuntu 24.04 and later load the AppArmor profile `bwrap-userns-restrict` and set `kernel.apparmor_restrict_unprivileged_userns=1`. Plain bubblewrap works there, but bubblewrap cannot nest a user namespace, and Claude Code's sandbox needs one. So `repo`, `strict` and `process` cannot run on such a host. `sandbox.py check` detects it and says so:

```text
sandbox repo: unavailable (bubblewrap cannot nest a user namespace (Ubuntu AppArmor unpriv_bwrap denies capabilities; needs root: disable bwrap-userns-restrict and set kernel.apparmor_restrict_unprivileged_userns=0))
```

The runner then waits and never runs the worker unconfined. The fix needs root: disable the `bwrap-userns-restrict` profile and set `kernel.apparmor_restrict_unprivileged_userns=0`, or give Claude Code's sandbox its own AppArmor profile. Weigh this against why Ubuntu restricts user namespaces before you change it; otherwise use `container`, or leave the sandbox `off`.

## Turn it on: containers and native Windows

`container` runs each worker as `docker run` (or `podman run`) with only the repository mounted writable and the loop's machinery mounted read-only over it. Three things are needed: Docker or Podman, the worker image, and a long-lived Claude token (the macOS keychain and the Windows credential store cannot be reached from a container).

Build the image (Node, Claude Code, git, Python, bubblewrap, socat, ripgrep) and check it. In this version the image files ship only in the Loopster source tree (`kit/engine/container/`), so run the build from a clone:

**Linux / macOS (bash)**

```bash
python3 -B kit/engine/sandbox.py image build                       # in a clone of Loopster; --claude-version 2.1.334 pins one
python3 -B kit/engine/sandbox.py image check                       # the image exists and claude --version runs in it
claude setup-token                                                 # prints a long-lived token
python3 -B kit/engine/sandbox.py token set                         # paste it; stored in <kit home>/secrets/claude-token (0600)
python3 loop/controls.py set LOOP_SANDBOX container                # in your project
```

**Windows (PowerShell 7)**

```powershell
python kit\engine\sandbox.py image build                           # Docker Desktop with the WSL2 back end
python kit\engine\sandbox.py image check
claude setup-token
python kit\engine\sandbox.py token set
python loop\controls.py set LOOP_SANDBOX container
```

The token is never printed and never put on a command line. `LOOP_SANDBOX_FIREWALL=1` adds the default-deny firewall: the container then starts as root, sets up the rules (loopback, DNS, the allowed hosts' addresses resolved once at start) and drops to your user ids before Claude Code runs. Without the firewall, `container` confines files, not the network: only shell commands inside follow `LOOP_SANDBOX_NET`.

## In the web dashboard and the terminal

- **Web:** Controls drawer → **Worker settings** → `LOOP_SANDBOX` and the other keys → **Preview and apply**. Changing a sandbox key needs the write token like every change ([Web dashboard](web-dashboard.md#the-write-token)).
- **Terminal:** `loop/start.sh --controls` (Windows: `.\loop\start.ps1 -Controls`) lists the current values; `loop/loop.log` shows `sandbox: <mode>` and any `sandbox: unavailable (…)` wait.

![The Controls drawer: the Worker settings panel holds the sandbox keys](images/web-drawer.png)

## Limits

- **Hooks and MCP servers are not confined in `repo`.** Claude Code's sandbox covers shell commands only. Use `process` (or `strict`, which runs no MCP servers and no user hooks) when that matters.
- **Native Windows has no Claude Code sandbox.** Only `container` runs there; the runner refuses the other modes with a reason.
- **`container` is experimental and cannot run a worker yet in this version.** The image builds and checks, but neither runner writes the token into `loop/.state/container.env` yet, so `docker run` fails at start (and `sandbox.py check --mode container` does not check the token). `setup` does not install `engine/container/`, so `image build` works only from the source tree. Both are planned for a later version.
- **Firewall addresses are resolved once** at container start; a host whose addresses rotate may become unreachable during a long attempt. Wildcard hosts are skipped by the firewall.
- **New files in `loop/`.** On Linux, Claude Code ignores globs in its write-deny list, so the kit lists the machinery as exact paths. A shell command can still create a *new* `loop/*.py` file; the file tools cannot.
- **Not yet verified on a passing host.** The real checks of shell-command confinement (writes outside the repository, network allowlist, whether a `loop/detach.sh` job outlives the worker) were run on an Ubuntu host that fails the namespace probe, so they wait for a host that passes. The file-tool layer of `repo` (Write outside the repository refused, writes to `.git/hooks` refused) was verified.
- **User settings.** A `sandbox.excludedCommands` entry in your own `~/.claude/settings.json` would run those commands unsandboxed, so `check` fails with `excludedCommands set in user settings` in `repo` and `strict`.
- With [verification](verification.md) on and the mode `repo` or `strict`, the runner runs the `Verify:` commands under `srt`, so `srt` must be installed for those modes too.

Next: [Verification](verification.md) · [Security](security.md) · [Controls](controls.md#safety)
