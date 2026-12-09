"""Adapter interface for coding agents as rungs (FEATURES § 6.2): Agent, LaunchRequest, Launch, Result.

An adapter turns one attempt (prompt file, model, effort, workdir, output file, resume id, sandbox mode) into an
argv list (never a shell string), reads the agent's raw output into the metrics schema of metrics.py
(`extract`), and recognises usage-limit messages. Python 3 standard library only."""
import os
import sys
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.dirname(HERE)
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)
import common  # noqa: E402

TOKEN_KEYS = ("input", "output", "cache_read", "cache_write", "reasoning", "total")
EFFORT_SCALE = common.EFFORT_SCALE      # FEATURES § 21.2: none low medium high xhigh, shared by every vendor
# Abilities a step may need (`caps:` key, § 21.4), declared per adapter; an agents.conf `caps =` replaces them.
CAPS = ("browser", "web", "mcp", "subagents", "images")
COST_SOURCES = ("reported", "priced", "local", "none")

# ---- credit and billing errors of API-key agents (4.11 S017) ------------------------------------------------------
# Each provider's documented "out of credits" text (samples and source pages in kit/web/tests/test_billing.py).
# Checked BEFORE the rate-limit pattern (cli.py limit), so a 402 is never waited out as a rate limit; never on a
# Claude rung, and none of these words is in Claude's own usage-limit texts.
import re  # noqa: E402

BILLING_RES = (
    ("openrouter", re.compile(r"insufficient credits|requires more credits", re.I)),
    ("openai", re.compile(r"insufficient_quota", re.I)),
    ("deepseek", re.compile(r"insufficient balance", re.I)),
    ("dashscope", re.compile(r"\barrearage\b|make sure your account is in good standing|"
                             r"account is not in good standing", re.I)),
    ("gemini", re.compile(r"requires billing to be enabled|\bbilling_disabled\b|enable billing on your project|"
                          r"billing (?:is )?not enabled", re.I)),
)
# OpenAI's message form; Gemini sends the same words on a per-minute quota (429 RESOURCE_EXHAUSTED, rate-limits page).
OPENAI_QUOTA_RE = re.compile(r"exceeded your current quota", re.I)
QUOTA_RATE_RE = re.compile(r"resource_exhausted|rate[- ]?limit|retry ?in|retrydelay|per (?:minute|day)", re.I)
BILLING_LINES = 20
SAMPLE_LINES = 20
SAMPLE_DIR = os.path.join(".state", "agent-errors")
_EXTRA_MASKS = (
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "***@***"),
    (re.compile(r"\b(org|proj|user|acct|account)[-_][A-Za-z0-9]{8,}\b", re.I), r"\1-***"),
    (re.compile(r"(?i)\b(project|account|org(?:anization)?|user)(\s*(?:id)?\s*[#:=/ ]\s*)[0-9][0-9-]{5,}"),
     r"\1\2***"),
    (re.compile(r"(?i)([?&](?:project|account|org|user)(?:_?id)?=)[^&\s\"']+"), r"\1***"),
)


def billing_hit(text):
    """The provider whose documented credit / billing error is on one of the last 20 lines of TEXT, else None."""
    for line in common.last_lines(text or "", BILLING_LINES):
        for prov, rx in BILLING_RES:
            if rx.search(line):
                return prov
        if OPENAI_QUOTA_RE.search(line) and not QUOTA_RATE_RE.search(line):
            return "openai"
    return None


def mask_sample(text, secrets=()):
    """TEXT with keys and tokens (activity.mask), e-mail addresses and account / project ids masked."""
    import activity
    text = activity.mask(text, secrets)
    for rx, rep in _EXTRA_MASKS:
        text = rx.sub(rep, text)
    return text


