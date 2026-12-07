# Controls

Controls are the settings and actions you can change while a loop runs, without editing files by hand: the time limits, the model ladder, budgets and guards, the worker sandbox, runner actions such as pause and kill, and requests that edit the steps or the queue. The same controls are available on the command line (`controls.py`) and in the Controls drawer of the [web dashboard](web-dashboard.md).

The [reference](#settings) below is generated from the catalogue in `controls.py` by `tools/gen_controls_ref.py`, so it lists exactly the settings your version knows.

## Where a value comes from

A setting's effective value is the last of these layers that sets it ([Configuration](configuration.md#precedence) has the details):

1. the kit default (the **Default** column below);
2. `<kit home>/config.env`, a default for every loop on this machine;
3. an environment variable of the same name;
4. `loop/models.conf`, the project's committed baseline;
5. the overlay `loop/.state/controls.json`, written by `controls.py` and the web page (not committed).

An empty overlay changes nothing, so a new loop behaves exactly as the defaults say. `controls.py show` prints every key with its value and the layer it came from. The [machine policy](#machine-policy) is applied after these layers.

**Applies** in the tables says when a change takes effect:

| Applies | Meaning |
|---|---|
| next attempt | read before the next attempt starts; no restart needed |
| next attempt; while waiting | as above, and checked again every 15 seconds while the runner waits (a guard or run window you change ends or starts a wait at once) |
| attempt start | fixed for a running attempt; the next attempt uses the new value |
| next program | used when the next program is installed or queued |

## Change a setting

```bash
python3 loop/controls.py show                        # every key, value and source
python3 loop/controls.py get LOOP_CEILING_RUNG
python3 loop/controls.py set LOOP_CEILING_RUNG opus-high
python3 loop/controls.py unset LOOP_CEILING_RUNG     # back to the layer below the overlay
python3 loop/controls.py undo                        # revert the last change
python3 loop/controls.py reset                       # drop every change (rung overrides stay)
loop/start.sh --controls                             # same as show
```

```powershell
python loop\controls.py show
python loop\controls.py get LOOP_CEILING_RUNG
python loop\controls.py set LOOP_CEILING_RUNG opus-high
python loop\controls.py unset LOOP_CEILING_RUNG
python loop\controls.py undo
python loop\controls.py reset
loop\start.ps1 -Controls
```

Every value is checked before it is stored: its type and range (see [Value types](#value-types)) and these rules across keys, against the values that would result:

- `LOOP_FLOOR_RUNG` is not above `LOOP_CEILING_RUNG` on the ladder.
- `LOOP_ALLOWED_RUNGS`, when set, holds at least one rung between the floor and the ceiling.
- Every rung key names a rung of `LOOP_LADDER`; a new ladder is refused while a key names a rung outside it.
- `SOFT_LIMIT` is shorter than `ITERATION_TIMEOUT`, and `LOOP_RELATIVE_CAP_FLOOR` is not longer.

A refused value prints `controls: <reason>` and exits 2. Every change, refused ones included, is recorded in `loop/.state/controls.log` (`controls.py log`), with the time, source (`cli` or `web`) and user.

To keep changed settings for good, write them into `loop/models.conf` and commit them with the `save-defaults` request (below), or the **Save as defaults…** button in the drawer's History panel.

### Presets and rung overrides

```bash
python3 loop/controls.py preset list
python3 loop/controls.py preset apply Economy
python3 loop/controls.py preset save "My nights"     # the current changes, under a name
python3 loop/controls.py preset delete "My nights"
python3 loop/controls.py override set --program <slug> --target S012 --rung opus-high
python3 loop/controls.py override clear --program <slug> --target S012
```

```powershell
python loop\controls.py preset list
python loop\controls.py preset apply Economy
python loop\controls.py preset save "My nights"
python loop\controls.py preset delete "My nights"
python loop\controls.py override set --program <slug> --target S012 --rung opus-high
python loop\controls.py override clear --program <slug> --target S012
```

Saved presets are stored for the whole machine in `<kit home>/web/presets.json` (`LOOP_PRESETS` points elsewhere). A rung override pins one pending step (`S012`) or every pending step of a phase (`T3`) of the running program to a rung; the step's tag is then ignored.

## Act on the runner

```bash
python3 loop/controls.py pause --hours 3 --reason "my own work"
python3 loop/controls.py release
python3 loop/controls.py stop-after-program            # --stay: stay stopped afterwards (stop flag)
python3 loop/controls.py kill --mode retry --step S012 # retry, escalate, defer or stop
python3 loop/controls.py upgrade --at program          # install the newer kit between programs
loop/start.sh --stop                                   # stop after the running step
python3 loop/controls.py resume && loop/start.sh       # start again
```

```powershell
python loop\controls.py pause --hours 3 --reason "my own work"
python loop\controls.py release
python loop\controls.py stop-after-program
python loop\controls.py kill --mode retry --step S012
python loop\controls.py upgrade --at program
loop\start.ps1 -Stop
python loop\controls.py resume; loop\start.ps1
```

`kill` needs the id of the running step as a confirmation and exits 3 when no step runs. A paused runner keeps running but starts no new step. These actions write a state file that the runner reads; nothing is committed (a `defer` kill commits the deferral).

## Send a request

Requests change `loop/TASKS.md` or the program queue. The runner applies them between steps (at once when no runner is active), so they never collide with a worker's commit.

```bash
python3 loop/controls.py request note --step S014 --text "Use the new schema from S012."
python3 loop/controls.py request note --context --text "The staging server is down until Friday."
python3 loop/controls.py request defer --step S015 --reason "needs a decision"
python3 loop/controls.py request queue-program --slug docs-sweep --text-file steps.md
python3 loop/controls.py request save-defaults
python3 loop/controls.py request-cancel --id <request id>
```

```powershell
python loop\controls.py request note --step S014 --text "Use the new schema from S012."
python loop\controls.py request note --context --text "The staging server is down until Friday."
python loop\controls.py request defer --step S015 --reason "needs a decision"
python loop\controls.py request queue-program --slug docs-sweep --text-file steps.md
python loop\controls.py request save-defaults
python loop\controls.py request-cancel --id <request id>
```

No request rewords, ticks or deletes a step. `request undo-step` is described in [Undo](undo.md).

## Set the machine policy

```bash
python3 loop/controls.py policy show
python3 loop/controls.py policy set max_active_workers 2
python3 loop/controls.py policy set priority <project id> <project id>
python3 loop/controls.py policy set plan_guard.weekly 90
python3 loop/controls.py policy unset plan_guard.weekly
```

```powershell
python loop\controls.py policy show
python loop\controls.py policy set max_active_workers 2
python loop\controls.py policy set priority <project id> <project id>
python loop\controls.py policy set plan_guard.weekly 90
python loop\controls.py policy unset plan_guard.weekly
```

The policy file is shared: any loop's `controls.py` (or the drawer's Machine policy panel) changes it for every loop on the machine.

## In the web dashboard

Open the Controls drawer (**⚙ Controls**) and unlock the page with its token ([Web dashboard](web-dashboard.md#the-controls-drawer)). The panels map to the reference below:

| Reference section | Drawer panel |
|---|---|
| [Settings](#settings) | **Time settings**, **Models settings**, **Budget settings**, **Retries settings**, **Worker settings** (one form per group; the **Web** column names it); every key in **All settings** |
| [Presets](#presets) | **Presets** |
| [Machine policy](#machine-policy) | **Machine policy** |
| [Runner actions](#runner-actions) | **Runner** and the drawer head (Stop after step, Resume, Pause…) |
| [Requests](#requests) | **Tasks and queue**, **Requests**, the tree's **rung…** buttons, and **History** (Undo, Reset, Save as defaults) |

The page shows a what-if preview (the effect on the projected finish) before it applies a settings change, and it runs the same `controls.py` commands, so the CLI and the page always agree. Keys whose **Web** column says "All settings (read only)" are changed with the CLI.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | done |
| 1 | a request failed when it was applied |
| 2 | refused: unknown key, a value out of range, a broken rule, an unreadable file |
| 3 | conflict: the state refuses it (no step is running, the kit is current, nothing to undo, a refused undo-step) |

## Keep this page up to date

The part from [Settings](#settings) to the end is generated. After a change to `kit/controls.py`, run `python3 tools/gen_controls_ref.py`; `python3 tools/gen_controls_ref.py --check` fails when the page is out of date or misses a key.

<!-- gen_controls_ref:begin (generated by tools/gen_controls_ref.py; do not edit by hand) -->

## Settings

80 settings in 10 groups. **Applies** says when a change takes effect; **Web** names the panel of the Controls drawer that edits the key (every key is also in the drawer's **All settings** table).

### Time

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `SOFT_LIMIT` | Elapsed time after which the runner logs that the step is running long. Nothing is stopped. | duration | 1m–24h | `15m` | ≤3.0 | attempt start | Time settings |
| `ITERATION_TIMEOUT` | Safety cap of one attempt: a worker still running after this long is killed and the attempt counts as failed. Must be longer than `SOFT_LIMIT`. | duration | 5m–24h | `60m` | ≤3.0 | attempt start | Time settings |
| `LOOP_RELATIVE_CAP` | Kill an attempt that runs longer than this many times its step's `est:` (at least `LOOP_RELATIVE_CAP_FLOOR`, at most `ITERATION_TIMEOUT`). `0` = off. | ratio | 0, 1.0–20.0 | `0` | 3.7 | attempt start | Time settings |
| `LOOP_RELATIVE_CAP_FLOOR` | Shortest run time `LOOP_RELATIVE_CAP` allows an attempt. | duration | 1m–24h | `20m` | 3.7 | attempt start | Time settings |
| `PAUSE_SECONDS` | Seconds the runner waits between two attempts. | int | 0–3600 | `2` | ≤3.0 | next attempt | Time settings |
| `LOOP_RUN_WINDOWS` | Times of the week when new steps may start, e.g. `mon-fri 09:00-17:00; sat,sun 10:00-14:00`. A running step is never cut. Empty = always. | windows | — | empty | 3.7 | next attempt; while waiting | Time settings |
| `LOOP_RUN_TZ` | Time zone of `LOOP_RUN_WINDOWS`. Empty = the runner's local time. | tz | — | empty | 3.7 | next attempt; while waiting | Time settings |

### Runner

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `MAX_ITERATIONS` | Stop the runner (exit code 3) after this many attempts. `0` = no cap. | int | 0–100000 | `0` | ≤3.0 | next attempt | Runner |
| `LOOP_ACTIVITY_MAX_MB` | The most stream data (MB before compression) kept per attempt for the step work view; a longer stream keeps its start and its final message. | int | 1–500 | `20` | 4.5 | next attempt | All settings (read only) |
| `LOOP_ACTIVITY_KEEP_DAYS` | Days a kept attempt stream stays (`loop/.state/activity/`, local only); older ones are removed, their summary and the removal date stay. The running program's are always kept. `0` = keep every stream. | int | 0–3650 | `30` | 4.5 | next attempt | All settings (read only) |
| `LOOP_LIVE_VIEW` | `on` = the web page offers the Live screen and a screen button on every step (token with `view.live`); `off` = none of them, and their routes answer 404. | enum | `off`, `on` | `off` | 4.5 | next attempt | All settings (read only) |
| `LOOP_LIVE_PARTIAL` | `on` = Claude Code workers run with `--include-partial-messages`, so the Live screen shows text word by word; bigger streams, counted in `LOOP_ACTIVITY_MAX_MB`. | enum | `off`, `on` | `off` | 4.5 | attempt start | All settings (read only) |

### Models

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `LOOP_LADDER` | The rungs this loop may use, cheapest first. Escalation climbs it. | ladder | — | `haiku-low sonnet-medium sonnet-high sonnet-xhigh opus-medium opus-high opus-xhigh fable-high` | ≤3.0 | next attempt | Models settings |
| `LOOP_DEFAULT_RUNG` | Rung of a step that has no `{rung:…}` tag. | rung | a ladder rung | `opus-medium` | ≤3.0 | next attempt | Models settings |
| `LOOP_FLOOR_RUNG` | No step runs below this rung. Empty = no floor. | rung | a ladder rung, or empty | empty | ≤3.0 | next attempt | Models settings |
| `LOOP_CEILING_RUNG` | No step runs above this rung, retries included. Empty = no ceiling. | rung | a ladder rung, or empty | empty | 3.7 | next attempt | Models settings |
| `LOOP_ALLOWED_RUNGS` | Only these rungs are used; any other rung maps to the next allowed rung up, else down. Empty = every rung of the ladder. | rungs | ladder rungs, or empty | empty | 3.7 | next attempt | Models settings |
| `LOOP_ESCALATE` | `1`: an attempt that ends without the step done retries one rung higher. `0`: always the planned rung. | bool | `0`, `1` | `1` | ≤3.0 | next attempt | Models settings |
| `LOOP_ESCALATE_BY` | How many rungs one escalation climbs. | int | 1–2 | `1` | 3.7 | next attempt | Models settings |
| `LOOP_FABLE_FALLBACK` | Rung used while Fable is at its usage limit; the session continues on it at once. | rung | a ladder rung | `opus-xhigh` | ≤3.0 | next attempt | Models settings |
| `LOOP_MODEL_SELECTION` | `0`: pass no `--model` / `--effort` to Claude Code (its own defaults), e.g. on an account without these models. | bool | `0`, `1` | `1` | ≤3.0 | next attempt | Models settings |
| `LOOP_RUNG_TRIAL` | Test whether steps do as well one rung below their tag: `alternate` shifts every second eligible step, `all` every eligible step. A shifted step that fails retries on its tag. | enum | `off`, `alternate`, `all` | `off` | 3.1 | next attempt | Models settings |
| `LOOP_RUNG_TRIAL_FLOOR` | The rung trial never shifts a step below this rung. | rung | a ladder rung | `sonnet-medium` | 3.1 | next attempt | Models settings |
| `LOOP_RUNG_TRIAL_PIN_RE` | Steps whose text matches this POSIX extended regular expression (case-insensitive) are never shifted by the rung trial. Empty = no pin. | ere | — | `(^\|[^a-z])(recon\|plan\|design\|expand\|review\|audit\|verif\|record\|release\|migrat\|secur\|secret\|credential\|auth\|permission\|crypt\|diagnos)` | 3.1 | next attempt | Models settings |
| `LOOP_DOWNGRADE_AT` | When the plan's weekly usage is at or above this percent, steps run one rung lower (not below the floor). `0` = off. | percent | 0–100 | `0` | 3.7 | next attempt | Models settings |

### Retries

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `STALL_LIMIT` | Attempts without progress before a step counts as stuck. | int | 1–20 | `3` | ≤3.0 | next attempt | Retries settings |
| `LOOP_DIAGNOSE` | `1`: a stuck step gets a diagnose-and-fix step `<id>dx` before it is deferred. `0`: defer at once. | bool | `0`, `1` | `1` | 3.7 | next attempt | Retries settings |

### Budget

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `LOOP_TURN_BUDGET` | After this many turns a worker is told to hand off; the step continues in a fresh session on the same rung. `0` = off. | int | 0, 10–1000 | `50` | 3.1 | next attempt | Budget settings |
| `LOOP_MAX_CONTINUES` | Hand-offs of one step through the turn budget before a further one counts as a failed attempt. | int | 0–50 | `4` | 3.1 | next attempt | Budget settings |
| `LOOP_STEP_TOKEN_CAP` | Kill an attempt that has used more than this many times its step's `tok:`. `0` = off. | ratio | 0, 1.0–50.0 | `0` | 3.7 | attempt start | Budget settings |
| `LOOP_PROGRAM_TOKEN_BUDGET` | Tokens the whole program may use; above it no new step starts. `0` = off. | count | 0–10G | `0` | 3.7 | next attempt; while waiting | Budget settings |
| `LOOP_PROGRAM_COST_BUDGET` | Cost-equivalent in US dollars the whole program may use (as `status.py` prices it); above it no new step starts. `0` = off. | money | 0–1000000 | `0` | 3.7 | next attempt; while waiting | Budget settings |
| `LOOP_DAY_TOKEN_CAP` | Tokens per calendar day; above it no new step starts until the next day. `0` = off. | count | 0–10G | `0` | 3.7 | next attempt; while waiting | Budget settings |
| `LOOP_DAY_COST_CAP` | Cost-equivalent in US dollars per calendar day. `0` = off. | money | 0–1000000 | `0` | 3.7 | next attempt; while waiting | Budget settings |
| `LOOP_GUARD_WEEKLY` | Start no new step while the plan's weekly usage is at or above this percent, to leave room for your own sessions. `0` = off. | percent | 0–100 | `0` | 3.7 | next attempt; while waiting | Budget settings |
| `LOOP_GUARD_5H` | The same for the plan's 5-hour window. `0` = off. | percent | 0–100 | `0` | 3.7 | next attempt; while waiting | Budget settings |
| `LOOP_GUARD_MAX_AGE` | Plan-usage readings older than this are ignored by the guards and the downgrade. | duration | 1m–24h | `30m` | 3.7 | next attempt; while waiting | Budget settings |
| `LIMIT_FALLBACK_WAIT` | Wait after a usage-limit message that names no reset time. | duration | 1m–12h | `30m` | ≤3.0 | next attempt | Budget settings |
| `LIMIT_MAX_WAITS` | Stop the runner (exit code 6) after this many usage-limit waits in a row. `0` = no cap. | int | 0–1000 | `0` | ≤3.0 | next attempt | Budget settings |
| `FABLE_FALLBACK_WAIT` | How long Fable is skipped after it hit its limit when no reset time is known. | duration | 0–48h | `5h` | ≤3.0 | next attempt | Budget settings |
| `ENV_BACKOFF_MAX` | Longest single wait between two retries of an environment fault (the waits double from 1 minute). | duration | 1m–24h | `30m` | ≤3.0 | next attempt | Budget settings |
| `LOOP_MIN_FREE_MB` | Less free disk space than this (MB) is an environment fault. `0` = no check. | int | 0–1048576 | `2048` | ≤3.0 | next attempt | Budget settings |

### Worker

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `LOOP_WORKER_LEAN` | `1`: start workers with less context (the next five keys apply only then). | bool | `0`, `1` | `0` | 3.1 | next attempt | Worker settings |
| `LOOP_WORKER_MCP` | MCP servers a lean worker keeps. Empty = none. | names | — | empty | 3.1 | next attempt | Worker settings |
| `LOOP_WORKER_CLAUDEAI` | `0`: a lean worker gets no claude.ai connectors and account skills. | bool | `0`, `1` | `1` | 3.1 | next attempt | Worker settings |
| `LOOP_WORKER_MEMORY` | `0`: a lean worker does not load the auto-memory index. | bool | `0`, `1` | `1` | 3.1 | next attempt | Worker settings |
| `LOOP_WORKER_HOOKS` | `0`: a lean worker runs no user or project hooks (the kit's turn-budget hook still runs). | bool | `0`, `1` | `1` | 3.1 | next attempt | Worker settings |
| `LOOP_WORKER_PLUGINS_DROP` | Plugins (the name before `@`) disabled for lean workers. | names | — | empty | 3.1 | next attempt | Worker settings |
| `LOOP_BRIEF` | `0`: workers read the rules and Context loading as in 4.1 even when the program has a brief (`1`: they read the brief's shared part and their topic instead). | bool | `0`, `1` | `1` | 4.2 | next attempt | Worker settings |
| `LOOP_KNOWLEDGE` | `0`: the project's knowledge files (`loop/knowledge/`) are left alone: briefs do not inline them, the runner does not report their stale entries and workers do not keep them current (`1`: used when `loop/knowledge/map.md` exists; a project without them is not affected). | bool | `0`, `1` | `1` | 4.2 | next attempt | Worker settings |

### Safety

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `LOOP_SANDBOX` | Worker confinement: `off` (no confinement, as in 3.x), `repo` (writes only in the repository, network allowlist), `strict` (reads limited too), `process` (whole worker under the sandbox runtime), `container` (Docker or Podman). See [Sandbox](sandbox.md). | enum | `off`, `repo`, `strict`, `process`, `container` | `off` | 4.0 | attempt start | Worker settings |
| `LOOP_SANDBOX_NET` | Hosts shell commands may reach (`*.example.org` allowed); `*` = any host. Empty = no network for shell commands. | domains | — | empty | 4.0 | attempt start | Worker settings |
| `LOOP_SANDBOX_READ` | Extra readable folders in `strict`. | paths | — | empty | 4.0 | attempt start | Worker settings |
| `LOOP_SANDBOX_WRITE` | Extra writable folders. | paths | — | empty | 4.0 | attempt start | Worker settings |
| `LOOP_SANDBOX_DENY` | Extra folders a worker may not read, added to the built-in list. | paths | — | empty | 4.0 | attempt start | Worker settings |
| `LOOP_SANDBOX_IMAGE` | Container image of the `container` mode. | image | — | `loop-kit-worker:4` | 4.0 | attempt start | Worker settings |
| `LOOP_SANDBOX_ENGINE` | Container engine of the `container` mode. | enum | `auto`, `docker`, `podman` | `auto` | 4.0 | attempt start | Worker settings |
| `LOOP_SANDBOX_FIREWALL` | `1`: default-deny firewall inside the container (only `LOOP_SANDBOX_NET` and the Claude API). | bool | `0`, `1` | `0` | 4.0 | attempt start | Worker settings |
| `LOOP_VERIFY` | After a step is done the runner checks it itself: `commands` runs the `Verify:` commands, `full` also asks a verifier session about the rest. A failed check reopens the step. See [Verification](verification.md). | enum | `off`, `commands`, `full` | `off` | 4.0 | next attempt | All settings (read only) |
| `LOOP_VERIFY_RUNG` | Rung of the verifier session. | rung | a ladder rung | `sonnet-medium` | 4.0 | next attempt | All settings (read only) |
| `LOOP_VERIFY_TIMEOUT` | Time limit of each checked command, and of the verifier session. | duration | 1m–4h | `20m` | 4.0 | next attempt | All settings (read only) |
| `LOOP_VERIFY_SKIP_RE` | Steps whose text matches this regular expression are not verified. Empty = none skipped. | ere | — | empty | 4.0 | next attempt | All settings (read only) |
| `LOOP_PLAN_REVIEW` | `on`: programs installed or queued from now on start with a plan review step `S000r`. See [Plan checker](plan-checker.md). | enum | `off`, `on` | `off` | 4.0 | next program | All settings (read only) |
| `LOOP_PLAN_REVIEW_RUNG` | Rung of the plan review step. | rung | a ladder rung | `opus-high` | 4.0 | next program | All settings (read only) |

### Throughput

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `LOOP_PARALLEL` | Steps that may run at once, each in its own git worktree (steps tagged `par` or `after:`). `1` = one step at a time in file order, tags ignored. Capped by the machine policy's `max_active_workers`; a lower value lets running steps finish. | int | 1–8 | `1` | 4.1 | next attempt | All settings (read only) |
| `LOOP_WORKTREE_KEEP` | `1`: keep a parallel step's worktree and branch after its merge (debugging). | bool | `0`, `1` | `0` | 4.1 | next attempt | All settings (read only) |
| `LOOP_LIMIT_FALLBACK` | Rung of another agent (e.g. `codex:gpt-6.2-sol-medium`) that runs cheap, checkable steps while Claude waits out a usage limit; empty = wait (3.x). | agentrung | — | empty | 4.1 | next attempt | All settings (read only) |
| `LOOP_LIMIT_FALLBACK_MAX_RUNG` | Highest planned rung a step may have to run on the limit fallback. | rung | a ladder rung | `sonnet-high` | 4.1 | next attempt | All settings (read only) |
| `LOOP_AGENT_PRICES` | Prices for agents that report no cost: `<agent>:<model>=<in>/<out>[/<cached>]` in $ per million tokens, space-separated. | prices | — | empty | 4.1 | next attempt | All settings (read only) |
| `LOOP_BLOCK_AFTER` | How long the loop waits on one step (a fault only that step has) before it sets the step aside and runs the next step that does not depend on it. 0 = off: wait on the step as 4.1 did. | duration | 0, 5s–24h | `5m` | 4.2 | next attempt | All settings (read only) |

### Notifications

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `LOOP_NOTIFY` | `on`: send this platform's events to the channels set up in the machine file `notify.env` (`loop-kit notify setup <channel>`). `off` = the runner never calls the notifier. | enum | `off`, `on` | `off` | 4.1 | next attempt | Notifications settings |
| `LOOP_NOTIFY_CHANNELS` | Channels to use (`ntfy telegram email desktop webhook`); empty = every configured channel. | names | — | empty | 4.1 | next attempt | Notifications settings |
| `LOOP_NOTIFY_EVENTS` | Events sent: `step_done program_done all_done stuck deferred owner_queue verify_failed usage_wait env_fault runner_stopped merge_conflict limit_fallback blocked skip_ahead unblocked waiting_blocked`. | names | — | `program_done all_done stuck deferred owner_queue env_fault runner_stopped blocked waiting_blocked` | 4.1 | next attempt | Notifications settings |
| `LOOP_NOTIFY_DETAIL` | `ids`: ids and counts only. `full`: also the step title, the reason line and the owner-queue line. | enum | `ids`, `full` | `ids` | 4.1 | next attempt | Notifications settings |
| `LOOP_NOTIFY_RATE` | Messages per hour per channel; events above it go out later as one digest. | int | 1–60 | `6` | 4.1 | next attempt | Notifications settings |
| `LOOP_NOTIFY_DIGEST` | Shortest gap between two digests of held events. | duration | 1m–24h | `1h` | 4.1 | next attempt | Notifications settings |
| `LOOP_NOTIFY_QUIET` | Quiet hours `HH:MM-HH:MM` in `LOOP_TZ`: events are held and sent as one digest at the end; empty = none. | clockrange | — | empty | 4.1 | next attempt | Notifications settings |
| `LOOP_NOTIFY_LABEL` | Name shown for this platform in messages; empty = the repository folder name. | label | — | empty | 4.1 | next attempt | Notifications settings |

### Warnings

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `LOOP_WARN_TIME_PCT` | Elapsed time of the running step, in % of its `est:`, at which the Warnings list says it runs long. No `est:`, no warning. | int | 100–1000 | `150` | 4.5 | next attempt | All settings (read only) |
| `LOOP_WARN_TOKENS_PCT` | Tokens of the running step (or of the program's done steps), in % of their `tok:`, at which the Warnings list says they use many tokens. | int | 100–1000 | `150` | 4.5 | next attempt | All settings (read only) |

## Value types

Every value is stored as text. No value may hold a line break, `"`, `` ` ``, `$` or `\` (regular-expression keys may hold `\`).

| Type | Accepted |
|---|---|
| `agentrung` | A rung of any agent, `[<agent>:]<model>[-<effort>]`, or empty. |
| `bool` | `0` or `1` (a switch on the page). |
| `clockrange` | `HH:MM-HH:MM` (24-hour clock; an end before the start runs across midnight) or empty. |
| `count` | A whole number with an optional `k`, `M` or `G` (×10³, ×10⁶, ×10⁹), e.g. `200M`. `0` = off. |
| `domains` | Host names separated by spaces or commas; `*.` before a name allows its subdomains, `:port` limits the port; `*` alone = any host. |
| `duration` | A number with an optional unit `s`, `m`, `h` or `d` (`90`, `15m`, `2h`); a bare number is seconds. |
| `enum` | One of the listed choices. |
| `ere` | A POSIX extended regular expression of at most 400 characters. |
| `image` | A container image name (`name:tag`, a registry prefix allowed). |
| `int` | A whole number. |
| `label` | Letters, digits, space and `_ . : @ -`, at most 40 characters, or empty. |
| `ladder` | 1–12 rungs separated by spaces, cheapest first, no duplicates; effort `low`, `medium`, `high` or `xhigh` (`max` is never a rung). Another agent's rung is `<agent>:<model>[-<effort>]`, e.g. `codex:gpt-6.2-sol-medium` (agents are defined in the machine file `agents.conf`). |
| `money` | US dollars with up to two decimals (`25`, `7.50`). `0` = off. |
| `names` | Names separated by spaces or commas (letters, digits, `_ . : @ -`), at most 32. |
| `paths` | Absolute folders (`/data`, `~/cache`, `C:/data`) separated by spaces. |
| `percent` | A whole number 0–100. `0` = off. |
| `prices` | Space-separated `<agent>:<model>=<in>/<out>[/<cached>]` items ($ per million tokens). |
| `ratio` | `0` (off) or a decimal with one digit after the point (`1.5`). |
| `rung` | A rung of this loop's `LOOP_LADDER`, `<model>-<effort>` (`opus-high`). |
| `rungs` | Rungs of the ladder separated by spaces. |
| `tz` | `UTC` or a zone name such as `Europe/Berlin`. |
| `windows` | Entries `<days> <HH:MM>-<HH:MM>` separated by `;`. Days: `daily`, `mon` … `sun`, a range `mon-fri` or a list `sat,sun`. An end before the start runs across midnight; `24:00` is allowed; at most 14 entries. |

## Presets

A preset changes several settings in one step (one History entry, undone by one **Undo**). `unset` = the key goes back to its default.

| Preset | Settings | Intent |
|---|---|---|
| Balanced | every changed setting removed | The kit defaults: clears every changed setting (same as `reset`). |
| Economy | `LOOP_CEILING_RUNG=opus-high`, `LOOP_FABLE_FALLBACK=opus-high`, `LOOP_DOWNGRADE_AT=60`, `LOOP_STEP_TOKEN_CAP=3`, `LOOP_ESCALATE_BY=1` | Fewer tokens: expensive rungs only where a step's tag asks for them. |
| Quality | `LOOP_FLOOR_RUNG=opus-medium`, `LOOP_CEILING_RUNG` unset, `LOOP_DOWNGRADE_AT=0`, `LOOP_ESCALATE_BY=2`, `LOOP_RUNG_TRIAL=off` | No cheap rungs and fast escalation. |
| Night only | `LOOP_RUN_WINDOWS=daily 22:00-07:00`, `LOOP_RUN_TZ` unset | Start steps only between 22:00 and 07:00 (the runner's local time). |
| Protect interactive | `LOOP_GUARD_WEEKLY=85`, `LOOP_GUARD_5H=80`, `LOOP_DOWNGRADE_AT=70`, `LOOP_CEILING_RUNG=opus-high` | Leave plan headroom for your own Claude Code sessions. |

## Machine policy

Limits shared by every loop on this machine, in `<kit home>/policy.json` (`LOOP_POLICY` points elsewhere). Only loops on kit 3.7 or later obey them.

| Key | Type | Range | Default | Meaning |
|---|---|---|---|---|
| `max_active_workers` | int | 0–32 | `0` (no limit) | Workers that may run at once on this machine, over every loop. A loop over the limit waits for a free slot. |
| `priority` | list of project ids | at most 64, no duplicates | empty | Which loops get a free slot first (project id = `<folder name>-<hash>`, as the web page shows it); unlisted loops come last. |
| `plan_guard.weekly` | percent | 0–100 | `0` (off) | Like `LOOP_GUARD_WEEKLY` for every loop; the stricter of the two wins. |
| `plan_guard.five_hour` | percent | 0–100 | `0` (off) | Like `LOOP_GUARD_5H` for every loop; the stricter of the two wins. |
| `warn_usage_pct` | percent | 50–99 | `90` | Plan usage (% of a session or weekly window) at which the logo turns amber, the Usage rows turn amber and the Warnings list warns that the plan is near its limit. One value for the machine (plan usage belongs to the account). Shown only; loops wait at 100 %. |

## Runner actions

Carried out at once (a state file the runner reads); nothing is committed.

| Action | Usage | What it does |
|---|---|---|
| `resume` | `resume` | before loop/start.sh: refused during a kit upgrade; drops stop-after-program |
| `stop-after-program` | `stop-after-program [--program PROGRAM] [--cancel] [--stay]` | stop the runner once this program is archived |
| `pause` | `pause [--until UNTIL] [--hours HOURS] [--indefinite] [--reason REASON]` | hold the runner (no new step starts) until a time, for N hours or until released |
| `release` | `release` | end a pause |
| `kill` | `kill --mode {retry,escalate,defer,stop} --step STEP` | kill the running step now |
| `upgrade` | `upgrade [--at {step,program}] [--cancel]` | install the newer machine kit at the next step or program boundary |

## Requests

Queued under `loop/.state/requests/` and applied by one writer between steps (`apply`). Task requests edit `loop/TASKS.md` and commit; queue requests change `loop/queue/` (not committed).

| Request | Usage | What it does |
|---|---|---|
| `note` | `request note --step <id> \| --context, --text <text>` | Add `  - Note from owner (<date>): <text>` under a pending step, or at the end of `## Context loading` (every remaining step reads it). |
| `append-step` | `request append-step --text <step line>` | Append a step after the last one; it gets the next free id and is checked like `new_program` checks a step. |
| `defer` | `request defer --step <id> [--reason <text>]` | Mark a pending step `- [~]` (skipped) and add a line to the owner queue. |
| `undefer` | `request undefer --step <id>` | Make a deferred step pending again, with fresh attempt counts. |
| `undo-step` | `request undo-step --step <id> [--reason <text>] [--force]` | Revert a done step's commits and reopen it. See [Undo](undo.md). |
| `queue-reorder` | `request queue-reorder --order <entry> …` | Put the queued programs in a new order (every entry once). |
| `queue-hold` | `request queue-hold --entry <name>` | Hold a queued program: the runner skips it until it is released. |
| `queue-release` | `request queue-release --entry <name>` | Release a held program. |
| `queue-remove` | `request queue-remove --entry <name>` | Remove a queued program (kept under `loop/queue/removed/`). |
| `queue-restore` | `request queue-restore --entry <name>` | Restore a removed program. |
| `queue-program` | `request queue-program --slug <slug>, --text-file <steps file>` | Check a steps file with `new_program` and queue it (or install it at once when the loop has nothing to do). |
| `queue-edit` | `request queue-edit --entry <name>, --sha256 <hash>, --text-file <steps file>` | Replace a queued program that has not started with new steps (the program editor). Refused when the file changed since the editor opened it, or when the loop has started it. |
| `save-defaults` | `request save-defaults [--keys <KEY> …]` | Write the changed settings into `loop/models.conf` and commit; they leave the overlay. |
| `retry-now` | `request retry-now [--step <id>]` | Check a blocked step now instead of at its next check (without `--step`: every blocked step, or the step the runner waits on). The runner applies it, also during its waits. |
| `resolve` | `request resolve --step <id> [--reason <text>]` | Mark a blocked step's problem as fixed: it leaves the blocked list and runs again next. With no runner active, applied at once (a `PROGRESS` entry, committed). |
| `skip` | `request skip --step <id>, --reason <text>` | Set a pending step aside now, as if it had been blocked for `LOOP_BLOCK_AFTER`: its work is parked and the loop goes on with the steps that do not depend on it. Refused when skip-ahead is off (`LOOP_BLOCK_AFTER=0`) or the step is running. |

## Every controls.py command

| Command | What it does |
|---|---|
| `resume` | before loop/start.sh: refused during a kit upgrade; drops stop-after-program |
| `stop-after-program` | stop the runner once this program is archived |
| `pause` | hold the runner (no new step starts) until a time, for N hours or until released |
| `release` | end a pause |
| `kill` | kill the running step now |
| `upgrade` | install the newer machine kit at the next step or program boundary |
| `schedule` | pause, stop, resume or start the runner at a time or after a step, or retry, resolve or skip a blocked step at a time: add\|list\|cancel\|due (schedule --help) |
| `get` | print the effective value of KEY |
| `set` | set KEY to VALUE in the overlay (validated) |
| `unset` | remove KEY from the overlay |
| `reset` | clear every overlay value (rung overrides are kept) |
| `show` | every key with its effective value and source |
| `undo` | revert the last overlay change not yet undone |
| `log` | the last audit lines of loop/.state/controls.log |
| `preset` | list\|apply NAME\|save NAME\|delete NAME |
| `env` | KEY=VALUE lines for the runner (raw values, catalogue keys only) |
| `request` | queue an owner action on loop/TASKS.md, then apply it unless a runner is active (it applies it between attempts) |
| `draft` | program editor drafts in loop/.state/drafts/: list \| get ID \| save FILE (JSON; no id = new) \| delete ID |
| `override` | rung override for a pending step or phase: set\|clear |
| `apply` | apply pending requests (needs the loop lock; busy = left for the runner) |
| `window-next` | 0 when now is inside a run window (or none is set), else the epoch of the next window start (effective LOOP_RUN_WINDOWS / LOOP_RUN_TZ) |
| `rung` | the model policy for one attempt: base=, planned=, rung=, top=, fallback=, up= and log= lines for run_loop.sh choose_rung |
| `whatif` | projected remaining time, tokens, cost and finish with proposed settings (JSON file: values, unset, preset, overrides); writes nothing |
| `undo-plan` | dry run of request undo-step: the commits and files it reverts, refusals and the warnings --force overrides |
| `request-cancel` | cancel a pending request |
| `policy` | machine policy (LOOP_POLICY, default <kit home>/policy.json): show \| set KEY VALUE… \| set --object JSON \| unset KEY \| log \| runner |

<!-- gen_controls_ref:end -->
