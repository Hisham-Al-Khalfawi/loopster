"""Chat engine (4.1 S038, FEATURES § 12.8): `kit/engine/chat.py` targets (loop step note, background session,
cloud session; the channel only while its policy key is on), limits, the rate, one `claude` child at a time,
argv lists only, the per-platform log `loopster/.state/chat.jsonl` and `loop-kit chat send|targets|log`. A fake
`claude` on PATH records argv, stdin, cwd and CLAUDE_CONFIG_DIR; no real session is contacted."""
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
import chat  # noqa: E402
import cloud  # noqa: E402

BG = "0a1b2c3d-1111-2222-3333-444455556666"
COPY = "9f9f9f9f-aaaa-bbbb-cccc-ddddeeeeffff"
CSID = "session_01AbCdEfGh"
TASKS = ("# t\n\n## Context loading\n\n- x\n\n## A\n\n- [x] **S001** {rung:opus-high est:5m} done one\n"
         "- [ ] **S002** {rung:opus-high est:5m} two\n- [ ] **S003** {rung:opus-high est:5m} three\n")
FAKE_CLAUDE = r"""#!/usr/bin/env python3
import json, os, sys, time
argv = sys.argv[1:]
stdin = "" if sys.stdin is None or sys.stdin.closed else sys.stdin.read()
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps({"argv": argv, "stdin": stdin, "cwd": os.getcwd(),
                        "cfg": os.environ.get("CLAUDE_CONFIG_DIR", "")}) + "\n")
mode = os.environ.get("FAKE_MODE", "")
if "--resume" in argv:
    if mode == "copy":
        print("note: the session is in use; continuing in a copy " + os.environ["FAKE_COPY"])
    elif mode == "fail":
        sys.stderr.write("No conversation found (token sk-abcdefghijk)\n"); sys.exit(1)
    elif mode == "slow":
        time.sleep(5)
    else:
        print("Resumed in the background.")
    sys.exit(0)
sid = argv[argv.index("--cloud") + 1]
print(json.dumps({"ok": True, "session_id": sid}))
"""


