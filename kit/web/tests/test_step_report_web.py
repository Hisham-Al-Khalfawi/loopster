"""Step report in the web (OWNER-UX § 6f.1, 4.5 S009c): /api/step-reports (the Finished steps table's "How it went"
cells, every finished step) and /api/step-report (one step's whole report for the Step dialog's "How it went" tab).
Both answer without a token; command labels (the longest calls, the repeated commands) only for a token that
holds view.work (OWNER-UX § 6f access rule)."""
import json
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

try:
    import test_controls_api as base  # noqa: E402
    import server as web_server  # noqa: E402
except ImportError:  # pragma: no cover
    base = None


class StepReportRoutesTest(base.ControlsApiBase if base else unittest.TestCase):
    """S001 of the fixture's demo program is done: attempt 1 on opus-medium handed off after 30 min, attempt 2 on
    fable-high finished (expected 10 min: late), its second attempt's stream kept."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        loop = cls.new / "loopster"
        tasks = loop / "TASKS.md"
        tasks.write_text(tasks.read_text(encoding="utf-8").replace("- [ ] **S001**", "- [x] **S001**", 1),
                         encoding="utf-8")
        t = int(time.time()) - 7200
        recs = [{"program": "demo", "step": "S001", "attempt": 1, "rung": "opus-medium", "outcome": "handoff",
                 "end": "handoff", "started": t, "secs": 1800, "tokens_total": 900000, "est_secs": 600,
                 "est_tokens": 500000},
                {"program": "demo", "step": "S001", "attempt": 2, "rung": "fable-high", "outcome": "done",
                 "end": "ticked", "started": t + 1900, "secs": 600, "tokens_total": 400000, "est_secs": 600,
                 "est_tokens": 500000}]
        with open(loop / "metrics.jsonl", "a", encoding="utf-8") as f:
            f.write("".join(json.dumps(r) + "\n" for r in recs))
        with open(loop / "PROGRESS.md", "a", encoding="utf-8") as f:
            f.write("\n### S001 — INCOMPLETE — 2026-12-07 01:00 UTC\n- Did: half\n"
                    "- Why: the fixture parser needed a rewrite\n- Commit: none\n\n"
                    "### S001 — DONE — 2026-12-07 02:00 UTC\n- Did: all\n- Issues: the demo data was stale\n"
                    "- Commit: abc\n")
        tmp = Path(tempfile.mkdtemp(prefix="srweb."))
        raw = tmp / "raw.jsonl"
        raw.write_text(STREAM, encoding="utf-8")
        activity.keep(loop, raw, "demo", "S001", 2, rung="fable-high")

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

    def test_route_rows(self):
        self.assertEqual(web_server.ROUTE_PERMS["GET /api/step-reports"], "none")
        self.assertEqual(web_server.ROUTE_PERMS["GET /api/step-report"], "none")

    def test_table_cells_without_token(self):
        st, raw = self.ask("/api/step-reports?p=%s" % self.pid_new, token=None)
        self.assertEqual(st, 200, raw)
        d = json.loads(raw)
        cell = d["reports"]["active:demo/S001"]
        self.assertEqual(cell["verdict"], "late")
        self.assertEqual(cell["text"], "late ×4.0")
        self.assertTrue(cell["retried"])
        self.assertTrue(cell["upgraded"])
        self.assertIn("the fixture parser needed a rewrite", cell["top"])
        self.assertNotIn("active:demo/S002", d["reports"])             # not finished: no cell
        self.assertNotIn(b"unittest discover", raw)                     # no command anywhere
        st2, raw2 = self.ask("/api/step-reports?p=%s" % self.pid_new)
        self.assertEqual(json.loads(raw2)["reports"], d["reports"])     # the same with the token

    def test_one_report_locked_and_unlocked(self):
        q = "/api/step-report?p=%s&program=active:demo&step=S001" % self.pid_new
        st, raw = self.ask(q, token=None)
        self.assertEqual(st, 200, raw)
        d = json.loads(raw)
        self.assertTrue(d["locked"])
        self.assertEqual((d["longest"], d["repeats"]), ([], []))
        self.assertEqual(d["verdict"]["kind"], "late")
        self.assertTrue(d["time"]["tools"])                             # kinds and minutes without the token
        self.assertEqual(d["worker"]["issues"], ["the demo data was stale"])
        self.assertEqual(d["program"], "active:demo")
        self.assertNotIn(b"unittest discover", raw)
        st, raw = self.ask(q)
        d = json.loads(raw)
        self.assertFalse(d["locked"])
        self.assertTrue(d["longest"])
        self.assertIn("command", d["longest"][0])
        st, _ = self.ask(q, token="not-the-token-" + "z" * 20)
        self.assertEqual(st, 200)                                       # a bad token on a no-token route: locked
        self.assertTrue(json.loads(_)["locked"])

    def test_bad_arguments(self):
        p = "/api/step-report?p=%s" % self.pid_new
        for extra, code in (("&program=active:demo&step=../x", 400), ("&program=/etc&step=S001", 400),
                            ("&program=a:nothere&step=S001", 404), ("&program=active:demo&step=S099", 200)):
            st, raw = self.ask(p + extra, token=None)
            self.assertEqual(st, code, extra)
        st, _ = self.ask("/api/step-reports", token=None)
        self.assertEqual(st, 400)


if __name__ == "__main__":
    unittest.main()
