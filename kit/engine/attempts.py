"""The attempt record (FEATURES § 20.1): the one place that turns a rung, an agent and the agents.conf object into
provider, model and effort, and fills the seven provider-neutral fields of a metrics line.

Pure: no file is read here. Callers pass the agents.conf object (`agents.load_conf()`) when they have it; without
it a custom agent has no effort words and the provider `custom`.

- identity(rung, agent_conf=None) -> {agent, provider, model, effort}: `metrics.py record` for new lines.
- normalise(rec, agent_conf=None) -> a copy of a metrics line with agent, provider, model, model_id, effort, account
  and actor filled (an older line without them reads as § 20.1 says). Old lines are never rewritten.
- PROVIDERS (id, name), provider_of(agent, agent_conf), provider_name(id), model_id_of(per_model).
- 4.11: MAKERS, maker_of(provider, model) (the OpenRouter slug's maker), provider_label(id, maker, short).
- § 23 (4.10): PROVIDER_SHORT, provider_slot(id), provider_names(ids), step_providers(records, conf, running),
  multi_provider(record_lists, conf), show_provider_badges(mode, multi)."""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import common  # noqa: E402
import agents  # noqa: E402  (the registry's effort rules; never its load_conf)

PROVIDERS = (
    ("claude", "Claude (Anthropic)"),
    ("openai", "OpenAI"),
    ("google", "Google Gemini"),
    ("qwen", "Qwen (Alibaba Cloud)"),
    ("deepseek", "DeepSeek"),
    ("openrouter", "OpenRouter"),
    ("local", "Local model"),
)
PROVIDER_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}\Z")
TYPE_PROVIDER = {"claude": "claude", "codex": "openai", "gemini": "google", "qwen": "qwen"}
DEFAULT_ACCOUNT = "default"
UNKNOWN_ACTOR = "unknown"


def _section(agent, agent_conf):
    sec = (agent_conf or {}).get(agent)
    return sec if isinstance(sec, dict) else None


def _type_of(agent, sec):
    if sec is not None and sec.get("type"):
        return sec["type"]
    return agent if agent in TYPE_PROVIDER else ("custom" if sec is not None else None)


def efforts_of(agent, agent_conf=None):
    """Effort words of AGENT (agents.efforts_of on the object passed in, never a disk read); () when unknown."""
    return agents.efforts_of(agent, agent_conf if agent_conf is not None else {}) or ()


def provider_of(agent, agent_conf=None):
    """The provider id of AGENT (§ 20.1): a section's `provider =` wins; claude -> claude; codex -> openai (local
    with `oss =`); gemini -> google; qwen -> qwen; a custom agent -> local with `cost = local`, else custom."""
    agent = agent or "claude"
    sec = _section(agent, agent_conf)
    if sec is not None and PROVIDER_RE.match(str(sec.get("provider") or "")):
        return sec["provider"]
    typ = _type_of(agent, sec)
    if typ == "codex" and sec is not None and sec.get("oss"):
        return "local"
    if typ in TYPE_PROVIDER:
        return TYPE_PROVIDER[typ]
    if sec is not None and sec.get("cost") == "local":
        return "local"
    return "custom"


def provider_name(pid):
    return dict(PROVIDERS).get(pid, pid)


# 4.11 S020: the maker of a model reached through OpenRouter, from its slug prefix (`anthropic/claude-…`). The
# provider stays `openrouter` (costs and accounts group by who bills); the maker is shown beside it.
MAKERS = {"anthropic": "Anthropic", "openai": "OpenAI", "google": "Google", "qwen": "Qwen", "deepseek": "DeepSeek",
          "meta-llama": "Meta", "mistralai": "Mistral"}
MAKER_PROVIDERS = ("openrouter",)


def maker_of(pid, model):
    """The maker of MODEL under provider PID: for OpenRouter the slug prefix's name (an unknown prefix as written);
    None for any other provider or a model without a `maker/` prefix."""
    if pid not in MAKER_PROVIDERS:
        return None
    prefix, slash, rest = str(model or "").partition("/")
    if not slash or not prefix or not rest:
        return None
    return MAKERS.get(prefix.lower(), prefix)


def provider_label(pid, maker=None, short=False):
    """'OpenRouter · Anthropic' with a maker; else the provider's name (SHORT: its badge name)."""
    base = (PROVIDER_SHORT.get(pid, pid) if short else provider_name(pid)) if pid else ""
    return "%s · %s" % (base, maker) if maker else base


# FEATURES § 23.2, § 23.3 (kit 4.10): the badge's short name and the palette slot of each provider id
PROVIDER_SHORT = {"claude": "Claude", "openai": "OpenAI", "google": "Google", "qwen": "Qwen", "deepseek": "DeepSeek",
                  "openrouter": "OpenRouter", "local": "Local"}
PROVIDER_SLOT = {"claude": 0, "openrouter": 1, "qwen": 2, "google": 4, "deepseek": 5, "openai": 6, "local": 7}
BADGE_MODES = ("auto", "always", "never")


def provider_short(pid):
    return PROVIDER_SHORT.get(pid, pid)