class Base(unittest.TestCase):
    def setUp(self):
        cloud._tries.clear()
        self.tmp = Path(tempfile.mkdtemp(prefix="chat-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        self.kit = self.home / ".claude" / "loopster"
        self.kit.mkdir(parents=True)
        self.root = os.path.realpath(str(self.tmp / "projects" / "proj"))
        self.loop = Path(self.root, "loopster")
        (self.loop / ".state").mkdir(parents=True)
        (self.loop / "runner.sh").write_text("#!/bin/sh\n")
        (self.loop / "TASKS.md").write_text(TASKS)
        for f in KIT.glob("*.py"):                      # the platform's own controls.py applies the note
            shutil.copy(f, self.loop / f.name)
        (self.loop / ".gitignore").write_text(".state/\n")
        git = ["git", "-C", self.root, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(git[:3] + ["init", "-q"], check=True)
        subprocess.run(git[:3] + ["config", "user.name", "t"], check=True)
        subprocess.run(git[:3] + ["config", "user.email", "t@example.invalid"], check=True)
        subprocess.run(git + ["add", "loopster"], check=True)
        subprocess.run(git + ["commit", "-q", "-m", "init"], check=True)
        self.other = os.path.realpath(str(self.tmp / "projects" / "other"))
        os.makedirs(os.path.join(self.other, "loopster", ".state"))
        Path(self.other, "loopster", "runner.sh").write_text("#!/bin/sh\n")
        bindir = self.tmp / "bin"
        bindir.mkdir()
        fake = bindir / "claude"
        fake.write_text(FAKE_CLAUDE)
        fake.chmod(0o755)
        self.fake_log = self.tmp / "fake.log"
        env = {"HOME": str(self.home), "PATH": str(bindir) + os.pathsep + os.environ.get("PATH", ""),
               "LOOPSTER_HOME": str(self.kit), "LOOPSTER_CONFIG": str(self.tmp / "none.env"),
               "LOOPSTER_POLICY": str(self.kit / "policy.json"), "FAKE_LOG": str(self.fake_log),
               "LOOPSTER_WEB_ROOTS": str(self.tmp / "projects"), "FAKE_MODE": "", "FAKE_COPY": COPY,
               "LOOPSTER_CONTROLS_ACTOR": "tester", "LOOPSTER_CLAUDE_BIN": str(fake)}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.pid = chat.platform_id(self.root)
        self.now = 1_800_000_000.0

    def sessions(self, **over):
        s = {"kind": "background", "session_id": BG, "alive": False, "cwd": self.root, "account": "default",
             "name": "bg one", "platform": self.pid, "root": self.root, "actions": ["message"]}
        s.update(over)
        return lambda: {"accounts": [{"label": "default", "error": None, "sessions": [s]}], "errors": []}

    def calls(self):
        if not self.fake_log.exists():
            return []
        return [json.loads(x) for x in self.fake_log.read_text().splitlines()]

    def send(self, target, text, **kw):
        kw.setdefault("now", self.now)
        kw.setdefault("collect", self.sessions())
        return chat.send(self.root, target, text, **kw)


class TargetTest(Base):
    def test_parse(self):
        self.assertEqual(chat.parse_target("note"), ("note", None))
        self.assertEqual(chat.parse_target("note:S002"), ("note", "S002"))
        self.assertEqual(chat.parse_target("bg:" + BG.upper()), ("bg", BG))
        self.assertEqual(chat.parse_target("cloud:" + CSID), ("cloud", CSID))
        self.assertEqual(chat.parse_target("channel:0123456789abcdef"), ("channel", "0123456789abcdef"))
        for bad in ("", "bg", "bg:nope", "note:S0;x", "cloud:https://x", "shell:ls", "channel:XYZ", None, 5):
            with self.assertRaises(chat.ChatError, msg=repr(bad)):
                chat.parse_target(bad)

    def test_targets_lists_this_project_only(self):
        cloud.add(CSID, title="c one", platform=self.pid)
        cloud.add("session_02OtherOther", title="c two", platform=chat.platform_id(self.other))
        other_bg = dict(kind="background", session_id=COPY, alive=False, cwd=self.other, account="default",
                        platform=chat.platform_id(self.other), actions=["message"])
        coll = self.sessions()
        data = coll()
        data["accounts"][0]["sessions"].append(other_bg)
        data["accounts"][0]["sessions"].append(dict(other_bg, session_id=None, platform=self.pid, actions=[]))
        t = chat.targets(self.root, collect=lambda: data)
        self.assertEqual(t["project"], self.pid)
        self.assertEqual([x["target"] for x in t["targets"]],
                         ["note:S002", "note:S003", "bg:" + BG, "cloud:" + CSID])
        self.assertTrue(t["targets"][0]["default"])
        self.assertFalse(t["channel"])
        self.assertIn("next attempt", t["note_running"])


class LimitTest(Base):
    def test_text_checks(self):
        chat.check_text("a\tb\nc", "bg")
        chat.check_text("-ok", "cloud")
        refused = [("", "bg"), ("x" * 4001, "bg"), ("a\x01b", "bg"), ("a\x00", "cloud"), ("/help", "bg"),
                   ("!ls", "bg"), ("--model x", "bg"), ("  /x", "channel"), ("/x", "cloud"), ("!x", "cloud"),
                   ("two\nlines", "note"), ("x" * 1001, "note")]
        for text, kind in refused:
            with self.assertRaises(chat.ChatError, msg=repr((text[:20], kind))):
                chat.check_text(text, kind)

    def test_cmd_metacharacters_refused_for_claude_cmd(self):
        for ch in '"%^&|<>':
            with self.assertRaises(chat.ChatError):
                chat.check_text("a %s b" % ch, "bg", exe="C:/x/claude.cmd")
        chat.check_text('a & "b"', "bg", exe="C:/x/claude.exe")

    def test_rate_ten_a_minute(self):
        for i in range(10):
            r = self.send("note", "n%d" % i, now=self.now + i)
            self.assertTrue(r["ok"], r)
        with self.assertRaises(chat.RateLimited):
            self.send("note", "eleven", now=self.now + 30)
        self.assertTrue(self.send("note", "later", now=self.now + 61)["ok"])

    def test_channel_off_refused(self):
        with self.assertRaises(chat.Refused) as c:
            self.send("channel:0123456789abcdef", "hi")
        self.assertIn("channel is off", str(c.exception))
        self.assertEqual(chat.read_log(self.root), [])


class NoteTest(Base):
    def test_default_note_reaches_next_step(self):
        r = self.send("note", "use the fast path")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["target"], "note:S002")
        tasks = (self.loop / "TASKS.md").read_text()
        self.assertIn("- [ ] **S002** {rung:opus-high est:5m} two\n  - Note from", tasks)
        self.assertIn("use the fast path", tasks)
        log = chat.read_log(self.root)
        self.assertEqual(len(log), 1)
        e = log[0]
        self.assertEqual((e["target"], e["text"], e["from"], e["actor"]),
                         ("note:S002", "use the fast path", "user", "tester"))
        self.assertTrue(e["result"].startswith("added"), e)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(os.stat(chat.log_path(self.root)).st_mode), 0o600)
        audit = (self.loop / ".state" / "controls.log").read_text()
        self.assertIn('"kind": "chat"', audit)
        self.assertNotIn("fast path", audit.split('"kind": "chat"')[-1])

    def test_note_on_done_step_refused_and_logged(self):
        r = self.send("note:S001", "late")
        self.assertFalse(r["ok"])
        self.assertIn("done", r["result"])
        self.assertNotIn("Note from", (self.loop / "TASKS.md").read_text().split("**S002**")[0])

    def test_runner_active_queues(self):
        with mock.patch.object(chat, "_runner_active", return_value=True):
            r = self.send("note:S003", "later please")
        self.assertTrue(r["ok"], r)
        self.assertIn("between attempts", r["result"])

    def test_note_has_no_command_line_text(self):
        seen = []
        real = subprocess.run

        def spy(argv, **kw):
            seen.append((argv, kw.get("input")))
            return real(argv, **kw)
        self.send("note:S003", "secret-ish words", run=spy)
        self.assertTrue(seen)
        argv, stdin = seen[0]
        self.assertIsInstance(argv, list)
        self.assertNotIn("secret-ish words", " ".join(argv))
        self.assertEqual(stdin, "secret-ish words")


class BackgroundTest(Base):
    def test_argv_env_cwd(self):
        r = self.send("bg:" + BG, "carry on, please")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["result"], "sent")
        c = self.calls()[-1]
        self.assertEqual(c["argv"], ["--resume", BG, "--bg", "carry on, please"])
        self.assertEqual(os.path.realpath(c["cwd"]), self.root)

    def test_copy_reported(self):
        os.environ["FAKE_MODE"] = "copy"
        r = self.send("bg:" + BG, "go")
        self.assertTrue(r["ok"])
        self.assertEqual(r["result"], "Claude Code started a copy: " + COPY)
        self.assertEqual(r["copy"], COPY)

    def test_failure_masked(self):
        os.environ["FAKE_MODE"] = "fail"
        r = self.send("bg:" + BG, "go")
        self.assertFalse(r["ok"])
        self.assertIn("No conversation found", r["result"])
        self.assertNotIn("sk-abcdefghijk", r["result"])
        self.assertNotIn("sk-abcdefghijk", chat.log_path(self.root).read_text())

    def test_not_eligible(self):
        for over in ({"alive": True, "pid": 5, "actions": []}, {"platform": "x-000000"},
                     {"actions": []}):
            with self.assertRaises(chat.NotFound, msg=repr(over)):
                self.send("bg:" + BG, "go", collect=self.sessions(**over))
        with self.assertRaises(chat.ChatError):
            self.send("bg:" + BG, "go", collect=self.sessions(cwd=str(self.tmp / "gone")))
        self.assertEqual(self.calls(), [])

    def test_timeout(self):
        os.environ["FAKE_MODE"] = "slow"
        with mock.patch.object(chat, "BG_TIMEOUT", 1):
            r = self.send("bg:" + BG, "go")
        self.assertFalse(r["ok"])
        self.assertIn("did not answer", r["result"])

    def test_one_child_at_a_time(self):
        self.assertTrue(cloud._child_lock.acquire(blocking=False))
        try:
            with self.assertRaises(chat.Busy):
                self.send("bg:" + BG, "go")
        finally:
            cloud._child_lock.release()
        self.assertEqual(self.calls(), [])


