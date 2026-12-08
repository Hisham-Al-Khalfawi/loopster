"""Limit fallback guards kit/engine/fallback.py (FEATURES § 6.5, S011): the five guards, the CLI exit codes and
LOOPSTER_AGENT_PRICES pricing. Stub agents only (a custom agent in a temporary agents.conf); no real agent runs."""
import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
import agents  # noqa: E402
import fallback  # noqa: E402

LADDER = "haiku-medium sonnet-medium sonnet-high opus-medium opus-high opus-xhigh"
CONF = agents.parse_conf("[stub]\ntype = custom\ncommand = python3 stub.py {prompt_file} {model}\n")
TASKS = """# t
## T1 — x

- [ ] **S001** {rung:sonnet-medium est:5m tok:1M} Fix the parser. Verify: `python3 -c pass` exits 0.
- [ ] **S002** {rung:opus-high est:5m tok:1M} Big change. Verify: `python3 -c pass` exits 0.
- [ ] **S003** {rung:sonnet-medium pin est:5m tok:1M} Pinned work. Verify: `python3 -c pass` exits 0.
- [ ] **S004** {rung:sonnet-medium est:5m tok:1M} Review the program. Verify: `python3 -c pass` exits 0.
- [ ] **S005** {rung:sonnet-medium est:5m tok:1M} Prose only. Verify: the page looks right.
- [ ] **S006dx** {rung:sonnet-medium est:5m tok:1M} Diagnose. Verify: `python3 -c pass` exits 0.
"""
OK_CHECK = lambda a: {"installed": True, "version": "1", "signed_in": None, "reason": ""}  # noqa: E731


