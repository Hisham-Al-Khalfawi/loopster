"""Reading and working time kit/engine/readwork.py and `metrics.py extract` (FEATURES § 17.1-17.3; S041):
the classifier (every tool kind, read-only Bash forms and pipes, writes hidden in a pipe, a list or a substitution,
PowerShell), turns from a synthetic transcript (tokens, time tiling, parallel calls, a turn without tools, a
subagent, a resumed session, <synthetic> lines, orientation), the stream fallback, a missing transcript, and the
rw_json info line that `record` copies into the metrics line."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
import readwork  # noqa: E402

FIELDS = ("read_secs", "work_secs", "read_tokens", "work_tokens", "read_turns", "work_turns",
          "orient_secs", "orient_tokens", "rw_source")


def ts(sec):
    """seconds after a fixed start -> transcript timestamp"""
    m, s = divmod(sec, 60)
    return "2026-12-06T10:%02d:%06.3fZ" % (m, s)


class T:
    """A synthetic Claude Code transcript writer."""

    def __init__(self, sid="s1"):
        self.sid, self.lines, self.n = sid, [], 0

    def prompt(self, sec, text="do the step"):
        self.lines.append({"type": "user", "timestamp": ts(sec), "sessionId": self.sid,
                           "message": {"role": "user", "content": text}})

    def turn(self, sec, mid, calls=(), tokens=(1, 10, 100, 5), model="claude-opus-5-5", end=None):
        """one assistant response: a thinking line, then one line per tool call (same message id); the usage of
        the last line counts. calls: (tool_use_id, name, input). end: when the last line is written."""
        u = {"input_tokens": tokens[0], "cache_creation_input_tokens": tokens[1],
             "cache_read_input_tokens": tokens[2], "output_tokens": tokens[3]}
        early = dict(u, output_tokens=1)
        blocks = [{"type": "thinking", "thinking": ""}] + [
            {"type": "tool_use", "id": i, "name": n, "input": inp} for i, n, inp in calls]
        for k, b in enumerate(blocks):
            last = k == len(blocks) - 1
            when = (end if (last and end is not None) else sec)
            self.lines.append({"type": "assistant", "timestamp": ts(when), "sessionId": self.sid,
                               "message": {"id": mid, "model": model, "role": "assistant", "content": [b],
                                           "usage": u if last else early}})

    def result(self, sec, tool_id, extra=None):
        line = {"type": "user", "timestamp": ts(sec), "sessionId": self.sid,
                "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool_id,
                                                         "content": "secret file text"}]}}
        if extra:
            line["toolUseResult"] = extra
        self.lines.append(line)

    def write(self, cfg, project="-repo"):
        d = Path(cfg) / "projects" / project
        d.mkdir(parents=True, exist_ok=True)
        p = d / (self.sid + ".jsonl")
        p.write_text("".join(json.dumps(x) + "\n" for x in self.lines), encoding="utf-8")
        return p


def bash(cmd):
    return ("Bash", {"command": cmd})


class Classify(unittest.TestCase):
    def read(self, name, inp=None):
        return readwork.is_read_call(name, inp or {})

    def test_tool_kinds(self):
        for name in ("Read", "Grep", "Glob", "ToolSearch", "WebSearch", "WebFetch", "LS", "NotebookRead"):
            self.assertTrue(self.read(name), name)
        for name in ("Edit", "Write", "MultiEdit", "NotebookEdit", "Skill", "TodoWrite", "TaskStop", "Monitor",
                     "mcp__x__y", "SomethingNew"):
            self.assertFalse(self.read(name), name)
        self.assertTrue(self.read("Agent", {"subagent_type": "Explore"}))
        self.assertTrue(self.read("Agent", {"subagent_type": "explore"}))
        self.assertTrue(self.read("Task", {"subagent_type": "web-fetch"}))
        self.assertFalse(self.read("Agent", {"subagent_type": "general-purpose"}))
        self.assertFalse(self.read("Agent", {}))

    def test_read_only_bash(self):
        for cmd in ("cat a b", "head -n 5 f", "tail -n 60 loopster/PROGRESS.md", "grep -n 'x|y' f", "egrep a f",
                    "rg -n foo kit/", "ls -la", "wc -l f", "find . -name '*.py' -type f",
                    "sed -n 1,60p f", "sed -n '2497,2640p' f", "sed -n -e '/^## /p' -e '$p' f", "sed -ne 3p f",
                    "sed -n '1p;5,9p' f", "git log --oneline -5", "git -C ../x status --short",
                    "git --no-pager diff HEAD~1", "git show HEAD:f", "git blame f", "git ls-files", "git rev-parse HEAD",
                    "python3 loopster/status.py", "python3 -B loopster/status.py --steps", "py loopster/status.py --json",
                    "foo --help", "echo hi", "printf '%s\\n' a", "pwd", "date +%s", "cut -d: -f1 f", "tr a b < f",
                    "nl f", "sort -u f", "stat f", "file f", "which python3", "diff a b", "cmp a b", "jq .x f",
                    "/usr/bin/grep x f", "f=x", "cd kit && ls", "true", ":", "LC_ALL=C sort f",
                    "cat a | grep b | wc -l", "ls 2>/dev/null || echo none", "grep x f 2>&1 | head -3",
                    "date +%s; git status --short; git log --oneline -5", "cat <<< hi",
                    "echo $(git rev-parse HEAD)", "echo \"$(date +%s)\"", "diff <(sort a) <(sort b)",
                    "cat a\nls b", "cat <<'EOF'\nhello; rm -rf /\nEOF", "echo `pwd`",
                    "grep -c x f >&2"):
            self.assertTrue(readwork.is_read_command(cmd), cmd)

    def test_writes_are_working(self):
        for cmd in ("cat a | tee b", "echo x > f", "echo x >> f", "ls >| f", "ls &> f", "grep x f 2> err",
                    "sed -i s/a/b/ f", "sed -n -i 1p f", "sed -ni 1p f", "sed -n 'w out' f", "sed -n '1p;w out' f",
                    "sed s/a/b/ f", "sed -n -f script f", "find . -delete", "find . -name x -exec rm {} +",
                    "find . -fprint out", "git diff --output=f", "git diff --output f", "git add f",
                    "git commit -m x", "git -c core.pager=x log", "echo $(rm x)", "cat \"$(rm x)\"", "echo `rm x`",
                    "cat a\nrm b", "ls; rm b", "ls && touch b", "ls & rm b", "python3 x.py", "python3 -m unittest",
                    "loopster/waitpid.sh s 600", "mkdir d", "rm f", "cp a b", "mv a b", "chmod +x f", "awk -f prog f",
                    "ls | xargs rm", "sort -o out f", "sort --output=out f", "rg --pre ./x foo", "cat 'unbalanced",
                    "cat <(rm x)", "diff a >(tee c)", "cat <<EOF\n$(rm x)\nEOF", "cat <<EOF > f\nhi\nEOF",
                    "cat <<EOF\nhi", "{ ls; }", "(rm x)", "", "bash -c 'ls'", "git grep -O x"):
            self.assertFalse(readwork.is_read_command(cmd), cmd)

    def test_review_writes_are_working(self):
        # S044: options that write or run something, and --help after code options
        for cmd in ("sort -o/tmp/out in", "sort -uo./out in", "sort --o=out in", "sort --out out in",
                    "sort --compress-program=gzip x", "sort --co=gzip x", "date -s '2020-01-01'", "date -us x",
                    "date --set=2020", "date --s 2020", "file -C -m magic", "file --compile -m magic",
                    "bash -c 'rm x' --help", "python3 -c 'open(1)' --help", "rm -rf x --help",
                    "awk '{print > \"o\"}' f", "awk '{print | \"sh\"}' f", "awk 'BEGIN{system(\"rm x\")}'",
                    "awk -i inplace '{print}' f", "gawk --profile=p 1 f", "awk -p 1 f", "awk -f prog f",
                    "awk '@load \"inplace\"; 1' f", "awk '{\"date\" | getline d}' f", "awk -o 1 f", "awk",
                    "awk -F: '{print $1}' f > out"):
            self.assertFalse(readwork.is_read_command(cmd), cmd)

    def test_review_print_only_awk_and_help_are_reading(self):
        for cmd in ("awk '/^## /{print NR\": \"$0}' loopster/TASKS.md", "awk 1 f", "awk -F: '{print $1}' /etc/passwd",
                    "awk -v n=3 'NR<=n' f", "awk -F '\t' -vx=1 '{print $x}' f", "gawk 'END{print NR}' f",
                    "awk -- '{print}' f", "awk 'NR>=10 && NR<=20' f | head", "loop-kit deps --help", "foo --help",
                    "date -d tomorrow +%s", "date -u", "sort -k2,2 -t: f", "file -b f"):
            self.assertTrue(readwork.is_read_command(cmd), cmd)

    def test_powershell(self):
        ps = lambda c: readwork.is_read_command(c, shell="powershell")  # noqa: E731
        for cmd in ("Get-Content loopster/TASKS.md | Select-String S041", "gci kit -Recurse | Measure-Object",
                    "Get-ChildItem; Get-Date", "git log --oneline -3", "python loopster/status.py", "Test-Path x",
                    "type f | Sort-Object | Select-Object -First 3", "foo -?", "Get-Item x 2>$null"):
            self.assertTrue(ps(cmd), cmd)
        for cmd in ("Get-Content a | Out-File b", "Set-Content f x", "Get-Content a | Tee-Object b",
                    "Remove-Item f", "New-Item d", "Get-Date > f", "Get-Content a >> b", "Invoke-Expression x",
                    "Write-Output $(Remove-Item x)", "Copy-Item a b"):
            self.assertFalse(ps(cmd), cmd)
        self.assertTrue(readwork.is_read_call("PowerShell", {"command": "Get-Content f"}))
        self.assertFalse(readwork.is_read_call("PowerShell", {"command": "Remove-Item f"}))


def sample():
    """prompt at 0; t1 reads (2 parallel calls, results 5 and 7); t2 reads; t3 edits; t4 reads; t5 final text."""
    t = T()
    t.prompt(0)
    t.turn(2, "m1", [("a", "Read", {"file_path": "x"}), ("b", *bash("grep -n x f"))], tokens=(1, 10, 100, 9))
    t.result(5, "b")
    t.result(7, "a")
    t.turn(10, "m2", [("c", *bash("sed -n 1,9p f"))], tokens=(1, 0, 200, 9))
    t.result(12, "c")
    t.turn(15, "m3", [("d", "Edit", {"file_path": "f"})], tokens=(1, 50, 300, 49))
    t.result(20, "d")
    t.turn(22, "m4", [("e", *bash("git diff"))], tokens=(1, 0, 400, 9))
    t.result(23, "e")
    t.turn(25, "m5", [], tokens=(1, 0, 500, 99), end=30)
    return t


class Transcript(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_fields_tiling_and_orientation(self):
        sample().write(self.cfg)
        f = readwork.attempt_fields("s1", config_dir=self.cfg)
        self.assertEqual(sorted(f), sorted(FIELDS))
        self.assertEqual(f["rw_source"], "transcript")
        self.assertEqual((f["read_turns"], f["work_turns"]), (3, 2))
        # m1 0..7, m2 7..12, m4 20..23 read; m3 12..20, m5 23..30 work; tiles prompt..last line = 30 s
        self.assertEqual((f["read_secs"], f["work_secs"]), (15, 15))
        self.assertEqual(f["read_tokens"], 120 + 210 + 410)
        self.assertEqual(f["work_tokens"], 400 + 600)
        self.assertEqual((f["orient_secs"], f["orient_tokens"]), (12, 330))

    def test_found_by_glob_and_config_env(self):
        sample().write(self.cfg, project="-tmp-worktree-S041")
        old = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = self.cfg
        try:
            self.assertEqual(readwork.attempt_fields("s1")["rw_source"], "transcript")
            self.assertTrue(str(readwork.find_transcript("s1")).endswith("s1.jsonl"))
        finally:
            if old is None:
                os.environ.pop("CLAUDE_CONFIG_DIR")
            else:
                os.environ["CLAUDE_CONFIG_DIR"] = old

    def test_synthetic_lines_are_not_turns(self):
        t = sample()
        t.turn(31, "syn", [], tokens=(0, 0, 0, 0), model="<synthetic>")
        t.write(self.cfg)
        f = readwork.attempt_fields("s1", config_dir=self.cfg)
        self.assertEqual((f["work_turns"], f["work_secs"]), (2, 15))

    def test_killed_tool_call_ends_at_last_line(self):
        t = T()
        t.prompt(0)
        t.turn(1, "m1", [("a", *bash("ls"))])
        t.result(3, "a")
        t.turn(4, "m2", [("b", *bash("pytest")), ("c", "Read", {})])
        t.result(9, "c")
        t.write(self.cfg)
        f = readwork.attempt_fields("s1", config_dir=self.cfg)
        self.assertEqual((f["read_secs"], f["work_secs"], f["orient_secs"]), (3, 6, 3))

    def test_only_reading_is_all_orientation(self):
        t = T()
        t.prompt(0)
        t.turn(1, "m1", [("a", "Read", {})], tokens=(1, 1, 1, 1))
        t.result(4, "a")
        t.write(self.cfg)
        f = readwork.attempt_fields("s1", config_dir=self.cfg)
        self.assertEqual((f["orient_secs"], f["orient_tokens"], f["work_turns"]), (4, 4, 0))

    def test_subagent_tokens_go_to_calling_turn(self):
        t = T()
        t.prompt(0)
        t.turn(1, "m1", [("x", "Agent", {"subagent_type": "Explore", "prompt": "find"})], tokens=(1, 0, 9, 0))
        t.result(8, "x", {"agentId": "ag1"})
        t.turn(9, "m2", [("y", "Agent", {"subagent_type": "general-purpose"})], tokens=(1, 0, 9, 0))
        t.result(12, "y", {"agentId": "ag2"})
        t.turn(13, "m3", [], tokens=(1, 0, 9, 0))
        p = t.write(self.cfg)
        sub = p.parent / "s1" / "subagents"
        sub.mkdir(parents=True)
        for ag, tool, tok in (("ag1", "x", (100, 0, 0, 0)), ("ag2", None, (0, 1000, 0, 0)), ("ag3", None, (5, 0, 0, 0))):
            a = T(ag)
            a.prompt(2)
            a.turn(3, ag + "-m", [("q", "Read", {})], tokens=tok)
            a.turn(4, ag + "-m", [], tokens=tok)   # same id: counted once
            a.write(self.cfg)
            (p.parent / (a.sid + ".jsonl")).rename(sub / ("agent-%s.jsonl" % ag))
            if tool:
                (sub / ("agent-%s.meta.json" % ag)).write_text(json.dumps({"toolUseId": tool}))
        f = readwork.attempt_fields("s1", config_dir=self.cfg)
        self.assertEqual(f["read_tokens"], 10 + 100)           # meta.json link
        self.assertEqual(f["work_tokens"], 10 + 1000 + 10 + 5)  # agentId link; ag3 unmatched -> working
        self.assertEqual((f["read_turns"], f["work_turns"]), (1, 2))

    def test_resumed_session_counts_only_its_own_turns(self):
        t = sample()
        t.prompt(40, "continue")
        t.turn(42, "r1", [("r", "Read", {})], tokens=(1, 1, 1, 1))
        t.result(45, "r")
        t.turn(46, "r2", [], tokens=(2, 2, 2, 2), end=50)
        t.write(self.cfg)
        f = readwork.attempt_fields("s1", config_dir=self.cfg, ids={"r1", "r2"})
        self.assertEqual((f["read_secs"], f["work_secs"], f["read_tokens"], f["work_tokens"]), (5, 5, 4, 8))
        w = readwork.attempt_fields("s1", config_dir=self.cfg, window=(readwork.parse_ts(ts(0)),
                                                                       readwork.parse_ts(ts(31))))
        self.assertEqual((w["read_turns"], w["work_turns"], w["work_secs"]), (3, 2, 15))

    def test_missing_transcript(self):
        f = readwork.attempt_fields("nope", config_dir=self.cfg)
        self.assertEqual(f["rw_source"], "none")
        self.assertTrue(all(f[k] is None for k in FIELDS if k != "rw_source"))
        self.assertEqual(readwork.attempt_fields(None, config_dir=self.cfg)["rw_source"], "none")

    def test_broken_transcript_never_raises(self):
        d = Path(self.cfg) / "projects" / "-r"
        d.mkdir(parents=True)
        (d / "s1.jsonl").write_text("not json\n{\"type\": \"assistant\", \"message\": 5}\n")
        self.assertIn(readwork.attempt_fields("s1", config_dir=self.cfg)["rw_source"], ("none", "transcript"))


def stream(sid="s1", with_result=True):
    """the raw stream-json of a run: two main turns and a subagent event"""
    ev = [{"type": "system", "subtype": "init", "session_id": sid}]
    for mid, block, usage in (("m1", {"type": "tool_use", "id": "a", "name": "Read", "input": {}}, (1, 0, 10, 1)),
                              ("m1", {"type": "tool_use", "id": "b", "name": "Agent",
                                      "input": {"subagent_type": "Explore"}}, (1, 0, 10, 1)),
                              ("m2", {"type": "text", "text": "done"}, (1, 0, 20, 5))):
        ev.append({"type": "assistant", "session_id": sid, "parent_tool_use_id": None,
                   "message": {"id": mid, "model": "claude-opus-5-5", "content": [block],
                               "usage": dict(zip(("input_tokens", "cache_creation_input_tokens",
                                                  "cache_read_input_tokens", "output_tokens"), usage))}})
    ev.append({"type": "assistant", "session_id": sid, "parent_tool_use_id": "b",
               "message": {"id": "sub1", "model": "claude-haiku-5-5", "content": [{"type": "text", "text": "x"}],
                           "usage": {"input_tokens": 100}}})
    if with_result:
        ev.append({"type": "result", "session_id": sid, "result": "STEP_DONE S1", "usage": {}})
    return "".join(json.dumps(e) + "\n" for e in ev)


class Stream(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_stream_fallback_without_transcript(self):
        f = readwork.from_raw(stream(), config_dir=self.cfg)
        self.assertEqual(f["rw_source"], "stream")
        self.assertEqual((f["read_turns"], f["work_turns"]), (1, 1))
        self.assertEqual((f["read_tokens"], f["work_tokens"]), (12 + 100, 26))
        self.assertEqual(f["orient_tokens"], 112)
        self.assertIsNone(f["read_secs"])
        self.assertIsNone(f["orient_secs"])

    def test_stream_selects_transcript_turns(self):
        sample().write(self.cfg)
        raw = stream().replace('"m1"', '"m4"').replace('"m2"', '"m5"')
        f = readwork.from_raw(raw, config_dir=self.cfg)
        self.assertEqual(f["rw_source"], "transcript")
        self.assertEqual((f["read_turns"], f["work_turns"]), (1, 1))
        self.assertEqual(f["read_tokens"] + f["work_tokens"], 410 + 600)

    def test_no_stream_no_transcript(self):
        self.assertEqual(readwork.from_raw("plain text\n", config_dir=self.cfg)["rw_source"], "none")


class Extract(unittest.TestCase):
    def test_extract_writes_rw_json_and_record_copies_it(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "cfg")
            sample().write(cfg)
            raw = os.path.join(d, "raw")
            Path(raw).write_text(stream().replace('"m1"', '"m4"').replace('"m2"', '"m5"'), encoding="utf-8")
            env = dict(os.environ, CLAUDE_CONFIG_DIR=cfg)
            lm = str(KIT / "metrics.py")
            subprocess.run([sys.executable, "-B", lm, "extract", raw, os.path.join(d, "txt"),
                            os.path.join(d, "info")], check=True, env=env)
            info = Path(d, "info").read_text(encoding="utf-8")
            rw_lines = [ln for ln in info.splitlines() if ln.startswith("rw_json=")]
            self.assertEqual(len(rw_lines), 1)
            rw = json.loads(rw_lines[0][len("rw_json="):])
            self.assertEqual(sorted(rw), sorted(FIELDS))
            self.assertEqual(rw["rw_source"], "transcript")
            self.assertNotIn("secret file text", info)
            subprocess.run([sys.executable, "-B", lm, "record", d, os.path.join(d, "info"), "step=S1", "secs=30"],
                           check=True, env=env)
            rec = json.loads(Path(d, "metrics.jsonl").read_text(encoding="utf-8").splitlines()[-1])
            for k in FIELDS:
                self.assertEqual(rec[k], rw[k], k)
            self.assertFalse(Path(d, "__pycache__").exists())

    def test_extract_without_transcript_gives_none(self):
        with tempfile.TemporaryDirectory() as d:
            raw = os.path.join(d, "raw")
            Path(raw).write_text("killed\n", encoding="utf-8")
            env = dict(os.environ, CLAUDE_CONFIG_DIR=os.path.join(d, "cfg"))
            subprocess.run([sys.executable, "-B", str(KIT / "metrics.py"), "extract", raw,
                            os.path.join(d, "txt"), os.path.join(d, "info")], check=True, env=env)
            info = Path(d, "info").read_text(encoding="utf-8")
            self.assertIn('"rw_source":"none"', info)


def epoch(sec):
    return int(readwork.parse_ts(ts(sec)))


def rec(step, sid, a, b, **extra):
    r = {"program": "p1", "step": step, "session_id": sid, "started": epoch(a), "ended": epoch(b), "secs": b - a}
    r.update(extra)
    return r


def resumed_transcript(cfg):
    """sample() (turns 0-31 s) resumed at 40 s: one reading and one working turn"""
    t = sample()
    t.prompt(40, "continue")
    t.turn(42, "r1", [("r", "Read", {})], tokens=(1, 1, 1, 1))
    t.result(45, "r")
    t.turn(46, "r2", [], tokens=(2, 2, 2, 2), end=50)
    t.write(cfg)


def jsonl(path, rows):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


class Backfill(unittest.TestCase):
    """`metrics.py rw-backfill` (§ 17.3): sidecar rows for past attempts, idempotent, metrics untouched"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = os.path.join(self.tmp.name, "cfg")
        self.loop = os.path.join(self.tmp.name, "repo", "loopster")
        resumed_transcript(self.cfg)
        jsonl(os.path.join(self.loop, "metrics.jsonl"), [
            rec("S1", "s1", 0, 31), rec("S1", "s1", 40, 50, attempt=2),
            rec("S2", "s3", 60, 70, rw_source="transcript", read_secs=5),
            {"kind": "verify", "program": "p1", "step": "S1", "session_id": "s1", "started": epoch(0),
             "ended": epoch(50)},
            {"program": "p1", "step": "S0", "started": epoch(0), "ended": epoch(1)}])  # no session id
        jsonl(os.path.join(self.loop, "archive", "20261206-p0", "metrics.jsonl"), [rec("S9", "gone", 0, 9)])

    def tearDown(self):
        self.tmp.cleanup()

    def run_backfill(self, *extra):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.cfg)
        return subprocess.run([sys.executable, "-B", str(KIT / "metrics.py"), "rw-backfill", "--loop-dir",
                               self.loop] + list(extra), capture_output=True, text=True, env=env, check=True).stdout

    def test_fills_sidecar_once(self):
        metrics = {p: p.read_bytes() for p in Path(self.loop).rglob("metrics.jsonl")}
        out = self.run_backfill()
        self.assertEqual(out.strip(), "filled 2, no transcript 1, already known 1")
        rows = [json.loads(x) for x in Path(self.loop, "readwork.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows), 3)
        by = {(r["session_id"], r["started"]): r for r in rows}
        first, second = by[("s1", epoch(0))], by[("s1", epoch(40))]
        self.assertEqual((first["v"], first["program"], first["step"], first["rw_source"]), (1, "p1", "S1", "transcript"))
        self.assertEqual((first["read_turns"], first["work_turns"]), (3, 2))
        self.assertEqual((second["read_tokens"], second["work_tokens"], second["read_secs"]), (4, 8, 5))
        gone = by[("gone", epoch(0))]
        self.assertEqual(gone["rw_source"], "none")
        self.assertTrue(all(gone[k] is None for k in FIELDS if k != "rw_source"))
        self.assertEqual(set(first), set(FIELDS) | {"v", "session_id", "started", "program", "step"})
        self.assertNotIn("secret", Path(self.loop, "readwork.jsonl").read_text(encoding="utf-8"))
        again = json.loads(self.run_backfill("--json"))
        self.assertEqual(again, {"filled": 0, "no_transcript": 0, "already_known": 4})
        self.assertEqual(len(Path(self.loop, "readwork.jsonl").read_text(encoding="utf-8").splitlines()), 3)
        self.assertEqual({p: p.read_bytes() for p in Path(self.loop).rglob("metrics.jsonl")}, metrics)

    def test_bad_arguments(self):
        r = subprocess.run([sys.executable, "-B", str(KIT / "metrics.py"), "rw-backfill", "--bogus"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 64)


class WebCache(unittest.TestCase):
    """the web server's cache for platforms it serves (§ 17.3): metrics line -> sidecar -> cache, 2 s budget,
    written under LOOPSTER_WEB_STATE only, "none" rows tried again once after a restart"""

    def setUp(self):
        sys.path.insert(0, str(KIT / "web"))
        sys.path.insert(0, str(KIT))
        import server as web_server
        self.lw = web_server
        self.tmp = tempfile.TemporaryDirectory()
        base = self.tmp.name
        self.cfg, self.root, self.state = (os.path.join(base, n) for n in ("cfg", "repo", "state"))
        self.loop = os.path.join(self.root, "loopster")
        resumed_transcript(self.cfg)
        self.records = [rec("S1", "s1", 0, 31), rec("S1", "s1", 40, 50),
                        rec("S2", "s3", 60, 70, rw_source="transcript", read_secs=555), rec("S3", "gone", 0, 9)]
        jsonl(os.path.join(self.loop, "metrics.jsonl"), self.records)
        jsonl(os.path.join(self.loop, "readwork.jsonl"), [dict(
            {"v": 1, "session_id": "s1", "started": epoch(40)}, **dict(dict.fromkeys(FIELDS), rw_source="transcript",
                                                                       read_secs=777))])
        self.old = {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "LOOPSTER_WEB_STATE")}
        os.environ.update(CLAUDE_CONFIG_DIR=self.cfg, LOOPSTER_WEB_STATE=self.state)

    def tearDown(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def listing(self):
        return sorted((str(p), p.stat().st_mtime_ns) for p in Path(self.root).rglob("*"))

    def test_lookup_order_budget_and_restart(self):
        before = self.listing()
        plat = self.lw.Platform(self.root, ["arg"])
        v0 = plat.tree_version(False)
        self.assertFalse(plat.rw_fill(self.records, budget=0))   # no time: nothing read, still pending
        self.assertTrue(plat._rw_pending)
        self.assertEqual(set(plat.readwork(self.records)), {"s1@%d" % epoch(40), "s3@%d" % epoch(60)})
        self.assertTrue(plat.rw_fill(self.records))
        self.assertFalse(plat._rw_pending)
        self.assertNotEqual(plat.tree_version(False), v0)        # the cache gained rows: the tree rebuilds
        rw = plat.readwork(self.records)
        self.assertEqual(rw["s3@%d" % epoch(60)]["read_secs"], 555)   # metrics line first
        self.assertEqual(rw["s1@%d" % epoch(40)]["read_secs"], 777)   # then the platform's sidecar
        self.assertEqual((rw["s1@%d" % epoch(0)]["read_turns"], rw["s1@%d" % epoch(0)]["rw_source"]), (3, "transcript"))
        self.assertEqual(rw["gone@%d" % epoch(0)]["rw_source"], "none")
        path = plat.rw_cache_path()
        self.assertEqual(path, os.path.join(self.state, "readwork", plat.id + ".json"))
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        self.assertEqual((doc["version"], sorted(doc["rows"])), (1, ["gone@%d" % epoch(0), "s1@%d" % epoch(0)]))
        if os.name != "nt":
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertNotIn("secret", Path(path).read_text(encoding="utf-8"))
        self.assertFalse(plat.rw_fill(self.records))             # nothing left
        self.assertEqual(self.listing(), before)                 # the platform is never written
        again = self.lw.Platform(self.root, ["arg"])             # a server restart: "none" rows tried once more
        self.assertTrue(again.rw_fill(self.records))
        self.assertFalse(again.rw_fill(self.records))
        self.assertEqual(again.readwork(self.records), rw)


if __name__ == "__main__":
    unittest.main()
