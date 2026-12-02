# Loopster changelog

## 3.9.0 — 2026-12-01

Controls drawer in the web dashboard. The settings and write controls were about 1,400 px down the page, below the cards, projects and step tree, and the owner could not find them.

- A "⚙ Controls" button in the top bar opens a right-hand side drawer, also by `#controls` (or `#controls=<panel>`) in the URL, and once after an unlock. At 1200 px and wider it docks beside the page; below that it overlays the page (Esc, close button or backdrop closes it; full width on a phone). Width 360–720 px by dragging, remembered with the open state per viewer.
- Moved into the drawer: everything the 3.7 "Controls" section held, with the settings table now a collapsible "All settings" panel. The page-body section and the "Controls" chip are gone.
- Sticky drawer head: platform and kit version, lock state with Unlock / Lock, runner state, and Stop after step, Resume and Pause….
- The button shows the lock state and a count of pending and recently failed requests. Step details have "Open in Controls". The tree's inline buttons stay in the tree.
- Page only: the server's routes for reading and writing are unchanged (it now also serves `drawer.js`). No platform needs a kit upgrade; `./setup.sh` and a restart of `loop web` are enough.
- Fixed: a page error from the burn-up chart after switching platform (since 3.8).
- Record of the design: `docs/web/DRAWER.md`.

## 3.8.0 — 2026-12-01

Charts in the web dashboard. The statistics cards are unchanged. Everything is hand-built inline SVG in `kit/web/charts.js`: no library, no CDN, no build step, works offline.

- Progress line graph above the other charts: levels Projects, Phases, Topics and Steps; units % of steps, % of expected time or count; ranges 6 h, 24 h, 7 d and all, with drag-to-zoom; series picker and legend toggles; drill-down with a breadcrumb; dashed projection with a p25–p75 band; wait bands; live updates; what-if preview drawn as two projections. New server routes: `/api/series`, `/api/series/projects`, `/api/timeline`.
- Overview charts: the five 3.6 charts kept (Steps burn-down; Tokens per hour; Pace per phase, in 3.6 per program; Model · effort mix; Expected vs actual per topic, in 3.6 per phase), plus burn-up, phase completion, pace over time, model · effort mix over time and cost by model · effort.
- A chart in each details panel (done steps, model · effort, current step, remaining work, average step time, quality, trial arms, tokens) and bars in the build table.
- New sections: Timeline (Gantt of step attempts) and Activity (steps done by hour and day), each with a chip.
- Every chart card: text summary and hidden data table, "Show numbers" / "Show chart" toggle (remembered per chart), "Export SVG" and "Export CSV" (saved in the browser, nothing sent anywhere), light and dark.
- Vocabulary: project = a repository with a loop, phase = a program (3.6: "Programs"), topic = a `##` section (3.6: "Phases"), step = a step.
- Record of the design: `docs/web/CHARTS.md`.

## 3.7.0 — 2026-12-01

Owner controls for a running loop, in the web dashboard and on the command line. Every new control defaults to the 3.6 behaviour: installing 3.7 changes nothing until the owner sets something.

Token rule: each `loop web` start creates a new random token and prints `http://127.0.0.1:8765/#token=<t>`. Viewing needs no token; every change does. `loop web token` prints it again, the page can rotate it, and `loop web --read-only` has no write route. The server still listens on `127.0.0.1` only. The token lets its holder add work that workers run, so treat it as the right to run code on this machine.

