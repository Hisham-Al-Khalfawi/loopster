"""Settings for the tier map (FEATURES § 21.3–21.4; S024): `controls.py tiers show|set|reset` (validated, audited,
next attempt), the `tiers` view in `controls.py show --json --full`, the settings.throughput permission of the web
op, the `/api/control` op `tiers` argv, and the doctor rows for tiers with no installed candidate, `pinned` with
LOOPSTER_LIMIT_FALLBACK and a LOOPSTER_LADDER that mixes agents."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "web"))
import controls  # noqa: E402
import permissions  # noqa: E402
import tiers  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="looptiers."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.loop = self.tmp / "loopster"
        (self.loop / ".state").mkdir(parents=True)
        kh = self.tmp / "kit"
        kh.mkdir()
        (kh / "agents.conf").write_text("[stub]\ntype = custom\ncommand = stub-cli {prompt_file}\nefforts = low high\n")
        p = mock.patch.dict(os.environ, {"LOOPSTER_CONFIG": "", "LOOPSTER_HOME": str(kh), "PATH": str(self.tmp / "bin") + os.pathsep + os.environ.get("PATH", "")})
        p.start()
        self.addCleanup(p.stop)

    def ctl(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = controls.main(["--loop-dir", str(self.loop), *args])
        return rc, out.getvalue(), err.getvalue()

    def conf_text(self):
        f = self.loop / "tiers.conf"
        return f.read_text(encoding="utf-8") if f.is_file() else ""

    def audit(self):
        return [e for e in controls.read_log(self.loop) if e.get("kind") == "tiers"]


class TiersCli(Base):
    def test_show_default_map(self):
        rc, out, _ = self.ctl("tiers", "show", "--json")
        self.assertEqual(rc, 0)
        v = json.loads(out)
        self.assertEqual([t["tier"] for t in v["tiers"]], list(tiers.TIERS))
        t5 = v["tiers"][4]
        self.assertEqual([c["rung"] for c in t5["candidates"]], ["opus-high", "opus-xhigh"])
        self.assertTrue(all(c["agent"] == "claude" for c in t5["candidates"]))
        self.assertFalse(t5["custom"])
        self.assertEqual(v["policy"], "same-vendor-first")
        self.assertEqual(v["trial_vendors"], "0")
        self.assertEqual(v["problems"], [])

    def test_set_writes_the_line_audits_and_show_marks_it(self):
        rc, out, err = self.ctl("tiers", "set", "t4", "claude:opus-medium", "stub:m1-high")
        self.assertEqual(rc, 0, err)
        self.assertIn("next attempt", out)
        self.assertIn("t4 = claude:opus-medium stub:m1-high", self.conf_text())
        a = self.audit()
        self.assertEqual((a[-1]["key"], a[-1]["result"]), ("t4", "ok"))
        self.assertEqual(a[-1]["old"], "opus-medium")
        self.assertEqual(a[-1]["new"], "opus-medium stub:m1-high")
        v = json.loads(self.ctl("tiers", "show", "--json")[1])
        t4 = v["tiers"][3]
        self.assertTrue(t4["custom"])
        stub = t4["candidates"][1]
        self.assertEqual((stub["agent"], stub["installed"], stub["usable"]), ("stub", False, False))
        self.assertTrue(stub["reason"])
        self.assertEqual(tiers.load(str(self.loop)).tiers["t4"], ["opus-medium", "stub:m1-high"])

    def test_set_replaces_the_line_and_keeps_comments(self):
        (self.loop / "tiers.conf").write_text("# my map\nt4 = claude:opus-medium\nt2 = claude:sonnet-medium\n")
        self.assertEqual(self.ctl("tiers", "set", "t4", "claude:opus-high")[0], 0)
        text = self.conf_text()
        self.assertIn("# my map", text)
        self.assertEqual(text.count("t4 ="), 1)
        self.assertIn("t4 = claude:opus-high", text)
        self.assertIn("t2 = claude:sonnet-medium", text)

    def test_set_refuses_bad_values_and_audits_the_refusal(self):
        for args in (("t7", "claude:opus-high"), ("t4", "claude:opus-max"), ("t4", "nosuch:m-low"),
                     ("t4", "claude:opus-low"), ("t4",), ("t4",) + ("claude:opus-high",) * 7):
            rc, _, err = self.ctl("tiers", "set", *args)
            self.assertEqual(rc, 2, args)
            self.assertTrue(err.startswith("controls: "), err)
        self.assertEqual(self.conf_text(), "")
        self.assertTrue(all(e["result"].startswith("rejected") for e in self.audit()))

    def test_reset_one_tier_and_all(self):
        self.ctl("tiers", "set", "t4", "stub:m1-high")
        self.ctl("tiers", "set", "t2", "stub:m1-low")
        self.assertEqual(self.ctl("tiers", "reset", "t4")[0], 0)
        self.assertNotIn("t4 =", self.conf_text())
        self.assertIn("t2 = stub:m1-low", self.conf_text())
        self.assertEqual(self.ctl("tiers", "reset")[0], 0)
        self.assertEqual(tiers.load(str(self.loop)).tiers, {t: list(v) for t, v in tiers.DEFAULT_MAP.items()})
        self.assertEqual(self.audit()[-1]["key"], "all")
        rc, _, err = self.ctl("tiers", "reset", "t9")
        self.assertEqual(rc, 2)

    def test_full_show_carries_the_tiers_view(self):
        rc, out, err = self.ctl("show", "--json", "--full")
        self.assertEqual(rc, 0, err)
        v = json.loads(out)
        self.assertEqual(v["tiers"]["tiers"][0]["candidates"][0]["rung"], "haiku-low")


class WebSide(unittest.TestCase):
    def test_tiers_op_needs_the_throughput_permission(self):
        self.assertEqual(permissions.for_control("tiers"), "settings.throughput")
        self.assertEqual(permissions.settings_perm("LOOPSTER_VENDOR_POLICY"), "settings.throughput")

    def test_tiers_args(self):
        import server as web_server
        self.assertEqual(web_server.tiers_args({"verb": "set", "tier": "t4", "candidates": ["claude:opus-medium",
                                                                                         "codex:gpt-6-low"]}),
                         ["tiers", "set", "--", "t4", "claude:opus-medium", "codex:gpt-6-low"])
        self.assertEqual(web_server.tiers_args({"verb": "reset", "tier": "t2"}), ["tiers", "reset", "--", "t2"])
        self.assertEqual(web_server.tiers_args({"verb": "reset"}), ["tiers", "reset"])
        for bad in ({"verb": "drop"}, {"verb": "set", "tier": "t9", "candidates": ["a:b"]},
                    {"verb": "set", "tier": "t4", "candidates": []}, {"verb": "set", "tier": "t4", "candidates": "x"},
                    {"verb": "set", "tier": "t4", "candidates": ["-rf"]},
                    {"verb": "set", "tier": "t4", "candidates": ["a b"]}):
            with self.assertRaises(web_server.BadRequest):
                web_server.tiers_args(bad)


class LoopKitCli(unittest.TestCase):
    def test_loop_kit_tiers_runs_controls_tiers(self):
        """The runner's no-fit owner-queue line says `loop-kit tiers set <tier> …` (FEATURES § 21.4)."""
        import cli as loopkit
        sub = {s.name: s for s in loopkit.SUBCOMMANDS}["tiers"]
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "loopster").mkdir()
            (Path(d) / "loopster" / "controls.py").write_text("")
            ctx = mock.Mock(py=["python3", "-B"])
            argv, cwd = sub.handler(ctx, ["--repo", d, "set", "t4", "claude:opus-high"])
        self.assertEqual([os.path.basename(argv[2])] + argv[3:], ["controls.py", "tiers", "set", "t4",
                                    "claude:opus-high"])


