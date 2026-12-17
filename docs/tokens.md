# Tokens and permissions

This page explains who may change things on the [web dashboard](web-dashboard.md), and how. You can give other people, or other browser tabs, a token that can do only what you allow. It covers the admin token, creating scoped tokens in the terminal and on the page, every permission and its risk, the presets, expiry, revoking, rotating and the [hub](glossary.md).

Contents: [Two kinds of token](#two-kinds-of-token) · [The admin token](#the-admin-token) · [Create a scoped token in the terminal](#create-a-scoped-token-in-the-terminal) · [Create a scoped token on the page](#create-a-scoped-token-on-the-page) · [Using a scoped token](#using-a-scoped-token) · [Presets](#presets) · [Expiry and scope](#expiry-and-scope) · [Revoke a token](#revoke-a-token) · [Rotate the admin token](#rotate-the-admin-token) · [Tokens and the hub](#tokens-and-the-hub) · [Every permission](#every-permission) · [If something goes wrong](#if-something-goes-wrong)

## Two kinds of token

Looking at the dashboard needs no token. Changing anything does, and so does reading a few private things, such as chat logs or your Claude Code sessions.

- The **admin token** can do everything. It belongs to you, the person who installed Loopster on this machine.
- A **scoped token** can do only the permissions the admin ticked when it was made. It can be limited to some projects, to some remote computers, and to a number of days.

A scoped token is useful when someone else should pause a runner or read the live work, but must not change settings or queue new work. It is also a safer choice for a browser tab you leave open.

## The admin token

The web server makes a new admin token each time it starts with `--start`. You get it as part of the address it prints:

```bash
python3 ~/.claude/loopster/web/server.py --start    # prints http://127.0.0.1:8765/#token=<admin token>
python3 ~/.claude/loopster/web/server.py --token    # prints the address with the token again
```

```powershell
python "$HOME\.claude\loopster\web\server.py" --start
python "$HOME\.claude\loopster\web\server.py" --token
```

Only the user who owns the Loopster kit on this machine can print it. The admin token holds every permission, including the two that no other token can get: managing tokens (`admin.tokens`) and rotating the admin token (`admin.rotate`). How to unlock the page with it is on [Web dashboard, the write token](web-dashboard.md#the-write-token).

## Create a scoped token in the terminal

The `loopster token` command works without the web server. Only the user who owns the kit can run it: anyone else is refused.

1. See the permissions and presets you can pick from:

   ```bash
   loopster token catalog
   ```

   ```powershell
   loopster token catalog
   ```

   You see every permission with its group, what it allows and its risk, then the three presets.

2. Create the token. Give it a short label, then a preset, single permissions, or both:

   ```bash
   loopster token create --label helper-phone --preset operator --platform demo-shop --expires 7d
   ```

   ```powershell
   loopster token create --label helper-phone --preset operator --platform demo-shop --expires 7d
   ```

   You see the token's id (such as `t1a2b3c4d`), its secret and a link like `http://127.0.0.1:8765/#token=lt1.t1a2b3c4d.…`.

3. Copy the secret or the link now and give it to the person safely. **It is shown only once.** Loopster keeps only a fingerprint of it (a SHA-256 hash), so nobody can show it again.

The options of `loopster token create`:

| Option | What it does |
|---|---|
| `--label <text>` | A name you will recognise, 1 to 32 letters, digits, `.`, `_` or `-`. Two active tokens cannot share a label. |
| `--preset <name>` | Start from `viewer`, `operator` or `editor` (see [Presets](#presets)). |
| `--perm <id> …` | Add single permissions by id (see [Every permission](#every-permission)). |
| `--platform <id> …` | Limit the token to these projects. Without it, the token works for every project. |
| `--host <name> …` | Limit the token to these remote computers of the hub. Without it, every host. |
| `--expires <n>d` or `never` | How long it lasts: 1 to 365 days, or never. The default is 30 days. |
| `--json` | Print the answer as JSON, for scripts. |

Other subcommands:

```bash
loopster token list              # every token: id, label, permissions, scope, dates, state
loopster token show t1a2b3c4d    # one token with each permission and its risk
loopster token revoke t1a2b3c4d  # end one token
loopster token revoke-all        # end every scoped token (asks first; --yes skips the question)
```

The same commands work in PowerShell.

## Create a scoped token on the page

1. Unlock the page with the admin token.
2. Open **⚙ Settings** and its **Access** tab. The **Tokens** panel shows only for the admin token.
3. Type a label. Click a preset button, or tick single permissions in the list. Each one says what it allows and shows its risk; "runs code" is red.
4. Pick the projects (all, or a list), the hosts (all, or a list) and the expiry (30 days, a number of days, or never).
5. Click create. A dialog shows the secret and its `#token=` link with **Copy** buttons. Copy them now: the dialog warns that the secret cannot be shown again.

Below the form, a table lists every token with its label, scope, last use, expiry and state (active, expired or revoked).

![The Tokens panel: a label field, preset buttons and the first permissions, each with what it allows and a risk badge; below, the table of two active tokens with their scope, expiry and a Revoke button. No secret is shown.](images/web-tokens.png)

## Using a scoped token

Open the link, or click **🔒 Locked** on the page and paste the secret. The page works as with the admin token, with three differences:

- The lock menu shows the token's label, its expiry and its permissions.
- Every button the token cannot use is greyed out. Its tip says which permission it needs, such as "needs permission runner.kill".
- The Tokens panel and **Rotate token…** are hidden.

![The page unlocked with a scoped token called night-operator: the lock shows its label, and the Controls panel greys out the buttons it may not use, with lines such as "needs permission runner.kill".](images/web-scoped.png)

If the token is revoked or expired, the page locks again at the next request. Live streams it opened, such as the Work view, close within 2 seconds.

## Presets

A preset is a starting set of permissions. After picking one you can add or remove single permissions.

| Preset | What it holds |
|---|---|
| `viewer` | Read the private views: `view.work`, `view.live`, `chat.view`, `sessions.view`, `hub.view`. |
| `operator` | `viewer`, plus the runner buttons (`runner.pause`, `runner.release`, `runner.resume`, `runner.stop`, `runner.stop-after-program`, `runner.kill`), scheduled controls (`schedule.add`, `schedule.cancel`), `notify.test`, `hub.actions`, `request.retry-now`, `view.monitor` and `queue.seen`. |
| `editor` | `operator`, plus every settings permission except `settings.worker` and `settings.safety`, the Requests and Queue groups, `editor.drafts`, `chat.note` and `hub.full`. |

No preset holds the risky machine items: `settings.worker`, `settings.safety`, the machine policy group, `scheduler.start`, `runner.autostart`, `runner.upgrade`, `chat.background`, `chat.cloud`, `chat.channel`, the cloud permissions or `accounts.manage`. You add those one by one, if at all.

**Watch out:** the `editor` preset holds `settings.reset` and `settings.presets`. They are marked "runs code" because they can undo a change to the worker or safety settings, even though the token cannot change those settings directly.

## Expiry and scope

- **Expiry.** A token lasts 30 days unless you pick another number of days or never. An expired token works like a revoked one.
- **Projects.** A token can be limited to a list of projects. Permissions marked `machine` in the table change the whole machine, so they need a token for all projects. Creating a token that mixes them with a project list is refused.
- **Hosts.** The host list limits only what the token can do through the [hub](#tokens-and-the-hub).

## Revoke a token

A revoked token stops working at its next request, everywhere.

- Terminal: `loopster token revoke <id>`, or `loopster token revoke-all` for every scoped token.
- Page: **Revoke…** beside a token in the Tokens panel, or **Revoke all…** below the table. Each asks you to confirm.

Revoke all leaves the admin token working. To end every access at once, revoke all and then [rotate the admin token](#rotate-the-admin-token).

## Rotate the admin token

**Rotate token…** in **⚙ Settings › Access** makes a new admin token. The tab you click it in keeps working. Every other tab and every copy of the old address is locked out. Restarting the server with `--start` also makes a new admin token. Scoped tokens are not touched by a rotation: revoke them if you want them gone too.

## Tokens and the hub

The hub is a dashboard that also shows the projects of your other computers, reached through SSH ([Hub](hub.md)). Since Loopster 4.12 a project on another machine offers almost everything a local one does: the Live screen, sessions, accounts, plan usage, chat and cloud sessions too. These permissions decide what a token can do there, for the machines in its host list:

- `hub.view` reads everything on a machine: its projects, controls and schedule, Live screen, chat log, stage gates and problems. With `sessions.view` it also shows that machine's accounts, plan usage, sessions and cloud sessions.
- `hub.actions` adds the runner buttons, retrying a blocked step and the schedule. It includes `hub.view`.
- `hub.full` adds everything else: chat messages, cloud sessions, settings, notes, new steps, the queue, the program editor, upgrades, start at boot, stage gate answers and the machine scheduler. It includes `hub.actions`.
- `hub.machines` shows the machines the hub found from your SSH sessions, creates the hub keys, and hides or removes a machine.
- `hub.levels` sets how much this hub may do on a found machine. It is marked "runs code", because it can open the way to full control.

A request through the hub also needs the permission the same request needs at home. For example, pausing a remote runner needs `hub.actions` and `runner.pause`, and sending a chat message to a background session there needs `hub.full` and `chat.background`.

Each machine has two levels too ([Levels on both sides](hub.md#levels-on-both-sides)): the one this hub sets for it, and the machine's own `remote_control` setting (`off`, `view`, `actions` or `full`). The hub uses the lower of the two, and the token's permissions come on top. The lowest always wins. A machine with no setting counts as `off`, which shows only its projects' progress.

A few things never work through the hub, whatever the token holds. Accounts are added or removed, and hooks installed or removed, only in a terminal on that machine. A machine's web tokens belong to that machine alone. Its `remote_control` and `channel` settings can be changed only by someone on that machine.

**Warning.** With full control on both sides, Claude on that machine follows the hub's instructions and can do anything the machine's user can do there. A token holding `hub.full` gives that power to whoever holds the token. Give it only to people you would let work on that machine.

## Every permission

The risk column says what the holder can do with it:

- **view sensitive**: read private things, such as live work, chat logs or session names.
- **change**: change how Loopster runs, such as pausing it or changing a setting.
- **runs code**: make workers, sessions or remote computers follow new instructions. Give these only to people you would let edit your project. A note to a step, an appended step, a queued program or a chat message is read by Claude as your own words.
- **admin only**: only the admin token holds it; it can never be given to a scoped token.

The scope column says where it applies: `platform` is one project, `machine` is this whole computer, `host` is a remote computer through the hub. `loopster token catalog` prints the same list.

| Permission | What it allows | Risk | Scope |
|---|---|---|---|
| **Runner** | | | |
| `runner.pause` | Pause the runner (now, for hours, until a time, indefinitely). | change | platform |
| `runner.release` | Release a pause or an owner hold. | change | platform |
| `runner.resume` | Resume or start the runner now. | change | platform |
| `runner.stop` | Stop the runner. | change | platform |
| `runner.stop-after-program` | Stop after the current program, and cancel that. | change | platform |
| `runner.kill` | Kill the running step (confirm = its id). | change | platform |
| `runner.autostart` | Turn start at boot on or off. | change | platform |
| `runner.upgrade` | Schedule a kit upgrade of the project's Loopster. | change | platform |
| **Schedule** | | | |
| `schedule.add` | Add a scheduled control (every kind). | change | platform |
| `schedule.cancel` | Cancel a scheduled control. | change | platform |
| `scheduler.start` | Start the machine scheduler. | change | machine |
| **Requests** | | | |
| `request.note` | Add a note to a step (it wins over the step's wording). | runs code | platform |
| `request.append-step` | Append a step to the running program. | runs code | platform |
| `request.defer` | Defer a step. | change | platform |
| `request.undefer` | Bring a deferred step back. | change | platform |
| `request.undo-step` | Undo a finished step (revert its commit, untick it). | change | platform |
| `request.cancel` | Cancel a pending request. | change | platform |
| `request.retry-now` | Re-check a blocked step now, or end the current wait's back-off. | change | platform |
| `request.resolve` | Mark a blocked step resolved: it runs next without a check. | change | platform |
| `request.skip` | Set a step aside now (block it, park its work, skip ahead). | change | platform |
| `request.gate-answer` | Answer the questions of a stage gate (they become notes under the steps they affect). | change | platform |
| **Queue** | | | |
| `queue.reorder` | Reorder queued programs. | change | platform |
| `queue.hold` | Hold a queued program. | change | platform |
| `queue.release` | Release a held program. | change | platform |
| `queue.remove` | Remove a queued program. | change | platform |
| `queue.restore` | Restore a removed program. | change | platform |
| `queue.program` | Queue a new program. | runs code | platform |
| `queue.edit` | Replace the steps of a queued program (from the program editor). | runs code | platform |
| **Settings** | | | |
| `settings.time` | Change the Time settings. | change | platform |
| `settings.runner` | Change the Runner settings. | change | platform |
| `settings.models` | Change the Models settings (rungs pick only adapters the machine owner set up). | change | platform |
| `settings.retries` | Change the Retries settings. | change | platform |
| `settings.budget` | Change the Budget settings. | change | platform |
| `settings.worker` | Change the Worker settings (MCP servers, hooks, plugins, memory in workers). | runs code | platform |
| `settings.safety` | Change the Safety settings (sandbox, runner verification, plan review). | runs code | platform |
| `settings.throughput` | Change the Throughput settings. | change | platform |
| `settings.notifications` | Change the Notifications settings. | change | platform |
| `settings.warnings` | Change the Warnings settings (thresholds of the Warnings list). | change | platform |
| `settings.reset` | Reset every setting, or undo the last change. | runs code | platform |
| `settings.presets` | Apply, save or delete a preset. | runs code | platform |
| `settings.overrides` | Set or clear a per-program rung or tests-level override. | change | platform |
| `settings.save-defaults` | Save the current settings as the project's defaults. | change | platform |
| **Machine policy** | | | |
| `policy.max-active-workers` | Change `max_active_workers`: how many workers may run at once on this machine. | change | machine |
| `policy.priority` | Change `priority`: which projects get a worker first when workers are limited. | change | machine |
| `policy.plan-guard` | Change `plan_guard`: how close to the plan's usage limit workers may start. | change | machine |
| `policy.remote-control` | Change `remote_control` (lets hubs act on this machine). | runs code | machine |
| `policy.capacity` | Change `keep_free_memory_gb` and `start_max_load_per_cpu`: how much memory stays free, and how busy the processors may be before nothing new starts ([Room for steps and heavy jobs](configuration.md#room-for-steps-and-heavy-jobs)). | change | machine |
| `policy.warn-usage-pct` | Change `warn_usage_pct` (the plan-usage % at which the logo turns amber and the Warnings section warns). | change | machine |
| `policy.warn-health` | Change the machine-load warning levels: `warn_load_per_cpu`, `warn_cpu_pressure_pct`, `warn_cpu_busy_pct`, `warn_free_memory_pct` and `warn_free_disk_gb` (defaults 1.5 per processor, 40 %, 90 %, 10 % of memory, 5 GB of disk; see [Machine-load warning levels](configuration.md#machine-load-warning-levels)). | change | machine |
| `policy.channel` | Turn the preview chat channel into terminal sessions on or off. | runs code | machine |
| **Notifications** | | | |
| `notify.test` | Send a test notification. | change | platform |
| **Program editor** | | | |
| `editor.drafts` | Save and delete drafts. | change | platform |
| **Chat** | | | |
| `chat.view` | Read a project's chat targets and log. | view sensitive | platform |
| `chat.note` | Send a chat note to a Loopster step. | runs code | platform |
| `chat.background` | Send a message to a background session. | runs code | platform |
| `chat.cloud` | Send a chat message to a cloud session of the project. | runs code | platform |
| `chat.channel` | List terminal sessions on the preview channel and send to them. | runs code | platform |
| **Sessions** | | | |
| `sessions.view` | See accounts, Claude Code sessions, their live events and cloud sessions. | view sensitive | machine |
| `cloud.new` | Create a cloud session with a task. | runs code | machine |
| `cloud.register` | Register or forget a cloud session. | change | machine |
| `cloud.send` | Send a message to a cloud session. | runs code | machine |
| `accounts.manage` | Add or remove an account (reserved for a later web route). | change | machine |
| **Hub** | | | |
| `hub.view` | Through the hub: read a host's controls and schedule, and its accounts and sessions (with sessions.view). Since 4.12 also its Live screen, chat log, stage gates, problems and cloud sessions, at the level `view` or more. | view sensitive | host |
| `hub.actions` | Through the hub: the runner and schedule buttons (what the host's `remote_control` level `actions` allows). Includes `hub.view`. | change | host |
| `hub.full` | Through the hub: everything the host's `remote_control` level `full` allows, chat messages and cloud sessions included. Includes `hub.actions`. | runs code | host |
| `hub.machines` | See machines found from your SSH sessions, create the hub keys, hide or remove machines. | change | machine |
| `hub.levels` | Set how much this hub may do on a found machine. | runs code | host |
| **Views** | | | |
| `view.work` | The Work view: live feed, attempt replays and diffs. | view sensitive | platform |
| `view.live` | The Live screen stream. | view sensitive | platform |
| `view.monitor` | Turn the dashboard's monitoring of a project on or off; its Loopster keeps running. | change | platform |
| `queue.seen` | Mark the owner queue as read (the Warnings list). | change | platform |
| **Admin only** | | | |
| `admin.tokens` | Create, list, show and revoke tokens. | admin only | machine |
| `admin.rotate` | Rotate the admin token. | admin only | machine |

## If something goes wrong

- **"needs permission …"** on a greyed button: the token lacks that permission. Ask the admin for a new token that holds it.
- **The page locks by itself**: the token was revoked, expired, or the admin token was rotated. Ask for a new link.
- **"token not valid for this project"** or **"… for this host"**: the token is limited to other projects or hosts.
- **`loopster token` is refused**: run it as the user who owns the Loopster kit on this machine.
- **Every scoped token stops working at once**: the token store may be damaged. `loopster doctor` says so and gives the fix. The admin token still works, and `loopster token revoke-all` replaces the damaged store with an empty one.
- **Too many wrong tokens**: five wrong tokens within 60 seconds block every change for 60 seconds. Wait a minute and try again.

Security in general: [Security](security.md). Back to the [Web dashboard](web-dashboard.md).
