"""Step work view data (OWNER-UX § 6f, 4.5 S008): kit/engine/activity.py keeps each attempt's stream under
loopster/.state/activity/ (gzip, size cap, retention, archive summary), normalises it into events and masks
credentials; server.py serves /api/activity and /api/diff only with a token holding view.work (no token → 403,
nothing streamed). Fixtures: the recorded stream activity_stream.jsonl (tool calls, errors, a todo update), a retry
(two attempts), a huge output, planted secrets (built here, never written into a fixture file)."""
import gzip
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from engine import activity  # noqa: E402

STREAM = (HERE / "activity_stream.jsonl").read_text(encoding="utf-8")
WEB_TOKEN = "w3b-token-" + "q" * 30
# planted secrets: assembled at run time so no fixture or source line holds a key-shaped value
PLANTED = {
    "anthropic": "sk-" + "ant-api03-" + "PLANTEDa1b2c3d4e5f6g7h8",
    "github": "gh" + "p_" + "PLANTEDzyxwvutsrqponmlkjihg",
    "bearer": "PLANTEDbearer" + "9" * 20,
    "password": "PLANTEDpw" + "hunter2x",
    "urlpass": "PLANTEDurlpw77",
    "aws": "AKIA" + "PLANTED0123456789"[:16].upper(),
    "web": WEB_TOKEN,
}


