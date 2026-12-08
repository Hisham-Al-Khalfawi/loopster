"""Custom command adapter (FEATURES § 6.3 "Custom", S010): any agent CLI described by a section of the machine
file `<kit home>/agents.conf` (never a repository file).

    [local]
    type    = custom
    command = opencode run -m ollama/{model} --file {prompt_file} --auto "Follow the Loopster worker instructions in the attached file."
    stdin   = none                        # none | prompt (the prompt file on standard input)
    output  = text                        # text | jsonl | json
    tokens  = regex:(?P<total>[0-9]+) tokens        # or jsonpath:$.usage.total_tokens
    limit   = regex:(?i)rate limit|quota exceeded|\\b429\\b
    reset   = regex:(?i)try again in (?P<secs>[0-9]+)s
    efforts = none                        # or a list, e.g. low medium high
    cost    = local                       # none (default) | local | priced
    version = opencode --version          # check(); default `<first word of command> --version`

Optional for json/jsonl output: `text = jsonpath:<path>` (the agent's messages; default the raw output) and
`session = jsonpath:<path>` (the session id).

Rules (§ 6.3): `command` is split ONCE with POSIX `shlex.split` (on Windows too); the placeholders `{prompt_file}`,
`{model}`, `{effort}`, `{workdir}`, `{out_file}` are then filled inside single argv elements in one pass, so a value
with spaces, `;`, `$(…)`, backticks or a leading `--` stays one argument and is never evaluated or re-expanded.
No shell is used. `model` and `effort` must match `^[A-Za-z0-9._:/@+-]{1,100}$`; the paths are the runner's own.
Unknown `{…}` stay as written. The runner's wrapper goes in front, its extra arguments last.

Parsing: `tokens = regex:<pattern>` reads the named groups input, output, cache_read, cache_write, reasoning and
total from the LAST match in the output (total = the sum of the others when it has no group); `tokens =
jsonpath:<path>` reads total, or `jsonpath:input=<path> output=<path> …` several keys, from the last JSON value
(json) or the last JSON line (jsonl) where the path exists. JSON path subset: `$`, `.key`, `['key']`, `[n]`
(negative n counts from the end). An attempt counts as structured (metrics `json=1`) when tokens were read, or, for
json/jsonl output, when any JSON was read. Limits: `limit` on the last 5 lines (default: usage limit, rate limit,
too many requests, 429, quota); the reset from the `reset` regex group `secs`, `mins` or `hours`, else the shared
"try again in …" parser."""
import json
import os
import re
import shlex
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.dirname(HERE)
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)
import common  # noqa: E402
from agents import base  # noqa: E402

PLACEHOLDER_RE = re.compile(r"\{(prompt_file|model|effort|workdir|out_file)\}")
VALUE_RE = re.compile(r"^[A-Za-z0-9._:/@+][A-Za-z0-9._:/@+-]{0,99}\Z")   # no leading '-': never a flag
DEFAULT_LIMIT_RE = re.compile(r"(?i)usage limit|rate limit|too many requests|\b429\b|quota")
PATH_STEP_RE = re.compile(r"\.([A-Za-z_][A-Za-z0-9_-]*)|\[(-?[0-9]+)\]|\[(?:'([^']*)'|\"([^\"]*)\")\]")
STDIN = ("none", "prompt")
OUTPUTS = ("text", "jsonl", "json")
COSTS = ("none", "local", "priced")


class ConfError(ValueError):
    pass


def compile_path(path):
    """'$.a.b[0]['c d']' -> ['a', 'b', 0, 'c d']. Raises ConfError for anything else."""
    path = path.strip()
    if not path.startswith("$"):
        raise ConfError(f"JSON path {path!r} must start with $")
    steps, pos = [], 1
    while pos < len(path):
        m = PATH_STEP_RE.match(path, pos)
        if not m:
            raise ConfError(f"JSON path {path!r}: cannot read from {path[pos:]!r}")
        key, idx, sq, dq = m.groups()
        steps.append(int(idx) if idx is not None else (key if key is not None else (sq if sq is not None else dq)))
        pos = m.end()
    return steps


