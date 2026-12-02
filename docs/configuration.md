# Configuration

Loopster reads its configuration from a few plain-text files. Some belong to the machine (they apply to every loop on it), the others to one project (they live in its `loop/` folder and are committed with it).

| File | Scope | Written by | Committed |
|---|---|---|---|
| `<kit home>/config.env` | machine | you (setup never overwrites it) | no |
| `<kit home>/policy.json` | machine | `controls.py policy set`, the web page | no |
| `<kit home>/web/presets.json` | machine | `controls.py preset save`, the web page | no |
| environment variables | your shell or service | you | no |
| `loop/models.conf` | project | `install` creates it once; you; the `save-defaults` request | yes |
| `loop/.state/controls.json` (the overlay) | project | `controls.py`, the web page | no (gitignored) |
| `loop/RULES.md` | project | `install` creates it once; the first program's S000 step; you | yes |
| `loop/TASKS.md` and its step tags | project | `new_program`, workers, requests | yes |
| `loop/PROMPT.md` | project | `install` (replaced by every kit upgrade) | yes |

`<kit home>` is where setup installed Loopster: `~/.claude/loop-kit` on Linux and macOS, `$HOME\.claude\loop-kit` on Windows; `<CLAUDE_CONFIG_DIR>/loop-kit` when `CLAUDE_CONFIG_DIR` is set; or `LOOP_KIT_HOME` when that is set.

## config.env

`<kit home>/config.env` holds this machine's defaults. Setup copies a commented example next to it as `config.env.example`; copy it and remove the `#` in front of what you want to change.

```bash
cd ~/.claude/loop-kit && cp -n config.env.example config.env && chmod 600 config.env
"${EDITOR:-nano}" config.env
python3 loop_config.py LOOP_TZ LOOP_WEB_PORT      # the effective values
```

```powershell
Set-Location "$HOME\.claude\loop-kit"
if (-not (Test-Path config.env)) { Copy-Item config.env.example config.env }
notepad config.env
python loop_config.py LOOP_TZ LOOP_WEB_PORT
```

Format: one `KEY=value` per line; a line starting with `#` is a comment; quotes around the whole value are removed. The file is read as data and never run, so `$VAR`, `$(…)` and escapes stay literal text. A line that does not parse, or an unknown key, is warned about and skipped; it never stops a tool. A path value may start with `~`. Windows line ends are accepted. `LOOP_CONFIG=<path>` reads another file instead (an empty value means no file).

