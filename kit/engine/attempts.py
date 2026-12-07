"""The attempt record (FEATURES § 20.1): the one place that turns a rung, an agent and the agents.conf object into
provider, model and effort, and fills the seven provider-neutral fields of a metrics line.

Pure: no file is read here. Callers pass the agents.conf object (`agents.load_conf()`) when they have it; without
it a custom agent has no effort words and the provider `custom`.

- identity(rung, agent_conf=None) -> {agent, provider, model, effort}: `loop_metrics.py record` for new lines.
- normalise(rec, agent_conf=None) -> a copy of a metrics line with agent, provider, model, model_id, effort, account
  and actor filled (an older line without them reads as § 20.1 says). Old lines are never rewritten.
- PROVIDERS (id, name), provider_of(agent, agent_conf), provider_name(id), model_id_of(per_model)."""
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
    out["account"] = out.get("account") or DEFAULT_ACCOUNT
    out["actor"] = out.get("actor") or UNKNOWN_ACTOR
    if not out.get("tier"):          # FEATURES § 21.1: an older line reads as the alias tier of its rung
        import tiers
        out["tier"] = tiers.tier_of_record(out)
    return out
