# Web dashboard

This page explains the web dashboard. It is a page in your browser that shows every Loopster project on one machine, live. With the write token it also changes a project's settings and queues requests to its [runner](glossary.md). The page covers how to start it, its layout and settings, the Controls drawer, the write token, alerts and the time zone. It ends with remote access through an SSH tunnel, troubleshooting and the security model.

![The dashboard overview: status cards, view chips and the progress graph of a demo project](images/web-overview-light.png)

**Before you start**

- Loopster is installed on the machine that runs your projects ([Install](install.md)), with Python 3.9 or later. On Windows, install the `tzdata` package (`python -m pip install tzdata`) if you use a named time zone.
- At least one repository has Loopster installed (`install.sh` / `install.ps1`, see [Command line](cli.md)). To look around first, run the demo: `<kit home>/bin/loopster demo` (Windows: `& "$HOME\.claude\loopster\bin\loopster.ps1" demo`) opens a read-only dashboard on two fictional projects.
- A current browser (Firefox, Chrome, Edge or Safari). The page needs no internet access: it loads nothing from outside the server.
- `<kit home>` is `~/.claude/loopster` (Windows: `$HOME\.claude\loopster`), or `loopster` under `CLAUDE_CONFIG_DIR` when that is set.

Words used here:

- A [project](glossary.md) is a repository with its own Loopster.
- A [phase](glossary.md) is one program of steps, and a [topic](glossary.md) is a `## ` section of a phase.
- A [step](glossary.md) is one unit of work done by one fresh session.
- A [rung](glossary.md) is a `model-effort` pair such as `sonnet-high`.

## Start it

The server listens on `127.0.0.1` only, port 8765 by default. The `--start` option runs it in the background and prints the address with the write token. Open that address in a browser on the same machine.

**Linux / macOS (bash)**

```bash
python3 ~/.claude/loopster/web/server.py --start       # background (tmux session loopster-web); prints the URL with the token
python3 ~/.claude/loopster/web/server.py --token       # print the URL with the token again
python3 ~/.claude/loopster/web/server.py --status      # exit 0 running, 3 stopped
python3 ~/.claude/loopster/web/server.py --stop
python3 ~/.claude/loopster/web/server.py --read-only   # foreground, viewing only, no token (Ctrl+C ends it)
python3 ~/.claude/loopster/web/server.py --port 8790 --root ~/work/shop   # other port, one project folder
```

**Windows (PowerShell 7)**

```powershell
python "$HOME\.claude\loopster\web\server.py" --start     # background (a detached process); prints the URL with the token
python "$HOME\.claude\loopster\web\server.py" --token
python "$HOME\.claude\loopster\web\server.py" --status
python "$HOME\.claude\loopster\web\server.py" --stop
python "$HOME\.claude\loopster\web\server.py" --read-only
python "$HOME\.claude\loopster\web\server.py" --port 8790 --root "$HOME\work\shop"
```

The printed lines look like this (the token is different every time):

```text
loopster web: http://127.0.0.1:8765/#token=<token>
from another machine: ssh -L 8765:127.0.0.1:8765 <user>@<host>
```

- Without `--start`, `--stop`, `--status` or `--token` the server runs in the foreground with a token that lives only in memory and is printed once; Ctrl+C ends it.
- On Linux and macOS `--start` needs `tmux`. Without tmux, run it in the foreground (or under your own service manager).
- The port comes from `--port`, else `LOOPSTER_WEB_PORT` (environment, then `<kit home>/config.env`), else 8765.
- From Claude Code, say "loopster web" and the `loopster-status` skill starts it and gives you the address ([Claude Code](claude-code.md)).

Which projects appear:

- projects whose runner is running, and projects with autostart turned on;
- every repository with a `loopster/` folder under the folders in `LOOPSTER_WEB_ROOTS` (default `~/projects`). Separate several folders with `:` on Linux/macOS and `;` on Windows;
- every repository you name with `--root <repo>` (you can repeat it).

See [Configuration](configuration.md).

Your other computers' projects can show on this page too, in the same tab. Run the dashboard as a [hub](hub.md) and open an SSH session to each computer once. A **Machine** picker then appears beside the project picker.

## The page at a glance

From top to bottom:

