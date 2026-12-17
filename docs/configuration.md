# Configuration

Loopster reads its configuration from a few plain-text files. Some belong to the machine (they apply to every project on it), the others to one project (they live in its `loopster/` folder and are committed with it).

| File | Scope | Written by | Committed |
|---|---|---|---|
| `<kit home>/config.env` | machine | you (setup never overwrites it) | no |
| `<kit home>/policy.json` | machine | `controls.py policy set`, the web page | no |
| `<kit home>/web/presets.json` | machine | `controls.py preset save`, the web page | no |
| environment variables | your shell or service | you | no |
| `loopster/models.conf` | project | `install` creates it once; you; the `save-defaults` request | yes |
| `loopster/.state/controls.json` (the overlay) | project | `controls.py`, the web page | no (gitignored) |
| `loopster/RULES.md` | project | `install` creates it once; the first program's `S000` step; you | yes |
| `loopster/TASKS.md` and its step tags | project | `new_program`, workers, requests | yes |
| `loopster/PROMPT.md` | project | `install` (replaced by every kit upgrade) | yes |

`<kit home>` is where setup installed Loopster: `~/.claude/loopster` on Linux and macOS, `$HOME\.claude\loopster` on Windows; `<CLAUDE_CONFIG_DIR>/loopster` when `CLAUDE_CONFIG_DIR` is set; or `LOOPSTER_HOME` when that is set.

## config.env

`<kit home>/config.env` holds this machine's defaults. Setup copies a commented example next to it as `config.env.example`; copy it and remove the `#` in front of what you want to change.

```bash
cd ~/.claude/loopster && cp -n config.env.example config.env && chmod 600 config.env
"${EDITOR:-nano}" config.env
python3 config.py LOOPSTER_TZ LOOPSTER_WEB_PORT      # the effective values
```

```powershell
Set-Location "$HOME\.claude\loopster"
if (-not (Test-Path config.env)) { Copy-Item config.env.example config.env }
notepad config.env
python config.py LOOPSTER_TZ LOOPSTER_WEB_PORT
```

Format: one `KEY=value` per line; a line starting with `#` is a comment; quotes around the whole value are removed. The file is read as data and never run, so `$VAR`, `$(…)` and escapes stay literal text. A line that does not parse, or an unknown key, is warned about and skipped; it never stops a tool. A path value may start with `~`. Windows line ends are accepted. `LOOPSTER_CONFIG=<path>` reads another file instead (an empty value means no file).

