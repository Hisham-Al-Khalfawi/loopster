"""Script entry of the agent adapters for the runners (FEATURES § 6.2, § 0.2 contract).

  python3 -B loopster/engine/agents/cli.py launch --agent <a> --model <m> --effort <e> --prompt-file <f>
          --workdir <d> --out <o> [--resume <id>] [--sandbox <mode>] [--bin=<cmd>]… [--wrap=<w>]… [--arg=<x>]…
          [--env K=V]… [--no-skip] [--no-structured] [--no-model-selection] [--prompt-on argv|stdin]
          [--settings-dir <d>] [--notes-file <f>] --json|--nul
      JSON = {argv, env, stdin, cwd, effort, notes}: effort = the level that really runs (null = none applied),
      notes = the adapter's `effort: …` log lines (§ 21.2). --notes-file writes the notes, one per line (an empty
      file when none), for the bash runner, whose --nul output keeps its field layout.
  python3 -B loopster/engine/agents/cli.py parse --agent <a> --raw <out> --txt <txt> --info <info> [--rc <n>] [--json]
  python3 -B loopster/engine/agents/cli.py limit --agent <a> --txt <txt> [--rc <n>] --json
      -> {hit, reset_secs[, billing]}: billing = the provider whose credit / billing error ended the attempt (4.11
      S017, checked first: then hit is false); absent for none and on a Claude rung.
  python3 -B loopster/engine/agents/cli.py sample --agent <a> --txt <txt> --loop <loopster dir> [--rc <n>] --json
      -> {kept}: the masked last 20 lines of a failure that matched neither pattern, kept once per agent in
      <loop>/.state/agent-errors/<agent>.txt (path, or null: matched, already kept, or a Claude rung).
  python3 -B loopster/engine/agents/cli.py check --agent <a> --json
  python3 -B loopster/engine/agents/cli.py rung <rung> --json          -> {agent, model, effort}

Values that start with `-` need the `--opt=value` form (argparse).
Exit codes: 0 ok, 1 check failed (check: agent not ready), 2 usage error (unknown agent, bad rung), 4 internal."""
import argparse
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.dirname(HERE)
LOOP = os.path.dirname(ENGINE)
for p in (ENGINE, LOOP):
    if p not in sys.path:
        sys.path.insert(0, p)
import common  # noqa: E402
import agents  # noqa: E402
from agents import base  # noqa: E402


