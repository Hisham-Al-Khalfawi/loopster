# Terminal dashboard

This page explains the terminal dashboard: one still screen in your terminal, redrawn every second, that shows where a project's loop is (the running phase and step with live clocks, expected times, completion, tokens and the steps still to come). It only reads; it never changes the loop.

Before you start: Loopster is installed ([Install](install.md)) and the project has a loop (`loop/` folder). Words in bold are defined in the [Glossary](glossary.md).

Contents: [Start it](#start-it) · [Keys](#keys) · [What each line means](#what-each-line-means) · [One frame only](#one-frame-only) · [Colours](#colours) · [Time zone](#time-zone) · [Terminals that render it](#terminals-that-render-it)

![Terminal dashboard output (dashboard.py --once), demo data](images/term-dashboard.png)

## Start it

Run it in its own terminal window, from the project's root folder. It is not meant to run inside a Claude Code chat (use `--once` there).

**Linux / macOS (bash)**

```bash
python3 loop/dashboard.py
python3 ~/.claude/loop-kit/dashboard.py --repo <repo>    # from anywhere
```

**Windows (PowerShell 7)**

```powershell
py -3 loop\dashboard.py
py -3 "$HOME\.claude\loop-kit\dashboard.py" --repo <repo>
```

Options (the full list is in [Command line](cli.md)):

| Option | Meaning |
|---|---|
| `--repo <path>` | The repository to watch (default: this `loop/`'s repository, else the current git repository). |
| `--tz <zone>` | Zone of the shown times: `local`, a zone name such as `Europe/Berlin`, `+3`, `+05:30` or hours. Default: `LOOP_TZ` from your machine settings, else the system zone. |
| `--prefix <p>` | Build prefix: phases whose names share it (for example `shop-`) count as one build. Default: the one `status.py` reports. |
| `--data-every <s>` | Seconds between reads of the loop's state (default 5). The clocks still tick every second. |
| `--once` | Print one frame and exit. |
| `--pending` | Start in the pending-steps view (with `--once`: print that view). |

## Keys

| Key | Does |
|---|---|
| `p` | Switch between the dashboard and the full list of pending steps. |
| `j` / `k`, ↓ / ↑ | Scroll the pending list one line. |
| space / `b`, PgDn / PgUp | Scroll one page. |
| `g` | Back to the top. |
| `q` or Ctrl+C | Quit. |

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
| 21 | Pending steps | The running phase's steps after the current one, in run order, with model, effort, expected time and tokens, grouped by **topic**; as many as fit on the screen (`p` lists all). |

The bottom line says how old the data is. "Cost-eq." is what the tokens would cost at API prices; on a subscription you do not pay it.

## One frame only

`--once` prints one frame and exits. Use it in a script, over SSH without a full terminal, or to paste the state into a chat.

**Linux / macOS (bash)**

```bash
python3 loop/dashboard.py --once
python3 loop/dashboard.py --once --pending       # the full pending list
```

**Windows (PowerShell 7)**

```powershell
py -3 loop\dashboard.py --once
py -3 loop\dashboard.py --once --pending
```

For tables instead of a screen, use `loop/start.sh --table` or `--steps` (`.\loop\start.ps1 -Table` / `-Steps`); see [Command line](cli.md).

## Colours

Every figure has its own colour from the 256-colour palette, so each one is easy to find. Set `NO_COLOR=1` for plain text.

**Linux / macOS (bash)**

```bash
NO_COLOR=1 python3 loop/dashboard.py
```

**Windows (PowerShell 7)**

```powershell
$env:NO_COLOR = '1'; py -3 loop\dashboard.py
```

## Time zone

Times are shown in the zone `--tz` names, else in your machine's `LOOP_TZ` setting (see [Configuration](configuration.md)), else in the system zone. The header names the zone, for example `GMT+3`. On Windows a named zone such as `Europe/Berlin` needs `py -3 -m pip install tzdata`; offsets such as `+3` work without it.

## Terminals that render it

The screen needs a terminal with 256 colours and UTF-8 (it draws bars with block characters):

- **Linux**: any current terminal (GNOME Terminal, Konsole, xterm, Alacritty, kitty) and tmux.
- **macOS**: Terminal and iTerm2.
- **Windows**: Windows Terminal with PowerShell 7. The old console window (`conhost`) shows the colours, but some fonts lack the block characters; use Windows Terminal with Cascadia Mono. Arrow and page keys work in both.

A window narrower than about 80 columns cuts long lines; the pending list shows as many rows as the window has room for.

Next: [Web dashboard](web-dashboard.md) · [Command line](cli.md) · [Troubleshooting](troubleshooting.md)