- Command line: `python3 loop/controls.py show|get|set|unset|reset|undo|preset|override|request|request-cancel|apply|log|whatif|policy`, and `loop/start.sh --controls`. Settings live in `loop/.state/controls.json` over `loop/models.conf`, are re-read before every attempt and are audited in `loop/.state/controls.log`.
- Runner: stop after the current step; resume; stop after the current program (optionally staying stopped); pause until a time, for N hours or until released; kill the running step (retry, escalate, defer or stop); autostart on/off; kit upgrade at the next step or program boundary; max iterations (`MAX_ITERATIONS`).
- Time: soft limit (`SOFT_LIMIT`), safety cap (`ITERATION_TIMEOUT`), relative cap (`LOOP_RELATIVE_CAP`, `LOOP_RELATIVE_CAP_FLOOR`), pause between steps (`PAUSE_SECONDS`), run windows and time zone (`LOOP_RUN_WINDOWS`, `LOOP_RUN_TZ`).
- Models: ladder, default, floor, ceiling and allowed rungs (`LOOP_LADDER`, `LOOP_DEFAULT_RUNG`, `LOOP_FLOOR_RUNG`, `LOOP_CEILING_RUNG`, `LOOP_ALLOWED_RUNGS`); escalation on retry and its size (`LOOP_ESCALATE`, `LOOP_ESCALATE_BY`); Fable fallback (`LOOP_FABLE_FALLBACK`); model selection (`LOOP_MODEL_SELECTION`); rung trial (`LOOP_RUNG_TRIAL`, `LOOP_RUNG_TRIAL_FLOOR`, `LOOP_RUNG_TRIAL_PIN_RE`); downgrade under usage pressure (`LOOP_DOWNGRADE_AT`); rung override per pending step or phase.
- Retries: attempts before stuck (`STALL_LIMIT`), diagnose step on/off (`LOOP_DIAGNOSE`), defer and un-defer a step.
- Budget and usage: turn budget and continues (`LOOP_TURN_BUDGET`, `LOOP_MAX_CONTINUES`), per-step token cap (`LOOP_STEP_TOKEN_CAP`), program budgets (`LOOP_PROGRAM_TOKEN_BUDGET`, `LOOP_PROGRAM_COST_BUDGET`), rolling 24-hour caps (`LOOP_DAY_TOKEN_CAP`, `LOOP_DAY_COST_CAP`), plan-usage guard (`LOOP_GUARD_WEEKLY`, `LOOP_GUARD_5H`, `LOOP_GUARD_MAX_AGE`), waits and back-off (`LIMIT_FALLBACK_WAIT`, `LIMIT_MAX_WAITS`, `FABLE_FALLBACK_WAIT`, `ENV_BACKOFF_MAX`), free memory (`LOOP_MIN_FREE_MB`).
- Worker setup: `LOOP_WORKER_LEAN`, `LOOP_WORKER_MCP`, `LOOP_WORKER_CLAUDEAI`, `LOOP_WORKER_MEMORY`, `LOOP_WORKER_HOOKS`, `LOOP_WORKER_PLUGINS_DROP`.
- Tasks and queue: owner note under a step or in the context; append a step; reorder, hold, release, remove, restore and add queued programs; save the settings as `loop/models.conf` defaults; cancel a pending request. A running runner applies these between attempts and commits them itself.
- Machine-wide (`~/.claude/loop-kit/policy.json`, 3.7+ runners only): maximum workers at once, platform priority order, plan guard.
- Web page: effective settings with their source, what-if preview, presets (built-in and owner), undo, history, reset, token rotation, the reason the runner waits, machine policy panel, and browser alerts. Nothing leaves the machine.
- Version gate: `install.sh` writes `loop/KIT_VERSION`. A platform with an older kit gets only stop after the current step, resume and autostart; the rest shows "needs kit 3.7".

## 3.6.0 — 2026-11-30

Web dashboard.

- `kit/web/` → `~/.claude/loop-kit/web/` (installed by `setup.sh`, tests left out): a read-only browser dashboard of every platform's loop on this machine, with projects, programs, phases, steps, logs, charts and the `status.py` figures, updated live over Server-Sent Events. Python standard library and plain HTML/CSS/JavaScript only.
- `python3 ~/.claude/loop-kit/web/loop_web.py --start` / `--status` / `--stop`: on demand, in tmux session `loop-web`, no autostart. It binds `127.0.0.1:8765` only (`--port`); other machines use an SSH tunnel.
- `loop-status` skill: `loop web`, `loop web stop`, `loop web status`. Not a watch.
- `status.py`: `collect(loop_dir, …)` and `--loop DIR`; its output is unchanged.
- Self-test: runs the web tests (when present) and probes a server on a fixture loop (platforms, bad Host, POST, live snapshot, nothing written).
- Record, security choices and known limits: `docs/web/RECORD.md` (the one-file installers do not carry `web/`).