def walk(obj, steps):
    """The value at STEPS in OBJ, or raise LookupError."""
    for s in steps:
        if isinstance(s, int):
            if not isinstance(obj, list):
                raise LookupError(s)
            obj = obj[s]
        else:
            if not isinstance(obj, dict) or s not in obj:
                raise LookupError(s)
            obj = obj[s]
    return obj


def _regex(spec, what):
    try:
        return re.compile(spec)
    except re.error as e:
        raise ConfError(f"{what} regex {spec!r}: {e}")


def _int(v):
    try:
        return max(0, int(float(v)))
    except (TypeError, ValueError):
        return None


def _jsonpath_map(spec, what, default_key):
    """'$.a' -> {default_key: steps}; 'input=$.a output=$.b' -> {input: …, output: …}."""
    out = {}
    for part in spec.split():
        key, sep, path = part.partition("=")
        if not sep:
            key, path = default_key, part
        if default_key == "total" and key not in base.TOKEN_KEYS:
            raise ConfError(f"{what}: {key!r} is not one of {', '.join(base.TOKEN_KEYS)}")
        out[key] = compile_path(path)
    if not out:
        raise ConfError(f"{what}: empty JSON path")
    return out


def _spec(sec, key, kinds):
    raw = (sec.get(key) or "").strip()
    if not raw:
        return None, None
    kind, sep, rest = raw.partition(":")
    if not sep or kind not in kinds:
        raise ConfError(f"{key} = {raw!r}: expected {' or '.join(k + ':…' for k in kinds)}")
    return kind, rest