| Key | Meaning | Default |
|---|---|---|
| `LOOP_TZ` | Zone of every time shown (terminal dashboard, status line, the web page's default): `local`, a zone name (`Europe/Berlin`), or an offset (`+3`, `+05:30`, `-9.5`; a bare number is hours) | `local` (the system zone) |
| `LOOP_WEB_PORT` | Port of `loop web` (it always listens on 127.0.0.1 only) | `8765` |
| `LOOP_SSH_HINT` | `user@host` in the SSH tunnel command the web server prints | your user name @ this host name |
| `LOOP_WEB_ROOTS` | Folders scanned for projects with a loop (`<root>/*/loop`, `<root>/*/*/loop`), separated by `:` (`;` on Windows) | `~/projects` |
| `LOOP_PLAN_USAGE` | Plan-usage file written by the status line | `<kit home>/plan-usage.json` |
| `LOOP_POLICY` | Machine policy file ([Controls](controls.md#machine-policy)) | `<kit home>/policy.json` |
| `LOOP_PRESETS` | Saved presets file | `<kit home>/web/presets.json` |
| `LOOP_CLAUDE_BIN` | The Claude Code command each worker runs | `claude` |
| `LOOP_E2E_NODE_PATH` | `node_modules` folder holding Playwright, for the optional browser checks | empty (then `NODE_PATH`; else they skip) |
| `LOOP_PERF_ROOT` | A project with a loop, for the optional read-only performance checks | empty (they skip) |
| any key of [Controls](controls.md#settings) | A machine-wide default for that setting, e.g. `LOOP_RUN_TZ=Europe/Berlin` or `LOOP_SANDBOX=repo` | the kit default |

`LOOP_RUN_TZ` (the zone of run windows) is separate from `LOOP_TZ` (the zone times are shown in).

## Precedence

Machine keys (the first ten rows above), lowest first:

1. the built-in default;
2. `config.env`;
3. an environment variable of the same name;
4. a command-line flag, where the tool has one (`--tz`, `--port`).

Controls settings, lowest first:

1. the kit default;
2. `config.env`;
3. an environment variable of the same name;
4. `loop/models.conf`;
5. the overlay `loop/.state/controls.json`.

The machine policy (`policy.json`) is applied after these layers; where it and a project setting both set a guard, the stricter one wins. `controls.py show` names the layer each value came from:

```bash
python3 loop/controls.py show
```

```powershell
python loop\controls.py show
```

## Environment variables

Every key of `config.env` and every [Controls](controls.md#settings) setting can also be set as an environment variable (for one command, or in the environment of the runner's service). Besides those:

| Variable | Meaning |
|---|---|
| `LOOP_KIT_HOME` | Use this folder as `<kit home>` |
| `CLAUDE_CONFIG_DIR` | Claude Code's own configuration folder; `<kit home>` is `loop-kit` inside it |
| `LOOP_CONFIG` | Read this file instead of `<kit home>/config.env` (empty = none) |
| `LOOP_PYTHON` | The Python command the PowerShell scripts use (else `py -3`, `python`, `python3`, skipping the Microsoft Store stub) |
| `LOOP_WEB_STATE` | Folder of the web server's token, logs and state (default `<kit home>/web/state`) |
| `LOOP_OWNER_QUEUE` | The owner-queue file, relative to the repository (default `loop/OWNER_QUEUE.md`); normally set in `models.conf` |
| `NO_COLOR` | Any value: the terminal dashboard prints without colour |
| `LOOP_DEMO_NOW` | The demo's clock (epoch seconds or ISO 8601 UTC), for reproducible demo data |

Variables a test sets (`LOOP_NO_FLOCK`, `LOOP_CRONTAB_BIN`, `LOOP_SCHTASKS_FAKE` and the like) are not meant for daily use.

An environment variable must be set where the runner starts. For a runner started at boot, put the value into `config.env` or `loop/models.conf` instead.

```bash
LOOP_SANDBOX=repo loop/start.sh
```

```powershell
$env:LOOP_SANDBOX = 'repo'; loop\start.ps1
```

## loop/models.conf

The project's committed baseline for the [Controls](controls.md#settings) settings, created from the kit's template the first time a loop is installed (install never overwrites it). It holds `KEY="value"` lines; the template lists the main keys with comments, most of them commented out.

```bash
LOOP_LADDER="haiku-low sonnet-medium sonnet-high sonnet-xhigh opus-medium opus-high opus-xhigh fable-high"
LOOP_DEFAULT_RUNG="opus-medium"
LOOP_FABLE_FALLBACK="opus-xhigh"
LOOP_OWNER_QUEUE="loop/OWNER_QUEUE.md"
# LOOP_TURN_BUDGET=50
```

Edit it by hand and commit, or let `request save-defaults` move the overlay's values into it. Changes are read before the next attempt; no restart is needed. A value must not hold `"`, `` ` ``, `$` or `\` (`LOOP_RUNG_TRIAL_PIN_RE` is written in single quotes and may hold `\`). On Windows, edit it with any editor that keeps UTF-8; either line end is read.

```powershell
notepad loop\models.conf
git add loop/models.conf; git commit -m "chore(loop): ceiling opus-high"
```

## Step tags

Every step line in `loop/TASKS.md` carries a tag in braces after its id:

```text
- [ ] **S012** {rung:opus-medium est:12m tok:2M} Add the export endpoint. Files: api/export.py. Verify: pytest tests/test_export.py
```

| Field | Meaning | Default when missing |
|---|---|---|
| `rung:<model>-<effort>` | The rung the step runs on; it must be on the loop's ladder | `LOOP_DEFAULT_RUNG` (a warning) |
| `est:<n>m` | Expected minutes (`12m`, `1h`) | the median of finished steps on that rung |
| `tok:<n>[kMG]` | Expected tokens, cache reads included (`800k`, `2M`) | the median of finished steps on that rung |
| `pin` | A bare word: the [rung trial](controls.md#models) never shifts this step | not pinned |

`est` and `tok` feed the status tables, the projected finish, `LOOP_RELATIVE_CAP` and `LOOP_STEP_TOKEN_CAP`. `max` effort is never a rung. [Writing programs](writing-programs.md) explains how to choose them. Check a steps file before you hand it over:

```bash
loop/new_program.sh --check steps.md
```

```powershell
loop\new_program.ps1 -Check steps.md
```

## loop/RULES.md

The project's rules for every worker: build, test and run commands, conventions, what not to touch, lessons learned. Install creates it from a template with a pending "Project specifics" section; the first program's S000 step fills that in by looking at the repository. It is yours: install and kit upgrades never overwrite it, and workers read it at the start of every step. Keep it short, since every worker pays for every line.

```bash
"${EDITOR:-nano}" loop/RULES.md && git add loop/RULES.md && git commit -m "chore(loop): rules"
```

```powershell
notepad loop\RULES.md; git add loop/RULES.md; git commit -m "chore(loop): rules"
```

Program-specific context (what one program is about, its decisions) belongs in the header of `loop/TASKS.md` instead, under `## Context loading`.

## loop/PROMPT.md

The prompt every worker session starts with: do only the first unchecked step, verify it, record it in `loop/PROGRESS.md`, commit, exit; never ask questions; how to hand off, report an environment fault or a decision it took. It is the kit's file: install copies it and every kit upgrade replaces it, so do not edit it; put project rules into `loop/RULES.md`. `loop/VERIFY_PROMPT.md` is the same for the verifier session of [Verification](verification.md).

```bash
diff loop/PROMPT.md ~/.claude/loop-kit/PROMPT.md && echo "PROMPT.md matches the installed kit"
```

```powershell
if ((Get-FileHash loop\PROMPT.md).Hash -eq (Get-FileHash "$HOME\.claude\loop-kit\PROMPT.md").Hash) { 'PROMPT.md matches the installed kit' }
```

## Other files in loop/

| Path | What it is |
|---|---|
| `loop/TASKS.md` | The running program: header, context, steps ([Writing programs](writing-programs.md)) |
| `loop/PROGRESS.md` | One entry per worker session, newest at the bottom |
| `loop/OWNER_QUEUE.md` | What the loop left for you: decisions it took, credentials it worked around, deferred steps |
| `loop/queue/` | Programs waiting to run, in name order (gitignored) |
| `loop/archive/` | Finished programs with their tasks, progress and metrics |
| `loop/KIT_VERSION` | The kit version this loop was installed from |
| `loop/.state/` | Runner state: overlay, requests, metrics, locks (gitignored; never edit by hand) |
| `loop/loop.log` | The runner's log |