class CloudTargetTest(Base):
    def test_message_on_stdin(self):
        cloud.add(CSID, title="c", platform=self.pid)
        r = self.send("cloud:" + CSID, "-dash is fine here")
        self.assertTrue(r["ok"], r)
        c = self.calls()[-1]
        self.assertEqual(c["stdin"], "-dash is fine here")
        self.assertNotIn("-dash is fine here", c["argv"])

    def test_other_project_refused(self):
        cloud.add(CSID, title="c", platform=chat.platform_id(self.other))
        with self.assertRaises(chat.NotFound):
            self.send("cloud:" + CSID, "hi")
        with self.assertRaises(chat.NotFound):
            self.send("cloud:session_09Unknown1", "hi")


class LogTest(Base):
    def test_trim_and_read(self):
        for i in range(chat.LOG_KEEP + 12):
            chat.append_log(self.root, {"time": i, "actor": "a", "target": "note:S002", "text": "t%d" % i,
                                        "result": "ok", "from": "user"})
        rows = chat.read_log(self.root, n=0)
        self.assertEqual(len(rows), chat.LOG_KEEP)
        self.assertEqual(rows[-1]["text"], "t%d" % (chat.LOG_KEEP + 11))
        self.assertEqual([r["text"] for r in chat.read_log(self.root, n=2)],
                         ["t%d" % (chat.LOG_KEEP + 10), "t%d" % (chat.LOG_KEEP + 11)])

    def test_byte_cap(self):
        big = "x" * 3900
        for i in range(400):
            chat.append_log(self.root, {"time": i, "actor": "a", "target": "bg:" + BG, "text": big,
                                        "result": "sent", "from": "user"})
        self.assertLessEqual(chat.log_path(self.root).stat().st_size, chat.LOG_BYTES)

    def test_junk_lines_skipped(self):
        p = chat.log_path(self.root)
        p.write_text('nope\n{"time": 1, "target": "note:S002", "text": "a", "result": "ok", "from": "user"}\n[]\n')
        self.assertEqual([r["text"] for r in chat.read_log(self.root)], ["a"])


