# Chat

The chat box sends one message to work that is running in one project. Use it to tell the next step something it should know, to give a finished background session one more task, or to message a cloud session. It works on the web dashboard and in the terminal, on this computer only. This page lists the targets, the limits, the preview channel into terminal sessions, and the permissions.

Before you start: a project with Loopster installed ([Install](install.md)). The web part needs `loopster web` and the write token ([Web dashboard](web-dashboard.md)). Sessions and accounts are explained in [Accounts and sessions](sessions.md).

Contents: [Targets](#targets) · [Send a message in the terminal](#send-a-message-in-the-terminal) · [Send a message on the web page](#send-a-message-on-the-web-page) · [Limits](#limits) · [Chat into a terminal session (preview)](#chat-into-a-terminal-session-preview) · [What is kept](#what-is-kept) · [Permissions](#permissions) · [If something goes wrong](#if-something-goes-wrong)

## Targets

A **target** is where a message goes. Each project offers only the targets it has right now.

| Target | Written as | Where the message goes | Offered when |
|---|---|---|---|
| Step note | `note` or `note:S004` | A note under a step that has not run yet. The worker of that step reads it. Without a step: the next step to start. | The project has steps left. |
| Background session | `bg:<session id>` | One more task for a Claude Code background session, which continues in the background. | A background session of this project has finished. |
| Cloud session | `cloud:<id>` | A message to a cloud session on claude.ai/code. | A cloud session is registered for this project. |
| Terminal session (preview) | `channel:<id>` | A message into a Claude Code session open in a terminal. | The preview channel is on and such a session has joined it. |

A note sent while the runner works is added between two attempts. A note under the step that is running reaches only its next attempt, if there is one. A background session sometimes cannot continue under the same id. Claude Code then starts a copy, and the chat says "Claude Code started a copy" with the new id.

## Send a message in the terminal

1. Go to the project and see its targets:

   ```bash
   cd ~/projects/demo-shop
   loopster chat targets
   ```

   ```powershell
   Set-Location "$HOME\projects\demo-shop"
   loopster chat targets
   ```

   What you see: one line per target with how to write it, such as `note:S004` or `cloud:session_0123456789ab`.

2. Send the message:

   ```bash
   loopster chat send "Use the existing CSV helper, do not add a library."
   loopster chat send --target note:S004 "Keep the old column order."
   loopster chat send --target cloud:session_0123456789ab --file notes.txt
   ```

   ```powershell
   loopster chat send "Use the existing CSV helper, do not add a library."
   loopster chat send --target note:S004 "Keep the old column order."
   ```

   What you see: where the message went, or why it was refused. `--file <path>` reads a longer message from a file; `--file -` reads it from the keyboard or a pipe. From another folder, add `--project <path>`.

3. Read the conversation: `loopster chat log` (add `--n 100` for more lines).

## Send a message on the web page

1. Open the project on the web dashboard and unlock with the write token.
2. Open the **Chat** panel. Pick a target from the list: Step notes, Background sessions, Cloud sessions, and Terminal sessions (preview) when the channel is on.
3. Type the message and send it. The box says how long a message may be for that target.

What you see: the message in the conversation, with its result. Replies from terminal sessions appear in the same list. A cloud session's answers are not shown: use its "Open on claude.ai" link. A server started read-only shows the conversation but cannot send.

## Limits

- At most 4000 characters. A step note is one line of at most 1000 characters.
- No control characters, except new lines and tabs.
- Messages to background and terminal sessions may not start with `/`, `!` or `-`. Messages to cloud sessions may not start with `/` or `!`. This keeps a message from being read as a Claude Code command.
- At most 10 messages a minute per project, and one message to a Claude Code session at a time.
- On Windows, when Claude Code is installed as `claude.cmd`, a message to a background session may not contain `"`, `%`, `^`, `&`, `|`, `<`, `>` or a new line. With `claude.exe` there is no such limit.
- A message to a background session travels on Claude Code's command line. While it is being sent, other programs of your own user can see it in the process list. Do not put secrets in it.

## Chat into a terminal session (preview)

Sessions you have open in a terminal are normally view-only. The preview channel is the one way to send them messages, and it is **off** by default. It uses Claude Code channels, which are a research preview: they need a claude.ai or Console API-key sign-in, and Team and Enterprise organisations must allow them. They do not work with Amazon Bedrock, Google Vertex or Microsoft Foundry.

1. Turn the channel on for this computer. In the terminal:

   ```bash
   python3 loopster/controls.py policy set channel on
   ```

   ```powershell
   python loopster\controls.py policy set channel on
   ```

   Run it in any project folder: the switch counts for the whole computer.

   Or, on the web page, unlock and use the switch "Chat into terminal sessions (preview)" in **Settings › Machine** (the machine policy). It asks you to confirm. The hub can never turn it on.

2. Print the set-up commands and follow them once:

   ```bash
   loopster chat channel
   ```

   ```powershell
   loopster chat channel
   ```

   What you see: a `claude mcp add …` command that adds Loopster's channel server to Claude Code, the same entry for a project's `.mcp.json`, and the start command. Loopster prints these and never changes Claude Code's files itself. Add `--account <label>` for another account.

3. Start the terminal session with the channel:

   ```bash
   claude --dangerously-load-development-channels server:loopster
   ```

   Claude Code asks once to confirm and shows "Channels (experimental)".

4. Keep `loopster web` running. The session now appears under Terminal sessions (preview) in its project's chat targets.

What happens next: your message appears in the session as a message from your dashboard, with the sender's name. Claude answers with a reply that shows up in the chat log. Up to 20 messages can wait per session, and 10 a minute are sent. The channel never answers Claude Code's permission questions.

To turn it off, run the same command with `off` or use the same switch. Messages still waiting are dropped, and the channel targets disappear.

## What is kept

Each project keeps its conversation in `loopster/.state/chat.jsonl`, readable only by you: the last 500 messages or 1 MB. Each entry has the time, the sender, the target, the text, the result, and whether it came from you or from a session. The control log records only the target and the length of each message, never its text.

## Permissions

Reading the chat needs a token, because the log holds message text. A scoped web token needs "read a project's chat targets and log" to see the panel. Each kind of target has its own permission to send. All four are marked as able to run code, because a worker or a session acts on the message.

Turning the channel on or off needs the machine-policy permission. The hub cannot send chat messages at any control level. See [Tokens and permissions](tokens.md).

## If something goes wrong

- **The target you want is not in the list.** A background session is offered only after it has finished. A cloud session must be registered for this project ([Cloud sessions](sessions.md#cloud-sessions)). A terminal session needs the channel on and the session started with the channel.
- **"the terminal chat channel is off on this machine".** Turn the channel on (step 1 above).
- **"at most 10 messages a minute per project".** Wait a moment and send it again.
- **A note did not reach the running step.** A note under the running step reaches only its next attempt. Send it to the next step instead, or retry the step.
- **A message to a background session is refused on Windows.** It holds a character that `claude.cmd` cannot pass safely. Remove it, or install Claude Code as `claude.exe`.
- **A cloud message fails.** Check the account's sign-in with `claude auth login`. An archived cloud session cannot take messages.
- **The terminal session never shows replies.** Keep `loopster web` running. The channel server waits for it and tries again for up to a minute at a time.

Next: [Accounts and sessions](sessions.md), or [Scheduled controls](scheduled-controls.md).
