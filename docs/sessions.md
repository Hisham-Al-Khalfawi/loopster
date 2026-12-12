# Accounts and sessions

Loopster can use more than one Claude account on one computer, and it can show every Claude Code session those accounts run. This page explains accounts, plan usage per account, the sessions list with its live events, cloud sessions and who did what. It also says why ordinary claude.ai chats are not supported.

Before you start: Loopster installed ([Install](install.md)) and Claude Code signed in at least once. The web pages need `loopster web` running ([Web dashboard](web-dashboard.md)).

Contents: [Accounts](#accounts) · [Add an account](#add-an-account) · [Choose the account a project uses](#choose-the-account-a-project-uses) · [Plan usage per account](#plan-usage-per-account) · [See your sessions](#see-your-sessions) · [Live events through hooks](#live-events-through-hooks) · [Cloud sessions](#cloud-sessions) · [Sessions on other machines](#sessions-on-other-machines) · [Why claude.ai chats are not supported](#why-claudeai-chats-are-not-supported) · [People](#people) · [Permissions](#permissions) · [If something goes wrong](#if-something-goes-wrong)

## Accounts

For Loopster, a Claude account is one Claude Code settings folder. Claude Code keeps its sign-in, settings and history in `~/.claude` by default. Another folder, chosen with the variable `CLAUDE_CONFIG_DIR`, holds another sign-in. So two folders let two accounts stay signed in side by side, for example a personal plan and a team plan.

The account in `~/.claude` is always there, under the label `default`. You list the others in the file `accounts.conf` in the kit home (the folder Loopster is installed in, `~/.claude/loopster` by default). Loopster never searches for folders and never reads a sign-in. It only uses the folders you list.

The file looks like this:

```ini
[default]
config_dir = ~/.claude
[work]
config_dir = ~/.claude-work
note       = Team plan
```

Each entry has a label (small letters, digits, `-` and `_`) and these keys:

| Key | What it means |
|---|---|
| `config_dir` | The account's settings folder (its `CLAUDE_CONFIG_DIR`). |
| `agent` | Which AI agent the account is for. The default is `claude`. Other agents are explained in [Other AI agents](agents.md#accounts-and-keys). |
| `key_env` | For agents that use an API key: the name of the variable that holds the key, never the key itself. |
| `note` | Optional, up to 80 characters, shown beside the label. |

You can have up to 10 accounts per agent besides the default one. A wrong entry is reported with its line number and skipped. Loopster refuses the whole file when other users on the computer can change it.

## Add an account

1. Sign in to the second account in its own folder. Start Claude Code with that folder and run `/login` inside it:

   ```bash
   CLAUDE_CONFIG_DIR=~/.claude-work claude
   ```

   ```powershell
   $env:CLAUDE_CONFIG_DIR = "$HOME\.claude-work"; claude
   ```

2. Add the folder to Loopster under a label:

   ```bash
   loopster accounts add work ~/.claude-work --note "Team plan"
   ```

   ```powershell
   loopster accounts add work "$HOME\.claude-work" --note "Team plan"
   ```

   What you see: the new entry, and one `statusLine` line to paste into that account's `settings.json`. That line lets Loopster read the account's plan usage (next sections).

3. Check that every account signs in:

   ```bash
   loopster accounts test
   ```

   What you see: one line per account, saying whether it answered.

`loopster accounts list` shows every account with its folder and plan usage. `loopster accounts remove work` takes the entry out of `accounts.conf`. It never deletes the account's folder.

## Choose the account a project uses

By default the workers of a project use the account the runner started with. To pick another one, set `LOOPSTER_ACCOUNTS` for that project. Its value is a list of `<agent>=<label>` items, such as `claude=work` or `claude=work codex=codex-team`. An agent you do not name uses its default account.

```bash
python3 loopster/controls.py set LOOPSTER_ACCOUNTS "claude=work"
```

```powershell
python loopster\controls.py set LOOPSTER_ACCOUNTS "claude=work"
```

The setting takes effect when the next step starts. The web dashboard shows it read only in the **All settings** table of ⚙ Settings; change it from the command line. A label that is not in `accounts.conf`, or that belongs to another agent, is refused when you set it. If the file changes later so the label no longer fits, the step stops with an environment fault and waits for you. See [Controls](controls.md) for every setting.

## Plan usage per account

A Claude plan (Pro, Max) has usage limits over five hours and over seven days. Claude Code shows how much of each you have used in its status line, the line under the prompt. Loopster reads those numbers through a small status-line script, one file per account.

1. Run `loopster accounts add <label>` (or `loopster accounts list`) and copy the `statusLine` line it prints.
2. Paste it into that account's `settings.json` (for example `~/.claude-work/settings.json`). Keep any other settings that are already there.
3. Use the account once in Claude Code. The numbers appear after the first answer.

What you see: `loopster accounts list` and the web page Accounts and sessions show how much of each window is used. For example: 42 % of five hours and 18 % of seven days, with the time each window resets. A number older than six hours is shown with its age.

Only Claude reports plan usage, and only for plan subscribers. Accounts of other agents, and Claude accounts that pay with an API key, show "Plan usage: n/a (the provider does not publish it)".

## See your sessions

A **session** is one Claude Code conversation that is running or ran recently. Loopster lists three kinds: the sessions you have open in a terminal (interactive), background sessions, and Loopster's own workers. It reads them through Claude Code's own list command, never from Claude Code's history files.

![The Accounts and sessions page of the demo: one account with its plan usage line, and the Cloud sessions part with the forms to add one](images/web-sessions.png)

In the terminal:

```bash
loopster sessions
loopster sessions --account work --all
```

```powershell
loopster sessions
loopster sessions --account work --all
```

What you see: one block per account. Each session has a line with its project, its state (working, waiting, done, failed, stopped) and how long ago it last did something. `--all` adds background sessions that have finished.

In the browser: start `loopster web`, open `http://127.0.0.1:8765/sessions` and unlock it with the write token. The page **Accounts and sessions** shows each account with its plan usage and its sessions. Loopster's workers carry a worker badge. This page has no Docs viewer; this guide is its help.

Sessions you have open in a terminal are view-only: Loopster never types into them, stops them or attaches to them. The one exception is the preview chat channel, which is off by default ([Chat](chat.md#chat-into-a-terminal-session-preview)). A background session that has finished can take a message from the [chat box](chat.md).

## Live events through hooks

Claude Code can tell another program what a session does, through **hooks** (small rules in its settings). Loopster can add hooks that send short events to `loopster web`: a tool started, the session waits for you, the session ended. The page then updates at once instead of every few seconds.

1. Add the hooks to one account:

   ```bash
   loopster sessions hooks install --account work --dry-run   # show the change first
   loopster sessions hooks install --account work
   ```

   ```powershell
   loopster sessions hooks install --account work
   ```

   What you see: the change to that account's `settings.json`, after a backup of the file.

2. Keep `loopster web` running. New sessions of that account now show a "Last event" column.

Only the event name, the session, its folder, the tool name and short notices are kept, in memory, and only the last few per session. Prompts, file contents and answers are never sent. Each account has its own secret, so other programs cannot fake events. `loopster sessions hooks remove --account work` takes exactly those hooks out again.

## Cloud sessions

A **cloud session** is a Claude Code session that runs on claude.ai/code instead of your computer. Loopster can create one, keep a list of yours and send them messages. It does this only through the `claude` command, and only for Claude accounts.

1. Create a session for the current project, or add one you already have:

   ```bash
   cd ~/projects/demo-shop
   loopster cloud new "Add a CSV export to the orders page."
   loopster cloud add https://claude.ai/code/session_0123456789ab
   ```

   ```powershell
   Set-Location "$HOME\projects\demo-shop"
   loopster cloud new "Add a CSV export to the orders page."
   ```

   Creating one sends your code to the cloud. The cloud copies the project's GitHub remote at the current branch, or uploads a copy of the local project when it is not on GitHub. The command says so before it starts.

2. List them and send a message:

   ```bash
   loopster cloud list
   loopster cloud send session_0123456789ab "Please also update the changelog."
   ```

   What you see: `cloud list` prints each session with its id, project and link. `cloud send` says "sent" or the error Claude Code gave.

Loopster cannot see a cloud session's status or its replies, because Claude Code offers no way to read them from a script. Open the link on claude.ai to read them. `loopster cloud remove <id>` drops the session from Loopster's list; the session itself stays on claude.ai.

Creating cloud sessions needs a claude.ai sign-in, and your organisation must allow remote sessions. It does not work when Claude Code uses Amazon Bedrock, Google Vertex or Microsoft Foundry.

## Sessions on other machines

On a [hub](hub.md), the **Accounts and sessions** page has a **Machine** picker, as the main page has. Pick another machine to see its accounts with their plan usage, its sessions with their live events, and its cloud sessions. What you can see and do depends on the level both sides allow ([Levels on both sides](hub.md#levels-on-both-sides)):

- **Summary only:** nothing on this page; a lock line says which level is needed.
- **See everything, change nothing:** the accounts, plan usage, sessions (with "all") and live events, and the list of cloud sessions.
- **Full control:** also the cloud card: start a cloud session, add one, send it a message or remove it.

Accounts and hooks are never changed through the hub. For each account of that machine, the page shows its hook state and the exact commands to add or remove an account and to install or remove hooks there. Press **Copy**, then run the command in a terminal on that machine. A machine with an older Loopster shows "Needs Loopster 4.12" instead.

## Why claude.ai chats are not supported

Ordinary conversations in the claude.ai website and desktop app are not Claude Code sessions. They have no interface for other programs. The claude.ai terms of service also forbid using the service through a bot or a script, except with an API key or where Anthropic allows it.

So Loopster never opens, reads or sends anything to claude.ai chats. It reaches cloud sessions only through the documented `claude` command. The only claude.ai address it makes is the `https://claude.ai/code/<id>` link that you open yourself.

## People

Loopster records who did what, so a shared machine can show it. A **person** is whoever queued a program or sent a control.

- When a program is installed or queued, Loopster writes `Queued-by: <name>` into the program's steps file, under its title. The steps of that program count for that person, whoever presses Retry later.
- Each control (pause, a setting, a retry) records its own sender.

The name is your user name on the computer, unless the setting `LOOPSTER_CONTROLS_ACTOR` holds another one (letters, digits and `_ . : @ -`, up to 64 characters). A request from the web dashboard counts for its token: "ana (web token)" for a scoped token labelled `ana`, "admin (web)" for the admin token. Older programs show "Unknown (before 4.8)". Only these names are stored: no e-mail and no full name.

The People panel of the [overview page](web-dashboard.md) shows, per person, the programs they queued, their steps, tokens and cost, and their controls. See [Costs](costs.md) for what the cost column means.

## Permissions

A scoped web token sees this page only with the permission "see accounts, Claude Code sessions, their live events and cloud sessions". Creating a cloud session and sending it a message are separate permissions, marked as able to run code. Accounts are added and removed only in the terminal. See [Tokens and permissions](tokens.md).

## If something goes wrong

- **"Plan usage: not available".** The `statusLine` line is missing from that account's `settings.json`, or the account has not answered since. Paste the line and use the account once.
- **An account is missing from the list.** Run `loopster accounts list`: it prints each bad line of `accounts.conf` with its number. Fix the line, or remove the entry and add it again.
- **"accounts.conf is writable by other users".** Make it yours only: `chmod 600 ~/.claude/loopster/accounts.conf`. On Windows, remove other users from the file's security settings.
- **A step stops with an account fault.** The label in `LOOPSTER_ACCOUNTS` no longer fits `accounts.conf`. Add the account again or change the setting, then retry the step.
- **"No Claude Code session."** Claude Code lists only live sessions and unfinished background ones. Add `--all` (or tick "all" on the page) to see finished background sessions too.
- **No "Last event" after installing hooks.** Start `loopster web` before the session, and check that the account's `settings.json` still holds the hooks. Sessions started before the install do not send events.
- **`cloud new` prints no link.** Claude Code's answer had no session link. Find the session on claude.ai/code and add it with `loopster cloud add <link>`.
- **`cloud send` fails.** Check the sign-in with `claude auth login` for that account. A session that was archived on claude.ai cannot take messages.

Next: [Chat](chat.md) to send messages to steps and sessions, or [Scheduled controls](scheduled-controls.md) to pause and resume at set times.
