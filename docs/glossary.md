# Glossary

This page defines every term the Loopster documentation uses, with the name the code and file names use where it differs. The docs use the words on the left; the code, settings and some messages use the words in the "In the code" column.

Before you start: nothing. Read [Concepts](concepts.md) for how the pieces work together.

## Terms

| Term | Meaning | In the code |
|---|---|---|
| **Project** | One git repository with its own loop in a `loop/` folder. Every project has its own runner, steps, queue and log; loops are never shared. | *platform* |
| **Phase** | One list of steps with a goal, for example "add CSV export". The running one is `loop/TASKS.md`; others wait in the queue. | *program* |
| **Topic** | A `## ` section of a phase that groups related steps (`## T1 — Export`). | section |
| **Step** | One checkbox line in `loop/TASKS.md`, about 15 minutes of work, with a tag and a `Verify:` clause. Its id is `S` and digits (`S004`); inserted steps add letters or digits (`S004a`). | step |
| **Tag** | The `{rung:… est:… tok:…}` part of a step line: which rung runs it, its expected minutes and tokens. | step tag |
| **Verify clause** | The end of a step line, after `Verify:`: the commands that prove the step is done. | `Verify:` |
| **Rung** | A model and an effort level, written `model-effort`, for example `sonnet-high`. | rung |
| **Ladder** | The rungs in order from cheapest to strongest (`haiku-low` … `fable-high`), set in `loop/models.conf`. A failed attempt is retried one rung up. | `LOOP_LADDER` |
| **Escalation** | Retrying a failed or stalled step one rung stronger. | escalation |
| **Runner** | The long-running script that works through the steps: `loop/run_loop.sh` (Linux, macOS) or `loop\run_loop.ps1` (Windows), started by `loop/start.sh` / `loop\start.ps1`. | runner |
| **Worker** | One fresh, non-interactive Claude Code session (`claude -p`) that does exactly one step and exits. | worker session |
| **Attempt** | One worker's try at a step. A step can take several attempts. | attempt |
| **Note** | An indented `  - Note from <id>: …` line under a later step, written by a worker (or you) to tell that step something it must know. A note wins over the step's wording. | `Note from` |
| **Diagnose step** | A step `<id>dx` that the runner inserts before a step that failed three times; it finds the cause and buys one more attempt. | dx step |
| **Deferred step** | A step the runner skipped after it stayed stuck; it waits in the owner queue for you. | deferred |
| **Owner queue** | The file of things that wait for you: decisions a worker took on your behalf, credentials, deferred steps. Default `loop/OWNER_QUEUE.md`. | `LOOP_OWNER_QUEUE` |
| **Queue** | Phases waiting to run after the current one, in `loop/queue/`. | queue |
| **Archive** | Finished phases with their progress logs, in `loop/archive/<phase>/`. | archive |
| **Progress log** | `loop/PROGRESS.md`: one entry per attempt (done, incomplete, waiting, environment fault, stuck). | `PROGRESS.md` |
| **Build** | Several phases whose names share a prefix (`shop-`), counted together on the dashboards. | build prefix |
| **Environment fault** | A broken environment (service down, full disk, no network) that the runner waits out with back-off instead of failing the step. | `ENV_FAULT` |
| **Probe** | A command in an environment-fault entry that exits 0 once the fault is gone. | `- Probe:` |
| **Usage limit** | Your Claude plan's 5-hour or weekly limit; the runner waits for the reset. | limit wait |
| **Stop flag** | Set by `loop/start.sh --stop`: the runner ends after the current step and nothing restarts it until a plain start clears it. | `.git/loop-stop` |
| **Watchdog** | The script autostart runs at boot and every 5 minutes; it starts the runner when work is waiting and no stop flag is set. | `watchdog.sh` / `watchdog.ps1` |
| **Calibration** | Measured minutes, tokens and turns per rung from finished steps, used to write `est:` and `tok:`. | `status.py --calibration` |
| **Metrics** | One line per attempt in `loop/metrics.jsonl` (rung, time, tokens, result); the dashboards read it. | metrics |
| **Cost-equivalent** | What the tokens would cost at API prices. On a subscription plan you do not pay it; it compares rungs. | cost-eq. |
| **Sandbox** | Confinement of workers (`LOOP_SANDBOX`: `off`, `repo`, `strict`, `process`, `container`). | sandbox mode |
| **Verification** | The runner re-checking a step's `Verify:` clause after the worker ticked it (`LOOP_VERIFY`). | runner verification |
| **Plan checker** | The check every new phase passes before it is installed or queued; errors block it. | `plan_lint` |
| **Undo** | Reverting a done step's commits and putting the step back in the list. | `undo-step` |
| **Controls** | The loop's settings and runner requests, shown and changed with `loop/controls.py` or the web dashboard's Controls drawer. | controls |
| **Request** | An action queued for the runner (stop, pause, kill, requeue, undo, upgrade); the runner carries it out at a safe point. | request |
| **Kit home** | The folder setup installs Loopster into, `~/.claude/loop-kit/` by default (`LOOP_KIT_HOME`). | `<kit home>` |
| **Kit** | Loopster's scripts as installed: the machine-wide copy in the kit home and each project's `loop/` copy. | loop kit |

Next: [Concepts](concepts.md) · [Writing phases](writing-programs.md) · [Documentation home](README.md)