class CliTest(Base):
    def run_cli(self, *argv, stdin=None):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(sys, "stdin", io.StringIO(stdin or "")):
            rc = chat.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_send_targets_log(self):
        rc, out, err = self.run_cli("send", "--project", self.root, "--target", "note:S003", "from the cli")
        self.assertEqual(rc, 0, err)
        self.assertIn("note:S003", out)
        rc, out, _ = self.run_cli("send", "--project", self.root, "--file", "-", stdin="via stdin")
        self.assertEqual(rc, 0)
        rc, out, _ = self.run_cli("log", "--project", self.root, "--json")
        rows = json.loads(out)
        self.assertEqual([r["text"] for r in rows], ["from the cli", "via stdin"])
        rc, out, _ = self.run_cli("log", "--project", self.root, "--n", "1")
        self.assertIn("via stdin", out)
        self.assertNotIn("from the cli", out)
        with mock.patch.object(chat.sessions, "collect", return_value={"accounts": [], "errors": []}):
            rc, out, _ = self.run_cli("targets", "--project", self.root, "--json")
        self.assertEqual(json.loads(out)["targets"][0]["target"], "note:S002")

    def test_refusal_exit_code(self):
        rc, _, err = self.run_cli("send", "--project", self.root, "--target", "bg:nope", "x")
        self.assertEqual(rc, 2)
        self.assertIn("chat:", err)

    def test_loop_kit_wrapper(self):
        p = subprocess.run([str(KIT / "bin" / "loopster"), "chat", "log", "--project", self.root, "--json"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), [])


if __name__ == "__main__":
    unittest.main()
