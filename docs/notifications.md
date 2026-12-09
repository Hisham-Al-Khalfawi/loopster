# Notifications

Loopster can send you a message when something needs you or a program finishes. You do not have to watch the dashboard: your phone or your desktop tells you. This page explains each channel step by step, where its secrets are kept, every event that can send a message, and the settings that keep messages few.

Before you start: a project with Loopster installed ([Install](install.md)). Notifications are off until you turn them on.

Contents: [How it works](#how-it-works) · [Set up a channel](#set-up-a-channel) · [ntfy](#ntfy) · [Telegram](#telegram) · [E-mail](#e-mail) · [Desktop](#desktop) · [Webhook](#webhook) · [Turn notifications on](#turn-notifications-on) · [Where the secrets are kept](#where-the-secrets-are-kept) · [Every event](#every-event) · [Fewer messages](#fewer-messages) · [On the web dashboard](#on-the-web-dashboard) · [If something goes wrong](#if-something-goes-wrong)

## How it works

A **channel** is a way to reach you: ntfy, Telegram, e-mail, a desktop notice or a webhook. You set up each channel once per computer. Then you turn notifications on in each project that should send them.

When an event happens, the runner hands it to the notifier in the background and goes on with its work. A message that cannot be sent is tried again at the next event, three times at most. A slow or broken channel never holds up your steps.

A message looks like this:

```text
[demo-shop] stuck: shop-checkout S012 · 11/20 steps
```

## Set up a channel

Every channel uses the same three commands. Replace `ntfy` with `telegram`, `email`, `desktop` or `webhook`.

```bash
loopster notify setup ntfy       # asks for the channel's details
loopster notify test ntfy        # sends one test message now
loopster notify status           # one line per channel: configured or not
```

```powershell
loopster notify setup ntfy
loopster notify test ntfy
loopster notify status
```

Run them inside the project folder, or add `--repo <folder>`. The setup asks for secrets without showing what you type. The test sends at once, even while notifications are off.

## ntfy

[ntfy](https://ntfy.sh) is a free app for phones and desktops. You subscribe to a **topic**, a name only you know, and everything sent to it shows on your phone.

1. Install the ntfy app on your phone.
2. Run `loopster notify setup ntfy`. Press Enter at the topic question to get a new random topic, or type your own.
3. Subscribe to the topic it prints in the ntfy app.
4. Run `loopster notify test ntfy`.

On the public ntfy server, anyone who knows the topic can read it, so keep it secret. With your own ntfy server, type its full address (`https://ntfy.example.com/loopster`) and, if it needs one, an access token. Urgent events arrive with high priority.

## Telegram

1. In Telegram, talk to `@BotFather` and create a bot. It gives you a **bot token**.
2. Send any message to your new bot.
3. Find your **chat id**: open `https://api.telegram.org/bot<token>/getUpdates` in a browser and look for `"chat":{"id":…}`.
4. Run `loopster notify setup telegram` and give the token and the chat id.
5. Run `loopster notify test telegram`.

## E-mail

You need an SMTP server: the outgoing mail server of your mail provider.

1. Run `loopster notify setup email`.
2. Give the SMTP host, the port, your user name and password, the sender address and the address to send to. Port 587 uses STARTTLS; port 465 uses TLS. Press Enter for 587.
3. Run `loopster notify test email`.

Many providers want an app password instead of your normal password. Create one in your mail account's security settings.

## Desktop

A notice on the screen of the computer that runs Loopster. It asks nothing.

1. Run `loopster notify setup desktop`.
2. Run `loopster notify test desktop`.

On Linux it uses `notify-send` (install `libnotify-bin` if it is missing). On macOS it uses the built-in notices. On Windows it shows a toast, through the BurntToast module when you have it.

## Webhook

A webhook sends each event as JSON to an address you choose: your own server, or a chat service that accepts incoming webhooks.

1. Run `loopster notify setup webhook`.
2. Give the address (it must start with `https://`) and, if you like, a secret.
3. Run `loopster notify test webhook`.

The JSON has the fields `event`, `platform`, `program`, `step`, `text`, `ts` and `kit_version`. With a secret, each request carries the header `X-Loop-Signature: sha256=<HMAC of the body>`, so your server can check that Loopster sent it.

## Turn notifications on

Channels are set up per computer; each project decides whether it sends. Turn it on in the project:

```bash
python3 loopster/controls.py set LOOPSTER_NOTIFY on
```

```powershell
py -3 loopster\controls.py set LOOPSTER_NOTIFY on
```

The project then uses every channel set up on this computer. To use only some, list them: `LOOPSTER_NOTIFY_CHANNELS=ntfy desktop`.

## Where the secrets are kept

All channel details live in one file for the whole computer: `<kit home>/notify.env`, where the kit home is Loopster's install folder ([Install](install.md)). Only your user can read it. On Windows, its access list allows only you.

The secrets never reach the progress files, a log, a command line or the web page. The page only learns whether a channel is configured. If a secret ever appears in a message text, it is masked. You can edit the file by hand: one `KEY=value` line each. It is read as plain text, never run.

## Every event

An **event** is something that happened in a project. Each one can send a message. The events marked "urgent" are sent with high priority where the channel has one. The ones marked "default" are in the list a new project uses.

| Event | When it is sent | Urgent | Default |
|---|---|---|---|
| `step_done` | A step finished. | | |
| `program_done` | A program finished all its steps. | | yes |
| `all_done` | Nothing is left in the queue. | | yes |
| `stuck` | A step failed three times and gets a diagnose step. | yes | yes |
| `deferred` | A step was set aside for you. | yes | yes |
| `owner_queue` | A new line in the owner queue: something for you to confirm or do. | | yes |
| `verify_failed` | The runner's check of a finished step failed ([Verification](verification.md)). | | |
| `usage_wait` | The runner waits for a usage limit to reset. | | |
| `env_fault` | The computer or a service is broken; the runner waits. | yes | yes |
| `runner_stopped` | The runner stopped. | yes | yes |
| `merge_conflict` | A parallel step could not be brought in and runs again alone ([Parallel steps](parallel.md#merge-conflicts)). | | |
| `limit_fallback` | A usage limit made Loopster use another model or agent. | | |
| `blocked` | A step cannot go on and is set aside, and the steps that need it wait. | yes | yes |
| `waiting_blocked` | Only blocked steps and the steps they hold up are left, so nothing runs. | yes | yes |
| `unblocked` | A blocked step can go on again. | | |
| `skip_ahead` | Loopster runs a later step while an earlier one is blocked. | | |
| `gate_open` | A stage gate asks for your answers. | yes | yes |
| `gate_default` | A stage gate's time ran out and Loopster took the suggested answers. | | yes |
| `owner_action` | A step waits until you do something: install, sign in or decide. | yes | yes |
| `signin_expiring` | The Claude Code sign-in ends within 3 days. | yes | yes |
| `pitfall_learned` | Loopster learned a pitfall: a command that failed the same way three times. | | |
| `pitfall_dropped` | A learned pitfall was removed. | | |
| `looping` | A step repeated the same failing action and was redirected or ended. | | yes |
| `stopped_unexpectedly` | A runner or the web dashboard stopped without anyone asking: the computer restarted, it crashed or it was killed. Sent once per stop, by whichever notices first: the runner's next start, `loopster doctor`, or `loopster web start` ([Troubleshooting](troubleshooting.md#the-runner-stopped-after-a-reboot)). | yes | yes |

A stop you asked for (the stop flag, `loopster/start.sh --stop`, the web Stop button, a runner with nothing left to do) sends `runner_stopped` only, never `stopped_unexpectedly`. A message about the web dashboard goes through the first watched project whose notifications are on and include the event. A busy computer sends no message: load comes and goes, so it shows only as a warning ([Web dashboard](web-dashboard.md#warnings)).

Messages about blocked steps carry only step ids, the kind of problem and how many steps it holds up. They never carry the output of a check command. To choose your own list:

```bash
python3 loopster/controls.py set LOOPSTER_NOTIFY_EVENTS "program_done stuck env_fault blocked"
```

```powershell
py -3 loopster\controls.py set LOOPSTER_NOTIFY_EVENTS "program_done stuck env_fault blocked"
```

## Fewer messages

| Setting | Default | What it does |
|---|---|---|
| `LOOPSTER_NOTIFY` | `off` | Whether this project sends messages. |
| `LOOPSTER_NOTIFY_CHANNELS` | empty | Which channels; empty means every channel set up on this computer. |
| `LOOPSTER_NOTIFY_EVENTS` | the "default" events above | Which events send a message. |
| `LOOPSTER_NOTIFY_DETAIL` | `ids` | `ids` sends ids and counts only; `full` also sends the step title and the reason. |
| `LOOPSTER_NOTIFY_RATE` | `6` | The most messages per hour per channel. More events wait for one summary. |
| `LOOPSTER_NOTIFY_DIGEST` | `1h` | The shortest time between two summaries. |
| `LOOPSTER_NOTIFY_QUIET` | empty | Quiet hours, such as `22:00-07:00`. Events then wait and come as one summary at the end. |
| `LOOPSTER_NOTIFY_LABEL` | the folder name | The project name in each message. |

Use `full` only on a channel that is private to you: it sends project text to the channel's service. Quiet hours use the display time zone (`LOOPSTER_TZ`). The same event for the same step is sent once within ten minutes.

## On the web dashboard

Open ⚙ Settings, tab Notifications. It shows which channels are configured, lets you turn the project's notifications on, choose channels and events, and press **Send test**. The page never shows or asks for the secrets: set channels up with `loopster notify setup`.

![The Channels panel in Settings: each channel with its state, the terminal command that sets it up and what it asks for; secrets are never shown](images/web-notifications.png)

The browser can also show its own alerts while the page is open. Those are separate from these messages ([Web dashboard](web-dashboard.md#alerts)).

![The browser Alerts panel: each event with its List, Pop-up and Sound switches](images/web-alerts.png)

## If something goes wrong

- **No message arrives.** Run `loopster notify status`, then `loopster notify test <channel>`. The test prints the reason when it fails.
- **The log says `notify: <channel> failing`.** The channel failed; the reason follows. Loopster writes this at most once an hour per channel.
- **Status warns about the file mode.** `notify.env` can be read by other users. Run `chmod 600` on it.
- **Too many messages.** Lower `LOOPSTER_NOTIFY_RATE`, remove `step_done` from the events, or set quiet hours.
- **Messages from several projects look alike.** Set `LOOPSTER_NOTIFY_LABEL` in each one.

Next: [The hub](hub.md) · [Parallel steps](parallel.md) · [Documentation home](README.md)
