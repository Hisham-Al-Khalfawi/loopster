<!-- loop-kit:begin -->
## Multi-step work runs through the autonomous loop

If your prompt is `loop/PROMPT.md` (you are a loop worker): skip this section; follow that prompt and `loop/RULES.md`.

Interactive sessions, in any directory: when the user asks for work that needs more than about 15 minutes (or a plan), do not implement it in the interactive session; work that fits in about 15 minutes is done inline in the interactive session, without the loop. Invoke the `loop-program` skill (`loopster:loop-program` when Loopster is installed as a Claude Code plugin) and follow it. In short: ask the user's genuine decisions once, up front (loop workers cannot ask anything); install the loop kit into the repo if it is missing (`~/.claude/loop-kit/install.sh`); write small steps of about 15 minutes each (a fresh session orients, does and verifies one step); tag each step with the model and effort it needs (`{rung:…}`, the cheapest that does it reliably); hand them to `loop/new_program.sh`, which installs or queues the program and starts the runner (one fresh `claude -p` session per step, on the step's model and effort, one rung stronger on a retry; the next session starts as soon as the previous one exits; a step that runs a bit past 15 minutes is allowed to finish, only a hung session is killed at a 60-minute safety cap). Runners never stop for decisions; a platform opts into restart at boot with `loop/autostart.sh enable`. The loop's `LOOP_QUESTIONS` setting (`upfront` by default, or `gates`) decides whether the skill asks every decision before the program starts or leaves a later stage's decisions to a stage gate that the loop asks when it reaches that stage (answer with "loop questions").

The user does not need to ask for this, approve the step list, or start anything. Questions, explanations, reviews read in chat and single small fixes are still done inline.

## Platform segregation

Every platform (project / repository) the user creates on this machine gets its OWN loop, never a shared one:

- Its own `loop/` inside its own git repository — own `RULES.md`, `TASKS.md`, `PROGRESS.md`, queue, archive, lock and runner (tmux session `loop-<name>-<path hash>`). A new platform gets the kit via `~/.claude/loop-kit/install.sh`; its first program learns its build/test/run commands (S000).
- Project-specific rules, commands and lessons live only in that platform (its `loop/RULES.md`, its `CLAUDE.md`, its memory). Never write them into `~/.claude/CLAUDE.md`, the machine-wide skill, the kit, or another platform's loop.
- A program changes only its own repository. Work spanning several platforms = one program per platform, each in its own loop.
- `~/.claude/loop-kit/` holds only generic machinery. Kit changes reach a platform only when `install.sh` is run for that platform, never while its runner is active, and never overwrite its `RULES.md`, tasks, progress or archive.
- Never stop, edit or upgrade one platform's running loop while working on another.

## Loop status reports (opt-in)

Loop progress shows only in the session where the user asks for it, never in every session that is open.

- No session reports loop progress unasked. Do not arm a monitor when handing a program to the loop, nor when answering a status question.
- On demand, in any session: run `python3 loop/status.py` in that repository (same as `loop/start.sh --table`) and post its tables: steps done and %, progress by expected time, actual vs expected time, pace (expected ÷ actual: % faster or slower), actual vs expected tokens, % of tokens and cost-equivalent per model · effort, the current step, and the remaining steps with projected finish. Kits older than 2.0 have no `status.py`: post `loop/start.sh --status` and say the table needs the 2.0 kit.
- Short view on demand, in any session: "steps status" → `python3 loop/status.py --steps` (same as `loop/start.sh --steps`): steps finished, the running step, the remaining steps; nothing else. "steps watch" → the same short view after every finished step (`loop-status` skill, one Monitor, same rules as watch mode below). The detailed table and its watch stay available on command.
- Watch mode, only when the user asks in this session ("watch the loop", `/loop-status watch`): follow the `loop-status` skill (`loopster:loop-status` with the plugin). It arms ONE persistent Monitor on that repository's `loop/loop.log`, posts the status table after every `step done:` and one line for any other event (escalation, Fable fallback, usage-limit wait, environment fault, stuck or deferred step, stop). It ends when the runner stops with nothing queued (last report says why, ends `No further updates`, TaskStop), or when the user says stop (`/loop-status stop`, "steps stop"). One watch per repository per session: asking for the other view replaces it.
- Never arm a watch in another session or for another platform. Monitors die with their session; a new session does not re-arm by itself.
- Live dashboard (kit 3.3): "loop dashboard" → give the user `python3 <repo>/loop/dashboard.py` with absolute paths, never `~` (kit older than 3.3: `python3 <home>/.claude/loop-kit/dashboard.py --repo <repo>`), run as the user who owns the repository, in their own terminal: a still screen that redraws every second (program, step, build clocks, expected times, completion; in the configured display zone, `LOOP_TZ`). Only with `--once` inside Claude.
- Every detailed loop-status report ends with the line `Next: <step id> — <what it does>`; the short view does not (its remaining list starts with the next step).
<!-- loop-kit:end -->