## 3.5.0 — 2026-11-30

Pending steps in the live dashboard.

- Dashboard panel 21, "Pending steps": the running program's steps after the current one, in run order under their `##` phase headings, each with model, effort, expected time and expected tokens, and the totals. It fills the rows the terminal has left and ends with "… and N more" (their time and tokens). `p` switches to a full-screen list of every pending step (`j`/`k` or ↑/↓ a line, space/`b` or PgDn/PgUp a page, `g` top, `p` back); `--pending` starts there, `--once --pending` prints it. The frame now stays one row short of the screen so it never scrolls.
- `status.py --json`: each `remaining_list` item also carries `est_tokens` and `section`. With an older `status.py` (a platform not yet upgraded) the dashboard reads the step tags and headings from `loop/TASKS.md` and uses the repository's own `loop_metrics.py` estimate, so the figures match.
- Self-test: the dashboard lists the pending step with its model, effort and phase heading; `--once --pending` prints the list; the fallback for an older `status.py` gives tokens and section; `remaining_list` carries `est_tokens` and `section`.

## 3.4.1 — 2026-11-30

- `loop-status` skill and CLAUDE.md block: the dashboard command is given with absolute paths (no `~`) and says to run it as the repository's owner user; `~` failed in a shell of another user.

## 3.4.0 — 2026-11-30

Tokens in the live dashboard.

- Tokens panel in the dashboard: spent in total and this week (cost-eq. too), plan limits left this week and in the 5-hour window (percentages and reset times, as Claude Code reports them), expected tokens for the build (estimate and at the measured ratio), efficiency (spent ÷ expected on finished steps), burn rate (last hour, 24-hour average, median per step), estimated weekly limit in tokens (loop spend ÷ % used), token mix (cache reads, writes, input, output; by model) and the current step's tokens.
- `kit/statusline.py` → `~/.claude/loop-kit/statusline.py`: a Claude Code status line (`"statusLine": {"type": "command", "command": "python3 ~/.claude/loop-kit/statusline.py", "refreshInterval": 60}` in `~/.claude/settings.json`, added by the owner) that saves `rate_limits.five_hour` / `seven_day` to `~/.claude/loop-kit/plan-usage.json` (`$LOOP_PLAN_USAGE`) for the dashboard and shows "5h 23% · week 41% (resets …)". It only updates while an interactive Claude Code session is open; plans publish no token caps.
- Self-test: the dashboard shows the tokens panel; `statusline.py` saves `rate_limits` and prints the plan line.

## 3.3.0 — 2026-11-30

Live dashboard outside Claude.

