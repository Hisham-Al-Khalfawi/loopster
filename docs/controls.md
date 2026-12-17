# Controls

Controls are the settings and actions you can change while Loopster runs, without editing files by hand: the time limits, the model ladder, budgets and guards, the worker sandbox, runner actions such as pause and kill, and requests that edit the steps or the queue. The same controls are available on the command line (`controls.py`) and on the [web dashboard](web-dashboard.md), in its Controls drawer and its Settings window.

The [reference](#settings) below is generated from the catalogue in `controls.py` by `tools/gen_controls_ref.py`, so it lists exactly the settings your version knows.

## Where a value comes from

A setting's effective value is the last of these layers that sets it ([Configuration](configuration.md#precedence) has the details):

1. the kit default (the **Default** column below);
2. `<kit home>/config.env`, a default for every project on this machine;
3. an environment variable of the same name;
4. `loopster/models.conf`, the project's committed baseline;
5. the overlay `loopster/.state/controls.json`, written by `controls.py` and the web page (not committed).

An empty overlay changes nothing, so a new project behaves exactly as the defaults say. `controls.py show` prints every key with its value and the layer it came from. The [machine policy](#machine-policy) is applied after these layers.

**Applies** in the tables says when a change takes effect:

| Applies | Meaning |
|---|---|
| next attempt | read before the next attempt starts; no restart needed |
| next attempt; while waiting | as above, and checked again every 15 seconds while the runner waits (a guard or run window you change ends or starts a wait at once) |
| attempt start | fixed for a running attempt; the next attempt uses the new value |
| next program | used when the next program is installed or queued |

## Change a setting

```bash
python3 loopster/controls.py show                        # every key, value and source
python3 loopster/controls.py get LOOPSTER_CEILING_RUNG
python3 loopster/controls.py set LOOPSTER_CEILING_RUNG opus-high
python3 loopster/controls.py unset LOOPSTER_CEILING_RUNG     # back to the layer below the overlay
python3 loopster/controls.py undo                        # revert the last change
python3 loopster/controls.py reset                       # drop every change (rung overrides stay)
loopster/start.sh --controls                             # same as show
```

```powershell
python loopster\controls.py show
python loopster\controls.py get LOOPSTER_CEILING_RUNG
python loopster\controls.py set LOOPSTER_CEILING_RUNG opus-high
python loopster\controls.py unset LOOPSTER_CEILING_RUNG
python loopster\controls.py undo
python loopster\controls.py reset
loopster\start.ps1 -Controls
```

Every value is checked before it is stored: its type and range (see [Value types](#value-types)) and these rules across keys, against the values that would result:

- `LOOPSTER_FLOOR_RUNG` is not above `LOOPSTER_CEILING_RUNG` on the ladder.
- `LOOPSTER_ALLOWED_RUNGS`, when set, holds at least one rung between the floor and the ceiling.
- Every rung key names a rung of `LOOPSTER_LADDER`; a new ladder is refused while a key names a rung outside it.
- `SOFT_LIMIT` is shorter than `ITERATION_TIMEOUT`, and `LOOPSTER_RELATIVE_CAP_FLOOR` is not longer.

A refused value prints `controls: <reason>` and exits 2. Every change, refused ones included, is recorded in `loopster/.state/controls.log` (`controls.py log`), with the time, source (`cli` or `web`) and user.

To keep changed settings for good, use the `save-defaults` request (below). It writes them into `loopster/models.conf` and commits them. On the web page, the **Save as defaults…** button in ⚙ Settings › This project › History does the same.

`show` lists every setting, and `explain` tells what one of them does:

![controls.py show in a terminal: every setting with where its value comes from (default or models.conf) and the value; settings with a label show the label first and the key after it.](images/cli-controls-show.png)

![controls.py explain LOOPSTER_LIVE_VIEW in a terminal: the setting's label and group, what it does, when to use it, its effect, default, allowed values, an example and a caution.](images/cli-controls-explain.png)

### Presets and rung overrides

```bash
python3 loopster/controls.py preset list
python3 loopster/controls.py preset apply Economy
python3 loopster/controls.py preset save "My nights"     # the current changes, under a name
python3 loopster/controls.py preset delete "My nights"
python3 loopster/controls.py override set --program <slug> --target S012 --rung opus-high
python3 loopster/controls.py override clear --program <slug> --target S012
```

```powershell
python loopster\controls.py preset list
python loopster\controls.py preset apply Economy
python loopster\controls.py preset save "My nights"
python loopster\controls.py preset delete "My nights"
python loopster\controls.py override set --program <slug> --target S012 --rung opus-high
python loopster\controls.py override clear --program <slug> --target S012
```

Saved presets are stored for the whole machine in `<kit home>/web/presets.json` (`LOOPSTER_PRESETS` points elsewhere). A rung override pins one pending step (`S012`) or every pending step of a topic (`T3`) of the running program to a rung; the step's tag is then ignored.

## Act on the runner

```bash
python3 loopster/controls.py pause --hours 3 --reason "my own work"
python3 loopster/controls.py release
python3 loopster/controls.py stop-after-program            # --stay: stay stopped afterwards (stop flag)
python3 loopster/controls.py kill --mode retry --step S012 # retry, escalate, defer or stop
python3 loopster/controls.py upgrade --at program          # install the newer kit between programs
loopster/start.sh --stop                                   # stop after the running step
python3 loopster/controls.py resume && loopster/start.sh       # start again
```

```powershell
python loopster\controls.py pause --hours 3 --reason "my own work"
python loopster\controls.py release
python loopster\controls.py stop-after-program
python loopster\controls.py kill --mode retry --step S012
python loopster\controls.py upgrade --at program
loopster\start.ps1 -Stop
python loopster\controls.py resume; loopster\start.ps1
```

`kill` needs the id of the running step as a confirmation and exits 3 when no step runs. A paused runner keeps running but starts no new step. These actions write a state file that the runner reads; nothing is committed (a `defer` kill commits the deferral).

## Send a request

Requests change `loopster/TASKS.md` or the program queue. The runner applies them between steps (at once when no runner is active), so they never collide with a worker's commit.

```bash
python3 loopster/controls.py request note --step S014 --text "Use the new schema from S012."
python3 loopster/controls.py request note --context --text "The staging server is down until Friday."
python3 loopster/controls.py request defer --step S015 --reason "needs a decision"
python3 loopster/controls.py request queue-program --slug docs-sweep --text-file steps.md
python3 loopster/controls.py request save-defaults
python3 loopster/controls.py request-cancel --id <request id>
```

```powershell
python loopster\controls.py request note --step S014 --text "Use the new schema from S012."
python loopster\controls.py request note --context --text "The staging server is down until Friday."
python loopster\controls.py request defer --step S015 --reason "needs a decision"
python loopster\controls.py request queue-program --slug docs-sweep --text-file steps.md
python loopster\controls.py request save-defaults
python loopster\controls.py request-cancel --id <request id>
```

No request rewords, ticks or deletes a step. `request undo-step` is described in [Undo](undo.md).

## Set the machine policy

```bash
python3 loopster/controls.py policy show
python3 loopster/controls.py policy set max_active_workers 2
python3 loopster/controls.py policy set priority <project id> <project id>
python3 loopster/controls.py policy set plan_guard.weekly 90
python3 loopster/controls.py policy unset plan_guard.weekly
```

```powershell
python loopster\controls.py policy show
python loopster\controls.py policy set max_active_workers 2
python loopster\controls.py policy set priority <project id> <project id>
python loopster\controls.py policy set plan_guard.weekly 90
python loopster\controls.py policy unset plan_guard.weekly
```

The policy file is shared: any project's `controls.py` (or ⚙ Settings › Machine on the web page) changes it for every project on the machine.

## In the web dashboard

The page splits the controls in two places. The **🎛 Controls** drawer in the left panel holds the actions on the chosen project now ([The Controls drawer](web-dashboard.md#the-controls-drawer)). The **⚙ Settings** window holds the settings forms, presets and the machine policy ([Settings](web-dashboard.md#settings)). Changing anything needs the write token, or a [scoped token](tokens.md) that allows it. The reference below maps to them like this:

| Reference section | Where on the page |
|---|---|
| [Settings](#settings) | ⚙ Settings › **This project**: **Time settings**, **Models settings**, **Budget settings**, **Retries settings**, **Worker settings**, **Runner settings**; › **Tiers and vendors**: **Vendors settings**; › **Notifications**: **Notifications settings**; › **Warnings**: **Warnings settings**. The **Web** column names the form. Every key is also in **All settings** (This project) |
| [Presets](#presets) | ⚙ Settings › This project › **Presets** |
| [Machine policy](#machine-policy) | ⚙ Settings › **Machine** |
| [Runner actions](#runner-actions) | 🎛 Controls: **Runner** and the drawer head (Stop after step, Resume, Pause…) |
| [Requests](#requests) | 🎛 Controls: **Tasks and queue**, **Requests**, **Overrides**; ⚙ Settings › This project › **History** (Undo, Reset, Save as defaults) |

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

101 settings in 10 groups. **Applies** says when a change takes effect. **Web** names the form of the web page's ⚙ Settings window that edits the key; every key is also in its **All settings** table. A name in brackets after a key is the name the dashboard and the terminal show for it.

### Time

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `SOFT_LIMIT` | How long a step may run before the runner writes in its log that the step is running long. | duration | 1m–24h | `15m` | ≤3.0 | attempt start | Time settings |
| `ITERATION_TIMEOUT` | The safety cap of one attempt: a worker still running after this long is killed. Caution: A killed attempt loses its unsaved work in progress and the tokens it used. | duration | 5m–24h | `60m` | ≤3.0 | attempt start | Time settings |
| `LOOPSTER_FULL_TEST_TIMEOUT` (Full test time limit) | The safety cap of an attempt that runs every test suite in full; empty uses ITERATION_TIMEOUT. Caution: A hung full-test session is only stopped at this limit. | duration | 5m–24h | empty | 4.12.1 | attempt start | Time settings |
| `LOOPSTER_RELATIVE_CAP` | Kills an attempt that runs this many times longer than its step's expected time (`est:`); 0 turns it off. Caution: A killed attempt loses its unsaved work in progress. | ratio | 0, 1.0–20.0 | `0` | 3.7 | attempt start | Time settings |
| `LOOPSTER_RELATIVE_CAP_FLOOR` | The shortest run time the relative cap (LOOPSTER_RELATIVE_CAP) ever allows an attempt. | duration | 1m–24h | `20m` | 3.7 | attempt start | Time settings |
| `PAUSE_SECONDS` | Seconds the runner rests between the end of one attempt and the start of the next. | int | 0–3600 | `2` | ≤3.0 | next attempt | Time settings |
| `LOOPSTER_RUN_WINDOWS` | The times of the week when new steps may start; empty means at any time. | windows | — | empty | 3.7 | next attempt; while waiting | Time settings |
| `LOOPSTER_RUN_TZ` | The time zone the run windows (LOOPSTER_RUN_WINDOWS) are read in; empty means the runner's local time. | tz | — | empty | 3.7 | next attempt; while waiting | Time settings |

### Runner

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `MAX_ITERATIONS` | Stops the runner after this many attempts (exit code 3); 0 means no cap. | int | 0–100000 | `0` | ≤3.0 | next attempt | Runner |
| `LOOPSTER_ACTIVITY_MAX_MB` | The most stream data kept for one attempt (megabytes before compression) for the step work view. | int | 1–500 | `20` | 4.5 | next attempt | Runner settings |
| `LOOPSTER_ACTIVITY_KEEP_DAYS` | How many days the kept work stream of each attempt stays for the step work view and the Live screen; 0 keeps every stream. Caution: A removed stream cannot be replayed again; its summary and the step's commits stay. With 0 the streams grow without limit (each one capped by LOOPSTER_ACTIVITY_MAX_MB). | int | 0–3650 | `30` | 4.5 | next attempt | Runner settings |
| `LOOPSTER_LIVE_VIEW` (Live screen) | Whether the web page offers the Live screen: the running step's session as it happens, and a screen button on every step that shows its whole session. Caution: The screen needs a token that holds the Live screen permission; secrets in the stream are masked. | enum | `off`, `on` | `off` | 4.5 | next attempt | Runner settings |
| `LOOPSTER_PROVIDER_BADGES` (Provider badges) | A badge naming the AI provider that did each step, on the step tree, Finished steps, Timeline, Live screen, Work tab and the CLI step lines. Caution: The provider totals (Providers panel, "Done by provider") show either way. | enum | `auto`, `always`, `never` | `auto` | 4.10 | next attempt | Runner settings |
| `LOOPSTER_LIVE_PARTIAL` | Whether workers send their text word by word (partial messages), so the Live screen shows it as it is written. Caution: Other agents ignore it. | enum | `off`, `on` | `off` | 4.5 | attempt start | Runner settings |
| `LOOPSTER_QUESTIONS` | When Claude asks you the planning questions of a new program: all before it starts, or the questions of each stage when Loopster reaches that stage. | enum | `upfront`, `gates` | `upfront` | 4.7 | next program | Runner settings |
| `LOOPSTER_GATE_STRATEGY` | What Loopster does while a stage's questions are open: wait and then take the recommended answers, wait as long as it takes, or keep running the steps that do not depend on the answers. Caution: With continue, the steps that need the answers wait; when nothing else is left Loopster takes the recommended answers after LOOPSTER_GATE_TIMEOUT. | enum | `wait-then-default`, `wait`, `continue` | `wait-then-default` | 4.7 | next attempt | Runner settings |
| `LOOPSTER_GATE_TIMEOUT` | How long Loopster waits for your answers before it takes the recommended ones (only with wait-then-default). Caution: The recommended answer is used for real work; you can still change it before the affected steps start. | duration | 1m–720h | `12h` | 4.7 | next attempt | Runner settings |

### Models

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `LOOPSTER_LADDER` | The list of model and effort pairs (rungs) this project's Loopster may use, cheapest first; retries climb it. Caution: Higher rungs use more tokens and cost more. | ladder | — | `haiku-low sonnet-medium sonnet-high sonnet-xhigh opus-medium opus-high opus-xhigh fable-high` | ≤3.0 | next attempt | Models settings |
| `LOOPSTER_DEFAULT_RUNG` | The rung a step runs on when its line has no `{rung:…}` tag. | rung | a ladder rung | `opus-medium` | ≤3.0 | next attempt | Models settings |
| `LOOPSTER_FLOOR_RUNG` | No step runs below this rung, whatever its tag says; empty means no floor. Caution: Raises the cost of steps tagged lower. | rung | a ladder rung, or empty | empty | ≤3.0 | next attempt | Models settings |
| `LOOPSTER_CEILING_RUNG` | No step runs above this rung, retries included; empty means no ceiling. Caution: A hard step capped too low may fail and end up stuck. | rung | a ladder rung, or empty | empty | 3.7 | next attempt | Models settings |
| `LOOPSTER_ALLOWED_RUNGS` | Only these rungs are used; a step tagged with another rung runs on the next allowed rung up, else down. | rungs | ladder rungs, or empty | empty | 3.7 | next attempt | Models settings |
| `LOOPSTER_ESCALATE` | Whether an attempt that ends without finishing its step is retried one rung higher (1) or on the planned rung (0). | bool | `0`, `1` | `1` | ≤3.0 | next attempt | Models settings |
| `LOOPSTER_ESCALATE_BY` | How many rungs one retry climbs when escalation is on. Caution: Climbing faster costs more tokens per retry. | int | 1–2 | `1` | 3.7 | next attempt | Models settings |
| `LOOPSTER_FABLE_FALLBACK` | The rung used while Fable is at its usage limit; the work goes on there at once. | rung | a ladder rung | `opus-xhigh` | ≤3.0 | next attempt | Models settings |
| `LOOPSTER_MODEL_SELECTION` | Whether the runner passes a model and effort to Claude Code (1) or leaves Claude Code's own defaults (0). | bool | `0`, `1` | `1` | ≤3.0 | next attempt | Models settings |
| `LOOPSTER_RUNG_TRIAL` | Tests whether steps do as well one rung below their tag: `alternate` shifts every second eligible step, `all` every eligible one. Caution: Some shifted steps need a second attempt, which costs time. | enum | `off`, `alternate`, `all` | `off` | 3.1 | next attempt | Models settings |
| `LOOPSTER_RUNG_TRIAL_FLOOR` | The rung trial never moves a step below this rung. | rung | a ladder rung | `sonnet-medium` | 3.1 | next attempt | Models settings |
| `LOOPSTER_RUNG_TRIAL_PIN_RE` | A pattern: steps whose text matches it are never moved by the rung trial (case-insensitive). | ere | — | `(^\|[^a-z])(recon\|plan\|design\|expand\|review\|audit\|verif\|record\|release\|migrat\|secur\|secret\|credential\|auth\|permission\|crypt\|diagnos)` | 3.1 | next attempt | Models settings |
| `LOOPSTER_DOWNGRADE_AT` | When the plan's weekly usage reaches this percent, steps run one rung lower (not below the floor); 0 turns it off. | percent | 0–100 | `0` | 3.7 | next attempt | Models settings |

### Retries

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `STALL_LIMIT` | How many failed attempts a step may have before it counts as stuck. Caution: Every extra attempt uses tokens. | int | 1–20 | `3` | ≤3.0 | next attempt | Retries settings |
| `LOOPSTER_DIAGNOSE` | Whether a stuck step first gets a diagnose-and-fix step `<id>dx` (1) or is deferred at once (0). | bool | `0`, `1` | `1` | 3.7 | next attempt | Retries settings |

### Budget

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `LOOPSTER_TURN_BUDGET` | After this many turns a worker is told to hand off; the step goes on in a fresh session on the same rung. 0 turns it off. | int | 0, 10–1000 | `50` | 3.1 | next attempt | Budget settings |
| `LOOPSTER_MAX_CONTINUES` | How many turn-budget hand-offs one step may have before a further one counts as a failed attempt. | int | 0–50 | `4` | 3.1 | next attempt | Budget settings |
| `LOOPSTER_STEP_TOKEN_CAP` | Kills an attempt that has used more than this many times its step's expected tokens (`tok:`); 0 turns it off. Caution: A killed attempt loses its unsaved work in progress. | ratio | 0, 1.0–50.0 | `0` | 3.7 | attempt start | Budget settings |
| `LOOPSTER_PROGRAM_TOKEN_BUDGET` | The most tokens the whole program may use; above it no new step starts. 0 turns it off. | count | 0–10G | `0` | 3.7 | next attempt; while waiting | Budget settings |
| `LOOPSTER_PROGRAM_COST_BUDGET` | The most the whole program may cost, in US dollars as the status table prices it; 0 turns it off. | money | 0–1000000 | `0` | 3.7 | next attempt; while waiting | Budget settings |
| `LOOPSTER_DAY_TOKEN_CAP` | The most tokens per calendar day; above it no new step starts until the next day. 0 turns it off. | count | 0–10G | `0` | 3.7 | next attempt; while waiting | Budget settings |
| `LOOPSTER_DAY_COST_CAP` | The most cost per calendar day in US dollars; above it no new step starts until the next day. 0 turns it off. | money | 0–1000000 | `0` | 3.7 | next attempt; while waiting | Budget settings |
| `LOOPSTER_GUARD_WEEKLY` | No new step starts while the plan's weekly usage is at or above this percent; 0 turns it off. | percent | 0–100 | `0` | 3.7 | next attempt; while waiting | Budget settings |
| `LOOPSTER_GUARD_5H` | No new step starts while the plan's 5-hour window is at or above this percent; 0 turns it off. | percent | 0–100 | `0` | 3.7 | next attempt; while waiting | Budget settings |
| `LOOPSTER_GUARD_MAX_AGE` | Plan-usage readings older than this are ignored by the guards and the downgrade. | duration | 1m–24h | `30m` | 3.7 | next attempt; while waiting | Budget settings |
| `LIMIT_FALLBACK_WAIT` | How long the runner waits after a usage-limit message that names no reset time. | duration | 1m–12h | `30m` | ≤3.0 | next attempt | Budget settings |
| `LIMIT_MAX_WAITS` | Stops the runner (exit code 6) after this many usage-limit waits in a row; 0 means no cap. | int | 0–1000 | `0` | ≤3.0 | next attempt | Budget settings |
| `FABLE_FALLBACK_WAIT` | How long Fable is skipped after it hit its limit, when no reset time is known. | duration | 0–48h | `5h` | ≤3.0 | next attempt | Budget settings |
| `ENV_BACKOFF_MAX` | The longest single wait between two retries of an environment fault (the waits double from 1 minute). | duration | 1m–24h | `30m` | ≤3.0 | next attempt | Budget settings |
| `LOOPSTER_MIN_FREE_MB` | Less free disk space than this, in megabytes, counts as an environment fault; 0 turns the check off. | int | 0–1048576 | `2048` | ≤3.0 | next attempt | Budget settings |

### Worker

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `LOOPSTER_WORKER_LEAN` | Starts workers with less context: the next five settings choose what a lean worker keeps. Caution: A lean worker cannot use what it does not load. | bool | `0`, `1` | `0` | 3.1 | next attempt | Worker settings |
| `LOOPSTER_WORKER_MCP` | The MCP servers a lean worker keeps; empty means none. | names | — | empty | 3.1 | next attempt | Worker settings |
| `LOOPSTER_WORKER_CLAUDEAI` | Whether a lean worker gets your claude.ai connectors and account skills (1) or not (0). | bool | `0`, `1` | `1` | 3.1 | next attempt | Worker settings |
| `LOOPSTER_WORKER_MEMORY` | Whether a lean worker loads the auto-memory index (1) or not (0). | bool | `0`, `1` | `1` | 3.1 | next attempt | Worker settings |
| `LOOPSTER_WORKER_HOOKS` | Whether a lean worker runs your user and project hooks (1) or not (0); the kit's own turn-budget hook always runs. Caution: Hooks that guard against unsafe commands are switched off too. | bool | `0`, `1` | `1` | 3.1 | next attempt | Worker settings |
| `LOOPSTER_WORKER_PLUGINS_DROP` | Plugins (the name before `@`) that lean workers start without. | names | — | empty | 3.1 | next attempt | Worker settings |
| `LOOPSTER_BRIEF` | Whether workers read the program's brief (1) instead of the full rules and context files (0). Caution: With 0 every step reads more, which costs more tokens. | bool | `0`, `1` | `1` | 4.2 | next attempt | Worker settings |
| `LOOPSTER_KNOWLEDGE` | Whether the project's knowledge files under loopster/knowledge/ are used and kept current (1) or left alone (0). | bool | `0`, `1` | `1` | 4.2 | next attempt | Worker settings |
| `LOOPSTER_ADOPT` (Set up older projects) | Build missing knowledge files and briefs for older projects and for programs written without them. Caution: `off` leaves an older project without knowledge files and briefs; turning it on never changes the active program. | enum | `on`, `off` | `on` | 4.10 | next program | Worker settings |
| `LOOPSTER_ADOPT_BRIEF_MIN` (Steps before a brief) | The smallest program (counted in open steps) that gets a brief-writing step; 0 = every program. Caution: Below about 10 steps a brief costs about as much as it saves. | int | 0–1000 | `10` | 4.10 | next program | Worker settings |
| `LOOPSTER_ADOPT_TIER` (Brief writer tier) | The tier (or rung) the brief-writing step runs on. Caution: Below t5 a brief is often incomplete, `brief check` fails, and the step retries one rung up. max and ultra are refused. | rung | a ladder rung | `t5` | 4.10 | next program | Worker settings |
| `LOOPSTER_TESTS` | Which tests workers run in each step: every suite, the fast suites plus the slow ones the step's changes touch, only the tests for what the step changed, only the fast suites, or none. Caution: fast and off let defects through until a review or release step runs the tests; the status table and Settings show them in amber. | enum | `full`, `smart`, `changed`, `fast`, `off` | `smart` | 4.7 | next attempt | Worker settings |
| `LOOPSTER_TESTS_AT_REVIEW` | Which tests review and release steps run (steps that may insert follow-up steps, and the steps of a release section). Caution: off means nothing in Loopster runs the full suites. | enum | `full`, `smart`, `changed`, `fast`, `off` | `full` | 4.7 | next attempt | Worker settings |
| `LOOPSTER_TESTS_FINAL` | Whether new programs get a "Full test" step that runs every test suite in full before their docs or release steps (at the end when they have none): never, in every program, or only in a program handed to Loopster while no other program waits in the queue (the last of a build). Caution: Adds one step per program (build: per build), which costs time and tokens; failures it finds become fix steps after it. | enum | `off`, `program`, `build` | `off` | 4.7 | next program | Worker settings |
| `LOOPSTER_TESTS_FINAL_RUNG` | The model and effort of the "Full test" step. | rung | a ladder rung | `opus-high` | 4.7 | next program | Worker settings |
| `LOOPSTER_PITFALLS` | Whether Loopster learns pitfalls: a command that failed the same way in 3 attempts, paired with what worked instead, is written into loopster/knowledge/facts.md so later workers read it first. Caution: Rule-based, no model call. A contradiction (the failing command works later) removes a pitfall on its own. | enum | `on`, `off` | `on` | 4.7 | next attempt | Worker settings |
| `LOOPSTER_PITFALLS_PROPOSE` | Whether review steps are asked to propose pitfalls the rules did not pair with a fix (at most 3 per review, through `loopster pitfalls propose`). Caution: Costs tokens at each review step. | bool | `0`, `1` | `0` | 4.7 | next attempt | Worker settings |
| `LOOPSTER_GUARD` | Whether each worker gets the in-session repeat guard: a hook that notices when the worker repeats the same failing command, edits a file back and forth, or fails call after call, and tells it once to stop and try another way. Caution: Rule-based, no model call; it stores only counts and short signatures, never commands or output. | bool | `0`, `1` | `1` | 4.7 | next attempt | Worker settings |
| `LOOPSTER_GUARD_REPEATS` | How many times the same thing must happen before the repeat guard speaks: the same command failing the same way, or the same file edited back and forth (twice this many failed calls in a row also count). | int | 2–20 | `3` | 4.7 | next attempt | Worker settings |
| `LOOPSTER_GUARD_NUDGES` | How many redirect notes the repeat guard gives in one attempt before it counts the attempt as repeating. | int | 0–5 | `1` | 4.7 | next attempt | Worker settings |
| `LOOPSTER_GUARD_STOP` | Whether a looping attempt ends early: the worker is told to hand off, and the session ends 8 tool calls later, so the runner retries the step one rung stronger instead of waiting for the safety cap. Caution: An ended attempt counts as unfinished, like any other. | enum | `off`, `on` | `off` | 4.7 | next attempt | Worker settings |

### Safety

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `LOOPSTER_SANDBOX` | How tightly workers are confined: `off` none, `repo` writes only in the repository, `strict` reads limited too, `process` the whole worker, `container` a Docker or Podman container. Caution: Stricter modes can block tools a step needs (network, caches outside the repository); add them with LOOPSTER_SANDBOX_NET, _READ and _WRITE. | enum | `off`, `repo`, `strict`, `process`, `container` | `off` | 4.0 | attempt start | Worker settings |
| `LOOPSTER_SANDBOX_NET` | The hosts shell commands in the sandbox may reach; `*` means any host, empty means none. Caution: `*` lets commands send data anywhere. | domains | — | empty | 4.0 | attempt start | Worker settings |
| `LOOPSTER_SANDBOX_READ` | Extra folders a worker may read in the `strict` mode. | paths | — | empty | 4.0 | attempt start | Worker settings |
| `LOOPSTER_SANDBOX_WRITE` | Extra folders a sandboxed worker may write to, besides the repository. Caution: A writable folder can be changed or emptied by a step. | paths | — | empty | 4.0 | attempt start | Worker settings |
| `LOOPSTER_SANDBOX_DENY` | Extra folders a sandboxed worker may never read, added to the built-in list of private folders. | paths | — | empty | 4.0 | attempt start | Worker settings |
| `LOOPSTER_SANDBOX_IMAGE` | The container image workers run in when LOOPSTER_SANDBOX is `container`. | image | — | `loopster-worker:4` | 4.0 | attempt start | Worker settings |
| `LOOPSTER_SANDBOX_ENGINE` | The container program of the `container` mode: `auto` picks Docker or Podman, whichever is found. | enum | `auto`, `docker`, `podman` | `auto` | 4.0 | attempt start | Worker settings |
| `LOOPSTER_SANDBOX_FIREWALL` | Whether the container blocks every network address except LOOPSTER_SANDBOX_NET and the Claude API (1). Caution: Steps that download from unlisted hosts fail. | bool | `0`, `1` | `0` | 4.0 | attempt start | Worker settings |
| `LOOPSTER_VERIFY` | Whether the runner checks a finished step itself: `commands` reruns its Verify commands, `full` also asks a verifier session; `off` trusts the worker. Caution: `full` starts an extra session per step, which costs tokens. | enum | `off`, `commands`, `full` | `off` | 4.0 | next attempt | All settings (read only) |
| `LOOPSTER_VERIFY_RUNG` | The model and effort of the verifier session in the `full` mode. | rung | a ladder rung | `sonnet-medium` | 4.0 | next attempt | All settings (read only) |
| `LOOPSTER_VERIFY_TIMEOUT` | The time limit of each checked command and of the verifier session. | duration | 1m–4h | `20m` | 4.0 | next attempt | All settings (read only) |
| `LOOPSTER_VERIFY_SKIP_RE` | A pattern: steps whose text matches it are not verified; empty means every step is. | ere | — | empty | 4.0 | next attempt | All settings (read only) |
| `LOOPSTER_PLAN_REVIEW` | Whether new programs start with a plan review step `S000r` that checks and fixes the plan first. Caution: Adds one step per program, which costs time and tokens. | enum | `off`, `on` | `off` | 4.0 | next program | All settings (read only) |
| `LOOPSTER_PLAN_REVIEW_RUNG` | The model and effort of the plan review step. | rung | a ladder rung | `opus-high` | 4.0 | next program | All settings (read only) |

### Throughput

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `LOOPSTER_RUNG_TRIAL_VENDORS` | Lets the rung trial compare vendors: an eligible step runs every second time on the next candidate of another vendor in its tier (loopster/tiers.conf) instead of one rung down. Caution: A trial attempt on another vendor that fails retries on the tier's first candidate, which costs time. | bool | `0`, `1` | `0` | 4.8 | next attempt | Vendors settings |
| `LOOPSTER_VENDOR_POLICY` | Where a retry goes when the tier map (loopster/tiers.conf) lists more than one vendor: `same-vendor-first` climbs the same vendor's ladder, then the next tier's first allowed candidate; `switch-first` first tries another vendor in the same tier that the step has not failed on; `pinned` never leaves the first vendor and waits out its usage limit. Caution: Switching vendors mid-step can change how a step is done; pinned steps wait out usage limits. | enum | `same-vendor-first`, `switch-first`, `pinned` | `same-vendor-first` | 4.8 | next attempt | Vendors settings |
| `LOOPSTER_PARALLEL` (Steps at once) | How many steps may run at the same time. Automatic looks at the free memory, processors and disk before each step and starts as many as fit. A number is the most at once; the computer is still checked. 1 runs one step after the other. Caution: More steps at once use the plan allowance faster. | auto_int | `auto`, 1–64 | `auto` | 4.1 | next attempt | All settings (read only) |
| `LOOPSTER_WORKTREE_KEEP` | Whether a parallel step's working copy and branch are kept after it is merged (1). Caution: Kept copies take disk space until you remove them. | bool | `0`, `1` | `0` | 4.1 | next attempt | All settings (read only) |
| `LOOPSTER_LIMIT_FALLBACK` | Another agent's rung that runs cheap, checkable steps while Claude waits out a usage limit; empty means wait. Caution: The other agent's usage may cost money. | agentrung | — | empty | 4.1 | next attempt | Vendors settings |
| `LOOPSTER_LIMIT_FALLBACK_MAX_RUNG` | The highest planned rung a step may have to run on the limit fallback agent. | rung | a ladder rung | `sonnet-high` | 4.1 | next attempt | Vendors settings |
| `LOOPSTER_AGENT_PRICES` | Prices for agents that report no cost: `<agent>:<model>=<in>/<out>[/<cached>]` in $ per million tokens. | prices | — | empty | 4.1 | next attempt | All settings (read only) |
| `LOOPSTER_ACCOUNTS` | Which account each agent uses: `<agent>=<label>` items from `loopster accounts list`; an agent not named uses its default account (the environment the runner started with). Caution: Only names are stored: the folder and the key variable live in accounts.conf, the key in your environment. | accounts | — | empty | 4.8 | attempt start | All settings (read only) |
| `LOOPSTER_BLOCK_AFTER` | How long Loopster waits on one step with a problem only it has before it sets the step aside and runs steps that do not depend on it; 0 means wait. | duration | 0, 5s–24h | `5m` | 4.2 | next attempt | All settings (read only) |

### Notifications

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `LOOPSTER_NOTIFY` | Whether this project's events are sent to your notification channels. Caution: Messages leave this computer; LOOPSTER_NOTIFY_DETAIL=full also sends step titles. | enum | `off`, `on` | `off` | 4.1 | next attempt | Notifications settings |
| `LOOPSTER_NOTIFY_CHANNELS` | Which notification channels to use; empty means every channel set up on this machine. | names | — | empty | 4.1 | next attempt | Notifications settings |
| `LOOPSTER_NOTIFY_EVENTS` | Which events send a message. | names | — | `program_done all_done stuck deferred owner_queue env_fault runner_stopped blocked waiting_blocked gate_open gate_default owner_action signin_expiring looping stopped_unexpectedly` | 4.1 | next attempt | Notifications settings |
| `LOOPSTER_NOTIFY_DETAIL` | How much a message says: `ids` only ids and counts, `full` also the step title and the reason. Caution: `full` sends project text to the channel's service. | enum | `ids`, `full` | `ids` | 4.1 | next attempt | Notifications settings |
| `LOOPSTER_NOTIFY_RATE` | The most messages per hour per channel; events above it are sent later as one summary. | int | 1–60 | `6` | 4.1 | next attempt | Notifications settings |
| `LOOPSTER_NOTIFY_DIGEST` | The shortest gap between two summaries of held events. | duration | 1m–24h | `1h` | 4.1 | next attempt | Notifications settings |
| `LOOPSTER_NOTIFY_QUIET` | Quiet hours: events in this time are held and sent as one summary at its end; empty means none. | clockrange | — | empty | 4.1 | next attempt | Notifications settings |
| `LOOPSTER_NOTIFY_LABEL` | The name messages use for this project; empty means the repository folder name. | label | — | empty | 4.1 | next attempt | Notifications settings |

### Warnings

| Key | Meaning | Type | Range or choices | Default | Since | Applies | Web |
|---|---|---|---|---|---|---|---|
| `LOOPSTER_WARN_TIME_PCT` | How long a running step may take, in percent of its expected time (`est:`), before the Warnings list says it is running long. | int | 100–1000 | `150` | 4.5 | next attempt | Warnings settings |
| `LOOPSTER_WARN_TOKENS_PCT` | How many tokens a step may use, in percent of its expected tokens (`tok:`), before the Warnings list says it uses many tokens. | int | 100–1000 | `150` | 4.5 | next attempt | Warnings settings |

## Value types

Every value is stored as text. No value may hold a line break, `"`, `` ` ``, `$` or `\` (regular-expression keys may hold `\`).

| Type | Accepted |
|---|---|
| `accounts` | Space-separated `<agent>=<label>` items, labels from `loopster accounts list`; empty = each agent's default account. |
| `agentrung` | A rung of any agent, `[<agent>:]<model>[-<effort>]`, or empty. |
| `auto_int` | `auto` (Loopster decides) or a whole number. |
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
| `rung` | A rung of this project's `LOOPSTER_LADDER`, `<model>-<effort>` (`opus-high`). |
| `rungs` | Rungs of the ladder separated by spaces. |
| `tz` | `UTC` or a zone name such as `Europe/Berlin`. |
| `windows` | Entries `<days> <HH:MM>-<HH:MM>` separated by `;`. Days: `daily`, `mon` … `sun`, a range `mon-fri` or a list `sat,sun`. An end before the start runs across midnight; `24:00` is allowed; at most 14 entries. |

## Presets

A preset changes several settings in one step (one History entry, undone by one **Undo**). `unset` = the key goes back to its default.

| Preset | Settings | Intent |
|---|---|---|
| Balanced | every changed setting removed | Goes back to the kit defaults: clears every changed setting (like reset). |
| Economy | `LOOPSTER_CEILING_RUNG=opus-high`, `LOOPSTER_FABLE_FALLBACK=opus-high`, `LOOPSTER_DOWNGRADE_AT=60`, `LOOPSTER_STEP_TOKEN_CAP=3`, `LOOPSTER_ESCALATE_BY=1` | Uses fewer tokens: strong rungs only where a step's tag asks for them, a token cap per step and a downgrade at 60 % weekly usage. Caution: Hard steps may need more attempts. |
| Quality | `LOOPSTER_FLOOR_RUNG=opus-medium`, `LOOPSTER_CEILING_RUNG` unset, `LOOPSTER_DOWNGRADE_AT=0`, `LOOPSTER_ESCALATE_BY=2`, `LOOPSTER_RUNG_TRIAL=off` | Uses no cheap rungs and climbs two rungs per retry. Caution: Uses more tokens. |
| Night only | `LOOPSTER_RUN_WINDOWS=daily 22:00-07:00`, `LOOPSTER_RUN_TZ` unset | Starts steps only between 22:00 and 07:00, the runner's local time. |
| Protect interactive | `LOOPSTER_GUARD_WEEKLY=85`, `LOOPSTER_GUARD_5H=80`, `LOOPSTER_DOWNGRADE_AT=70`, `LOOPSTER_CEILING_RUNG=opus-high` | Leaves plan room for your own Claude sessions: guards at 85 % weekly and 80 % of the 5-hour window, a downgrade at 70 %, no rung above opus-high. |

## Machine policy

Limits shared by every project on this machine, in `<kit home>/policy.json` (`LOOPSTER_POLICY` points elsewhere). Only projects on kit 3.7 or later obey them.

| Key | Type | Range | Default | Meaning |
|---|---|---|---|---|
| `max_active_workers` | int | 0–32 | `0` (no limit) | Workers that may run at once on this machine, over every project. A project over the limit waits for a free slot. |
| `priority` | list of project ids | at most 64, no duplicates | empty | Which projects get a free slot first (project id = `<folder name>-<hash>`, as the web page shows it); unlisted projects come last. |
| `plan_guard.weekly` | percent | 0–100 | `0` (off) | Like `LOOPSTER_GUARD_WEEKLY` for every project; the stricter of the two wins. |
| `plan_guard.five_hour` | percent | 0–100 | `0` (off) | Like `LOOPSTER_GUARD_5H` for every project; the stricter of the two wins. |
| `warn_usage_pct` | percent | 50–99 | `90` | Plan usage (% of a session or weekly window) at which the logo turns amber, the Usage rows turn amber and the Warnings list warns that the plan is near its limit. One value for the machine (plan usage belongs to the account). Shown only; Loopster waits at 100 %. |
| `warn_load_per_cpu` (Busy load level) | number | 0.5–10, one decimal | `1.5` | Warn when the load per processor passes this level. The warning shows on the web page, in the doctor and in the status lines; nothing is stopped. |
| `warn_cpu_pressure_pct` (CPU pressure level) | int | 5–95 | `40` | Warn when the CPU pressure passes this level. The warning shows on the web page, in the doctor and in the status lines; nothing is stopped. |
| `warn_cpu_busy_pct` (Processor busy level) | int | 50–100 | `90` | Warn when the share of time the processors are busy passes this level. The warning shows on the web page, in the doctor and in the status lines; nothing is stopped. |
| `warn_free_memory_pct` (Low memory level) | int | 1–50 | `10` | Warn when the share of free memory drops below this level. The warning shows on the web page, in the doctor and in the status lines; nothing is stopped. |
| `warn_free_disk_gb` (Low disk level) | int | 1–1000 | `5` | Warn when the free disk space drops below this level. The warning shows on the web page, in the doctor and in the status lines; nothing is stopped. |
| `keep_free_memory_gb` (Memory to keep free) | number | 1–512, one decimal | not set (20 % of the memory, at least 1 and at most 8 GB) | How much memory (GB) always stays free. Loopster starts another step or heavy job only when this much is still left. |
| `start_max_load_per_cpu` (Load that stops new starts) | number | 0.5–10, one decimal | `1.25` | How busy the processors may be (load per processor) before Loopster stops starting more steps and heavy jobs. Running work goes on. |

## Runner actions

Carried out at once (a state file the runner reads); nothing is committed.

| Action | Usage | What it does |
|---|---|---|
| `resume` | `resume` | before loopster/start.sh: refused during a kit upgrade; drops stop-after-program |
| `stop-after-program` | `stop-after-program [--program PROGRAM] [--cancel] [--stay]` | stop the runner once this program is archived |
| `pause` | `pause [--until UNTIL] [--hours HOURS] [--indefinite] [--reason REASON]` | hold the runner (no new step starts) until a time, for N hours or until released |
| `release` | `release` | end a pause |
| `kill` | `kill --mode {retry,escalate,defer,stop} --step STEP` | kill the running step now |
| `upgrade` | `upgrade [--at {step,program}] [--cancel]` | install the newer machine kit at the next step or program boundary |

## Requests

Queued under `loopster/.state/requests/` and applied by one writer between steps (`apply`). Task requests edit `loopster/TASKS.md` and commit; queue requests change `loopster/queue/` (not committed).

| Request | Usage | What it does |
|---|---|---|
| `note` | `request note --step <id> \| --context, --text <text>` | Add `  - Note from owner (<date>): <text>` under a pending step, or at the end of `## Context loading` (every remaining step reads it). |
| `append-step` | `request append-step --text <step line>` | Append a step after the last one; it gets the next free id and is checked like `new_program` checks a step. |
| `defer` | `request defer --step <id> [--reason <text>]` | Mark a pending step `- [~]` (skipped) and add a line to the owner queue. |
| `undefer` | `request undefer --step <id>` | Make a deferred step pending again, with fresh attempt counts. |
| `undo-step` | `request undo-step --step <id> [--reason <text>] [--force]` | Revert a done step's commits and reopen it. See [Undo](undo.md). |
| `gate-answer` | `request gate-answer --step <id>, --answer Q1=<n\|text> (repeat), [--other Q1], [--amend]` | Answer the questions of a stage gate (also `gate answer <id> Q1=<n> …`). Each answer becomes a note under the steps the question affects. With no runner active an open gate whose questions all have answers is written at once (committed); otherwise the runner writes it. Answers for a gate Loopster has not reached yet are kept until it does. |
| `queue-reorder` | `request queue-reorder --order <entry> …` | Put the queued programs in a new order (every entry once). |
| `queue-hold` | `request queue-hold --entry <name>` | Hold a queued program: the runner skips it until it is released. |
| `queue-release` | `request queue-release --entry <name>` | Release a held program. |
| `queue-remove` | `request queue-remove --entry <name>` | Remove a queued program (kept under `loopster/queue/removed/`). |
| `queue-restore` | `request queue-restore --entry <name>` | Restore a removed program. |
| `queue-program` | `request queue-program --slug <slug>, --text-file <steps file>` | Check a steps file with `new_program` and queue it (or install it at once when Loopster has nothing to do). |
| `queue-edit` | `request queue-edit --entry <name>, --sha256 <hash>, --text-file <steps file>` | Replace a queued program that has not started with new steps (the program editor). Refused when the file changed since the editor opened it, or when Loopster has started it. |
| `save-defaults` | `request save-defaults [--keys <KEY> …]` | Write the changed settings into `loopster/models.conf` and commit; they leave the overlay. |
| `retry-now` | `request retry-now [--step <id>]` | Check a blocked step now instead of at its next check (without `--step`: every blocked step, or the step the runner waits on). The runner applies it, also during its waits. |
| `resolve` | `request resolve --step <id> [--reason <text>]` | Mark a blocked step's problem as fixed: it leaves the blocked list and runs again next. With no runner active, applied at once (a `PROGRESS` entry, committed). |
| `skip` | `request skip --step <id>, --reason <text>` | Set a pending step aside now, as if it had been blocked for `LOOPSTER_BLOCK_AFTER`: its work is parked and Loopster goes on with the steps that do not depend on it. Refused when skip-ahead is off (`LOOPSTER_BLOCK_AFTER=0`) or the step is running. |

## Every controls.py command

| Command | What it does |
|---|---|
| `resume` | before loopster/start.sh: refused during a kit upgrade; drops stop-after-program |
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
| `explain` | the help record of a setting key, runner action, request, preset or policy key |
| `undo` | revert the last overlay change not yet undone |
| `log` | the last audit lines of loopster/.state/controls.log |
| `preset` | list\|apply NAME\|save NAME\|delete NAME |
| `env` | KEY=VALUE lines for the runner (raw values, catalogue keys only) |
| `request` | queue an owner action on loopster/TASKS.md, then apply it unless a runner is active (it applies it between attempts) |
| `gate` | stage gates (questions asked when a stage starts): list \| show <id> \| answer <id> Q1=<n\|text> … |
| `draft` | program editor drafts in loopster/.state/drafts/: list \| get ID \| save FILE (JSON; no id = new) \| delete ID |
| `override` | rung or tests override for a pending step, phase or program: set\|list\|clear |
| `tiers` | the tier map loopster/tiers.conf: show \| set <tier> <candidate>… \| reset [<tier>] (validated, audited, next attempt) |
| `apply` | apply pending requests (needs the Loopster lock; busy = left for the runner) |
| `window-next` | 0 when now is inside a run window (or none is set), else the epoch of the next window start (effective LOOPSTER_RUN_WINDOWS / LOOPSTER_RUN_TZ) |
| `rung` | the model policy for one attempt: base=, planned=, rung=, top=, fallback=, up= and log= lines for runner.sh choose_rung |
| `whatif` | projected remaining time, tokens, cost and finish with proposed settings (JSON file: values, unset, preset, overrides); writes nothing |
| `undo-plan` | dry run of request undo-step: the commits and files it reverts, refusals and the warnings --force overrides |
| `request-cancel` | cancel a pending request |
| `policy` | machine policy (LOOPSTER_POLICY, default <kit home>/policy.json): show \| set KEY VALUE… \| set --object JSON \| unset KEY \| log \| runner |

<!-- gen_controls_ref:end -->
