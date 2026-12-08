<!-- loopster:begin -->
## Multi-step work runs through Loopster

If your prompt is `loopster/PROMPT.md` (you are a Loopster worker): skip this section; follow that prompt and `loopster/RULES.md`.

Interactive sessions, in any directory: when the user asks for work that needs more than about 15 minutes (or a plan), do not implement it in the interactive session; work that fits in about 15 minutes is done inline in the interactive session, without Loopster. Invoke the `loopster-program` skill (`loopster:program` when Loopster is installed as a Claude Code plugin) and follow it. In short: ask the user's genuine decisions once, up front (Loopster workers cannot ask anything); install the Loopster into the repo if it is missing (`~/.claude/loopster/install.sh`); write small steps of about 15 minutes each (a fresh session orients, does and verifies one step); tag each step with the model and effort it needs (`{rung:…}`, the cheapest that does it reliably); hand them to `loopster/new_program.sh`, which installs or queues the program and starts the runner (one fresh `claude -p` session per step, on the step's model and effort, one rung stronger on a retry; the next session starts as soon as the previous one exits; a step that runs a bit past 15 minutes is allowed to finish, only a hung session is killed at a 60-minute safety cap). Runners never stop for decisions; a platform opts into restart at boot with `loopster/autostart.sh enable`. Loopster's `LOOPSTER_QUESTIONS` setting (`upfront` by default, or `gates`) decides whether the skill asks every decision before the program starts or leaves a later stage's decisions to a stage gate that Loopster asks when it reaches that stage (answer with "loopster questions").

The user does not need to ask for this, approve the step list, or start anything. Questions, explanations, reviews read in chat and single small fixes are still done inline.

## Platform segregation

Every platform (project / repository) the user creates on this machine gets its OWN Loopster, never a shared one:

- Its own `loopster/` inside its own git repository — own `RULES.md`, `TASKS.md`, `PROGRESS.md`, queue, archive, lock and runner (tmux session `loopster-<name>-<path hash>`). A new platform gets the kit via `~/.claude/loopster/install.sh`; its first program learns its build/test/run commands (S000).
- Project-specific rules, commands and lessons live only in that platform (its `loopster/RULES.md`, its `CLAUDE.md`, its memory). Never write them into `~/.claude/CLAUDE.md`, the machine-wide skill, the kit, or another platform's Loopster.
- A program changes only its own repository. Work spanning several platforms = one program per platform, each in its own Loopster.
- `~/.claude/loopster/` holds only generic machinery. Kit changes reach a platform only when `install.sh` is run for that platform, never while its runner is active, and never overwrite its `RULES.md`, tasks, progress or archive.
- Never stop, edit or upgrade one platform's running Loopster while working on another.

## Loopster status reports (opt-in)

Loopster progress shows only in the session where the user asks for it, never in every session that is open.

- No session reports Loopster progress unasked. Do not arm a monitor when handing a program to Loopster, nor when answering a status question.
- On demand, in any session: run `python3 loopster/status.py` in that repository (same as `loopster/start.sh --table`) and post its tables: steps done and %, progress by expected time, actual vs expected time, pace (expected ÷ actual: % faster or slower), actual vs expected tokens, % of tokens and cost-equivalent per model · effort, the current step, and the remaining steps with projected finish. Kits older than 2.0 have no `status.py`: post `loopster/start.sh --status` and say the table needs the 2.0 kit.
- Short view on demand, in any session: "steps status" → `python3 loopster/status.py --steps` (same as `loopster/start.sh --steps`): steps finished, the running step, the remaining steps; nothing else. "steps watch" → the same short view after every finished step (`loopster-status` skill, one Monitor, same rules as watch mode below). The detailed table and its watch stay available on command.
- Watch mode, only when the user asks in this session ("watch Loopster", `/loopster-status watch`): follow the `loopster-status` skill (`loopster:status` with the plugin). It arms ONE persistent Monitor on that repository's `loopster/loopster.log`, posts the status table after every `step done:` and one line for any other event (escalation, Fable fallback, usage-limit wait, environment fault, stuck or deferred step, stop). It ends when the runner stops with nothing queued (last report says why, ends `No further updates`, TaskStop), or when the user says stop (`/loopster-status stop`, "steps stop"). One watch per repository per session: asking for the other view replaces it.
- Never arm a watch in another session or for another platform. Monitors die with their session; a new session does not re-arm by itself.
- Live dashboard (kit 3.3): "loopster dashboard" → give the user `python3 <repo>/loopster/dashboard.py` with absolute paths, never `~` (kit older than 3.3: `python3 <home>/.claude/loopster/dashboard.py --repo <repo>`), run as the user who owns the repository, in their own terminal: a still screen that redraws every second (program, step, build clocks, expected times, completion; in the configured display zone, `LOOPSTER_TZ`). Only with `--once` inside Claude.
- Every detailed loopster-status report ends with the line `Next: <step id> — <what it does>`; the short view does not (its remaining list starts with the next step).
<!-- loopster:end -->