- `loop/dashboard.py` (also `~/.claude/loop-kit/dashboard.py --repo <repo>` for a repository whose kit is older): a still, full-screen terminal monitor that redraws every second. It shows the current program (number of the build's programs), its wall-clock and working time, expected time (and at the measured pace) and completion; the current step, its time counter (earlier sessions included) and expected time; and, for a build, working time, time to finish (expected, at pace, projected finish with countdown), wall time since the build began and completion by programs. Also runner state, stop flag, waits, deferred steps. Each figure has its own muted colour (`NO_COLOR=1` turns colours off). Times show in GMT+3 by default (`--tz H` or `LOOP_TZ`). It reads `loop/status.py --json` every 5 s (`--data-every`) in the background and never writes. `--once` prints one frame. Quit with `q` or Ctrl-C.
- `loop-status` skill: "loop dashboard" / "live monitor" tells the owner the command to run in their own terminal, and can post one frame (`--once`) in chat.
- Self-test: the dashboard renders one frame from the fixture loop.

## 3.2.0 — 2026-11-29

Short progress view on command.

- `loop/status.py --steps` (= `loop/start.sh --steps`): steps finished, the running step and the remaining steps (first 10; `--all-steps` lists every one), plus deferred steps. In a build of several programs (active + queued + archived with the same prefix) it also shows the build's steps finished / total and the steps left in queued programs. `--json` also carries the full `remaining_list`.
- `loop-status` skill: "steps status" posts the short view once, "steps watch" posts it after every finished step; "loop status" and "watch the loop" keep the detailed table. One watch per repository per session; asking for the other view replaces it. "steps stop" or "stop loop updates" ends either.
- CLAUDE.md block: the short view, and the `Next:` line only for detailed reports.

## 3.1.0 — 2026-11-29

Fewer tokens per step, and measures of the quality of the result. Design and measurements: `docs/lean-workers.md`.

- Lean worker (default off): workers can start without claude.ai connectors and account skills, extra MCP servers, auto memory, user and project hooks, and chosen plugins. `--bare` is never used.
- Turn budget (**on by default**): after `LOOP_TURN_BUDGET` turns the kit's hook (`loop/turn_budget.sh`) tells the worker once to hand off. The worker records `CONTINUE`, and a fresh session goes on at the same rung. A continue is not a failed attempt. This adds `--settings` to the worker command line; `LOOP_TURN_BUDGET=0` restores the 3.0 command line.
- Calibration: `loop/status.py --calibration` prints minutes, tokens and turns per rung from finished steps. Planners tag `est:` and `tok:` from it.
- `kit/PROMPT.md` and `kit/RULES.template.md` tell workers how to keep their context small.
- `Defect:` line: review and fix steps record each Critical or Important finding in PROGRESS as `- Defect: <critical|important> in <step id> — <text>`.
- Status report: **Quality** table per model · effort and **Trial** table per arm (also in `--json`); base context per step.
- Rung trial (default off): eligible steps start one rung below their tag; the tag word `pin` keeps a step on its rung. The runner turns the trial off by itself when shifted steps show clearly more defects.
- Fix: the status report counted a rung-trial shifted step as an escalation. Only an attempt above its planned rung counts now.

New `loop/models.conf` keys (re-read on every iteration; an uncommented line overrides the environment):

| Key | Default |
|---|---|
| `LOOP_TURN_BUDGET` | `50` (0 = off) |
| `LOOP_MAX_CONTINUES` | `4` |
| `LOOP_WORKER_LEAN` | `0` |
| `LOOP_WORKER_MCP` | `""` (no server kept; applies when lean) |
| `LOOP_WORKER_CLAUDEAI` | `1` |
| `LOOP_WORKER_MEMORY` | `1` |
| `LOOP_WORKER_HOOKS` | `1` |
| `LOOP_WORKER_PLUGINS_DROP` | `""` |
| `LOOP_RUNG_TRIAL` | `off` (`alternate`, `all`) |
| `LOOP_RUNG_TRIAL_FLOOR` | `sonnet-medium` |
| `LOOP_RUNG_TRIAL_PIN_RE` | planning, review, record, release and security-sensitive words (see `models.conf.template`) |

Existing platforms: opt in per platform. Run `install.sh` while the runner is idle, then add the keys to `loop/models.conf` (`install.sh` never overwrites it). The turn budget applies after the upgrade without any edit. `install.sh` also keeps the platform's `loop/RULES.md`, so copy the new review-step and sizing bullets by hand if wanted.

## 3.0.1 — 2026-11-29

- Fix: a committed tick looked uncommitted in a large `loop/TASKS.md`. Under `pipefail`, `git show HEAD:loop/TASKS.md | grep -q` fails when `grep -q` exits before `git show` has written everything (SIGPIPE), so the runner un-ticked finished steps, escalated them and could defer them. The check now captures `git show` first (`head_has_tick`), in `untick_uncommitted` and in the resume path. Self-test 3k2 runs a program whose `TASKS.md` is larger than a pipe buffer.

## 3.0.0 — 2026-11-28

- The runner never stops for a decision. It ends only when nothing is left (exit 0) or on the stop flag or a signal (exit 7). Exits 2 and 4 are gone; 3 and 6 happen only with a positive `MAX_ITERATIONS` / `LIMIT_MAX_WAITS` (both default 0 = no cap).
- Persistent stop flag: set by `start.sh --stop` even with no runner; cleared only by a plain `start.sh`.
- Restart: `loop/watchdog.sh`, `loop/autostart.sh enable|disable|status` (crontab, opt-in), optional platform-owned `loop/on_boot.sh`.
- Resume: an interrupted step runs again; the loop never touches changes it did not make.
- Environment faults are retried with back-off (`LOOP_ENV_FAULT`, `ENV_BACKOFF_MAX`, `LOOP_MIN_FREE_MB`, optional probe).
- Stuck steps get a diagnose step `<id>dx`, then are deferred (`- [~]`) to the owner queue (`LOOP_OWNER_QUEUE`).
- Workers never block on a missing decision or credential; `LOOP_BLOCKED` counts as a failed attempt.
- Status report rewritten: Build, Done, Current step and Remaining sections, `--all-steps`, `--build <prefix>`, live tokens of the running step, `tokens_source`. Workers now run with `--output-format stream-json --verbose`.
- The status report shows each step by its name (text up to the first `: `, else the first sentence); `--json` adds `name`.
- Existing platforms: run `install.sh` while the runner is idle, then `loop/autostart.sh enable` where wanted.

## 2.1.0 — 2026-11-28

- Model ladder gains `sonnet-xhigh` between `sonnet-high` and `opus-medium`: `haiku-low → sonnet-medium → sonnet-high → sonnet-xhigh → opus-medium → opus-high → opus-xhigh → fable-high`. A failed `sonnet-high` attempt now retries on `sonnet-xhigh` before moving to Opus. Default estimate 10m / 2.5M tokens until calibrated.
- Existing platforms: `install.sh` never overwrites `loop/models.conf`, so add `sonnet-xhigh` to its `LOOP_LADDER` by hand (or delete the file and re-run `install.sh` to get the new template).

## 2.0.0 — 2026-11-25

- Model ladder: each step runs on the model and effort in its `{rung:<model>-<effort> est:<n>m tok:<n>M}` tag (default `opus-medium`); ladder `haiku-low → sonnet-medium → sonnet-high → opus-medium → opus-high → opus-xhigh → fable-high`, per platform in `loop/models.conf`. `max` effort is never chosen.
- Escalation: an attempt that ends without the step ticked (no progress, handoff, safety-cap kill) retries one rung higher; WAITING handoffs keep their rung. Workers may record 3 INCOMPLETE/FAILED entries per step (was 2) so escalation can reach the top.
- Fable fallback: when Fable hits its usage limit (also mid-step) the same session is resumed at once on `opus-xhigh`; Fable is skipped until its reset. Other usage limits are waited out as before.
- Metrics: workers run with `--output-format json`; every attempt is a record in `loop/metrics.jsonl` (time, tokens per model, cost-equivalent, rung, attempt, outcome, expected time/tokens and their source), archived and committed with the program. Expected values: tag → median of 5+ finished attempts per rung → default.
- Status table: `loop/status.py` / `loop/start.sh --table` (steps and time progress, pace, actual vs expected tokens, % tokens and cost per model · effort, current step, remaining steps, projected finish). `loop/start.sh --status` shows the current step's rung and attempt.
- Reporting is opt-in: the `loop-status` skill prints the table on demand, or after every step only in the session that asks (`/loop-status watch`). The CLAUDE.md block no longer tells every session to report.
- `new_program.sh` rejects rungs that are not on the ladder and notes untagged steps.
- Portable: this repository (`./setup.sh`) and a bundle (`./make_bundle.sh` → `dist/loop-kit-<version>.tar.gz`).

## 1.0.0 — 2026-11-23

- Machine copy of the kit as of 2026-11-23: one fresh `claude -p` session per ~15-minute step, 60-minute safety cap, queue and archive, push guard, usage-limit waits, graceful stop, per-step reports in every session.
