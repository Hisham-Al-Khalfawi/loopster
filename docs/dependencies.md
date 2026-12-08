# Step order, blocked steps and problems

Loopster runs the steps of a phase in order. Some steps need others done first; many do not. When you tell Loopster which steps need which, it can keep working when one step has a problem only that step has. It sets that step aside and runs the steps that do not need it. This page explains how that works, how to see what is wrong, and what you can do about it.

Before you start: a project with Loopster installed ([Install](install.md)) and a phase to run ([Writing phases by hand](writing-programs.md)).

Contents: [Dependencies](#dependencies) · [Deferred steps](#deferred-steps) · [Blocked steps](#blocked-steps) · [Skip ahead](#skip-ahead) · [Parked work](#parked-work) · [Problems in the terminal](#problems-in-the-terminal) · [Problems on the web page](#problems-on-the-web-page) · [What you can do](#what-you-can-do) · [The dependency map](#the-dependency-map) · [Settings](#settings) · [If something goes wrong](#if-something-goes-wrong)

## Dependencies

"Step A depends on step B" means B must be done before A may start. A step can only depend on steps above it in the steps file, so the order can never go round in a circle.

You say what a step needs in its tag, the `{…}` part of the step line:

| Tag | What the step waits for |
|---|---|
| `after:S004,S005` | `S004` and `S005`, and the nearest earlier step without a tag. |
| `par` | Only the nearest earlier step without a tag. |
| neither | Every step above it. Every step below it waits for it too. |

A step with neither tag is a **barrier**: nothing passes it. Review, release, install and record steps, and steps that add new steps, stay barriers on purpose. A stage gate (a step that asks you questions) holds only the steps its questions affect.

A small example:

```text
- [ ] **S001** {rung:sonnet-medium est:8m tok:2M} Add the order table. …
- [ ] **S002** {rung:sonnet-medium est:8m tok:2M after:S001} Add the CSV writer. …
- [ ] **S003** {rung:sonnet-medium est:6m tok:1M par} Add the export button text. …
- [ ] **S004** {rung:opus-medium est:10m tok:3M} Review the export. …
```

`S002` needs `S001`. `S003` needs nothing in this phase. It may run before them or beside them. `S004` has no tag: it waits for all three, and nothing after it starts before it is done.

When a step gets stuck, Loopster adds a diagnose step (`S002dx`) in front of it. The diagnose step gets the same needs as the step it diagnoses. Older steps files may have `  - Dependents: S005,S006` lines under a step; they still work and add those steps as dependents.

How to choose these tags when you write a phase is in [Writing phases by hand](writing-programs.md#step-order-and-after).

## Deferred steps

A **deferred** step is set aside for you to look at later: its box shows `- [~]`. A deferred step holds back every step that depends on it. When you defer a step yourself, Loopster defers the steps that depend on it too, and lists them in the owner queue. `undefer` brings the step and those dependents back.

```bash
python3 loopster/controls.py request defer --step S015 --reason "needs a decision"
python3 loopster/controls.py request undefer --step S015
```

```powershell
py -3 loopster\controls.py request defer --step S015 --reason "needs a decision"
py -3 loopster\controls.py request undefer --step S015
```

## Blocked steps

A step is **blocked** when it has a problem only that step has, and the problem lasts. For example, a service the step needs does not answer, or a credential is missing. Or the step waits for you to do something: an owner action, or a missing prerequisite in its `needs:`.

Loopster keeps a clock for each step. The clock runs while the runner waits on a problem of that step. When the clock reaches `LOOPSTER_BLOCK_AFTER` (default 5 minutes), the step is blocked. A step that waits for you (an owner action) is blocked at once.

These never count, so they never block a step:

- a lost connection, a problem with the Claude service, or a full disk: nothing on the computer can work, so Loopster waits;
- a usage-limit wait;
- a step that waits for its own background job (a long build or test run): it is making progress;
- a slow worker that is still running.

One problem blocks at most one step. If the next step hits the same problem, Loopster does not block that one too; it waits.

A blocked step is checked again after every finished step, and on its own schedule: after 1 minute, then 2, 4 … minutes. The check runs the test command the step left (its probe). When the check passes, the step is unblocked and runs next.

## Skip ahead

While a step is blocked, Loopster runs the next step that depends on nothing unfinished: no blocked step, no deferred step, no step that is not done yet. The log says `skip ahead: S003 (S001 blocked; held up: S002)`.

- When only blocked steps and the steps that need them are left, Loopster waits and checks them again.
- Loopster never moves on to the next phase while a step of this phase is blocked.
- With parallel steps on ([Parallel steps](parallel.md)), the other workers keep going; a blocked step only frees its own worker.
- Set `LOOPSTER_BLOCK_AFTER=0` to turn it off. Loopster then waits on the step with the problem, as before.

## Parked work

When Loopster sets a step aside, it keeps the files that step had changed. It saves them on a git branch `loopster/parked/<step id>` and puts your working tree back as it was. The next step starts on a clean tree.

Only the step's own files go on that branch. Files you changed yourself, files that were changed before the step began, and Loopster's own files stay where they are.

When the step runs again, its files come back. If they no longer fit (the same lines changed in the meantime), Loopster keeps the branch, starts the step clean and puts a note under it. You can then compare the saved work yourself:

```bash
git branch --list 'loopster/parked/*'
git log -1 --stat loopster/parked/S007
git diff HEAD loopster/parked/S007
```

```powershell
git branch --list 'loopster/parked/*'
git log -1 --stat loopster/parked/S007
git diff HEAD loopster/parked/S007
```

A branch whose files came back is removed when the step is done.

## Problems in the terminal

The status views show a **Problems** section at the top, only when something is wrong. Red means Loopster cannot go on with that part on its own; amber means it can, but you may want to look; info is for your interest.

| Problem | Colour |
|---|---|
| Blocked, Waiting on blocked steps, Connection lost, Environment fault, Stuck, Sign-in expiring | red |
| Usage-limit wait, Being diagnosed, Deferred, Killed or crashed, Merge conflict, Questions waiting, Looping | amber |
| Escalated (a retry on a stronger model) | info |

Step rows carry labels: `[blocked, parked]`, `[held up by S010]`, `[deferred]`, `[diagnosing]`, `[stuck]`. The current-step row says "skip ahead" when the step runs ahead of a blocked one.

```bash
loopster problems             # the problems of this project, with the command for each fix
loopster problems --json
loopster deps                 # the steps and what they depend on, with their states
loopster deps --step S007     # what S007 needs and what needs S007
loopster deps --program my-phase --depth 3
```

```powershell
loopster problems
loopster problems --json
loopster deps
loopster deps --step S007
loopster deps --program my-phase --depth 3
```

Where to find the `loopster` command is in [The loopster command](loopster-cli.md). The `steps status` view and the status table show the same Problems section. The terminal dashboard shows one problems line ([Terminal dashboard](terminal-dashboard.md)).

![loopster problems in a terminal: two blocked steps, a deferred step and a stage gate waiting for answers, each with since when, the reason, the steps it holds up and the commands that retry, resolve or defer it.](images/cli-problems.png)

## Problems on the web page

- A **banner** at the top names the worst problem.
- The **Problems** panel lists every problem with its reason, since when, the next check, the steps it holds up, and buttons for the fixes.
- Step rows show the same labels as the terminal.
- Step details show **Depends on** and **Holds up**, and the step's problem cards.
- On the overview of all projects, each project card shows its number of problems. Click it for a read-only list.

Problems never show secrets or the probe's output.

![The problems banner at the top of the page and the Problems panel open over it: cards for two blocked steps, a deferred step and a stage gate waiting for answers, each with its reason, the steps it holds up and buttons such as Retry now and Mark resolved.](images/web-problems.png)

## What you can do

| Action | What it does | When |
|---|---|---|
| `retry-now` | Checks a blocked step now instead of at its next check. Without `--step`: every blocked step, or the step the runner waits on. | You fixed what blocked it. |
| `resolve` | Marks the problem fixed: the step runs next, without a check. | You fixed it and the check cannot tell. |
| `skip` | Sets a pending step aside now, as if it had been blocked. Needs a reason. | A step cannot run yet and you do not want to wait. |
| `defer` / `undefer` | Sets a step and its dependents aside for later, or brings them back. | A step needs a decision. |
| `note` | Adds a note under the step for its next attempt. | You want to tell the step something. |

```bash
python3 loopster/controls.py request retry-now --step S007
python3 loopster/controls.py request resolve --step S007
python3 loopster/controls.py request skip --step S007 --reason "server down"
```

```powershell
py -3 loopster\controls.py request retry-now --step S007
py -3 loopster\controls.py request resolve --step S007
py -3 loopster\controls.py request skip --step S007 --reason "server down"
```

The runner applies them, also while it waits. `resolve` with no runner active applies at once. On the web page, the same actions are buttons in the Problems panel and in step details. You can also plan them for later: `schedule add retry-now|resolve|skip <time> --step <id>` ([Scheduled controls](scheduled-controls.md)).

Loopster refuses an action that cannot work. `retry-now` and `resolve` need a blocked step. `skip` is refused for a step that is already blocked, done, deferred or running (kill it first). It is also refused when skip ahead is off (`LOOPSTER_BLOCK_AFTER=0`).

On the web page, each action needs its permission: `request.retry-now`, `request.resolve`, `request.skip`, `request.defer`. The `operator` preset includes `request.retry-now` ([Tokens and permissions](tokens.md)).

## The dependency map

The **Dependencies** button opens a map of the steps and the lines between them. You find it in the top bar, in the program panel, and as **Show in map** in step details.

- **Scope**: Project (every phase as a lane, queued ones too), Phase, Topic, or Step (one step with everything it needs and everything that needs it).
- **Colours** show each step's state. A letter shows it too, for those who do not see colour: ✓ done, D deferred, R running, S stuck, P parked, B blocked, → ready, and plain for waiting. The chain a blocked step holds up is highlighted.
- Click a step to open its details. **Hide done** hides finished steps. Search with the box or `/`.
- Keys: arrows move between steps, Enter opens one, `+` and `-` zoom, `0` fits the map to the window, Esc clears the search and then closes. Drag to pan.
- **List** shows the same as a table: step, title, topic, state, depends on, holds up, problem.
- **Export SVG** saves a picture; **Export CSV** saves the table.

![The dependency map with Project scope and done steps hidden: one lane per phase, topic colours in the legend, a blocked step and a parked step in red, and the steps they hold up drawn with dashed outlines.](images/web-depmap.png)

## Settings

| Setting | Default | What it does |
|---|---|---|
| `LOOPSTER_BLOCK_AFTER` | `5m` | How long Loopster waits on a step with a problem only it has before it sets the step aside. `0` = always wait. From 5 seconds to 24 hours. |

Change it with `python3 loopster/controls.py set LOOPSTER_BLOCK_AFTER 15m` (`py -3 loopster\controls.py …` in PowerShell) or in ⚙ Settings on the web page ([Controls](controls.md)).

Notifications and browser alerts have events for this too: blocked, waiting on blocked steps, unblocked and skip ahead ([Notifications](notifications.md)).

## If something goes wrong

- **A step never skips ahead.** Every later step depends on it: it, or a step between, has no `after:` or `par`. Run `loopster deps --step <id>` to see what holds them up, and give the later steps the tags they need.
- **Loopster waits and nothing runs.** Only blocked steps and their dependents are left. Fix the problem, then `request retry-now`.
- **A step came back without its work.** Its parked files no longer fit. Compare `loopster/parked/<id>` with your tree, as shown above.
- **`skip` is refused with "skip-ahead is off".** Set `LOOPSTER_BLOCK_AFTER` above 0.
