# Glossary

This page defines every term the Loopster documentation uses, with the name the code and file names use where it differs. The docs use the words on the left; the code, settings and some messages use the words in the "In the code" column.

Before you start: nothing. Read [Concepts](concepts.md) for how the pieces work together.

## Terms

| Term | Meaning | In the code |
|---|---|---|
| **Project** | One git repository with its own Loopster in a `loopster/` folder. Every project has its own runner, steps, queue and log; nothing is shared. | *platform* |
| **Phase** | One list of steps with a goal, for example "add CSV export". The running one is `loopster/TASKS.md`; others wait in the queue. | *program* |
| **Topic** | A `## ` section of a phase that groups related steps (`## T1 — Export`). | section |
| **Step** | One checkbox line in `loopster/TASKS.md`, about 15 minutes of work, with a tag and a `Verify:` clause. Its id is `S` and digits (`S004`); inserted steps add letters or digits (`S004a`). | step |
| **Tag** | The `{rung:… est:… tok:…}` (or `{tier:… est:… tok:…}`) part of a step line: which rung or tier runs it, its expected minutes and tokens. | step tag |
| **Verify clause** | The end of a step line, after `Verify:`: the commands that prove the step is done. | `Verify:` |
| **Rung** | A model and an effort level, written `model-effort`, for example `sonnet-high`. | rung |
| **Effort** | How much the model may think before it answers: `none`, `low`, `medium`, `high` or `xhigh`. Every agent uses the same words. See [Other AI agents](agents.md#the-effort-scale). | effort |
| **Tier** | How strong a step needs to be, from `t1` (a recipe) to `t6` (the hardest). The tier map in `loopster/tiers.conf` says which agents and models run each tier. | tier |
| **Agent** | The program that does a step: Claude Code by default, or Codex CLI, Gemini CLI, Qwen Code or one you define. | agent |
| **Provider** | The company or server that runs the model and bills for it, such as `claude`, `openai`, `google`, `qwen`, `deepseek`, `openrouter` or `local`. | provider |
| **Vendor** | The company behind an agent. When a tier lists several vendors, `LOOPSTER_VENDOR_POLICY` says where a retry goes. | vendor |
| **Ladder** | The rungs in order from cheapest to strongest (`haiku-low` … `fable-high`), set in `loopster/models.conf`. A failed attempt is retried one rung up. | `LOOPSTER_LADDER` |
| **Escalation** | Retrying a failed or stalled step one rung stronger. | escalation |
| **Runner** | The long-running script that works through the steps: `loopster/runner.sh` (Linux, macOS) or `loopster\runner.ps1` (Windows), started by `loopster/start.sh` / `loopster\start.ps1`. | runner |
| **Worker** | One fresh, non-interactive session of a coding agent (by default Claude Code, `claude -p`) that does exactly one step and exits. | worker session |
| **Attempt** | One worker's try at a step. A step can take several attempts. | attempt |
| **Note** | An indented `  - Note from <id>: …` line under a later step, written by a worker (or you) to tell that step something it must know. A note wins over the step's wording. | `Note from` |
| **Diagnose step** | A step `<id>dx` that the runner inserts before a step that failed three times; it finds the cause and buys one more attempt. | dx step |
| **Deferred step** | A step the runner skipped after it stayed stuck; it waits in the owner queue for you. | deferred |
| **Owner queue** | The file of things that wait for you: decisions a worker took on your behalf, credentials, deferred steps. Default `loopster/OWNER_QUEUE.md`. | `LOOPSTER_OWNER_QUEUE` |
| **Queue** | Phases waiting to run after the current one, in `loopster/queue/`. | queue |
| **Adoption** | What Loopster does at a phase start for an older project or a phase written without a brief: it runs a `knowledge-files` phase first when knowledge files are missing, and adds a brief-writing step `S000b` to a phase of 10 or more open steps. Setting `LOOPSTER_ADOPT` (`off` turns it off). [More](concepts.md#older-projects-are-adopted-automatically) | `adopt.py` |
| **Knowledge files** | Three files in `loopster/knowledge/` that describe the project for every worker: `map.md` (modules and entry points), `facts.md` (stack, commands, settings) and `contracts.md` (routes, data, file formats). | knowledge |
| **Brief** | A short summary of one phase for its workers: shared rules and one section per topic, with the files each topic needs. It lives in `loopster/briefs/`. | brief |
| **Archive** | Finished phases with their progress logs, in `loopster/archive/<phase>/`. | archive |
| **Progress log** | `loopster/PROGRESS.md`: one entry per attempt (done, incomplete, waiting, environment fault, stuck). | `PROGRESS.md` |
| **Build** | Several phases whose names share a prefix (`shop-`), counted together on the dashboards. | build prefix |
| **Environment fault** | A broken environment (service down, full disk, no network) that the runner waits out with back-off instead of failing the step. | `ENV_FAULT` |
| **Probe** | A command in an environment-fault entry that exits 0 once the fault is gone. | `- Probe:` |
| **Usage limit** | Your Claude plan's 5-hour or weekly limit; the runner waits for the reset. | limit wait |
| **Stop flag** | Set by `loopster/start.sh --stop`: the runner ends after the current step and nothing restarts it until a plain start clears it. | `.git/loop-stop` |
| **Watchdog** | The script autostart runs at boot and every 5 minutes; it starts the runner when work is waiting and no stop flag is set. | `watchdog.sh` / `watchdog.ps1` |
| **Calibration** | Measured minutes, tokens and turns per rung from finished steps, used to write `est:` and `tok:`. | `status.py --calibration` |
| **Metrics** | One line per attempt in `loopster/metrics.jsonl` (rung, time, tokens, result); the dashboards read it. | metrics |
| **Cost-equivalent** | What the tokens would cost at API prices. On a subscription plan you do not pay it; it compares rungs. See [Costs and prices](costs.md). | cost-eq. |
| **Sandbox** | Confinement of workers (`LOOPSTER_SANDBOX`: `off`, `repo`, `strict`, `process`, `container`). | sandbox mode |
| **Verification** | The runner re-checking a step's `Verify:` clause after the worker ticked it (`LOOPSTER_VERIFY`). | runner verification |
| **Plan checker** | The check every new phase passes before it is installed or queued; errors block it. | `plan_lint` |
| **Undo** | Reverting a done step's commits and putting the step back in the list. | `undo-step` |
| **Controls** | A project's Loopster settings and runner requests, shown and changed with `loopster/controls.py` or the web dashboard's Controls drawer. | controls |
| **Request** | An action queued for the runner (stop, pause, kill, requeue, undo, upgrade); the runner carries it out at a safe point. | request |
| **Kit home** | The folder setup installs Loopster into, `~/.claude/loopster/` by default (`LOOPSTER_HOME`). | `<kit home>` |
| **Kit** | Loopster's scripts as installed: the machine-wide copy in the kit home and each project's `loopster/` copy. | kit |
| **Dependency** | A step that must be done before another one can start, written `after:S003,S004` in the later step's tag. See [Step order](dependencies.md#dependencies). | `after:` |
| **Blocked step** | A step set aside because it has a problem only it has (a service down, a missing credential, an owner action). Loopster runs other steps meanwhile. See [Blocked steps](dependencies.md#blocked-steps). | `BLOCKED` |
| **Skip ahead** | Running a later step that depends on nothing unfinished while an earlier step is blocked. | skip ahead |
| **Parked work** | The changed files of a blocked step, saved on a git branch `loopster/parked/<step id>` and brought back when the step runs again. | parked branch |
| **Problem** | Something that keeps a step from going on (blocked, deferred, waiting for you, looping), shown by `loopster problems` and on the web page. | problems |
| **Dependency map** | A drawing of which steps wait for which, on the web page. | dependency map |
| **Stage gate** | The first step of a topic, tagged `{gate}`, that holds that topic's planning questions until Loopster reaches it. See [Stage gates](writing-programs.md#stage-gates). | `{gate}` |
| **Owner action** | Something only you can do (install a package, sign in, give a credential), recorded by a worker so Loopster can go on with other steps. See [Owner actions](writing-programs.md#when-a-step-needs-you-owner-actions). | `- Kind: owner` |
| **Parallel steps** | Independent steps run at the same time, each in its own git worktree. See [Parallel steps](parallel.md). | parallel mode |
| **Automatic (steps at once)** | Loopster itself decides how many steps run at once, from the memory, processors and disk space that are free at that moment. See [How many run at once](parallel.md#how-many-run-at-once). | `LOOPSTER_PARALLEL=auto` |
| **Heavy job** | A big command, such as a full test run or a build, that waits until the computer has room for it. `shared` jobs run side by side, `solo` jobs one at a time per project. See [Heavy jobs](heavy-jobs.md). | `loopster/heavy.sh` |
| **Fallback** | Moving a step to another agent or provider when your Claude plan's usage limit is reached. See [When Claude hits a usage limit](agents.md#when-claude-hits-a-usage-limit). | limit fallback |
| **Provider badge** | The small mark on a step that says which AI did it, when a project uses more than one. See [Overview](overview.md#which-ai-did-each-step). | provider badge |
| **Overview** | The web page with every project, server, account, model and person on one page. See [Overview](overview.md). | overview |
| **Hub** | A web dashboard that also shows the projects of your other computers, over SSH. See [The hub](hub.md). | hub |
| **Admin token** | The web dashboard's main token: it can do everything, including managing other tokens. See [Tokens](tokens.md). | web token |
| **Scoped token** | A token that holds only the permissions you choose, with an optional expiry. | scoped token |
| **Permission** | One thing a token may do on the web dashboard, such as pausing a runner; each has a risk level. Presets are ready-made sets of permissions. | permission |
| **Read-only mode** | A web dashboard started with `--read-only`: it serves no route that changes anything. | `--read-only` |
| **Account** | One Claude account that Loopster can use; a computer can have several. See [Accounts and sessions](sessions.md). | `CLAUDE_CONFIG_DIR` |
| **Session** | One Claude Code session: a Loopster worker, a background or cloud session, or one in a terminal. | session |
| **Person** | Who queued a phase or step, shown on the Overview and in step details. | `Queued-by:` |
| **Scheduled control** | A pause, stop, resume or start that happens later, at a time or after a step. See [Scheduled controls](scheduled-controls.md). | schedule rule |
| **Chat** | One message sent to running work: the next step, a background, cloud or terminal session. See [Chat](chat.md). | chat |
| **Notification** | A message about an event (step done, stuck, limit) sent by ntfy, Telegram, e-mail, desktop or webhook. See [Notifications](notifications.md). | notify channel |
| **Template** | A ready-made phase with a few values to fill in. See [Templates](templates.md). | template |
| **Program editor** | The web page where you write, reorder and submit a phase; an unsent phase there is a **draft**. See [Program editor](program-editor.md). | editor, draft |
| **Live screen** | The web view of what the running worker is doing right now. See [Live screen](web-dashboard.md#live-screen). | live view |
| **Learned pitfall** | A mistake earlier attempts made more than once, with what worked instead, written into the knowledge files for later workers. See [Learned pitfalls](briefs-and-knowledge.md#learned-pitfalls). | `k-pit-…` |
| **Anchor** | The label of one knowledge-file entry, such as `k-commands-tests`; a brief points to an entry by its anchor. | `{#k-…}` |
| **Fingerprint** | A short code computed from a file's text, kept beside each source of a brief or knowledge entry, so any change to the file shows. | hash |
| **Stale** | A brief or knowledge entry whose source files changed since it was written. The changed lines win over it until it is refreshed. | stale |
| **Turn** | One reply of a worker. | turn |
| **Reading / working** | A turn is reading when every tool it uses only reads (a file read, a search, `git log`); every other turn is working. See [Reading and working time](concepts.md#reading-and-working-time). | read / work |
| **Orientation** | The start of an attempt, before the worker first changes anything. | orientation |
| **Repeat guard** | The check that notices a worker going round in circles inside one attempt and gives it one short note. See [The repeat guard](concepts.md#the-repeat-guard). | `LOOPSTER_GUARD` |
| **Looping** | An attempt in which the repeat guard fired again after its note; the step shows the problem "Looping". | looping |

Next: [Concepts](concepts.md) · [Writing phases](writing-programs.md) · [Documentation home](README.md)