class Custom(base.Agent):
    kind = "custom"
    can_resume = False

    def __init__(self, name, sec, efforts=()):
        self.name = name
        self.efforts = tuple(efforts)
        cmd = sec.get("command", "").strip()
        if not cmd:
            raise ConfError("a custom agent needs `command =`")
        try:
            self.template = shlex.split(cmd, posix=True)
        except ValueError as e:
            raise ConfError(f"command: {e}")
        self.default_bin = (self.template[0],)
        self.stdin = sec.get("stdin", "none")
        self.output = sec.get("output", "text")
        self.cost = sec.get("cost", "none")
        for key, val, allowed in (("stdin", self.stdin, STDIN), ("output", self.output, OUTPUTS),
                                  ("cost", self.cost, COSTS)):
            if val not in allowed:
                raise ConfError(f"{key} = {val!r}: expected one of {', '.join(allowed)}")
        kind, rest = _spec(sec, "tokens", ("regex", "jsonpath"))
        self.tokens_re = _regex(rest, "tokens") if kind == "regex" else None
        self.tokens_path = _jsonpath_map(rest, "tokens", "total") if kind == "jsonpath" else None
        if self.tokens_path and self.output == "text":
            raise ConfError("tokens = jsonpath:… needs output = json or jsonl")
        self.text_path = self._path(sec, "text")
        self.session_path = self._path(sec, "session")
        kind, rest = _spec(sec, "limit", ("regex",))
        self.limit_re = _regex(rest, "limit") if kind else DEFAULT_LIMIT_RE
        kind, rest = _spec(sec, "reset", ("regex",))
        self.reset_re = _regex(rest, "reset") if kind else None
        try:
            self.version_argv = shlex.split(sec["version"]) if sec.get("version") else [self.template[0], "--version"]
        except ValueError as e:
            raise ConfError(f"version: {e}")

    def _path(self, sec, key):
        kind, rest = _spec(sec, key, ("jsonpath",))
        return compile_path(rest) if kind else None

    # ---- launch ---------------------------------------------------------------------------------------------
    def efforts_for(self, model=""):
        """§ 21.2: the `{effort}` placeholder gets the scale word when `efforts =` lists it."""
        return {lv: lv for lv in base.EFFORT_SCALE if lv in self.efforts}

    def launch(self, req):
        import agents
        for what, val in (("model", req.model), ("effort", req.effort)):
            if val and not VALUE_RE.match(val):
                raise agents.AgentError(f"agent {self.name!r}: {what} {val!r} does not match {VALUE_RE.pattern}")
        values = {"prompt_file": req.prompt_file or "", "model": req.model or "", "effort": req.effort or "",
                  "workdir": req.workdir or "", "out_file": req.out or ""}
        argv = [PLACEHOLDER_RE.sub(lambda m: values[m.group(1)], word) for word in self.template]
        argv = list(req.wrap) + argv + list(req.extra_args)
        stdin = req.prompt_file if self.stdin == "prompt" else None
        return base.Launch(argv=argv, env=dict(req.env), stdin=stdin, cwd=req.workdir or None)

    # ---- parse ----------------------------------------------------------------------------------------------
    def _objects(self, raw):
        """(JSON values in output order, non-JSON lines)."""
        if self.output == "json":
            try:
                return [json.loads(raw)], []
            except ValueError:
                return [], [l for l in raw.splitlines() if l.strip()]
        objs, other = [], []
        for line in raw.splitlines():
            s = line.strip()
            if s[:1] in ("{", "["):
                try:
                    objs.append(json.loads(s))
                    continue
                except ValueError:
                    pass
            if s:
                other.append(line)
        return objs, other

    def parse(self, raw):
        raw = raw or ""
        r = base.Result(cost_source=self.cost)
        tokens = {}
        if self.output == "text":
            r.text = raw
            if self.tokens_re:
                last = None
                for last in self.tokens_re.finditer(raw):
                    pass
                if last is not None:
                    tokens = {k: _int(v) for k, v in last.groupdict().items() if k in base.TOKEN_KEYS}
        else:
            objs, other = self._objects(raw)
            if self.text_path is not None:
                texts = []
                for o in objs:
                    try:
                        v = walk(o, self.text_path)
                    except (LookupError, IndexError):
                        continue
                    if isinstance(v, str):
                        texts.append(v)
                r.text = "\n".join(texts + other)
            else:
                r.text = raw
            for key, steps in (self.tokens_path or {}).items():
                for o in reversed(objs):
                    try:
                        val = _int(walk(o, steps))
                    except (LookupError, IndexError):
                        continue
                    if val is not None:
                        tokens[key] = val
                        break
            if self.session_path is not None:
                for o in objs:
                    try:
                        v = walk(o, self.session_path)
                    except (LookupError, IndexError):
                        continue
                    if isinstance(v, (str, int)) and str(v):
                        r.session_id = str(v)
                        break
            r.structured = bool(objs)
        tokens = {k: v for k, v in tokens.items() if v is not None}
        if tokens:
            r.structured = True
            t = {k: 0 for k in base.TOKEN_KEYS}
            t.update(tokens)
            if "total" not in tokens:
                t["total"] = sum(t[k] for k in ("input", "output", "cache_read", "cache_write"))
            r.tokens = t
            r.turns = 1
        elif r.structured:
            r.turns = 1
        if not r.text.endswith("\n"):
            r.text += "\n"
        return r

    # ---- limits, faults, check ------------------------------------------------------------------------------
    def limit(self, text, rc=0):
        if not common.usage_limit_hit(text, self.limit_re):
            return False, None
        tail = "\n".join(common.last_lines(text))
        if self.reset_re:
            m = None
            for m in self.reset_re.finditer(tail):
                pass
            if m is not None:
                g = m.groupdict()
                for key, mult in (("secs", 1), ("mins", 60), ("hours", 3600)):
                    if g.get(key) and _int(g[key]) is not None:
                        return True, min(_int(g[key]) * mult, common.LIMIT_CAP_SECS)
        return True, common.relative_reset_seconds(tail)

    def env_fault(self, text, rc=0):
        return "agent" if rc == 127 else None

    def check(self, which=None, run=None):
        import shutil
        import subprocess
        which = which or shutil.which
        exe = self.version_argv[0]
        path = which(exe)
        if not path:
            return {"installed": False, "version": "", "signed_in": None, "reason": f"{exe} not found on PATH"}
        try:
            run = run or subprocess.run
            p = run([path] + self.version_argv[1:], capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.SubprocessError) as e:
            return {"installed": True, "version": "", "signed_in": None, "reason": f"{exe} version check failed: {e}"}
        ver = (p.stdout or p.stderr or "").strip().splitlines()[:1]
        return {"installed": True, "version": ver[0] if ver else "", "signed_in": None,
                "reason": "" if p.returncode == 0 else f"{' '.join(self.version_argv)} exited {p.returncode}"}