def _parser():
    ap = argparse.ArgumentParser(prog="agents/cli.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    la = sub.add_parser("launch")
    la.add_argument("--agent", required=True)
    la.add_argument("--model", default="")
    la.add_argument("--effort", default="")
    la.add_argument("--prompt-file", required=True)
    la.add_argument("--workdir", default=".")
    la.add_argument("--out", default="")
    la.add_argument("--resume", default="")
    la.add_argument("--sandbox", default="off")
    la.add_argument("--bin", action="append", default=[])
    la.add_argument("--wrap", action="append", default=[])
    la.add_argument("--arg", action="append", default=[])
    la.add_argument("--env", action="append", default=[])
    la.add_argument("--no-skip", action="store_true")
    la.add_argument("--no-structured", action="store_true")
    la.add_argument("--no-model-selection", action="store_true")
    la.add_argument("--prompt-on", choices=("argv", "stdin"), default="argv")
    la.add_argument("--settings-dir", default="")   # § 21.2: the attempt's folder for a per-attempt settings file
    la.add_argument("--notes-file", default="")    # S016b: Launch.notes, one per line (the bash runner logs them)
    la.add_argument("--nul", action="store_true")   # bash runner: stdin, cwd, env count, K=V…, argv…, NUL-ended
    pa = sub.add_parser("parse")
    pa.add_argument("--agent", required=True)
    pa.add_argument("--raw", required=True)
    pa.add_argument("--txt", required=True)
    pa.add_argument("--info", required=True)
    pa.add_argument("--rc", type=int, default=None)
    li = sub.add_parser("limit")
    li.add_argument("--agent", required=True)
    li.add_argument("--txt", required=True)
    li.add_argument("--rc", type=int, default=0)
    sa = sub.add_parser("sample")
    sa.add_argument("--agent", required=True)
    sa.add_argument("--txt", required=True)
    sa.add_argument("--loop", required=True)
    sa.add_argument("--rc", type=int, default=0)
    ch = sub.add_parser("check")
    ch.add_argument("--agent", required=True)
    ru = sub.add_parser("rung")
    ru.add_argument("rung")
    for p in (la, pa, li, sa, ch, ru):
        p.add_argument("--json", action="store_true")
    return ap


def _env_secrets():
    """Values of this environment's key-like variables (at least 6 characters), masked in a kept sample."""
    import re
    rx = re.compile(r"(?i)key|token|secret|passw")
    return tuple(v for k, v in os.environ.items() if rx.search(k) and len(v) >= 6)


def _write_kv(path, info):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for k, v in info.items():
            f.write("%s=%s\n" % (k, str(v).replace("\n", " ")))


def run(argv, out=None):
    try:
        a = _parser().parse_args(argv)
    except SystemExit as e:
        return common.USAGE if e.code else common.OK
    try:
        if a.cmd == "rung":
            ag, model, effort = agents.parse_rung(a.rung)
            common.emit({"agent": ag, "model": model, "effort": effort}, a.json, f"{ag} {model} {effort}", out)
            return common.OK
        adapter = agents.get(a.agent)
    except agents.AgentError as e:
        common.emit({"ok": False, "reason": str(e)}, True, out=out)
        return common.USAGE
    if a.cmd == "launch":
        env = {}
        for kv in a.env:
            k, sep, v = kv.partition("=")
            if not sep or not k:
                common.emit({"ok": False, "reason": f"--env {kv!r}: K=V expected"}, True, out=out)
                return common.USAGE
            env[k] = v
        req = base.LaunchRequest(prompt_file=a.prompt_file, model=a.model, effort=a.effort, workdir=a.workdir,
                                 out=a.out, resume=a.resume, sandbox=a.sandbox, bin=a.bin, wrap=a.wrap,
                                 extra_args=a.arg, env=env, skip_permissions=not a.no_skip,
                                 structured=not a.no_structured, model_selection=not a.no_model_selection,
                                 prompt_on=a.prompt_on, settings_dir=a.settings_dir)
        try:
            launch = adapter.launch(req)
        except agents.AgentError as e:
            common.emit({"ok": False, "reason": str(e)}, True, out=out)
            return common.USAGE
        if a.notes_file:
            with open(a.notes_file, "w", encoding="utf-8", newline="\n") as f:
                f.write("".join(n.replace("\n", " ") + "\n" for n in launch.notes))
        if a.nul:
            d = launch.to_dict()
            fields = [d["stdin"] or "", d["cwd"] or "", str(len(d["env"]))]
            fields += [f"{k}={v}" for k, v in d["env"].items()] + d["argv"]
            if any("\0" in f for f in fields):
                common.emit({"ok": False, "reason": "a launch field holds a NUL byte"}, True, out=out)
                return common.USAGE
            o = out or sys.stdout
            o.write("".join(f + "\0" for f in fields))
            o.flush()
            return common.OK
        common.emit(dict(launch.to_dict(), effort=launch.effort, notes=list(launch.notes)), True, out=out)
        return common.OK
    if a.cmd == "parse":
        if adapter.kind == "claude":
            import metrics as lm           # the 3.x extract, byte for byte, plus the two agent keys
            lm.cmd_extract(a.raw, a.txt, a.info)
            with open(a.info, "a", encoding="utf-8", newline="\n") as f:
                f.write("agent=%s\ncost_source=reported\n" % adapter.name)
        else:
            with open(a.raw, encoding="utf-8", errors="replace") as f:
                res = adapter.parse_rc(f.read(), a.rc)
            with open(a.txt, "w", encoding="utf-8", newline="\n") as f:
                f.write(res.text if res.text.endswith("\n") else res.text + "\n")
            _write_kv(a.info, res.info(adapter.name))
        common.emit({"ok": True, "txt": a.txt, "info": a.info}, a.json, "ok", out)
        return common.OK
    if a.cmd in ("limit", "sample"):
        try:
            with open(a.txt, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            text = ""
        bill = None if adapter.kind == "claude" else base.billing_hit(text)
        if a.cmd == "limit":
            hit, secs = (False, None) if bill else adapter.limit(text, a.rc)
            common.emit(dict({"hit": bool(hit), "reset_secs": secs}, **({"billing": bill} if bill else {})), True,
                        out=out)
            return common.OK
        kept = None
        if adapter.kind != "claude" and not bill and not adapter.limit(text, a.rc)[0]:
            kept = base.capture_sample(a.loop, adapter.name, text, limit_re=None, secrets=_env_secrets())
        common.emit({"kept": kept}, True, out=out)
        return common.OK
    if a.cmd == "check":
        r = adapter.check()
        common.emit(r, True, out=out)
        return common.OK if r.get("installed") and not r.get("reason") else common.FAILED
    return common.USAGE


def main(argv=None):
    try:
        return run(sys.argv[1:] if argv is None else argv)
    except Exception as e:  # noqa: BLE001 — § 0.2: a crash is exit 4 with one JSON line
        common.emit({"ok": False, "reason": f"internal error: {e}"}, True)
        return common.INTERNAL


if __name__ == "__main__":
    sys.exit(main())
