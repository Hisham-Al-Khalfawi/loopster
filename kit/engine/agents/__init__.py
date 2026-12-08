"""Agent registry (FEATURES § 6.2, § 6.4): built-in adapters plus agents defined in the machine file
`<kit home>/agents.conf` (parsed, never sourced; a repository cannot define an agent).

agents.conf is INI-like: `[<name>]` sections of `key = value` lines, `#` comments. `type` is claude, codex,
gemini, qwen or custom; `efforts` lists the effort words a rung of that agent may end in (`none` = no efforts).
Built-in adapters: claude (S008), codex and gemini (S009), qwen (4.8 S006); a section of type codex/gemini/qwen may
set `command` (the binary and fixed leading arguments), for codex `oss = ollama|lmstudio`, for qwen `provider`,
`base_url` and `key_env` (Qwen Code's OpenAI-compatible mode, FEATURES § 20.5). A section of type custom is a
command template (custom.py, S010)."""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.dirname(HERE)
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)
import common  # noqa: E402

BUILTIN_EFFORTS = {
    "claude": common.CLAUDE_EFFORTS,
    "codex": ("none", "low", "medium", "high", "xhigh", "max", "ultra"),
    "gemini": common.EFFORT_SCALE,       # FEATURES § 21.2: through a per-attempt settings file
    "qwen": common.EFFORT_SCALE,
}
TYPES = ("claude", "codex", "gemini", "qwen", "custom")
SECTION_RE = re.compile(r"^\[([a-z][a-z0-9_-]{0,31})\]\s*$")
KEY_RE = re.compile(r"^([a-z_]+)\s*=\s*(.*?)\s*$")


class AgentError(Exception):
    pass


def kit_home():
    """LOOPSTER_HOME (or its old name), else <claude home>/loopster."""
    for key in ("LOOPSTER_HOME", "LOOP_KIT_HOME"):  # names: old
        if os.environ.get(key):
            return os.path.expanduser(os.environ[key])
    base = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join("~", ".claude"))
    old = os.path.join(base, "loop-kit")  # names: old
    if not os.path.exists(os.path.join(base, "loopster")) and os.path.isdir(old):
        return old
    return os.path.join(base, "loopster")


def conf_path():
    return os.path.join(kit_home(), "agents.conf")


def parse_conf(text):
    """agents.conf text -> {name: {key: value}}. Raises AgentError on a malformed line or a bad section."""
    out, cur = {}, None
    for n, raw in enumerate((text or "").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        m = SECTION_RE.match(line)
        if m:
            cur = out.setdefault(m.group(1), {})
            continue
        m = KEY_RE.match(line)
        if not m or cur is None:
            raise AgentError(f"agents.conf line {n}: expected [<name>] or <key> = <value>")
        val = re.sub(r"\s+#.*$", "", m.group(2)) if m.group(1) != "command" else m.group(2)
        cur[m.group(1)] = val
    for name, sec in out.items():
        t = sec.get("type", name if name in BUILTIN_EFFORTS else "custom")
        if t not in TYPES:
            raise AgentError(f"agents.conf [{name}]: type {t!r} is not one of {', '.join(TYPES)}")
        sec["type"] = t
    return out


def load_conf(path=None):
    path = path or conf_path()
    try:
        with open(path, encoding="utf-8") as f:
            return parse_conf(f.read())
    except FileNotFoundError:
        return {}


def efforts_of(name, conf=None):
    """Effort words of agent NAME; None when NAME is neither built in nor defined in agents.conf."""
    conf = conf if conf is not None else load_conf()
    sec = conf.get(name)
    if sec is not None and "efforts" in sec:
        words = sec["efforts"].replace(",", " ").split()
        return () if words in ([], ["none"]) else tuple(words)
    if name in BUILTIN_EFFORTS:
        return BUILTIN_EFFORTS[name]
    if sec is not None:
        return BUILTIN_EFFORTS.get(sec["type"], ())
    return None


def parse_rung(rung, conf=None):
    """'codex:gpt-6.2-sol-high' -> ('codex', 'gpt-6.2-sol', 'high'). Raises AgentError for bad syntax or an
    agent that is neither built in nor in agents.conf."""
    conf = conf if conf is not None else load_conf()
    try:
        agent, model, effort = common.split_rung(rung, lambda a: efforts_of(a, conf))
    except ValueError as e:
        raise AgentError(str(e))
    if efforts_of(agent, conf) is None:
        raise AgentError(f"rung {rung!r}: agent {agent!r} is not built in or defined in {conf_path()}")
    if agent == "claude" and not effort:
        raise AgentError(f"rung {rung!r}: a Claude rung is <model>-<effort>")
    return agent, model, effort


def get(name, conf=None):
    """The adapter instance for agent NAME; an agents.conf `caps =` replaces its abilities (§ 21.4)."""
    conf = conf if conf is not None else load_conf()
    a = _get(name, conf)
    sec = conf.get(name) or {}
    if "caps" in sec:
        a.caps = tuple(w for w in sec["caps"].replace(",", " ").split() if w)
    return a


def _get(name, conf):
    sec = conf.get(name) or {}
    kind = sec.get("type", name if name in BUILTIN_EFFORTS else None)
    if kind == "claude":
        from agents import claude
        a = claude.Claude()
        a.name = name
        if sec.get("command"):
            import shlex
            a.default_bin = tuple(shlex.split(sec["command"]))
        return a
    if kind in ("codex", "gemini", "qwen"):
        if kind == "codex":
            from agents import codex
            try:
                a = codex.Codex(oss=sec.get("oss", ""))
            except ValueError as e:
                raise AgentError(f"agents.conf [{name}]: {e}")
        elif kind == "qwen":
            from agents import qwen
            try:
                a = qwen.Qwen(sec)
            except ValueError as e:
                raise AgentError(f"agents.conf [{name}]: {e}")
        else:
            from agents import gemini
            a = gemini.Gemini()
        a.name = name
        if sec.get("command"):
            import shlex
            a.default_bin = tuple(shlex.split(sec["command"]))
        return a
    if kind == "custom":
        from agents import custom
        try:
            return custom.Custom(name, sec, efforts_of(name, conf) or ())
        except custom.ConfError as e:
            raise AgentError(f"agents.conf [{name}]: {e}")
    raise AgentError(f"agent {name!r} is not built in or defined in {conf_path()}")
