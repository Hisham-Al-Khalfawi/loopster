# Parallel steps

Loopster normally runs one step at a time, in the order of the steps file. With parallel steps on, it runs several steps at once when they do not need each other. A program with many independent steps then finishes sooner. This page explains how to turn it on and how the dashboards show several running steps. It also explains how to stop one of them, and what happens when two steps change the same lines.

Before you start: a project with Loopster installed ([Install](install.md)) and steps that say what they need ([Writing phases by hand](writing-programs.md)).

Contents: [How it works](#how-it-works) · [Turn it on](#turn-it-on) · [Which steps may run together](#which-steps-may-run-together) · [See the running steps](#see-the-running-steps) · [The finishing state](#the-finishing-state) · [Kill one running step](#kill-one-running-step) · [Merge conflicts](#merge-conflicts) · [Settings](#settings) · [If something goes wrong](#if-something-goes-wrong)

## How it works

Each running step gets its own **worker**: one AI session with its own copy of the repository. That copy is a git worktree in `loopster/.worktrees/<step id>`, on its own branch `loopster/<step id>`. The worker changes and commits files only in its copy.

When a worker finishes, the runner checks its work and brings the branch into your main branch. Only the runner writes the steps file and the progress file, so two workers never edit them at the same time. Then the runner starts the next step that is ready.

## Turn it on

Set how many steps may run at once (1 to 8). The default is 1, which keeps the old one-at-a-time order.

```bash
python3 loopster/controls.py set LOOPSTER_PARALLEL 3
```

```powershell
py -3 loopster\controls.py set LOOPSTER_PARALLEL 3
```

The new value counts from the next step. On the web dashboard, the same setting is in ⚙ Settings, tab This project. The machine policy can cap the number of workers for the whole computer (`max_active_workers`, see [Controls](controls.md#set-the-machine-policy)). Lowering the number never stops a running step: the extra workers finish first.

More workers use your plan faster. Each one is a full AI session with its own tokens.

## Which steps may run together

A step may run beside others only when its tag lists what it needs. The tag `after:S004,S005` means that this step needs `S004` and `S005` done first. The tag `par` means "this step needs only the nearest earlier step without a tag". A step with neither tag waits until every earlier step is done, and runs alone.

Planning, review, release and record steps never run in parallel. Two steps that change the same file should not run together: make the later one wait for the earlier one. The plan checker warns about such overlaps ([Plan checker](plan-checker.md)). How to choose these tags is in [Writing phases by hand](writing-programs.md).

## See the running steps

Every view shows all the running steps, not only one.

- **Status table** (`python3 loopster/status.py`): a "Running steps" table with one row per worker, each with its own clock.
- **Terminal dashboard**: one line per running step, each with its own clock ([Terminal dashboard](terminal-dashboard.md)).
- **Web dashboard**: one "Running" card per worker, named `w1`, `w2` and so on. The step tree marks every running step.
- **Gantt chart**: one lane per worker, so steps that ran at the same time sit on separate rows.
- **Agent of each attempt**: the step details name the agent and model of every attempt. The mix chart can group the work by agent ([Other AI agents and providers](agents.md)).

## The finishing state

A step can be ticked in the steps file while its worker still runs. The worker is still checking, writing its report and committing. Loopster shows this as **finishing**, with the mark ◐ instead of ▶.

The step counts as done when the worker exits and the runner has brought its work in. You do not need to do anything.

## Kill one running step

On the web dashboard, open 🎛 Controls and choose **Kill now…**. With several running steps, the dialog asks which one to kill; the others keep running. Then choose what happens next:

- **Retry on the same rung**: the step starts again on the same model.
- **Escalate**: the step starts again one rung stronger.
- **Defer the step**: the step is set aside for you and the runner moves on.
- **Stop the runner**: the attempt ends and the runner stops.

Type the step id to confirm. The killed step's unfinished work stays in its worktree for the next attempt. In the terminal it is one command:

```bash
python3 loopster/controls.py kill --mode retry --step S012
```

```powershell
py -3 loopster\controls.py kill --mode retry --step S012
```

## Merge conflicts

Sometimes two steps change the same lines, and the runner cannot bring the second branch in. This is a **merge conflict**. The runner does not guess. It keeps that branch as `loopster/conflict/<step id>` and adds a note under the step. Then it runs the step again, alone, on the main branch, after the others.

The log gets a line `merge conflict: <step id> — <files>; re-queued to run alone`. The `merge_conflict` notification event tells you, if you turned it on ([Notifications](notifications.md)). You can delete the kept branch once the step is done.

## Settings

| Setting | Default | What it does |
|---|---|---|
| `LOOPSTER_PARALLEL` | `1` | How many steps may run at once, 1 to 8. |
| `LOOPSTER_WORKTREE_KEEP` | off | Keep a step's worktree and branch after its work is brought in (for checking by hand). |
| `max_active_workers` (machine policy) | none | The most workers on this computer, across every project. |

Every setting, with its range and where it is stored, is in [Controls](controls.md).

## If something goes wrong

- **Only one step runs.** The next steps have no `after:` or `par` tag, so each one waits for all earlier steps. Or a planning or review step is next: it always runs alone.
- **Steps run together but should not.** Add the earlier step to the later step's `after:` list.
- **A step keeps meeting merge conflicts.** It now runs alone; if two later steps share files, make one wait for the other.
- **Disk space.** Every worktree is a full copy of your files. Lower `LOOPSTER_PARALLEL` on a small disk.

Next: [Notifications](notifications.md) · [Writing phases by hand](writing-programs.md) · [Documentation home](README.md)
