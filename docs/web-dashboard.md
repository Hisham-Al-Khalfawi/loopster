# Web dashboard

This page explains the web dashboard: a page in your browser that shows every Loopster loop on one machine, live, and lets you change a loop's settings and queue requests to its [runner](glossary.md). It covers starting it, every part of the page, the Controls drawer, the write token, alerts, the time zone, opening it from another computer through an SSH tunnel, troubleshooting and the security model.

![The dashboard overview: status cards, view chips and the progress graph of a demo project](images/web-overview-light.png)

**Before you start**

- Loopster is installed on the machine that runs the loops ([Install](install.md)), with Python 3.9 or later. On Windows, install the `tzdata` package (`python -m pip install tzdata`) if you use a named time zone.
- At least one repository has a loop (`install.sh` / `install.ps1`, see [Command line](cli.md)). To look around first, run the demo: `<kit home>/bin/loop-kit demo` (Windows: `& "$HOME\.claude\loop-kit\bin\loop-kit.ps1" demo`) opens a read-only dashboard on two fictional projects.
- A current browser (Firefox, Chrome, Edge or Safari). The page needs no internet access: it loads nothing from outside the server.
- `<kit home>` is `~/.claude/loop-kit` (Windows: `$HOME\.claude\loop-kit`), or `loop-kit` under `CLAUDE_CONFIG_DIR` when that is set.

Words used here: a [project](glossary.md) is a repository with its own loop, a [phase](glossary.md) is one program of steps, a [topic](glossary.md) is a `## ` section of a phase, and a [step](glossary.md) is one unit of work done by one fresh session. A [rung](glossary.md) is a `model-effort` pair such as `sonnet-high`.

## Start it

The server listens on `127.0.0.1` only, port 8765 by default. `--start` runs it in the background and prints the address with the write token; open that address in a browser on the same machine.

**Linux / macOS (bash)**

```bash
python3 ~/.claude/loop-kit/web/loop_web.py --start       # background (tmux session loop-web); prints the URL with the token
python3 ~/.claude/loop-kit/web/loop_web.py --token       # print the URL with the token again
python3 ~/.claude/loop-kit/web/loop_web.py --status      # exit 0 running, 3 stopped
python3 ~/.claude/loop-kit/web/loop_web.py --stop
python3 ~/.claude/loop-kit/web/loop_web.py --read-only   # foreground, viewing only, no token (Ctrl+C ends it)
python3 ~/.claude/loop-kit/web/loop_web.py --port 8790 --root ~/work/shop   # other port, one project folder
```

**Windows (PowerShell 7)**

```powershell
python "$HOME\.claude\loop-kit\web\loop_web.py" --start     # background (a detached process); prints the URL with the token
python "$HOME\.claude\loop-kit\web\loop_web.py" --token
python "$HOME\.claude\loop-kit\web\loop_web.py" --status
python "$HOME\.claude\loop-kit\web\loop_web.py" --stop
python "$HOME\.claude\loop-kit\web\loop_web.py" --read-only
python "$HOME\.claude\loop-kit\web\loop_web.py" --port 8790 --root "$HOME\work\shop"
```

The printed lines look like this (the token is different every time):

```text
loop web: http://127.0.0.1:8765/#token=<token>
from another machine: ssh -L 8765:127.0.0.1:8765 <user>@<host>
```

- Without `--start`, `--stop`, `--status` or `--token` the server runs in the foreground with a token that lives only in memory and is printed once; Ctrl+C ends it.
- On Linux and macOS `--start` needs `tmux`. Without tmux, run it in the foreground (or under your own service manager).
- The port comes from `--port`, else `LOOP_WEB_PORT` (environment, then `<kit home>/config.env`), else 8765.
- From Claude Code, say "loop web" and the `loop-status` skill starts it and gives you the address ([Claude Code](claude-code.md)).

Which projects appear: running loops, loops with autostart turned on, and every repository with a `loop/` folder under the folders in `LOOP_WEB_ROOTS` (default `~/projects`; several folders separated by `:` on Linux/macOS and `;` on Windows). `--root <repo>` (repeatable) names projects directly. See [Configuration](configuration.md).

## The page at a glance

From top to bottom:

