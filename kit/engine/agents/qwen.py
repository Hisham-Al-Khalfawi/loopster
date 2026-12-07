"""Qwen Code adapter (FEATURES § 20.5, S006). Checked against Qwen Code 0.29.6 (npm `@qwen-code/qwen-code`,
2026-12-07; the qwen command was not installed here, so the packaged CLI was read): its option table (`-p/--prompt`
"Appended to input on stdin (if any)", `-m/--model`, `--approval-mode plan|default|auto-edit|auto|yolo|bubble`,
`-o/--output-format text|json|stream-json`, `--auth-type openai|openai-responses|anthropic|qwen-oauth|…`), its
stream-json output adapter and its auth environment mapping (`openai`: OPENAI_API_KEY, OPENAI_BASE_URL,
OPENAI_MODEL; QWEN_HOME = the folder that replaces ~/.qwen).

argv = [wrap…] <qwen> -o stream-json --approval-mode yolo [--auth-type openai] [-m <model>] [extra args…] -p <fixed>
with the prompt on standard input (the CLI appends `-p` to the stdin input) and cwd = workdir. An agents.conf
section of `type = qwen` with `base_url` runs Qwen Code in its OpenAI-compatible mode: `--auth-type openai` and,
in the worker's environment only, OPENAI_BASE_URL = base_url and OPENAI_MODEL = the rung's model; the key comes
from the section's `key_env` NAME, copied into OPENAI_API_KEY by the runner (accounts.launch_env, § 20.3 rule):
a key value never passes through this module, argv or a file. A local server (http://localhost…) without
`key_env` gets the placeholder key LOCAL_KEY (`placeholder_key`, set by accounts.launch_env), because Qwen Code
refuses to start without a key. Efforts (FEATURES § 21.2): the shared scale, applied through a per-attempt
system settings file `model.generationConfig.reasoning` when the runner gives a settings folder.

Output (`-o stream-json`): Claude-Code-style JSON Lines, not Gemini CLI's: `system` {subtype: init, session_id,
model, qwen_code_version}, `assistant` {message: {model, content: [text | thinking | tool_use blocks], usage}},
`user` (tool results), `result` {subtype, session_id, is_error, num_turns, result (success), error: {message}
(error), usage: {input_tokens (prompt tokens, cached included), output_tokens, cache_read_input_tokens,
total_tokens}}. No cost. Exit codes as Gemini CLI's (41 auth, 42 input, 44 sandbox, 52 config, 53 turn limit), so
the limit and environment-fault rules are Gemini's (inherited, not copied); the token rule is Gemini's `_tokens`."""
import os
import re
import sys
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.dirname(HERE)
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)
from agents import base, gemini  # noqa: E402

PROMPT_ARG = gemini.PROMPT_ARG
LOCAL_KEY = "local-no-key"          # not a secret: a local OpenAI-compatible server ignores it
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
NAME_RE = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}\Z")
PROVIDER_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}\Z")


def check_base_url(url):
    """'' or a valid endpoint: https:// for any host, http:// only for localhost / 127.0.0.1 / ::1 (a key never goes
    over plain HTTP to another machine); no user:password@ part, no spaces. Raises ValueError."""
    url = (url or "").strip()
    if not url:
        return ""
    if re.search(r"\s", url):
        raise ValueError(f"base_url {url!r}: no spaces")
    try:
        u = urlsplit(url)
        host = u.hostname or ""
        u.port  # noqa: B018  (raises ValueError on a bad port)
    except ValueError as e:
        raise ValueError(f"base_url {url!r}: {e}")
    if u.scheme not in ("https", "http") or not host:
        raise ValueError(f"base_url {url!r}: expected https://<host>/… (http:// only for localhost)")
    if u.username is not None or u.password is not None:
        raise ValueError(f"base_url {url!r}: no user or password in the address (use key_env)")
    if u.scheme == "http" and host not in LOCAL_HOSTS:
        raise ValueError(f"base_url {url!r}: http:// only for localhost, 127.0.0.1 or ::1; use https://")
    return url


def is_local(url):
    try:
        return bool(url) and (urlsplit(url).hostname or "") in LOCAL_HOSTS
    except ValueError:
        return False


