#!/usr/bin/env python3
"""Prices and the one cost definition (FEATURES § 20.2). The only price logic of the kit: `fallback.py price`,
`status.py`, `dashboard.py` and the web all call it; no view computes a cost itself.

  prices.py list [--json]      the effective table (`loopster prices`): one row per provider and model, with its
                               source (LOOPSTER_AGENT_PRICES, prices.conf line n, built-in) and date

- BUILTIN: dated defaults in $ per million tokens {provider, model, input, output, cache_read, cache_write, date,
  source}; `model` is an exact id or a prefix ending in `*` (the most specific match wins). Nothing is fetched.
- `<kit home>/prices.conf` (optional; parsed, never sourced; refused when group- or other-writable, Windows: an ACL
  beyond the user and SYSTEM, as accounts.conf): `<provider>:<model> = <in>/<out>[/<cache read>[/<cache write>]]
  [@<YYYY-MM-DD>]`. A bad line is reported with its number and skipped.
- LOOPSTER_AGENT_PRICES (§ 6.8): `<agent>:<model>=<in>/<out>[/<cached>] …`, keys mapped to the agent's provider.
- Order: LOOPSTER_AGENT_PRICES > prices.conf > built-in; then, for an OpenRouter slug `<maker>/<model>`, the
  maker's built-in row (4.11; cost_of adds price_basis "<Maker> list price").
- cost_of(rec) on a metrics line -> {usd, source: reported|priced|local|none, price_date}; sum_costs(recs) for
  the views (the `*` / "n of m attempts priced" rule).
"""
import argparse
import datetime
import json
import os
import re
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import attempts  # noqa: E402

COST_LABEL = "Cost"
COST_TOOLTIP = ("list-price equivalent: what these tokens cost at the provider's public prices; "
                "a subscription is not billed this way")

_SRC = {
    "claude": "https://docs.claude.com/en/docs/about-claude/pricing",
    "openai": "https://openai.com/api/pricing/",
    "google": "https://ai.google.dev/gemini-api/docs/pricing",
    "deepseek": "https://api-docs.deepseek.com/quick_start/pricing",
    "qwen": "https://www.alibabacloud.com/help/en/model-studio/models",
}
_DATE = "2026-12-07"


def _e(provider, model, inp, out, cache_read=None, cache_write=None, date=_DATE):
    return {"provider": provider, "model": model, "input": inp, "output": out,
            "cache_read": inp if cache_read is None else cache_read,
            "cache_write": inp if cache_write is None else cache_write, "date": date, "source": _SRC[provider]}


# $ per million tokens (standard tier, the shortest-context price band). cache_read / cache_write equal input
# where the provider does not price them apart.
BUILTIN = (
    _e("claude", "claude-opus-4-0*", 15, 75, 1.5, 18.75),
    _e("claude", "claude-opus-4-1*", 15, 75, 1.5, 18.75),
    _e("claude", "claude-opus-4-5*", 5, 25, 0.5, 6.25),
    _e("claude", "claude-opus-4-6*", 5, 25, 0.5, 6.25),
    _e("claude", "claude-sonnet-4*", 3, 15, 0.3, 3.75),
    _e("claude", "claude-haiku-4-5*", 1, 5, 0.1, 1.25),
    _e("openai", "gpt-5*", 1.25, 10, 0.125),
    _e("openai", "gpt-5-mini*", 0.25, 2, 0.025),
    _e("openai", "gpt-5-nano*", 0.05, 0.4, 0.005),
    _e("openai", "gpt-5.1*", 1.25, 10, 0.125),
    _e("openai", "gpt-5.2*", 1.75, 14, 0.175),
    _e("openai", "gpt-4.1*", 2, 8, 0.5),
    _e("openai", "o4-mini*", 1.1, 4.4, 0.275),
    _e("google", "gemini-2.5-pro*", 1.25, 10, 0.125),
    _e("google", "gemini-2.5-flash*", 0.3, 2.5, 0.03),
    _e("google", "gemini-2.5-flash-lite*", 0.1, 0.4, 0.01),
    _e("google", "gemini-3-pro*", 2, 12, 0.2),
    _e("google", "pro", 1.25, 10, 0.125),          # Gemini CLI aliases (gemini:pro, gemini:flash, gemini:flash-lite)
    _e("google", "flash", 0.3, 2.5, 0.03),
    _e("google", "flash-lite", 0.1, 0.4, 0.01),
    _e("deepseek", "deepseek-chat", 0.28, 0.42, 0.028),
    _e("deepseek", "deepseek-reasoner", 0.28, 0.42, 0.028),
    _e("qwen", "qwen3-coder-plus*", 1, 5),
    _e("qwen", "qwen3-coder-flash*", 0.3, 1.5),
    _e("qwen", "qwen3-max*", 1.2, 6),
    _e("qwen", "qwen-plus*", 0.4, 1.2),
)

