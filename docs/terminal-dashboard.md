# Terminal dashboard

This page explains the terminal dashboard: one still screen in your terminal, redrawn every second, that shows where a project's Loopster is (the running phase and step with live clocks, expected times, completion, tokens and the steps still to come). It only reads; it never changes anything.

Before you start: Loopster is installed ([Install](install.md)) and the project has Loopster (a `loopster/` folder). Words in bold are defined in the [Glossary](glossary.md).

Contents: [Start it](#start-it) · [Keys](#keys) · [What each line means](#what-each-line-means) · [Step lines and their marks](#step-lines-and-their-marks) · [Nested steps and live counters](#nested-steps-and-live-counters) · [Problems and warnings](#problems-and-warnings) · [Plan usage](#plan-usage) · [One frame only](#one-frame-only) · [Colours](#colours) · [Time zone and clock](#time-zone-and-clock) · [Terminals that render it](#terminals-that-render-it) · [If something goes wrong](#if-something-goes-wrong)

![Terminal dashboard output (dashboard.py --once), demo data](images/term-dashboard.png)

## Start it

Run it in its own terminal window, from the project's root folder. It is not meant to run inside a Claude Code chat (use `--once` there).

**Linux / macOS (bash)**

```bash
python3 loopster/dashboard.py
python3 ~/.claude/loopster/dashboard.py --repo <repo>    # from anywhere
```

**Windows (PowerShell 7)**

```powershell
py -3 loopster\dashboard.py
py -3 "$HOME\.claude\loopster\dashboard.py" --repo <repo>
```

Options (the full list is in [Command line](cli.md)):

| Option | Meaning |
|---|---|
| `--repo <path>` | The repository to watch (default: this `loopster/`'s repository, else the current git repository). |
| `--tz <zone>` | Zone of the shown times: `local`, a zone name such as `Europe/Berlin`, `+3`, `+05:30` or hours. Default: `LOOPSTER_TZ` from your machine settings, else the system zone. |
| `--prefix <p>` | Build prefix: phases whose names share it (for example `shop-`) count as one build. Default: the one `status.py` reports. |
| `--data-every <s>` | Seconds between reads of the project's state (default 5). The clocks still tick every second. |
| `--once` | Print one frame and exit. |
| `--pending` | Start in the pending-steps view (with `--once`: print that view). |
| `--color auto\|always\|never` | Colour on or off. `auto` (the default) colours only on a real terminal. See [Colours](#colours). |
| `--theme auto\|dark\|light` | Screen colours. `dark` and `auto` suit a dark background; `light` uses darker colours for a white background. |

## Keys

| Key | Does |
|---|---|
| `p` | Switch between the dashboard and the full list of pending steps. `p` again goes back. |
| `e` | Show the project's problems, each with the command that clears it (only when there are problems). `e` again goes back. |
| `j` / `k`, ↓ / ↑ | Scroll the pending list or the problems one line. |
| space / `b`, PgDn / PgUp | Scroll one page. |
| `g` | Back to the top. |
| `?` | Show or hide the help screen. |
| `q` or Ctrl+C | Quit. Loopster keeps running; only the screen closes. |

The help screen (`?`) lists every key with a one-line hint of what it does, and the colour options. It also shows the Loopster version. Press `?` again to go back to the screen you came from. The bottom line of the dashboard reminds you of the keys: `p lists every pending step · e problems · ? help` (`e problems` only while there are problems).

## What each line means

The numbers match the numbers on the screen.

| # | Line | Meaning |
|---|---|---|
| — | Header | Project name, the current time, whether the runner is running, waiting or stopped, and how many steps are deferred. |
| 1 | Program | The running **phase** (number and name) and how many phases the build has. |
| 2 | Program time | Wall-clock time since the phase started, and below it the part spent working on steps (the rest is stops and gaps). |
| 3 | Program expected time | The sum of the steps' `est:` tags, and the finish at the current pace. |
| 4 | Program completion | Steps done of all steps, as a bar and a percentage. |
| 5 | Step | The running **step**: id, title, **rung** (model · effort) and attempt number. |
| 6 | Step time | How long this attempt has run. |
| 7 | Step expected time | The step's `est:` tag, with a bar that fills as the clock runs. |
| 8 | Working time | Time spent in step sessions over every phase of the build. |
| 9 | Time to finish | Expected time left from the step tags, and the finish time at the current pace. |
| 10 | Time since the build began | Wall-clock time since the first phase of the build started. |
| 11 | Build completion | Phases done of the build, and steps written so far (expansion steps add more). |
| 12–20 | Tokens | Tokens spent in total and in the last 7 days, plan limits left (only when the status-line hook is installed), expected tokens, efficiency (spent ÷ expected), burn rate, token mix by kind and by model, and the current step's tokens against its `tok:` tag. |
| — | Providers | Which AI companies did the work: tokens and cost for each, largest first, at most three (then `+2` and so on). For example `claude 12.4M · $31.20 \| openai 1.1M · $2.05`. A model on your own machine shows `local` instead of a cost, and `n/a` means no price is known. See [Agents](agents.md). |
| 21 | Pending steps | The running phase's steps after the current one, in run order, with model, effort, expected time and tokens, grouped by **topic**; as many as fit on the screen (`p` lists all). |

The bottom line says how old the data is. "Cost-eq." is what the tokens would cost at API prices; on a subscription you do not pay it.

## Step lines and their marks

Every step line ends with a mark in square brackets. The mark says the step's state, so you can read it even without colour:

| Mark | Colour | Means |
|---|---|---|
| `[done]` | green | The step is finished and committed. |
| `[run]` | teal | The step is running, on its first try. |
| `[retry]` | yellow | The step is running again, after a try that did not finish. |
| `[halt]` | magenta | The step stopped and waits: set aside, deferred, stuck, or waiting for you. |
| `[todo]` | grey | The step has not started yet. |

On a terminal the whole line takes its state colour. Running and retry lines dim and brighten each second, so the live step is easy to find. The same marks and colours show in `loopster status --steps` and in `controls.py gate list`; those print once and do not blink. In a Claude Code chat only the marks show, without colour.

A step that ran on another AI company's agent shows a small badge after its id, such as `[openai +1]`. The [Overview](overview.md#which-ai-did-each-step) page explains the badges and the `LOOPSTER_PROVIDER_BADGES` setting.

A finished step shows the time it finished, in the display zone ([Time zone and clock](#time-zone-and-clock)). Today it shows only the time, such as `14:32`. Another day this year adds the weekday, such as `Mon 14:32`. Another year shows the date.

The short view (`loopster steps`) uses the same marks:

![loopster steps in a terminal: the problems at the top in red and yellow, then the finished steps in green with their provider, the remaining steps with their model, effort and expected time, and the deferred steps.](images/cli-steps.png)

## Nested steps and live counters

Sometimes a step adds smaller steps under itself while it runs, for example `S028a` and `S028b`. Loopster also adds a fix-up step such as `S028dx` when a step keeps failing. These sub-steps are listed indented under their parent step, so you see what belongs together.

A parent line shows its work time: its own tries plus the time of every sub-step, the running one included. The dashboard adds the running time every second. Its mark is the summary of its sub-steps: `[run]` while any of them runs, `[done]` when all are done.

`loopster status --steps` shows the same tree, printed once. Its heading then says `live at <time>`, the moment its running counters were read.

## Problems and warnings

When something holds the project up, a red or amber **Problems** line appears under the header. For example: `Problems: 2 — S012 blocked (needs a sign-in) · usage limit until 15:40`. Press `e` to see the full list, with the command that clears each problem. It is the same list `loopster problems` prints; see [Troubleshooting](troubleshooting.md).

Under it, a **Warnings** line shows while the project, your account or the machine has a warning. Examples are a plan usage window near its limit, or a disk that is nearly full. It is amber when a warning needs a look soon and grey when it is only for your information. The [web dashboard](web-dashboard.md#warnings) explains every warning.

## Plan usage

The dashboard and `loopster status` show your Claude plan usage, the same figures Claude Code shows:

- the current session window, with how long until it resets (`Resets in 2h 10m`);
- each weekly limit, with the time it resets;
- the spend limit, when your plan has one;
- `Last updated … ago`, and a note when no Claude Code session has refreshed the figures for over 30 minutes.

The figures come from Claude Code's status line. When they are not available, one line says how to turn them on: set Claude Code's status line to `python3 ~/.claude/loopster/statusline.py`. It works with the claude.ai Pro, Max and Ultra plans. The figures appear after a session's first reply.

The detailed table (`loopster status`) shows plan usage in its own block, with the other tables:

![loopster status in a terminal: problems and warnings at the top, then the tables of done steps, work per provider, model and account, plan usage, each finished step, the remaining steps and quality.](images/cli-status.png)

## One frame only

`--once` prints one frame and exits. Use it in a script, over SSH without a full terminal, or to paste the state into a chat.

**Linux / macOS (bash)**

```bash
python3 loopster/dashboard.py --once
python3 loopster/dashboard.py --once --pending       # the full pending list
```

**Windows (PowerShell 7)**

```powershell
py -3 loopster\dashboard.py --once
py -3 loopster\dashboard.py --once --pending
```

For tables instead of a screen, use `loopster/start.sh --table` or `--steps` (`.\loopster\start.ps1 -Table` / `-Steps`); see [Command line](cli.md).

## Colours

Every figure has its own colour, so each one is easy to find. Step lines take their state colour ([Step lines and their marks](#step-lines-and-their-marks)).

You decide whether colour is used:

- `--color auto` (the default) colours only when the output is a real terminal, not a file or a pipe.
- `--color always` colours even into a file or a pipe. `--color never` prints plain text.
- In `auto` mode, the environment variable `NO_COLOR` (any value) turns colour off, and `FORCE_COLOR` turns it on (`1` = 16 colours, `2` = 256, `3` = full colour, `0` = off). The `--color` flag wins over both.
- `--theme light` uses darker green and yellow, which read better on a white terminal background. `--theme dark` and `auto` keep the usual colours.

The same `--color` and `--theme` options work for `loopster status` and `controls.py`.

**Linux / macOS (bash)**

```bash
python3 loopster/dashboard.py --theme light
python3 loopster/dashboard.py --color never
NO_COLOR=1 python3 loopster/dashboard.py
```

**Windows (PowerShell 7)**

```powershell
py -3 loopster\dashboard.py --theme light
py -3 loopster\dashboard.py --color never
$env:NO_COLOR = '1'; py -3 loopster\dashboard.py
```

To pick your own state colours, set the machine setting `LOOPSTER_STATUS_COLORS` (in your machine settings or the environment). It lists a colour for each state; leave out a state to keep its default. A wrong entry is ignored and that state keeps its default:

```text
LOOPSTER_STATUS_COLORS=done:#2da44e,run:#008080,retry:#e3b300,halt:#C13067
```

The terminal decides how many colours it can show. A terminal that says it supports full colour gets your exact colours. Others get the nearest of 256 colours, or the 16 basic colours.

The same dashboard with `--theme dark` and with `--theme light` in a terminal with a white background:

![The terminal dashboard with the dark theme: program, step, totals and tokens sections with coloured figures, and the pending steps with their model, effort, expected time and state.](images/cli-dashboard-dark.png)

![The terminal dashboard with the light theme in a white terminal: the same sections, drawn in darker colours that stay readable on a light background.](images/cli-dashboard-light.png)

## Time zone and clock

Times are shown in the zone `--tz` names, else in your machine's `LOOPSTER_TZ` setting (see [Configuration](configuration.md)), else in the system zone. The header names the zone, for example `GMT+3`. On Windows a named zone such as `Europe/Berlin` needs `py -3 -m pip install tzdata`; offsets such as `+3` work without it.

Times use a 24-hour clock (`14:32`). For a 12-hour clock (`2:32 PM`), set the machine setting `LOOPSTER_CLOCK` to `12`. It applies to the dashboard and to `loopster status`.

## Terminals that render it

The screen needs a terminal with 256 colours and UTF-8 (it draws bars with block characters):

- **Linux**: any current terminal (GNOME Terminal, Konsole, xterm, Alacritty, kitty) and tmux.
- **macOS**: Terminal and iTerm2.
- **Windows**: Windows Terminal with PowerShell 7. Colour needs a console that understands colour codes: Windows Terminal, PowerShell 7, or a recent Windows 10 or 11 console. Loopster switches that support on when it starts; where it cannot, it prints plain text with the marks. The old console window (`conhost`) shows the colours, but some fonts lack the block characters; use Windows Terminal with Cascadia Mono. Arrow and page keys work in both.

A window narrower than about 80 columns cuts long lines; the pending list shows as many rows as the window has room for.

## If something goes wrong

- **Bars show as question marks or empty boxes.** The terminal font lacks the block characters, or the terminal is not set to UTF-8. Use a font such as Cascadia Mono, DejaVu Sans Mono or Menlo, and a UTF-8 terminal ([Terminals that render it](#terminals-that-render-it)).
- **No colour, or strange characters such as `[32m`.** Colour is off, or the terminal does not understand colour codes. Run with `--color never` for plain text, or use a terminal from the list above. Check that `NO_COLOR` is not set.
- **Yellow or green is hard to read.** Your terminal has a white background: add `--theme light`.
- **The times are in the wrong zone.** Add `--tz` with your zone, or set `LOOPSTER_TZ` ([Time zone and clock](#time-zone-and-clock)).
- **The screen stays on old figures.** The bottom line says how old the data is. If it keeps growing, the project's state cannot be read: run `loopster status` in the same folder and read its message.
- **No plan usage.** Set Claude Code's status line as [Plan usage](#plan-usage) shows, then send one message in a Claude Code session.
- **It says `No loopster/status.py under …`.** That folder has no Loopster. Run it from the project's root folder, or give the path with `--repo`.

Next: [Web dashboard](web-dashboard.md) · [Command line](cli.md) · [Troubleshooting](troubleshooting.md)