1. **Top bar**: the menu button ☰ (phones only), the Loopster logo, the **▦ Overview** link and the **Project** picker. It stays fixed at the top while the page scrolls.
2. **Left panel**: the **Page** group (connection, settings, controls and links to other pages) and the **Sections** group (one button per part of the page). See [The left panel](#the-left-panel).
3. **Cards**: the live status of the chosen project.
4. **Chips**: switch parts of the page on and off.
5. **Charts**: the overview grid.
6. **Pinned sections**: the sections you pinned to the home page (see [Pins and the home page](#pins-and-the-home-page)).

The page updates itself through a live connection (Server-Sent Events) about once a second while it is open. Clocks and countdowns tick every second. Nothing needs a reload. The theme follows your computer's light or dark setting unless you choose one in [Display settings](#display-settings).

![The same overview in the dark theme](images/web-overview-dark.png)

## The top bar

- **☰** opens the left panel on a phone or a narrow window (768 px or less). Escape closes it.
- **The logo** shows the state of your projects by its colour (see [The logo](#the-logo)). Click it for **About**: the Loopster version, the author, the licence and the source link. Beside it, an ⓘ button says why the logo has its colour.
- **▦ Overview** goes to the Overview page: every monitored project, server, account and provider on one page ([The Overview page](overview.md)).
- **Project** picks the project the page shows, one at a time. Each project has a dot in its state colour, with a word for the state. A hollow ring means monitoring is off for that project ([Monitoring](#monitoring)).
- **Health chips** show how busy this computer is: see [Health in the top bar](#health-in-the-top-bar).

### Health in the top bar

The top bar of every page (the main page, the Overview and Accounts and sessions) shows small chips with this computer's health. Each chip shows the figures this system provides:

- **Load**: how many tasks wait for each processor; 1 means fully used (Linux, macOS).
- **CPU pressure**: the share of time tasks waited for a processor (Linux), or **processors busy** (Windows).
- **Memory** and **disk**: how much is still free.
- **Runners**: how many Loopster runners are running on this computer, or "idle" when none is.

A chip turns amber when the figure passes its warning level. It turns red when it is far past it: twice the level for load and processors, or half of it for free memory and disk. The runners chip turns red when a runner stopped unexpectedly. You change the warning levels in **⚙ Settings › Machine** ([Machine-load warning levels](configuration.md#machine-load-warning-levels)).

Click a chip to open a panel with every figure, its warning level and a graph of the last 24 hours. It also lists every monitored runner (for one that stopped unexpectedly, why and when it was last seen) and how long the dashboard has run. Escape or a click outside closes it. In a window narrower than 1024 px the chips fold into one dot in the colour of the worst one.

The server reads the figures every 30 seconds in the background, so the page never waits for them. Programs can read them too: `GET /api/health` needs no token and returns the last reading; `GET /api/health?history=1` adds the last 24 hours. To hide the chips, set **Health in the top bar** to Hidden in the display settings.

## The left panel

The left panel sits at the left edge of the page. It has two groups.

**Page** holds the items that are about the whole page:

| Item | What it does |
|---|---|
| ● **Connection** | Shows whether the page gets live updates (`live`, `reconnecting` or `connection lost`) and when it last got one. |
| ◉ **Monitor** | Turns reading the chosen project on or off in this dashboard. |
| 🔒 **Write token** | Unlocks changes with the write token, or locks them again ([The write token](#the-write-token)). |
| ⚙ **Settings** | Opens the Settings dialog ([Settings](#settings)). |
| 🎛 **Controls** | Opens the Controls drawer: actions on this project now ([The Controls drawer](#the-controls-drawer)). A number on it counts requests that are pending or failed. |
| ⏵ **Live screen** | Opens the running step's session as in a terminal ([Live screen](#live-screen)). It shows only when the project turns the Live screen on. |
| 🔔 **Alerts** | Mutes or unmutes alert sounds and pop-ups ([Alerts](#alerts)). |
| 📖 **Docs** | Opens these guides inside the page ([The Docs viewer](#the-docs-viewer)). |
| 👥 **Accounts and sessions** | Goes to the [sessions page](sessions.md). |
| 🖧 **Hosts** | Goes to the [hub](hub.md), the page of other machines' projects. It shows only when hosts are set up. |

**Sections** has one button per part of the page. A button opens its section in a dialog. A badge on a button counts what needs a look, such as running steps or new problems.

| Section | What it holds |
|---|---|
| 🌳 **Steps** | Phases, topics and steps with their live counters and filters ([The tree](#the-tree)). |
| ▶ **Current step** | The Step details of the step that runs now. Pinned, it follows the next step. |
| ✔ **Finished steps** | Every step that has finished, with filters. |
| 📜 **Logs** | Loopster's events, live ([Logs](#logs)). The badge counts new problems since you last looked. |
| ⚑ **Warnings** | Things to check soon, such as a plan usage level or a step far over its time ([Warnings](#warnings)). |
| ⚠ **Problems** | What holds Loopster up now and what you can do ([Step order and problems](dependencies.md)). |
| Details cards | One button for each Details card, with its full tables. |
| 📶 **Usage** | The plan's usage windows, their resets and the guard levels. |
| 🗂 **Projects** | Every project this dashboard reads. Pick one to show it. |
| 💬 **Chat** | Messages to and from Loopster's sessions ([Chat](chat.md)). |
| 🕸 **Dependency map** | Which steps wait for which. It opens its own dialog and has no pin. |

The panel has three forms:

- **Expanded**: icon, label and badge. This is the default.
- **Icon rail**: icons only, with a tooltip on each. Click **«** to fold the panel to the rail, and click again to unfold it.
- **Drawer**: on a window of 768 px or less, the panel hides. **☰** in the top bar opens it over the page, and Escape closes it.

The browser remembers the form you chose. The panel never covers the Controls drawer: opening the drawer closes the panel on a phone.

The hub and the sessions page show only the Page group, with a ⌂ **Dashboard** link back to this page.

## Pins and the home page

The home page is what you see without opening a dialog: the cards, chips and charts. Nothing below the Charts panel shows until you pin it.

- Every section dialog has a 📌 pin in its header. Pinning closes the dialog and shows the same section on the home page, below the charts.
- A pinned section has ⤢ (open it as a dialog again) and 📌 (unpin it) in its header. Its button stays in the Sections group.
- Pinned sections keep the order of the left panel.
- A pinned step follows that step. A pinned **Current step** follows whichever step runs.
- The browser remembers your pins. They are also in the page address (`#pins=steps,logs`), so a link shows the same pins. A link's pins win over the remembered ones.

## Settings

⚙ **Settings** in the left panel opens the Settings dialog. Its tabs are on the left:

![The Settings window on the Display tab, searching for colour: chart colours, status colours and the logo colours that match](images/web-settings.png)

| Tab | What it holds | Stored where |
|---|---|---|
| **Display** | Theme, text size, density, clock, motion, explanations, chart colours, Live screen button, status colours ([Display settings](#display-settings)). | This browser |
| **Time** | The time zone and the clock ([Time zone](#time-zone)). | This browser |
| **Logo** | Colours, glow and size of the logo ([The logo](#the-logo)). | This browser |
| **Notifications** | Browser alerts ([Alerts](#alerts)), outside channels such as e-mail or chat ([Notifications](notifications.md)) and the Notifications settings. | This browser and this project |
| **Warnings** | The usage warning level and the Warnings settings. | This machine and this project |
| **This project** | The settings forms (Time, Models, Budget, Retries, Worker, Runner), Presets, History and All settings ([Project settings](#project-settings)). | This project |
| **Tiers and vendors** | Which AI and which model each tier uses ([Other AI agents](agents.md)). | This project |
| **Machine** | Limits shared by every project on this machine (machine policy). | This machine |
| **Access** | The write token and scoped tokens ([Tokens and permissions](tokens.md)). | This machine's web server |

How the dialog works:

- **Search.** The box at the top searches every tab. Each word must be in a setting's label, its key or its tip. The tabs show how many settings match.
- **Where stored.** Each setting has a grey line below it that says where it is stored and when it takes effect. For example: "This browser · at once", or "This project · from the next step".
- **Names.** A setting shows its label first and its key after it, for example **Live screen** `LOOPSTER_LIVE_VIEW`. Scripts should match the key.
- **Reset.** Each browser tab (Display, Time, Logo) has a reset button that puts its settings back to the defaults at once. A message offers **Undo** for 10 seconds.
- **Links.** `#settings=<tab>` opens the dialog at a tab, for example `#settings=logo` or `#settings=project`. Old links such as `#controls=history` open the tab that now holds that panel.

The hub and the sessions page show only the browser tabs (Display, Time, Logo).

### Display settings

These settings are kept in this browser only. Another browser or computer starts from the defaults.

| Setting | Choices | What it changes |
|---|---|---|
| **Theme** | System (default), Light, Dark | System follows your computer's light or dark setting, live. The page applies it before it appears, so there is no white flash. |
| **Text size** | Small, Medium (default), Large | How big the text on the page is. |
| **Density** | Comfortable (default), Compact | Compact puts less space between rows and cards, so more fits on the screen. |
| **Clock** | 24 h (default), 12 h | How every time is written, on the page and in chart axes and tooltips: 14:32 or 2:32 PM. |
| **Motion** | Full (default), Reduced | Reduced turns off moving effects. It is also on when your computer asks for reduced motion. |
| **Explanations** | Off, Short (default), Full | How much text explains each chart ([Explanations and tips](#explanations-and-tips)). |
| **Chart colours** | Default, Colour-blind safe | Colour-blind safe uses colours that people with colour blindness can tell apart. |
| **Live screen** | Hidden, Button (default), Open for the running step | Hidden: no Live screen item. Button: an item in the left panel. Open: the screen also opens by itself when a step starts ([Live screen](#live-screen)). |
| **Health in the top bar** | Shown (default), Hidden | The health chips at the top of every page ([Health in the top bar](#health-in-the-top-bar)). |
| **Status colours** | A colour for each state | The colours of the step states: **Finished** (green), **Running** (teal), **Retry** (yellow) and **Halted** (red). They colour the state badges, dots and bars. |

The default status colours are light. If badge text is hard to read on a white background, pick darker ones. Status colours have their own reset.

On a phone the Settings dialog opens as a full-screen sheet.

### The logo

The logo is a lobster. Its colour tells you, at a glance, how your projects are doing:

![The Logo tab of Settings: the lobster in each state, glow width, intensity and size, and the colour and glow of each state](images/web-logo.png)

- The **upper claw** shows the project on screen.
- The **lower claw** shows the worst state of your other monitored projects.
- The **body** (with the moustache) shows the health of this computer and of Loopster. It is teal and does not glow while all is well. It turns **amber** and glows when the computer is very busy or a disk is low on space. It turns **red** and glows when the project on screen stopped unexpectedly (Loopster was killed, crashed or the computer restarted) or waits for a problem on this computer to clear; then the upper claw is red too, and both glow together. Red wins over amber. On the sessions page, red comes from any monitored project; the hub's logo does not show health. Plan usage, pauses, stops you asked for and limits show only on the claws.
- In the word "Loopster", the left **o** follows the upper claw and the right **o** follows the lower claw.
- The two claws glow in turn, half a cycle apart.

| State | Colour | When |
|---|---|---|
| **Stopped** | red, glowing | Loopster stopped with steps left, a limit was reached, a fault or a stage gate holds it up, or the connection was lost. |
| **Usage warning** | amber, glowing | A plan usage window is at or above the usage warning level (90 % by default; Settings › Warnings). |
| **Stopping** | pink, glowing | Loopster runs but is set to stop: a stop flag, a stop after its program, or a pending kit upgrade. |
| **Paused** | grey, no glow | You stopped or paused Loopster in a project that still has steps left. |
| **Running** | purple, glowing | A runner is alive. This includes waits for a run window or a machine slot. |
| **No glow** | purple, no glow | Nothing is running and nothing needs you. |

When several states apply, the order is: stopped, usage warning, stopping, paused, running. Paused never hides an error. The ⓘ beside the logo names the reason and at most three projects ("and n more"). The project on screen is live; other projects' state can lag by up to 20 seconds.

The hub and the sessions page show the worst state of every monitored project on this machine.

**Settings › Logo** changes how the logo looks:

- For each state: the claw colour, the glow colour and **Glows** (on or off).
- **Fade in** and **Fade out** in seconds (0.5 to 10, in steps of 0.5). Unequal times make the glow rise and fall at different speeds.
- **Same timing for every state**: every state uses the Running times.
- **Show on the upper claw** and **Show on the lower claw**: which states each claw shows.
- **Show on the body**: Amber and Red (both on by default). Turn a colour off to keep the body teal for it. Turning red off also stops the body from turning the upper claw red.
- **Glow width** (0.5 to 3×), **Glow intensity** (0.25 to 2×) and **Logo size** (0.5 to 1.5×; phones at most 1×).
- A live preview shows the result.
- **Reset logo** puts the logo back to the defaults and keeps your other settings.

### Project settings

**Settings › This project** holds one form per settings group: **Time settings**, **Models settings** (with an Advanced part), **Budget settings**, **Retries settings**, **Worker settings** and **Runner settings**. Changing a form needs the write token.

1. Edit values. **↺** beside a value removes your change, so the default applies again.
2. Click **Preview and apply (N changes)**. The what-if dialog shows what will change and the effect on the projected finish.
3. Click **Apply**. **Discard** drops the edits instead.

**Runner settings** holds the Live screen, partial messages, stage gates and the limits of the activity log. To turn the [Live screen](#live-screen) on, open **Settings › This project › Runner settings › Live screen** and choose `on`. It needs the `settings.runner` permission.

Below the forms:

- **Presets**: named sets of settings. **Apply…** (what-if first), **Delete…**, **Save current as…**.
- **History**: every change with its time, source (web or CLI) and actor. **Undo…** one change, **Reset overlay…** (drop every change), **Save as defaults…**.
- **All settings**: every setting in a table (Setting, Value, Source, Since), grouped. It is closed by default, and open by default on a read-only server.

Every key is on [Controls](controls.md). A project that runs an older kit shows the forms it cannot use closed and greyed, with the reason. Upgrade its Loopster to use them ([Install](install.md)).

**Settings › Machine** holds the machine policy: limits shared by every project on this machine.

- The most workers active at once, and the slots in use.
- **Memory to keep free** and **Load that stops new starts**: how much room must be left before another step or heavy job starts ([Room for steps and heavy jobs](configuration.md#room-for-steps-and-heavy-jobs)).
- The plan guard: pause new steps above a used % of the weekly or 5-hour window.
- The order of projects (**Up** / **Down**). A project on an older kit shows "not bound by policy".

## Explanations and tips

**Explanations.** Each chart can have text that explains it. Choose how much in **Settings › Display › Explanations**:

![An open tip beside the Unlocked button: what it does, More with when to use it and a caution, and a Learn more link](images/web-tip.png)

- **Off**: no text.
- **Short** (default): a caption and a "Right now" line. "Right now" says what the chart shows at this moment. It follows the project, the level, the zoom, the hidden series, the time zone and the clock.
- **Full**: also "How to read", which explains the marks and lines.

**ⓘ tips.** Most controls have a small ⓘ button beside them. Click it, tap it, or press Enter on it to open its tip:

- The short part says what the control does and what changes.
- **More** shows the rest: when to use it, the default, the range, an example and a caution.
- **Learn more →** opens the matching guide in the Docs viewer.
- A disabled control's tip says why it is disabled.
- Escape, or a click outside, closes the tip. One tip is open at a time.

Tips are on the cards, charts, filters, Settings tabs, Controls drawer, alert events and Warnings. A tip opens beside its button, also inside dialogs. The same text is printed by `python3 loopster/controls.py explain <key>` ([Command line](cli.md)).

## The Docs viewer

📖 **Docs** in the left panel opens these guides inside the page. Set-up installs the public pages and images into `<kit home>/docs/`, and the viewer reads them from there. It needs no internet access.

![The Docs viewer searching for token: the page list on the left, the results with their sections, and the switch for Linux and macOS or Windows commands](images/web-docs.png)

- **Pages and contents**: a list of every page and the headings of the open page.
- **Search**: searches every page.
- **Back and forward** move inside the viewer.
- **OS switch**: puts the Windows (PowerShell) or the Linux/macOS commands first.
- **Copy** buttons on every code block.
- **Links**: `#docs/<page>#<anchor>` opens a page at a heading.

The viewer uses your theme and text size. Links to other web sites open in a new tab. When the pages are missing, the viewer says so: run set-up again ([Install](install.md)). The hub and the sessions page have no Docs viewer, so their tips have no "Learn more".

## Tables

Every table keeps its header row in place while its rows scroll: on the page, in pinned sections and in dialogs. A long table scrolls in its own box, so the rest of the page stays where it is.

## Cards

| Card | What it shows |
|---|---|
| **Runner** | `● running`, `● between steps`, `◐ waiting` or `○ stopped`; the stop flag (`⚑ stop requested (ends after this step)`); a wait with its reason and countdown (usage limit, hold, budget, run window); how many steps are deferred and which; an interrupted step; autostart. Unless the project runs one step at a time, two more lines: **Steps at once** (how many run, how many more fit and why no more) and, when there are any, **Heavy jobs** ([Parallel steps](parallel.md#see-how-many-fit-and-why-no-more)). They are checked every 30 seconds. |
| **Phase** | The running phase, "#n of total" in the queue, wall-clock and working time since it started, steps done of total with a bar. |
| **Current step** | `▶ <step id>`, its title, rung, attempt number and rungs already tried; a clock against the expected time with a bar; tokens so far against the expected tokens. Between steps it names the next step. |
| **Completion** (one phase) or **Build** (several phases) | Percent done, steps done of total, the projected finish time with a countdown, expected time left and time left at the measured pace. |
| **Average step time** | Mean and median actual time per step against the expected mean and median, and the pace (▲ faster or ▼ slower than expected). |
| **Tokens** | Tokens used, done-step tokens against their expected tokens, tokens left at pace and expected, the cost-equivalent in dollars. |
| **Plan limits** | Percent left of the weekly and 5-hour plan limits and when each resets. It shows "not available yet" until Claude Code's status-line hook writes the usage file (`LOOPSTER_PLAN_USAGE`, [Configuration](configuration.md)). |
| **Usage** | Each plan usage window (5 hours, week) as a bar with the percent used, when it resets and when the figure was last read. The bar turns amber at the usage warning level (90 % by default, **Settings › Warnings**) and red at 100 %. A stale or expired figure says so. Click the card for its details. |

## Chips

The chips under the cards switch parts of the page on or off. The browser keeps your choice.

- **Phases (programs)** and **Topics** show or hide those levels in the tree, and **Steps** the step rows.
- **Time**, **Tokens** and **Models** show or hide the matching tree columns and panels.
- **Quality** and **Trial** show or hide their panels, and **Charts** the overview grid.
- **Timeline**, **Activity** and **Logs** show or hide those sections.

## Charts

Every chart has a title, a one-line text summary, a hidden data table for screen readers, **Export SVG** and **CSV** buttons, and clear empty, loading and error states. Hover (or focus with the keyboard) to read values; in the details panels a numbers toggle shows the table instead of the chart. Times follow the [time zone](#time-zone) select.

![The progress line graph with its projection band and expected-pace line](images/web-progress-graph.png)

**Progress line graph** (top of the overview, full width). How far along each project, phase, topic or step list is, and when it will finish. Choose the level (project, phase, topic, step) and the unit (% of steps, % of expected time, or a count of steps). Pick a range preset, or drag to zoom; **Reset** returns. Pick series and toggle them in the legend, and click a line to drill down. The dashed line is the projection. The shaded band around it is where the finish most likely falls (the middle half of the estimates). The dotted line is the expected pace, shaded bands are the waits, and markers are the finished steps.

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

The Details section also has tables:

- the build table per phase;
- done by model · effort, and remaining by model · effort;
- the done steps, sortable by ended, duration, pace and tokens;
- the remaining steps.

## The tree

![The tree with a running step and its live counter](images/web-tree.png)

The tree lists the phases of the build (archived, active and queued), their topics and their steps. Filters above it: **State** (done, running, pending, deferred), **Model · effort**, **Topic** and a **Search** box (step id, name, phase); **clear filters** resets them. Click a row's arrow to open or close it.

| Column | Meaning |
|---|---|
| Name | Phase, topic or step id and title |
| State | The state dot or triangle and its word ([States and colours](#states-and-colours)), with the finish or start time |
| % | How much of the row's work is done, weighted by time ([The percent column](#the-percent-column)) |
| Expected | Expected time from the step's `est:` tag (summed for phases and topics) |
| Actual | Measured time (live for the running step) |
| Pace | Expected ÷ actual: above 1 is faster than expected |
| Exp. tokens | Expected tokens from the `tok:` tag |
| Tokens | Tokens used |
| Ratio | Tokens ÷ expected tokens |
| Model · effort | The rung the step is tagged with |
| Final | The rung that finished it (after escalations) |
| Tries | Number of attempts |
| Reading, Working, Read %, Read tokens, Work tokens | How much of the step's time and tokens went to reading and to working ([Concepts](concepts.md)) |

When the page is unlocked, pending rows also carry buttons:

- **rung…** overrides the rung of a pending step or topic. An override badge shows on the row.
- **note…** adds a note under the step.
- **defer…** and **un-defer**.

Each opens a dialog that previews the change before it is sent.

### Finish times

A finished step shows the time it finished next to its state, and a running step the time it started. Hover over the time for the full date. Times follow the [time zone](#time-zone) and the clock setting.

### The percent column

The **%** column says how far along a row is by time, not by count of steps. Each step weighs the larger of its expected time and its actual time.

- A finished step counts in full.
- A running step counts the time it has run so far, at most 99 %.
- A pending or deferred step counts nothing yet.
- A phase, topic or parent step adds up every step below it, and its figure moves live while a step runs.

So one long step that is half done moves the phase more than a short step that has finished.

### Nested steps

A step that was inserted under another one sits below it in the tree. `S028a` and `S028dx` sit under `S028`, and `S013y1` under `S013y`; `S0281` is a step of its own. The parent row gets an arrow to open or close its sub-steps. A sub-step listed in another topic still shows under its parent. Nesting changes only the display: the order of work and the step's prerequisites stay as they are.

### Live counters

The **Actual** column ticks every second while a step runs.

- A step's time is the sum of its attempts, plus the running attempt so far.
- A parent step adds its own time and the time of its sub-steps.
- A topic adds its steps, a phase its topics and the build its phases.
- Waits (usage limits, holds, faults) never count as work time.

When parallel steps overlap, a row also shows its wall-clock span beside the work time, because the work time can then be longer than the time that passed.

### States and colours

Every step has a dot, and every phase, topic or parent step a triangle. The word in the State column takes the colour of its dot or triangle.

| Mark | Colour | Meaning |
|---|---|---|
| ● | green, steady | Finished, even after several attempts. |
| ● | teal, blinking | Running on its first attempt. |
| ● | yellow, blinking | Running again: a second attempt or later. |
| ● | magenta, steady | Halted: deferred, stuck, blocked, parked, waiting on a fault or a usage limit, or a failed attempt with nothing running. |
| ○ | grey, hollow | Not started. "held: waits for …" means a blocked step holds it up. |

A triangle takes the most urgent state below it: halted, then running again, then running. It is green only when every step below it has finished. Dots and triangles blink while they run, and the words never blink. You can change the colours in **Settings › Display › Status colours**. Click a dot to open the step's Work tab.

## Step details

![Step details of an escalated step: attempts, PROGRESS entries and commits](images/web-step-details.png)

Click a step in the tree, or a point in a chart, to open **Step details**. Its tabs:

| Tab | What it shows |
|---|---|
| **Overview** | The step's full text and every attempt with rung, time, tokens and outcome. |
| **Work** | What the step is doing now, or what it did ([The Work tab](#the-work-tab)). |
| **How it went** | Whether the step was early, on time or late, and why ([How it went](#how-it-went)). |
| **PROGRESS entries** | The step's entries in `PROGRESS.md`, with filters by status and attempt. |
| **Commits** | The step's commits, with a filter on file paths that also matches the commit title. |
| **Log** | The runner's log lines about this step. |

**Open in Controls** goes to the right panel of the drawer. A done step has **Undo step…**: it shows which commits would be reverted, then reverts them and queues the step again ([Undo](undo.md)).

### The Work tab

The Work tab follows the step's state:

- **Running**: a live feed of what the session does, refreshed every 2 seconds. It shows the files touched, and the time and tokens so far against the expected ones. The feed scrolls by itself; scroll up to pause it.
- **Finished**: "What it did": the PROGRESS fields, each attempt with a replay, the session's final message, and the files changed with their diffs.
- **Waiting**: why the step waits and what would let it go on.

The feed and the diffs can hold code and command output, so they need a token with the Work view permission (`view.work`). Locked, or on a read-only server, the tab shows only the PROGRESS entries, the commit titles and a line on how to unlock. The page then asks the server for nothing more and keeps nothing.

### How it went

**How it went** is a short report on a finished step. The **Finished steps** section shows the same verdict in its own column.

![How it went for a finished demo step: late by 2.3 times, retried, and moved from opus-medium to opus-high after the first attempt made no progress](images/web-how-it-went.png)

- **The verdict**: early (under 75 % of the expected time), on time (within 25 %), late with its ratio (for example "late ×1.6"), or "no estimate".
- **The marks**: ↻ retried, ⇧ moved to a stronger model or more effort, ⏸ waited, ⚠ environment fault.
- **The reasons**, most important first. They come from the step's metrics, the runner's log, the session's record, and the `Why:`, `Delays:` and `Issues:` lines the worker wrote in PROGRESS.
- **A time bar**: thinking, tests, builds and installs, waits, and other work. Waits show apart, as "not counted".
- **The attempts**: rung, outcome, time, why each one ended, and what changed for the next one.

Unlocked, the report also lists the longest commands and the commands that ran many times. Locked, those lists are hidden. In **Finished steps**, the **Late**, **Retried** and **Upgraded** filters pick steps by their report. The same report is printed by `python3 loopster/status.py --report <step id>` ([Command line](cli.md)).

## Timeline

![The timeline: one lane per phase and topic, one bar per attempt](images/web-timeline.png)

The **Timeline** is a Gantt view of every step attempt. It has one lane per phase and topic and bars coloured by rung. A marker shows the outcome (done, retried, escalated, failed), and shaded bands show where the runner waited. Drag across it to zoom in, double-click to reset, pan sideways with Shift + wheel while zoomed, and click a bar for its Step details.

## Activity

![The activity heatmap: steps done by hour and day](images/web-activity.png)

**Activity** is the **Activity heatmap** of steps done by hour and day over the last 28 days, shifted to the chosen time zone. Below it, **Logs** lists the runner's log events, newest first, with an **Event type** filter.

## Live screen

The **Live screen** shows the running step's session as in a terminal: what the AI writes, the commands it runs and their output. It only watches: nothing you type there reaches the step.

![The Live screen following a demo step: the session's start, the commands it ran, an edit with removed and added lines, and the running test with its timer](images/web-live.png)

**Turn it on.** The project must allow it: **Settings › This project › Runner settings › Live screen** set to `on` (`LOOPSTER_LIVE_VIEW`, off by default). Your browser then chooses how it shows, in **Settings › Display › Live screen**:

- **Hidden**: no Live screen item.
- **Button**: a ⏵ **Live screen** item in the left panel.
- **Open for the running step**: it also opens by itself when a step starts, once per step.

The address `#live` opens it too, and Escape or **✕** closes it. It needs a token with the Live screen permission (`view.live`).

**Follow mode.** By default the screen follows the work. When a step ends and the next one starts, it moves on by itself, also into the next phase. Between steps and during waits it says what the runner waits for.

**Parallel steps.** Tick in the picker which running steps to show (all by default). Show them as tabs or as a grid of 1, 2 or 4 panes. Pin a pane to keep it on one step, even after that step ends. Your picks, pins and layout are kept in this browser.

**The screen button on every step.** Each step row has a screen button:

- On a running step it opens the screen pinned to that step, live.
- On a step that ran before, it opens the history: every attempt from its first line, with a separator per attempt (rung, model, outcome, why it ended). A list jumps to an attempt, and older lines load as you scroll. Every line is plain text, so the browser's find works.
- On a step that has not started, the button is disabled.

**What to expect.**

- A long command shows only a timer until it ends. The session reports a command's output when the command is done.
- Text arrives one message at a time. To see it word by word, set `LOOPSTER_LIVE_PARTIAL` to `on`; only Claude sessions send text that way.
- Keys, tokens, passwords and credentials in links are masked as `***`. Masking catches the usual patterns, not every secret, so share the screen with care.
- Each attempt's record is kept for 30 days (`LOOPSTER_ACTIVITY_KEEP_DAYS`). Set it to `0` to keep every history ([Settings reference](controls.md)).

## Logs

📜 **Logs** in the left panel opens Loopster's events, live and newest first. The badge on the button counts new problems since you last looked; opening the dialog clears it.

Filter the events by kind, such as step done, attempts, escalations, waits, environment faults, blocked steps and stage gates. The kind "owner action" covers a phase queued, started or archived, and rung trials. Scroll to the end to fetch older events.

## Filters and links

Every filter on the page works the same way:

- The browser remembers it, and the page address keeps it. Copy the address to share the same view.
- **Clear all** resets every filter of that list.
- A line "showing N of M" says how many rows the filters keep.
- In the tree, a row that matches keeps its phase, topic and parent steps on screen, so you see where it sits.

## Warnings

⚑ **Warnings** in the left panel lists things to check soon. None of them stops Loopster. The badge is amber while there are warnings you have not seen, and muted once you have seen them all.

![The Warnings section with its Project, Kind and Severity filters and a Show seen box, listing five warnings, each with what to do, a link and a Seen button.](images/web-warnings.png)

| Kind | Warnings |
|---|---|
| Account and machine | Plan usage approaching its limit; plan usage unknown; another account near its limit; a hub host unreachable; a web token expiring; disk space low; a machine policy holding a project back; the machine overloaded (very busy); the web dashboard had stopped (shown for 24 hours after it started again, for your information). |
| Project | A runner stopped unexpectedly (the computer restarted, it crashed or was killed, and nobody asked it to stop); project paused; project not monitored; project idle; autostart off with steps pending; a kit upgrade waiting; a scheduled control pending; uncommitted changes Loopster did not make; budget nearly used. |
| Step | A step running long; a step using many tokens; a step retried or upgraded. |
| Records | Brief or knowledge files out of date; plan checker warnings; owner queue lines not seen. |

Each warning says what to do in plain words. **Seen** marks a warning as read, and **Show seen** brings seen ones back. Filter by project, kind and severity; the address keeps the filters.

The levels:

- **Usage warning level**: **Settings › Warnings**, 90 % by default (50–99). The logo, the Usage card and the plan usage warning use it.
- **Running long**: a step past 150 % of its expected time (`LOOPSTER_WARN_TIME_PCT`).
- **Many tokens**: a step past 150 % of its expected tokens (`LOOPSTER_WARN_TOKENS_PCT`).
- **Machine overloaded**: a figure of this computer past its warning level, such as less than 10 % of memory free ([Machine-load warning levels](configuration.md#machine-load-warning-levels)).

**Runner stopped unexpectedly** says when Loopster last worked on the project and why it stopped, and goes away once the runner starts again ([Troubleshooting](troubleshooting.md#the-runner-stopped-after-a-reboot)). **Machine overloaded** lists every figure past its level; a disk already in the "disk space low" warning is not repeated there. Both change when the facts change, so a warning you marked Seen comes back only when something new happens.

### The machine load line

The **This machine** card on the [Overview page](overview.md) has a **Machine** line: how busy this computer is right now. It shows only the figures this system provides:

- **Load per processor**: how many tasks wait for each processor; 1 means fully used (Linux, macOS).
- **CPU pressure**: the share of time tasks waited for a processor (Linux).
- **Processors busy**: how busy the processors are (Windows).
- **Memory** and **disk**: how much is still free.

The server reads these figures in the background, at most every 30 seconds, so the page never waits for them. When a figure passes its warning level, the Warnings list says so. The same figures are in `loopster doctor` (the `machine` line).

The same list is in the terminal: the Warnings section of `status.py`, one line in `status.py --steps`, and `status.py --json` ([Command line](cli.md)). A project with monitoring off is never read for warnings.

## Monitoring

The ◉ **Monitor** switch turns reading a project on or off in this dashboard. It is also in the project picker, the Projects section and on the hub's project card.

When monitoring is off:

- The page shows "Monitoring is off for <name>" with a **Turn monitoring on** button, and the project's dot becomes a hollow ring.
- The dashboard stops reading that project: no page, chart or alert of the web server reads it.
- The project itself keeps going: its runner, `status.py`, the terminal dashboard, its metrics and logs, and its own notifications.

Turn it back on and everything recorded meanwhile shows. Other open pages see the change within 20 seconds. The choice is kept for the whole machine, and it needs the `view.monitor` permission.

## The Controls drawer

![The Controls drawer docked beside the page, unlocked](images/web-drawer.png)

🎛 **Controls** in the left panel opens the drawer. It holds actions on the chosen project now; the settings are in [Settings](#settings).

- On a wide window (1200 px or more) it docks on the right, and the page stays usable beside it.
- Drag its left edge to resize it between 360 and 720 px. You can also focus the edge and use the arrow keys.
- On a narrower window it covers the page. On a phone it is full width, with a **✕ Close** button.
- The link `#controls` opens it directly. The drawer also opens by itself once after you unlock.

![The drawer on a phone-sized screen](images/web-drawer-mobile.png)

The drawer head repeats the lock and the runner's state line. It has the quick actions **Stop after step**, **Resume** and **Pause…**. The body starts with the kit line: the project's kit version and what it can do here ("Available here: …"). Then come these panels, in this order:

| Panel | What it holds |
|---|---|
| **Runner** | The state line and facts: stop flag, stop after phase, pause, kill pending, upgrade, autostart, and **why waiting** with a live countdown. See the buttons below the table. |
| **Steps at once** | How many steps may run side by side: **Automatic** (as many as the computer has room for) or **A number** from 1 to 64 ([Parallel steps](parallel.md#set-your-own-number)). |
| **Questions** | The open questions of a stage gate, to answer on the page ([Writing programs](writing-programs.md)). |
| **Schedule** | Pauses and other controls planned for a later time ([Scheduled controls](scheduled-controls.md)). |
| **Tasks and queue** | **Note for every remaining step**; **Append step** (text, rung, `est`, `tok`, `Verify:`, with a preview of the line); **Queued phases** with **Up** / **Down**, **Hold** / **Release**, **Remove…** / **Restore**; **Queue phase** (a name and its steps). |
| **Requests** | Requests still waiting for the runner, with the reason and **Cancel**, and the last 10 that failed or were cancelled. |
| **Overrides (rung and tests)** | The overrides set with the tree's **rung…** buttons, and test levels set for a step or topic: target, value, **Clear**. |

The Runner panel's buttons:

- **Stop after step** and **Resume**.
- **Stop after phase…**, with the option **Stay stopped**, and **Cancel stop after phase**.
- **Pause…** (until a time, for N hours, or until released) and **Release**.
- **Kill now…** ends the running attempt. Pick Retry on the same rung, Escalate, Defer the step or Stop the runner, then type the step id to confirm.
- **Autostart** on or off.
- **Upgrade at next step** or at the next phase, and **Cancel upgrade**.
- The **Max iterations** form with **Set**.

A result line shows the outcome of the last action. A disabled button says why, in a "Disabled (…): reason" line.

Every change goes through a confirm or **what-if** dialog. It shows what will change before you apply it. `controls.py` applies the changes and records them in History. The runner carries out runner requests between steps.

## The write token

Viewing needs no token. Every change needs the write token that `--start` (or `--token`) prints as part of the address: `http://127.0.0.1:8765/#token=<token>`. That token is the admin token: it can do everything. To let someone else do only some things, give them a scoped token instead; see [Tokens and permissions](tokens.md).

![The lock in the top bar, unlocked, with the token shown as dots](images/web-lock.png)

- **Unlock**: open the printed address, or click **🔒 Locked** and paste the token or the whole address. The page moves the token out of the address bar at once.
- **Per tab**: the token lives only in that tab's `sessionStorage` (never in `localStorage`, a cookie, the address bar or a log). A new tab or window starts locked; closing the tab forgets it.
- **Lock**: click **🔓 Unlocked** to forget the token in this tab.
- **Rotate**: **Rotate token…** in **Settings › Access** makes a new token. This tab keeps working with it; every other tab, and every copy of the old address, is locked out at once. `--token` prints the new address for another tab. Restarting the server with `--start` also makes a new token.
- **Wrong token**: the lock shows "Locked: token rejected" and forgets it. Five wrong tokens within 60 seconds block every change for 60 seconds (HTTP 429).
- **Read-only mode**: `--read-only` starts a server with no write route and no token. The lock shows **🔒 Read-only**, the drawer shows values only ("Controls: values only, the server is read-only"), and nothing on the page can change a project. Use it to show the dashboard to someone, or for the demo.

![A read-only server in the dark theme](images/web-read-only.png)

## Alerts

**Settings › Notifications** sets the browser alerts. The page raises an alert when something needs you. Each event has three switches: **List** (the page's alert list), **Pop-up** (a desktop notification) and **Sound**. Pop-ups and sounds are off until you turn them on.

| Events | Urgent |
|---|---|
| Verify failed, Step stuck or deferred, Runner stopped, Environment fault, Step blocked, Waiting on blocked steps, Owner action needed, Claude Code sign-in expiring | yes |
| Phase finished, All done, Merge conflict, Limit fallback, Owner-queue line, Usage-limit wait, Hold, guard, budget or window wait, Step over k × expected time, Blocked step back, Step repeating | no |
| Step finished, Change by another actor, Skipped ahead past a blocked step, Pitfall learned | no, and off in the list by default |

"Step over k × expected time" fires when a step runs more than k times its expected time. k is the setting `LOOPSTER_RELATIVE_CAP`, or 2 when that setting is off.

The other settings:

- **Enable desktop pop-ups** asks the browser for permission. Pop-ups show only while a tab of this page is open.
- **Volume**, with **Test** and **Test urgent**. An urgent alert has its own falling two-tone sound. When the browser has not started sound yet, click the page once.
- **Quiet hours**: no sound or pop-up between two times, in the page's time zone (22:00 to 07:00 by default). The list still fills.
- **Repeat urgent alerts**: an urgent alert sounds again every N minutes (5 by default, 1–120) until you click **Acknowledge** on it.
- **Clear** empties the list. **Reset browser alerts** puts every alert setting back to the defaults, with **Undo** for 10 seconds.

🔔 **Alerts** in the left panel mutes sounds and pop-ups; the list still fills. When the browser blocks sound, the button says "Click to enable sound".

Alerts come from the open tab only: close every tab and nothing alerts. The settings are kept in this browser, and nothing is sent anywhere else. The sounds are made in the page, with no sound file. Alerts by e-mail or chat, which work without a tab, are on [Notifications](notifications.md).

## Time zone

**Settings › Time** sets the zone of every time, chart axis and heatmap cell, as a GMT offset (for example GMT+3 or GMT−5). It also has the clock (24 h or 12 h).

- The page starts with the machine's `LOOPSTER_TZ` setting from `<kit home>/config.env`. It can be `local` (this browser's zone), a zone name such as `Europe/Berlin`, or an offset such as `+3`.
- A zone you choose is kept in this browser and wins.
- It changes only the display. Run windows and other settings keep their own zone ([Configuration](configuration.md)).

## Remote access through an SSH tunnel

The server listens on `127.0.0.1` only, so no other computer can reach it directly. To open it from your laptop, forward a local port through SSH to the machine that runs Loopster (the "server"). Use the **same port number on both ends**: the server accepts only the addresses `127.0.0.1:<its port>` and `localhost:<its port>`, so a different local port gets "403 Forbidden".

1. On the server, start the dashboard (`--start`) and note the address it prints. Its second line is the tunnel command with your user and host name filled in (set `LOOPSTER_SSH_HINT` in `config.env` to change that part).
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

**WSL2.** When Loopster runs inside WSL2 on the same Windows computer, no tunnel is needed: start the dashboard inside WSL and open `http://localhost:8765/` in the Windows browser. WSL2 forwards `localhost` to Linux by default. If it does not (an old WSL or `localhostForwarding=false`), turn on mirrored networking: add `networkingMode=mirrored` under `[wsl2]` in `%UserProfile%\.wslconfig` and run `wsl --shutdown`.

**Linux / macOS (bash)**, inside WSL:

```bash
python3 ~/.claude/loopster/web/server.py --start
```

**Windows (PowerShell 7)**, to restart WSL after changing `.wslconfig`:

```powershell
wsl --shutdown
```

## Troubleshooting

**The page does not load.**

- Is the server running? `--status` exits 0 when it runs and 3 when it is stopped; start it with `--start`.
- Is it on the port you open? The address printed by `--start` or `--token` has the right port (another may be set with `--port` or `LOOPSTER_WEB_PORT`).
- "Address already in use": another program holds the port. Stop it, or start the dashboard with `--port <other>`.
- "403 Forbidden": the address is not `127.0.0.1:<port>` or `localhost:<port>` of the server, usually a tunnel with a different local port. Use the same port on both ends.
- Remote: is the tunnel still open? An SSH session that dropped closes it.
- A project is missing from the Project list: put its folder under `LOOPSTER_WEB_ROOTS` or start the server with `--root <repo>`.

**Linux / macOS (bash)**

```bash
python3 ~/.claude/loopster/web/server.py --status; echo "exit $?"
python3 ~/.claude/loopster/web/server.py --token          # the address with the right port
tail -n 20 ~/.claude/loopster/web/state/loopster-web.log       # the server's own log
```

**Windows (PowerShell 7)**

```powershell
python "$HOME\.claude\loopster\web\server.py" --status; "exit $LASTEXITCODE"
python "$HOME\.claude\loopster\web\server.py" --token
Get-Content "$HOME\.claude\loopster\web\state\loopster-web.log" -Tail 20
```

**No write controls (buttons greyed, "Unlock to change").**

- The tab is locked: click **🔒 Locked** and paste the token. A new tab always starts locked.
- The lock shows **🔒 Read-only**: the server was started with `--read-only`. Stop it and start it with `--start`.
- "Locked: token rejected (server restarted or rotated?)": the token was rotated in another tab or the server was restarted. Get the current address with `--token`.
- Changes answer "too many bad tokens; try again in a minute": wait 60 seconds, then unlock with the right token.
- Panels greyed with "Needs kit …": that project runs an older kit. Upgrade its Loopster.
- A request stays in Requests as pending: the runner carries requests out between steps; it waits for the running step to end. A stopped runner carries them out when it starts.

## Security model

- **Local only.** The server binds `127.0.0.1`, never another address. Remote access goes through SSH, so SSH does the authentication and the encryption; the dashboard has no login of its own and needs no HTTPS.
- **Viewing needs no token.** Anyone who can open `127.0.0.1:<port>` on that machine can read the dashboard: step titles, logs, PROGRESS entries and commit subjects. That is every local user, and anyone you give a tunnel. Do not run it on a shared machine whose other users must not see your projects, or use `--read-only` and a firewall rule.
- **Changes need the write token.** A fresh random token (32 bytes) per start, kept in `<kit home>/web/state/token`, readable only by you (mode 0600). The server reads it from that file, never from the command line or the environment. The page keeps it per tab in `sessionStorage` and sends it in a header, never in a URL.
- **Every change request is checked in this order**:
  1. a fixed list of routes;
  2. the Host header: `127.0.0.1:<port>` or `localhost:<port>` only, which blocks DNS-rebinding attacks;
  3. the Origin header: this server only, which blocks other web sites from posting;
  4. a JSON content type and a size limit of 16 KB;
  5. the bad-token lock-out: 60 seconds after 5 bad tokens within 60 seconds;
  6. the token, compared in constant time.
- **No outside code.** The page loads only its own files, under a strict Content-Security-Policy (`default-src 'self'`), and needs no internet access.
- **The server never writes a project's files by itself.** It reads them, with read-only git commands. It hands every change to `controls.py`, which records it in History with the actor `web:<id>`. A `--read-only` server has no write route at all. Runner requests (stop, pause, kill, upgrade) are carried out by the runner.
- **The workers are the larger risk.** The dashboard does not limit what a worker session may do; that is the sandbox setting. See [Security](security.md) and [Sandboxed workers](sandbox.md).

On Windows the token file sits in your user profile, which other standard users cannot read; the server log and pid live in the same folder.

## Windows

![The dashboard served on Windows, demo data](images/windows/win-web-overview.png)

The page and every control work the same on Windows. Differences: `--start` runs a detached process instead of a tmux session, `python` replaces `python3`, a named time zone needs the `tzdata` package, and paths use `\`.

Next: [Controls](controls.md) · [Terminal dashboard](terminal-dashboard.md) · [Command line](cli.md) · [Troubleshooting](troubleshooting.md) · [Security](security.md)