NUM = r"([0-9]+(?:\.[0-9]+)?|\.[0-9]+)"
AGENT_RE = re.compile(r"^([A-Za-z0-9._:/@+-]+)=([0-9.]+)/([0-9.]+)(?:/([0-9.]+))?$")
CONF_RE = re.compile(r"^([a-z][a-z0-9-]{0,31}):([A-Za-z0-9._:/@+-]+\*?)\s*=\s*" + NUM + "/" + NUM
                     + "(?:/" + NUM + ")?(?:/" + NUM + r")?(?:\s+@(\d{4}-\d{2}-\d{2}))?$")


class PricesError(Exception):
    pass


def parse_prices(text):
    """LOOPSTER_AGENT_PRICES 'codex:gpt-6.2-sol=1.25/10/0.125 …' -> {'codex:gpt-6.2-sol': (in, out, cached)}."""
    out = {}
    for item in (text or "").split():
        m = AGENT_RE.match(item)
        if not m:
            raise ValueError(f"LOOPSTER_AGENT_PRICES item {item!r}: <agent>:<model>=<in>/<out>[/<cached>] expected")
        inp, outp = float(m.group(2)), float(m.group(3))
        out[m.group(1)] = (inp, outp, float(m.group(4)) if m.group(4) else inp)
    return out


