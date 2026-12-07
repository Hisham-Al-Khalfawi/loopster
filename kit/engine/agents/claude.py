"""Claude Code adapter (FEATURES § 6.2, S008): the worker argv of run_loop.sh 3.x `run_worker`, extracted.

argv = [wrap…] [env K=V…] <claude> -p <prompt> [--dangerously-skip-permissions] [--resume <id>]
       [--output-format stream-json --verbose] [--model <m> [--effort <e>]] [extra args…]
with the prompt in argv (run_loop.sh) or, PROMPT_ON='stdin', on standard input (run_loop.ps1: `-p` without a
value). The bash runner keeps its own Claude path; this adapter is what run_loop.ps1 and the other-agent code
paths call, and kit/web/tests/test_agents.py pins it to the 3.x argv byte for byte."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.dirname(HERE)
LOOP = os.path.dirname(ENGINE)
for p in (ENGINE, LOOP):
    if p not in sys.path:
        sys.path.insert(0, p)
import common  # noqa: E402
from agents import base  # noqa: E402


class Claude(base.Agent):
    name = "claude"
    kind = "claude"
    efforts = common.CLAUDE_EFFORTS
    default_bin = ("claude",)
    config_env = "CLAUDE_CONFIG_DIR"
    key_vars = ("ANTHROPIC_API_KEY",)
    can_resume = True
    caps = ("browser", "web", "mcp", "subagents", "images")

    def efforts_for(self, model=""):
        """§ 21.2: `--effort` takes low medium high xhigh (max is never used); `none` has no off switch -> low."""
        return {lv: lv for lv in ("low", "medium", "high", "xhigh")}

    def launch(self, req):
        argv = list(req.wrap)
        if req.env:
            argv += ["env"] + [f"{k}={v}" for k, v in req.env.items()]
        argv += self.bin(req)
        argv.append("-p")
        stdin = None
        if req.prompt_on == "stdin":
            stdin = req.prompt_file
        else:
            argv.append(base.read_prompt(req.prompt_file))
        if req.skip_permissions:
            argv.append("--dangerously-skip-permissions")
        if req.resume:
            argv += ["--resume", req.resume]
        if req.structured:
            argv += ["--output-format", "stream-json", "--verbose"]
        if req.model_selection and req.model:
            argv += ["--model", req.model]
            if req.effort:
                argv += ["--effort", req.effort]
        argv += list(req.extra_args)
        return base.Launch(argv=argv, env={}, stdin=stdin, cwd=req.workdir or None)

    def parse(self, raw):
        """stream-json (or plain text) -> Result, with loop_metrics.py extract's rules."""
        import json
        import loop_metrics as lm
        text_parts, result_obj, result_at = [], None, None
        for line in (raw or "").splitlines():
            obj = lm._json_line(line)
            if obj is None:
                text_parts.append(line)
                continue
            if obj.get("type") == "result":
                result_obj, result_at = obj, len(text_parts)
        if result_obj is not None:
            res = result_obj.get("result")
            if isinstance(res, str) and res:
                text_parts.insert(result_at, res)
        r = base.Result(text="\n".join(text_parts).rstrip("\n") + "\n", cost_source="reported")
        if result_obj is None:
            return r
        tot, per_model = lm._usage_from_result(result_obj)
        r.structured = True
        r.session_id = result_obj.get("session_id") or ""
        r.is_error = bool(result_obj.get("is_error"))
        r.turns = int(result_obj.get("num_turns") or 0)
        r.cost_usd = float(result_obj.get("total_cost_usd") or 0.0)
        r.tokens = {"input": tot.get("input", 0), "output": tot.get("output", 0),
                    "cache_read": tot.get("cache_read", 0), "cache_write": tot.get("cache_write", 0),
                    "reasoning": tot.get("thinking", 0), "total": tot.get("total", 0)}
        r.per_model = per_model
        r.extra_info["usage_json"] = json.dumps({"totals": tot, "per_model": per_model}, separators=(",", ":"))
        return r

    def limit(self, text, rc=0):
        """3.x: the usage_limit_hit ERE on the last 5 lines; the reset from 'resets [at] <time> (<zone>)'."""
        if not common.usage_limit_hit(text):
            return False, None
        return True, common.limit_reset_seconds(text)

    def env_fault(self, text, rc=0):
        if rc == 127:
            return "agent"
        return None