def secret_stream(web=WEB_TOKEN):
    """A stream whose command, output, text and final message carry every planted secret (WEB: the web token)."""
    p = dict(PLANTED, web=web)
    cmd = ("export ANTHROPIC_API_KEY=%s; curl -H 'Authorization: Bearer %s' https://bob:%s@example.org/x "
           "--password %s; echo %s %s" % (p["anthropic"], p["bearer"], p["urlpass"], p["password"], p["github"],
                                         p["aws"]))
    out = "token=%s\nX-Loop-Token: %s\npassword: %s\n-----BEGIN RSA PRIVATE KEY-----\nMIIEPLANTED\n" \
          "-----END RSA PRIVATE KEY-----" % (p["github"], p["web"], p["password"])
    lines = [
        {"type": "system", "subtype": "init", "model": "claude-opus-5-5", "session_id": "s2",
         "written_at": "2026-12-07T04:00:00Z"},
        {"type": "assistant", "timestamp": "2026-12-07T04:00:01Z", "message": {"id": "m1", "content": [
            {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": cmd, "description": "call"}}],
            "usage": {"input_tokens": 5, "output_tokens": 5}}},
        {"type": "user", "timestamp": "2026-12-07T04:00:02Z", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": out, "is_error": False}]}},
        {"type": "assistant", "timestamp": "2026-12-07T04:00:03Z", "message": {"id": "m2", "content": [
            {"type": "text", "text": "The key is %s and the web token %s" % (p["anthropic"], p["web"])}],
            "usage": {"input_tokens": 5, "output_tokens": 5}}},
        {"type": "result", "subtype": "success", "is_error": False, "result": "done; secret=%s" % p["password"]},
    ]
    return "\n".join(json.dumps(x) for x in lines) + "\nError: Authorization: Basic %s\n" % p["bearer"]


def raw_file(tmp, text, name="claude-loop-iter.Ab12Cd"):
    p = Path(tmp) / name
    p.write_text(text, encoding="utf-8")
    return p


class NormaliseTest(unittest.TestCase):
    def test_recorded_stream(self):
        evs = activity.normalise(STREAM.splitlines())
        kinds = [e["kind"] for e in evs]
        self.assertEqual(kinds, ["start", "thinking", "tool_call", "tool_result", "todo", "tool_result", "tool_call",
                                 "tool_result", "tool_call", "tool_result", "tool_call", "tool_result", "error",
                                 "message", "end"])
        self.assertTrue(set(kinds) <= set(activity.KINDS))
        call = evs[2]
        self.assertEqual((call["tool"], call["detail"]), ("Bash", "Find the next step"))
        self.assertIn("loopster/TASKS.md", call["target"])
        self.assertEqual(evs[3]["status"], "ok")
        self.assertEqual(evs[4]["summary"], "3 to-dos: 1 done, 1 in progress")
        self.assertEqual([t["status"] for t in evs[4]["todos"]], ["completed", "in_progress", "pending"])
        self.assertEqual((evs[6]["tool"], evs[6]["target"]), ("Edit", "/repo/src/app.py"))
        self.assertEqual(evs[9]["status"], "exit 1")
        self.assertIn("F.", evs[9]["summary"])  # the first line after "Exit code 1"
        self.assertEqual((evs[11]["tool"], evs[11]["status"]), ("Read", "error"))
        self.assertIn("529", evs[12]["summary"])
        self.assertEqual((evs[14]["status"], evs[14]["turns"]), ("ok", 7))
        toks = [e["tokens"] for e in evs]
        self.assertEqual(toks, sorted(toks))
        self.assertEqual(toks[-1], 2050 + 2170 + 2240 + 2280 + 2370 + 2465)  # one count per message id
        self.assertEqual(evs[1]["t"], 1796613335.0)  # 2026-12-07T03:15:35Z
        self.assertEqual(evs[12]["t"], evs[11]["t"])  # a line without a time keeps the last one
        self.assertEqual([e["i"] for e in evs], list(range(len(evs))))
        s = activity.summarise(evs)
        self.assertEqual((s["files"], s["tools"]["Bash"], s["errors"], s["outcome"]), (["/repo/src/app.py"], 2, 3, "ok"))
        self.assertEqual(s["secs"], 39)

    def test_masking_covers_every_planted_secret(self):
        evs = activity.normalise(secret_stream().splitlines(), secrets=(WEB_TOKEN,))
        blob = json.dumps(evs)
        for name, val in PLANTED.items():
            self.assertNotIn(val, blob, name)
        self.assertNotIn("MIIEPLANTED", blob)
        self.assertIn("Authorization: Bearer ***", blob)
        self.assertIn("https://bob:***@example.org", blob)
        self.assertEqual(evs[-1]["kind"], "error")

    def test_mask_keeps_plain_text(self):
        for text in ("Ran 12 tests in 0.3s", "the token bucket refills", "git commit -m 'fix: x [S001]'",
                     "password reset page"):
            self.assertEqual(activity.mask(text), text)


class KeepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="act."))
        self.loop = self.tmp / "loopster"
        self.loop.mkdir()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, True)

    def test_keep_gzips_and_summarises(self):
        raw = raw_file(self.tmp, STREAM)
        s = activity.keep(self.loop, raw, "demo", "S001", 1, rung="opus-high")
        p = self.loop / ".state/activity/demo/S001-a1.jsonl.gz"
        self.assertTrue(p.exists())
        self.assertEqual(gzip.decompress(p.read_bytes()).decode(), STREAM)
        self.assertEqual((s["outcome"], s["rung"], s["truncated"], s["files"]), ("ok", "opus-high", False,
                                                                                 ["/repo/src/app.py"]))
        self.assertTrue((self.loop / ".state/activity/demo/S001-a1.json").exists())

    def test_retry_two_attempts_and_a_resumed_one(self):
        activity.keep(self.loop, raw_file(self.tmp, STREAM.replace('"is_error":false,"duration_ms"',
                                                                   '"is_error":true,"duration_ms"')),
                      "demo", "S002", 1)
        activity.keep(self.loop, raw_file(self.tmp, STREAM), "demo", "S002", 2)
        atts = activity.attempts(self.loop, "demo", "S002")
        self.assertEqual([(a["attempt"], a["kept"], a["running"]) for a in atts], [(1, True, False), (2, True, False)])
        first = activity.events(self.loop, "demo", "S002", attempt=1)
        self.assertEqual((first["attempt"], first["summary"]["outcome"]), (1, "error"))
        latest = activity.events(self.loop, "demo", "S002")
        self.assertEqual((latest["attempt"], latest["summary"]["outcome"]), (2, "ok"))
        # the same attempt number again (a resumed session): appended after a segment line
        activity.keep(self.loop, raw_file(self.tmp, STREAM), "demo", "S002", 2)
        again = activity.events(self.loop, "demo", "S002", attempt=2, limit=2000)
        self.assertEqual([e["kind"] for e in again["events"]].count("segment"), 1)
        self.assertEqual(again["summary"]["segments"], 2)

    def test_since_and_limit(self):
        activity.keep(self.loop, raw_file(self.tmp, STREAM), "demo", "S001", 1)
        a = activity.events(self.loop, "demo", "S001", since=0, limit=5)
        self.assertEqual((len(a["events"]), a["next"], a["more"]), (5, 5, True))
        b = activity.events(self.loop, "demo", "S001", since=a["next"], limit=500)
        self.assertEqual((b["events"][0]["i"], b["next"], b["more"]), (5, 15, False))
        c = activity.events(self.loop, "demo", "S001", since=15)
        self.assertEqual((c["events"], c["next"]), ([], 15))

    def test_huge_output_is_capped(self):
        lines = STREAM.splitlines()
        extra = [json.dumps({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "toolu_1", "content": "x" * n, "is_error": False}]}})
            for n in [300 * 1024] + [15 * 1024] * 100]  # one huge line (strings cut), then 1.5 MB of output
        text = "\n".join(lines[:5] + extra + lines[5:]) + "\n"
        raw = raw_file(self.tmp, text)
        s = activity.keep(self.loop, raw, "demo", "S003", 1, max_mb=1)
        body = gzip.decompress((self.loop / ".state/activity/demo/S003-a1.jsonl.gz").read_bytes())
        self.assertLessEqual(len(body), 1024 * 1024 + 4096)
        self.assertTrue(s["truncated"])
        evs = activity.normalise(body.decode().splitlines())
        self.assertIn("truncated", [e["kind"] for e in evs])
        self.assertEqual(evs[-1]["kind"], "end")  # the final result line survives the cap
        long_result = next(e for e in evs if e["kind"] == "tool_result" and "characters cut" in e["text"])
        self.assertLessEqual(len(long_result["text"]), activity.TEXT_CAP)
        self.assertEqual(s["raw_bytes"], len(text.encode()))

    def test_prune_keeps_the_active_program_and_summaries(self):
        activity.keep(self.loop, raw_file(self.tmp, STREAM), "old", "S001", 1)
        activity.keep(self.loop, raw_file(self.tmp, STREAM), "cur", "S001", 1)
        past = time.time() - 40 * 86400
        for prog in ("old", "cur"):
            os.utime(self.loop / (".state/activity/%s/S001-a1.jsonl.gz" % prog), (past, past))
        self.assertEqual(activity.prune(self.loop, 30, active="cur"), 1)
        self.assertFalse((self.loop / ".state/activity/old/S001-a1.jsonl.gz").exists())
        self.assertTrue((self.loop / ".state/activity/cur/S001-a1.jsonl.gz").exists())
        s = json.loads((self.loop / ".state/activity/old/S001-a1.json").read_text())
        self.assertIsInstance(s["removed"], int)
        self.assertEqual(activity.attempts(self.loop, "old", "S001")[0]["kept"], False)

    def test_archive_summary_holds_no_secret(self):
        activity.keep(self.loop, raw_file(self.tmp, secret_stream()), "demo", "S001", 1)
        activity.keep(self.loop, raw_file(self.tmp, STREAM), "demo", "S002", 1)
        dest = self.tmp / "archive"
        self.assertTrue(activity.archive(self.loop, "demo", dest))
        rows = json.loads((dest / "activity.json").read_text())["attempts"]
        self.assertEqual([(r["step"], r["attempt"]) for r in rows], [("S001", 1), ("S002", 1)])
        blob = (dest / "activity.json").read_text()
        for name, val in PLANTED.items():
            if name != "web":
                self.assertNotIn(val, blob, name)
        self.assertFalse(activity.archive(self.loop, "none", self.tmp / "a2"))

    def test_running_attempt_reads_only_runner_files(self):
        st = self.loop / ".state"
        st.mkdir(parents=True, exist_ok=True)
        live = raw_file(self.tmp, STREAM.splitlines()[0] + "\n" + STREAM.splitlines()[1] + "\n")
        (st / "current").write_text("program=demo\nstep=S004\nattempt=1\nrung=opus-high\nout=%s\n" % live)
        a = activity.events(self.loop, "demo", "S004")
        self.assertEqual((a["running"], a["attempt"], len(a["events"])), (True, 1, 1))
        with open(live, "a") as f:
            f.write(STREAM.splitlines()[2] + "\n")
        b = activity.events(self.loop, "demo", "S004", since=a["next"])
        self.assertEqual([e["kind"] for e in b["events"]], ["thinking"])
        other = self.tmp / "notes.txt"
        other.write_text(STREAM)
        (st / "current").write_text("program=demo\nstep=S004\nattempt=1\nout=%s\n" % other)
        self.assertEqual(activity.events(self.loop, "demo", "S004")["events"], [])
        link = self.tmp / "claude-loop-iter.Lnk123"
        link.symlink_to(other)
        (st / "current").write_text("program=demo\nstep=S004\nattempt=1\nout=%s\n" % link)
        self.assertEqual(activity.running(self.loop), [])

    def test_bad_names_refused(self):
        for prog, step in (("../x", "S001"), ("demo", "../S001"), ("demo", "S001/x"), ("", "S001")):
            with self.assertRaises(ValueError):
                activity.events(self.loop, prog, step)

    def test_cli_keep_and_archive(self):
        raw = raw_file(self.tmp, STREAM)
        r = subprocess.run([sys.executable, "-B", str(KIT / "engine/activity.py"), "keep", "--loop", str(self.loop),
                            "--raw", str(raw), "--program", "demo", "--step", "S001", "--attempt", "3",
                            "--max-mb", "5", "--keep-days", "30"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.loop / ".state/activity/demo/S001-a3.jsonl.gz").exists())
        r = subprocess.run([sys.executable, "-B", str(KIT / "engine/activity.py"), "archive", "--loop",
                            str(self.loop), "--program", "demo", "--dest", str(self.tmp / "ar")],
                           capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "1")
        r = subprocess.run([sys.executable, "-B", str(KIT / "engine/activity.py"), "keep", "--loop", str(self.loop),
                            "--raw", str(raw), "--program", "../x", "--step", "S001", "--attempt", "1"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


class DiffTest(unittest.TestCase):
    def test_step_commit_diff_masked_and_capped(self):
        tmp = Path(tempfile.mkdtemp(prefix="actdiff."))
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, True))
        g = lambda *a: subprocess.run(["git", "-C", str(tmp)] + list(a), check=True, capture_output=True)  # noqa
        g("init", "-q")
        g("config", "user.email", "t@example.invalid")
        g("config", "user.name", "t")
        (tmp / "a.txt").write_text("one\n")
        g("add", "a.txt")
        g("commit", "-qm", "init")
        (tmp / "a.txt").write_text("two\napi_key = %s\n" % PLANTED["anthropic"])
        (tmp / "big.txt").write_text("y\n" * 100000)
        g("add", "a.txt", "big.txt")
        g("commit", "-qm", "feat: x [S001]")
        sha = subprocess.run(["git", "-C", str(tmp), "rev-parse", "--short", "HEAD"], capture_output=True,
                             text=True).stdout.strip()
        d = activity.diffs(tmp, [{"sha": sha, "subject": "feat: x [S001]", "time": 1}, {"sha": "../x"}])
        self.assertEqual(len(d["commits"]), 1)
        files = {f["path"]: f for f in d["commits"][0]["files"]}
        self.assertEqual(set(files), {"a.txt", "big.txt"})
        self.assertEqual((files["a.txt"]["add"], files["a.txt"]["del"]), (2, 1))
        self.assertNotIn(PLANTED["anthropic"], json.dumps(d))
        self.assertEqual((files["big.txt"]["status"], files["big.txt"]["cut"]), ("added", True))
        self.assertLessEqual(len(files["big.txt"]["patch"].encode()), activity.DIFF_FILE_CAP)


