"""Gemini CLI adapter (FEATURES § 6.1, § 6.3, S009). Checked against Gemini CLI 0.72.0 (npm
`@google/gemini-cli`, 2026-12-05): `docs/cli/headless.md`, `docs/cli/cli-reference.md` and
`packages/core/src/output/types.ts` of google-gemini/gemini-cli (main, 2026-12-05).

argv = [wrap…] <gemini> -o stream-json --approval-mode yolo --skip-trust [-m <model>] [extra args…] -p <fixed text>
with the prompt on standard input (the CLI appends `-p` to the stdin input) and cwd = workdir. `--yolo` is
deprecated; Gemini CLI has no effort flag (rungs `gemini:pro`, `gemini:flash`, `gemini:flash-lite` or a concrete
model name).

Output (`-o stream-json`): JSON Lines `init` {session_id, model}, `message` {role, content, delta}, `tool_use`,
`tool_result`, `error` {severity, message}, `result` {status, error: {type, message}, stats: {total_tokens,
input_tokens, output_tokens, cached, input, duration_ms, tool_calls, models: {<name>: {total_tokens, input_tokens,
output_tokens, cached, input}}}}. Exit 0 ok, 1 error or API failure, 42 input error, 53 turn limit."""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.dirname(HERE)
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)
import common  # noqa: E402
from agents import base  # noqa: E402

PROMPT_ARG = "Follow the Loopster worker instructions given on standard input."
LIMIT_RE = re.compile(r"(?i)quota|RESOURCE_EXHAUSTED|\b429\b|rate limit")
EXIT_INPUT_ERROR = 42
EXIT_TURN_LIMIT = 53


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


def _tokens(stats):
    """types.ts StreamStats / ModelStreamStats -> the metrics token keys (`cached` + `input` = input_tokens)."""
    cached = _int(stats.get("cached"))
    inp = _int(stats.get("input")) if "input" in stats else max(0, _int(stats.get("input_tokens")) - cached)
    out = _int(stats.get("output_tokens"))
    total = _int(stats.get("total_tokens")) or inp + cached + out
    return {"input": inp, "output": out, "cache_read": cached, "cache_write": 0, "reasoning": 0, "total": total}


# Gemini CLI configuration.md: the system settings file (overridable by GEMINI_CLI_SYSTEM_SETTINGS_PATH)
SYSTEM_SETTINGS = ("/etc/gemini-cli/settings.json", "/Library/Application Support/GeminiCli/settings.json",
                   "C:\\ProgramData\\gemini-cli\\settings.json")


class Gemini(base.Agent):
    name = "gemini"
    kind = "gemini"
    efforts = base.EFFORT_SCALE
    default_bin = ("gemini",)
    config_env = "GEMINI_CLI_HOME"       # Gemini CLI docs: the CLI keeps its .gemini folder inside this one
    key_vars = ("GEMINI_API_KEY",)
    can_resume = False
    limit_re = LIMIT_RE
    caps = ("browser", "web", "mcp", "subagents", "images")
    settings_var = "GEMINI_CLI_SYSTEM_SETTINGS_PATH"
    system_settings_paths = SYSTEM_SETTINGS

    def efforts_for(self, model=""):
        """§ 21.2 (Gemini CLI generation-settings.md): Gemini 2.5 models take `thinkingBudget`, later ones
        `thinkingLevel` (MINIMAL LOW MEDIUM HIGH; Pro models only LOW and HIGH); no model has XHIGH yet."""
        m = (model or "").lower()
        if "2.5" in m:
            pro = "pro" in m
            return {"none": {"thinkingBudget": 128 if pro else 0}, "low": {"thinkingBudget": 1024},
                    "medium": {"thinkingBudget": 8192}, "high": {"thinkingBudget": 24576},
                    "xhigh": {"thinkingBudget": 32768 if pro else 24576}}
        levels = ("low", "high") if "pro" in m else ("none", "low", "medium", "high")
        word = {"none": "MINIMAL"}
        return {lv: {"thinkingLevel": word.get(lv, lv.upper())} for lv in levels}

    def settings_payload(self, value, model):
        return {"modelConfigs": {"overrides": [{"match": {"model": model}, "modelConfig": {
            "generateContentConfig": {"thinkingConfig": value}}}]}}

    def launch(self, req):
        argv = list(req.wrap) + self.bin(req) + ["-o", "stream-json", "--approval-mode", "yolo", "--skip-trust"]
        if req.model:
            argv += ["-m", req.model]
        argv += list(req.extra_args)
        argv += ["-p", PROMPT_ARG]
        la = base.Launch(argv=argv, env=dict(req.env), stdin=req.prompt_file, cwd=req.workdir or None)
        self.apply_settings_effort(req, la.env, la)
        return la

    def parse(self, raw):
        text, msg, msg_open = [], [], False
        r = base.Result(cost_source="none")
        result, seen = None, False

        def flush():
            if msg:
                text.append("".join(msg))
                msg.clear()

        for line in (raw or "").splitlines():
            obj = _json(line)
            if obj is None:
                if line.strip():
                    flush()
                    text.append(line)
                continue
            seen = True
            t = obj["type"]
            if t == "message" and obj.get("role") == "assistant":
                if not obj.get("delta"):
                    flush()
                msg.append(str(obj.get("content") or ""))
                continue
            flush()
            if t == "init":
                r.session_id = str(obj.get("session_id") or "")
            elif t == "error" and obj.get("message"):
                text.append(str(obj["message"]))
            elif t == "result":
                result = obj
                err = obj.get("error") or {}
                if err.get("message"):
                    text.append(str(err["message"]))
        flush()
        r.text = "\n".join(text) + "\n"
        if not seen:
            return r
        r.structured = True
        if result is not None:
            r.is_error = result.get("status") == "error"
            stats = result.get("stats") or {}
            r.tokens = _tokens(stats)
            r.per_model = {str(k): _tokens(v) for k, v in (stats.get("models") or {}).items() if isinstance(v, dict)}
            r.turns = 1
        else:
            r.is_error = True          # a stream cut off before its result event
        return r

    def limit(self, text, rc=0):
        """§ 6.3: quota / RESOURCE_EXHAUSTED / 429 / rate limit on the last 5 lines (error events and result.error
        land in the text); the reset from 'retry in …' / 'try again in …' when given, else None (the runner then
        waits LIMIT_FALLBACK_WAIT)."""
        if not common.usage_limit_hit(text, self.limit_re):
            return False, None
        return True, common.relative_reset_seconds("\n".join(common.last_lines(text)))

    def env_fault(self, text, rc=0):
        """Exit 42 (input error: bad invocation = a kit bug or a CLI change) and 127 (not installed) are faults of
        kind `agent`; exit 53 (turn limit) is not: the attempt ended without its marker (3.x no-progress path)."""
        if rc in (127, EXIT_INPUT_ERROR):
            return "agent"
        return None