class DoctorTiers(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(HERE))
        import test_doctor
        self.T = test_doctor
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.root = self.home / "proj"
        (self.root / "loopster").mkdir(parents=True)
        (self.root / "loopster" / "KIT_VERSION").write_text("4.8.0\n")
        (self.home / "kit").mkdir()

    def doctor(self, tools=("bash", "git", "node", "tmux", "flock", "timeout", "claude")):
        import doctor
        m = self.T.FakeMachine(tools=tools)
        env = doctor.Env(os_name="linux", environ={"LOOPSTER_HOME": str(self.home / "kit"),
                                                   "CLAUDE_CONFIG_DIR": str(self.home / "claude")})
        env.which, env.run = m.which, m.run
        env.bind = lambda port: True
        env.kit_server = lambda port: False
        env.disk_free_mb = lambda path: 50000
        env.py_version = (3, 12, 1)
        env.platforms = [str(self.root)]
        env.crontab = ""
        return {r["check"]: r for r in doctor.Doctor(env).run_all()}

    def test_tier_with_no_installed_candidate_warns(self):
        (self.root / "loopster" / "tiers.conf").write_text("t2 = codex:gpt-6.2-sol-low\n"
                                                        "t4 = claude:opus-medium codex:gpt-6.2-sol-medium\n")
        by = self.doctor()
        r = by["tiers proj"]
        self.assertEqual(r["status"], "warn")
        self.assertIn("t2", r["detail"])
        self.assertNotIn("t4", r["detail"])
        self.assertIn("tiers set", r["fix"])

    def test_tiers_all_covered_is_ok(self):
        (self.root / "loopster" / "tiers.conf").write_text("t4 = claude:opus-medium codex:gpt-6.2-sol-medium\n")
        self.assertEqual(self.doctor()["tiers proj"]["status"], "ok")

    def test_no_tiers_conf_no_row(self):
        self.assertNotIn("tiers proj", self.doctor())

    def test_pinned_with_limit_fallback_warns_and_mixed_ladder_suggests_tiers(self):
        (self.root / "loopster" / "models.conf").write_text(
            'LOOPSTER_VENDOR_POLICY="pinned"\nLOOPSTER_LIMIT_FALLBACK="codex:gpt-6.2-sol-medium"\n'
            'LOOPSTER_LADDER="haiku-low sonnet-medium sonnet-high sonnet-xhigh opus-medium codex:gpt-6.2-sol-high '
            'opus-high opus-xhigh fable-high"\n')
        by = self.doctor()
        self.assertEqual(by["vendor policy proj"]["status"], "warn")
        self.assertIn("LOOPSTER_LIMIT_FALLBACK", by["vendor policy proj"]["detail"])
        self.assertEqual(by["ladder proj"]["status"], "warn")
        self.assertIn("tiers.conf", by["ladder proj"]["fix"])


if __name__ == "__main__":
    unittest.main()
