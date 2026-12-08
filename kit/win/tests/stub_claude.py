#!/usr/bin/env python3
"""Stand-in for `claude -p` in the PowerShell tests (WINDOWS.md 6.1).

Python, so it behaves the same under pwsh on Linux and on Windows CI. It never
calls the network. Driven by a JSON scenario file named in STUB_CLAUDE_SCENARIO (unset: the
scen.json beside the repository, for runners started through CIM on Windows):

  {"attempts": [ {<attempt>}, ... ]}   or a single {<attempt>} object.

Attempt N (1-based, counted in "<scenario>.count") uses attempts[N-1]; the last
entry repeats. Keys of an attempt (all optional):

  expect_stdin   path; stdin must equal this file byte for byte, else exit 97
  log            path; appends one line per run: argv as <a><b>... (default
                 "<scenario>.args")
  env            list of variable names; appends "NAME=value|unset ..." to
                 "<scenario>.env"
  session_id     default "sess-stub-<pid>"
  text           result text before the marker (default "did it")
  marker         printed as the last result line; "{step}" = first unchecked
                 step id in loopster/TASKS.md (e.g. "STEP_DONE {step}")
  tick           true: tick that step, append a DONE entry to
                 loopster/PROGRESS.md and commit both (cwd = repository root)
  mark           with tick: the box written instead of "x" (e.g. "~", S035b)
  also_tick      with tick: list of other step ids ticked [x] in the same commit
  is_error       result is_error flag (default false)
  stdout_tail    extra plain lines printed after the result event
  stderr         text written to stderr
  sleep          seconds to sleep before the result (safety-cap tests)
  child_sleep    start a child process sleeping this many seconds and write
                 its pid to "<scenario>.child" (process-tree kill tests)
  exit           exit code (default 0)
  save_note      true: append loopster/.state/resume-note (or "none") and a line
                 "===" to "<scenario>.notes" (resume-note tests)
  write          {path: text}: write these files (repository-relative)
  turn_budget    text written to loopster/.state/turn-budget (the hook's state)
  progress       status (WAITING, CONTINUE, ENV_FAULT, INCOMPLETE ...): append
                 "### <step> \u2014 <status> \u2014 <date>" to loopster/PROGRESS.md
  probe          with progress: a "- Probe: `<probe>`" line in the entry
  commit         true: commit loopster/PROGRESS.md only (a handoff; no tick)

`claude --version` (sandbox.py check) prints STUB_CLAUDE_VERSION (default 2.1.400).
`claude plugin list --json` (lean workers) prints STUB_CLAUDE_PLUGINS (default
"[]"), appends one line to "<scenario>.plugins" and does not count an attempt.
"""
import json
import os
import re
import subprocess
import sys
import time


def first_unchecked(tasks):
    try:
        with open(tasks, encoding="utf-8") as f:
            for line in f:
                m = re.match(r"^- \[ \] \*\*([^*]+)\*\*", line)
                if m:
                    return m.group(1)
    except OSError:
        pass
    return ""


