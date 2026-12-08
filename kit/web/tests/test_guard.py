"""In-session loop guard kit/engine/guard.py (FEATURES § 18.2, 4.7 S017), fed with recorded hook-input sequences:
each trigger fires at R, the red-green cycle fires nothing, failed read-only commands do not count for `errors`,
the nudge limit, looping, the stop note and then the end, a malformed input exits 0 silently, the transcript
fallback without PostToolUseFailure, privacy of the state, the summary (metrics fields), the runner's log lines,
the retry prompt line, and lean_settings.py writing both hooks."""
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
import guard  # noqa: E402

GUARD = str(KIT / "engine" / "guard.py")
NOT_FOUND = "Exit code 127\n/bin/bash: line 1: pytest: command not found"
SECRET_CMD = "curl -H 'Authorization: Bearer MARKER-zq81' https://example.invalid/x"  # gitleaks:allow (synthetic marker)


def bash(cmd, error=None):
    d = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": cmd},
         "tool_response": {"stdout": "ok", "stderr": ""}}
    if error is not None:
        d = {"hook_event_name": "PostToolUseFailure", "tool_name": "Bash", "tool_input": {"command": cmd},
             "error": error}
    return d


def edit(path, old, new):
    return {"hook_event_name": "PostToolUse", "tool_name": "Edit",
            "tool_input": {"file_path": path, "old_string": old, "new_string": new}, "tool_response": {}}


def write(path, content):
    return {"hook_event_name": "PostToolUse", "tool_name": "Write",
            "tool_input": {"file_path": path, "content": content}, "tool_response": {}}


def read(path, error=None):
    if error is None:
        return {"hook_event_name": "PostToolUse", "tool_name": "Read", "tool_input": {"file_path": path}}
    return {"hook_event_name": "PostToolUseFailure", "tool_name": "Read", "tool_input": {"file_path": path},
            "error": error}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.state = os.path.join(self.dir, "guard.json")

    def tearDown(self):
        self.tmp.cleanup()

    def conf(self, **kw):
        c = {"R": 3, "nudges": 1, "stop": False, "step": "S9x"}
        c.update(kw)
        return c

    def feed(self, seq, **kw):
        """Run a recorded sequence; returns the list of outputs (None where the hook printed nothing)."""
        c = self.conf(**kw)
        out = []
        for d in seq:
            d = dict(d, cwd=self.dir)
            out.append(guard.run_hook(d, self.state, c))
        return out

    def st(self):
        with open(self.state, encoding="utf-8") as f:
            return json.load(f)

    def notes(self, outs):
        return [o for o in outs if o is not None]