class Guards(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.loop = os.path.join(self.tmp.name, "loopster")
        os.makedirs(os.path.join(self.loop, ".state"))
        Path(self.loop, "TASKS.md").write_text(TASKS, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def el(self, step, planned="sonnet-medium", fb="stub:m1", **kw):
        kw.setdefault("check", OK_CHECK)
        kw.setdefault("pin_re", "review|plan")
        return fallback.eligible(self.loop, step, fb, planned, LADDER, conf=CONF, **kw)

    def test_cheap_step_is_eligible(self):
        r = self.el("S001")
        self.assertTrue(r["eligible"], r)
        self.assertEqual(r["agent"], "stub")

    def test_guard1_above_max_rung(self):
        self.assertEqual(self.el("S002", planned="opus-high")["guard"], 1)
        self.assertTrue(self.el("S002", planned="opus-high", max_rung="opus-high")["eligible"])

    def test_guard2_pinned(self):
        self.assertEqual(self.el("S003")["guard"], 2)
        self.assertEqual(self.el("S004")["guard"], 2)
        self.assertEqual(self.el("S006dx")["guard"], 2)

    def test_guard3_prose_only(self):
        self.assertEqual(self.el("S005")["guard"], 3)

    def test_guard4_one_try(self):
        os.makedirs(os.path.join(self.loop, ".state", "fallback-skip"))
        Path(self.loop, ".state", "fallback-skip", "S001").write_text("", encoding="utf-8")
        self.assertEqual(self.el("S001")["guard"], 4)

    def test_guard5_agent_ready(self):
        self.assertEqual(self.el("S001", fb="sonnet-medium")["guard"], 5)        # a Claude rung
        self.assertEqual(self.el("S001", fb="nosuch:m1")["guard"], 5)            # unknown agent
        self.assertEqual(self.el("S001", sandbox="repo")["guard"], 5)            # fail closed
        bad = lambda a: {"installed": False, "reason": "stub not found on PATH"}  # noqa: E731
        self.assertIn("not found", self.el("S001", check=bad)["reason"])
        os.makedirs(os.path.join(self.loop, ".state", "agents"))
        lim = Path(self.loop, ".state", "agents", "stub.limit")
        lim.write_text(str(int(time.time()) + 600), encoding="utf-8")
        self.assertEqual(self.el("S001")["guard"], 5)
        lim.write_text(str(int(time.time()) - 5), encoding="utf-8")
        self.assertTrue(self.el("S001")["eligible"])

    def test_cli_exit_codes(self):
        conf = Path(self.tmp.name, "agents.conf")
        conf.write_text("[stub]\ntype = custom\ncommand = python3 -c pass {prompt_file}\nversion = python3 --version\n",
                        encoding="utf-8")
        old = os.environ.get("LOOPSTER_HOME")
        os.environ["LOOPSTER_HOME"] = self.tmp.name
        try:
            for step, want in (("S001", 0), ("S005", 1)):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = fallback.main(["eligible", "--loop-dir", self.loop, "--step", step, "--fallback", "stub:m1",
                                        "--planned", "sonnet-medium", "--ladder", LADDER, "--json"])
                self.assertEqual(rc, want, buf.getvalue())
                self.assertEqual(json.loads(buf.getvalue())["eligible"], want == 0)
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(fallback.main(["eligible", "--loop-dir", self.loop]), 2)
        finally:
            if old is None:
                os.environ.pop("LOOPSTER_HOME", None)
            else:
                os.environ["LOOPSTER_HOME"] = old


class Checkable(unittest.TestCase):
    """§ 21.4 (S016b): `checkable` = guard 3 alone, for the usage-limit chain of both runners."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.loop = os.path.join(self.tmp.name, "loopster")
        os.makedirs(os.path.join(self.loop, ".state"))
        Path(self.loop, "TASKS.md").write_text(TASKS, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(io.StringIO()):
            rc = fallback.main(["checkable", "--loop-dir", self.loop, *args])
        return rc, buf.getvalue()

    def test_function(self):
        self.assertEqual(fallback.checkable(self.loop, "S001"), (True, ""))
        ok, why = fallback.checkable(self.loop, "S005")
        self.assertFalse(ok)
        self.assertIn("no command check", why)
        self.assertEqual(fallback.checkable(self.loop, "S003")[0], True)   # pins are not guard 3's business
        self.assertFalse(fallback.checkable(self.loop, "S999")[0])

    def test_cli(self):
        self.assertEqual(self.run_cli("--step", "S001")[0], 0)
        rc, out = self.run_cli("--step", "S005", "--json")
        self.assertEqual(rc, 1)
        self.assertFalse(json.loads(out)["checkable"])
        self.assertEqual(self.run_cli()[0], 2)


class Prices(unittest.TestCase):
    def test_parse_and_price(self):
        self.assertEqual(fallback.parse_prices("codex:gpt-6=1/10"), {"codex:gpt-6": (1.0, 10.0, 1.0)})
        with self.assertRaises(ValueError):
            fallback.parse_prices("codex:gpt-6=cheap")
        with tempfile.TemporaryDirectory() as d:
            info = Path(d, "i")
            usage = json.dumps({"totals": {"input": 1_000_000, "output": 100_000, "cache_read": 2_000_000}})
            info.write_text(f"json=1\ncost_usd=0.000000\nusage_json={usage}\ncost_source=priced\n", encoding="utf-8")
            c = fallback.price(str(info), "codex:gpt-6-high", "codex:gpt-6=1/10/0.1")
            self.assertAlmostEqual(c, 1 + 1 + 0.2)
            self.assertTrue(info.read_text(encoding="utf-8").endswith("cost_usd=2.200000\ncost_source=priced\n"))
            info.write_text("cost_source=reported\n", encoding="utf-8")
            self.assertIsNone(fallback.price(str(info), "codex:gpt-6-high", "codex:gpt-6=1/10"))

    def test_price_from_builtin_table_with_date(self):
        # FEATURES § 20.2: no LOOPSTER_AGENT_PRICES, an agent that reports no cost, a model in the built-in table
        with tempfile.TemporaryDirectory() as d:
            os.environ["LOOPSTER_HOME"], old = d, os.environ.get("LOOPSTER_HOME")
            try:
                info = Path(d, "i")
                usage = json.dumps({"totals": {"input": 1_000_000, "output": 1_000_000}})
                info.write_text(f"json=1\nusage_json={usage}\ncost_source=none\n", encoding="utf-8")
                c = fallback.price(str(info), "gemini:flash", "")
                self.assertAlmostEqual(c, 0.3 + 2.5)
                kv = dict(ln.split("=", 1) for ln in info.read_text(encoding="utf-8").splitlines())
                self.assertEqual(kv["cost_source"], "priced")
                self.assertRegex(kv["price_date"], r"^\d{4}-\d{2}-\d{2}$")
                info.write_text(f"json=1\nusage_json={usage}\ncost_source=none\n", encoding="utf-8")
                self.assertIsNone(fallback.price(str(info), "codex:gpt-unknown-9", ""))  # unknown model: n/a
            finally:
                if old is None:
                    os.environ.pop("LOOPSTER_HOME", None)
                else:
                    os.environ["LOOPSTER_HOME"] = old


if __name__ == "__main__":
    unittest.main()