def tick(step, mark="x", also=()):
    tasks = os.path.join("loopster", "TASKS.md")
    with open(tasks, encoding="utf-8", newline="") as f:
        text = f.read()
    text = text.replace("- [ ] **%s**" % step, "- [%s] **%s**" % (mark, step), 1)
    for other in also:
        text = text.replace("- [ ] **%s**" % other, "- [x] **%s**" % other, 1)
    with open(tasks, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    with open(os.path.join("loopster", "PROGRESS.md"), "a", encoding="utf-8", newline="") as f:
        f.write("\n## %s · stub · DONE\n- Did: stub tick\n" % step)
    subprocess.run(["git", "add", tasks, os.path.join("loopster", "PROGRESS.md")], check=True,
                   stdout=subprocess.DEVNULL)
    subprocess.run(["git", "commit", "-q", "-m", "chore(stub): tick [%s]" % step], check=True,
                   stdout=subprocess.DEVNULL)


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _scenario_beside_repo():
    """A runner that start.ps1 creates through CIM on Windows does not inherit the test's environment (only
    loopster/.state/start-env, which carries loop settings, not STUB_*): then use the scen.json that
    Set-StubScenario writes beside the fixture repository (the worker runs in the repository root)."""
    cand = os.path.join(os.path.dirname(os.path.abspath(os.getcwd())), "scen.json")
    return cand if os.path.isfile(cand) else ""


def main():
    scen_path = os.environ.get("STUB_CLAUDE_SCENARIO", "") or _scenario_beside_repo()
    if sys.argv[1:2] == ["--version"]:      # sandbox.py check (S027)
        sys.stdout.write(os.environ.get("STUB_CLAUDE_VERSION", "2.1.400 (Claude Code)") + "\n")
        return 0
    if sys.argv[1:3] == ["plugin", "list"]:
        if scen_path:
            with open(scen_path + ".plugins", "a", encoding="utf-8") as f:
                f.write("plugin list\n")
        sys.stdout.write(os.environ.get("STUB_CLAUDE_PLUGINS", "[]") + "\n")
        return 0
    scen = {}
    if scen_path:
        with open(scen_path, encoding="utf-8") as f:
            scen = json.load(f)
    attempts = scen.get("attempts", [scen]) if isinstance(scen, dict) else scen
    n = 1
    if scen_path:
        cnt = scen_path + ".count"
        try:
            with open(cnt, encoding="utf-8") as f:
                n = int(f.read().strip() or "0") + 1
        except (OSError, ValueError):
            n = 1
        with open(cnt, "w", encoding="utf-8") as f:
            f.write(str(n))
    a = attempts[min(n, len(attempts)) - 1] if attempts else {}

    log = a.get("log") or (scen_path + ".args" if scen_path else "")
    if log:
        with open(log, "a", encoding="utf-8", newline="") as f:
            f.write("".join("<%s>" % x for x in sys.argv[1:]) + "\n")
    if a.get("env") and scen_path:
        with open(scen_path + ".env", "a", encoding="utf-8", newline="") as f:
            f.write(" ".join("%s=%s" % (k, os.environ.get(k, "unset")) for k in a["env"]) + "\n")

    data = b"" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.buffer.read()
    if a.get("expect_stdin"):
        with open(a["expect_stdin"], "rb") as f:
            want = f.read()
        if data != want:
            sys.stderr.write("stub_claude: stdin mismatch (%d bytes, expected %d)\n" % (len(data), len(want)))
            return 97

    step = first_unchecked(os.path.join("loopster", "TASKS.md"))
    sid = a.get("session_id") or "sess-stub-%d" % os.getpid()
    usage = {"input_tokens": 10, "output_tokens": 20,
             "cache_creation_input_tokens": 30, "cache_read_input_tokens": 40}
    emit({"type": "system", "subtype": "init", "session_id": sid, "model": "m-main"})
    emit({"type": "assistant", "message": {"id": "msg_%d" % os.getpid(), "model": "m-main",
          "content": [{"type": "text", "text": "working"}], "usage": usage},
          "parent_tool_use_id": None})

    if a.get("child_sleep") and scen_path:
        child = subprocess.Popen([sys.executable, "-c", "import time,sys; time.sleep(float(sys.argv[1]))",
                                  str(a["child_sleep"])])
        with open(scen_path + ".child", "w", encoding="utf-8") as f:
            f.write(str(child.pid))
    if a.get("sleep"):
        time.sleep(float(a["sleep"]))
    if a.get("save_note") and scen_path:
        note = os.path.join("loopster", ".state", "resume-note")
        body = open(note, encoding="utf-8").read() if os.path.exists(note) else "none\n"
        with open(scen_path + ".notes", "a", encoding="utf-8", newline="") as f:
            f.write(body + "===\n")
    for path, body in (a.get("write") or {}).items():
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(body)
    if a.get("turn_budget") is not None:
        with open(os.path.join("loopster", ".state", "turn-budget"), "w", encoding="utf-8", newline="") as f:
            f.write(a["turn_budget"])
    if a.get("progress") and step:
        entry = "\n### %s \u2014 %s \u2014 2026-12-01 00:00 UTC\n- Did: stub\n" % (step, a["progress"])
        if a.get("probe"):
            entry += "- Probe: `%s`\n" % a["probe"]
        with open(os.path.join("loopster", "PROGRESS.md"), "a", encoding="utf-8", newline="") as f:
            f.write(entry)
    if a.get("commit"):
        paths = [os.path.join("loopster", "PROGRESS.md")]
        subprocess.run(["git", "add", "--"] + paths, check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["git", "commit", "-q", "-m", "chore(stub): handoff [%s]" % step], check=True,
                       stdout=subprocess.DEVNULL)
    if a.get("tick") and step:
        tick(step, a.get("mark", "x"), a.get("also_tick") or ())

    result = a.get("text", "did it")
    if a.get("marker"):
        result += "\n" + a["marker"].replace("{step}", step)
    emit({"type": "result", "subtype": "error" if a.get("is_error") else "success",
          "is_error": bool(a.get("is_error")), "num_turns": 3, "result": result,
          "session_id": sid, "total_cost_usd": 0.5, "usage": usage,
          "modelUsage": {"m-main": {"inputTokens": 10, "outputTokens": 20, "cacheReadInputTokens": 40,
                                    "cacheCreationInputTokens": 30, "costUSD": 0.5}}})
    if a.get("stdout_tail"):
        sys.stdout.write(a["stdout_tail"].rstrip("\n") + "\n")
    if a.get("stderr"):
        sys.stderr.write(a["stderr"].rstrip("\n") + "\n")
    sys.stdout.flush()
    return int(a.get("exit", 0))


if __name__ == "__main__":
    sys.exit(main())
