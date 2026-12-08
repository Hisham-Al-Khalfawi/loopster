#!/usr/bin/env python3
"""Loopster demo: fictional platforms for trying the dashboards without Claude.

  python3 make_demo.py [--out DIR] [--state mid|editor|hub] [--now T] [--version V]
                                                                  build the demo platforms, print where they are
  python3 make_demo.py run --loop DIR/acme-shop/loopster [--interval S] [--steps N]
                                                                  stand-in runner: finishes a step every S seconds
  python3 make_demo.py serve [--out DIR] [--port 8799] [--interval S] [--version V] [--state S]
                                                                  build, start the stand-in runner and open
                                                                  `loopster web --read-only` on the demo (Ctrl+C ends both)

The demo builds two platforms in DIR (default: a new temporary folder):
- `acme-shop`: running program `checkout-v2` (queued by `dana`) at step S016 of 31, steps on several rungs and
  tier tags, a retry, an escalation, a deferred step with a dependent, a usage-limit wait, a step run on Codex
  (OpenAI) after a usage-limit fallback, two accounts, runner verification on (passes, one verify failure that
  reopened a step), a blocked step parked on its branch, an owner action, an open stage gate, a step running
  long, a sandbox mode line, an undo, and an archived program queued through a web token. It also has knowledge
  files, a learned pitfall, the program's brief, kept worker streams of finished steps and the running step's live
  stream (Work view and Live screen).
- `acme-api`: idle, one archived program and one queued program whose plan check prints warnings. Its history
  shows adoption: the generated `knowledge-files` program ran first and wrote its knowledge files.

States: `mid` (the above), `editor` (also a draft program in acme-shop's program editor, with one plan-check error
and one warning) and `hub` (also two fake hosts, alpha.example.org with 2 projects and beta.example.org with 1
project in a usage-limit wait, in DIR/hub; `serve --state hub` shows them through a stand-in ssh, no network).

Nothing here calls Claude, the network or a real platform. Every timestamp is relative to --now (default:
$LOOPSTER_DEMO_NOW as epoch seconds or ISO 8601 UTC, else the current time). --version (default: the kit's
VERSION) is the kit version the demo shows: the platforms' KIT_VERSION, and with `serve` a copy of the kit with that
VERSION (also the demo's kit home), so the web header and About show it; the kit's own VERSION never changes.
Standard library only; Linux, macOS and Windows.
"""
import argparse
import datetime as dt
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATES = ("mid", "editor", "hub")  # editor: + a draft in the program editor; hub: + two fake hosts
MODEL_IDS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5",
             "fable": "claude-fable-5-2"}
PRICE = {"haiku": 1.0, "sonnet": 3.0, "opus": 5.0, "fable": 15.0}  # demo cost per million input-equivalent tokens
TIER_RUNG = {"t1": "haiku-low", "t2": "sonnet-medium", "t3": "sonnet-high", "t4": "opus-medium", "t5": "opus-high"}
FALLBACK_RUNG = "codex:gpt-5.5-high"   # the other agent a step runs on while Claude is in its usage limit
SHOP_QUEUER = "dana"                   # people: an OS account queued checkout-v2 ...
ARCHIVE_QUEUER = "web:t7:lee"          # ... a web token queued the archived catalogue program


def kit_dir():
    """The kit folder: the installed kit home (<kit home>/demo/make_demo.py) or the source tree (kit/demo/)."""
    for d in (HERE.parent, HERE.parent.parent / "kit"):
        if (d / "status.py").is_file() and (d / "metrics.py").is_file():
            return d
    sys.exit("make_demo: cannot find the kit (status.py) next to %s" % HERE)


def parse_now(text):
    if not text:
        return int(time.time())
    if text.isdigit():
        return int(text)
    t = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.timezone.utc)
    return int(t.timestamp())


def stamp(epoch, fmt="%Y-%m-%d %H:%M:%S UTC"):
    return time.strftime(fmt, time.gmtime(epoch))


def write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def append(path, text):
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(text)


# ------------------------------------------------------------------------------------------------ the plans

SHOP_TOPICS = [
    ("T1 — Cart model", "the cart service in `services/cart/`; tests with `make test-cart`.", [
        ("sonnet-medium", 10, "1.2M", "Cart line items: quantity limits and merge of equal SKUs"),
        ("sonnet-medium", 8, "1.0M", "Cart totals with tax rules per region"),
        ("opus-medium", 14, "2.0M", "Discount codes: stacking rules and expiry"),
        ("haiku-low", 5, "400k", "Rename `cart_v1` fixtures to `cart`"),
        ("sonnet-high", 12, "1.6M", "Saved carts for signed-in users"),
        ("opus-high", 14, "2.8M", "Review T1: read the topic's diff, fix defects, insert follow-up steps"),
    ]),
    ("T2 — Payments", "the payment adapter in `services/pay/`; sandbox keys only.", [
        ("opus-medium", 12, "2.0M", "Payment intent API with idempotency keys"),
        ("sonnet-medium", 10, "1.4M", "Webhook receiver with signature check"),
        ("sonnet-medium", 9, "1.2M", "Refunds: partial and full, with audit lines"),
        ("sonnet-high", 12, "1.8M", "Retry queue for failed captures"),
        ("haiku-low", 4, "300k", "Move payment constants to `config/pay.toml`"),
        ("opus-high", 14, "2.8M", "Review T2: read the topic's diff, fix defects, insert follow-up steps"),
    ]),
    ("T3 — Checkout flow", "the web app in `web/checkout/`; e2e with `npm run e2e`.", [
        ("gate", None, None, "Stage gate for T3 — Checkout flow"),
        ("t2", 12, "1.5M", "Address step with postcode lookup stub"),
        ("t4", 14, "2.2M", "Shipping options from the rates table"),
        ("t2", 10, "1.3M", "Order summary page"),
        ("t3", 13, "1.8M", "Guest checkout with e-mail confirmation"),
        ("t1", 5, "400k", "Copy edits on the checkout pages"),
        ("t2", 11, "1.4M", "Accessibility pass: labels, focus order, contrast"),
        ("opus-high", 14, "2.8M", "Review T3: read the topic's diff, fix defects, insert follow-up steps"),
    ]),
    ("T4 — Orders and release", "the order service and the release notes.", [
        ("sonnet-medium", 10, "1.3M", "Order records and status history"),
        ("opus-medium", 13, "2.0M", "Inventory reservation with timeout release"),
        ("sonnet-medium", 9, "1.1M", "Order e-mails from templates"),
        ("sonnet-high", 12, "1.7M", "Admin order search"),
        ("sonnet-medium", 10, "1.2M", "Load test script for checkout (local only)"),
        ("haiku-low", 5, "500k", "Changelog entry and version bump"),
        ("sonnet-medium", 8, "1.0M", "Docs: checkout-v2 runbook"),
        ("opus-high", 14, "2.8M", "Review T4: read the topic's diff, fix defects, insert follow-up steps"),
        ("opus-medium", 10, "1.5M", "Final verification: full test suite and e2e on a clean checkout"),
        ("sonnet-medium", 6, "800k", "Program record: summary, decisions, open items"),
        ("haiku-low", 4, "300k", "Tidy: remove feature flags that checkout-v2 retired"),
    ]),
]
SHOP_DONE = 12          # S001–S012 settled (S011 deferred counts as not done); S013 gate open, S016 running
SHOP_DEFERRED = "S011"
SHOP_DEPENDENT = "S025"  # depends on the deferred step (after:S011): deferred with it
SHOP_WAIT = "S010"      # the usage limit is waited out
SHOP_FALLBACK = "S012"  # the usage limit again: run on FALLBACK_RUNG (Codex, OpenAI) while Claude waits
SHOP_GATE = "S013"      # open stage gate (strategy continue): holds S017
SHOP_PARKED = "S014"    # blocked after its step-scope fault; its files parked on loopster/parked/S014
SHOP_OWNER = "S015"     # blocked at once: owner action (the worker's ENV_FAULT said Kind: owner)
SHOP_RUNNING = "S016"   # running (skip ahead past the blocked steps), longer than its estimate
SHOP_SECOND_ACCOUNT = "S007"  # from this step on, Claude runs on the account `work`
SHOP_EXTRA = {          # extra tag words and lines under a step in TASKS.md (the dates are filled in later)
    "S011": {"lines": ["  - Deferred {date}: three attempts failed: the payment sandbox has no 3-D Secure test card"]},
    "S013": {"lines": ["  - Q1: Which mailer sends the guest checkout e-mails? | options: Fixture mailer (recommended)"
                       " / SMTP sandbox / Hold e-mails until launch | affects: S017"]},
    "S014": {"tag": "after:S012"}, "S015": {"tag": "after:S012"}, "S016": {"tag": "after:S012"},
    "S017": {"tag": "after:S013,S016"}, "S018": {"tag": "after:S016"}, "S019": {"tag": "after:S016"},
    "S025": {"tag": "after:S011", "lines": ["  - Deferred {date}: depends on deferred S011"]},
}
SHOP_RETRY = "S003"     # attempt 1 handed off, attempt 2 done on the same rung
SHOP_ESCALATED = "S007"  # no progress on opus-medium, escalated to opus-high and done
SHOP_VERIFY_FAIL = "S009"  # verify failed after attempt 1: reopened, attempt 2 passed
SHOP_UNDO = "S004"      # undone once and redone
SHOP_BRIEF = "loopster/briefs/checkout-v2.md"

