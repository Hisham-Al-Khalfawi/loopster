"""Live screen data (OWNER-UX § 6f.2, 4.5 S009e): kit/engine/activity.py turns partial-message stream events into a
provisional `partial` event, marks a running tool call with its start time, tails the log of a `loopster/detach.sh` job
the running Bash call started or waits on (only `loopster/<name>.log` files detach.sh wrote, capped, masked), pages a
step's whole history across attempts and answers what to follow (running steps, or what the runner waits for).
server.py serves /api/live, /api/live-history and /api/live-follow only with a token holding view.live (no token
→ 403) and only when LOOPSTER_LIVE_VIEW=on (else 404), nothing streamed either way."""
import json
import os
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
from test_activity import STREAM, PLANTED, raw_file  # noqa: E402


def J(*objs):
    return "".join(json.dumps(o) + "\n" for o in objs)


def se(ev):
    return {"type": "stream_event", "event": ev, "session_id": "s1", "parent_tool_use_id": None}


INIT = {"type": "system", "subtype": "init", "model": "claude-opus-5-5", "session_id": "s1",
        "written_at": "2026-12-07T04:00:00Z"}
PARTIAL = [se({"type": "message_start", "message": {"id": "m7", "content": []}}),
           se({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
           se({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Reading the "}}),
           se({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "tests no"}})]
FULL = {"type": "assistant", "timestamp": "2026-12-07T04:00:05Z", "message": {"id": "m7", "content": [
    {"type": "text", "text": "Reading the tests now."}], "usage": {"input_tokens": 3, "output_tokens": 4}}}


def bash_call(cmd, cid="t9", ts="2026-12-07T04:00:10Z"):
    return {"type": "assistant", "timestamp": ts, "message": {"id": "m-" + cid, "content": [
        {"type": "tool_use", "id": cid, "name": "Bash", "input": {"command": cmd}}],
        "usage": {"input_tokens": 1, "output_tokens": 1}}}


def bash_result(cid="t9", text="ok", ts="2026-12-07T04:00:20Z"):
    return {"type": "user", "timestamp": ts, "message": {"content": [
        {"type": "tool_result", "tool_use_id": cid, "content": text, "is_error": False}]}}


class Loop:
    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="live."))
        self.loop = self.tmp / "loopster"
        (self.loop / ".state").mkdir(parents=True)

    def run(self, text, step="S004", attempt=1, program="demo", rung="opus-high"):
        live = raw_file(self.tmp, text, name="claude-loop-iter.Lv%s%d" % (step, attempt))
        (self.loop / ".state" / "current").write_text(
            "program=%s\nstep=%s\nattempt=%d\nrung=%s\nstarted=%d\nout=%s\n" % (program, step, attempt, rung,
                                                                               int(time.time()) - 60, live))
        return live

    def close(self):
        import shutil
        shutil.rmtree(self.tmp, True)


class PartialAndRunningTest(unittest.TestCase):
    def setUp(self):
        self.L = Loop()

    def tearDown(self):
        self.L.close()

    def test_partial_text_is_one_provisional_event_replaced_by_the_message(self):
        evs = activity.normalise(J(INIT, *PARTIAL).splitlines())
        self.assertEqual([e["kind"] for e in evs], ["start", "partial"])
        self.assertEqual(evs[-1]["text"], "Reading the tests")  # the unfinished last word held back
        evs = activity.normalise(J(INIT, *PARTIAL, FULL).splitlines())
        self.assertEqual([e["kind"] for e in evs], ["start", "message"])
        self.assertEqual(evs[1]["text"], "Reading the tests now.")

    def test_partial_secret_never_shown_half(self):
        half = PLANTED["anthropic"][:14]
        lines = J(INIT, PARTIAL[0], se({"type": "content_block_delta", "index": 0, "delta": {
            "type": "text_delta", "text": "key " + half}}))
        evs = activity.normalise(lines.splitlines())
        self.assertNotIn(half, json.dumps(evs))

    def test_live_answer_keeps_the_partial_for_the_next_poll(self):
        self.L.run(J(INIT, *PARTIAL))
        a = activity.live(self.L.loop, "demo", "S004")
        self.assertEqual((a["running"], a["partial"], a["next"]), (True, True, 1))
        self.assertEqual(a["events"][-1]["kind"], "partial")
        with open(self.L.run(J(INIT, *PARTIAL, FULL)), "a"):
            pass
        b = activity.live(self.L.loop, "demo", "S004", since=a["next"])
        self.assertEqual(([e["kind"] for e in b["events"]], b["partial"], b["next"]), (["message"], False, 2))

    def test_running_call_marked_with_its_start(self):
        self.L.run(J(INIT, bash_call("sleep 100")))
        a = activity.live(self.L.loop, "demo", "S004")
        call = [e for e in a["events"] if e["kind"] == "tool_call"][0]
        self.assertTrue(call["running"])
        self.assertEqual(call["started"], call["t"])
        self.assertEqual((a["running_call"]["i"], a["running_call"]["tool"]), (call["i"], "Bash"))
        self.L.run(J(INIT, bash_call("sleep 100"), bash_result()))
        b = activity.live(self.L.loop, "demo", "S004")
        self.assertIsNone(b["running_call"])
        self.assertNotIn("running", [e for e in b["events"] if e["kind"] == "tool_call"][0])


class JobTailTest(unittest.TestCase):
    def setUp(self):
        self.L = Loop()
        loop = self.L.loop
        (loop / "selftest.pid").write_text("123\n")
        (loop / "selftest.log").write_text("".join("line %d\n" % i for i in range(500)) +
                                           "token=%s\n" % PLANTED["github"])

    def tearDown(self):
        self.L.close()

    def test_names_of_detach_and_waitpid_calls(self):
        for cmd, name in (("loopster/detach.sh selftest bash kit/selftest.sh", "selftest"),
                          ("cd /x && ./loopster/waitpid.sh build 600; cat loopster/build.log", "build"),
                          ("pwsh -File loopster/detach.ps1 st2 x", "st2"),
                          ("bash kit/selftest.sh", None), ("loopster/waitpid.sh ../etc 5", None)):
            self.assertEqual(activity.job_name(cmd), name, cmd)

    def test_running_waitpid_call_sends_the_log_tail_masked(self):
        self.L.run(J(INIT, bash_call("loopster/waitpid.sh selftest 600")))
        a = activity.live(self.L.loop, "demo", "S004")
        job = a["job"]
        self.assertEqual(job["name"], "selftest")
        self.assertIn("line 499", job["text"])
        self.assertNotIn("line 0\n", job["text"])
        self.assertLessEqual(job["text"].count("\n"), activity.JOB_TAIL_LINES)
        self.assertNotIn(PLANTED["github"], json.dumps(a))
        self.L.run(J(INIT, bash_call("loopster/waitpid.sh selftest 600"), bash_result()))
        self.assertIsNone(activity.live(self.L.loop, "demo", "S004")["job"])

    def test_only_logs_detach_wrote_in_loop(self):
        loop = self.L.loop
        self.assertIsNone(activity.job_tail(loop, "nopid"))           # no pid file: not a detach.sh job
        (loop / "nopid.log").write_text("x\n")
        self.assertIsNone(activity.job_tail(loop, "nopid"))
        outside = self.L.tmp / "secret.txt"
        outside.write_text("outside\n")
        (loop / "lnk.pid").write_text("1\n")
        (loop / "lnk.log").symlink_to(outside)                      # a log that points outside loopster/: refused
        self.assertIsNone(activity.job_tail(loop, "lnk"))
        for bad in ("../secret", "/etc/passwd", "a/b", ""):
            self.assertIsNone(activity.job_tail(loop, bad))
        self.assertIsNotNone(activity.job_tail(loop, "selftest"))


class HistoryAndFollowTest(unittest.TestCase):
    def setUp(self):
        self.L = Loop()
        tmp = self.L.tmp
        activity.keep(self.L.loop, raw_file(tmp, STREAM), "demo", "S001", 1, rung="sonnet-high")
        activity.keep(self.L.loop, raw_file(tmp, STREAM), "demo", "S001", 2, rung="opus-high")
        self.n = len(activity.normalise(STREAM.splitlines()))

    def tearDown(self):
        self.L.close()

    def test_history_pages_across_two_attempts(self):
        ends = {1: {"outcome": "handoff", "why": "handed off: tests failed"}, 2: {"outcome": "ticked", "why": ""}}
        h = activity.history(self.L.loop, "demo", "S001", start=0, limit=self.n + 2, ends=ends)
        self.assertEqual([a["attempt"] for a in h["attempts"]], [1, 2])
        a1, a2 = h["attempts"]
        self.assertEqual((a1["rung"], a1["model"], a1["outcome"], a1["why"]),
                         ("sonnet-high", "claude-opus-5-5", "handoff", "handed off: tests failed"))
        self.assertEqual((a1["first"], a1["count"], a2["first"]), (0, self.n, self.n))
        self.assertEqual([e["g"] for e in h["events"]], list(range(self.n + 2)))
        self.assertEqual([e["a"] for e in h["events"][self.n:]], [2, 2])
        self.assertEqual((h["next"], h["more"], h["total"]), (self.n + 2, True, 2 * self.n))
        rest = activity.history(self.L.loop, "demo", "S001", start=h["next"], limit=1000, ends=ends)
        self.assertEqual(rest["events"][0]["g"], self.n + 2)
        self.assertEqual((rest["next"], rest["more"]), (2 * self.n, False))

    def test_removed_stream_keeps_summary_and_date(self):
        f = activity.stream_path(self.L.loop, "demo", "S001", 1)
        old = time.time() - 40 * 86400
        os.utime(f, (old, old))
        self.assertEqual(activity.prune(self.L.loop, 30, active="other"), 2 - 1)
        h = activity.history(self.L.loop, "demo", "S001")
        a1 = h["attempts"][0]
        self.assertEqual((a1["kept"], a1["count"], a1["first"]), (False, 0, 0))
        self.assertIsInstance(a1["removed"], int)
        self.assertEqual(a1["summary"]["events"], self.n)
        self.assertEqual(h["events"][0]["a"], 2)

    def test_keep_days_zero_keeps_every_stream(self):
        f = activity.stream_path(self.L.loop, "demo", "S001", 1)
        old = time.time() - 4000 * 86400
        os.utime(f, (old, old))
        self.assertEqual(activity.prune(self.L.loop, 0, active="other"), 0)
        self.assertTrue(f.exists())

    def test_follow_running_steps(self):
        self.L.run(J(INIT), step="S004", attempt=2)
        f = activity.follow(self.L.loop, alive=True)
        self.assertEqual(f["state"], "running")
        self.assertEqual([(r["step"], r["attempt"], r["rung"]) for r in f["running"]], [("S004", 2, "opus-high")])
        self.assertNotIn("out", f["running"][0])  # never the runner's temp path

    def test_follow_between_steps_and_during_a_usage_limit_wait(self):
        loop = self.L.loop
        (loop / "TASKS.md").write_text("<!-- program: demo -->\n# t\n## T1\n- [x] **S001** a\n- [ ] **S002** "
                                       "{rung:opus-high} b\n- [ ] **S003** c\n")
        f = activity.follow(loop, alive=True)
        self.assertEqual((f["state"], f["next"], f["program"], f["wait"]), ("between", "S002", "demo", None))
        (loop / ".state" / "wait").write_text("kind=usage\nuntil=%d\nreason=usage limit\nsince=%d\n" % (
            int(time.time()) + 600, int(time.time())))
        f = activity.follow(loop, alive=True)
        self.assertEqual((f["state"], f["wait"]["kind"], f["next"]), ("waiting", "usage", "S002"))
        self.assertGreater(f["wait"]["until"], time.time())
        (loop / "TASKS.md").write_text("<!-- program: demo -->\n- [x] **S001** a\n")
        (loop / "queue").mkdir()
        (loop / "queue" / "next-prog.md").write_text("x\n")
        (loop / ".state" / "wait").unlink()
        f = activity.follow(loop, alive=True)
        self.assertEqual((f["state"], f["next"], f["next_program"]), ("boundary", None, "next-prog"))
        self.assertEqual(activity.follow(loop, alive=False)["state"], "stopped")


try:
    import test_controls_api as base  # noqa: E402
    import server as web_server  # noqa: E402
except Exception:  # pragma: no cover - the engine tests above still run
    base = None


@unittest.skipIf(base is None or os.name == "nt", "POSIX server fixture")
class LiveRoutesTest(base.ControlsApiBase if base else unittest.TestCase):
    """The Live screen routes on a fixture platform: off by default (404 with the token), on through models.conf;
    no token → 403 before anything is read; a bad token → 401."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.loop = cls.new / "loopster"
        tmp = Path(tempfile.mkdtemp(prefix="liveweb."))
        activity.keep(cls.loop, raw_file(tmp, STREAM), "demo", "S001", 1)
        activity.keep(cls.loop, raw_file(tmp, STREAM), "demo", "S001", 2)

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

    def setting(self, on):
        conf = self.loop / "models.conf"
        text = conf.read_text() if conf.exists() else ""
        text = "".join(ln + "\n" for ln in text.splitlines() if not ln.startswith("LOOPSTER_LIVE_VIEW="))
        conf.write_text(text + ("LOOPSTER_LIVE_VIEW=on\n" if on else ""))

    def paths(self):
        q = "p=%s&program=active:demo&step=S001" % self.pid_new
        return ["/api/live?" + q + "&attempt=1", "/api/live-history?" + q + "&from=0&limit=5",
                "/api/live-follow?p=%s" % self.pid_new]

    def test_routes_have_view_live_rows(self):
        for p in ("/api/live", "/api/live-history", "/api/live-follow"):
            self.assertEqual(web_server.ROUTE_PERMS["GET " + p], "view.live")

    def test_off_is_404_and_no_token_403(self):
        self.setting(False)
        for path in self.paths():
            st, raw = self.ask(path)
            self.assertEqual(st, 404, path)
            self.assertNotIn(b"events", raw)
            self.setting(True)
            st, raw = self.ask(path, token=None)
            self.assertEqual(st, 403, path)
            self.assertNotIn(b"events", raw)
            self.assertNotIn(b"Bash", raw)
            self.assertEqual(self.ask(path, token="not-the-token-" + "z" * 20)[0], 401, path)
            self.setting(False)

    def test_on_with_token(self):
        self.setting(True)
        try:
            st, raw = self.ask(self.paths()[0])
            self.assertEqual(st, 200, raw[:200])
            d = json.loads(raw)
            self.assertEqual((d["attempt"], d["running"], d["partial"]), (1, False, False))
            st, raw = self.ask(self.paths()[1])
            self.assertEqual(st, 200, raw[:200])
            h = json.loads(raw)
            self.assertEqual(([a["attempt"] for a in h["attempts"]], h["next"], h["more"]), ([1, 2], 5, True))
            st, raw = self.ask(self.paths()[2])
            self.assertEqual(st, 200, raw[:200])
            self.assertIn(json.loads(raw)["state"], ("stopped", "between", "running", "boundary", "waiting"))
            st, _ = self.ask("/api/live-history?p=%s&program=active:demo&step=S001&from=x" % self.pid_new)
            self.assertEqual(st, 400)
        finally:
            self.setting(False)

    def test_platform_row_says_whether_the_live_screen_is_on(self):
        """4.5 S009f: /api/platforms carries live_view, so the page hides its Live item without a token."""
        def row():
            st, raw = self.ask("/api/platforms", token=None)
            self.assertEqual(st, 200)
            return next(r for r in json.loads(raw) if r.get("id") == self.pid_new)
        self.setting(False)
        self.assertIs(row().get("live_view"), False)
        self.setting(True)
        try:
            self.assertIs(row().get("live_view"), True)
        finally:
            self.setting(False)

    def test_page_loads_the_live_screen_script(self):
        st, raw = self.ask("/live.js", token=None)
        self.assertEqual(st, 200)
        self.assertIn(b"LoopLive", raw)
        st, raw = self.ask("/", token=None)
        self.assertIn(b'<script src="/live.js" defer></script>', raw)
        self.assertIn(b'id="live-open"', raw)


if __name__ == "__main__":
    unittest.main()