def capture_sample(loop_dir, agent, text, limit_re=None, secrets=()):
    """Keep the masked last 20 lines of a failed API-key attempt whose TEXT matched neither the billing nor the
    usage-limit pattern in <loop_dir>/.state/agent-errors/<agent>.txt: the first one per agent, never overwritten.
    Returns the path written, or None (nothing to keep, already kept, or not writable)."""
    lines = common.last_lines(text or "", SAMPLE_LINES)
    if not any(x.strip() for x in lines) or billing_hit(text):
        return None
    if common.usage_limit_hit(text, limit_re or common.USAGE_LIMIT_RE):
        return None
    name = re.sub(r"[^A-Za-z0-9._-]", "_", agent or "agent").lstrip(".") or "agent"
    d = os.path.join(loop_dir, SAMPLE_DIR)
    path = os.path.join(d, name + ".txt")
    if os.path.exists(path):
        return None
    body = mask_sample("\n".join(lines) + "\n", secrets)
    try:
        os.makedirs(d, mode=0o700, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError:
        return None
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(body)
    return path


@dataclass
class LaunchRequest:
    """One attempt. PROMPT_FILE holds the exact text to send (loopster/PROMPT.md plus the parallel tail, or the
    resume prompt). The runner's own extras ride along: BIN (the agent's command, e.g. the resolved `claude`),
    WRAP (sandbox wrapper prefix), EXTRA_ARGS (lean / turn-budget / sandbox flags, appended last), ENV (K=V for
    the worker), SKIP_PERMISSIONS (False when the sandbox mode drops it), STRUCTURED (python3 present: machine
    output), MODEL_SELECTION (LOOPSTER_MODEL_SELECTION, Claude only), PROMPT_ON ('argv' as runner.sh, 'stdin' as
    runner.ps1)."""
    prompt_file: str
    model: str = ""
    effort: str = ""
    workdir: str = "."
    out: str = ""
    resume: str = ""
    sandbox: str = "off"
    bin: list = field(default_factory=list)
    wrap: list = field(default_factory=list)
    extra_args: list = field(default_factory=list)
    env: dict = field(default_factory=dict)
    skip_permissions: bool = True
    structured: bool = True
    model_selection: bool = True
    prompt_on: str = "argv"
    settings_dir: str = ""     # § 21.2: the attempt's private folder for a per-attempt settings file ("" = none)


@dataclass
class Launch:
    argv: list
    env: dict = field(default_factory=dict)
    stdin: str = None
    cwd: str = None
    effort: object = None      # § 21.2: the scale level that really runs (None = no effort applied)
    notes: list = field(default_factory=list)   # `effort: …` log lines for the runner

    def to_dict(self):
        return {"argv": list(self.argv), "env": dict(self.env), "stdin": self.stdin, "cwd": self.cwd}


@dataclass
class Result:
    text: str = ""
    session_id: str = ""
    turns: int = 0
    is_error: bool = False
    tokens: dict = field(default_factory=lambda: {k: 0 for k in TOKEN_KEYS})
    per_model: dict = field(default_factory=dict)
    cost_usd: float = 0.0
    cost_source: str = "none"
    structured: bool = False          # a machine-readable final record was found (info `json=1`)
    extra_info: dict = field(default_factory=dict)

    def info(self, agent):
        """The `k=v` info lines of metrics.py extract, plus agent= and cost_source=."""
        out = {"json": "1" if self.structured else "0"}
        out.update(self.extra_info)
        if self.structured:
            out.update({
                "session_id": self.session_id or "",
                "is_error": "1" if self.is_error else "0",
                "num_turns": str(int(self.turns or 0)),
                "tokens_total": str(int(self.tokens.get("total") or 0)),
                "cost_usd": "%.6f" % float(self.cost_usd or 0.0),
            })
            if "usage_json" not in out:
                import json
                out["usage_json"] = json.dumps({"totals": self.tokens, "per_model": self.per_model},
                                               separators=(",", ":"))
        out["agent"] = agent
        out["cost_source"] = self.cost_source
        return out


class Agent:
    """Base adapter. Subclasses set NAME, KIND, EFFORTS, DEFAULT_BIN and implement launch/parse/limit."""
    name = "agent"
    kind = "custom"
    efforts = ()
    default_bin = ()
    can_resume = False
    # FEATURES § 20.3 accounts: the variable that points the agent at an account's folder ("" = the agent has
    # none, so an account of it has only key_env) and the variables an account's key_env is copied into
    config_env = ""
    key_vars = ()
    limit_re = common.USAGE_LIMIT_RE
    caps = ()
    # § 21.2 per-attempt system settings file (Gemini CLI, Qwen Code): the variable that points the CLI at it and
    # the CLI's default system settings paths (an existing one is never replaced: no effort is applied then)
    settings_var = ""
    system_settings_paths = ()

    def efforts_for(self, model=""):
        """{scale level: the agent's value} the agent supports for MODEL ({} = no efforts)."""
        return {}

    def translate_effort(self, level, model=""):
        """Scale LEVEL -> (value, level used, note). The value for LEVEL, else for the nearest supported level
        below it, else for the lowest supported level; note = the `effort:` log line when the level changed.
        No level, or an agent without efforts -> (None, None, ""). Raises ValueError off the scale (max, ultra)."""
        if not level:
            return None, None, ""
        if level not in EFFORT_SCALE:
            raise ValueError(f"effort {level!r} is not one of {' '.join(EFFORT_SCALE)}")
        sup = self.efforts_for(model or "")
        if not sup:
            return None, None, ""
        i = EFFORT_SCALE.index(level)
        below = [lv for lv in EFFORT_SCALE[:i + 1] if lv in sup]
        used = below[-1] if below else next(lv for lv in EFFORT_SCALE if lv in sup)
        note = "" if used == level else f"effort: {self.name}:{model} has no {level}; using {used}"
        return sup[used], used, note

    def settings_payload(self, value, model):
        """The per-attempt settings file content for effort VALUE (Gemini CLI, Qwen Code)."""
        return None

    def apply_settings_effort(self, req, env, launch):
        """§ 21.2: write the per-attempt settings file into REQ.settings_dir and point SETTINGS_VAR at it, unless the
        machine has a system settings file (the variable is set, or a default path exists): then no effort."""
        import json
        if not (req.effort and req.settings_dir and self.settings_var):
            return
        try:
            value, used, note = self.translate_effort(req.effort, req.model)
        except ValueError:
            return
        if note:
            launch.notes.append(note)
        if used is None:
            return
        if env.get(self.settings_var) or os.environ.get(self.settings_var) or \
                any(os.path.exists(p) for p in self.system_settings_paths):
            launch.notes.append(f"effort: {self.name}:{req.model} not applied (a system settings file exists)")
            return
        os.makedirs(req.settings_dir, exist_ok=True)
        path = os.path.join(req.settings_dir, self.name + ".json")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(self.settings_payload(value, req.model), f)
        env[self.settings_var] = path
        launch.effort = used

    def bin(self, req):
        return list(req.bin) if req.bin else list(self.default_bin)

    def launch(self, req):
        raise NotImplementedError

    def parse(self, raw):
        raise NotImplementedError

    def parse_rc(self, raw, rc=None):
        """parse() plus the exit code when known: a structured attempt that exited non-zero is an error."""
        r = self.parse(raw)
        if rc and r.structured:
            r.is_error = True
        return r

    def limit(self, text, rc=0):
        """(hit, reset_secs or None). Default: the 3.x Claude rules on the last 5 lines."""
        if not common.usage_limit_hit(text, self.limit_re):
            return False, None
        secs = common.limit_reset_seconds(text)
        if secs is None:
            secs = common.relative_reset_seconds("\n".join(common.last_lines(text)))
        return True, secs

    def env_fault(self, text, rc=0):
        return None

    def check(self, which=None, run=None):
        """{installed, version, signed_in, reason}; spends no tokens (`<bin> --version`)."""
        import shutil
        import subprocess
        which = which or shutil.which
        exe = self.default_bin[0] if self.default_bin else self.name
        path = which(exe)
        if not path:
            return {"installed": False, "version": "", "signed_in": None, "reason": f"{exe} not found on PATH"}
        try:
            run = run or subprocess.run
            p = run([path, "--version"], capture_output=True, text=True, timeout=20)
            ver = (p.stdout or p.stderr or "").strip().splitlines()[:1]
            ok = p.returncode == 0
        except (OSError, subprocess.SubprocessError) as e:
            return {"installed": True, "version": "", "signed_in": None, "reason": f"{exe} --version failed: {e}"}
        return {"installed": True, "version": ver[0] if ver else "", "signed_in": None,
                "reason": "" if ok else f"{exe} --version exited {p.returncode}"}


def read_prompt(path):
    """The prompt text as runner.sh's "$(cat file)": trailing newlines dropped."""
    with open(path, encoding="utf-8", newline="") as f:
        return f.read().rstrip("\n")