API_TOPICS = [
    ("T1 — Rate limits", "the API gateway in `gateway/`.", [
        ("sonnet-medium", 10, "1.2M", "Token bucket per API key"),
        ("sonnet-medium", 8, "1.0M", "429 responses with Retry-After"),
        ("opus-high", 14, "2.6M", "Review T1: read the diff, fix defects"),
    ]),
]

API_QUEUED = [
    ("T1 — Pagination", "list endpoints in `api/v2/`.", [
        ("sonnet-medium", 10, "1.2M", "Cursor pagination for /orders"),
        ("sonnet-medium", 45, "1.4M", "Cursor pagination for /customers and /products with docs"),
        (None, None, None, "Update the SDK examples"),
    ]),
]

ARCHIVED_SHOP = [
    ("T1 — Catalogue", "the catalogue service.", [
        ("sonnet-medium", 10, "1.2M", "Product variants"),
        ("sonnet-medium", 9, "1.1M", "Category tree"),
        ("haiku-low", 4, "300k", "Seed data for local runs"),
        ("opus-high", 14, "2.6M", "Review T1: read the diff, fix defects"),
    ]),
]


def step_list(topics):
    """Steps in file order; `rung` is the rung a step starts on (a tier tag's first rung), `tier` its tier tag."""
    out, n = [], 0
    for _title, _ctx, steps in topics:
        for rung, est, tok, text in steps:
            n += 1
            tier = rung if rung in TIER_RUNG else None
            out.append({"id": "S%03d" % n, "rung": TIER_RUNG.get(rung, rung), "tier": tier, "est": est, "tok": tok,
                        "text": text, "gate": rung == "gate"})
    return out


def tasks_text(slug, title, topics, marks, header=(), extra=None, when=""):
    """loopster/TASKS.md: program marker, header, topics; MARKS maps a step id to 'x' or '~'; HEADER adds lines
    (`Queued-by:`, `Gate strategy:`); EXTRA maps a step id to extra tag words and lines under it ({date} = WHEN)."""
    extra = extra or {}
    lines = ["<!-- program: %s -->" % slug, "# Loopster tasks — %s" % title, "",
             "Program: %s (demo data: a fictional project, nothing here is real)." % title]
    lines += list(header) + ["", "## Context loading", "", "- `cat loopster/RULES.md`; read the files your step names.", ""]
    n = 0
    for name, ctx, steps in topics:
        lines += ["## %s" % name, "", "Context: %s" % ctx, ""]
        for rung, est, tok, text in steps:
            n += 1
            sid = "S%03d" % n
            x = extra.get(sid, {})
            words = (["tier:%s" % rung] if rung in TIER_RUNG else ["rung:%s" % rung]) if rung and rung != "gate" else []
            if words:
                words += ["est:%dm" % est, "tok:%s" % tok]
            if x.get("tag"):
                words.append(x["tag"])
            tag = " {%s}" % " ".join(words) if words else (" {gate}" if rung == "gate" else "")
            end = "." if rung == "gate" else ". Verify: `make test`."
            lines.append("- [%s] **%s**%s %s%s" % (marks.get(sid, " "), sid, tag, text, end))
            lines += [ln.replace("{date}", when) for ln in x.get("lines", ())]
        lines.append("")
    return "\n".join(lines)


def tok_number(tok):
    tok = tok.strip()
    mult = {"k": 1e3, "M": 1e6}.get(tok[-1], 1)
    return int(float(tok.rstrip("kM")) * mult)


def record(program, s, rung, attempt, started, secs, outcome, tokens, base_rung=None, verify=None, cont=0,
           account=None, actor=None):
    agent, _sep, rest = rung.rpartition(":")
    model, effort = rest.rsplit("-", 1) if agent else rest.split("-", 1)
    out = int(tokens * 0.006)
    cw = int(tokens * 0.03)
    inp = 60 + attempt * 9
    think = int(tokens * 0.002)
    cr = tokens - out - cw - inp - think
    cost = round(tokens / 1e6 * PRICE.get(model, 2.5) * 0.12, 6)
    toks = {"input": inp, "output": out, "cache_write": cw, "cache_read": cr, "thinking": think, "total": tokens}
    r = {"program": program, "step": s["id"], "rung": rung, "base_rung": base_rung or s["rung"], "model": model,
         "effort": effort, "attempt": attempt, "resumed": "0", "rc": 0, "started": started, "ended": started + secs,
         "secs": secs, "est_secs": s["est"] * 60, "est_tokens": tok_number(s["tok"]), "est_source": "tag",
         "outcome": outcome, "continues": cont, "tag_rung": s["rung"], "trial_arm": "off",
         "session_id": "demo-%s-%s-%d" % (program, s["id"], attempt), "num_turns": 20 + secs // 40,
         "tokens_total": tokens, "tokens_source": "result", "cost_usd": cost, "tokens": toks,
         "per_model": {MODEL_IDS.get(model, model): dict(toks, cost_usd=cost)}, "base_context": 21000 + attempt * 300}
    if agent:  # another agent's rung (FEATURES § 20.1): its own agent and provider
        r.update({"agent": agent, "provider": {"codex": "openai", "gemini": "google"}.get(agent, agent)})
    if s.get("tier"):
        r["tier"] = s["tier"]
    if account:
        r["account"] = account
    if actor:
        r["actor"] = actor
    if verify:
        r.update({"verify": verify, "verify_secs": 6, "verify_checks": 2})
    return r


def progress_entry(sid, status, t, did, verified="`make test` → ok", handoff="none"):
    return ("\n### %s — %s — %s\n- Did: %s\n- Verified: %s\n- Commit: see git log ([%s])\n- Handoff: %s\n"
            % (sid, status, stamp(t, "%Y-%m-%d %H:%M UTC"), did, verified, sid, handoff))


PROGRESS_HEAD = ("# Loopster progress log\n\nAppend-only. One entry per worker session, newest at the bottom.\n"
                 "(Demo data: a fictional project.)\n\n---\n")


