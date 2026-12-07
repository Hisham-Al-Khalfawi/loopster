"""Codex CLI adapter (FEATURES § 6.1, § 6.3, S009). Checked against Codex CLI 0.174.0 (npm `@openai/codex`,
2026-12-05): `codex-rs/exec/src/cli.rs`, `codex-rs/utils/cli/src/shared_options.rs`, `codex-rs/exec/src/
exec_events.rs` and developers.openai.com/codex/noninteractive.

argv = [wrap…] <codex> exec --json --cd <workdir> [-m <model>] [-c model_reasoning_effort="<effort>"]
       [--oss --local-provider <p>] --dangerously-bypass-approvals-and-sandbox [extra args…] -
with the prompt on standard input (`-`), never in argv. Every sandbox mode gets the bypass flag: `off` is the
3.x Claude trust (`--dangerously-skip-permissions`), and in `process` / `container` the outer wrapper confines
the agent; `repo` / `strict` are Claude Code settings the runner maps to `process` for this agent (§ 6.6).

Output (`--json`): JSON Lines `thread.started` {thread_id}, `turn.started`, `item.started|updated|completed`
{item: {id, type, …}}, `turn.completed` {usage: {input_tokens, cached_input_tokens, cache_write_input_tokens,
output_tokens, reasoning_output_tokens}}, `turn.failed` {error: {message}}, `error` {message}."""
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.dirname(HERE)
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)
import common  # noqa: E402
from agents import base  # noqa: E402

LIMIT_RE = re.compile(r"(?i)usage limit|rate limit|too many requests|\b429\b|quota")
TRY_AT_RE = re.compile(r"(?i)\btry again at\s+([^\n]*?)\s*\.?\s*$")
OSS_PROVIDERS = ("ollama", "lmstudio")


def _json(line):
    s = line.strip()
    if not s.startswith("{"):
        return None
    try:
        obj = json.loads(s)
    except ValueError:
        return None
    return obj if isinstance(obj, dict) and isinstance(obj.get("type"), str) else None


def _int(v):
    try:
        return max(0, int(v or 0))
    except (TypeError, ValueError):
        return 0


def clock_reset_seconds(text, now=None):
    """'try again at 3:05 PM' on one of the last 5 lines -> seconds (+60, at most 6 h); None when unread."""
    now = int(time.time() if now is None else now)
    for line in reversed(common.last_lines(text)):
        m = TRY_AT_RE.search(line)
        if not m:
            continue
        when = m.group(1)
        tzm = re.findall(r"\(([^)]*)\)", when)
        when = re.sub(r"\([^)]*\)", "", when).strip().rstrip(".")
        target = common._clock_target(when, tzm[-1] if tzm else "UTC", now)
        if target is not None:
            return min(target - now + 60, common.LIMIT_CAP_SECS)
    return None


class Codex(base.Agent):
    name = "codex"
    kind = "codex"
    efforts = ("none", "low", "medium", "high", "xhigh", "max", "ultra")
    default_bin = ("codex",)
    config_env = "CODEX_HOME"            # Codex docs: the folder must exist
    key_vars = ("CODEX_API_KEY",)        # Codex docs: an API key for one `codex exec` run
    can_resume = False
    limit_re = LIMIT_RE
    caps = ("browser", "web", "mcp", "images")

    def __init__(self, oss=""):
        oss = (oss or "").strip().lower()
        if oss and oss not in OSS_PROVIDERS:
            raise ValueError(f"oss = {oss!r}: one of {', '.join(OSS_PROVIDERS)}")
        self.oss = oss

    def efforts_for(self, model=""):
        """§ 21.2: `-c model_reasoning_effort=` takes the scale word as it is (`none` included, Codex config
        reference); a local model (`oss =`) gets no effort."""
        return {} if self.oss else {lv: lv for lv in base.EFFORT_SCALE}

    def launch(self, req):
        argv = list(req.wrap) + self.bin(req) + ["exec", "--json"]
        if req.workdir:
            argv += ["--cd", req.workdir]
        if req.model:
            argv += ["-m", req.model]
        if req.effort:
            argv += ["-c", f'model_reasoning_effort="{req.effort}"']
        if self.oss:
            argv += ["--oss", "--local-provider", self.oss]
        argv.append("--dangerously-bypass-approvals-and-sandbox")
        argv += list(req.extra_args)
        argv.append("-")
        return base.Launch(argv=argv, env=dict(req.env), stdin=req.prompt_file, cwd=req.workdir or None)

    def parse(self, raw):
        text, tok = [], {k: 0 for k in base.TOKEN_KEYS}
        thread, turns, failed, seen = "", 0, False, False
        for line in (raw or "").splitlines():
            obj = _json(line)
            if obj is None:
                if line.strip():
                    text.append(line)
                continue
            seen = True
            t = obj["type"]
            if t == "thread.started":
                thread = str(obj.get("thread_id") or thread)
            elif t == "turn.completed":
                turns += 1
                failed = False
                u = obj.get("usage") or {}
                cached, written = _int(u.get("cached_input_tokens")), _int(u.get("cache_write_input_tokens"))
                tok["input"] += max(0, _int(u.get("input_tokens")) - cached - written)   # both inside input_tokens
                tok["cache_read"] += cached
                tok["cache_write"] += written
                tok["output"] += _int(u.get("output_tokens"))
                tok["reasoning"] += _int(u.get("reasoning_output_tokens"))
            elif t in ("turn.failed", "error"):
                failed = True
                msg = (obj.get("error") or {}).get("message") if t == "turn.failed" else obj.get("message")
                if msg:
                    text.append(str(msg))
            elif t == "item.completed":
                item = obj.get("item") or {}
                if item.get("type") == "agent_message" and item.get("text"):
                    text.append(str(item["text"]))
        tok["total"] = tok["input"] + tok["cache_read"] + tok["cache_write"] + tok["output"]
        r = base.Result(text="\n".join(text) + "\n", cost_source="local" if self.oss else "none")
        if not seen:
            return r
        r.structured = True
        r.session_id = thread
        r.turns = turns
        r.is_error = failed
        r.tokens = tok
        return r

    def limit(self, text, rc=0):
        """§ 6.3: the limit words on the last 5 lines (error / turn.failed messages land in the text); the reset
        from 'try again in …', 'try again at <time>' or 'resets …'."""
        if not common.usage_limit_hit(text, self.limit_re):
            return False, None
        tail = "\n".join(common.last_lines(text))
        secs = common.relative_reset_seconds(tail)
        if secs is None:
            secs = clock_reset_seconds(text)
        if secs is None:
            secs = common.limit_reset_seconds(text)
        return True, secs

    def env_fault(self, text, rc=0):
        if rc == 127:
            return "agent"
        if re.search(r"(?i)not logged in|please (log|sign) in|codex login|unexpected argument|"
                     r"unrecognized (option|argument)", text or ""):
            return "agent"
        return None