class Triggers(Base):
    def test_repeat_fires_at_R_with_one_nudge(self):
        outs = self.feed([bash("pytest -q tests", NOT_FOUND)] * 3)
        self.assertEqual(outs[:2], [None, None])
        h = outs[2]["hookSpecificOutput"]
        self.assertEqual(h["hookEventName"], "PostToolUseFailure")
        self.assertTrue(h["additionalContext"].startswith(
            "REPEAT GUARD: you are repeating yourself: the command `pytest -q tests` failed the same way (3 times)."))
        st = self.st()
        self.assertEqual((st["trigger"], st["what"], st["nudges"], st["looping"]), ("repeat", "pytest", 1, False))

    def test_fourth_identical_failure_marks_looping_silently(self):
        outs = self.feed([bash("pytest -q tests", NOT_FOUND)] * 4)
        self.assertEqual(len(self.notes(outs)), 1)
        self.assertIsNone(outs[3])
        st = self.st()
        self.assertTrue(st["looping"])
        self.assertEqual(st["n"], 4)
        self.assertEqual(guard.summary(st), {"guard_nudges": 1, "guard_trigger": "repeat", "guard_looping": 1})

    def test_repeat_resets_on_a_file_change_between_runs(self):
        seq = [bash("pytest -q", NOT_FOUND), bash("pytest -q", NOT_FOUND), edit("a.py", "x = 1", "x = 2"),
               bash("pytest -q", NOT_FOUND), bash("pytest -q", NOT_FOUND)]
        self.assertEqual(self.notes(self.feed(seq)), [])

    def test_repeat_resets_on_a_working_shell_call(self):
        seq = [bash("make test", NOT_FOUND), bash("make test", NOT_FOUND), bash("touch build/flag"),
               bash("make test", NOT_FOUND)]
        self.assertEqual(self.notes(self.feed(seq)), [])

    def test_repeat_ignores_a_read_only_call_between_runs(self):
        seq = [bash("make test", NOT_FOUND), bash("git status --short"), bash("make test", NOT_FOUND),
               read("a.py"), bash("make test", NOT_FOUND)]
        self.assertEqual(len(self.notes(self.feed(seq))), 1)

    def test_changed_error_or_command_does_not_repeat(self):
        seq = [bash("make test", "Exit code 2\nerror: a"), bash("make test", "Exit code 2\nfatal: other thing"),
               bash("make test", "Exit code 2\nerror: a"), bash("make check", "Exit code 2\nerror: a")]
        self.assertEqual(self.notes(self.feed(seq)), [])

    def test_numbers_and_paths_in_the_error_are_normalized(self):
        seq = [bash("make test", "Exit code 1\nFAILED tests/test_%d.py line %d" % (i, i * 7)) for i in range(3)]
        self.assertEqual(len(self.notes(self.feed(seq))), 1)

    def test_R_setting(self):
        seq = [bash("pytest", NOT_FOUND)] * 5
        outs = self.feed(seq, R=5)
        self.assertEqual([o is not None for o in outs], [False] * 4 + [True])

    def test_flip_fires_on_back_and_forth_edits(self):
        seq = [edit("src/a.py", "A", "B"), edit("src/a.py", "B", "A"), edit("src/a.py", "A", "B"),
               edit("src/a.py", "B", "A")]
        outs = self.feed(seq)
        self.assertEqual([o is not None for o in outs], [False, False, False, True])
        self.assertIn("you edited `src/a.py` back and forth (3 times)", outs[3]["hookSpecificOutput"]["additionalContext"])
        self.assertEqual((self.st()["trigger"], self.st()["what"]), ("flip", "src/a.py"))

    def test_flip_counts_a_write_of_an_earlier_content(self):
        seq = [write("n.txt", "one"), write("n.txt", "two"), write("n.txt", "one"), write("n.txt", "two"),
               write("n.txt", "one")]
        outs = self.feed(seq)
        self.assertEqual([o is not None for o in outs], [False, False, False, False, True])

    def test_forward_edits_never_flip(self):
        seq = [edit("a.py", "v%d" % i, "v%d" % (i + 1)) for i in range(12)]
        self.assertEqual(self.notes(self.feed(seq)), [])

    def test_errors_fires_at_2R_failed_calls_in_a_row(self):
        seq = [bash("cmd%d --go" % i, "Exit code 1\nerror: thing %s" % chr(97 + i)) for i in range(6)]
        outs = self.feed(seq)
        self.assertEqual([o is not None for o in outs], [False] * 5 + [True])
        self.assertIn("6 tool calls in a row failed", outs[5]["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.st()["trigger"], "errors")

    def test_errors_does_not_count_failed_read_only_calls(self):
        seq = []
        for i in range(5):
            seq += [bash("cmd%d --go" % i, "Exit code 1\nerror: %s" % chr(97 + i)), bash("grep -n zz%d f" % i, "Exit code 1"),
                    read("missing%d.txt" % i, "File does not exist.")]
        outs = self.feed(seq)
        self.assertEqual(self.notes(outs), [])
        self.assertEqual(self.st()["failed_run"], 5)

    def test_a_success_starts_the_errors_run_again(self):
        seq = [bash("c%d" % i, "Exit code 1\nerror: %d%s" % (i, chr(97 + i))) for i in range(5)] + [bash("echo hi")] + \
              [bash("d%d" % i, "Exit code 1\nerror: x%s" % chr(97 + i)) for i in range(5)]
        self.assertEqual(self.notes(self.feed(seq)), [])

    def test_red_green_cycle_fires_nothing(self):
        """The recorded red-green test cycle (§ 18.2): test first, run, fail, change, run, fail, change, run, pass."""
        fail = "Exit code 1\nFAILED tests/test_x.py::test_add - AssertionError: assert 3 == 4"
        seq = [write("tests/test_x.py", "def test_add(): assert add(1, 2) == 4"),
               bash("python3 -m pytest -q tests/test_x.py", "Exit code 2\nImportError: cannot import name add"),
               edit("src/x.py", "# end", "def add(a, b):\n    return a - b\n# end"),
               bash("python3 -m pytest -q tests/test_x.py", fail),
               read("src/x.py"),
               edit("src/x.py", "return a - b", "return a * b"),
               bash("python3 -m pytest -q tests/test_x.py", fail),
               edit("src/x.py", "return a * b", "return a + b"),
               bash("python3 -m pytest -q tests/test_x.py", "Exit code 1\nassert 3 == 4"),
               edit("tests/test_x.py", "== 4", "== 3"),
               bash("python3 -m pytest -q tests/test_x.py"),
               bash("git add src/x.py tests/test_x.py"), bash("git commit -m 'feat: add [S9x]'")]
        self.assertEqual(self.notes(self.feed(seq)), [])
        self.assertEqual(guard.summary(self.st()), {})


class NudgesAndStop(Base):
    def test_more_nudges_then_looping(self):
        outs = self.feed([bash("pytest", NOT_FOUND)] * 6, nudges=2)
        self.assertEqual([o is not None for o in outs], [False, False, True, True, False, False])
        st = self.st()
        self.assertEqual((st["nudges"], st["looping"]), (2, True))

    def test_zero_nudges_marks_looping_at_the_first_trigger(self):
        outs = self.feed([bash("pytest", NOT_FOUND)] * 3, nudges=0)
        self.assertEqual(self.notes(outs), [])
        self.assertTrue(self.st()["looping"])
        self.assertEqual(guard.summary(self.st()), {"guard_nudges": 0, "guard_trigger": "repeat", "guard_looping": 1})

    def test_stop_note_then_end_at_once_when_it_fires_again(self):
        outs = self.feed([bash("pytest", NOT_FOUND)] * 5, stop=True)
        self.assertIn("REPEAT GUARD:", outs[2]["hookSpecificOutput"]["additionalContext"])
        c = outs[3]["hookSpecificOutput"]["additionalContext"]
        self.assertTrue(c.startswith("REPEAT GUARD STOP: you are still repeating yourself: the command `pytest`"), c)
        for part in ("`- Why: repeat guard: repeat`", "`chore(loopster): handoff S9x`", "`STEP_INCOMPLETE S9x`", "after 8 more"):
            self.assertIn(part, c)
        self.assertEqual(outs[4], {"continue": False, "stopReason": "repeat guard: repeat"})
        st = self.st()
        self.assertEqual(st["stop"], "ended")
        self.assertEqual(guard.summary(st)["guard_stop"], "ended")

    def test_stop_ends_at_the_eighth_call_after_the_note(self):
        seq = [bash("pytest", NOT_FOUND)] * 4 + [read("loopster/PROGRESS.md")] * 8
        outs = self.feed(seq, stop=True)
        self.assertEqual(self.st()["stop"], "ended")
        self.assertEqual([o is not None for o in outs[4:]], [False] * 7 + [True])
        self.assertEqual(outs[-1]["continue"], False)

    def test_stop_note_alone_is_in_the_summary(self):
        self.feed([bash("pytest", NOT_FOUND)] * 4 + [read("x")], stop=True)
        self.assertEqual(guard.summary(self.st())["guard_stop"], "note")

    def test_first_trigger_is_kept(self):
        seq = [bash("pytest", NOT_FOUND)] * 3 + [edit("a", "1", "2"), edit("a", "2", "1"), edit("a", "1", "2"),
                                                edit("a", "2", "1")]
        self.feed(seq)
        st = self.st()
        self.assertEqual((st["trigger"], st["what"], st["looping"]), ("repeat", "pytest", True))


class Robustness(Base):
    def run_cli(self, stdin, env=None):
        e = dict(os.environ, LOOPSTER_GUARD_STATE=self.state, LOOPSTER_STEP_ID="S9x")
        e.update(env or {})
        return subprocess.run([sys.executable, "-B", GUARD, "hook"], input=stdin, capture_output=True, text=True,
                              env=e, timeout=30)

    def test_malformed_input_exits_0_silently(self):
        for bad in ("", "not json", "[1, 2]", '{"tool_name": 5, "tool_input": "x"}', '{"hook_event_name": null}'):
            r = self.run_cli(bad)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), bad)

    def test_unwritable_state_exits_0_silently(self):
        r = self.run_cli(json.dumps(bash("pytest", NOT_FOUND)),
                         env={"LOOPSTER_GUARD_STATE": os.path.join(self.dir, "no", "such", "dir", "g.json")})
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_no_state_variable_does_nothing(self):
        e = {k: v for k, v in os.environ.items() if k != "LOOPSTER_GUARD_STATE"}
        r = subprocess.run([sys.executable, "-B", GUARD, "hook"], input=json.dumps(bash("x", "e")), capture_output=True,
                           text=True, env=e, timeout=30)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertFalse(os.path.exists(self.state))

    def test_cli_settings_from_the_environment(self):
        inp = json.dumps(dict(bash("pytest", NOT_FOUND), cwd=self.dir))
        outs = [self.run_cli(inp, {"LOOPSTER_GUARD_REPEATS": "2", "LOOPSTER_GUARD_NUDGES": "1"}).stdout for _ in range(2)]
        self.assertEqual(outs[0], "")
        self.assertIn("REPEAT GUARD: you are repeating yourself", json.loads(outs[1])["hookSpecificOutput"]["additionalContext"])

    def test_state_holds_no_text(self):
        seq = [bash(SECRET_CMD, "Exit code 22\ncurl: (22) MARKER-zq81 The requested URL returned error: 403")] * 4 + \
              [edit("src/a.txt", "MARKER-zq81 old", "MARKER-zq81 new")]
        outs = self.feed(seq)
        with open(self.state, encoding="utf-8") as f:
            raw = f.read()
        self.assertNotIn("MARKER-zq81", raw)
        self.assertNotIn("Bearer", raw)
        self.assertNotIn("example.invalid", raw)
        self.assertEqual(len(self.notes(outs)), 1)

    def test_interrupt_is_not_a_failure(self):
        seq = [dict(bash("pytest", NOT_FOUND), is_interrupt=True)] * 4
        self.assertEqual(self.notes(self.feed(seq)), [])
        self.assertEqual(self.st()["failed_run"], 0)

    def test_transcript_fallback_without_the_failure_event(self):
        """Claude Code without PostToolUseFailure: failed calls are read from the transcript at the next PostToolUse."""
        tr = os.path.join(self.dir, "t.jsonl")
        lines = []
        for i in range(3):
            tid = "toolu_%d" % i
            lines.append({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": "pytest -q"}}]}})
            lines.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": tid, "is_error": True, "content": NOT_FOUND}]}})
        with open(tr, "w", encoding="utf-8") as f:
            for ln in lines:
                f.write(json.dumps(ln, separators=(",", ":")) + "\n")
        out = guard.run_hook(dict(read("x.txt"), transcript_path=tr, tool_use_id="toolu_9", cwd=self.dir),
                             self.state, self.conf())
        self.assertIn("failed the same way (3 times)", out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        # read once: the next call reads only new lines
        self.assertIsNone(guard.run_hook(dict(read("x.txt"), transcript_path=tr, cwd=self.dir), self.state, self.conf()))

    def test_failure_event_turns_the_fallback_off(self):
        tr = os.path.join(self.dir, "t.jsonl")
        with open(tr, "w", encoding="utf-8") as f:
            f.write(json.dumps({"message": {"content": [{"type": "tool_result", "tool_use_id": "a", "is_error": True,
                                                         "content": "error: x"}]}}, separators=(",", ":")) + "\n")
        self.feed([bash("pytest", NOT_FOUND)])
        guard.run_hook(dict(read("x"), transcript_path=tr, cwd=self.dir), self.state, self.conf())
        self.assertEqual(self.st()["failed_run"], 0)
        self.assertEqual(self.st()["offset"], 0)


class RunnerSide(Base):
    def test_summary_cli_kv_and_json_and_quiet(self):
        self.feed([bash("pytest", NOT_FOUND)] * 4)
        kv = subprocess.run([sys.executable, "-B", GUARD, "summary", "--state", self.state], capture_output=True, text=True)
        self.assertEqual(kv.stdout.split(), ["guard_nudges=1", "guard_trigger=repeat", "guard_looping=1"])
        js = subprocess.run([sys.executable, "-B", GUARD, "summary", "--state", self.state, "--json"], capture_output=True,
                            text=True)
        self.assertEqual(json.loads(js.stdout), {"guard_nudges": 1, "guard_trigger": "repeat", "guard_looping": 1})
        none = subprocess.run([sys.executable, "-B", GUARD, "summary", "--state", os.path.join(self.dir, "nope.json")],
                              capture_output=True, text=True)
        self.assertEqual((none.returncode, none.stdout), (0, ""))

    def test_log_lines(self):
        self.feed([bash("pytest -q", NOT_FOUND)] * 4)
        st = self.st()
        self.assertEqual(guard.log_line(st, "S9x", "looping"),
                         "repeat guard: S9x repeating (repeat: pytest, 4 times; 1 redirect)")
        self.assertEqual(guard.log_line(st, "S9x", "ended"), "repeat guard: S9x ending the attempt (repeat)")
        r = subprocess.run([sys.executable, "-B", GUARD, "line", "looping", "--state", self.state, "--step", "S9x"],
                           capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "repeat guard: S9x repeating (repeat: pytest, 4 times; 1 redirect)")

    def test_prompt_line_only_after_a_looping_attempt(self):
        m = os.path.join(self.dir, "metrics.jsonl")
        rows = [{"program": "p", "step": "S9x", "attempt": 1, "guard_looping": 1, "guard_trigger": "repeat"},
                {"program": "p", "step": "S9y", "attempt": 1}]
        with open(m, "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        self.feed([bash("pytest -q", NOT_FOUND)] * 4)
        line = guard.prompt_line(self.state, m, "p", "S9x")
        self.assertEqual(line, "The previous attempt of this step was repeating (repeat guard: repeat on pytest): do not "
                               "repeat it; read its PROGRESS entry and take a different approach.")
        self.assertEqual(guard.prompt_line(self.state, m, "p", "S9y"), "")
        self.assertEqual(guard.prompt_line(self.state, m, "other", "S9x"), "")
        self.assertIn("(repeat guard: repeat)", guard.prompt_line("", m, "p", "S9x"))
        with open(m, "a", encoding="utf-8") as f:
            f.write(json.dumps({"program": "p", "step": "S9x", "attempt": 2}) + "\n")
        self.assertEqual(guard.prompt_line(self.state, m, "p", "S9x"), "")


class LeanSettings(Base):
    def lean(self, hook, guard_cmd, hooks="1", shell=""):
        out = os.path.join(self.dir, "s.json")
        home = os.path.join(self.dir, "home")
        os.makedirs(home, exist_ok=True)
        args = [sys.executable, "-B", str(KIT / "lean_settings.py"), out, self.dir, hook, "1", hooks, "", "",
                os.path.join(self.dir, "m.json"), "", shell]
        if guard_cmd is not None:
            args.append(guard_cmd)
        env = dict(os.environ, HOME=home, CLAUDE_CONFIG_DIR=os.path.join(home, ".claude"))
        subprocess.run(args, check=True, env=env, capture_output=True)
        with open(out, encoding="utf-8") as f:
            return json.load(f)

    def test_both_hooks(self):
        d = self.lean('"/l/turn_budget.sh"', '"/l/guard.sh"')
        self.assertEqual(d["hooks"]["PostToolUse"], [{"matcher": "*", "hooks": [
            {"type": "command", "command": '"/l/turn_budget.sh"'}, {"type": "command", "command": '"/l/guard.sh"'}]}])
        self.assertEqual(d["hooks"]["PostToolUseFailure"], [{"matcher": "*", "hooks": [
            {"type": "command", "command": '"/l/guard.sh"'}]}])

    def test_guard_alone_with_powershell_shell(self):
        d = self.lean("", "& 'pwsh' -File 'g.ps1'", shell="powershell")
        self.assertEqual(list(d["hooks"]), ["PostToolUse", "PostToolUseFailure"])
        self.assertEqual(d["hooks"]["PostToolUseFailure"][0]["hooks"][0]["shell"], "powershell")

    def test_without_the_guard_argument_the_file_is_as_before(self):
        self.assertEqual(self.lean('"/l/turn_budget.sh"', None), self.lean('"/l/turn_budget.sh"', ""))
        d = self.lean('"/l/turn_budget.sh"', None)
        self.assertEqual(list(d["hooks"]), ["PostToolUse"])
        self.assertEqual(self.lean("", None, hooks="0").get("disableAllHooks"), True)
        self.assertNotIn("disableAllHooks", self.lean("", '"/l/guard.sh"', hooks="0"))


if __name__ == "__main__":
    unittest.main()
