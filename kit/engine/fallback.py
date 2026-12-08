#!/usr/bin/env python3
"""Limit fallback guards (FEATURES § 6.5): may the next step run on LOOPSTER_LIMIT_FALLBACK while Claude waits?

  fallback.py eligible --loop-dir <loop> --step <id> --fallback <rung> --planned <rung> --ladder "<rungs>"
                       [--max-rung sonnet-high] [--pin-re <ERE>] [--sandbox off] [--repo <dir>] [--json]
      -> {"eligible": bool, "guard": 0-5, "reason": "…", "agent": "<fallback agent>"}; exit 0 eligible, 1 not,
         2 usage error. Guards: 1 cheap (planned at or below the max rung in ladder order), 2 not pinned (tag
         word `pin`, a diagnose step <id>dx, the pin regex on the step text), 3 checkable (its Verify: clause
         holds at least one command check), 4 one try (loopster/.state/fallback-skip/<id> absent), 5 agent ready
         (not Claude, `check()` passes, loopster/.state/agents/<name>.limit not in force, the sandbox mode can run
         it: only `off` in 4.1, every other mode fails closed).
  fallback.py checkable --loop-dir <loop> --step <id> [--repo <dir>] [--json]
      -> {"checkable": bool, "reason": "…"}; exit 0 when the step's Verify: clause holds a command check (guard 3
         alone), 1 not, 2 usage error. The usage-limit chain of § 21.4 runs a step on another vendor only then.
  fallback.py price --info <file> --rung <rung> [--prices "<agent>:<model>=<in>/<out>[/<cached>] …"]
      -> appends cost_usd, cost_source=priced and price_date to an info file whose cost_source is `priced` or
         `none` when engine/prices.py knows the price (LOOPSTER_AGENT_PRICES > prices.conf > built-in; else no change).

Both runners call it; the module is not called while LOOPSTER_LIMIT_FALLBACK is empty (§ 11.2 rule 5).
"""
import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
import agents  # noqa: E402
import attempts  # noqa: E402
import prices  # noqa: E402
from prices import parse_prices  # noqa: E402,F401  (moved to prices.py; kept importable here)

SANDBOX_OK = ("off",)


def _pinned(step, pin_re):
    if step.id.endswith("dx"):
        return "a diagnose step"
    m = re.search(r"\{[^}]*rung:[^}]*\}", step.line)
    tag = m.group(0) if m else ""
    if re.search(r"[{\s]pin(\s|}|$)", tag):
        return "pinned by its tag"
    if not pin_re:
        return ""
    text = step.line.split(f"**{step.id}**", 1)[-1]
    if tag:
        text = text.replace(tag, "", 1)
    text = text.split(" Verify:", 1)[0]
    try:
        if re.search(pin_re, text, re.I):
            return "matches LOOPSTER_RUNG_TRIAL_PIN_RE"
    except re.error:
        return "LOOPSTER_RUNG_TRIAL_PIN_RE is not a valid regex"
    return ""


def _has_command_check(step, repo, loop_dir):
    import verify
    clause = verify.clause_of(step)
    if not clause:
        return False
    short = {}
    conf = os.path.join(loop_dir, "verify.conf")
    if os.path.isfile(conf):
        with open(conf, encoding="utf-8") as f:
            short = verify.parse_conf(f.read())
    return any(c.get("kind") == "command" for c in verify.extract(clause, repo, short))


def checkable(loop_dir, step_id, repo=None):
    """Guard 3 alone (§ 21.4 usage-limit chain): (True, "") when STEP_ID's Verify: clause holds a command check."""
    repo = repo or os.path.dirname(os.path.abspath(loop_dir))
    try:
        with open(os.path.join(loop_dir, "TASKS.md"), encoding="utf-8") as f:
            step = common.find_step(common.parse_tasks(f.read()), step_id)
    except OSError as e:
        return False, f"TASKS.md: {e}"
    if step is None:
        return False, f"step {step_id} not found"
    if not _has_command_check(step, repo, loop_dir):
        return False, "its Verify: clause has no command check"
    return True, ""


