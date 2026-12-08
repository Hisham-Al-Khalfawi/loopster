# The Overview page and which AI did each step

The Overview page shows everything your dashboard watches on one page. That means every project, server and AI account, the models and providers that did the work, and the people who started it. Use it to answer questions such as "which project needs me now?", "which model does my steps best?" or "how much did this week cost?". This page also explains the provider badges, which tell you which AI did each step when a project uses more than one.

Before you start: the [web dashboard](web-dashboard.md) running. Words such as [provider](glossary.md), [rung](glossary.md) and [attempt](glossary.md) are in the glossary.

Contents: [Open the Overview](#open-the-overview) · [Filters](#filters) · [The sections](#the-sections) · [The table columns](#the-table-columns) · [Who can see the Overview](#who-can-see-the-overview) · [Providers, Models and People on the project page](#providers-models-and-people-on-the-project-page) · [Which AI did each step](#which-ai-did-each-step) · [The Timeline by provider](#the-timeline-by-provider) · [If something goes wrong](#if-something-goes-wrong)

## Open the Overview

1. Open the web dashboard.
2. Click **▦ Overview** in the top bar. The address ends in `/overview`.

You see the page title, a row of filters, and the sections described below. Old links to `/hub` open the Overview too: a link with `?host=<name>` becomes `?server=<name>`.

On this page the Loopster logo always shows its brand colours. It never shows a state colour, because the page covers many projects at once. Each project card shows its own state instead.

Click **⌂ Dashboard** in the left panel to go back to one project.

![The Overview page: range, server, provider and project filters, a card for each project with its progress and providers, the This machine server card, the account cards and the start of the Models table.](images/web-overview-page.png)

## Filters

The filters choose which attempts the tables and graphs count. An **attempt** is one try at a step: a step that needed a retry has two.

| Filter | What it does |
|---|---|
| **Range** | The time span: last 24 hours, last 7 days (the default), last 30 days, last 90 days or all the history. **From** and **To** pick your own dates instead, in your display time zone. |
| **Server** | Only this machine, or only one server from your hub's server list ([Hub](hub.md)). |
| **Provider** | Only the attempts of one AI provider, such as Anthropic or OpenAI. |
| **Project** | Only one project. |

**Clear filters** puts them all back. The filters are kept in the page address. Copy the address to share or bookmark the same view.

The project cards always show the present state. The range changes only the tables and graphs.

## The sections

From top to bottom:

1. **Projects.** One card per monitored project, on every server. The card's colour is the project's state: running, waiting, stopped, or a problem. Projects whose monitoring is off are left out; a short line under the cards says how many ([Web dashboard](web-dashboard.md)).
2. **Servers.** This machine and each server in your hub's list. Click a server to show only its projects. Each card says whether you can control that server or only read it ([Hub](hub.md)). A server that runs a Loopster older than 4.8 shows no statistics.
3. **Accounts.** The AI accounts that ran steps in the range, on every server, with their plan usage where the provider publishes it. Only Claude publishes plan usage; other accounts show "n/a".
4. **Models, providers, accounts and people.** Four tables of the attempts in the range. Click a column header to sort; hover over it to read what it counts.
   - **Models**: provider · model · effort, the rung that ran the attempts. Hover a cell for the exact model names the agent reported.
   - **Providers**: the company or server that ran the model, such as Anthropic for Claude and OpenAI for Codex.
   - **Accounts**: the account label from your accounts list ([Sessions and accounts](sessions.md)). An account on another server shows `@server`.
   - **People**: who queued the phase the attempts belong to. It adds the **Programs** column (phases this person queued) and **Controls** (pause, stop, start and other controls they used in the range).
5. **Graphs.** Tokens over time, cost over time, steps finished, pace per project, and plan usage per account. **Breakdown** chooses what the first three are split by: provider, project or account. Each colour is one of them; past eight, the rest are added up as "Other".
6. **Warnings.** Things to keep an eye on before they stop Loopster, for every project of this machine ([Web dashboard](web-dashboard.md)).

When nothing ran in the range, the tables say "No steps ran in the last 7 days. Pick a longer range." (or the range you chose). With no project yet, the Projects section says "No monitored project yet."

## The table columns

| Column | What it counts |
|---|---|
| **Attempts** | The attempts in the range that belong to the row. |
| **Steps** | The steps the row finished: the attempt that ended the step as done was one of the row's. |
| **Success** | Finished attempts divided by counted attempts. Attempts that ended for a reason outside the worker are not counted, such as a usage-limit wait or a broken environment. |
| **Retry rate** | Of the steps the row finished, the share that needed more than one counted attempt. |
| **Time** | How long the attempts ran, added up. |
| **Tokens** | The tokens the attempts used, added up. A `*` means some attempts reported no tokens. |
| **Cost** | What the attempts would cost at the providers' public prices, added up. A `*` means some attempts have no price; the tooltip says "n of m attempts priced". See [Costs](costs.md). |
| **Reading · working** | How much of the time and tokens went to reading files (getting oriented) against doing the work. Agents that keep no session record show "n/a". |

## Who can see the Overview

Reading the Overview needs no token. Anyone who can open the dashboard sees the counts, the account labels and the names of the people who queued phases. The page never shows prompts, keys or file paths.

If those names are private, keep the dashboard on this computer only (`127.0.0.1`, the default). See [Security](security.md).

## Providers, Models and People on the project page

The project page has three matching panels in its left panel, **🏢 Providers**, **🤖 Models** and **👤 People**. Each shows the same columns for that one project, with a chart. Their range and provider filters start at all the history, not seven days like the Overview.

![The Providers chart of the demo project: tokens and cost per day stacked by provider, and each provider's attempts by outcome.](images/web-agent-mix.png)

The Models panel shows provider · model · effort for every agent, not only Claude. Its mix chart is grouped by provider.

The terminal has the same numbers: `loopster status` prints "Done by provider", "Done by provider · model · effort", "Done by account" and "Done by person" tables ([Terminal dashboard](terminal-dashboard.md)).

## Which AI did each step

When a project's steps ran on more than one provider, for example Claude and then Codex after a usage limit, each step shows a small **provider badge**. You find it:

- in the step tree, beside each step;
- in **Finished steps**, in its own column, with a **Provider** filter (hold Ctrl or Shift to pick several);
- on the Timeline, the Live screen and the Step dialog's Work tab;
- in the terminal, after the step id: `S012 [openai]`. `[openai +1]` means one other provider also made an attempt at it.

![The Steps list of the demo project: a step that ran on Codex after a usage limit carries an OpenAI +1 badge, and the Claude steps beside it carry a Claude badge.](images/web-tree-providers.png)

The badge names the provider of the attempt that finished the step, or of the running or last attempt. Hover it, or focus it with the keyboard, to see every attempt: its number, agent, model, effort, account and how it ended.

A project that only ever used Claude looks the same as before: no badges.

**Provider badges** (`LOOPSTER_PROVIDER_BADGES`) chooses when they show:

| Value | Badges show |
|---|---|
| `auto` (default) | Only when the project's steps, in this phase and archived ones, ran on more than one provider. |
| `always` | In every project, even one that used one provider. |
| `never` | Never. |

1. Open ⚙ **Settings › This project › Runner** and pick a value, or run this in the project:

   **Linux / macOS (bash)**

   ```bash
   python3 loopster/controls.py set LOOPSTER_PROVIDER_BADGES always
   ```

   **Windows (PowerShell 7)**

   ```powershell
   py -3 loopster\controls.py set LOOPSTER_PROVIDER_BADGES always
   ```

2. Refresh the page, or run `loopster status` again. The badges change at once; workers do not read this setting.

The Providers panel and the "Done by provider" table show either way.

## The Timeline by provider

When badges show, the Timeline has a **Colour by** menu above it:

1. Choose **provider**. Each bar takes the colour of the provider that ran it, with a legend.
2. Choose **state** to go back to the usual colours: one colour per model · effort, with marks for done, retried, waiting and running.

![The Timeline coloured by provider: a legend with Claude, 14 steps, and OpenAI, 1 step, above one row of bars per topic.](images/web-timeline-providers.png)

Your choice is kept in this browser. It is also part of the page link (`tcolor=provider`), so a shared link shows the same colours.

## If something goes wrong

- **A project is missing from the Overview.** Its monitoring is off. Turn it on with the Monitor switch on its card or in the project picker.
- **A server shows no statistics.** It runs a Loopster older than 4.8. Upgrade it.
- **The tables are empty.** Nothing ran in the range. Pick a longer range or **Clear filters**.
- **Cost shows `*` or "n/a".** Some attempts have no price. Run `loopster prices` and add the missing model ([Costs](costs.md)).
- **No provider badges, though another AI ran a step.** Badges count providers over the project's whole history; check the setting is not `never`, then refresh the page.
- **The Colour by menu is missing.** Badges are off for this project, so the Timeline only colours by state.

Next: [Web dashboard](web-dashboard.md) · [Costs](costs.md) · [Documentation home](README.md)