class Qwen(gemini.Gemini):
    name = "qwen"
    kind = "qwen"
    efforts = base.EFFORT_SCALE
    default_bin = ("qwen",)
    config_env = "QWEN_HOME"             # Qwen Code: the folder used instead of ~/.qwen
    key_vars = ("OPENAI_API_KEY",)       # OpenAI-compatible mode reads its key from this variable
    can_resume = False
    caps = ("web", "mcp", "subagents")
    settings_var = "QWEN_CODE_SYSTEM_SETTINGS_PATH"
    system_settings_paths = ("/etc/qwen-code/settings.json", "/Library/Application Support/QwenCode/settings.json",
                             "C:\\ProgramData\\qwen-code\\settings.json")

    def efforts_for(self, model=""):
        """§ 21.2 (Qwen Code model-providers.md "Reasoning / thinking configuration"): `reasoning` = {"effort": e}
        (Qwen Code maps it per provider) or false = thinking off; a local server gets no effort."""
        if is_local(self.base_url):
            return {}
        out = {lv: {"effort": lv} for lv in base.EFFORT_SCALE[1:]}
        out["none"] = False
        return out

    def settings_payload(self, value, model):
        return {"model": {"generationConfig": {"reasoning": value}}}

    def __init__(self, sec=None):
        sec = sec or {}
        self.provider = (sec.get("provider") or "qwen").strip()
        if not PROVIDER_RE.match(self.provider):
            raise ValueError(f"provider {self.provider!r}: lower-case letters, digits and -")
        self.base_url = check_base_url(sec.get("base_url", ""))
        self.key_env = (sec.get("key_env") or "").strip()
        if self.key_env and not NAME_RE.match(self.key_env):
            raise ValueError(f"key_env {self.key_env!r}: the NAME of a variable (A-Z, 0-9, _), never a key")
        # accounts.launch_env puts it in the worker's environment (before any copied key, so an account's wins)
        self.placeholder_key = LOCAL_KEY if (not self.key_env and is_local(self.base_url)) else ""

    def launch(self, req):
        argv = list(req.wrap) + self.bin(req) + ["-o", "stream-json", "--approval-mode", "yolo"]
        env = dict(req.env)
        if self.base_url:
            argv += ["--auth-type", "openai"]
            env["OPENAI_BASE_URL"] = self.base_url
            if req.model:
                env["OPENAI_MODEL"] = req.model
        if req.model:
            argv += ["-m", req.model]
        argv += list(req.extra_args)
        argv += ["-p", PROMPT_ARG]
        la = base.Launch(argv=argv, env=env, stdin=req.prompt_file, cwd=req.workdir or None)
        self.apply_settings_effort(req, la.env, la)
        return la

    def parse(self, raw):
        text, said = [], False
        r = base.Result(cost_source="none")
        result, seen, model = None, False, ""
        for line in (raw or "").splitlines():
            obj = gemini._json(line)
            if obj is None:
                if line.strip():
                    text.append(line)
                continue
            seen = True
            t = obj["type"]
            if t == "system" and obj.get("subtype") == "init":
                r.session_id = str(obj.get("session_id") or "")
                model = str(obj.get("model") or model)
            elif t == "assistant":
                msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
                model = str(msg.get("model") or model)
                for b in msg.get("content") or []:
                    if isinstance(b, dict) and b.get("type") == "text" and b.get("text"):
                        text.append(str(b["text"]))
                        said = True
            elif t == "result":
                result = obj
                err = obj.get("error") if isinstance(obj.get("error"), dict) else {}
                if err.get("message"):
                    text.append(str(err["message"]))
                elif not said and isinstance(obj.get("result"), str) and obj["result"]:
                    text.append(obj["result"])
        r.text = "\n".join(text) + "\n"
        if not seen:
            return r
        r.structured = True
        if result is None:
            r.is_error = True          # a stream cut off before its result event
            return r
        r.session_id = str(result.get("session_id") or r.session_id)
        r.is_error = bool(result.get("is_error"))
        u = result.get("usage") if isinstance(result.get("usage"), dict) else {}
        r.tokens = gemini._tokens({"cached": u.get("cache_read_input_tokens"), "input_tokens": u.get("input_tokens"),
                                   "output_tokens": u.get("output_tokens"), "total_tokens": u.get("total_tokens")})
        r.per_model = {model: dict(r.tokens)} if model else {}
        r.turns = gemini._int(result.get("num_turns")) or 1
        return r