def provider_slot(pid):
    """The § 23.3 palette slot (0–7) of provider id PID: fixed for the seven known ids, else FNV-1a 32 mod 8."""
    pid = str(pid or "")
    if pid in PROVIDER_SLOT:
        return PROVIDER_SLOT[pid]
    h = 0x811C9DC5
    for b in pid.encode("utf-8"):
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h % 8


def provider_names(pids):
    """{id: {short, name, slot}} for the provider ids PIDS (§ 23.6 `provider_names`)."""
    return {p: {"short": provider_short(p), "name": provider_name(p), "slot": provider_slot(p)}
            for p in sorted(set(x for x in pids if x))}


def step_providers(records, agent_conf=None, running=None):
    """FEATURES § 23.6: {step id: {"provider", "providers"}} over the attempt records of one program, in file order
    (`kind` lines, the verifier session, never count). `provider` = the finishing attempt's provider (the last
    record; while a step runs, the running attempt); `providers` = one {n, provider, agent, model, effort,
    account, outcome} per attempt. RUNNING: {step id: {rung, agent, account}} of the running attempts."""
    out = {}
    rows = [(r.get("step"), r) for r in records or () if isinstance(r, dict) and not r.get("kind") and r.get("step")]
    rows += [(sid, dict(kv or {}, outcome="running")) for sid, kv in (running or {}).items() if sid]
    for sid, r in rows:
        n = normalise(r, agent_conf)
        e = out.setdefault(sid, {"provider": None, "providers": []})
        a = {"n": len(e["providers"]) + 1, "provider": n["provider"], "agent": n["agent"], "model": n["model"],
             "effort": n["effort"], "account": n["account"], "outcome": r.get("outcome")}
        if n.get("maker"):                       # 4.11 S020: only OpenRouter attempts carry a maker
            a["maker"] = n["maker"]
        e["providers"].append(a)
        e["provider"] = n["provider"]
        if n.get("maker"):
            e["maker"] = n["maker"]
        else:
            e.pop("maker", None)
    return out


def record_providers(record_lists, agent_conf=None):
    """The distinct provider ids of the attempt records in RECORD_LISTS (`kind` lines left out)."""
    return {normalise(r, agent_conf)["provider"] for recs in record_lists or () for r in recs or ()
            if isinstance(r, dict) and not r.get("kind")}


def multi_provider(record_lists, agent_conf=None):
    """FEATURES § 23.1: True when the project's attempt records (active and archived lists) hold 2+ providers."""
    return len(record_providers(record_lists, agent_conf)) > 1


def show_provider_badges(mode, multi):
    """§ 23.1: whether badges show under LOOPSTER_PROVIDER_BADGES MODE (an unknown value reads as auto)."""
    mode = str(mode or "auto").strip().lower()
    return mode == "always" or (mode not in ("never", "always") and bool(multi))


def identity(rung, agent_conf=None):
    """'codex:gpt-6.2-sol-high' -> {agent: codex, provider: openai, model: gpt-6.2-sol, effort: high}. Never
    raises: a rung that does not parse keeps its agent prefix and the rest as the model, without an effort."""
    rung = str(rung or "")
    try:
        agent, model, effort = common.split_rung(rung, lambda a: efforts_of(a, agent_conf))
    except ValueError:
        agent = common.rung_agent(rung)
        if not common.AGENT_NAME_RE.match(agent):
            agent = "claude"
        model, effort = (rung.partition(":")[2] if ":" in rung else rung), ""
    return {"agent": agent, "provider": provider_of(agent, agent_conf), "model": model, "effort": effort or None}


def model_id_of(per_model):
    """The model id with the most tokens in a line's `per_model`, else None."""
    if not isinstance(per_model, dict) or not per_model:
        return None

    def total(row):
        if not isinstance(row, dict):
            return 0
        t = row.get("total")
        if isinstance(t, (int, float)):
            return t
        return sum(v for k, v in row.items() if k in ("input", "output", "cache_write", "cache_read")
                   and isinstance(v, (int, float)))
    return max(per_model, key=lambda m: total(per_model[m]))


def normalise(rec, agent_conf=None):
    """A copy of metrics line REC with the seven § 20.1 fields and `tier` (§ 21.1) filled; values already on the line are kept."""
    out = dict(rec or {})
    rung = out.get("rung") or ""
    ident = identity(rung, agent_conf) if rung else {"agent": "claude", "provider": "claude", "model": "", "effort": None}
    agent = out.get("agent") or ident["agent"]
    out["agent"] = agent
    out["provider"] = out.get("provider") or (ident["provider"] if agent == ident["agent"]
                                              else provider_of(agent, agent_conf))
    out["model"] = out.get("model") or ident["model"]
    out["effort"] = (out.get("effort") or None) if "effort" in out else ident["effort"]
    out["model_id"] = out.get("model_id") or model_id_of(out.get("per_model")) or out["model"]
    maker = out.get("maker") or maker_of(out["provider"], out["model"])
    if maker:                                    # 4.11 S020: an older or non-OpenRouter line gains no key
        out["maker"] = maker
    out["account"] = out.get("account") or DEFAULT_ACCOUNT
    out["actor"] = out.get("actor") or UNKNOWN_ACTOR
    if not out.get("tier"):          # FEATURES § 21.1: an older line reads as the alias tier of its rung
        import tiers
        out["tier"] = tiers.tier_of_record(out)
    return out
