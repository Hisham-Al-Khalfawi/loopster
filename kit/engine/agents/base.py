"""Adapter interface for coding agents as rungs (FEATURES § 6.2): Agent, LaunchRequest, Launch, Result.

An adapter turns one attempt (prompt file, model, effort, workdir, output file, resume id, sandbox mode) into an
argv list (never a shell string), reads the agent's raw output into the metrics schema of loop_metrics.py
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
COST_SOURCES = ("reported", "priced", "local", "none")


@dataclass
class LaunchRequest:
    """One attempt. PROMPT_FILE holds the exact text to send (loop/PROMPT.md plus the parallel tail, or the
    resume prompt). The runner's own extras ride along: BIN (the agent's command, e.g. the resolved `claude`),
    WRAP (sandbox wrapper prefix), EXTRA_ARGS (lean / turn-budget / sandbox flags, appended last), ENV (K=V for
    the worker), SKIP_PERMISSIONS (False when the sandbox mode drops it), STRUCTURED (python3 present: machine
    output), MODEL_SELECTION (LOOP_MODEL_SELECTION, Claude only), PROMPT_ON ('argv' as run_loop.sh, 'stdin' as
    run_loop.ps1)."""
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


@dataclass
class Launch:
    argv: list
    env: dict = field(default_factory=dict)
    stdin: str = None
    cwd: str = None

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
        """The `k=v` info lines of loop_metrics.py extract, plus agent= and cost_source=."""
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
    limit_re = common.USAGE_LIMIT_RE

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
    """The prompt text as run_loop.sh's "$(cat file)": trailing newlines dropped."""
    with open(path, encoding="utf-8", newline="") as f:
        return f.read().rstrip("\n")