1. **Top bar**: the **Project** select (one project at a time; the dot beside it is green while that project's runner runs), the **Time zone** select, the connection state (`live`, `reconnecting` or `connection lost`, with the time of the last update), the lock button (see [The write token](#the-write-token)) and the **⚙ Controls** button that opens the [Controls drawer](#the-controls-drawer). A number on the Controls button counts requests that are pending or failed.
2. **Cards**: the live status of the chosen project.
3. **Chips**: switch parts of the page on and off.
4. **Charts**: the overview grid.
5. **Tree**: the phases, topics and steps, with **Step details** below it when a step is picked.
6. **Details** panels, **Timeline**, **Activity** and **Logs**.

The page updates itself through a live connection (Server-Sent Events) about once a second while it is open; clocks and countdowns tick every second. Nothing needs a reload. A dark theme follows your system setting.

![The same overview in the dark theme](images/web-overview-dark.png)

## Cards

| Card | What it shows |
|---|---|
| **Runner** | `● running`, `● between steps`, `◐ waiting` or `○ stopped`; the stop flag (`⚑ stop requested (ends after this step)`); a wait with its reason and countdown (usage limit, hold, budget, run window); how many steps are deferred and which; an interrupted step; autostart. |
| **Phase** | The running phase, "#n of total" in the queue, wall-clock and working time since it started, steps done of total with a bar. |
| **Current step** | `▶ <step id>`, its title, rung, attempt number and rungs already tried; a clock against the expected time with a bar; tokens so far against the expected tokens. Between steps it names the next step. |
| **Completion** (one phase) or **Build** (several phases) | Percent done, steps done of total, the projected finish time with a countdown, expected time left and time left at the measured pace. |
| **Average step time** | Mean and median actual time per step against the expected mean and median, and the pace (▲ faster or ▼ slower than expected). |
| **Tokens** | Tokens used, done-step tokens against their expected tokens, tokens left at pace and expected, the cost-equivalent in dollars. |
| **Plan limits** | Percent left of the weekly and 5-hour plan limits and when each resets. It shows "not available yet" until Claude Code's status-line hook writes the usage file (`LOOP_PLAN_USAGE`, [Configuration](configuration.md)). |

## Chips

The chips under the cards switch parts of the page on or off; the choice is kept in this browser. **Phases (programs)** and **Topics** show or hide those levels in the tree, **Steps** the step rows, **Time**, **Tokens**, **Models** the matching tree columns and panels, **Quality** and **Trial** their panels, **Charts** the overview grid, and **Timeline**, **Activity** and **Logs** those sections.

## Charts

Every chart has a title, a one-line text summary, a hidden data table for screen readers, **Export SVG** and **CSV** buttons, and clear empty, loading and error states. Hover (or focus with the keyboard) to read values; in the details panels a numbers toggle shows the table instead of the chart. Times follow the [time zone](#time-zone) select.

![The progress line graph with its projection band and expected-pace line](images/web-progress-graph.png)

**Progress line graph** (top of the overview, full width). How far along each project, phase, topic or step list is, and when it will finish. Choose the level (project, phase, topic, step), the unit (% of steps, % of expected time, or a count of steps), a range preset, or drag to zoom (Reset returns); pick series and toggle them in the legend; click a line to drill down. The dashed line is the projection with a shaded p25–p75 band, the dotted line the expected pace, shaded bands the waits, and markers the finished steps.

![The overview chart grid](images/web-charts.png)

The rest of the overview grid:

| Chart | Question it answers |
|---|---|
| **Steps burn-down** | How many steps are left, and when do they reach 0 (dashed projection)? |
| **Tokens per hour** | How many tokens did each of the last 48 hours use? |
| **Pace per phase** | Which phases ran faster or slower than expected (1× reference line)? |
| **Model and effort mix** | Which rungs finished the steps and used the tokens (two 100 % lanes)? |
| **Expected versus actual time per topic** | Which topics of the running phase took longer than their tags said? |
| **Burn-up of steps and expected time** | How much work is done, against a scope that grows when steps are inserted? |
| **Phase completion bars** | How complete is each phase of the build (done, left, deferred)? Click a bar to jump to its tree row. |
| **Pace over time** | Is the pace improving or slipping (rolling over the last 10 timed steps)? |
| **Model · effort mix over time** | When did which rung use the tokens (48 hours, stacked)? |
| **Cost by model · effort** | Where does the cost-equivalent go (donut; slices under 3 % fold into "other")? |

Charts in the **Details** panels below the tree:

| Panel | Charts |
|---|---|
| Done | **Actual vs expected per step** (log-log scatter with the y = x diagonal; click a point for its Step details) and the **Duration histogram per rung** (fixed minute bins, so rungs compare) |
| Done by model · effort | **Done by model · effort bars**: time, tokens and cost-equivalent per rung |
| Current step | **Current step bullets**: elapsed time against expected, tokens so far against expected, ticking live |
| Remaining | **Remaining work per rung** (expected time and tokens left by rung) and the **Projected-finish timeline** (one bar per remaining phase at the current pace, with a band for waits) |
| Average step time | **Averages per topic and per rung**: mean and median, with a tick at the expected time |
| Quality | **Quality bars**: retry rate and critical and important review defects per 10 done steps, per rung |
| Trial | **Trial arm comparison**: retry rate, defects, median tokens and median cost per arm of a rung trial |
| Tokens | **Plan-usage gauges** (week and 5 hours, with reset times), **Cumulative tokens vs expected** and the **Burn rate** sparkline of the last 6 hours |
| Build | **Per-phase progress bars**: done of total per phase, deferred hatched |

The Details section also has tables: the build table per phase, done by model · effort, the done steps (sortable by ended, duration, pace and tokens), the remaining steps and remaining by model · effort.

## The tree

![The tree with a running step and its live counter](images/web-tree.png)

The tree lists the phases of the build (archived, active and queued), their topics and their steps. Filters above it: **State** (done, running, pending, deferred), **Model · effort**, **Topic** and a **Search** box (step id, name, phase); **clear filters** resets them. Click a row's arrow to open or close it.

| Column | Meaning |
|---|---|
| Name | Phase, topic or step id and title |
| State | done, running (with a live clock), pending or deferred |
| Expected | Expected time from the step's `est:` tag (summed for phases and topics) |
| Actual | Measured time (live for the running step) |
| Pace | Expected ÷ actual: above 1 is faster than expected |
| Exp. tokens | Expected tokens from the `tok:` tag |
| Tokens | Tokens used |
| Ratio | Tokens ÷ expected tokens |
| Model · effort | The rung the step is tagged with |
| Final | The rung that finished it (after escalations) |
| Tries | Number of attempts |

When the page is unlocked, pending rows also carry inline buttons: **rung…** (override the rung of a pending step or topic; an override badge shows on the row), **note…** (add a note under the step), **defer…** and **un-defer**. Each opens a dialog that previews the change before it is sent.

## Step details

![Step details of an escalated step: attempts, PROGRESS entries and commits](images/web-step-details.png)

Click a step in the tree (or a point in a chart) to open **Step details**: its full text, every attempt with rung, time, tokens and outcome, its **PROGRESS entries**, its **Commits**, and an **Open in Controls** link that opens the drawer at the right panel. A done step has **Undo step…**: it shows which commits would be reverted, then reverts them and queues the step again ([Undo](undo.md)).

## Timeline

![The timeline: one lane per phase and topic, one bar per attempt](images/web-timeline.png)

The **Timeline** is a Gantt view of every step attempt: one lane per phase and topic, bars coloured by rung, a marker for the outcome (done, retried, escalated, failed), and shaded bands where the runner waited. Drag across it to zoom in, double-click to reset, pan sideways with Shift + wheel while zoomed, and click a bar for its Step details.

## Activity

![The activity heatmap: steps done by hour and day](images/web-activity.png)

**Activity** is the **Activity heatmap** of steps done by hour and day over the last 28 days, shifted to the chosen time zone. Below it, **Logs** lists the runner's log events, newest first, with an **Event type** filter.

## The Controls drawer

![The Controls drawer docked beside the page, unlocked](images/web-drawer.png)

**⚙ Controls** in the top bar opens the drawer. On a wide window (1200 px or more) it docks on the right and the page stays usable beside it; drag its left edge (or focus it and use the arrow keys) to resize it between 360 and 720 px. On a narrower window it covers the page, and on a phone it is full width with a **✕ Close** button. The link `#controls` (or `#controls=<panel>`, e.g. `#controls=history`) opens it directly. The drawer opens by itself once after you unlock.

![The drawer on a phone-sized screen](images/web-drawer-mobile.png)

The drawer head repeats the lock and the runner's state line and has the quick actions **Stop after step**, **Resume** and **Pause…**. The body starts with the kit line (the project's kit version, which settings it can change, "Available here: …") and any errors, then these panels in this order. Every change goes through a confirm or **what-if** dialog that shows what will change (and, for settings, the effect on the projected finish) before you apply it. Changes are applied by `controls.py` and recorded in History; runner requests are carried out by the runner between steps.

| Panel | What it holds |
|---|---|
| **Runner** | The state line and facts: stop flag, stop after phase, pause, kill pending, upgrade pending or available, autostart, and **why waiting** with a live countdown. Buttons: **Stop after step**; **Resume**; **Stop after phase…** (option **Stay stopped**; **Cancel stop after phase**); **Pause…** (until a time, for N hours, or until released) and **Release**; **Kill now…** (ends the running attempt; pick Retry on the same rung, Escalate, Defer the step or Stop the runner, and type the step id to confirm); **Autostart** on or off; **Upgrade at next step** or at the next phase, and **Cancel upgrade**; the **Max iterations** form with **Set**. A result line shows the last action's outcome; a disabled button says why with a "Disabled (…): reason" line. |
| **Time settings**, **Models settings**, **Budget settings**, **Retries settings**, **Worker settings** | One form per settings group (Models has an Advanced part). Edit values, then **Preview and apply (N changes)** opens the what-if dialog; **Discard** drops the edits. **↺** beside a value removes your change so the default applies again. Every key is on [Controls](controls.md). |
| **Rung overrides** | The overrides set with the tree's **rung…** buttons: target, rung, **Clear**. |
| **Tasks and queue** | **Note for every remaining step**; **Append step** (text, rung, `est`, `tok`, `Verify:`, with a preview of the line); **Queued phases** with **Up** / **Down**, **Hold** / **Release**, **Remove…** / **Restore**; **Queue phase** (a name and its steps). |
| **Requests** | Requests still waiting for the runner (with the reason and **Cancel**) and the last 10 that failed or were cancelled. |
| **Presets** | Named sets of settings: **Apply…** (what-if first), **Delete…**, **Save current as…**. |
| **History** | Every change with time, source (web or CLI) and actor; **Undo…** one change, **Reset overlay…** (drop every change), **Save as defaults…**. |
| **Machine policy** | Limits shared by every loop on this machine: max active workers, plan guard weekly / 5-hour (pause new steps above a used %), priority **Up** / **Down**, the slots in use. A project on an older kit shows "not bound by policy". |
| **Alerts** | See [Alerts](#alerts). |
| **Write token** | **Rotate token…** (see below). |
| **All settings** | Every setting in a table: Setting · Value · Source · Since, grouped. Closed by default; open by default on a read-only server. |

A project whose loop runs an older kit shows the panels it cannot use (Time to History) closed and greyed, with the reason; upgrade its loop to use them ([Install](install.md)).

## The write token

Viewing needs no token. Every change needs the write token that `--start` (or `--token`) prints as part of the address: `http://127.0.0.1:8765/#token=<token>`.

![The lock in the top bar, unlocked, with the token shown as dots](images/web-lock.png)

- **Unlock**: open the printed address, or click **🔒 Locked** and paste the token or the whole address. The page moves the token out of the address bar at once.
- **Per tab**: the token lives only in that tab's `sessionStorage` (never in `localStorage`, a cookie, the address bar or a log). A new tab or window starts locked; closing the tab forgets it.
- **Lock**: click **🔓 Unlocked** to forget the token in this tab.
- **Rotate**: **Rotate token…** in the drawer's Write token panel makes a new token. This tab keeps working with it; every other tab, and every copy of the old address, is locked out at once. `--token` prints the new address for another tab. Restarting the server with `--start` also makes a new token.
- **Wrong token**: the lock shows "Locked: token rejected" and forgets it. Five wrong tokens within 60 seconds block every change for 60 seconds (HTTP 429).
- **Read-only mode**: `--read-only` starts a server with no write route and no token. The lock shows **🔒 Read-only**, the drawer shows values only ("Controls: values only, the server is read-only"), and nothing on the page can change a loop. Use it to show the dashboard to someone, or for the demo.

![A read-only server in the dark theme](images/web-read-only.png)

## Alerts

The **Alerts** panel in the drawer raises an alert in the page (and, if you allow it, a desktop notification) when something needs you. Alert on: **Step stuck or deferred**, **Phase done**, **Usage-limit wait**, **Runner stopped**, **Hold, guard, budget or window wait**, **Step over k × expected time**, **Environment fault** (all on by default) and **Change by another actor** (off by default). Buttons: **🔔 Mute** (stops desktop notifications; the list still fills), **Enable desktop notifications** (the browser asks for permission) and **Clear**.

Alerts come from the open tab only: close every tab and nothing alerts. The settings are kept in this browser, and nothing is sent anywhere else.

## Time zone

The **Time zone** select in the top bar sets how every time, chart axis and heatmap cell is shown, as a GMT offset (for example GMT+3 or GMT−5). The page starts with the machine's `LOOP_TZ` setting from `<kit home>/config.env` (`local` = this browser's zone, a zone name such as `Europe/Berlin`, or an offset such as `+3`); a choice you make in the select is kept in this browser and wins. It changes only the display: run windows and other settings keep their own zone ([Configuration](configuration.md)).

## Remote access through an SSH tunnel

The server listens on `127.0.0.1` only, so no other computer can reach it directly. To open it from your laptop, forward a local port through SSH to the machine that runs the loops (the "server"). Use the **same port number on both ends**: the server accepts only the addresses `127.0.0.1:<its port>` and `localhost:<its port>`, so a different local port gets "403 Forbidden".

1. On the server, start the dashboard (`--start`) and note the address it prints. Its second line is the tunnel command with your user and host name filled in (set `LOOP_SSH_HINT` in `config.env` to change that part).
2. On your laptop, open the tunnel (below) and keep it open.
3. Open `http://127.0.0.1:8765/` on the laptop, then unlock with the token from step 1 (or run `--token` on the server again).

**Linux / macOS (bash)**, OpenSSH:

```bash
ssh -N -L 8765:127.0.0.1:8765 <user>@<server>   # -N: no shell, only the tunnel; Ctrl+C closes it
```

**Windows (PowerShell 7)**, the OpenSSH client built into Windows 10 and 11:

```powershell
ssh -N -L 8765:127.0.0.1:8765 <user>@<server>
```

If `ssh` is missing, add it: Settings → System → Optional features → OpenSSH Client, or `Get-WindowsCapability -Online -Name OpenSSH.Client* | Add-WindowsCapability -Online` in an administrator PowerShell.

**Windows with PuTTY.** This section is only on Windows (PuTTY's tunnel settings):

1. Session: Host Name `<server>`, Port 22, Connection type SSH.
2. Connection → SSH → Tunnels: Source port `8765`, Destination `127.0.0.1:8765`, choose **Local** and **Auto**, click **Add**. The list shows `L8765 127.0.0.1:8765`.
3. Optional: Connection → SSH → tick "Don't start a shell or command at all".
4. Session: type a name under Saved Sessions and click **Save**, so next time you only **Load** and **Open**.
5. Click **Open**, log in, and keep the window open while you use the dashboard.

**WSL2.** When the loops run inside WSL2 on the same Windows computer, no tunnel is needed: start the dashboard inside WSL and open `http://localhost:8765/` in the Windows browser. WSL2 forwards `localhost` to Linux by default. If it does not (an old WSL or `localhostForwarding=false`), turn on mirrored networking: add `networkingMode=mirrored` under `[wsl2]` in `%UserProfile%\.wslconfig` and run `wsl --shutdown`.

**Linux / macOS (bash)**, inside WSL:

```bash
python3 ~/.claude/loop-kit/web/loop_web.py --start
```

**Windows (PowerShell 7)**, to restart WSL after changing `.wslconfig`:

```powershell
wsl --shutdown
```

## Troubleshooting

**The page does not load.**

- Is the server running? `--status` exits 0 when it runs and 3 when it is stopped; start it with `--start`.
- Is it on the port you open? The address printed by `--start` or `--token` has the right port (another may be set with `--port` or `LOOP_WEB_PORT`).
- "Address already in use": another program holds the port. Stop it, or start the dashboard with `--port <other>`.
- "403 Forbidden": the address is not `127.0.0.1:<port>` or `localhost:<port>` of the server, usually a tunnel with a different local port. Use the same port on both ends.
- Remote: is the tunnel still open? An SSH session that dropped closes it.
- A project is missing from the Project list: put its folder under `LOOP_WEB_ROOTS` or start the server with `--root <repo>`.

**Linux / macOS (bash)**

```bash
python3 ~/.claude/loop-kit/web/loop_web.py --status; echo "exit $?"
python3 ~/.claude/loop-kit/web/loop_web.py --token          # the address with the right port
tail -n 20 ~/.claude/loop-kit/web/state/loop-web.log       # the server's own log
```

**Windows (PowerShell 7)**

```powershell
python "$HOME\.claude\loop-kit\web\loop_web.py" --status; "exit $LASTEXITCODE"
python "$HOME\.claude\loop-kit\web\loop_web.py" --token
Get-Content "$HOME\.claude\loop-kit\web\state\loop-web.log" -Tail 20
```

**No write controls (buttons greyed, "Unlock to change").**

- The tab is locked: click **🔒 Locked** and paste the token. A new tab always starts locked.
- The lock shows **🔒 Read-only**: the server was started with `--read-only`. Stop it and start it with `--start`.
- "Locked: token rejected (server restarted or rotated?)": the token was rotated in another tab or the server was restarted. Get the current address with `--token`.
- Changes answer "too many bad tokens; try again in a minute": wait 60 seconds, then unlock with the right token.
- Panels greyed with "Needs kit …": that project's loop runs an older kit. Upgrade its loop.
- A request stays in Requests as pending: the runner carries requests out between steps; it waits for the running step to end. A stopped runner carries them out when it starts.

## Security model

- **Local only.** The server binds `127.0.0.1`, never another address. Remote access goes through SSH, so SSH does the authentication and the encryption; the dashboard has no login of its own and needs no HTTPS.
- **Viewing needs no token.** Anyone who can open `127.0.0.1:<port>` on that machine (every local user, and anyone you give a tunnel) can read the dashboard: step titles, logs, PROGRESS entries and commit subjects. Do not run it on a shared machine whose other users must not see your projects, or use `--read-only` and a firewall rule.
- **Changes need the write token.** A fresh random token (32 bytes) per start, kept in `<kit home>/web/state/token`, readable only by you (mode 0600). The server reads it from that file, never from the command line or the environment. The page keeps it per tab in `sessionStorage` and sends it in a header, never in a URL.
- **Every change request is checked in this order**: a fixed list of routes; the Host header (`127.0.0.1:<port>` or `localhost:<port>` only, which blocks DNS-rebinding attacks); the Origin header (this server only, which blocks other web sites from posting); a JSON content type; a size limit of 16 KB; the bad-token lock-out (60 seconds after 5 bad tokens within 60 seconds); then the token, compared in constant time.
- **No outside code.** The page loads only its own files, under a strict Content-Security-Policy (`default-src 'self'`), and needs no internet access.
- **The server never writes a project's files by itself.** It reads them (git with read-only commands) and hands every change to `controls.py`, which records it in History with the actor `web:<id>`. A `--read-only` server has no write route at all. Runner requests (stop, pause, kill, upgrade) are carried out by the runner.
- **The workers are the larger risk.** The dashboard does not limit what a worker session may do; that is the sandbox setting. See [Security](security.md) and [Sandboxed workers](sandbox.md).

On Windows the token file sits in your user profile, which other standard users cannot read; the server log and pid live in the same folder.

## Windows

![The dashboard served on Windows, demo data](images/windows/win-web-overview.png)

The page and every control work the same on Windows. Differences: `--start` runs a detached process instead of a tmux session, `python` replaces `python3`, a named time zone needs the `tzdata` package, and paths use `\`.

Next: [Controls](controls.md) · [Terminal dashboard](terminal-dashboard.md) · [Command line](cli.md) · [Troubleshooting](troubleshooting.md) · [Security](security.md)