try:
    import test_controls_api as base  # noqa: E402
    import server as web_server  # noqa: E402
except Exception:  # pragma: no cover - the engine tests above still run
    base = None


@unittest.skipIf(base is None or os.name == "nt", "POSIX server fixture")
class WorkRoutesTest(base.ControlsApiBase if base else unittest.TestCase):
    """The token-only routes on a fixture platform: kept attempts of S001, a commit naming it with a planted
    secret; no token → 403 and no event data; the admin token → masked events and diffs."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        loop = cls.new / "loopster"
        tmp = Path(tempfile.mkdtemp(prefix="actweb."))
        activity.keep(loop, raw_file(tmp, secret_stream(web=base.TOKEN)), "demo", "S001", 1)
        activity.keep(loop, raw_file(tmp, STREAM), "demo", "S001", 2)
        (cls.new / "f").write_text("x\npassword=%s\n" % PLANTED["password"])
        subprocess.run(["git", "-C", str(cls.new), "commit", "-qam", "feat: one [S001]"], check=True,
                       capture_output=True)

    def ask(self, path, token=base.TOKEN if base else None):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        h = {"Host": "127.0.0.1:%d" % self.port}
        if token:
            h["X-Loop-Token"] = token
        c.request("GET", path, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, raw

    def paths(self):
        q = "p=%s&program=active:demo&step=S001" % self.pid_new
        return ["/api/activity?" + q, "/api/activity?" + q + "&attempt=1&since=0",
                "/api/activity?" + q + "&attempt=2&since=3&limit=2", "/api/diff?" + q]

    def test_routes_have_view_work_rows(self):
        self.assertEqual(web_server.ROUTE_PERMS["GET /api/activity"], "view.work")
        self.assertEqual(web_server.ROUTE_PERMS["GET /api/diff"], "view.work")

    def test_no_token_is_403_and_nothing_streamed(self):
        for path in self.paths():
            st, raw = self.ask(path, token=None)
            self.assertEqual(st, 403, path)
            self.assertNotIn(b"events", raw)
            self.assertNotIn(b"Bash", raw)
            self.assertLess(len(raw), 200)
            st, _ = self.ask(path, token="not-the-token-" + "z" * 20)
            self.assertEqual(st, 401, path)

    def test_with_token_events_and_diffs_masked(self):
        st, raw = self.ask(self.paths()[1])
        self.assertEqual(st, 200)
        d = json.loads(raw)
        self.assertEqual(([a["attempt"] for a in d["attempts"]], d["attempt"]), ([1, 2], 1))
        self.assertIn("tool_call", [e["kind"] for e in d["events"]])
        st, raw2 = self.ask(self.paths()[2])
        d2 = json.loads(raw2)
        self.assertEqual((d2["attempt"], [e["i"] for e in d2["events"]], d2["next"], d2["more"]), (2, [3, 4], 5, True))
        st, raw3 = self.ask(self.paths()[3])
        self.assertEqual(st, 200)
        d3 = json.loads(raw3)
        self.assertEqual([c["subject"] for c in d3["commits"]], ["feat: one [S001]"])
        self.assertIn(b"web token ***", raw)  # the server's own token, planted in the stream
        for blob in (raw, raw2, raw3, self.ask(self.paths()[0])[1]):
            for name, val in PLANTED.items():
                self.assertNotIn(val.encode(), blob, name)
            self.assertNotIn(base.TOKEN.encode(), blob)

    def test_bad_arguments(self):
        q = "p=%s&program=active:demo" % self.pid_new
        for extra, code in (("&step=../x", 400), ("&step=S001&attempt=x", 400), ("&step=S001&since=-1", 400),
                            ("&step=S099", 200)):
            st, raw = self.ask("/api/activity?" + q + extra)
            self.assertEqual(st, code, extra)
        st, _ = self.ask("/api/activity?p=%s&program=/etc&step=S001" % self.pid_new)
        self.assertEqual(st, 400)


if __name__ == "__main__":
    unittest.main()
