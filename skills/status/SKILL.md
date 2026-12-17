---
name: status
description: Show Loopster's progress for this repository's Loopster, in two views, each once or after every step in THIS session only. Short view ("steps status", "steps watch"): steps finished, the running step, the remaining steps. Detailed view ("loopster status", "/loopster-status", "watch Loopster", "/loopster-status watch", "update me after every step"): the full status table (steps done and %, actual vs expected time, pace, tokens, % per model · effort, current step, remaining steps). Stop with "steps stop", "stop Loopster updates" or "/loopster-status stop". Also the browser dashboard of every Loopster project on this machine ("loopster web", "loopster web token", "loopster web --read-only", "loopster web stop", "loopster web status") and Loopster controls ("loopster controls": show or change a project's Loopster settings, pause, resume, kill, queue; the tests level of a step or topic: "run S012 with full tests", "changed tests for T3") and scoped web tokens ("create a token for …", "list tokens", "revoke token …"); and how a finished step went ("why was S003 late", "why did S005 retry", "how did S011 go"); and what a step did or is doing ("what did S027 do", "what is S028 doing"); and the open questions of a stage gate ("loopster questions": ask them and send the answers to Loopster). Not for Loopster worker sessions.
---

# Loopster status (opt-in)

Rule: Loopster progress shows only in the session where the user asks for it. Never arm a watch unasked, in another session, or for another platform.

Two views, both only on command:

| User says | Does |
|---|---|
| `steps status` (`/loopster-status steps`) | short view once: steps finished, the running step, the remaining steps |
| `steps watch` (`/loopster-status steps watch`) | short view after every finished step |
| `loopster status`, old `loop status` (`/loopster-status`, `/loopster-status once`) | detailed table once | <!-- names: old -->
| `watch Loopster`, old `watch Loopster` (`/loopster-status watch`) | detailed table after every finished step |
| `steps stop`, `stop Loopster updates` (old `stop loop updates`) (`/loopster-status stop`) | stop this session's watch, whichever view |
| `loopster dashboard` (old `loop dashboard`), `live monitor` (`/loopster-status dashboard`) | give the command for the live terminal dashboard (below); post one frame only if asked | <!-- names: old -->
| `loopster web`, old `loop web` (`/loopster-status web`) | start the web dashboard of every Loopster project on this machine; reply with the token URL and the SSH tunnel command (below) | <!-- names: old -->
| `loopster web --read-only` (old `loop web --read-only`) | start it with no write route and no token | <!-- names: old -->
| `loopster web token` (old `loop web token`) | print the token URL of the running server again | <!-- names: old -->
| `loopster web stop` / `loopster web status` (old `loop web …`) | stop it / say whether it runs | <!-- names: old -->
| "why was S003 late", "why did S005 retry", "how did S011 go" (`/loopster-status report S011`) | that step's "How it went" report (§ How a step went, below) |
| "what did S027 do", "what is S028 doing", "show me S028's work" (`/loopster-status step S028`) | that step's work, summarised (§ What a step did or is doing, below) |
| `loopster controls` (old `Loopster controls`), or a request to change how a project's Loopster runs (pause, model ceiling, budget, queue …) | show or change this repository's Loopster controls (below) |
| `create a token for …`, `list tokens`, `revoke token …` | scoped tokens for the web dashboard (§ Tokens, below) |
| `loopster questions`, old `loop questions` (`/loopster-status questions`), "answer Loopster's questions" | ask the open stage gate questions of this repository's Loopster and send the answers (§ Questions, below) | <!-- names: old -->

`--all-steps`: every remaining step in the short view, every done step in the detailed table; add it when the user asks for every step ("steps status all").

## Every OS (Linux, macOS, Windows)

Every `loopster/` holds both script sets (`.sh` and `.ps1`). Commands below are written in the Linux/macOS form; on Windows use the Windows form from this table.

- **Detect Windows** before the first command. Bash tool: `uname -s` prints `MINGW…`, `MSYS…` or `CYGWIN…` (Git Bash), or `echo "$OS"` prints `Windows_NT`. PowerShell tool: `$IsWindows` is `True`. Anything else is Linux/macOS.
- **Claude Code on Windows** runs shell commands through Git Bash when Git for Windows is installed (or `CLAUDE_CODE_GIT_BASH_PATH` names its `bash.exe`); without Git Bash it uses its PowerShell tool. The Windows forms work unchanged in both shells: `pwsh` and `py`, with forward slashes, which Windows accepts.
- `.ps1` scripts run as `pwsh -NoProfile -File <script> <args>` (add `-ExecutionPolicy Bypass` after `-NoProfile` if PowerShell refuses the script; this process only). Python is `py -3` (else `python`, or `LOOPSTER_PYTHON` from `<home>/.claude/loopster/config.env`; never `python3`, which may be the Microsoft Store stub). Python scripts take the same arguments on every OS.
- `<home>` = the absolute home folder (on Windows `%USERPROFILE%` with forward slashes, e.g. `C:/Users/<you>`); `CLAUDE_CONFIG_DIR`, when set, replaces `<home>/.claude`. Set `$LOOPSTER` to the absolute Loopster folder: bash `LOOPSTER=/abs/repo/loopster`, PowerShell `$LOOPSTER = 'C:/abs/repo/loopster'`; `"$LOOPSTER/…"` then expands in both.
- `whoami` works on every OS; `sudo -u <user>` is Linux/macOS only (on Windows the user runs it in their own terminal).

| Action | Linux / macOS | Windows (Git Bash or PowerShell) |
|---|---|---|
| Short view | `python3 "$LOOPSTER/status.py" --steps` or `$LOOPSTER/start.sh --steps` | `py -3 "$LOOPSTER/status.py" --steps` or `pwsh -NoProfile -File "$LOOPSTER/start.ps1" -Steps` |
| Detailed table | `python3 "$LOOPSTER/status.py"` (`--program <slug>`, `--all-steps`, `--json`) or `$LOOPSTER/start.sh --table` | `py -3 "$LOOPSTER/status.py"` (same options) or `pwsh -NoProfile -File "$LOOPSTER/start.ps1" -Table` |
| How a step went (kit 4.5) | `python3 "$LOOPSTER/status.py" --report <id>` (`--program <slug>`, `--json`) | `py -3 "$LOOPSTER/status.py" --report <id>` (same options) |
| What a step did (kit 4.9) | `python3 "$LOOPSTER/status.py" --step <id>` (`--program <slug>`, `--json`) | `py -3 "$LOOPSTER/status.py" --step <id>` (same options) |
| A step's live feed (kit 4.9) | `python3 "$LOOPSTER/status.py" --step <id> --follow` (Ctrl+C to leave; `--tail N\|all`, `--for SECS`, `--full`) | `py -3 "$LOOPSTER/status.py" --step <id> --follow` (same options) |
| Status (runner, stop flag, waits, deferred, owner queue) | `$LOOPSTER/start.sh --status` | `pwsh -NoProfile -File "$LOOPSTER/start.ps1" -Status` |
| Stop after the current step | `<repo>/loopster/start.sh --stop` | `pwsh -NoProfile -File <repo>/loopster/start.ps1 -Stop` |
| Resume | `<repo>/loopster/start.sh` | `pwsh -NoProfile -File <repo>/loopster/start.ps1` |
| Loopster controls | `<repo>/loopster/start.sh --controls` or `python3 <repo>/loopster/controls.py show` (any verb) | `pwsh -NoProfile -File <repo>/loopster/start.ps1 -Controls` or `py -3 <repo>/loopster/controls.py show` (same verbs) |
| Autostart | `<repo>/loopster/autostart.sh enable` (`disable`, `status`; crontab) | `pwsh -NoProfile -File <repo>/loopster/autostart.ps1 enable` (`disable`, `status`; Task Scheduler) |
| Upgrade a platform's kit (no runner active) | `~/.claude/loopster/install.sh <repo>` | `pwsh -NoProfile -File <home>/.claude/loopster/install.ps1 <repo>` |
| Install the kit machine-wide (kit source folder) | `./setup.sh` | `pwsh -NoProfile -File setup.ps1` |
| Live dashboard | `python3 /abs/repo/loopster/dashboard.py` (`--once`, `--pending`, `--tz`) | `py -3 C:/abs/repo/loopster/dashboard.py` (same options) |
| Live dashboard, kit older than 3.3 | `python3 <home>/.claude/loopster/dashboard.py --repo /abs/repo` | `py -3 <home>/.claude/loopster/dashboard.py --repo C:/abs/repo` |
| Web dashboard | `python3 <home>/.claude/loopster/web/server.py --start` (`--read-only`, `--token`, `--stop`, `--status`, `--port N`) | `py -3 <home>/.claude/loopster/web/server.py --start` (same options) |
| Plan-usage status line | `python3 ~/.claude/loopster/statusline.py` | `py -3 <home>/.claude/loopster/statusline.py` |
| Does `status.py` know `--steps`? | `grep -q -- '--steps' "$LOOPSTER/status.py"` | Git Bash: the same; PowerShell: `Select-String -Quiet -SimpleMatch -Pattern '--steps' "$LOOPSTER/status.py"` |
| Monitor command of a watch | `tail -n 0 -F "$LOOPSTER/loopster.log" \| grep --line-buffered -E '<pattern>'` | Git Bash: the same; PowerShell: `Get-Content -Path "$LOOPSTER/loopster.log" -Tail 0 -Wait \| Select-String -CaseSensitive -Pattern '<pattern>'` |

`<pattern>` is the regular expression given in "Steps watch" or "Watch"; it means the same in `grep -E` and `Select-String`.

## Find Loopster

- Repository = `git rev-parse --show-toplevel` of the current directory, or the project the user names. Loopster is `<repo>/loopster/`. Use absolute paths below (`$LOOPSTER`). A platform that kit 4.9 has not moved yet has `<repo>/loop/` with `run_loop.sh` and `loop.log` instead: use that folder and those names until it is upgraded (`~/.claude/loopster/install.sh <repo>` while its runner is idle). <!-- names: old -->
- `$LOOPSTER/runner.sh` (4.x: `run_loop.sh`) missing → say there is no Loopster in this repository. Stop. <!-- names: old -->
- `$LOOPSTER/status.py` missing → the kit is older than 2.0: show `$LOOPSTER/start.sh --status`, say the table needs the 2.0 kit (`~/.claude/loopster/install.sh <repo>` while no runner is active). Stop.

## Steps (short view)

1. Run `python3 "$LOOPSTER/status.py" --steps` (same as `$LOOPSTER/start.sh --steps`; an archived program: `--program <slug>`). It prints: steps finished of the program's total, the running step (id, name, model · effort, attempt, elapsed of expected time) or none, and the remaining steps after it (the first 10 with their model · effort and expected time; `--all-steps` lists every one), plus deferred steps and queued programs when there are any.
2. Post its output as it is. Add nothing else: no table, no `Next:` line (the remaining list starts with the next step).
3. If `$LOOPSTER/status.py` has no `--steps` (kit older than 3.2: `grep -q -- '--steps' "$LOOPSTER/status.py"` fails), build the same three lines from `python3 "$LOOPSTER/status.py" --json` (`steps_done`, `steps_total`, `current`, `next_steps`) and say the full list needs the 3.2 kit (`~/.claude/loopster/install.sh <repo>` while no runner is active).

## Steps watch

1. One watch per repository per session. A short-view watch is already on: say so. A detailed watch is on: stop it (TaskStop), then go on, and say the view changed.
2. Arm ONE Monitor (persistent) with:
   `tail -n 0 -F "$LOOPSTER/loopster.log" | grep --line-buffered -E 'step done:|stop flag|stop requested|=== (Loopster|loop) end'` <!-- names: old (4.x log words matched until 5.0) -->
3. Post the short view once now (as in "Steps"), then say in one line that steps watch is on.
4. On each event:
   - `step done:` → post the short view, nothing else.
   - `stop flag`, `stop requested`, `=== Loopster end` → check `$LOOPSTER/start.sh --status`. Runner stopped (stop flag, or no work left): post the short view, one line saying which of the two, `No further updates`, then TaskStop. Runner still active: post nothing.
5. Ends like a detailed watch (below): runner stopped with nothing queued, the user says stop, or the session ends.

## Live dashboard (kit 3.3)

A full-screen monitor the user runs in their own terminal, outside Claude. It redraws every second and only reads Loopster. It shows the program (#n of the build), its wall-clock and working time, expected time and completion; the step, its time counter and expected time; the build's working time, time to finish (expected, at pace, finish date with countdown), wall time since it began and completion by programs; runner state, stop flag, waits. Times are in the display zone (`LOOPSTER_TZ`; `--tz` overrides), muted colours (`NO_COLOR=1` for none), `q` or Ctrl-C quits.

1. Give the command with absolute paths, never `~` (the user's shell may be another user or machine, where `~` is a different home): `$LOOPSTER/dashboard.py` exists → `python3 /abs/repo/loopster/dashboard.py`; otherwise (kit older than 3.3) → `python3 <home>/.claude/loopster/dashboard.py --repo /abs/repo` (needs the 3.2 `status.py`). Say it runs on this machine as the user who owns the repository (`whoami`); for root add `sudo -u <user> `.
2. Never start it in a Claude tool call without `--once`: it holds the screen until quit. To show the user a frame in chat, run it with `--once` and post the output as a code block.
3. It is not a watch: no Monitor, no reports after steps.
4. Pending steps (kit 3.5): the running program's steps after the current one, in run order under their `##` phase headings, each with model, effort, expected time and expected tokens; totals on top. The dashboard shows as many as the terminal has room for; `p` switches to the full list (`j`/`k`, arrows, space/`b`, PgDn/PgUp scroll; `g` top; `p` back); `--once --pending` prints it. With a `status.py` older than 3.5 it reads the tags from `loopster/TASKS.md` and the repository's `metrics.py` estimate.
5. Tokens panel: spent (total, this week), plan limits left (week, 5-hour), expected tokens, efficiency (spent ÷ expected), burn rate, mix. Plan limits come from `~/.claude/loopster/plan-usage.json`, written by the kit's status line (`python3 ~/.claude/loopster/statusline.py` as `statusLine` in `~/.claude/settings.json`, `refreshInterval` 60; the user adds it, Claude does not edit settings). They are percentages and reset times only (no plan publishes token caps) and refresh only while an interactive session is open. Without the status line those two rows say "not available".

## Web dashboard (kit 3.6; controls since 3.7; Controls drawer since 3.9)

A page in the browser showing every platform's Loopster on this machine. It serves `127.0.0.1:8765` only, runs in tmux session `loopster-web` (Windows: a detached background process, no tmux), and starts only when asked (no autostart). It is machine-wide, so no repository or Loopster folder is needed in the current directory ("Find Loopster" does not apply). Viewing needs no token. Every change needs the token of this server start.

1. Use the absolute path of `<home>/.claude/loopster/web/server.py`, never `~`. The commands below are the Linux/macOS form; on Windows replace `python3` with `py -3` (§ Every OS). File missing → the kit is older than 3.6: say so (`./setup.sh` in the kit repository installs it). Stop.
2. Run it as the user who owns the repository (`whoami`; for root add `sudo -u <user> `):
   - `loopster web` → `python3 <home>/.claude/loopster/web/server.py --start` (`--port N` for another port)
   - `loopster web --read-only` → the same with `--start --read-only`: no write route, no token
   - `loopster web token` → same path with `--token` (exit 3 = stopped, exit 1 = read-only; neither is a fault)
   - `loopster web stop` → same path with `--stop` (also removes the token)
   - `loopster web status` → same path with `--status` (exit 3 = stopped, not an error)
3. Post what it prints. After `loopster web` the reply must give the URL it printed (`http://127.0.0.1:8765/#token=<t>`; no `#token=` part when read-only) and the SSH tunnel command (`ssh -L 8765:127.0.0.1:8765 <user>@<host>`, for another machine).
4. It is not a watch: no Monitor, no reports after steps.

Charts (kit 3.8): under the statistics cards, a live progress line graph (levels Projects, Phases, Topics, Steps) and overview charts; a chart in each details panel; Timeline and Activity sections. "Show numbers" swaps a chart for its table ("Show chart" swaps back; remembered per chart in that browser). "Export SVG" and "Export CSV" save the chart as a file from the browser; nothing is sent anywhere.

Controls drawer (kit 3.9): all write controls and settings are in the "⚙ Controls" drawer, not in the page body. Open it with the "⚙ Controls" button in the top bar, or add `#controls` to the URL (also with `#token=…`: `…/#token=<t>&controls`). It also opens once after an unlock. Without a token the lock button reads "Locked" (top bar and drawer head): click it and paste the token. The unlock holds for that browser tab only. A read-only server shows values only.

The token:

- Whoever holds it can append steps and queue programs that workers then run, so it equals running code on this machine. Say so plainly when you hand it out.
- Give the `#token=` URL once. Never repeat it in a summary, a file, a commit or memory: what you print stays in the Claude transcript. `loopster web token` prints it again when the user asks.
- A running server keeps its token (`--start` again prints the same URL). Each new server start makes a new one. To replace it while running, use "Rotate token" on the page (or restart with `--stop`, `--start`). There is no CLI flag for rotation.
- If `--start` says it is already running and the user wanted the other mode (read-only or not), say so; restart only when asked.

## Loopster controls (kit 3.7)

Settings of one platform's Loopster: from the page above, or on the command line when the user asks. Act on this repository's Loopster ("Find Loopster"). Never change another platform's Loopster unasked.

- Show: `python3 <repo>/loopster/controls.py show` (every setting with its value and source; same as `<repo>/loopster/start.sh --controls`). Also `get <KEY>` and `log` (audit lines). Showing changes nothing; change something only when the user asks for that change.
- **Version gate.** Full controls need kit 3.7: `<repo>/loopster/controls.py` exists. Without it the only controls are `<repo>/loopster/start.sh --stop` (stop after the current step), `<repo>/loopster/start.sh` (resume) and `<repo>/loopster/autostart.sh enable|disable`. Say that the rest needs kit 3.7 (the installed version) and that upgrading that platform's kit is the user's call.
- Settings are validated, apply from the next attempt (no restart) and are not committed (only `request save-defaults` commits them): `set <KEY> <value>`, `unset <KEY>`, `reset`, `undo`, `preset list|apply|save|delete <name>`, `override set --program <slug> --target <step or phase id> --rung <rung>`, `override clear`. Keys and ranges: `show` lists them.
- **Tests level per step (kit 4.7).** "run S012 with full tests" → `override set --program <slug> --target S012 --tests full`; "changed tests for T3" → `--target T3 --tests changed` (a topic: the `## T3 — …` heading); "fast tests for the whole phase" → `--target <slug> --tests fast`. Levels: `full`, `smart`, `changed`, `fast`, `off`. `<slug>` is the active program (`show` names it; the `<!-- program: … -->` line of `loopster/TASKS.md`). Only steps not finished yet; a running step changes from its next attempt. First match wins: step > topic > phase > the step's `{tests:…}` tag > `LOOPSTER_TESTS_AT_REVIEW` (review and release steps) > `LOOPSTER_TESTS`. Check with `python3 -B <repo>/loopster/engine/testlevel.py level --tasks <repo>/loopster/TASKS.md --step S012` (prints `<level> <source>`). `override list` shows every override; `override clear --program <slug> --target S012 --tests` removes only the tests one (no `--rung`/`--tests` flag removes both kinds). Say when `fast` or `off` was chosen: those skip tests. Older kits (no `--tests`): say the tests level needs kit 4.7.
- **Steps at once (kit 4.13).** Automatic by default: as many independent steps as the computer has room for. "how many steps fit", "why does only one step run" → `loopster capacity` (or `python3 -B <repo>/loopster/engine/capacity.py show`) and post its answer. "at most 4 steps at once" → `set LOOPSTER_PARALLEL 4` (1 to 64; the computer's room still counts below it); "one at a time" → `1`; "automatic" → `auto`. Older kits have no automatic and take a small number only (default 1).
- Runner actions: `pause --until <ISO time with zone | epoch> | --hours <h> | --indefinite [--reason <text>]`, `release`, `stop-after-program [--program <slug>|current] [--stay] [--cancel]`, `kill --mode retry|escalate|defer|stop --step <running step id>`, `upgrade --at step|program` (or `--cancel`), `resume` (then run `<repo>/loopster/start.sh`; refused during a kit upgrade). Stop after the current step: `<repo>/loopster/start.sh --stop`.
- Task and queue requests: `request <action>`, where the action is `note` (`--step <id>` or `--context`), `append-step`, `defer --step <id> [--reason <text>]`, `undefer --step <id>`, `queue-reorder --order <entry> …`, `queue-hold|queue-release|queue-remove|queue-restore --entry <file>`, `queue-program --slug <slug>`, `save-defaults [--keys <KEY> …]`. Free text goes in `--text-file <file>` or stdin. With a runner active it applies the request between attempts and commits it; with none the request applies at once. `apply` applies what is still pending; `request-cancel --id <id>` cancels one. Never edit `loopster/TASKS.md` or `loopster/queue/` by hand instead.
- `<repo>/loopster/controls.py` takes `--source` and `--actor` before the verb; the defaults (`cli`, the OS user) are right here.
- Exit 3 means a state conflict (for example no step is running). Post the message as it is.
- Report what changed (key or action, old and new value) and when it takes effect. `undo` reverts the last settings change.
- Machine-wide limits (workers at once, platform priority, plan guard) bind every Loopster 3.7 or later on this machine: `policy show`, `policy set <key> <value>`. Change them only when the user asks for a machine-wide limit.

## Tokens (kit 4.1)

Scoped tokens let someone else use the web dashboard with only some permissions (for example pause and release, no settings). The `#token=` admin token of `loopster web` still holds every permission. Token commands are admin only: run them as the user who owns the kit home (`whoami`; for root add `sudo -u <user> `). They need no running `loopster web`. Windows: `loopster.ps1 token …`.

- **"create a token for …"**: ask nothing. Pick the label from the request (letters, digits, `. _ -`, at most 32) and the smallest preset that does what the user named: `viewer` (watch only), `operator` (also pause, release, resume, stop), `editor` (also settings, requests, queue, program editor). Add `--platform <id or folder>` when the user named one project, `--host <name>` for named hub hosts, `--expires <n>d` or `never` when the user gave a duration (default 30 days). Run `loopster token create --label <label> --preset <preset> [...]`. Reply with the command you ran, the token id and the link it printed (`http://127.0.0.1:<port>/#token=<secret>`), once. Say plainly that the secret is not shown again and that permissions marked "runs code" let the holder make workers or sessions run new instructions. Never repeat the secret in a summary, a file, a commit or memory. Exit 3 = refused (unknown permission, project or host, duplicate label, a machine-wide permission with `--platform`): post the message and pick again (for one project use `--perm` ids from `loopster token catalog` instead of a preset that holds machine-wide ones).
- **"list tokens"**: `loopster token list`; post the table. `loopster token show <id>` gives one token's permissions with their risk. `loopster token catalog [--group <group>]` lists every permission, what it allows, its risk, and the presets.
- **"revoke token …"**: find the id with `loopster token list` (by label), then `loopster token revoke <id>`; it is refused from the next request. "revoke all tokens": `loopster token revoke-all --yes` only when the user asked for all; the admin token stays (to end it too: "Rotate token" on the page, or restart `loopster web`).
- A corrupt `tokens.json` refuses every token command but `revoke-all`, which moves the file aside and starts empty: say so and run it only when the user agrees.

## Questions (kit 4.7)

A stage gate is a `{gate}` step in a program planned with `LOOPSTER_QUESTIONS=gates`: the planner left a later stage's decisions to be asked when Loopster reaches that stage. What Loopster does until they are answered is `LOOPSTER_GATE_STRATEGY`: `wait-then-default` (waits `LOOPSTER_GATE_TIMEOUT`, then takes the recommended answers), `wait`, or `continue` (runs the steps the answers do not affect). Act on this repository's Loopster only ("Find Loopster").

- **Version gate.** Needs kit 4.7: `<repo>/loopster/engine/gates.py` exists. Without it say Loopster has no stage gates (kit older than 4.7).
- **List.** `python3 <repo>/loopster/controls.py gate list --json` (Windows `py -3`): `gates[]` with `step`, `section`, `status` (`open`, `pending` = answered before Loopster reached it, `upcoming`, `answered`, `defaulted`, `done`), `strategy`, `seconds_left` before the default, `holds` (steps waiting), `answers`, and `questions[]` (`id`, `text`, `options`, `recommended` = 0-based index, `affects`). Ask the gates with status `open` first, then `upcoming` ones if the user wants to answer ahead (stored as pending). None open or upcoming: say "No open questions" and stop.
- **Ask.** One AskUserQuestion call per gate (at most 4 questions per call; more questions: further calls). Header: the gate's step id and topic; for each question its text, options in the gate's order with the recommended one moved first and labelled `<option> (Recommended)`; at most 4 options shown: with more, show the recommended one and the next three, and say in the question that the others are `<the rest>` (the user picks them through "Other"). Mention the time left before the default (`seconds_left`) once.
- **Answer.** `python3 <repo>/loopster/controls.py gate answer <step> Q1=<n> Q2=<n> … --source chat` with the 1-based option number (the gate's own order, not the order shown). An "Other" answer that names an option: that option's number; any other free text: `Q<n>="<text>" --other Q<n>` (one line, at most 300 characters). Questions the user skipped: leave them out (the gate stays open for them). With a runner active the answer is queued and the runner applies it between attempts (`handed to the runner`); with none it applies at once and commits `chore(loopster): gate <step> answered`. Post the command's last line.
- **Change an answer** already applied: `gate answer <step> --amend Q<n>=<n> --source chat`, only while the affected steps have not started (exit 1 with the reason otherwise: post it).
- Each answer becomes a note `Note from owner (gate <step>): <question> = <answer>` under each affected step; the worker of that step follows it. Never edit `loopster/TASKS.md` for this by hand.
- One gate in detail: `gate show <step>`. Without a token or in another session the web Questions panel does the same.

## Once

1. Run `python3 "$LOOPSTER/status.py"` (an archived program: `--program <slug>`).
2. Post its Markdown output as it is: tables, notes and all. Its first line is the report header with the compact Loopster text logo (`` `}=(o)={ LOOPSTER` **status · <program>** ``): keep it as the first line. Do not round, re-compute or drop rows. Add nothing in front except, when relevant, one line naming the last finished step and its commit subject (`git -C <repo> log -1 --format=%s --grep='\[<step id>\]'`).
3. End with `Next: <step id> — <what it does>` (the first unchecked step of `$LOOPSTER/TASKS.md`, its text shortened), or `No further updates` when the runner has stopped with nothing left.

## How a step went (kit 4.5)

Every finished step has a "How it went" report, built from Loopster's own records (metrics, the runner log, the kept session streams, PROGRESS, the owner queue); nothing is guessed and no model is asked. Use it to answer "why was S003 late", "why did S005 retry", "how did S011 go", "what slowed S007 down".

1. Find Loopster ("Find Loopster"). Run `python3 "$LOOPSTER/status.py" --report <id>` (an archived program: `--program <slug>`; `--json` for the raw report). Exit 1 = no such step in that program: say so, and name the program you looked in.
2. `--report` unknown (kit older than 4.5: `grep -q -- '--report' "$LOOPSTER/status.py"` fails): say the report needs kit 4.5 and answer from the Done steps row and the step's PROGRESS entries instead.
3. Answer the question asked from the report, in a few sentences, with its own figures; do not re-compute them:
   - first line: the verdict (`early`, `on time` within 25 % of the expected time, `late ×n`, or `no estimate`) with actual and expected minutes;
   - "late" or "how did it go": the `Why:` lines, biggest first (each says how many minutes it cost); `Where the time went` (thinking against tool time by kind) and `Repeated commands` when they explain it;
   - "retry", "escalate", "upgrade": the `Attempts:` lines (each attempt's rung, outcome, minutes, why it ended and what changed for the next one);
   - waits (usage limit, environment fault) are under `Not counted as work`: say they did not count against the step;
   - `Good to know` (decisions Claude took, owner-queue lines, skipped suites, leftovers) when the user should act on it.
4. Say what the report cannot know: a `Note:` line (for example no session stream kept) means the reasons come from the metrics, the log and PROGRESS only.
5. Never paste the report's command lines into a file, commit or memory.

## What a step did or is doing (kit 4.9)

Answers "what did S027 do", "what is S028 doing", "show me S028's work" from Loopster's own records: the step's PROGRESS entries (Did, Verify results, Decisions, Handoff), its kept session streams (each attempt: model and effort, minutes, tokens, events, errors, final message), the files its commits changed, its tests level and where that level came from, and its "How it went" report. Credentials are masked; the local user sees everything else. No model is asked and nothing is guessed.

1. Find Loopster ("Find Loopster"). Done, failed or retried step: run `python3 "$LOOPSTER/status.py" --step <id>` (archived program: `--program <slug>`; `--json` for the raw data). Exit 1 = no such step in that program: say so and name the program.
2. Running step ("what is S028 doing"): run `python3 "$LOOPSTER/status.py" --step <id> --follow --tail 30 --for 0` (prints the last 30 events of the running attempt and leaves; never run `--follow` without `--for` from Claude Code: it waits for Ctrl+C). Also run `--step <id>` once for its attempts and files.
3. `--step` unknown (kit older than 4.9: `grep -q -- '--step ' "$LOOPSTER/status.py"` fails): answer from `--report <id>` and the step's PROGRESS entries, and say the step view needs kit 4.9.
4. Summarise in a few sentences, with the output's own facts; do not paste the whole output:
   - done: what it changed (the `Did:` line in plain words), the files changed (count, the main ones), the Verify results (passed or not, the suites skipped), decisions Claude took, and the verdict line of "How it went";
   - running: which attempt, how long and how many tokens so far, what it is doing now (the last few events: the command or file it works on, a failing test), the to-do list when the feed shows one;
   - retried or failed: each attempt's outcome and the `Why:` line of its PROGRESS entry.
5. For the live feed in the user's own terminal, give them the command: `python3 <repo>/loopster/status.py --step <id> --follow` (absolute path, never `~`; Windows: `py -3 <repo>\loopster\status.py --step <id> --follow`). Ctrl+C leaves it.
6. Never paste commands, outputs or file contents from the feed into a file, commit or memory.

## Watch

1. One watch per repository per session. A detailed watch is already on: say so. A steps watch is on: stop it (TaskStop), then go on, and say the view changed.
2. Arm ONE Monitor (persistent) with:
   `tail -n 0 -F "$LOOPSTER/loopster.log" | grep --line-buffered -E 'step done:|still running after|escalates to|Fable usage limit|deferred:|stuck \(|environment fault|resuming step|usage limit|safety cap|stop flag|stop requested|started program|archived program|=== (Loopster|loop) end'` <!-- names: old (4.x log words matched until 5.0) -->
3. Post the table once now (as in "Once"), then say watching is on, in one line.
4. On each event:
   - `step done:` → post the table (as in "Once"), led by one line: `<step id> done — <commit subject>`.
   - `escalates to`, `Fable usage limit`, `still running after`, `usage limit`, `safety cap`, `stuck (`, `deferred:`, `environment fault`, `resuming step`, `started program`, `archived program` → one line with what happened and why, then `Next: …`.
   - `stop flag`, `stop requested`, `=== Loopster end` → check `$LOOPSTER/start.sh --status`. If the runner is stopped (stop flag, or no work left): post the final table, say which of the two it was, give the deferred steps and the owner-queue line count, end with `No further updates`, and stop the Monitor (TaskStop). Otherwise one line, then `Next: …`.
5. Watching ends when the runner stops with nothing queued, the user says stop, or this session ends. A new session never re-arms by itself.

## Stop

Stop this session's loopster-status Monitor, whichever view (TaskStop). Say in one line that updates are off; `steps status` and `loopster status` still work on demand.

## Also report

With every detailed report (the short view already lists deferred steps), when present: deferred steps (ids), the current wait (usage limit or environment fault, until when), and the owner-queue line count. `$LOOPSTER/start.sh --status` prints all three.

## Reading the table (to answer questions)

Sections, in this order:

- **Build** (only when the build has more than one program): the archived programs sharing the active slug's prefix (up to its first `-`), the active program and every queued program; programs and steps done, expected and projected time and tokens left, projected finish, one row per program. `--build <prefix>` picks other archived programs, `--build ''` none. Steps inserted at run time make the totals grow.
- **Done**: steps done and % by steps, % by expected time, actual vs expected time, pace, tokens vs expected, cost, retries · escalations · Fable fallbacks, usage-limit waits, environment-fault waits, deferred steps, stop flag, autostart, owner queue, and a current wait or interrupted step.
- **Done by provider** (kit 4.8): one row per AI provider (Claude, OpenAI, Google Gemini, …): attempts, steps, success %, retry %, time, tokens, cost, read %.
- **Done by provider · model · effort**: every rung of the platform's ladder (zero rows too) with its provider: attempts, steps done, success %, retry %, time, tokens, cost.
- **Done by account** (kit 4.8): one row per account that ran attempts (with its agent when not Claude) and its provider, with the same figures.
- **Done by person** (kit 4.8): who queued the program (its `Queued-by:` line) or ran the attempts: programs, attempts, steps, time, tokens, cost, controls. `--json` carries these rows as `providers`, `accounts` and `people`.
- **Done steps**: one row per done or deferred step, the last 15; `--all-steps` prints every row. Its last column, **How it went** (kit 4.5), gives the verdict against the expected time and the top reason, cut to fit; `--report <id>` prints the whole report. `--json` carries each row's `how` (that cell's data) and `report` (the whole report).
- **Current step**: topic, title, rung and attempt, elapsed vs expected time, tokens so far vs expected, rungs tried, models, projected time, tokens and end.
- **Steps at once** and **Heavy jobs** (kit 4.13, only when they apply): steps running, how many more fit on this computer now and what holds back more; big jobs such as tests and builds that run or wait for room.
- **Remaining**: steps left, expected and projected time and tokens (also as % of the whole program), projected finish, the next steps.
- **Remaining by model · effort**: every ladder rung. It counts the current step in full; the Remaining totals count only its rest.

Definitions:

- Progress by expected time: done steps counted at their expected time ÷ expected time of all steps, so unfinished steps are measured in the same unit.
- Pace = expected time of done steps ÷ the actual time they took (all attempts, usage-limit waits excluded). Above 1 is faster than expected.
- Tokens = input + output + cache writes + cache reads over every model the session used. Cost = list-price equivalent: what these tokens cost at the provider's public prices, a common unit for how much allowance different models use, not a bill. "n/a" = no price known; `*` = only some attempts priced.
- Expected values come from the step's `{est:… tok:…}` tag, else the median of 5+ finished attempts on that rung in this platform's history, else a default guess. The table's last line says which.
- Done steps without metrics finished before the 2.0 kit; they count in steps, not in time or token ratios.
