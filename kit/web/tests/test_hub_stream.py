"""The machine's Live screen stream (HUB-REMOTE.md § 2.3): `--dump follow <id> [pins]` prints one frame (a JSON line)
every 2 s with the follow answer and the new events of the running attempts and the pinned steps' latest attempts;
a frame is at most 512 KB (older events dropped first, `cut`); the stream ends on a closed stdin, a broken stdout or
after 30 minutes."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(KIT, "engine"))
sys.path.insert(0, HERE)
import activity  # noqa: E402
import hub  # noqa: E402
import server as web_server  # noqa: E402
from test_model import BETA, write  # noqa: E402

INIT = {"type": "system", "subtype": "init", "model": "claude-opus-5-5", "session_id": "s1",
        "written_at": "2026-12-07T04:00:00Z"}


def said(text, n, ts="2026-12-07T04:00:05Z"):
    return {"type": "assistant", "timestamp": ts, "message": {"id": "m%d" % n, "content": [
        {"type": "text", "text": text}], "usage": {"input_tokens": 1, "output_tokens": 1}}}


def lines(*objs):
    return "".join(json.dumps(o) + "\n" for o in objs)


def git(root, *args):
    subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false"] + list(args), check=True, capture_output=True)


class Closed:
    """A stdin that is already closed (EOF at once)."""

    def read(self, n=-1):
        return b""


class Broken(io.StringIO):
    """A stdout the hub closed after N lines."""

    def __init__(self, n):
        super().__init__()
        self.left = n

    def write(self, s):
        if self.left <= 0:
            raise BrokenPipeError(32, "Broken pipe")
        self.left -= 1
        return super().write(s)


class StreamTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="loop-hub-stream-")
        root = cls.root = os.path.realpath(os.path.join(cls.tmp, "plat"))
        lp = cls.loop = os.path.join(root, "loopster")
        write(os.path.join(lp, "runner.sh"), "#!/bin/bash\n")
        write(os.path.join(lp, "TASKS.md"), BETA)
        write(os.path.join(lp, "models.conf"), "LOOPSTER_LIVE_VIEW=on\n")
        git(root, "init", "-q")
        git(root, "add", "loopster")
        git(root, "commit", "-q", "-m", "chore(loopster): start program x-beta")
        cls.pid = web_server.platform_id(root)
        # a finished, kept attempt of S001 (for a pin)
        raw = os.path.join(cls.tmp, "claude-loop-iter.keptS001")
        with open(raw, "w") as f:
            f.write(lines(INIT, said("Done with the first step.", 1)))
        activity.keep(lp, raw, "x-beta", "S001", 1)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="loop-hub-stream-state-")
        self.addCleanup(shutil.rmtree, self.state, True)
        for p in (mock.patch.dict(os.environ, {"LOOPSTER_WEB_STATE": self.state}),
                  mock.patch.object(web_server, "remote_cap", lambda: "view"),
                  mock.patch.object(web_server.Platform, "runner_active", lambda self, locks=None: True)):
            p.start()
            self.addCleanup(p.stop)
        st = os.path.join(self.loop, ".state")
        os.makedirs(st, exist_ok=True)
        self.raw = os.path.join(self.tmp, "claude-loop-iter.LvS002")
        with open(self.raw, "w") as f:
            f.write(lines(INIT, said("Reading the tests.", 2)))
        with open(os.path.join(st, "current"), "w") as f:
            f.write("program=x-beta\nstep=S002\nattempt=1\nrung=opus-high\nstarted=%d\nout=%s\n"
                    % (int(time.time()) - 60, self.raw))
        self.addCleanup(lambda: os.path.exists(os.path.join(st, "current")) and os.remove(os.path.join(st, "current")))

    def stream(self, scope, waits=(), out=None, **kw):
        """Run `--dump follow`; WAITS are called between frames (each returns True to end the stream)."""
        out = out or io.StringIO()
        calls = list(waits)

        def wait(_secs):
            return calls.pop(0)() if calls else True
        code = web_server.dump([], [self.root], out=out, stdin=Closed(), wait=wait,
                               env={"SSH_ORIGINAL_COMMAND": hub.POSIX_CMD + " follow " + scope}, **kw)
        return code, [json.loads(x) for x in out.getvalue().splitlines()]

    def append(self, *objs):
        def go():
            with open(self.raw, "a") as f:
                f.write(lines(*objs))
            return False
        return go

    def test_two_frames_send_only_new_events(self):
        code, frames = self.stream(self.pid, waits=[self.append(said("Now the code.", 3))])
        self.assertEqual(code, 0)
        self.assertEqual([f["seq"] for f in frames], [1, 2])
        for f in frames:
            self.assertEqual((f["scope"], f["remote_api"]), ("follow", 2))
            self.assertEqual((f["follow"]["state"], f["follow"]["project"]), ("running", self.pid))
            self.assertIsInstance(f["t"], int)
        a, b = frames[0]["panes"]["x-beta/S002/a1"], frames[1]["panes"]["x-beta/S002/a1"]
        self.assertTrue(a["running"])
        self.assertEqual([e["kind"] for e in a["events"]], ["start", "message"])
        self.assertEqual([e["text"] for e in b["events"]], ["Now the code."])
        self.assertEqual(b["events"][0]["i"], a["next"])
        self.assertIn("attempts", a)
        self.assertNotIn("attempts", b)  # unchanged since the pane's previous frame
        self.assertNotIn("out", json.dumps(frames[0]["follow"]))  # never the runner's temp path

    def test_pinned_finished_step_sent_once_and_ended_attempt_once_more(self):
        def end():
            os.remove(os.path.join(self.loop, ".state", "current"))
            return False
        code, frames = self.stream(self.pid + " x-beta/S001", waits=[end, lambda: False])
        self.assertEqual(code, 0)
        self.assertEqual(len(frames), 3)
        self.assertEqual(sorted(frames[0]["panes"]), ["x-beta/S001/a1", "x-beta/S002/a1"])
        self.assertFalse(frames[0]["panes"]["x-beta/S001/a1"]["running"])
        self.assertEqual(sorted(frames[1]["panes"]), ["x-beta/S002/a1"])  # S001 sent in full already
        self.assertFalse(frames[1]["panes"]["x-beta/S002/a1"]["running"])  # its end, once
        self.assertEqual(frames[2]["panes"], {})

    def test_frame_cap_drops_older_events_first(self):
        with open(self.raw, "a") as f:
            f.write(lines(*[said("word " * 400 + str(n), 10 + n) for n in range(40)]))
        code, frames = self.stream(self.pid, frame_max=20000)
        self.assertEqual(code, 0)
        raw = json.dumps(frames[0], separators=(",", ":"))
        self.assertLessEqual(len(raw) + 1, 20000)
        p = frames[0]["panes"]["x-beta/S002/a1"]
        self.assertTrue(p["cut"])
        self.assertTrue(p["events"])
        self.assertTrue(p["events"][-1]["text"].endswith("39"))  # the newest kept
        self.assertEqual(p["next"], p["events"][-1]["i"] + 1)

    def test_closed_stdin_ends_after_one_frame(self):
        out = io.StringIO()
        code = web_server.dump([], [self.root], out=out, stdin=Closed(), every=30,
                               env={"SSH_ORIGINAL_COMMAND": hub.POSIX_CMD + " follow " + self.pid})
        self.assertEqual(code, 0)
        self.assertEqual(len(out.getvalue().splitlines()), 1)

    def test_broken_stdout_and_time_limit_end_it(self):
        self.assertEqual(self.stream(self.pid, waits=[lambda: False] * 5, out=Broken(2))[0], 0)
        t = [1000.0]

        def later():
            t[0] += 1000
            return False
        with mock.patch.object(web_server.time, "time", lambda: t[0]):
            code, frames = self.stream(self.pid, waits=[later] * 5)
        self.assertEqual((code, len(frames)), (0, 2))  # 30 minutes reached after the second frame

    def test_refusals(self):
        code, frames = self.stream(self.pid + " x-beta/1bad")
        self.assertEqual((code, frames[0]["error"]), (2, "scope"))
        code, frames = self.stream("nope-1")
        self.assertEqual((code, frames[0]["error"]), (2, "unknown platform"))
        with mock.patch.object(web_server.Platform, "live_view", lambda self: False):
            code, frames = self.stream(self.pid)
        self.assertEqual((code, frames[0]["error"]), (2, "live_view"))
        self.assertNotIn("panes", frames[0])

    def test_switched_off_mid_stream_ends_it(self):
        """The project's Live screen setting, its monitoring and the machine's level are read again before every
        frame: turning one off ends a running stream with its refusal (HUB-REMOTE § 2.1, § 3.1)."""
        on = {"live": True, "cap": "view", "mon": True}

        def flip(k, v):
            def go():
                on[k] = v
                return False
            return go
        with mock.patch.object(web_server.Platform, "live_view", lambda self: on["live"]), \
                mock.patch.object(web_server, "remote_cap", lambda: on["cap"]), \
                mock.patch.object(web_server.Registry, "is_monitored", lambda self, pid: on["mon"]):
            for key, off, error in (("live", False, "live_view"), ("cap", "off", "level"),
                                    ("mon", False, "monitoring")):
                code, frames = self.stream(self.pid, waits=[flip(key, off), lambda: False])
                on[key] = {"live": True, "cap": "view", "mon": True}[key]
                self.assertEqual((code, len(frames)), (2, 2), key)
                self.assertIn("x-beta/S002/a1", frames[0]["panes"])
                self.assertEqual(frames[1]["error"], error)
                self.assertNotIn("panes", frames[1])



STAND_IN = """import json, sys, time
spec = json.load(open(%r))
with open(%r, "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
if spec.get("stderr"):
    sys.stderr.write("e" * spec["stderr"])
    sys.stderr.flush()
try:
    for ln in spec["lines"]:
        sys.stdout.write(ln + "\\n")
        sys.stdout.flush()
        time.sleep(spec.get("delay", 0))
except (BrokenPipeError, OSError):
    sys.exit(1)
if spec.get("wait_stdin", True):
    sys.stdin.read()
    with open(%r, "a") as f:
        f.write("end\\n")
sys.exit(spec.get("exit", 0))
"""


def ev(i, text="x", kind="text"):
    return {"i": i, "kind": kind, "text": text}


def frame(seq, panes, **extra):
    return json.dumps(dict({"dump": 1, "remote_api": 2, "scope": "follow", "seq": seq, "t": 1000 + seq,
                            "follow": {"running": [], "project": "proj-1"}, "panes": panes}, **extra))


def pane(evs, nxt, **kw):
    return dict({"program": "p", "step": "S1", "attempt": 1, "running": True, "events": evs, "next": nxt,
                 "more": False, "total": nxt, "partial": False, "running_call": None}, **kw)


def until(cond, secs=10):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


class HubStreamTest(unittest.TestCase):
    """The hub's side (HUB-REMOTE.md § 2.3): `hub.Streams` keeps one `--dump follow` per machine, two in all, with
    the line, per-minute, stderr and cache caps, the idle stop and a restart on new pins."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="hubstream-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.log = os.path.join(self.tmp, "calls.log")
        self.n = 0
        self.streams = []

    def tearDown(self):
        for s in self.streams:
            s.stop_all()

    def stand_in(self, lines, **spec):
        self.n += 1
        sp = os.path.join(self.tmp, "spec%d.json" % self.n)
        with open(sp, "w") as f:
            json.dump(dict(spec, lines=lines), f)
        script = os.path.join(self.tmp, "ssh%d.py" % self.n)
        with open(script, "w") as f:
            f.write(STAND_IN % (sp, self.log, self.log))
        return [sys.executable, "-B", script]

    def make(self, **kw):
        s = hub.Streams(**kw)
        self.streams.append(s)
        return s

    def host(self, name="m1"):
        return {"name": name, "ssh": "me@server.example", "port": 22, "interval": 15, "timeout": 10, "os": "posix",
                "control": "view", "identity": os.path.join(self.tmp, "key")}

    def calls(self):
        try:
            with open(self.log) as f:
                return [ln for ln in f.read().splitlines()]
        except OSError:
            return []

    def starts(self):
        return [json.loads(ln) for ln in self.calls() if ln.startswith("[")]

    def test_follow_command(self):
        self.assertEqual(hub.remote_command({"os": "posix"}, "follow", ["proj-1", "p/S1", "q.x/S2a"]),
                         hub.POSIX_CMD + " follow proj-1 p/S1 q.x/S2a")
        for bad in (["proj-1", "p/../x"], ["proj-1", "p"], ["bad id"], [], ["proj-1", "a/b/c"], "proj-1"):
            with self.assertRaises(ValueError):
                hub.remote_command({"os": "posix"}, "follow", bad)

    def test_frames_cached_partial_replaced_and_stop_closes_stdin(self):
        ssh = self.stand_in([
            frame(1, {"p/S1/a1": pane([ev(0), ev(1), ev(2, "prov", "partial")], 2, partial=True,
                                      attempts=[{"attempt": 1}], summary={"calls": 1}, job=None)}),
            frame(2, {"p/S1/a1": pane([ev(2, "final"), ev(3)], 4)})])
        st = self.make(ssh=ssh)
        s = st.open(self.host(), "proj-1", ["p/S1"])
        self.assertTrue(until(lambda: (s.frame or {}).get("seq") == 2))
        self.assertEqual(self.starts()[0][-1], hub.POSIX_CMD + " follow proj-1 p/S1")
        self.assertIn("IdentitiesOnly=yes", self.starts()[0])
        c = s.cached("p/S1/a1")
        self.assertEqual([e["i"] for e in c["events"]], [0, 1, 2, 3])
        self.assertEqual(c["events"][2]["text"], "final")
        self.assertEqual((c["start"], c["next"], c["attempts"], c["summary"]), (0, 4, [{"attempt": 1}], {"calls": 1}))
        self.assertEqual(s.frame["follow"]["project"], "proj-1")
        self.assertIsNone(s.cached("p/S1/a9"))
        self.assertTrue(s.alive())
        st.stop("m1")
        self.assertFalse(s.alive())
        self.assertTrue(until(lambda: "end" in self.calls()))  # stdin closed: the machine ends the stream

    def test_cut_moves_the_cache_start(self):
        ssh = self.stand_in([frame(1, {"p/S1/a1": pane([ev(0), ev(1), ev(2)], 3)}),
                             frame(2, {"p/S1/a1": pane([ev(7), ev(8)], 9, cut=True)})])
        s = self.make(ssh=ssh).open(self.host(), "proj-1", [])
        self.assertTrue(until(lambda: (s.frame or {}).get("seq") == 2))
        c = s.cached("p/S1/a1")
        self.assertEqual((c["start"], [e["i"] for e in c["events"]]), (7, [7, 8]))

    def test_one_per_machine_two_in_all_restart_on_new_pins(self):
        ssh = self.stand_in([frame(1, {})])
        st = self.make(ssh=ssh)
        a = st.open(self.host("m1"), "proj-1", ["p/S1"])
        self.assertTrue(until(lambda: a.frame is not None))
        self.assertIs(st.open(self.host("m1"), "proj-1", ["p/S1"]), a)
        self.assertEqual(len(self.starts()), 1)
        st.open(self.host("m1"), "proj-1", ["p/S1", "p/S2"])  # new pins: a new stream, the old one ended
        self.assertTrue(until(lambda: len(self.starts()) == 2 and "end" in self.calls()))
        self.assertEqual(self.starts()[1][-1], hub.POSIX_CMD + " follow proj-1 p/S1 p/S2")
        st.open(self.host("m2"), "proj-2", [])
        with self.assertRaises(hub.StreamBusy):
            st.open(self.host("m3"), "proj-3", [])
        self.assertTrue(until(lambda: len(self.starts()) == 3))
        st.stop("m1")
        st.open(self.host("m3"), "proj-3", [])
        self.assertTrue(until(lambda: len(self.starts()) == 4))
        self.assertEqual(st.calls, 4)

    def test_idle_stop(self):
        t = [1000.0]
        ssh = self.stand_in([frame(n, {}) for n in range(1, 400)], delay=0.02)
        st = self.make(ssh=ssh, clock=lambda: t[0])
        s = st.open(self.host(), "proj-1", [])
        self.assertTrue(until(lambda: s.frame is not None))
        s.touch()
        self.assertTrue(s.alive())
        t[0] += hub.STREAM_IDLE + 1  # nobody read for 30 s
        self.assertTrue(until(lambda: not s.alive()))
        self.assertIsNone(s.error)
        st.open(self.host(), "proj-1", [])  # read again: it starts again
        self.assertTrue(until(lambda: len(self.starts()) == 2))

    def test_over_long_line_kills_and_backs_off(self):
        ssh = self.stand_in([frame(1, {}), "x" * 5000])
        st = self.make(ssh=ssh, line_max=1000)
        s = st.open(self.host(), "proj-1", [])
        self.assertTrue(until(lambda: s.error is not None))
        self.assertFalse(s.alive())
        self.assertIn("1000", s.error)
        self.assertEqual((s.frame["seq"], s.fails), (1, 1))
        self.assertGreater(s.retry_at, st.clock())
        self.assertIs(st.open(self.host(), "proj-1", []), s)  # backing off: no new connection
        self.assertEqual(len(self.starts()), 1)

    def test_flood_kills(self):
        big = [frame(n, {"p/S1/a1": pane([ev(n, "y" * 400)], n + 1)}) for n in range(1, 30)]
        st = self.make(ssh=self.stand_in(big), minute_max=3000)
        s = st.open(self.host(), "proj-1", [])
        self.assertTrue(until(lambda: s.error is not None))
        self.assertIn("a minute", s.error)
        self.assertLess(s.frame["seq"], 10)

    def test_bad_frame_refusal_and_ssh_failure(self):
        s = self.make(ssh=self.stand_in(['{"dump": 1, "scope": "follow", "seq": "x"}'])).open(
            self.host(), "proj-1", [])
        self.assertTrue(until(lambda: s.error is not None))
        self.assertIn("invalid", s.error)
        s = self.make(ssh=self.stand_in(['{"dump": 1, "remote_api": 2, "error": "live_view"}'], wait_stdin=False,
                                        exit=2)).open(self.host(), "proj-1", [])
        self.assertTrue(until(lambda: s.error is not None))
        self.assertEqual(s.refused, "live_view")
        s = self.make(ssh=self.stand_in([], wait_stdin=False, exit=255)).open(self.host(), "proj-1", [])
        self.assertTrue(until(lambda: s.error is not None))
        self.assertIn("exit 255", s.error)

    def test_stderr_cap(self):
        s = self.make(ssh=self.stand_in([frame(1, {})], stderr=200000, wait_stdin=False)).open(
            self.host(), "proj-1", [])
        self.assertTrue(until(lambda: s.frame is not None and not s.alive()))
        self.assertTrue(until(lambda: len(s.stderr) == hub.MAX_STDERR))
        self.assertIsNone(s.error)  # a normal end

    def test_cache_cap_drops_oldest_attempts_first(self):
        ssh = self.stand_in([frame(1, {"p/S1/a1": pane([ev(0, "a" * 900), ev(1, "a" * 900)], 2)}),
                             frame(2, {"p/S2/a1": pane([ev(0, "b" * 900)], 1, step="S2")}),
                             frame(3, {"p/S2/a1": pane([ev(1, "b" * 900), ev(2, "b" * 900), ev(3, "b" * 900)], 4,
                                                       step="S2")})])
        s = self.make(ssh=ssh, cache_max=3000).open(self.host(), "proj-1", [])
        self.assertTrue(until(lambda: (s.frame or {}).get("seq") == 3))
        self.assertIsNone(s.cached("p/S1/a1"))  # the oldest attempt went first
        c = s.cached("p/S2/a1")  # one attempt over the cap: its oldest events go
        self.assertEqual((c["start"], [e["i"] for e in c["events"]]), (1, [1, 2, 3]))
        self.assertLessEqual(s.cache_bytes(), 3000)


class HubLiveAnswerTest(unittest.TestCase):
    """HUB-REMOTE.md § 2.3, hub side: the page's Live screen of a machine is answered from its stream (the last
    frame's `follow`, `/api/live` from the event cache) without SSH; a third machine, a stopped stream or a read the
    cache cannot answer goes to `get` (None here)."""

    _S = HubStreamTest
    setUp, tearDown, stand_in, host, calls, starts = _S.setUp, _S.tearDown, _S.stand_in, _S.host, _S.calls, _S.starts
    del _S

    def poller(self, ssh, names=("m1",)):
        pl = hub.Poller([self.host(n) for n in names], ssh=ssh)
        self.streams.append(pl.streams)
        return pl

    def test_follow_and_live_from_the_stream(self):
        ssh = self.stand_in([frame(1, {"p/S1/a2": pane([ev(0), ev(1), ev(2), ev(3, "prov", "partial")], 3,
                                                       attempt=2, partial=True, total=4,
                                                       attempts=[{"attempt": 1}, {"attempt": 2}],
                                                       summary={"calls": 1}, job=None)},
                                   follow={"state": "running", "project": "proj-1"})])
        pl = self.poller(ssh)
        got = pl.live_follow("m1", "proj-1", ["p/S1"], wait=10)
        self.assertEqual(got, (200, {"state": "running", "project": "proj-1"}))
        q = [("p", "proj-1"), ("program", "active:p"), ("step", "S1")]
        st, a = pl.stream_read("m1", "/api/live", q + [("since", "1")])
        self.assertEqual((st, a["program"], a["slug"], a["attempt"], a["running"]), (200, "active:p", "p", 2, True))
        self.assertEqual(([e["i"] for e in a["events"]], a["next"], a["partial"], a["more"], a["total"]),
                         ([1, 2, 3], 3, True, False, 4))
        self.assertEqual((a["attempts"], a["summary"]), ([{"attempt": 1}, {"attempt": 2}], {"calls": 1}))
        st, a = pl.stream_read("m1", "/api/live", q + [("attempt", "2"), ("limit", "2")])
        self.assertEqual(([e["i"] for e in a["events"]], a["next"], a["more"], a["partial"]), ([0, 1], 2, True, False))
        self.assertEqual(pl.stream_read("m1", "/api/live-follow", [("p", "proj-1")]),
                         (200, {"state": "running", "project": "proj-1"}))
        self.assertEqual(len(self.starts()), 1, "one connection; every answer came from the stream")
        for miss in (q + [("attempt", "1")], [("p", "proj-1"), ("program", "a:p"), ("step", "S1")],
                     [("p", "proj-2"), ("program", "active:p"), ("step", "S1")], q[:2] + [("step", "S9")],
                     q + [("since", "x")]):
            self.assertIsNone(pl.stream_read("m1", "/api/live", miss), miss)  # read with `get`
        self.assertIsNone(pl.stream_read("m1", "/api/live-follow", [("p", "proj-2")]))
        self.assertIsNone(pl.stream_read("m1", "/api/step", [("p", "proj-1")]))
        pl.cache[("m1", "platform", "proj-1")] = {"data": {"tree": {"programs": [{"key": "a:old", "slug": "p"}]}},
                                                  "at": 0}
        self.assertEqual(pl.stream_read("m1", "/api/live", [("p", "proj-1"), ("program", "a:old"),
                                                             ("step", "S1")])[1]["program"], "a:old")
        pl.streams.stop("m1")
        self.assertIsNone(pl.stream_read("m1", "/api/live", q), "a stopped stream is not used")

    def test_since_before_the_cache_start_reads_get(self):
        ssh = self.stand_in([frame(1, {"p/S1/a1": dict(pane([ev(5), ev(6)], 7, attempts=[{"attempt": 1}]),
                                                       cut=True)})])
        pl = self.poller(ssh)
        self.assertIsNotNone(pl.live_follow("m1", "proj-1", [], wait=10))
        q = [("p", "proj-1"), ("program", "active:p"), ("step", "S1")]
        self.assertIsNone(pl.stream_read("m1", "/api/live", q + [("since", "2")]))
        self.assertEqual([e["i"] for e in pl.stream_read("m1", "/api/live", q + [("since", "5")])[1]["events"]],
                         [5, 6])

    def test_third_machine_and_failed_stream_fall_back(self):
        ssh = self.stand_in([frame(1, {})])
        pl = self.poller(ssh, ("m1", "m2", "m3"))
        self.assertIsNotNone(pl.live_follow("m1", "proj-1", [], wait=10))
        self.assertIsNotNone(pl.live_follow("m2", "proj-1", [], wait=10))
        self.assertIsNone(pl.live_follow("m3", "proj-1", [], wait=10), "a third screen reads `get` every 5 s")
        self.assertEqual(len(self.starts()), 2)
        with self.assertRaises(ValueError):
            pl.live_follow("m1", "proj-1", ["p/../x"])
        bad = self.stand_in(["not json"])
        pl2 = self.poller(bad)
        self.assertIsNone(pl2.live_follow("m1", "proj-1", [], wait=2))
        self.assertTrue(until(lambda: pl2.streams.get("m1").error is not None))
        self.assertIsNone(pl2.live_follow("m1", "proj-1", [], wait=2), "backing off: `get` meanwhile")


class HubLiveRouteTest(unittest.TestCase):
    """GET /api/hub/live-follow and /api/hub/get of /api/live on a hub: the stream answers, permissions on every
    request, a machine's refusals, and the `get` fallback."""

    from test_hub_reads import HubGetTest as _G
    setUp, configure, token, calls, get = _G.setUp, _G.configure, _G.token, _G.calls, _G.get
    del _G

    def stream(self, lines):
        d = os.path.join(self.d, "st")
        os.makedirs(d, exist_ok=True)
        sp, script = os.path.join(d, "spec.json"), os.path.join(d, "ssh.py")
        with open(sp, "w") as f:
            json.dump({"lines": lines}, f)
        with open(script, "w") as f:
            f.write(STAND_IN % (sp, os.path.join(d, "log"), os.path.join(d, "log")))
        self.httpd.hub_poller.streams.ssh = [sys.executable, "-B", script]
        self.addCleanup(self.httpd.hub_poller.streams.stop_all)

    def test_follow_and_live_answered_from_the_stream(self):
        from test_hub_reads import PID
        self.stream([frame(1, {"p/S1/a1": pane([ev(0), ev(1)], 2, attempts=[{"attempt": 1}])},
                           follow={"state": "running", "project": PID})])
        st, body = self.get(None, "/api/hub/live-follow?h=h1&p=%s&pins=p/S1" % PID)
        self.assertEqual((st, body), (200, {"state": "running", "project": PID}))
        st, body = self.get("h1", "/api/live?p=%s&program=active:p&step=S1&since=1" % PID)
        self.assertEqual((st, [e["i"] for e in body["events"]], body["next"]), (200, [1], 2))
        self.assertEqual(self.calls("get"), [], "answered without a `get`")
        only_hub = self.token("hub.view")
        st, body = self.get(None, "/api/hub/live-follow?h=h1&p=" + PID, token=only_hub)
        self.assertEqual((st, body["permission"]), (403, "view.live"))
        st, body = self.get(None, "/api/hub/live-follow?h=h1&p=" + PID, token=self.token("view.live"))
        self.assertEqual((st, body["permission"]), (403, "hub.view"))
        self.assertIn(self.get(None, "/api/hub/live-follow?h=h1&p=" + PID, token=False)[0], (401, 403))
        self.assertEqual(self.get("h1", "/api/live?p=%s&program=active:p&step=S1" % PID, token=only_hub)[0], 403)
        st, body = self.get(None, "/api/hub/live-follow?h=h2&p=" + PID)
        self.assertEqual((st, body["needs"]), (409, "hub-view"))
        self.assertEqual(self.get(None, "/api/hub/live-follow?h=h1&p=%s&pins=a/../b" % PID)[0], 400)
        self.assertEqual(self.get(None, "/api/hub/live-follow?h=nope&p=" + PID)[0], 404)

    def test_fallback_to_get_when_the_stream_fails(self):
        from test_hub_reads import PID
        self.stream(["not json"])
        st, body = self.get(None, "/api/hub/live-follow?h=h1&p=" + PID)
        self.assertEqual((st, body["route"]), (200, "/api/live-follow"))
        self.assertEqual(len(self.calls("get")), 1)
        self.get(None, "/api/hub/live-follow?h=h1&p=" + PID)
        self.assertEqual(len(self.calls("get")), 1, "the fallback reads at most every 5 s")


if __name__ == "__main__":
    unittest.main()