| Key | Meaning | Default |
|---|---|---|
| `LOOPSTER_TZ` | Zone of every time shown (terminal dashboard, status line, the web page's default): `local`, a zone name (`Europe/Berlin`), or an offset (`+3`, `+05:30`, `-9.5`; a bare number is hours) | `local` (the system zone) |
| `LOOPSTER_WEB_PORT` | Port of `loopster web` (it always listens on 127.0.0.1 only) | `8765` |
| `LOOPSTER_SSH_HINT` | `user@host` in the SSH tunnel command the web server prints | your user name @ this host name |
| `LOOPSTER_WEB_ROOTS` | Folders scanned for projects with Loopster (`<root>/*/loopster`, `<root>/*/*/loopster`), separated by `:` (`;` on Windows) | `~/projects` |
| `LOOPSTER_PLAN_USAGE` | Plan-usage file written by the status line | `<kit home>/plan-usage.json` |
| `LOOPSTER_POLICY` | Machine policy file ([Controls](controls.md#machine-policy)) | `<kit home>/policy.json` |
| `LOOPSTER_PRESETS` | Saved presets file | `<kit home>/web/presets.json` |
| `LOOPSTER_CLAUDE_BIN` | The Claude Code command each worker runs | `claude` |
| `LOOPSTER_E2E_NODE_PATH` | `node_modules` folder holding Playwright, for the optional browser checks | empty (then `NODE_PATH`; else they skip) |
| `LOOPSTER_PERF_ROOT` | A project with Loopster, for the optional read-only performance checks | empty (they skip) |
| `LOOPSTER_CLOCK` | Clock of the times the terminal shows: `24` (`14:32`) or `12` (`2:32 PM`) | `24` |
| `LOOPSTER_STATUS_COLORS` | Your own state colours in the terminal dashboard, e.g. `done:#2da44e,run:#008080` ([Terminal dashboard](terminal-dashboard.md)) | the built-in colours |
| any key of [Controls](controls.md#settings) | A machine-wide default for that setting, e.g. `LOOPSTER_RUN_TZ=Europe/Berlin` or `LOOPSTER_SANDBOX=repo` | the kit default |

`LOOPSTER_RUN_TZ` (the zone of run windows) is separate from `LOOPSTER_TZ` (the zone times are shown in).

## Precedence

Machine keys (the first twelve rows above), lowest first:

1. the built-in default;
2. `config.env`;
3. an environment variable of the same name;
4. a command-line flag, where the tool has one (`--tz`, `--port`).

Controls settings, lowest first:

1. the kit default;
2. `config.env`;
3. an environment variable of the same name;
4. `loopster/models.conf`;
5. the overlay `loopster/.state/controls.json`.

The machine policy (`policy.json`) is applied after these layers; where it and a project setting both set a guard, the stricter one wins. `controls.py show` names the layer each value came from:

```bash
python3 loopster/controls.py show
```

```powershell
python loopster\controls.py show
```

## Machine-load warning levels

Loopster warns when this computer is very busy ([Troubleshooting](troubleshooting.md#the-computer-is-very-busy)). These five levels decide when. They are part of the machine policy (`policy.json`), so one value holds for every project on this computer. They only warn: they never stop a step or send a message.

| Key | Name | Default | Allowed | Warns when |
|---|---|---|---|---|
| `warn_load_per_cpu` | Busy load level | `1.5` | 0.5–10, one decimal | The load per processor reaches the level (Linux, macOS). |
| `warn_cpu_pressure_pct` | CPU pressure level | `40` | 5–95 | Tasks wait for a processor this share of the time or more (Linux). |
| `warn_cpu_busy_pct` | Processor busy level | `90` | 50–100 | The processors are this busy or more (Windows). |
| `warn_free_memory_pct` | Low memory level | `10` | 1–50 | Less than this share of memory is free. |
| `warn_free_disk_gb` | Low disk level | `5` | 1–1000 | A disk that holds a project or Loopster has fewer GB free. |

A missing or wrong value uses the default. To change one:

```bash
python3 loopster/controls.py policy set warn_free_disk_gb 20
```

```powershell
python loopster\controls.py policy set warn_free_disk_gb 20
```

What you see: `controls.py policy show` lists the new value. The warning uses it from the next reading, within a minute. Changing a level needs the `policy.warn-health` permission on a scoped token ([Tokens and permissions](tokens.md#every-permission)).

## Room for steps and heavy jobs

Before Loopster starts another step or [heavy job](heavy-jobs.md), it checks that the computer has room ([Parallel steps](parallel.md#how-many-run-at-once)). Three values of the machine policy change that check for every project on this computer:

| Key | Name | Default | Allowed | What it does |
|---|---|---|---|---|
| `keep_free_memory_gb` | Memory to keep free | 20 % of the memory, at least 1 GB and at most 8 GB | 1–512, one decimal | This much memory always stays free for your other programs. |
| `start_max_load_per_cpu` | Load that stops new starts | `1.25` | 0.5–10, one decimal | No new step or heavy job starts while the load per processor is this high (Linux, macOS). |
| `max_active_workers` | Most workers at once | `0` (no limit) | 0–32 | The most steps at once, all projects together. |

For example, to always keep 4 GB free:

```bash
python3 loopster/controls.py policy set keep_free_memory_gb 4
python3 loopster/controls.py policy unset keep_free_memory_gb   # back to the default
```

```powershell
python loopster\controls.py policy set keep_free_memory_gb 4
python loopster\controls.py policy unset keep_free_memory_gb   # back to the default
```

What you see: `loopster capacity` names the new value ("4.0 GB stay free"). It counts from the next start; running work goes on. On the web page, the same values are in **⚙ Settings › Machine**. A scoped token needs the `policy.capacity` permission for the first two ([Tokens and permissions](tokens.md#every-permission)).

How many steps one project may run is its own setting, `LOOPSTER_PARALLEL` ([Set your own number](parallel.md#set-your-own-number)).

## Environment variables

Every key of `config.env` and every [Controls](controls.md#settings) setting can also be set as an environment variable (for one command, or in the environment of the runner's service). Besides those:

| Variable | Meaning |
|---|---|
| `LOOPSTER_HOME` | Use this folder as `<kit home>` |
| `CLAUDE_CONFIG_DIR` | Claude Code's own configuration folder; `<kit home>` is `loopster` inside it |
| `LOOPSTER_CONFIG` | Read this file instead of `<kit home>/config.env` (empty = none) |
| `LOOPSTER_PYTHON` | The Python command the PowerShell scripts use (else `py -3`, `python`, `python3`, skipping the Microsoft Store stub) |
| `LOOPSTER_WEB_STATE` | Folder of the web server's token, logs and state (default `<kit home>/web/state`) |
| `LOOPSTER_OWNER_QUEUE` | The owner-queue file, relative to the repository (default `loopster/OWNER_QUEUE.md`); normally set in `models.conf` |
| `NO_COLOR` | Any value: the terminal dashboard prints without colour |
| `LOOPSTER_DEMO_NOW` | The demo's clock (epoch seconds or ISO 8601 UTC), for reproducible demo data |

Variables a test sets (`LOOPSTER_NO_FLOCK`, `LOOPSTER_CRONTAB_BIN`, `LOOPSTER_SCHTASKS_FAKE` and the like) are not meant for daily use.

An environment variable must be set where the runner starts. For a runner started at boot, put the value into `config.env` or `loopster/models.conf` instead.

```bash
LOOPSTER_SANDBOX=repo loopster/start.sh
```

```powershell
$env:LOOPSTER_SANDBOX = 'repo'; loopster\start.ps1
```

## loopster/models.conf

The project's committed baseline for the [Controls](controls.md#settings) settings, created from the kit's template the first time Loopster is installed (install never overwrites it). It holds `KEY="value"` lines; the template lists the main keys with comments, most of them commented out.

```bash
LOOPSTER_LADDER="haiku-low sonnet-medium sonnet-high sonnet-xhigh opus-medium opus-high opus-xhigh fable-high"
LOOPSTER_DEFAULT_RUNG="opus-medium"
LOOPSTER_FABLE_FALLBACK="opus-xhigh"
LOOPSTER_OWNER_QUEUE="loopster/OWNER_QUEUE.md"
# LOOPSTER_TURN_BUDGET=50
```

Edit it by hand and commit, or let `request save-defaults` move the overlay's values into it. Changes are read before the next attempt; no restart is needed. A value must not hold `"`, `` ` ``, `$` or `\` (`LOOPSTER_RUNG_TRIAL_PIN_RE` is written in single quotes and may hold `\`). On Windows, edit it with any editor that keeps UTF-8; either line end is read.

```powershell
notepad loopster\models.conf
git add loopster/models.conf; git commit -m "chore(loopster): ceiling opus-high"
```

## Step tags

Every step line in `loopster/TASKS.md` carries a tag in braces after its id:

```text
- [ ] **S012** {rung:opus-medium est:12m tok:2M} Add the export endpoint. Files: api/export.py. Verify: pytest tests/test_export.py
```

| Field | Meaning | Default when missing |
|---|---|---|
| `rung:<model>-<effort>` | The rung the step runs on; it must be on the project's ladder | `LOOPSTER_DEFAULT_RUNG` (a warning) |
| `est:<n>m` | Expected minutes (`12m`, `1h`) | the median of finished steps on that rung |
| `tok:<n>[kMG]` | Expected tokens, cache reads included (`800k`, `2M`) | the median of finished steps on that rung |
| `tier:t1`…`tier:t6` | How strong the step must be, instead of a rung; your tier map picks the agent and model ([Tiers](writing-programs.md#tiers-and-step-keys)). A tag holds `tier:` or `rung:`, never both | the default rung |
| `pin` | A bare word: the [rung trial](controls.md#models) never shifts this step | not pinned |
| `after:<ids>` | The steps this step needs first, e.g. `after:S004,S005`; `par` means it needs only the last step before it that has neither ([Step order](writing-programs.md#step-order-and-after)) | waits for every earlier step |
| `needs:<items>` | Something from your computer or from you, e.g. `needs:bwrap` ([Prerequisites](writing-programs.md#prerequisites-with-needs)) | nothing |
| `tests:<level>` | How many tests the step runs: `full`, `smart`, `changed`, `fast` or `off` ([Tests for each step](writing-programs.md#tests-for-each-step)) | the project's setting |
| `vendors:`, `local-only`, `caps:` | Which agents may run the step ([Step keys](writing-programs.md#tiers-and-step-keys)) | any agent of the tier |

`est` and `tok` feed the status tables, the projected finish, `LOOPSTER_RELATIVE_CAP` and `LOOPSTER_STEP_TOKEN_CAP`. `max` effort is never a rung. [Writing programs](writing-programs.md) explains how to choose them. Check a steps file before you hand it over:

```bash
loopster/new_program.sh --check steps.md
```

```powershell
loopster\new_program.ps1 -Check steps.md
```

## Older projects (adoption)

Three Worker settings decide whether Loopster adds knowledge files and a brief when a phase starts. `LOOPSTER_ADOPT` (`on` or `off`, default `on`; `off` behaves as 4.9), `LOOPSTER_ADOPT_BRIEF_MIN` (default `10`; `0` = every phase) and `LOOPSTER_ADOPT_TIER` (default `t5`). They apply from the next phase start on, never to a running phase.

```bash
python3 loopster/controls.py set LOOPSTER_ADOPT off
```

```powershell
py -3 loopster\controls.py set LOOPSTER_ADOPT off
```

What adoption does: [Older projects are adopted automatically](concepts.md#older-projects-are-adopted-automatically).

## loopster/RULES.md

The project's rules for every worker: build, test and run commands, conventions, what not to touch, lessons learned. Install creates it from a template with a pending "Project specifics" section; the first program's `S000` step fills that in by looking at the repository. It is yours: install and kit upgrades never overwrite it, and workers read it at the start of every step. Keep it short, since every worker pays for every line.

```bash
"${EDITOR:-nano}" loopster/RULES.md && git add loopster/RULES.md && git commit -m "chore(loopster): rules"
```

```powershell
notepad loopster\RULES.md; git add loopster/RULES.md; git commit -m "chore(loopster): rules"
```

Program-specific context (what one program is about, its decisions) belongs in the header of `loopster/TASKS.md` instead, under `## Context loading`.

## loopster/PROMPT.md

The prompt every worker session starts with: do only the first unchecked step, verify it, record it in `loopster/PROGRESS.md`, commit, exit; never ask questions; how to hand off, report an environment fault or a decision it took. It is the kit's file: install copies it and every kit upgrade replaces it, so do not edit it; put project rules into `loopster/RULES.md`. `loopster/VERIFY_PROMPT.md` is the same for the verifier session of [Verification](verification.md).

```bash
diff loopster/PROMPT.md ~/.claude/loopster/PROMPT.md && echo "PROMPT.md matches the installed kit"
```

```powershell
if ((Get-FileHash loopster\PROMPT.md).Hash -eq (Get-FileHash "$HOME\.claude\loopster\PROMPT.md").Hash) { 'PROMPT.md matches the installed kit' }
```

## Other files in loopster/

| Path | What it is |
|---|---|
| `loopster/TASKS.md` | The running program: header, context, steps ([Writing programs](writing-programs.md)) |
| `loopster/PROGRESS.md` | One entry per worker session, newest at the bottom |
| `loopster/OWNER_QUEUE.md` | What Loopster left for you: decisions it took, credentials it worked around, deferred steps |
| `loopster/queue/` | Programs waiting to run, in name order (gitignored) |
| `loopster/archive/` | Finished programs with their tasks, progress and metrics |
| `loopster/KIT_VERSION` | The kit version this project was installed from |
| `loopster/.state/` | Runner state: overlay, requests, metrics, locks (gitignored; never edit by hand) |
| `loopster/loopster.log` | The runner's log |

## If something goes wrong

- **A tool prints a warning about `config.env`.** A line did not parse or names an unknown key. The tool skips that line and goes on. Fix the spelling, then check with `python3 config.py <KEY>` in `<kit home>`.
- **A setting seems to have no effect.** Run `python3 loopster/controls.py show`: it names the layer each value came from. A value in the overlay or in `models.conf` wins over `config.env` and the environment.
- **A setting works by hand but not after a reboot.** A runner started at boot does not see your shell's variables. Put the value into `config.env` or `loopster/models.conf`.
- **`new_program.sh --check` reports a tag error.** Each step has either `rung:` or `tier:`, a rung on your ladder, and an `est:` like `12m`. The message names the step and the field.
