# Alternatives

This page compares Loopster honestly with other ways to keep coding agents working on long tasks, and says when another tool is the better choice. Tools change fast: every statement here was checked on the date given, against the source linked. If something is out of date, please open an issue.

Before you start: read [Concepts](concepts.md) so the Loopster side of each comparison makes sense. Words in bold are defined in the [Glossary](glossary.md).

Last checked: **2026-12-02**.

## In short

| Tool | How it keeps going | Plan and steps | Fresh context per unit of work | Model per step | Unattended for hours | Dashboards |
|---|---|---|---|---|---|---|
| **Loopster** | A runner starts one `claude -p` session per step | Yes: phases, topics, steps with `Verify:` | Yes | Yes, with escalation | Yes: waits out limits and faults, restarts at boot | Terminal and web |
| `ralph-loop` plugin | A Stop hook feeds the same prompt back into the same session | No: one prompt and a completion phrase | No: one session | No | Within one session | No |
| Ralph-style loop scripts | A shell loop re-runs one prompt in a new session | A prompt file, often with a to-do list the agent keeps | Yes | No | As long as the script runs | No |
| vibe-kanban | You start agent tasks from a board; each gets its own workspace | Tasks on a board, written and reviewed by you | Yes, per task | Per task, by hand | No: you review and merge each task | Board |
| Plan-and-execute skills (for example Superpowers) | One interactive session works through a written plan, often with subagents | Yes: a plan file | Per subagent | Partly | Within one session | No |
| Cloud coding agents (GitHub Copilot coding agent, OpenAI Codex cloud) | A hosted agent works on one issue or task and opens a pull request | One task per run | Yes, per task | Chosen by the service | Per task | Web UI of the service |

## The official `ralph-loop` plugin

Anthropic's plugin marketplace has a `ralph-loop` plugin (earlier named `ralph-wiggum`). After `/ralph-loop "<prompt>" --completion-promise "<phrase>"`, a Stop hook catches each attempt to end the session and feeds the same prompt back, until the agent prints the completion phrase or an iteration limit is reached. Everything happens in one Claude Code session.

- **Better choice when** the task is one focused goal you can state in a prompt (make the tests pass, finish a migration), that fits in one session's context, and you are around to watch it.
- **Loopster differs** in that each step starts with an empty context, steps are planned and verified one by one, a cheap model does routine steps, and the runner survives usage limits, crashes and reboots.

Sources: [claude.com/plugins/ralph-loop](https://claude.com/plugins/ralph-loop), [anthropics/claude-plugins-official](https://github.com/anthropics/claude-plugins-official) (checked 2026-12-02).

## Ralph-style loop scripts

The original "Ralph" technique is a shell loop such as `while :; do cat PROMPT.md | claude -p; done`: every iteration is a new session that reads the same prompt, looks at the repository, picks the next thing to do and does it. Many variants exist, usually with a to-do file the agent updates.

- **Better choice when** you want the smallest possible setup, one prompt that stays the same, and you accept that the agent decides what to do next.
- **Loopster differs** in that the plan is fixed before the run (steps, sizes, rungs, `Verify:` clauses), one step is done per session and then checked, failures escalate to stronger models and end in a diagnose step or the owner queue instead of looping, and you get status tables, dashboards and controls. It costs more set-up: a phase must be written (Claude Code's `loopster-program` skill writes it for you).

Source: [ghuntley.com/ralph](https://ghuntley.com/ralph/) (checked 2026-12-02).

## vibe-kanban

vibe-kanban is a kanban board for coding agents (Claude Code, Codex, Gemini CLI and others). You plan tasks as issues, start an agent on a task in its own workspace and branch, review its diff and open a pull request. Its README said on 2026-12-02 that the project is being sunset; check its repository before adopting it.

- **Better choice when** you want to run many independent tasks side by side and review each result yourself, across several agent tools.
- **Loopster differs** in that it runs a long ordered phase without you, one step after another in the same branch; you review the commits afterwards. Loopster can also run independent steps side by side ([Parallel steps](parallel.md)) and hand steps to other agent tools ([Agents](agents.md)).

Source: [BloopAI/vibe-kanban](https://github.com/BloopAI/vibe-kanban) (checked 2026-12-02).

## Plan-and-execute skills

Skill collections such as Superpowers give Claude Code a workflow: brainstorm, write a plan, then execute it task by task in the same interactive session, often dispatching a subagent per task and reviewing between tasks.

- **Better choice when** you are at the keyboard, want to steer between tasks, and the work fits in an afternoon.
- **Loopster differs** in that the main session is not needed at all: each step is its own `claude -p` process, so a phase can run for days, through usage limits and reboots, and every step's cost and time is measured. The two combine well: plan with a skill, then hand the steps to Loopster.

Source: [obra/superpowers](https://github.com/obra/superpowers) (checked 2026-12-02).

## Claude Code's own tools

Claude Code itself has `/loop` (run a prompt again on an interval inside a session), scheduled cloud tasks (`/schedule`), background tasks and subagents. They keep one session or one recurring prompt going; they do not hold a multi-step plan with per-step models, verification and escalation.

- **Better choice when** you need a recurring check (poll a deploy, re-run a report) or a short parallel search, not a long build.

Source: [Claude Code documentation](https://code.claude.com/docs) (checked 2026-12-02).

## Cloud coding agents

Hosted agents such as the GitHub Copilot coding agent and OpenAI Codex (cloud) take one issue or task, work on it in the service's sandbox and open a pull request.

- **Better choice when** your tasks are independent issues, you want them to run on someone else's machines with no local set-up, and you review a pull request per task.
- **Loopster differs** in that it runs on your own machine with your own tools and services, works through a long dependent sequence of steps, and uses your Claude plan.

Sources: [GitHub Copilot coding agent](https://docs.github.com/en/copilot/concepts/agents/coding-agent), [OpenAI Codex](https://openai.com/codex/) (checked 2026-12-02).

## When not to use Loopster

- The work fits in about 15 minutes: do it in a normal Claude Code chat.
- You cannot say what "done" looks like for each step: write a plan first (in a chat), then a phase.
- The machine holds data an unattended agent must not touch and you cannot turn on a sandbox: see [Security](security.md).
- You want to pick and review each task by hand as it finishes: a task board such as vibe-kanban suits that better.

Next: [Concepts](concepts.md) · [Install](install.md) · [Security](security.md)