def _limit_until(loop_dir, name):
    try:
        with open(os.path.join(loop_dir, ".state", "agents", f"{name}.limit"), encoding="utf-8") as f:
            return int(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return 0


def eligible(loop_dir, step_id, fallback, planned, ladder, max_rung="sonnet-high", pin_re="", sandbox="off",
             repo=None, conf=None, now=None, check=None):
    """The guard verdict as a dict (see the module text). CHECK(adapter) replaces adapter.check() in tests."""
    repo = repo or os.path.dirname(os.path.abspath(loop_dir))
    now = time.time() if now is None else now
    out = {"eligible": False, "guard": 0, "reason": "", "agent": ""}
    conf = agents.load_conf() if conf is None else conf
    try:
        agent = agents.parse_rung(fallback, conf)[0]
    except agents.AgentError as e:
        return dict(out, guard=5, reason=f"LOOPSTER_LIMIT_FALLBACK: {e}")
    out["agent"] = agent
    try:
        with open(os.path.join(loop_dir, "TASKS.md"), encoding="utf-8") as f:
            step = common.find_step(common.parse_tasks(f.read()), step_id)
    except OSError as e:
        return dict(out, guard=0, reason=f"TASKS.md: {e}")
    if step is None:
        return dict(out, reason=f"step {step_id} not found")
    order = ladder.split()
    if planned not in order or max_rung not in order or order.index(planned) > order.index(max_rung):
        return dict(out, guard=1, reason=f"planned rung {planned} is above LOOPSTER_LIMIT_FALLBACK_MAX_RUNG {max_rung}")
    why = _pinned(step, pin_re)
    if why:
        return dict(out, guard=2, reason=why)
    if not _has_command_check(step, repo, loop_dir):
        return dict(out, guard=3, reason="its Verify: clause has no command check")
    if os.path.exists(os.path.join(loop_dir, ".state", "fallback-skip", step_id)):
        return dict(out, guard=4, reason="a fallback attempt already failed (fallback-skip)")
    if agent == "claude":
        return dict(out, guard=5, reason="the fallback rung is a Claude rung")
    if sandbox not in SANDBOX_OK:
        return dict(out, guard=5, reason=f"LOOPSTER_SANDBOX={sandbox} cannot run {agent} yet (fail closed)")
    until = _limit_until(loop_dir, agent)
    if until > now:
        return dict(out, guard=5, reason=f"{agent} is in its own limit wait until {until}")
    try:
        adapter = agents.get(agent, conf)
    except agents.AgentError as e:
        return dict(out, guard=5, reason=str(e))
    r = (check or (lambda a: a.check()))(adapter)
    if not r.get("installed") or r.get("reason"):
        return dict(out, guard=5, reason=r.get("reason") or f"{agent} not installed")
    return dict(out, eligible=True)


def price(info_path, rung, agent_prices, conf=None, tbl=None):
    """Record the cost of an attempt of another agent (FEATURES § 20.2): an info file whose cost_source is `priced`
    or `none` gets cost_usd, price_date and cost_source=priced appended when engine/prices.py knows a price for the
    attempt's provider and model (LOOPSTER_AGENT_PRICES AGENT_PRICES > prices.conf > built-in); returns the cost or None."""
    with open(info_path, encoding="utf-8") as f:
        kv = dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line)
    if kv.get("cost_source") not in ("priced", "none"):
        return None
    prices_text = agent_prices or ""
    prices.parse_prices(prices_text)  # a bad LOOPSTER_AGENT_PRICES is a usage error, as before
    if conf is None:
        try:
            conf = agents.load_conf()
        except Exception:  # noqa: BLE001  (a broken agents.conf: built-in agents still price)
            conf = {}
    agent, model, _ = agents.parse_rung(rung, conf)
    try:
        u = json.loads(kv.get("usage_json") or "{}")
    except ValueError:
        u = {}
    tok = u.get("totals") or {}
    provider = attempts.provider_of(agent, conf)
    if provider == "local":
        return None
    if tbl is None:
        tbl = prices.table(agent_prices=prices_text, agent_conf=conf)
    day = time.strftime("%Y-%m-%d")
    e = None
    for m in dict.fromkeys(x for x in (attempts.model_id_of(u.get("per_model")), model) if x):
        e = prices.lookup(provider, m, day, tbl, agent)
        if e:
            break
    if not e:
        return None
    cost = prices.price_tokens(tok, e)
    with open(info_path, "a", encoding="utf-8", newline="\n") as f:
        f.write("cost_usd=%.6f\ncost_source=priced\n" % cost)
        if e.get("date"):
            f.write("price_date=%s\n" % e["date"])
    return cost


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fallback.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    el = sub.add_parser("eligible")
    el.add_argument("--loop-dir", required=True)
    el.add_argument("--step", required=True)
    el.add_argument("--fallback", required=True)
    el.add_argument("--planned", required=True)
    el.add_argument("--ladder", required=True)
    el.add_argument("--max-rung", default="sonnet-high")
    el.add_argument("--pin-re", default="")
    el.add_argument("--sandbox", default="off")
    el.add_argument("--repo", default=None)
    el.add_argument("--json", action="store_true")
    ck = sub.add_parser("checkable")
    ck.add_argument("--loop-dir", required=True)
    ck.add_argument("--step", required=True)
    ck.add_argument("--repo", default=None)
    ck.add_argument("--json", action="store_true")
    pr = sub.add_parser("price")
    pr.add_argument("--info", required=True)
    pr.add_argument("--rung", required=True)
    pr.add_argument("--prices", default="")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return common.USAGE if e.code else common.OK
    if a.cmd == "eligible":
        r = eligible(a.loop_dir, a.step, a.fallback, a.planned, a.ladder, a.max_rung, a.pin_re, a.sandbox, a.repo)
        common.emit(r, a.json, "eligible" if r["eligible"] else f"guard {r['guard']}: {r['reason']}")
        return common.OK if r["eligible"] else common.FAILED
    if a.cmd == "checkable":
        ok, why = checkable(a.loop_dir, a.step, a.repo)
        common.emit({"checkable": ok, "reason": why}, a.json, "checkable" if ok else f"guard 3: {why}")
        return common.OK if ok else common.FAILED
    try:
        c = price(a.info, a.rung, a.prices)
    except (OSError, ValueError, agents.AgentError) as e:
        common.emit({"ok": False, "reason": str(e)}, True)
        return common.USAGE
    common.emit({"ok": True, "cost_usd": c}, True)
    return common.OK


if __name__ == "__main__":
    sys.exit(main())
