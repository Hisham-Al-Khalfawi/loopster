# Scheduled controls

A scheduled control is a runner control that happens later, at a time you choose or after a step you choose. Use it to pause Loopster for the night, stop it after an important step, start it in the morning, or start one project when another one is done. This page lists every kind, the machine scheduler that starts stopped runners, and the web Schedule dialog.

Before you start: a project with Loopster installed ([Install](install.md)). The terminal commands run in that project. The web parts need `loopster web` and the write token ([Web dashboard](web-dashboard.md)).

Contents: [How it works](#how-it-works) · [Every kind](#every-kind) · [Times](#times) · [Add a rule in the terminal](#add-a-rule-in-the-terminal) · [The machine scheduler](#the-machine-scheduler) · [Start at boot](#start-at-boot) · [Resume after another project](#resume-after-another-project) · [The web Schedule dialog](#the-web-schedule-dialog) · [Permissions](#permissions) · [If something goes wrong](#if-something-goes-wrong)

## How it works

Each project keeps its own list of **rules**. A rule waits until its time comes, or until its step is done. Then it fires once and does the same thing the matching button does now. Each rule has a short id, such as `r1a2b3c4d`, and a state:

| State | Meaning |
|---|---|
| pending | Waiting for its time or its step. |
| fired | Done. Its result says what happened, such as "paused" or "started". |
| failed | It came, but the control was refused. The result says why. |
| cancelled | You cancelled it before it fired. |
| missed | Its time passed more than 12 hours ago while nothing could fire it, so it was dropped. |
| expired | Its step left the program, so it can never fire. |

The runner fires pause and stop rules itself, because they only make sense while it runs. Rules that start a stopped runner need something running on the computer: the [machine scheduler](#the-machine-scheduler).

A project can have up to 20 pending rules. A time can be at most 30 days ahead.

## Every kind

| Kind | What it does | Needs |
|---|---|---|
| `pause-at <time>` | Pauses the runner at that time. The step that runs finishes first. | `--hours`, `--until` or `--indefinite` (the default: until you release it). |
| `pause-after-step <step>` | Pauses the runner as soon as that step is done. | The same choice of how long. |
| `stop-after-step <step>` | Stops the runner as soon as that step is done. | — |
| `resume-at <time>` | Releases a pause and starts the runner if it is stopped. | The machine scheduler, when the runner is stopped. |
| `start-at <time>` | Starts the runner if it is stopped. A pause stays as it is. | The machine scheduler. |
| `resume-after <project id> <step or phase>` | Starts this project when a step, or a whole phase, of another project is done. | The machine scheduler. |
| `retry-now <time>` | Checks a blocked step again at that time, instead of at its next regular check. | `--step` (optional: without it, every blocked step). |
| `resolve <time>` | Marks a blocked step's problem as solved at that time, so it runs next without a check. | `--step`; `--reason` is optional. |
| `skip <time>` | Sets a blocked step aside at that time; the steps that do not depend on it run first. | `--step` and `--reason`. |

A blocked step is a step Loopster set aside because something outside the code is broken. [Troubleshooting](troubleshooting.md) explains blocked steps and what retry, resolve and skip do.

## Times

A time can be written four ways:

- `22:00`: the next 22:00 in your display time zone (the setting `LOOPSTER_TZ`).
- `+30m` or `+8h`: that many minutes or hours from now.
- `"2026-12-09 07:00+01:00"` or `2026-12-09T06:00Z`: a date and time with its time zone.
- A Unix time in seconds, such as `1796785200`.

A time in the past is refused. Lists show times in your display time zone.

## Add a rule in the terminal

1. Go to the project folder and add the rule:

   ```bash
   cd ~/projects/demo-shop
   loopster schedule add pause-at 22:00 --hours 8
   loopster schedule add stop-after-step S020
   loopster schedule add skip +2h --step S014 --reason "Waiting for the payment sandbox."
   ```

   ```powershell
   Set-Location "$HOME\projects\demo-shop"
   loopster schedule add pause-at 22:00 --hours 8
   loopster schedule add resume-at "2026-12-09 07:00+01:00"
   ```

   What you see: the new rule with its id, its kind and its time in your time zone. `--note "<text>"` adds a note of up to 200 characters. From another folder, add `--project <path>`.

2. Check the list:

   ```bash
   loopster schedule list
   loopster schedule list --all     # also the rules that fired, failed, expired or were cancelled
   ```

   What you see: one line per rule with its id, state and time.

3. Cancel a rule you no longer want: `loopster schedule cancel r1a2b3c4d`.

The status table and the dashboards show the next pending rule of the project.

## The machine scheduler

The machine scheduler is one small background program for the whole computer. Every 30 seconds, and at the exact time of the next rule, it looks for start rules that are due. When the project's runner is not running, it starts it. It never starts a second runner.

```bash
loopster scheduler start
loopster scheduler status
loopster scheduler stop
```

```powershell
loopster scheduler start
loopster scheduler status
```

What you see: `status` says whether it runs, whether it starts at boot, where its log is, and the waiting rules of each project. On Linux and macOS it runs in the tmux session `loop-sched`. On Windows it is a hidden background process.

Adding a rule adds its project to the scheduler's list. When a project has no pending rule left, the scheduler drops it from the list. Nothing starts the scheduler unless you ask.

## Start at boot

A start rule cannot fire while the computer is off, or after a restart while the scheduler is not running. To start the scheduler with the computer:

```bash
loopster scheduler boot on
```

```powershell
loopster scheduler boot on
```

On Linux and macOS this adds an `@reboot` line to your crontab. On Windows it adds a Task Scheduler task that runs when you log on. `loopster scheduler boot off` removes it. A rule whose time passed while the computer was off still fires when the scheduler comes back, unless it is more than 12 hours late. Then it is marked missed.

This is separate from starting the runners themselves at boot; see [Start Loopster at boot](autostart.md).

## Resume after another project

`resume-after` lets one project wait for another, for example a website that needs a new version of a shared library.

1. Find the other project's id. It is the folder name, a dash and six letters or digits, such as `shared-lib-3f9a1c`. The web dashboard's project list and `loopster scheduler status` show it.
2. In the project that should wait, add the rule with a step id or a phase name of the other project:

   ```bash
   cd ~/projects/demo-shop
   loopster schedule add resume-after shared-lib-3f9a1c S012
   loopster schedule add resume-after shared-lib-3f9a1c csv-export
   ```

   ```powershell
   loopster schedule add resume-after shared-lib-3f9a1c S012
   ```

3. Start the machine scheduler if it is not running.

What happens next: when that step is ticked, or that phase is finished and archived, this project's runner starts. The other project is only read, never changed. A rule that names a step which then leaves its program is marked expired. Loopster finds other projects through `LOOPSTER_WEB_ROOTS` and the runners that are running; a project it cannot find is refused when you add the rule.

## The web Schedule dialog

On the web dashboard, open a project, then the controls drawer, then the panel **Schedule**. Unlock with the write token first. The panel lists the project's rules with their state, and has four buttons:

![The Schedule a pause dialog: when it happens, the time, the step, how long the pause lasts and a note](images/web-schedule.png)

- **Pause…**: at a time or right after a step is done; for some hours, until a time, or until you release it.
- **Stop after a step…**: right after a step is done, or when the current phase is finished.
- **Resume or start…**: at a time, or when a step or phase of another project is done.
- **Retry, resolve or skip a step…**: "Retry now", "Mark resolved" or "Skip" for a blocked step, at a time. Skip needs a reason.

Each dialog uses pickers, not typed commands, and asks you to confirm. A pending rule has a **Cancel** button. Times in the dialog are in the time zone the page shows. The [hub](hub.md#the-remote-buttons) offers the same buttons for a project on another computer, when that computer allows it.

## Permissions

A scoped web token needs "add a scheduled control (every kind)" to add rules and "cancel a scheduled control" to cancel them. Starting the machine scheduler from the page needs its own permission. See [Tokens and permissions](tokens.md).

## If something goes wrong

- **A start rule did not start the runner.** Run `loopster scheduler status`. If it is not running, start it, and turn on `boot on` so it survives a restart. Its log is named in the status output.
- **"time … is in the past" or "more than 30 days ahead".** Use a later time, or split a long wait in two rules.
- **"time … needs a time zone".** Add the zone, such as `+01:00` or `Z`, or use `HH:MM` for today's time zone.
- **A rule shows missed.** Its time passed more than 12 hours before anything could fire it, usually because the computer was off. Add it again.
- **A rule shows failed.** Read its result in `loopster schedule list --all`. For example, a retry of a step that is no longer blocked is refused.
- **"no platform … found" for `resume-after`.** Start `loopster web` with that project's parent folder in `LOOPSTER_WEB_ROOTS`, or start that project's runner once, then add the rule again.
- **"resume-after names another platform, not this platform".** The rule waits for a different project; run it in the project that should wait.

Next: [Controls](controls.md) for the controls themselves, or [Chat](chat.md) to leave a note for a step.
