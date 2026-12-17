# Parallel steps

Steps that do not need each other can run at the same time. A phase with many independent steps then finishes sooner. Loopster decides by itself how many fit: before each step it looks at your computer and starts another one only when there is room.

This page explains what Loopster looks at, where you see its decision, and how to set your own number. It also covers stopping one of several steps, and what happens when two steps change the same lines.

Before you start: a project with Loopster installed ([Install](install.md)) and steps that say what they need ([Writing phases by hand](writing-programs.md)).

Contents: [How it works](#how-it-works) · [How many run at once](#how-many-run-at-once) · [See how many fit and why no more](#see-how-many-fit-and-why-no-more) · [Set your own number](#set-your-own-number) · [Plan usage](#plan-usage) · [Which steps may run together](#which-steps-may-run-together) · [See the running steps](#see-the-running-steps) · [The finishing state](#the-finishing-state) · [Kill one running step](#kill-one-running-step) · [Merge conflicts](#merge-conflicts) · [Settings](#settings) · [If something goes wrong](#if-something-goes-wrong)

## How it works

Each running step gets its own **worker**: one AI session that does one step. When two or more steps run side by side, each worker also gets its own copy of the repository. That copy is a git worktree in `loopster/.worktrees/<step id>`, on its own branch `loopster/<step id>`. The worker changes and commits files only in its copy.

When a worker finishes, the runner checks its work and brings the branch into your main branch. Only the runner writes the steps file and the progress file, so two workers never edit them at the same time. Then the runner starts the next step that is ready.

When only one step is ready, it runs in your project folder itself, without a copy.

## How many run at once

You do not have to set anything. The setting is **automatic** from version 4.13 on, and there is no fixed highest number. Before each new step, Loopster checks:

- **Memory.** Is enough free for one more step? Loopster also counts the memory that running work will still need, because a test run starts small and grows.
- **Processors.** When they are already fully busy, no new step starts.
- **Disk space.** Each copy of the repository needs room.
- **Heavy jobs.** When a big job such as a test run waits for room, no new step starts before it ([Heavy jobs](heavy-jobs.md)).
- **Your limits.** Your own number, and the limits for the whole computer.

Part of the memory always stays free for you: 20 % of it, at least 1 GB and at most 8 GB. All Loopster projects on the computer share one list of running work, so two projects never count the same free memory.

Three things always hold:

- Loopster never stops or pauses a running step because the computer got busy. It only waits before it starts the next one.
- Each project can always run one step, however busy the computer is. Only a limit you set for the whole computer can make it wait.
- If Loopster cannot read the computer's figures, it runs one step at a time.

**After an upgrade.** A project that never had its own number becomes automatic. The installer says so once:

```text
Steps that do not depend on each other now run side by side when this computer has room. To keep one at a time: python3 loopster/controls.py set LOOPSTER_PARALLEL 1
```

A project that already had its own number keeps it.

## See how many fit and why no more

Ask at any time, in the project folder:

```bash
loopster capacity
```

```powershell
loopster capacity
```

What you see (the numbers are an example):

```text
Steps: 6 more fit now, then memory allows no more.
Heavy jobs: 1 more fits now, then memory allows no more.
Memory: 7.8 GB free of 15.1 GB. 3.0 GB stay free, 1.8 GB are set aside for running jobs.
Processors: 8, load 2.0 (no new start from 10), CPU pressure 12 % (no new start from 60 %).
Running: 6 steps, 0 heavy jobs. Waiting: none.
```

**Load** says how much work the processors have. **CPU pressure** (Linux) is the share of time in which work waits for a processor.

The same answer is in these places:

- **Status table** and **terminal dashboard**: a line such as "Steps at once: automatic · 5 running, 3 more fit now, then memory allows no more".
- **Web dashboard**: the same line on the **Runner** card. It is checked every 30 seconds, so right after a start it can still say "none running".
- **The log** (`loopster/loopster.log`): one line each time the number or the reason changes.
- **`loopster doctor`**: the `parallel steps` line. It speaks for the whole computer and does not know your project's own number, so it can name more steps than the status table.

The reason at the end of the line tells you what holds back the next step:

| Reason | What it means | What you can do |
|---|---|---|
| memory allows no more | One more step or job would use memory that should stay free. | Close programs you do not need, or wait. |
| memory is running short | Programs already wait for memory. | Close programs you do not need. |
| the processors are busy | All processors are in use, perhaps by a program outside Loopster. | Wait, or end the busy program. |
| disk space allows no more | Another copy of the repository does not fit. | Free some disk space. |
| heavy jobs are waiting for room | A test run or a build waits and goes first. | Nothing; steps go on after it starts. |
| an earlier job goes first | A heavy job has waited longer and gets the next place. | Nothing. |
| your setting allows no more | Your own number is reached. | Raise it, or choose automatic. |
| the machine policy allows no more | The limit for the whole computer is reached. | Raise `max_active_workers`. |
| this computer's figures cannot be read | Loopster cannot see the free memory, so it runs one step at a time. | Run `loopster doctor` and report the problem. |

## Set your own number

1. Choose a number from 1 to 64, or `auto`.
2. Run one of these commands in the project folder:

```bash
python3 loopster/controls.py set LOOPSTER_PARALLEL 3      # at most 3 at once
python3 loopster/controls.py set LOOPSTER_PARALLEL 1      # one at a time
python3 loopster/controls.py set LOOPSTER_PARALLEL auto   # as many as fit
```

```powershell
py -3 loopster\controls.py set LOOPSTER_PARALLEL 3      # at most 3 at once
py -3 loopster\controls.py set LOOPSTER_PARALLEL 1      # one at a time
py -3 loopster\controls.py set LOOPSTER_PARALLEL auto   # as many as fit
```

What you see: the status table now says "Steps at once: at most 3". With 1 the line is gone, and the steps run one after the other in the order of the steps file.

On the web dashboard, open **🎛 Controls** and find the panel **Steps at once** below the runner. Choose **Automatic** or **A number**.

Your number is the most, not a promise. The computer is still checked, so fewer steps run when there is no room. A lower number never stops a running step: the extra ones finish first.

**For the whole computer.** These limits hold for every project together. Set them in **⚙ Settings › Machine** or with a command ([Room for steps and heavy jobs](configuration.md#room-for-steps-and-heavy-jobs)):

```bash
python3 loopster/controls.py policy set max_active_workers 4
```

```powershell
py -3 loopster\controls.py policy set max_active_workers 4
```

## Plan usage

More steps at once use your plan allowance faster. Each step is a full AI session with its own tokens. The steps cost about the same as one after the other, but the usage comes in a shorter time. You can then reach the 5-hour or weekly limit of your plan sooner.

Loopster does not choose fewer steps to save your allowance. The **plan guard** does that: it starts no new step once you have used a share of your plan that you choose. Running steps finish. It is off until you set it. This example keeps 20 % of each 5-hour window for your own work:

```bash
python3 loopster/controls.py set LOOPSTER_GUARD_5H 80
```

```powershell
py -3 loopster\controls.py set LOOPSTER_GUARD_5H 80
```

`LOOPSTER_GUARD_WEEKLY` does the same for the week. With many steps at once, choose a lower value: the steps that already run still use some of your plan after the guard closes. Both are explained in [Controls](controls.md#settings).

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
| `LOOPSTER_PARALLEL` | `auto` | How many steps may run at once: `auto` (as many as fit) or a number up to 64. `1` runs one after the other. |
| `LOOPSTER_WORKTREE_KEEP` | off | Keep a step's worktree and branch after its work is brought in (for checking by hand). |
| `max_active_workers` (machine policy) | none | The most workers on this computer, across every project. |
| `keep_free_memory_gb` (machine policy) | 20 % of the memory, at least 1 GB and at most 8 GB | How much memory always stays free. |
| `start_max_load_per_cpu` (machine policy) | `1.25` | How busy the processors may be before no new step starts. |

Every setting, with its range and where it is stored, is in [Controls](controls.md).

## If something goes wrong

- **Only one step runs.** Run `loopster capacity`: it says whether the computer has room. If it has, the next steps have no `after:` or `par` tag, so each one waits for all earlier steps. Or a planning or review step is next: it always runs alone.
- **Steps run together but should not.** Add the earlier step to the later step's `after:` list.
- **A step keeps meeting merge conflicts.** It now runs alone; if two later steps share files, make one wait for the other.
- **Disk space.** Every worktree is a full copy of your files. Loopster starts no step whose copy does not fit. Set a lower number if you want to keep more of the disk free.
- **The computer feels slow.** Keep more memory free or lower the load level ([Room for steps and heavy jobs](configuration.md#room-for-steps-and-heavy-jobs)), or set your own number.
- **The tests of two steps disturb each other.** They may share a port or a database. Start them as a `solo` job ([Heavy jobs](heavy-jobs.md)).

Next: [Heavy jobs](heavy-jobs.md) · [Writing phases by hand](writing-programs.md) · [Documentation home](README.md)
