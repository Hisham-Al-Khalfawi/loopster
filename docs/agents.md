# Other AI agents and providers

Loopster runs every step with Claude Code unless you tell it otherwise. This page shows how to let other coding agents run some steps too. They can be OpenAI's Codex CLI, Google's Gemini CLI, Qwen Code, a model on your computer, or a command you define. It also explains tiers, the shared effort scale, where a retry goes, and what happens during a usage limit.

Before you start: Loopster installed and one project running ([Install](install.md)). Words such as [rung](glossary.md), [tier](glossary.md) and [provider](glossary.md) are in the glossary.

Contents: [Chat apps cannot run steps](#chat-apps-cannot-run-steps) · [Agents and providers](#agents-and-providers) · [Install a built-in agent](#install-a-built-in-agent) · [Define your own agents](#define-your-own-agents) · [Use OpenRouter](#use-openrouter) · [The sandbox must be off](#the-sandbox-must-be-off) · [Tiers](#tiers) · [The effort scale](#the-effort-scale) · [Where a retry goes](#where-a-retry-goes) · [Rung trials across vendors](#rung-trials-across-vendors) · [When Claude hits a usage limit](#when-claude-hits-a-usage-limit) · [When an API-key agent runs out of credits](#when-an-api-key-agent-runs-out-of-credits) · [Accounts and keys](#accounts-and-keys) · [What loopster doctor checks](#what-loopster-doctor-checks) · [If something goes wrong](#if-something-goes-wrong)

## Chat apps cannot run steps

ChatGPT, the Gemini app, DeepSeek chat and Qwen chat are chat apps. Loopster cannot start a chat app. A chat app cannot open your repository, run your tests or make a commit. It also prints no token counts, so Loopster could not measure it.

You can still use those companies' models. Reach them through a command-line agent signed in with that company's account (Codex CLI, Gemini CLI, Qwen Code), or through an API key. The rest of this page shows how.

## Agents and providers

An **agent** is the program that does a step: it reads files, edits them, runs commands and commits. A **provider** is the company or server that runs the model and bills for it. Loopster records both for every attempt, so the dashboards can show who did what and what it would cost.

| Agent | What it runs | Provider id | Example rung |
|---|---|---|---|
| `claude` | Claude Code, the default | `claude` | `opus-medium` |
| `codex` | OpenAI's Codex CLI | `openai` | `codex:gpt-6.2-sol-medium` |
| `gemini` | Google's Gemini CLI | `google` | `gemini:pro-high` |
| `qwen` | Qwen Code with its own sign-in | `qwen` | `qwen:qwen3-coder-plus` |
| a `type = qwen` section | Qwen Code talking to any OpenAI-compatible server | what the section's `provider =` says: `deepseek`, `openrouter`, `qwen`, `local` … | `deepseek:deepseek-chat` |
| a `type = codex` section with `oss =` | Codex CLI with a local model | `local` | `ollama-codex:gpt-oss:20b` |
| a `type = custom` section | any command you describe | `local` with `cost = local`, else `custom` | `local:qwen3-coder:30b` |

A rung names its agent before the first colon. A rung without a colon, such as `sonnet-high`, is a Claude rung. Attempts recorded before other agents existed are read as Claude.

## Install a built-in agent

The three built-in agents come from npm, the Node.js package manager. Install the one you want and sign in once, as the same user that runs Loopster.

```bash
npm install -g @openai/codex          # then: codex login
npm install -g @google/gemini-cli     # then: gemini (sign in when it asks)
npm install -g @qwen-code/qwen-code   # then: qwen (sign in when it asks)
loopster doctor                       # each agent you use shows ok
```

```powershell
npm install -g @openai/codex
npm install -g @google/gemini-cli
npm install -g @qwen-code/qwen-code
loopster doctor
```

What you see: `loopster doctor` prints an `ok` line for each agent that is installed and signed in. A built-in agent needs no settings file: a rung such as `codex:gpt-6.2-sol-medium` is enough.

## Define your own agents

Other agents are defined in one machine file, `agents.conf` in the kit home. A repository can never define an agent, so a cloned repository cannot make the runner start a command. The file is read as text and never run.

1. Copy the example file into the kit home.

   ```bash
   cp ~/.claude/loopster/agents.conf.example ~/.claude/loopster/agents.conf
   ```

   ```powershell
   Copy-Item "$HOME\.claude\loopster\agents.conf.example" "$HOME\.claude\loopster\agents.conf"
   ```

2. Keep only the sections you use. Each section starts with its name in brackets; the name is the agent in a rung.
3. Run `loopster doctor` and fix any `FAIL` or `warn` line it prints for your agents.

The example file has these ready-made sections, called presets:

| Section | What it reaches | Key variable | Example rung |
|---|---|---|---|
| `deepseek` | DeepSeek's API | `DEEPSEEK_API_KEY` | `deepseek:deepseek-chat` |
| `dashscope` | Qwen models on Alibaba Cloud Model Studio (international address; mainland China uses `https://dashscope.aliyuncs.com/compatible-mode/v1`) | `DASHSCOPE_API_KEY` | `dashscope:qwen3-coder-plus` |
| `openrouter` | Many providers' models behind one OpenRouter key | `OPENROUTER_API_KEY` | `openrouter:qwen/qwen3-coder` |
| `localai` | A local server: Ollama or LM Studio | none | `localai:qwen3-coder:30b` |
| `local` | OpenCode with a local Ollama model (`type = custom`) | none | `local:qwen3-coder:30b` |
| `ollama-codex` | Codex CLI with a local Ollama model | none | `ollama-codex:gpt-oss:20b` |

A `type = qwen` section looks like this:

```text
[deepseek]
type     = qwen
provider = deepseek
base_url = https://api.deepseek.com
key_env  = DEEPSEEK_API_KEY
```

- `provider` is the provider id used for statistics and prices.
- `base_url` is the server address. It must start with `https://`. Plain `http://` is allowed only for your own computer: `localhost`, `127.0.0.1` or `::1`.
- `key_env` is the **name** of the environment variable that holds your key, never the key itself. Set the variable where the runner starts, for example in your shell profile or service settings. Leave it out for a local server.

For a local model, start the server and fetch the model first, for example `ollama pull qwen3-coder:30b`. LM Studio listens on `http://localhost:1234/v1`.

## Use OpenRouter

OpenRouter is a paid service that sells many companies' models behind one account and one key. Loopster reaches it through Qwen Code, a command-line agent that can talk to any OpenAI-compatible server. Use it when you want models from several companies but only one bill.

1. Install Qwen Code as the user that runs Loopster.

   ```bash
   npm install -g @qwen-code/qwen-code
   ```

   ```powershell
   npm install -g @qwen-code/qwen-code
   ```

2. Copy the `[openrouter]` section from the example file into `agents.conf` in the kit home (see [Define your own agents](#define-your-own-agents)).
3. Put your OpenRouter key in the variable `OPENROUTER_API_KEY`, where the runner starts (your shell profile or service settings). Never write the key into `agents.conf`.
4. If you want your own prices, add a line for each model to `prices.conf` (see [Prices for OpenRouter models](costs.md#prices-for-openrouter-models)).
5. Run `loopster doctor`. Then try one small step on a rung such as `openrouter:qwen/qwen3-coder`.

What you see: `loopster doctor` says Qwen Code answers, the address is right and `OPENROUTER_API_KEY` is "set". The trial step finishes like any other step.

### Who made the model

Every OpenRouter model name starts with its maker, such as `anthropic/` or `openai/`. Loopster shows both names, for example "OpenRouter · Anthropic", in the status table, the provider badges and the step details. Costs and accounts still add up under OpenRouter, because OpenRouter sends the bill. Known makers are Anthropic, OpenAI, Google, Qwen, DeepSeek, Meta and Mistral. Any other maker shows as written in the model name.

### Claude models through OpenRouter

You can pick a Claude model through OpenRouter, such as `openrouter:anthropic/claude-sonnet-4.5`. It then runs inside Qwen Code, not inside Claude Code. That means:

- it works with Qwen Code's tools, not Claude Code's;
- Loopster does not see Claude plan usage windows for it;
- your Claude Code MCP servers and settings are not used.

For Claude models, the built-in `claude` agent is the better choice. Use OpenRouter for other companies' models.

## The sandbox must be off

Only `LOOPSTER_SANDBOX=off` runs agents other than Claude. In every other [sandbox](sandbox.md) mode, a step planned for another agent stops with an environment fault that says the sandbox cannot run it yet.

## Tiers

A **tier** says how strong a step needs to be, from `t1` to `t6`. The tier map says which agents and models run each tier, in order. Write a tier in the step tag instead of a rung: `{tier:t4 est:15m tok:4M}`. Add an effort to ask for more thinking: `{tier:t5-xhigh …}`.

| Tier | Use it for | Default (Claude only) |
|---|---|---|
| `t1` | A recipe: the exact change is written in the step, such as a version bump or a rename. No judgement. | `haiku-low` |
| `t2` | A simple edit: one file or a few lines, a clear goal, low risk, one small test. | `sonnet-medium` |
| `t3` | An ordinary step: a normal change in known code with its test, inside one part of the code. | `sonnet-high` |
| `t4` | The default for code and screen work: a feature across several files, a page, tests first. | `opus-medium` |
| `t5` | Hard thinking or a review: designs, security, migrations, a failure nobody understands yet. | `opus-high`, then `opus-xhigh` |
| `t6` | The one or two steps where a mistake costs the whole phase. Rare: at most one step in ten. | `fable-high` |

Claude rung tags such as `{rung:sonnet-high …}` stay valid and start on that rung. The tier map lives in `loopster/tiers.conf` in each project. Each line is `t<n> = <agent>:<model>[-<effort>] …`; a bad line is reported and skipped. Agents in it must be built in or defined in the machine's `agents.conf`.

```bash
loopster tiers show --repo ~/projects/demo-shop
loopster tiers set t4 claude:opus-medium codex:gpt-6.2-sol-medium --repo ~/projects/demo-shop
loopster tiers reset t4 --repo ~/projects/demo-shop
```

```powershell
loopster tiers show --repo "$HOME\projects\demo-shop"
loopster tiers set t4 claude:opus-medium codex:gpt-6.2-sol-medium --repo "$HOME\projects\demo-shop"
```

On the web dashboard the same map is under ⚙ Settings › Tiers and vendors. Every rung setting, such as `LOOPSTER_DEFAULT_RUNG`, `LOOPSTER_FLOOR_RUNG` and `LOOPSTER_VERIFY_RUNG`, also accepts a tier.

A step can narrow its choice with tag words. `vendors:claude,codex` allows only those agents. `local-only` allows only agents that run on your computer. `caps:browser` asks for an agent that can drive a browser. A step that no agent can run is set aside with a line in the owner queue; it never runs on a wrong agent.

## The effort scale

Every agent uses the same effort words: `none`, `low`, `medium`, `high` and `xhigh`. More effort means more thinking, more time and more tokens. `max` is never used in tier maps or step tags.

- Claude Code gets it as `--effort`.
- Codex CLI gets it as its reasoning-effort setting.
- Gemini CLI and Qwen Code get it through a settings file written for each attempt.

When a model does not offer the word asked for, the nearest lower one is used, and the log says so. If your computer already has its own system settings file for Gemini CLI or Qwen Code, Loopster keeps it, and the effort is then not applied.

## Where a retry goes

When a tier lists more than one vendor, `LOOPSTER_VENDOR_POLICY` decides where a failed step goes next. A vendor is the company behind an agent. These examples use the tier `t4 = claude:opus-medium codex:gpt-6.2-sol-medium gemini:pro-high`.

| Policy | What it does | Example path after failures |
|---|---|---|
| `same-vendor-first` (default) | Climbs the same vendor's ladder, then moves to the next tier's first allowed candidate. | `opus-medium` → `opus-high` → `opus-xhigh` → … → the first candidate of `t5` |
| `switch-first` | First tries another vendor of the same tier that this step has not failed on. | `opus-medium` → `codex:gpt-6.2-sol-medium` → `gemini:pro-high` → then climbs |
| `pinned` | Never leaves the first vendor, and waits out its usage limit. | `opus-medium` → `opus-high` → `opus-xhigh` … |

The log shows each change as a `vendor switch:` line.

## Rung trials across vendors

A rung trial sometimes runs a step one rung cheaper, to learn whether the cheaper rung is good enough. With `LOOPSTER_RUNG_TRIAL_VENDORS=1`, the trial instead runs an eligible step, every second time, on the next candidate of another vendor in its tier. If that attempt fails, the step goes back to the tier's first candidate.

## When Claude hits a usage limit

Your Claude plan has usage limits. When one is reached, Loopster normally waits for the reset. It can keep working on another vendor instead:

1. First it tries the tier's other vendors, in order.
2. Then it tries `LOOPSTER_LIMIT_FALLBACK`, one agent rung you name, such as `deepseek:deepseek-chat`.

Guards keep this safe. A step runs on another vendor only when its `Verify:` clause has at least one command to check. The fallback agent runs only steps planned at or below `LOOPSTER_LIMIT_FALLBACK_MAX_RUNG`. It never runs pinned steps or diagnose steps, and it gets one try per step. Under `pinned`, the runner always waits and ignores the fallback. Another vendor's usage may cost money.

## When an API-key agent runs out of credits

Agents that use an API key, such as OpenRouter, OpenAI, DeepSeek, DashScope or Gemini, are paid in advance or by card. When the account has no credits left, or billing is off, the agent stops with an error. Loopster recognises that error and does not treat it as a failed try.

What happens:

1. The step is set aside at once. It is not retried, not moved to a stronger model and not waited out like a rate limit.
2. You get one alert ("top up credits for <agent>") and one line in the owner queue. The alert uses the `owner_action` event (see [Notifications](notifications.md)).
3. Loopster carries on with the steps that do not depend on that step.

How to go on:

1. Top up the credits, or turn billing back on, on the provider's website.
2. Run `loopster problems` to see the step.
3. Retry it: `python3 loopster/controls.py request retry-now --step <id>`, or the **Retry now** button in the web page's Problems panel. If the check cannot tell, use `resolve` or **Mark resolved** instead (see [What you can do](dependencies.md#what-you-can-do)).

If skipping ahead is off (`LOOPSTER_BLOCK_AFTER=0`), the runner waits and checks again from time to time instead. A step that ran on the agent only because Claude hit its usage limit waits for Claude instead.

Loopster knows each provider's published wording for these errors. When an agent fails with a message it does not recognise, the first such message is kept once in `loopster/.state/agent-errors/`. Keys, tokens, account ids and e-mail addresses are masked in it.

## Accounts and keys

Each agent can use a named account: a sign-in folder, or for API agents a key variable. The command `loopster accounts add <label> <folder> --agent <agent> --key-env <NAME>` adds one. `LOOPSTER_ACCOUNTS` picks one per agent in a project, for example `codex=work`. An unknown label stops the step as an environment fault; Loopster never uses another account instead. Key values are only passed to the worker, never shown or stored by Loopster. See [loopster accounts](loopster-cli.md#accounts).

## What loopster doctor checks

`loopster doctor` checks, for agents:

- `agents.conf` can be read, and how many agents it defines;
- each agent: that its program is installed and answers `--version`;
- each `type = qwen` section: its `base_url`, and whether its key variable is set (the name and "set" or "not set" only);
- each tier of each project: that at least one candidate's agent is installed;
- `pinned` together with a limit fallback (the fallback is ignored), and a ladder that mixes agents.

## If something goes wrong

- **A step stops with "unavailable (LOOPSTER_SANDBOX=… cannot run it yet)".** Another agent was planned while the sandbox is on. Set `LOOPSTER_SANDBOX=off`, or retag the step with a Claude rung.
- **`loopster doctor` says an agent is not installed or not signed in.** Install it with npm and sign in as the user that runs Loopster. Then run `loopster doctor` again.
- **A step is set aside and the owner queue says no agent fits.** Its `vendors:`, `local-only` or `caps:` words allow no agent of its tier. Change the tag, or add an agent to the tier with `loopster tiers set`.
- **The log says `effort: … not applied (a system settings file exists)`.** Your computer has its own Gemini CLI or Qwen Code system settings. Remove that file if you want Loopster's effort to apply.
- **A step is set aside with "top up credits".** The agent's account is out of credits. Top up, then retry the step (see [When an API-key agent runs out of credits](#when-an-api-key-agent-runs-out-of-credits)).
- **The key is not found.** `key_env` must be the variable's name, and the variable must be set where the runner starts, not only in your terminal.

Next: [Costs and prices](costs.md) · [Writing phases](writing-programs.md) · [Documentation home](README.md)