def parse_conf(text, origin="prices.conf"):
    """prices.conf text -> (entries, errors); errors are 'line n: …' strings, the bad lines are skipped."""
    entries, errors = [], []
    for n, raw in enumerate((text or "").splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        m = CONF_RE.match(line)
        if not m:
            errors.append(f"line {n}: <provider>:<model> = <in>/<out>[/<cache read>[/<cache write>]] [@YYYY-MM-DD] "
                          f"expected")
            continue
        date = m.group(7)
        if date:
            try:
                datetime.date.fromisoformat(date)
            except ValueError:
                errors.append(f"line {n}: bad date {date}")
                continue
        inp = float(m.group(3))
        e = {"provider": m.group(1), "model": m.group(2), "input": inp, "output": float(m.group(4)),
             "cache_read": float(m.group(5)) if m.group(5) else inp,
             "cache_write": float(m.group(6)) if m.group(6) else inp, "date": date, "source": f"{origin} line {n}"}
        entries.append(e)
    return entries, errors


def conf_path():
    sys.path.insert(0, os.path.dirname(HERE))
    import config  # noqa: E402
    return os.path.join(str(config.kit_home()), "prices.conf")


def read_conf(path=None):
    """{entries, errors, exists, refused} of prices.conf. A refused or unreadable file gives no entries."""
    path = path or conf_path()
    try:
        st = os.stat(path)
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return {"entries": [], "errors": [], "exists": False, "refused": None, "path": path}
    except (OSError, UnicodeDecodeError) as e:
        return {"entries": [], "errors": [], "exists": True, "refused": f"cannot read {path}: {e}", "path": path}
    refused = None
    if os.name == "nt":
        import accounts  # noqa: E402  (the same ACL rule as accounts.conf)
        if not accounts.acl_ok(path):
            refused = f"{path} can be written by other users: restrict its ACL to you and SYSTEM"
    elif st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        refused = f"{path} is writable by other users: chmod 600 it"
    if refused:
        return {"entries": [], "errors": [], "exists": True, "refused": refused, "path": path}
    entries, errors = parse_conf(text)
    return {"entries": entries, "errors": errors, "exists": True, "refused": None, "path": path}


def agent_entries(text, agent_conf=None):
    """LOOPSTER_AGENT_PRICES as table entries, each key mapped to its agent's provider. A bad value gives none."""
    try:
        items = parse_prices(text)
    except ValueError:
        return []
    out = []
    for key, (inp, outp, cached) in items.items():
        agent, _, model = key.partition(":")
        out.append({"provider": attempts.provider_of(agent, agent_conf), "model": model, "agent": agent,
                    "input": inp, "output": outp, "cache_read": cached, "cache_write": inp, "date": None,
                    "source": "LOOPSTER_AGENT_PRICES"})
    return out


def table(agent_prices=None, conf=None, agent_conf=None):
    """The effective table: a list of layers, strongest first (LOOPSTER_AGENT_PRICES, prices.conf, built-in).
    agent_prices None = the environment's LOOPSTER_AGENT_PRICES; conf None = read <kit home>/prices.conf."""
    if agent_prices is None:
        agent_prices = os.environ.get("LOOPSTER_AGENT_PRICES", "")
    if conf is None:
        conf = read_conf()
    return [agent_entries(agent_prices, agent_conf), list(conf.get("entries") or []), list(BUILTIN)]


_CACHE = {}


def default_table():
    """table() once per process and LOOPSTER_AGENT_PRICES value (the views price many lines)."""
    key = (os.environ.get("LOOPSTER_AGENT_PRICES", ""), os.environ.get("LOOPSTER_HOME", ""), os.environ.get("LOOPSTER_HOME", ""))
    if key not in _CACHE:
        try:
            _CACHE[key] = table()
        except Exception:  # noqa: BLE001  (a broken install prices nothing; it never breaks a view)
            _CACHE[key] = [[], [], list(BUILTIN)]
    return _CACHE[key]


def _match(layer, provider, model, agent=None):
    """The entries of LAYER for (provider, model), the most specific key only (exact, then longest prefix)."""
    best, best_rank = [], -1
    for e in layer:
        if e["provider"] != provider or (e.get("agent") and agent and e["agent"] != agent):
            continue
        k = e["model"]
        if k == model:
            rank = 10 ** 6
        elif k.endswith("*") and model.startswith(k[:-1]):
            rank = len(k)
        else:
            continue
        if rank > best_rank:
            best, best_rank = [e], rank
        elif rank == best_rank:
            best.append(e)
    return best


def _dated(entries, day):
    """The newest entry dated on or before DAY (undated = always); the earliest when all are later."""
    if not entries:
        return None
    key = lambda e: e.get("date") or "0000-00-00"  # noqa: E731
    ordered = sorted(entries, key=key)
    if not day:
        return ordered[-1]
    fit = [e for e in ordered if key(e) <= day]
    return fit[-1] if fit else ordered[0]


# 4.11: an OpenRouter slug `<maker>/<model>` with no row of its own is priced from the maker's built-in row.
# MAKER_PROVIDER maps the slug prefix to the built-in provider; MODEL_ALIASES maps OpenRouter names the plain
# dot-to-dash rule (claude-sonnet-4.5 -> claude-sonnet-4-5) does not cover.
MAKER_PROVIDER = {"anthropic": "claude", "openai": "openai", "google": "google", "qwen": "qwen",
                  "deepseek": "deepseek"}
MODEL_ALIASES = {
    "claude-opus-4": "claude-opus-4-0",
    "claude-opus-4.1": "claude-opus-4-1",
    "deepseek-chat-v3.1": "deepseek-chat",
    "deepseek-chat-v3-0324": "deepseek-chat",
    "deepseek-v3.1-terminus": "deepseek-chat",
    "deepseek-r1": "deepseek-reasoner",
    "deepseek-r1-0528": "deepseek-reasoner",
}


def maker_key(model):
    """'anthropic/claude-sonnet-4.5' -> ('claude', 'claude-sonnet-4-5'): the built-in provider and model name of
    an OpenRouter slug; None when the maker has no built-in rows."""
    prefix, slash, rest = str(model or "").partition("/")
    pid = MAKER_PROVIDER.get(prefix.lower()) if slash and rest else None
    if not pid:
        return None
    rest = rest.split(":", 1)[0]                      # OpenRouter variants such as `:free`, `:thinking`
    if rest in MODEL_ALIASES:
        return pid, MODEL_ALIASES[rest]
    if pid == "claude":
        rest = rest.replace(".", "-")                 # Anthropic ids write versions with dashes
    return pid, rest


def lookup(provider, model, day=None, tbl=None, agent=None):
    """The price entry for (provider, model) on DAY ('YYYY-MM-DD'), strongest layer first; None when unknown.
    For provider `openrouter` with no row of its own: the maker's built-in row, as a copy whose `source` says it
    is the maker's list price (`maker` = the maker's name)."""
    if not model:
        return None
    layers = tbl if tbl is not None else default_table()
    for layer in layers:
        e = _dated(_match(layer, provider, model, agent), day)
        if e:
            return e
    if provider == "openrouter" and layers:
        mk = maker_key(model)
        e = _dated(_match(layers[-1], mk[0], mk[1]), day) if mk else None
        if e:
            maker = attempts.maker_of("openrouter", model)
            return dict(e, maker=maker, source="%s list price (built-in, %s), via OpenRouter" % (maker, e["source"]))
    return None


def _day(ts):
    try:
        return datetime.datetime.fromtimestamp(int(ts)).date().isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def price_tokens(tokens, entry):
    """$ for a tokens dict {input, output, cache_read, cache_write} at ENTRY's prices."""
    t = tokens if isinstance(tokens, dict) else {}

    def n(k):
        v = t.get(k)
        return v if isinstance(v, (int, float)) else 0
    return (n("input") * entry["input"] + n("output") * entry["output"] + n("cache_read") * entry["cache_read"]
            + n("cache_write") * entry["cache_write"]) / 1e6


def _recorded(rec):
    """True when the line's cost_usd is a recorded cost (rule 1), not a placeholder 0 of an unpriced agent."""
    c = rec.get("cost_usd")
    if not isinstance(c, (int, float)) or isinstance(c, bool):
        return False
    src = rec.get("cost_source") or "reported"
    if src == "reported":
        return True
    if src == "priced":
        return bool(rec.get("price_date")) or c > 0
    return False


def cost_of(rec, tbl=None, agent_conf=None):
    """The cost of one metrics line (FEATURES § 20.2 rules 1–5): {usd, source, price_date}."""
    rec = rec or {}
    if _recorded(rec):
        return {"usd": float(rec["cost_usd"]), "source": rec.get("cost_source") or "reported",
                "price_date": rec.get("price_date")}
    r = attempts.normalise(rec, agent_conf)
    if r["provider"] == "local" or rec.get("cost_source") == "local":
        return {"usd": 0.0, "source": "local", "price_date": None}
    if r["agent"] == "claude":
        return {"usd": None, "source": "none", "price_date": None}
    tokens = rec.get("tokens")
    if not isinstance(tokens, dict) or not tokens:
        return {"usd": None, "source": "none", "price_date": None}
    day = _day(rec.get("ended"))
    e = None
    for model in dict.fromkeys(m for m in (r.get("model_id"), r.get("model")) if m):
        e = lookup(r["provider"], model, day, tbl, r["agent"])
        if e:
            break
    if not e:
        return {"usd": None, "source": "none", "price_date": None}
    out = {"usd": price_tokens(tokens, e), "source": "priced", "price_date": e.get("date")}
    if e.get("maker"):
        out["price_basis"] = "%s list price" % e["maker"]   # an OpenRouter model at its maker's built-in price
    return out


def usd(rec, tbl=None):
    """cost_of(rec)['usd']: a float, or None when the line has no known cost."""
    return cost_of(rec, tbl)["usd"]


def sum_costs(recs, tbl=None):
    """{usd, priced, total, partial, text, tooltip} over metrics lines: the known costs added; `*` with
    "n of m attempts priced" when some are unknown; "n/a" when none is known; "local" when all are local."""
    cs = [cost_of(r, tbl) for r in recs]
    known = [c for c in cs if c["usd"] is not None]
    total = sum(c["usd"] for c in known) if known else None
    out = {"usd": total, "priced": len(known), "total": len(cs), "partial": bool(known) and len(known) < len(cs),
           "tooltip": COST_TOOLTIP}
    if not cs or not known:
        out["text"] = "n/a"
    elif all(c["source"] == "local" for c in cs):
        out["text"] = "local"
    else:
        out["text"] = "$%.2f%s" % (total, "*" if out["partial"] else "")
        if out["partial"]:
            out["tooltip"] = "%d of %d attempts priced · %s" % (len(known), len(cs), COST_TOOLTIP)
    return out


def rows(tbl=None):
    """The effective table as display rows, strongest source first, one row per (provider, model, date)."""
    out, seen = [], set()
    for layer in (tbl if tbl is not None else table()):
        for e in layer:
            k = (e["provider"], e["model"], e.get("date"))
            if k in seen:
                continue
            seen.add(k)
            out.append({k2: e.get(k2) for k2 in ("provider", "model", "input", "output", "cache_read",
                                                   "cache_write", "date", "source")})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="loopster prices", description="the effective price table ($ per million "
                                 "tokens): LOOPSTER_AGENT_PRICES > <kit home>/prices.conf > built-in")
    sub = ap.add_subparsers(dest="cmd")
    ls = sub.add_parser("list")
    ls.add_argument("--json", action="store_true")
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    conf = read_conf()
    tbl = table(conf=conf)
    rs = rows(tbl)
    if a.json:
        print(json.dumps({"prices": rs, "conf": {k: conf[k] for k in ("path", "exists", "refused", "errors")}},
                         indent=1))
        return 0
    print("%-9s %-26s %8s %8s %8s %8s  %-10s %s" % ("provider", "model", "input", "output", "c.read", "c.write",
                                                   "date", "source"))
    for r in rs:
        print("%-9s %-26s %8g %8g %8g %8g  %-10s %s" % (r["provider"], r["model"], r["input"], r["output"],
                                                     r["cache_read"], r["cache_write"], r["date"] or "-",
                                                     r["source"]))
    if conf["refused"]:
        print("prices.conf refused: " + conf["refused"], file=sys.stderr)
    for err in conf["errors"]:
        print("prices.conf %s (skipped)" % err, file=sys.stderr)
    print("$ per million tokens. " + COST_TOOLTIP)
    return 0


if __name__ == "__main__":
    sys.exit(main())