class Loop:
    """One demo platform's Loopster folder: the files a real runner would have written."""

    def __init__(self, repo, kit):
        self.repo = Path(repo)
        self.dir = self.repo / "loopster"
        self.kit = kit
        self.log_lines, self.metrics, self.progress = [], [], [PROGRESS_HEAD]
        self.actor, self.accounts = None, {}   # who queued the program; step id -> account label from then on

    def install(self, version):
        """The kit's Loopster scripts as install.sh would place them (copied, so status.py and the web find them)."""
        self.dir.mkdir(parents=True, exist_ok=True)
        for f in self.kit.iterdir():
            if f.is_file() and (f.suffix in (".py", ".sh") or f.name == "PROMPT.md") and f.name not in ("selftest.sh", "install.sh", "make_bootstrap.sh"):
                shutil.copy2(f, self.dir / f.name)
        eng = self.kit / "engine"
        if eng.is_dir():  # with its packages (agents/: providers and tiers), as install.sh copies it
            shutil.copytree(eng, self.dir / "engine", dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tests"))
        tpl = self.kit / "models.conf.template"
        conf = tpl.read_text(encoding="utf-8") if tpl.is_file() else ""
        write(self.dir / "models.conf", conf + "\n# demo settings\nLOOPSTER_VERIFY=commands\nLOOPSTER_SANDBOX=off\n"
              "LOOPSTER_LIVE_VIEW=on\n")
        write(self.dir / "KIT_VERSION", version + "\n")
        write(self.dir / "RULES.md", "# Loopster worker rules — demo platform\n\n- Demo data: a fictional project.\n")
        write(self.repo / ".gitignore", "loopster/.state/\nloopster/.lock*\nloopster/*.log\n")

    def log(self, t, text):
        self.log_lines.append("[%s] %s" % (stamp(t), text))

    def flush(self):
        write(self.dir / "loopster.log", "\n".join(self.log_lines) + "\n")
        write(self.dir / "metrics.jsonl", "".join(json.dumps(r, separators=(",", ":"), ensure_ascii=False) + "\n"
                                                  for r in self.metrics))
        write(self.dir / "PROGRESS.md", "".join(self.progress))


def worker_output(t, sid, secs, it, line):
    return ["----- worker output (iteration %d, exit 0, %ds) -----" % (it, secs), line, "", "STEP_DONE %s" % sid,
            "----- end worker output -----"]


def run_history(lp, program, steps, upto, t0, specials, adopt=()):
    """Attempts of steps[0:upto] from t0: metrics, PROGRESS entries and loopster.log lines (ADOPT: the `adopt:` lines
    logged when the program starts). Returns the end time."""
    t, it, account = t0, 0, None
    total = len(steps)
    done = 0
    lp.log(t, "=== Loopster start: repo=<demo>/%s soft limit=15m, safety cap=60m (timeout) push disabled while running;"
              " model ladder on; metrics on ===" % lp.repo.name)
    lp.log(t, "sandbox: off")
    for line in adopt:
        lp.log(t, "adopt: " + line)
    lp.log(t, "active program: %s" % program)
    for i, s in enumerate(steps[:upto]):
        sp = specials.get(s["id"], {})
        attempts = sp.get("attempts") or [(s["rung"], "done", None)]
        if s["id"] in lp.accounts:
            account = lp.accounts[s["id"]]
            lp.log(t, "account: claude runs on %s from %s on" % (account, s["id"]))
        for a, (rung, outcome, verify) in enumerate(attempts, 1):
            it += 1
            secs = int(s["est"] * 60 * (0.7 + ((i * 37 + a * 11) % 9) / 10.0))
            tok = int(tok_number(s["tok"]) * (0.6 + ((i * 53 + a * 7) % 10) / 10.0))
            left = total - done
            lp.log(t, "--- iteration %d [%s]: step %s (%d unchecked) on %s, attempt %d ---"
                   % (it, program, s["id"], left, rung, a))
            if sp.get("limit") and a == 1:
                lp.log(t, "usage limit reached; waiting until %s (resets at the limit window)" % stamp(t + 1800, "%H:%M UTC"))
                lp.metrics.append(record(program, s, rung, a, t, 40, "limit", 60000, account=account, actor=lp.actor))
                t += 1800
                lp.log(t, "usage limit wait over; retrying %s on %s" % (s["id"], rung))
            if sp.get("fallback") and a == 1:
                lp.log(t, "usage limit reached; Claude waits until %s" % stamp(t + 2400, "%H:%M UTC"))
                lp.metrics.append(record(program, s, s["rung"], a, t, 35, "limit", 50000, account=account,
                                         actor=lp.actor))
                t += 40
                lp.log(t, "vendor switch: %s %s → %s (usage limit)" % (s["id"], s["rung"], rung))
            on_claude = ":" not in rung
            lp.metrics.append(record(program, s, rung, a, t, secs, outcome, tok, verify=verify,
                                     account=account if on_claude else "default", actor=lp.actor))
            t += secs
            if outcome == "done":
                if verify:
                    lp.log(t, "verify passed: %s — 2 checks, 6s" % s["id"])
                done += 1
                nxt = steps[i + 1]["id"] if i + 1 < total else "none"
                lp.log_lines += worker_output(t, s["id"], secs, it, "Done: %s." % s["text"])
                lp.log(t, "iteration %d finished in %ds." % (it, secs))
                lp.log(t, "step done: %s [%s] — %d/%d steps (%d%%), %ds; next: %s"
                       % (s["id"], program, done, total, 100 * done // total, secs, nxt))
                lp.progress.append(progress_entry(s["id"], "DONE", t, s["text"] + " (demo)."))
            elif outcome == "verify_failed":
                lp.log(t, "verify failed: %s — `make test` exited 1 (2 tests failed); reopened" % s["id"])
                lp.progress.append(progress_entry(s["id"], "DONE", t, s["text"] + " (demo; reopened by the "
                                                  "runner's verification)."))
            elif outcome == "handoff":
                lp.log(t, "iteration %d finished in %ds." % (it, secs))
                lp.log(t, "step %s not finished (handoff); retrying on %s." % (s["id"], rung))
                lp.progress.append(progress_entry(s["id"], "INCOMPLETE", t, "half of: " + s["text"],
                                                  "`make test` → 2 failures", "finish the remaining cases"))
            elif outcome == "no_progress":
                up = attempts[a][0] if a < len(attempts) else rung
                lp.log(t, "step %s not finished on %s; next attempt escalates to %s." % (s["id"], rung, up))
                lp.progress.append(progress_entry(s["id"], "FAILED", t, "tried: " + s["text"],
                                                  "`make test` → fails", "needs a stronger rung"))
            t += 3
        if sp.get("deferred"):
            lp.log(t, "step %s stuck (3 failed attempts): deferred to the owner queue" % s["id"])
            lp.log(t, "deferred: %s" % s["id"])
            lp.progress.append(progress_entry(s["id"], "STUCK", t, "three attempts failed on the sandbox payment"
                                              " provider's test card set", "n/a", "owner: provide a test card"))
        if sp.get("undo"):
            lp.log(t, "undo: %s reverted 1 commits (d3m0c0d) via web" % s["id"])
            lp.metrics.append({"kind": "undo", "program": program, "step": s["id"], "commits": 1,
                               "sha": "d3m0c0d3m0c0", "source": "web", "t": t})
            t += 60
    return t


def engine_module(kit, name):
    """A module of the kit's engine (blocked.py, gates.py): the demo writes their state files with their own code."""
    eng = str(kit / "engine")
    if eng not in sys.path:
        sys.path.insert(0, eng)
    return __import__(name)


def env_fault_entry(sid, t, error, probe, kind):
    return ("\n### %s — ENV_FAULT — %s\n- Error: %s\n- Probe: `%s`\n- Fault scope: step\n- Kind: %s\n"
            "- Why: the step cannot go on until this is fixed\n" % (sid, stamp(t, "%Y-%m-%d %H:%M UTC"), error, probe, kind))


# ------------------------------------------------------------------- knowledge, brief, pitfall, activity, editor, hub

ADOPT_ACTOR = "loopster-adopt"   # the actor of the generated knowledge-files program (adoption)
KNOWLEDGE_TOPICS = [
    ("T1 — Knowledge files", "the project's knowledge files in `loopster/knowledge/`.", [
        ("sonnet-high", 12, "1.5M", "Map: the project's modules and entry points (`map.md`)"),
        ("sonnet-medium", 10, "1.2M", "Facts and contracts: stack, commands, routes (`facts.md`, `contracts.md`)"),
        ("sonnet-medium", 6, "800k", "Check and stamp the knowledge files"),
    ]),
]
# (file, area title, area anchor, area text, [(entry title, anchor, source files, bullet lines)])
SHOP_SOURCES = {
    "services/cart/cart.py": "def add_line(cart, sku, qty):\n    \"\"\"Add QTY of SKU; equal SKUs merge.\"\"\"\n",
    "services/pay/adapter.py": "def create_intent(amount, key):\n    \"\"\"Payment intent with an idempotency key.\"\"\"\n",
    "web/checkout/address.ts": "export function address(postcode: string) { return lookup(postcode); }\n",
    "Makefile": "test-cart:\n\t$(MAKE) -C services/cart test\n",
}
SHOP_KNOWLEDGE = [
    ("map.md", "Services", "k-services", "The shop's back-end services and the checkout web app.", [
        ("Cart service", "k-cart", ["services/cart/cart.py"],
         ["`services/cart/cart.py` — cart line items, totals and discount codes."]),
        ("Payment adapter", "k-pay", ["services/pay/adapter.py"],
         ["`services/pay/adapter.py` — payment intents, webhooks and refunds; sandbox keys only."]),
        ("Checkout web app", "k-checkout", ["web/checkout/address.ts"],
         ["`web/checkout/` — the checkout pages; `address.ts` asks the postcode lookup stub."]),
    ]),
    ("facts.md", "Commands", "k-commands", "How to build and test the shop.", [
        ("Tests", "k-commands-tests", ["Makefile"],
         ["`make test` — every unit test.", "`make -C services/cart test` — the cart tests only.",
          "`npm run e2e` — the checkout end-to-end tests (needs the postcode stub on port 7070)."]),
    ]),
    ("contracts.md", "Routes", "k-routes", "The routes the checkout uses.", [
        ("Payment intents", "k-route-pay", ["services/pay/adapter.py"],
         ["`POST /pay/intents` — body `{amount, currency}`, header `Idempotency-Key`; answers the intent id."]),
    ]),
]
API_SOURCES = {
    "gateway/limits.py": "def take(bucket, key):\n    \"\"\"One token from the bucket of KEY.\"\"\"\n",
    "api/v2/orders.py": "def list_orders(cursor=None):\n    \"\"\"Orders, newest first.\"\"\"\n",
    "Makefile": "test:\n\tpython3 -m unittest\n",
}
API_KNOWLEDGE = [
    ("map.md", "Modules", "k-modules", "The API gateway and the version 2 endpoints.", [
        ("Gateway", "k-gateway", ["gateway/limits.py"], ["`gateway/limits.py` — rate limits per API key."]),
        ("Orders API", "k-orders", ["api/v2/orders.py"], ["`api/v2/orders.py` — the /orders endpoints."]),
    ]),
    ("facts.md", "Commands", "k-commands", "How to test the API.", [
        ("Tests", "k-commands-tests", ["Makefile"], ["`make test` — every unit test."]),
    ]),
    ("contracts.md", "Routes", "k-routes", "The public routes.", [
        ("Orders", "k-route-orders", ["api/v2/orders.py"], ["`GET /v2/orders` — a page of orders, newest first."]),
    ]),
]
PITFALL = {"anchor": "k-pit-3f9a1c07", "shape": "make test-cart", "error": "No rule to make target 'test-cart'",
           "fix": "make -C services/cart test", "evidence": "checkout-v2 S002/1, S005/1"}


def write_knowledge(lp, name, sources, t, spec=None):
    """The project's knowledge files (map.md, facts.md, contracts.md) over small source files, stamped by the kit's
    own knowledge.py, so `loopster knowledge` and the web read them as fresh."""
    spec = spec or (SHOP_KNOWLEDGE if name == "acme-shop" else API_KNOWLEDGE)
    for rel, text in sources.items():
        write(lp.repo / rel, text)
    knowledge = engine_module(lp.kit, "knowledge")
    titles = {"map.md": "Knowledge map", "facts.md": "Knowledge facts", "contracts.md": "Knowledge contracts"}
    for fname, area, aanchor, atext, entries in spec:
        lines = [knowledge.MARKER, "# %s: %s" % (titles[fname], name), "",
                 "Built: %s · kit %s" % (stamp(t, "%Y-%m-%d %H:%M UTC"), (lp.dir / "KIT_VERSION").read_text(
                     encoding="utf-8").strip()), "", "## %s {#%s}" % (area, aanchor), "", atext, ""]
        for title, anchor, srcs, bullets in entries:
            lines += ["### %s {#%s}" % (title, anchor), "",
                      "Sources: " + " · ".join("`%s` @000000000000" % s for s in srcs), ""] + \
                     ["- " + b for b in bullets] + [""]
        write(lp.dir / "knowledge" / fname, "\n".join(lines))
    tool = str(lp.dir / "engine" / "knowledge.py")
    for verb in (["stamp", "--all"], ["check"]):
        r = subprocess.run([sys.executable, "-B", tool] + verb + ["--repo", str(lp.repo)], capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            sys.exit("make_demo: knowledge %s failed: %s" % (verb[0], (r.stdout + r.stderr).strip()[-400:]))


def write_pitfall(lp, t):
    """One learned pitfall in facts.md, as the runner writes it after two attempts made the same mistake."""
    knowledge = engine_module(lp.kit, "knowledge")
    p = PITFALL
    knowledge.learned_put(lp.repo, p["anchor"], "`%s`: %s → `%s`" % (p["shape"], p["error"][:40], p["fix"]), [
        "Learned: %s · confirmations 2 · evidence %s" % (stamp(t, "%Y-%m-%d"), p["evidence"]), "",
        "- When: `%s` fails with \"%s\"." % (p["shape"], p["error"]), "- Do instead: `%s`." % p["fix"]])


BRIEF_SHARED = {
    "Owner decisions": ["- Payments use sandbox keys only; no real card number ever appears in a test."],
    "Rules": ["- Demo data: a fictional project. (rules § Loopster worker rules — demo platform)"],
    "Commands": ["- Tests: `make test`; the cart only: `make -C services/cart test`; end-to-end: `npm run e2e`.",
                 "- knowledge: facts.md#k-commands-tests — the test commands"],
    "Safety and privacy": ["- Never print payment keys or webhook secrets."],
}
BRIEF_TOPICS = {
    "T1": ["services/cart/cart.py", "cart line items, totals and discount codes", "knowledge: map.md#k-cart"],
    "T2": ["services/pay/adapter.py", "payment intents, webhooks and refunds", "knowledge: map.md#k-pay"],
    "T3": ["web/checkout/address.ts", "the checkout pages", "knowledge: map.md#k-checkout"],
    "T4": ["Makefile", "the test and release commands", "knowledge: facts.md#k-commands-tests"],
}


def brief_fill(text, t):
    """The skeleton's empty sections filled with the demo's rules, commands and file maps."""
    out, sec, topic = [], None, None
    for line in text.split("\n"):
        if line.startswith("Built: "):
            line = "Built: " + stamp(t, "%Y-%m-%d %H:%M UTC") + line[len("Built: 2026-01-01 00:00 UTC"):]
        if line.endswith(": TODO") and line.startswith("- `rules`"):
            line = line[:-len("TODO")] + "a note for people; no worker rule in it"
        m = re.match(r"^## Topic (\S+) — ", line)
        if line.startswith("## "):
            topic = m.group(1) if m else None
        if line.startswith("### "):
            sec = line[4:]
            out.append(line)
            add = []
            if topic is None and sec in BRIEF_SHARED:
                add = BRIEF_SHARED[sec]
            elif topic in BRIEF_TOPICS:
                path, what, know = BRIEF_TOPICS[topic]
                add = {"Files": ["- `%s` — %s" % (path, what), "- " + know],
                       "Spec": ["- None: the steps say what to build."],
                       "Pitfalls": (["- `make test-cart` has no rule here: run `make -C services/cart test`."]
                                    if topic == "T1" else ["- None known yet."]),
                       "Skills": ["- None."]}.get(sec, [])
            if add:
                out += [""] + add
            continue
        out.append(line)
    return "\n".join(out)


def write_brief(lp, slug, t):
    """The program's brief (loopster/briefs/<slug>.md), built and stamped by the kit's own brief.py. The user's
    CLAUDE.md is never read: the tool sees an empty Claude folder."""
    tool = str(lp.dir / "engine" / "brief.py")
    rel = "loopster/briefs/%s.md" % slug
    (lp.dir / "briefs").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="loopster-demo-claude-") as empty:
        env = dict(os.environ, CLAUDE_CONFIG_DIR=empty)
        for verb in (["skeleton", "loopster/TASKS.md", "--out", rel, "--slug", slug], ["stamp", rel],
                     ["check", rel, "--steps", "loopster/TASKS.md"]):
            r = subprocess.run([sys.executable, "-B", tool] + verb + ["--repo", str(lp.repo)], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", env=env, cwd=str(lp.repo))
            if r.returncode != 0:
                sys.exit("make_demo: brief %s failed: %s" % (verb[0], (r.stdout + r.stderr).strip()[-400:]))
            if verb[0] == "skeleton":
                write(lp.repo / rel, brief_fill((lp.repo / rel).read_text(encoding="utf-8"), t))


def demo_stream(s, t0, rung, done=True):
    """A worker's stream-json output for step S (what the Work view and the Live screen read): reading, a test run,
    an edit; DONE adds the final result, else the last call is still running."""
    model = MODEL_IDS.get(rung.split("-")[0], "claude-sonnet-5-5")

    def at(k):
        return dt.datetime.fromtimestamp(t0 + k, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def call(k, mid, tid, name, inp):
        return {"type": "assistant", "timestamp": at(k), "message": {"id": mid, "content": [
            {"type": "tool_use", "id": tid, "name": name, "input": inp}], "usage": {"input_tokens": 40, "output_tokens": 60}}}

    def result(k, tid, text, err=False):
        return {"type": "user", "timestamp": at(k), "message": {"content": [
            {"type": "tool_result", "tool_use_id": tid, "content": text, "is_error": err}]}}

    sid = s["id"]
    lines = [
        {"type": "system", "subtype": "init", "model": model, "session_id": "demo-%s" % sid, "written_at": at(0)},
        {"type": "assistant", "timestamp": at(5), "message": {"id": "m1", "content": [
            {"type": "text", "text": "Step %s: %s. Reading the step and its notes first." % (sid, s["text"])}],
            "usage": {"input_tokens": 40, "output_tokens": 30}}},
        call(9, "m2", "t1", "Bash", {"command": "grep -n -m1 '^- \\[ \\]' loopster/TASKS.md",
                                      "description": "Find the step"}),
        result(10, "t1", "- [ ] **%s** %s" % (sid, s["text"])),
        call(30, "m3", "t2", "Read", {"file_path": "web/checkout/address.ts"}),
        result(31, "t2", "export function address(postcode: string) { return lookup(postcode); }"),
        call(80, "m4", "t3", "Edit", {"file_path": "web/checkout/address.ts", "old_string": "lookup(postcode)",
                                      "new_string": "lookup(postcode.trim())"}),
        result(81, "t3", "The file web/checkout/address.ts has been updated."),
        call(140, "m5", "t4", "Bash", {"command": "make test", "description": "Run the unit tests"}),
    ]
    if done:
        lines += [result(190, "t4", "ran 48 tests: ok"),
                  {"type": "assistant", "timestamp": at(200), "message": {"id": "m6", "content": [
                      {"type": "text", "text": "Done: %s. Tests pass." % s["text"]}],
                      "usage": {"input_tokens": 40, "output_tokens": 20}}},
                  {"type": "result", "subtype": "success", "is_error": False, "result": "STEP_DONE %s" % sid}]
    return "\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n"


def write_activity(lp, program, by_id, kept, running, started, now):
    """Activity records: the kept stream of finished attempts (KEPT: [(step id, attempt, rung, started)], through the
    kit's own activity.py) and the running step's live stream, named in .state/current as a runner temp file."""
    activity = engine_module(lp.kit, "activity")
    tmp = lp.dir / ".state" / "activity-demo"
    for sid, attempt, rung, t0 in kept:
        raw = tmp / ("claude-loop-iter.%s%d" % (sid, attempt))
        write(raw, demo_stream(by_id[sid], t0, rung))
        activity.keep(str(lp.dir), str(raw), program, sid, attempt, rung=rung, now=now)
        raw.unlink()
    raw = lp.dir / ".state" / ("claude-loop-iter.demo%s" % running["id"])
    write(raw, demo_stream(running, started, running["rung"], done=False))
    if tmp.is_dir():
        shutil.rmtree(tmp)
    return raw


DRAFT_ID = "d-0a1b2c3d4e5f"
DRAFT_TEXT = """<!-- program: gift-cards -->
# Loopster tasks — Gift cards

Program: Gift cards (demo data: a fictional project, nothing here is real).

## T1 — Gift card balance

Context: the gift card service in `services/gift/`; tests with `make test-gift`.

- [ ] **S001** {rung:sonnet-medium est:10m tok:1.2M} Gift card model with balance and expiry. Verify: `make test-gift`.
- [ ] **S002** {rung:sonnet-medium est:40m tok:1.4M after:S001} Pay with a gift card at checkout. Partial amounts, and refunds go back to the card. Verify: `make test-gift`.
- [ ] **S003** {rung:haiku-low est:5m tok:400k after:S001} Gift card e-mail template.
- [ ] **S004** {rung:opus-high est:14m tok:2.6M} Review T1: read the diff, fix defects. Verify: `make test-gift`.
- [ ] **S005** {rung:sonnet-medium est:6m tok:800k} Program record: summary, decisions, open items. Verify: `test -f docs/gift-cards.md`.
"""


def write_draft(lp, now):
    """`editor` state: a draft program in the program editor with one plan-check error (a step without a Verify
    clause) and one warning (a step estimated above 30 minutes)."""
    common = engine_module(lp.kit, "common")
    d = common.draft_check(dict(common.draft_parse(DRAFT_TEXT), base="new"))
    d.update(id=DRAFT_ID, rev=3, created=float(now - 1800), updated=float(now - 120))
    write(lp.dir / ".state" / "drafts" / (DRAFT_ID + ".json"), json.dumps(d, indent=1, ensure_ascii=False) + "\n")
    return d


HUB_HOSTS = [  # (host, [(project, program, topics, steps done, waiting)])
    ("alpha.example.org", [("north-store", "search", API_TOPICS, 3, False),
                           ("north-admin", "reports", ARCHIVED_SHOP, 2, False)]),
    ("beta.example.org", [("south-pos", "receipts", API_QUEUED, 1, True)]),
]
FAKE_SSH = '''#!/usr/bin/env python3
"""Loopster demo stand-in for ssh: answers the hub's `--dump` request from the demo host folders (no network)."""
import json, os, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
target, command = args[args.index("--") + 1], args[args.index("--") + 2]
with open(os.path.join(here, "hosts.json"), encoding="utf-8") as f:
    conf = json.load(f)
roots = conf["hosts"].get(target.split("@")[-1])
if roots is None or "--dump" not in command:
    sys.exit(255)
scope = command.split("--dump", 1)[1].split()
cmd = [sys.executable, "-B", conf["server"], "--dump"] + scope
for r in roots:
    cmd += ["--root", r]
sys.exit(subprocess.call(cmd))
'''


def build_host_project(root, kit, now, version, program, topics, done, waiting):
    lp = Loop(root, kit)
    lp.install(version)
    steps = step_list(topics)
    for s in steps:
        if s["rung"] is None:
            s.update(rung="sonnet-medium", est=10, tok="1.0M")
    t = run_history(lp, program, steps, done, now - 3 * 3600, {})
    title = program.capitalize()
    write(lp.dir / "TASKS.md", tasks_text(program, title, [(n, c, [(r or "sonnet-medium", e or 10, k or "1.0M", x)
                                                                    for r, e, k, x in st]) for n, c, st in topics],
                                          {s["id"]: "x" for s in steps[:done]}))
    if waiting:  # the next step met the usage limit: the runner waits for the limit window to reset
        nxt = steps[done]
        lp.log(t, "--- iteration %d [%s]: step %s (%d unchecked) on %s, attempt 1 ---"
               % (done + 1, program, nxt["id"], len(steps) - done, nxt["rung"]))
        lp.metrics.append(record(program, nxt, nxt["rung"], 1, t, 40, "limit", 60000))
        lp.log(t + 40, "usage limit reached; waiting until %s (resets at the limit window)"
               % stamp(now + 1800, "%H:%M UTC"))
    lp.flush()
    return lp


def build_hub(out, kit, now, version):
    """`hub` state: two fake hosts, each a folder of demo projects, a hosts.conf naming them and a stand-in ssh
    (hub/fake-ssh.py) that answers the hub's dump request from those folders."""
    hub = out / "hub"
    if hub.exists():
        shutil.rmtree(hub)
    conf, hosts = ["# Loopster demo hosts (fictional; answered by fake-ssh.py, no network)"], {}
    for host, projects in HUB_HOSTS:
        roots = []
        for name, program, topics, done, waiting in projects:
            lp = build_host_project(hub / host / name, kit, now, version, program, topics, done, waiting)
            roots.append(str(lp.repo))
        hosts[host] = roots
        conf += ["", "[%s]" % host, "ssh = demo@%s" % host]
    write(hub / "hosts.conf", "\n".join(conf) + "\n")
    os.chmod(hub / "hosts.conf", 0o600)   # the hub refuses a hosts.conf other users may write
    write(hub / "hosts.json", json.dumps({"server": str(kit / "web" / "server.py"), "hosts": hosts}, indent=1) + "\n")
    write(hub / "fake-ssh.py", FAKE_SSH)
    os.chmod(hub / "fake-ssh.py", 0o755)
    return hub


def build_shop(out, kit, now, version):
    lp = Loop(out / "acme-shop", kit)
    lp.install(version)
    lp.actor = SHOP_QUEUER
    lp.accounts = {SHOP_SECOND_ACCOUNT: "work"}
    steps = step_list(SHOP_TOPICS)
    by_id = {s["id"]: s for s in steps}
    # The archived program, three days ago, queued through a web token
    arch_steps = step_list(ARCHIVED_SHOP)
    alp = Loop(out / "acme-shop", kit)
    alp.actor = ARCHIVE_QUEUER
    t_end = run_history(alp, "catalogue", arch_steps, len(arch_steps), now - 3 * 86400,
                        {"S002": {"attempts": [("sonnet-medium", "done", None)]}},
                        adopt=["no brief step for catalogue (%d open steps < 10)" % len(arch_steps)])
    adir = lp.dir / "archive" / ("%s-catalogue" % stamp(now - 3 * 86400, "%Y%m%d-%H%M"))
    write(adir / "TASKS.md", tasks_text("catalogue", "Catalogue", ARCHIVED_SHOP, {s["id"]: "x" for s in arch_steps},
                                        header=["Queued-by: %s" % ARCHIVE_QUEUER]))
    write(adir / "PROGRESS.md", "".join(alp.progress))
    write(adir / "metrics.jsonl", "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in alp.metrics))
    lp.log_lines += alp.log_lines
    lp.log(t_end, "program catalogue complete: archived to loopster/archive/%s" % adir.name)
    lp.log(t_end, "=== Loopster end ===")
    # The active program: S001–S012 settled
    specials = {
        SHOP_RETRY: {"attempts": [("sonnet-medium", "handoff", "pass"), ("sonnet-medium", "done", "pass")]},
        SHOP_ESCALATED: {"attempts": [("opus-medium", "no_progress", "pass"), ("opus-high", "done", "pass")]},
        SHOP_VERIFY_FAIL: {"attempts": [("sonnet-medium", "verify_failed", "fail"), ("sonnet-medium", "done", "pass")]},
        SHOP_DEFERRED: {"attempts": [("haiku-low", "no_progress", None), ("sonnet-medium", "no_progress", None),
                                     ("sonnet-high", "no_progress", None)], "deferred": True},
        SHOP_UNDO: {"undo": True},
        SHOP_WAIT: {"limit": True},
        SHOP_FALLBACK: {"attempts": [(FALLBACK_RUNG, "done", "pass")], "fallback": True},
    }
    for s in steps:
        specials.setdefault(s["id"], {}).setdefault("attempts", [(s["rung"], "done", "pass")])
    start = now - 6 * 3600
    t = run_history(lp, "checkout-v2", steps, SHOP_DONE, start, specials)
    deferred_at = stamp(t - 300, "%Y-%m-%d %H:%M UTC")
    # The stage gate S013 is reached: it opens (strategy continue: the runner goes on, S017 waits for the answers)
    t += 5
    gate_t = t
    lp.log(t, "gate open: %s — 1 question (continue); affects S017" % SHOP_GATE)
    # S014: a step-scope fault the worker reported; after the block clock the step is parked and set aside
    t += 5
    s14 = by_id[SHOP_PARKED]
    lp.log(t, "--- iteration 17 [checkout-v2]: step %s (19 unchecked) on %s, attempt 1 ---" % (s14["id"], s14["rung"]))
    lp.metrics.append(record("checkout-v2", s14, s14["rung"], 1, t, 420, "env_fault", 700000, account="work",
                             actor=lp.actor))
    t += 420
    lp.progress.append(env_fault_entry(s14["id"], t, "the postcode lookup stub on port 7070 does not answer "
                                       "(connection refused)", "curl -sf http://127.0.0.1:7070/health", "transient"))
    lp.log(t, "environment fault in %s (step scope); waiting 1 min before a retry" % s14["id"])
    t += 600
    lp.log(t, "blocked: %s — worker: the postcode lookup stub on port 7070 does not answer; waited 10 min "
              "(LOOPSTER_BLOCK_AFTER=10m); parked 2 files on loopster/parked/%s" % (s14["id"], s14["id"]))
    # S015: the worker said `Kind: owner`: blocked at once, an owner action
    t += 5
    s15 = by_id[SHOP_OWNER]
    lp.log(t, "skip ahead: %s (%s blocked; held up: none)" % (s15["id"], s14["id"]))
    lp.log(t, "--- iteration 18 [checkout-v2]: step %s (19 unchecked) on %s, attempt 1 ---" % (s15["id"], s15["rung"]))
    lp.metrics.append(record("checkout-v2", s15, s15["rung"], 1, t, 300, "env_fault", 600000, account="work",
                             actor=lp.actor))
    t += 300
    owner_what = "put the carrier rates file `data/rates.csv` in place"
    lp.progress.append(env_fault_entry(s15["id"], t, "`data/rates.csv` is missing; the carrier sends it to the owner",
                                       "test -f data/rates.csv", "owner — " + owner_what))
    lp.log(t, "blocked: %s — owner action: %s; set aside at once (Kind: owner); nothing to park" % (s15["id"], owner_what))
    marks = {s["id"]: "x" for s in steps[:SHOP_DONE]}
    marks[SHOP_DEFERRED] = marks[SHOP_DEPENDENT] = "~"
    tasks = tasks_text("checkout-v2", "Checkout v2", SHOP_TOPICS, marks,
                       header=["Queued-by: %s" % SHOP_QUEUER, "Gate strategy: continue", "Brief: `%s`" % SHOP_BRIEF],
                       extra=SHOP_EXTRA,
                       when=deferred_at)
    write(lp.dir / "TASKS.md", tasks)
    # Knowledge files (written before the program started), a learned pitfall and the program's brief
    write_knowledge(lp, "acme-shop", SHOP_SOURCES, start - 600)
    write_pitfall(lp, t)
    write_brief(lp, "checkout-v2", start - 300)
    day = stamp(t, "%Y-%m-%d")
    queue = lp.dir / "OWNER_QUEUE.md"
    write(queue, "# Owner queue\n\n- %s · %s stuck: the payment sandbox has no 3-D Secure test card · checkout-v2 %s · "
          "owner: add a test card to `config/pay.toml` · meanwhile: later steps run; %s is deferred with it\n"
          % (stamp(t - 300, "%Y-%m-%d"), SHOP_DEFERRED, SHOP_DEFERRED, SHOP_DEPENDENT))
    st = lp.dir / ".state"
    gates = engine_module(kit, "gates")
    gates.reach(tasks, SHOP_GATE, "continue", 12 * 3600, str(st), now=gate_t, queue=str(queue))
    blocked = engine_module(kit, "blocked")
    bstate = blocked.empty("checkout-v2")
    blocked.mark(bstate, s14["id"], "worker", "step:postcode-stub", "the postcode lookup stub on port 7070 does not "
                 "answer", probe="curl -sf http://127.0.0.1:7070/health", now=t - 305,
                 parked={"ref": "loopster/parked/%s" % s14["id"], "sha": "5a1e7c0d3e9f", "base": "c0ffee1d2a3b",
                         "files": ["web/checkout/address.ts", "web/checkout/address.test.ts"]})
    blocked.mark(bstate, s15["id"], "owner_action", "owner:rates-file", "owner:" + owner_what,
                 probe="test -f data/rates.csv", now=t)
    held = blocked.refresh_held(bstate, tasks)
    blocked.save(str(st / "blocked.json"), bstate)
    for sid, what in ((s14["id"], "fix worker: the postcode lookup stub on port 7070 does not answer, then retry now "
                                  "or mark resolved (or defer it)"),
                      (s15["id"], "%s (Loopster runs it again by itself once `test -f data/rates.csv` passes; or "
                                  "retry now, mark resolved or defer it)" % owner_what)):
        kind = "owner action" if sid == s15["id"] else "blocked"
        line = "- %s · %s · checkout-v2 %s %s · owner: %s · meanwhile: steps that do not depend on it run; held up: %s" % (
            day, by_id[sid]["text"], sid, kind, what, ", ".join(held.get(sid) or []) or "none")
        if sid == s14["id"]:
            line += "; its work is on branch loopster/parked/%s" % sid
        append(queue, line + "\n")
    # S016 runs, skipping ahead past the blocked steps; it has run longer than its estimate
    cur = by_id[SHOP_RUNNING]
    started = max(t + 5, now - int(cur["est"] * 60 * 1.8))
    lp.log(started, "skip ahead: %s (%s, %s blocked; held up: %s)" % (cur["id"], s14["id"], s15["id"],
                                                                       ", ".join(sorted(set(sum(held.values(), [])))) or "none"))
    lp.log(started, "--- iteration 19 [checkout-v2]: step %s (19 unchecked) on %s, attempt 1 ---" % (cur["id"], cur["rung"]))
    # Activity records: the kept streams of S008 and both attempts of S009, and S016's live stream (Work view,
    # Live screen: LOOPSTER_LIVE_VIEW=on in the demo's models.conf)
    kept = [(r["step"], r["attempt"], r["rung"], r["started"]) for r in lp.metrics
            if r.get("program") == "checkout-v2" and r.get("step") in ("S008", SHOP_VERIFY_FAIL) and "attempt" in r]
    raw = write_activity(lp, "checkout-v2", by_id, kept, cur, started, now)
    write(st / "current", "program=checkout-v2\nstep=%s\nrung=%s\nbase_rung=%s\nattempt=1\nresumed=0\nstarted=%d\n"
          "est_secs=%d\nest_tokens=%d\nest_source=tag\nboot_id=demo\nplanned_rung=%s\ntrial_arm=off\nout=%s\n"
          % (cur["id"], cur["rung"], cur["rung"], started, cur["est"] * 60, tok_number(cur["tok"]), cur["rung"], raw))
    lp.flush()
    return lp


def build_api(out, kit, now, version):
    lp = Loop(out / "acme-api", kit)
    lp.install(version)
    steps = step_list(API_TOPICS)
    # Adoption: the project had no knowledge files, so the generated program knowledge-files ran first
    klp = Loop(out / "acme-api", kit)
    klp.actor = ADOPT_ACTOR
    ksteps = step_list(KNOWLEDGE_TOPICS)
    k_end = run_history(klp, "knowledge-files", ksteps, len(ksteps), now - 2 * 86400 - 3 * 3600, {},
                        adopt=["knowledge files first (missing: map.md, facts.md, contracts.md)"])
    kdir = lp.dir / "archive" / ("%s-knowledge-files" % stamp(now - 2 * 86400 - 3 * 3600, "%Y%m%d-%H%M"))
    write(kdir / "TASKS.md", tasks_text("knowledge-files", "Knowledge files", KNOWLEDGE_TOPICS,
                                        {s["id"]: "x" for s in ksteps}, header=["Queued-by: %s" % ADOPT_ACTOR]))
    write(kdir / "PROGRESS.md", "".join(klp.progress))
    write(kdir / "metrics.jsonl", "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in klp.metrics))
    lp.log_lines += klp.log_lines
    lp.log(k_end, "program knowledge-files complete: archived to loopster/archive/%s" % kdir.name)
    write_knowledge(lp, "acme-api", API_SOURCES, k_end)
    alp = Loop(out / "acme-api", kit)
    t_end = run_history(alp, "rate-limits", steps, len(steps), now - 2 * 86400,
                        {"S002": {"attempts": [("sonnet-medium", "handoff", "pass"), ("sonnet-high", "done", "pass")]}},
                        adopt=["no brief step for rate-limits (%d open steps < 10)" % len(steps)])
    adir = lp.dir / "archive" / ("%s-rate-limits" % stamp(now - 2 * 86400, "%Y%m%d-%H%M"))
    write(adir / "TASKS.md", tasks_text("rate-limits", "Rate limits", API_TOPICS, {s["id"]: "x" for s in steps}))
    write(adir / "PROGRESS.md", "".join(alp.progress))
    write(adir / "metrics.jsonl", "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in alp.metrics))
    lp.log_lines += alp.log_lines
    lp.log(t_end, "program rate-limits complete: archived to loopster/archive/%s" % adir.name)
    lp.log(t_end, "no program in loopster/TASKS.md and nothing queued; runner stops.")
    lp.log(t_end, "=== Loopster end ===")
    write(lp.dir / "TASKS.md", "# Loopster tasks\n\nNo active program. The next one waits in loopster/queue/.\n")
    write(lp.dir / "queue" / ("%s-pagination.md" % stamp(now - 3600, "%Y%m%d%H%M%S")),
          tasks_text("pagination", "Pagination", API_QUEUED, {}))
    lp.flush()
    return lp


def plan_check(kit, qfile):
    lint = kit / "engine" / "plan_lint.py"
    if not lint.is_file():
        return ""
    r = subprocess.run([sys.executable, "-B", str(lint), "check", str(qfile), "--allow-untagged"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return (r.stdout + r.stderr).strip()


VERSION_RE = re.compile(r"^[0-9]+(?:\.[0-9]+){1,3}(?:-[A-Za-z0-9.]+)?\Z")


def kit_version(kit):
    vf = kit / "VERSION" if (kit / "VERSION").is_file() else kit.parent / "VERSION"
    return vf.read_text(encoding="utf-8").strip() if vf.is_file() else "4.0.0"


def check_version(version):
    if version is not None and not VERSION_RE.match(version):
        sys.exit("make_demo: --version %r is not a version such as 4.10.0" % version)
    return version


def build(out, state="mid", now=None, version=None):
    if state not in STATES:
        sys.exit("make_demo: state %r is not in this version (states: %s)" % (state, ", ".join(STATES)))
    kit = kit_dir()
    version = check_version(version) or kit_version(kit)
    now = parse_now(now if now is not None else os.environ.get("LOOPSTER_DEMO_NOW", ""))
    out = Path(out)
    for name in ("acme-shop", "acme-api", "hub"):
        if (out / name).exists():
            shutil.rmtree(out / name)
    out.mkdir(parents=True, exist_ok=True)
    shop = build_shop(out, kit, now, version)
    api = build_api(out, kit, now, version)
    if state == "editor":
        write_draft(shop, now)
    if state == "hub":
        build_hub(out, kit, now, version)
    q = next((api.dir / "queue").glob("*.md"))
    write(out / "README.txt", "Loopster demo (fictional platforms acme-shop and acme-api; no real data).\n\n"
          "Plan check of the queued acme-api program:\n%s\n" % (plan_check(kit, q) or "(plan checker not found)"))
    return shop, api


# --------------------------------------------------------------------------------------- stand-in runner

def stand_in_runner(loop_dir, interval=5.0, max_steps=None):
    """Hold the loop's lock and finish the first unchecked step every INTERVAL seconds, as a runner would write
    it (loopster.log, .state/current, metrics.jsonl, PROGRESS.md, the tick). Never calls Claude."""
    loop_dir = Path(loop_dir)
    sys.path.insert(0, str(loop_dir))
    import os_compat  # the copy install() placed in the demo loop
    stop = {"now": False}

    def on_signal(*_):
        stop["now"] = True
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, on_signal)
        except (ValueError, OSError):
            pass
    fd = os.open(loop_dir / ".lock", os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    if not os_compat.try_lock_fd(fd):
        os.close(fd)
        print("make_demo run: another runner holds %s" % (loop_dir / ".lock"), file=sys.stderr)
        return 1
    pid_file = loop_dir / ".state" / "runner.pid"
    if os_compat.IS_WINDOWS:  # loopster web on Windows reads runner.pid (as runner.ps1 writes it), not the lock
        write(pid_file, "pid=%d\n" % os.getpid())
    log = loop_dir / "loopster.log"
    tasks = loop_dir / "TASKS.md"
    n = 0
    try:
        while not stop["now"] and (max_steps is None or n < max_steps):
            lines = tasks.read_text(encoding="utf-8").splitlines(keepends=True)
            try:
                with open(loop_dir / ".state" / "blocked.json", encoding="utf-8") as f:
                    held = {e.get("step") for e in json.load(f).get("blocked", [])}
            except (OSError, ValueError):
                held = set()
            held |= {l.split("**")[1] for l in lines if l.startswith("- [ ] **") and "{gate}" in l}  # open gates

            def waits(line):  # a blocked step, an open gate, or a step whose after: names one
                after = line.split("after:", 1)[1].split("}")[0].split()[0].split(",") if "after:" in line else []
                return line.split("**")[1] in held or bool(held.intersection(after))
            idx = next((i for i, l in enumerate(lines) if l.startswith("- [ ] **") and not waits(l)), None)
            if idx is None:
                append(log, "[%s] all steps done; runner stops.\n[%s] === Loopster end ===\n" % ((stamp(time.time()),) * 2))
                break
            program = lines[0].split("program:")[1].split("-->")[0].strip() if "program:" in lines[0] else "demo"
            sid = lines[idx].split("**")[1]
            words = lines[idx].split("{", 1)[1].split("}")[0].split() if " {" in lines[idx] else []
            tag = dict(w.split(":", 1) for w in words if ":" in w)
            rung = tag.get("rung") or TIER_RUNG.get(tag.get("tier"), "sonnet-medium")
            s = {"id": sid, "rung": rung, "tier": tag.get("tier"), "est": int(tag.get("est", "10m").rstrip("m")),
                 "tok": tag.get("tok", "1.0M"), "text": lines[idx].split("** ", 1)[-1].strip()}
            started = int(time.time())
            write(loop_dir / ".state" / "current",
                  "program=%s\nstep=%s\nrung=%s\nbase_rung=%s\nattempt=1\nresumed=0\nstarted=%d\nest_secs=%d\n"
                  "est_tokens=%d\nest_source=tag\nboot_id=demo\nplanned_rung=%s\ntrial_arm=off\n"
                  % (program, sid, s["rung"], s["rung"], started, s["est"] * 60, tok_number(s["tok"]), s["rung"]))
            left = sum(1 for l in lines if l.startswith("- [ ] **"))
            append(log, "[%s] --- iteration [%s]: step %s (%d unchecked) on %s, attempt 1 (demo stand-in) ---\n"
                   % (stamp(started), program, sid, left, s["rung"]))
            end = time.monotonic() + interval
            while not stop["now"] and time.monotonic() < end:
                time.sleep(min(0.2, max(0.0, end - time.monotonic())))
            if stop["now"]:
                break
            secs = max(1, int(time.time()) - started)
            lines[idx] = lines[idx].replace("- [ ]", "- [x]", 1)
            with open(tasks, "w", encoding="utf-8", newline="\n") as f:
                f.writelines(lines)
            tok = int(tok_number(s["tok"]) * 0.9)
            append(loop_dir / "metrics.jsonl", json.dumps(record(program, s, s["rung"], 1, started, secs, "done", tok,
                                                                 verify="pass"), separators=(",", ":")) + "\n")
            append(loop_dir / "PROGRESS.md", progress_entry(sid, "DONE", time.time(), s["text"] + " (demo stand-in)."))
            done = sum(1 for l in lines if l.startswith("- [x] **"))
            total = sum(1 for l in lines if l.startswith("- [") and "] **" in l)
            append(log, "[%s] verify passed: %s — 2 checks, 0s\n[%s] step done: %s [%s] — %d/%d steps (%d%%), %ds\n"
                   % (stamp(time.time()), sid, stamp(time.time()), sid, program, done, total, 100 * done // total, secs))
            n += 1
        if stop["now"]:
            append(log, "[%s] stop requested by signal: stopping (demo stand-in).\n[%s] === Loopster end ===\n"
                   % (stamp(time.time()), stamp(time.time())))
    finally:
        try:
            (loop_dir / ".state" / "current").unlink()
        except OSError:
            pass
        if os_compat.IS_WINDOWS:
            try:
                pid_file.unlink()
            except OSError:
                pass
        os_compat.unlock_fd(fd)
        os.close(fd)
    return 0


def demo_kit(out, version):
    """A copy of the kit in OUT/.kit with VERSION = VERSION (no tests, no Windows files): the server and the kit home
    of the demo, so every screen shows the demo's version and the kit's own VERSION stays as it is."""
    kit = kit_dir()
    dst = Path(out) / ".kit"
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(kit, dst, ignore=shutil.ignore_patterns("__pycache__", "tests", "win", "*.pyc"))
    write(dst / "VERSION", version + "\n")
    return dst


def serve(out, port, interval, version=None, state="mid"):
    shop, api = build(out, state, version=version)
    kit = demo_kit(out, (shop.dir / "KIT_VERSION").read_text(encoding="utf-8").strip())
    web = kit / "web" / "server.py"
    empty = Path(out) / ".claude-empty"   # the server never reads this user's CLAUDE.md (brief sources)
    empty.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, LOOPSTER_WEB_STATE=str(Path(out) / ".web-state"), LOOPSTER_HOME=str(kit),
               CLAUDE_CONFIG_DIR=str(empty))
    hub_args = []
    if state == "hub":  # the fake hosts answer through hub/fake-ssh.py, served by the demo kit's server.py
        hub = Path(out) / "hub"
        conf = json.loads((hub / "hosts.json").read_text(encoding="utf-8"))
        conf["server"] = str(web)
        write(hub / "hosts.json", json.dumps(conf, indent=1) + "\n")
        env["LOOPSTER_HUB_SSH"] = str(hub / "fake-ssh.py")
        hub_args = ["--hub", str(hub / "hosts.conf")]
    runner = subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "run", "--loop", str(shop.dir),
                               "--interval", str(interval)])
    print("Loopster demo in %s: acme-shop runs a stand-in runner (no Claude); open http://127.0.0.1:%d/ "
          "(read-only). Ctrl+C ends the demo." % (out, port), flush=True)
    try:
        return subprocess.call([sys.executable, "-B", str(web), "--read-only", "--port", str(port),
                                "--root", str(shop.repo), "--root", str(api.repo)] + hub_args, env=env)
    except KeyboardInterrupt:
        return 0
    finally:
        runner.terminate()
        try:
            runner.wait(10)
        except subprocess.TimeoutExpired:
            runner.kill()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv.pop(0) if argv and argv[0] in ("build", "run", "serve") else "build"
    ap = argparse.ArgumentParser(prog="make_demo.py " + cmd, description=__doc__.split("\n\n")[0])
    if cmd == "run":
        ap.add_argument("--loop", required=True, help="the demo platform's Loopster folder")
        ap.add_argument("--interval", type=float, default=5.0, help="seconds per step (default 5)")
        ap.add_argument("--steps", type=int, help="stop after this many steps")
        a = ap.parse_args(argv)
        return stand_in_runner(a.loop, a.interval, a.steps)
    ap.add_argument("--out", help="folder for the demo platforms (default: a new temporary folder)")
    if cmd == "serve":
        ap.add_argument("--port", type=int, default=8799)
        ap.add_argument("--interval", type=float, default=5.0)
        ap.add_argument("--version", help="kit version the demo shows (default: the kit's VERSION)")
        ap.add_argument("--state", default="mid", help="demo state: %s" % ", ".join(STATES))
        a = ap.parse_args(argv)
        return serve(a.out or tempfile.mkdtemp(prefix="loopster-demo-"), a.port, a.interval, check_version(a.version),
                     a.state)
    ap.add_argument("--state", default="mid", help="demo state: %s" % ", ".join(STATES))
    ap.add_argument("--now", help="the demo's clock: epoch seconds or ISO 8601 UTC (default $LOOPSTER_DEMO_NOW, else now)")
    ap.add_argument("--version", help="kit version the demo shows (default: the kit's VERSION)")
    a = ap.parse_args(argv)
    out = a.out or tempfile.mkdtemp(prefix="loopster-demo-")
    shop, api = build(out, a.state, a.now, a.version)
    print("demo platforms built in %s:\n  %s (running program checkout-v2; stand-in runner: python3 %s run --loop %s)\n"
          "  %s (idle, one queued program)\nstatus: python3 %s --loop %s" % (
              out, shop.repo, Path(__file__).resolve(), shop.dir, api.repo, shop.dir / "status.py", shop.dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
