# Costs and prices

Loopster shows what each step would cost at the AI providers' public prices. This helps you compare models and agents: which rung is cheap enough, which provider costs more for the same work. This page explains where each cost number comes from, the price table, and how to set your own prices.

Before you start: nothing. Read [Other AI agents and providers](agents.md) if you use agents other than Claude.

Contents: [A cost is not a bill](#a-cost-is-not-a-bill) · [Where a cost comes from](#where-a-cost-comes-from) · [See the price table](#see-the-price-table) · [Set your own prices](#set-your-own-prices) · [Prices for OpenRouter models](#prices-for-openrouter-models) · [Recorded costs never change](#recorded-costs-never-change) · [How costs show on the dashboards](#how-costs-show-on-the-dashboards) · [If something goes wrong](#if-something-goes-wrong)

## A cost is not a bill

Every cost Loopster shows is a **list-price equivalent**: what the tokens would cost at the provider's public prices. On a subscription plan, such as a Claude plan, you pay your plan and not this amount. The number is there to compare rungs, agents and phases.

The built-in prices are a starting point with a date. Providers change their prices; check them against the provider's price page and set your own where they differ.

## Where a cost comes from

Loopster uses one rule for every attempt, in this order:

1. **Reported.** When the agent reports a cost itself, as Claude Code does, that number is used.
2. **Priced.** Otherwise, when the agent reports token counts and the price table knows its provider and model, Loopster multiplies them.
3. **Local.** A model on your own computer (provider `local`) costs no money and shows as `local`.
4. **Unknown.** Anything else shows `n/a`. Loopster never guesses a price.

## See the price table

`loopster prices` prints the price table in use: one row per provider and model, in dollars per million tokens.

```bash
loopster prices
loopster prices --json     # the same table for a script
```

```powershell
loopster prices
loopster prices --json
```

What you see:

```text
provider  model                         input   output   c.read  c.write  date       source
claude    claude-sonnet-4*                  3       15      0.3     3.75  2026-12-07 https://docs.claude.com/…
deepseek  deepseek-chat                  0.28     0.42    0.028     0.28  2026-12-07 https://api-docs.deepseek.com/…
```

- `input` and `output` are the prices of tokens sent to and written by the model.
- `c.read` and `c.write` are the prices of reading and writing cached input.
- A model ending in `*` matches every model whose name starts that way; the longest match wins.
- `date` is the day the price starts. `source` is where it came from: the provider's page, your `prices.conf` line, or the project setting.

## Set your own prices

Your own prices win over the built-in table. There are two places, and the first one wins:

1. `LOOPSTER_AGENT_PRICES`, a setting per project (see [Controls](controls.md)).
2. `prices.conf` in the kit home, for the whole machine.

To set machine prices:

1. Copy the example file.

   ```bash
   cp ~/.claude/loopster/prices.conf.example ~/.claude/loopster/prices.conf
   chmod 600 ~/.claude/loopster/prices.conf
   ```

   ```powershell
   Copy-Item "$HOME\.claude\loopster\prices.conf.example" "$HOME\.claude\loopster\prices.conf"
   ```

2. Add one line per model: `<provider>:<model> = <input>/<output>[/<cache read>[/<cache write>]] [@<date>]`.

   ```text
   deepseek:deepseek-chat = 0.27/1.10/0.07 @2026-12-01
   openai:gpt-6.2* = 1.25/10/0.125
   ```

3. Run `loopster prices` and check that your lines show with `prices.conf` as their source.

The file is read as text and never run. Loopster refuses it when other users can change it. A bad line is reported with its line number and skipped.

The project setting uses agent names instead of providers: `LOOPSTER_AGENT_PRICES="deepseek:deepseek-chat=0.27/1.10/0.07"`, in dollars per million tokens.

## Prices for OpenRouter models

OpenRouter sells other companies' models, so the built-in table has no rows of its own for it. Loopster finds a price in this order:

1. your `LOOPSTER_AGENT_PRICES` setting or `prices.conf` line for that model, for example `openrouter:qwen/qwen3-coder = 0.22/0.95`;
2. otherwise the maker's own list price from the built-in table, for example Anthropic's price for `openrouter:anthropic/claude-sonnet-4.5`.

The second kind of cost says "<maker> list price", for example "Anthropic list price". It does not include OpenRouter's own fee, so your bill may be a little higher. This works for models made by Anthropic, OpenAI, Google, Qwen and DeepSeek. Other models show `n/a` until you add a `prices.conf` line.

## Recorded costs never change

Each attempt's cost is worked out once, when the attempt ends, with the price dated on or before that day. It is stored with the price's date. A later price change, or a new `prices.conf` line, never changes the cost of an attempt already recorded. Old totals therefore stay the same over time.

## How costs show on the dashboards

- A total such as `$4.20` adds every known cost.
- A `*` after a total, such as `$4.20*`, means some attempts had no known cost. The tooltip says how many were priced, for example "12 of 15 attempts priced".
- `n/a` means no attempt in the total has a known cost.
- `local` means every attempt ran on a local model.

The Cost column's tooltip repeats that the number is a list-price equivalent, not a bill.

## If something goes wrong

- **A step shows `n/a`.** The agent reported neither a cost nor token counts, or the price table does not know its model. Run `loopster prices` and add a line for that provider and model.
- **My `prices.conf` lines do not show.** The file may be writable by other users; run `chmod 600` on it. Or a line has a typo: `loopster prices` names the bad line.
- **Old costs did not change after I fixed a price.** That is on purpose: recorded costs are never repriced.

Next: [Other AI agents and providers](agents.md) · [Web dashboard](web-dashboard.md) · [Documentation home](README.md)
