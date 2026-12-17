"""Tiers and the shared effort scale (FEATURES § 21.1–21.3, 21.5; S021): kit/engine/tiers.py, translate_effort()
of every adapter, the `tier:` tag key, rung settings that take a tier, calibration keyed by provider · model ·
effort, the tiers.conf template and the install lists."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
import agents  # noqa: E402
import attempts  # noqa: E402
import common  # noqa: E402
import controls  # noqa: E402
import metrics as lm  # noqa: E402
import tiers  # noqa: E402
from agents import base  # noqa: E402

LADDER = list(lm.LADDER)
CONF = {"cx": {"type": "codex"}, "local": {"type": "codex", "oss": "ollama"},
        "localai": {"type": "qwen", "provider": "local", "base_url": "http://localhost:8080/v1"},
        "ds": {"type": "qwen", "provider": "deepseek", "base_url": "https://api.deepseek.com/v1", "key_env": "DS_KEY"},
        "stub": {"type": "custom", "command": "stub {prompt_file}", "efforts": "low high"},
        "plain": {"type": "custom", "command": "plain {prompt_file}"}}


class DefaultMap(unittest.TestCase):
    def setUp(self):
        self.m = tiers.load(None, agent_conf={}, ladder=LADDER)

    def test_default_map_is_todays_ladder(self):
        self.assertEqual(self.m.tiers, {"t1": ["haiku-low"], "t2": ["sonnet-medium"], "t3": ["sonnet-high"],
                                        "t4": ["opus-medium"], "t5": ["opus-high", "opus-xhigh"],
                                        "t6": ["fable-high"]})
        self.assertEqual(self.m.problems, [])
        self.assertEqual(self.m.ladder("claude"), LADDER)

    def test_every_tier_resolves(self):
        for t, first in (("t1", "haiku-low"), ("t2", "sonnet-medium"), ("t3", "sonnet-high"),
                         ("t4", "opus-medium"), ("t5", "opus-high"), ("t6", "fable-high")):
            r = self.m.resolve(t)
            self.assertEqual((r["tier"], r["start"], r["effort"]), (t, first, None))
            self.assertEqual(r["candidates"], self.m.tiers[t])

    def test_tier_with_effort(self):
        r = self.m.resolve("t5-xhigh")
        self.assertEqual((r["tier"], r["effort"], r["start"], r["candidates"]), ("t5", "xhigh", "opus-xhigh",
                                                                                 ["opus-xhigh"]))
        self.assertEqual(self.m.resolve("t3-xhigh")["start"], "sonnet-xhigh")
        with self.assertRaises(tiers.TierError):        # haiku-xhigh is not on LOOPSTER_LADDER
            self.m.resolve("t1-xhigh")
        for bad in ("t7", "t0", "t4-max", "t4-ultra", "t4-", "x4", ""):
            with self.assertRaises(tiers.TierError, msg=bad):
                self.m.resolve(bad)

    def test_every_claude_rung_alias_resolves_as_before(self):
        want = {"haiku-low": "t1", "sonnet-medium": "t2", "sonnet-high": "t3", "sonnet-xhigh": "t3",
                "opus-medium": "t4", "opus-high": "t5", "opus-xhigh": "t5", "fable-high": "t6"}
        for rung, t in want.items():
            r = self.m.resolve(rung)
            self.assertEqual((r["tier"], r["start"]), (t, rung), rung)   # a rung tag starts on itself
            self.assertEqual(r["candidates"][0], rung)
            self.assertEqual(self.m.tier_of(rung), t)
        self.assertEqual(self.m.tier_of("haiku-medium"), "t1")             # off the map and the ladder -> t1

    def test_old_program_with_rung_tags_resolves_exactly(self):
        text = "\n".join(f"- [ ] **S00{i}** {{rung:{r} est:5m tok:1M}} Do it." for i, r in enumerate(LADDER))
        for line, rung in zip(text.splitlines(), LADDER):
            tag = common.parse_tag(line)
            self.assertNotIn("tier", tag)
            self.assertEqual(self.m.resolve(tag["rung"])["start"], rung)
            self.assertEqual(lm.parse_tag(line), {"rung": rung, "est": "5m", "tok": "1M"})


class FileMap(unittest.TestCase):
    def load(self, text, conf=CONF, ladder=LADDER):
        d = tempfile.mkdtemp()
        Path(d, "tiers.conf").write_text(text, encoding="utf-8")
        return tiers.load(d, agent_conf=conf, ladder=ladder)

    def test_template_is_the_default_map(self):
        m = self.load((KIT / "tiers.conf.template").read_text(encoding="utf-8"))
        self.assertEqual(m.problems, [])
        self.assertEqual(m.tiers, tiers.load(None, agent_conf={}, ladder=LADDER).tiers)

    def test_other_vendors_and_problems(self):
        m = self.load("t2 = claude:sonnet-medium cx:gpt-6.2-sol-low localai:qwen3-coder:30b\n"
                      "t4 = claude:opus-medium cx:gpt-6.2-sol-medium\n"
                      "t9 = claude:opus-high\n"
                      "t3 = claude:opus-max\n"
                      "t5 = nobody:m-high claude:haiku-high\n"
                      "t6 = cx:gpt-6.2-sol-ultra\n"
                      "garbage\n")
        self.assertEqual(m.tiers["t2"], ["sonnet-medium", "cx:gpt-6.2-sol-low", "localai:qwen3-coder:30b"])
        self.assertEqual(m.tiers["t3"], ["sonnet-high"])        # max refused -> default kept
        self.assertEqual(m.tiers["t5"], ["opus-high", "opus-xhigh"])   # nothing valid -> default kept
        self.assertEqual(m.tiers["t6"], ["fable-high"])
        lines = sorted(n for n, _ in m.problems)
        self.assertEqual(lines, [3, 4, 4, 5, 5, 5, 6, 6, 7])
        self.assertTrue(any("not on LOOPSTER_LADDER" in p for _, p in m.problems))
        self.assertEqual(m.tier_of("cx:gpt-6.2-sol-medium"), "t4")
        self.assertEqual(m.ladder("cx"), ["cx:gpt-6.2-sol-low", "cx:gpt-6.2-sol-medium"])
        self.assertEqual(m.ladder("claude"), LADDER)
        r = m.resolve("t2-high")
        self.assertEqual(r["candidates"], ["sonnet-high", "cx:gpt-6.2-sol-high", "localai:qwen3-coder:30b"])
        r = m.resolve("cx:gpt-6.2-sol-low")
        self.assertEqual((r["tier"], r["start"]), ("t2", "cx:gpt-6.2-sol-low"))
        self.assertEqual(r["candidates"], ["cx:gpt-6.2-sol-low", "sonnet-medium", "localai:qwen3-coder:30b"])

    def test_mixed_ladder_keeps_its_order(self):
        ladder = ["haiku-low", "cx:gpt-6.2-sol-low", "opus-medium", "cx:gpt-6.2-sol-high"]
        m = self.load("t1 = claude:haiku-low\n", ladder=ladder)
        self.assertEqual(m.ladder("cx"), ["cx:gpt-6.2-sol-low", "cx:gpt-6.2-sol-high"])
        self.assertEqual(m.ladder("claude"), ["haiku-low", "opus-medium"])

    def test_cli(self):
        d = tempfile.mkdtemp()
        Path(d, "tiers.conf").write_text("t9 = claude:opus-high\n", encoding="utf-8")
        env = dict(os.environ, LOOPSTER_HOME=d, LOOPSTER_LADDER=" ".join(LADDER))
        run = lambda *a: subprocess.run([sys.executable, "-B", str(KIT / "engine" / "tiers.py"), *a, "--loop", d],
                                        capture_output=True, text=True, env=env)
        p = run("resolve", "t3-xhigh", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["start"], "sonnet-xhigh")
        p = run("check")
        self.assertEqual(p.returncode, 1)
        self.assertIn("line 1", p.stdout)
        p = run("show", "--json")
        self.assertEqual(json.loads(p.stdout)["tiers"]["t6"], ["fable-high"])
        self.assertEqual(run("resolve", "t8").returncode, 2)


class Efforts(unittest.TestCase):
    LEVELS = ("none", "low", "medium", "high", "xhigh")

    def tr(self, name, model, conf=CONF):
        a = agents.get(name, conf)
        return {lv: a.translate_effort(lv, model) for lv in self.LEVELS}

    def test_scale(self):
        self.assertEqual(common.EFFORT_SCALE, self.LEVELS)
        self.assertEqual(base.EFFORT_SCALE, self.LEVELS)
        for name in ("claude", "codex", "gemini", "qwen", "cx", "local", "localai", "ds", "stub", "plain"):
            a = agents.get(name, CONF)
            self.assertEqual(a.translate_effort("", "m"), (None, None, ""))
            for bad in ("max", "ultra", "huge"):
                with self.assertRaises(ValueError):
                    a.translate_effort(bad, "m")

    def test_claude(self):
        t = self.tr("claude", "opus")
        self.assertEqual({k: v[0] for k, v in t.items()},
                         {"none": "low", "low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh"})
        self.assertEqual(t["none"][1:], ("low", "effort: claude:opus has no none; using low"))
        self.assertEqual(t["high"][2], "")

    def test_codex(self):
        for name in ("codex", "cx"):
            t = self.tr(name, "gpt-6.2-sol")
            self.assertEqual({k: v[0] for k, v in t.items()}, {k: k for k in self.LEVELS})
        self.assertEqual({k: v[0] for k, v in self.tr("local", "qwen3").items()}, {k: None for k in self.LEVELS})

    def test_gemini(self):
        flash = self.tr("gemini", "gemini-3-flash")
        self.assertEqual({k: v[0] for k, v in flash.items()},
                         {"none": {"thinkingLevel": "MINIMAL"}, "low": {"thinkingLevel": "LOW"},
                          "medium": {"thinkingLevel": "MEDIUM"}, "high": {"thinkingLevel": "HIGH"},
                          "xhigh": {"thinkingLevel": "HIGH"}})
        self.assertEqual(flash["xhigh"][1], "high")
        pro = self.tr("gemini", "pro")
        self.assertEqual({k: v[0]["thinkingLevel"] for k, v in pro.items()},
                         {"none": "LOW", "low": "LOW", "medium": "LOW", "high": "HIGH", "xhigh": "HIGH"})
        b = self.tr("gemini", "gemini-2.5-flash")
        self.assertEqual({k: v[0]["thinkingBudget"] for k, v in b.items()},
                         {"none": 0, "low": 1024, "medium": 8192, "high": 24576, "xhigh": 24576})
        b = self.tr("gemini", "gemini-2.5-pro")
        self.assertEqual((b["none"][0], b["xhigh"][0]), ({"thinkingBudget": 128}, {"thinkingBudget": 32768}))

    def test_qwen(self):
        for name in ("qwen", "ds"):
            t = self.tr(name, "deepseek-v4-pro")
            self.assertEqual(t["none"][0], False)
            for lv in self.LEVELS[1:]:
                self.assertEqual(t[lv][0], {"effort": lv})
        self.assertEqual({k: v[0] for k, v in self.tr("localai", "qwen3-coder:30b").items()},
                         {k: None for k in self.LEVELS})

    def test_custom(self):
        t = self.tr("stub", "m1")
        self.assertEqual({k: v[0] for k, v in t.items()},
                         {"none": "low", "low": "low", "medium": "low", "high": "high", "xhigh": "high"})
        self.assertEqual({k: v[0] for k, v in self.tr("plain", "m1").items()}, {k: None for k in self.LEVELS})

    def test_settings_file(self):
        """Gemini CLI and Qwen Code take the effort through a per-attempt system settings file (§ 21.2)."""
        for name, var, model, want in (
                ("gemini", "GEMINI_CLI_SYSTEM_SETTINGS_PATH", "gemini-3-flash",
                 {"modelConfigs": {"overrides": [{"match": {"model": "gemini-3-flash"}, "modelConfig": {
                     "generateContentConfig": {"thinkingConfig": {"thinkingLevel": "MEDIUM"}}}}]}}),
                ("ds", "QWEN_CODE_SYSTEM_SETTINGS_PATH", "deepseek-v4-pro",
                 {"model": {"generationConfig": {"reasoning": {"effort": "medium"}}}})):
            a = agents.get(name, CONF)
            a.system_settings_paths = ()
            d = tempfile.mkdtemp()
            req = base.LaunchRequest(prompt_file="p", model=model, effort="medium", settings_dir=d)
            la = a.launch(req)
            path = la.env[var]
            self.assertEqual(path, os.path.join(d, name + ".json"))
            self.assertEqual(json.loads(Path(path).read_text(encoding="utf-8")), want)
            self.assertEqual(la.effort, "medium")
            # a machine system settings file is never replaced: no effort applied, logged
            sysf = Path(d, "system.json")
            sysf.write_text("{}", encoding="utf-8")
            a.system_settings_paths = (str(sysf),)
            la = a.launch(base.LaunchRequest(prompt_file="p", model=model, effort="medium",
                                             settings_dir=tempfile.mkdtemp()))
            self.assertNotIn(var, la.env)
            self.assertIsNone(la.effort)
            self.assertIn("system settings file", " ".join(la.notes))
            a.system_settings_paths = ()
            la = a.launch(base.LaunchRequest(prompt_file="p", model=model, effort="medium",
                                             settings_dir=tempfile.mkdtemp(), env={var: "/etc/x.json"}))
            self.assertEqual(la.env[var], "/etc/x.json")
            self.assertIsNone(la.effort)
            # without a settings folder (the 4.7 runners) nothing changes
            la = a.launch(base.LaunchRequest(prompt_file="p", model=model, effort="medium"))
            self.assertNotIn(var, la.env)

    def test_cli_launch_settings_dir(self):
        """The runners pass `cli.py launch --settings-dir` (S025): the Gemini effort file is written there."""
        from agents import gemini
        if any(os.path.exists(p) for p in gemini.SYSTEM_SETTINGS):
            self.skipTest("this machine has a Gemini system settings file")
        d = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if k != "GEMINI_CLI_SYSTEM_SETTINGS_PATH"}
        env["LOOPSTER_HOME"] = d
        r = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "agents" / "cli.py"), "launch",
                            "--agent", "gemini", "--model=gemini-2.5-pro", "--effort=high", "--prompt-file",
                            os.path.join(d, "p"), "--settings-dir", os.path.join(d, "s")],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        path = json.loads(r.stdout)["env"]["GEMINI_CLI_SYSTEM_SETTINGS_PATH"]
        self.assertEqual(path, os.path.join(d, "s", "gemini.json"))
        self.assertIn("thinking", Path(path).read_text(encoding="utf-8").lower())

    def test_effort_words_in_rungs(self):
        self.assertEqual(agents.parse_rung("gemini:pro-high", {}), ("gemini", "pro", "high"))
        self.assertEqual(agents.parse_rung("gemini:flash-lite", {}), ("gemini", "flash-lite", ""))
        self.assertEqual(agents.parse_rung("qwen:qwen3.8-max-none", {}), ("qwen", "qwen3.8-max", "none"))
        self.assertEqual(agents.parse_rung("codex:gpt-6.2-sol-none", {}), ("codex", "gpt-6.2-sol", "none"))

    def test_caps(self):
        want = {"claude": {"browser", "web", "mcp", "subagents", "images"},
                "codex": {"browser", "web", "mcp", "images"},
                "gemini": {"browser", "web", "mcp", "subagents", "images"},
                "qwen": {"web", "mcp", "subagents"}, "plain": set()}
        for name, caps in want.items():
            self.assertEqual(set(agents.get(name, CONF).caps), caps, name)
        conf = dict(CONF, vis={"type": "qwen", "caps": "web, images"})
        self.assertEqual(agents.get("vis", conf).caps, ("web", "images"))
        self.assertTrue(set(base.CAPS) >= {"browser", "web", "mcp", "subagents", "images"})


class Tags(unittest.TestCase):
    def test_tag_keys(self):
        tag = common.parse_tag("- [ ] **S001** {tier:t4 est:12m tok:3M vendors:claude,cx local-only caps:browser,web}")
        self.assertEqual((tag["rung"], tag["tier"], tag["vendors"], tag["local_only"], tag["caps"]),
                         (None, "t4", ["claude", "cx"], True, ["browser", "web"]))
        self.assertEqual(lm.parse_tag("x {tier:t5-xhigh est:9m tok:2M}"), {"tier": "t5-xhigh", "est": "9m",
                                                                         "tok": "2M"})
        tag = common.parse_tag("{rung:opus-high est:1m tok:1M}")
        for k in ("tier", "vendors", "local_only", "caps"):
            self.assertNotIn(k, tag)

    def test_rung_settings_take_a_tier(self):
        for key in ("LOOPSTER_DEFAULT_RUNG", "LOOPSTER_FLOOR_RUNG", "LOOPSTER_VERIFY_RUNG", "LOOPSTER_FABLE_FALLBACK",
                    "LOOPSTER_LIMIT_FALLBACK_MAX_RUNG"):
            for v in ("t4", "t5-xhigh", "opus-high"):
                self.assertEqual(controls.validate_value(key, v, LADDER), v, (key, v))
            for v in ("t7", "t4-max", "opus-max"):
                with self.assertRaises(controls.ControlError):
                    controls.validate_value(key, v, LADDER)
        self.assertEqual(controls.validate_value("LOOPSTER_RUNG_TRIAL_VENDORS", "1", LADDER), "1")
        self.assertEqual(controls.CATALOGUE["LOOPSTER_RUNG_TRIAL_VENDORS"]["default"], "0")
        self.assertTrue(controls.TIER_RE.match("t3") and controls.TIER_RE.match("t6-none"))
        self.assertFalse(controls.TIER_RE.match("t6-max"))


class Calibration(unittest.TestCase):
    def rec(self, rung, secs, tok, **kw):
        r = {"outcome": "done", "rung": rung, "secs": secs, "tokens_total": tok, "program": "p", "step": "S1",
             "attempt": 1}
        r.update(kw)
        return r

    def test_claude_numbers_unchanged(self):
        recs = [self.rec("opus-high", 600, 3_000_000) for _ in range(5)]
        cal = lm.calibration(None, recs)
        self.assertEqual(cal["opus-high"], (600, 3_000_000, "calibrated(5)"))
        self.assertEqual(cal["sonnet-high"][2], "default")
        rows = lm.calibration_table(recs)
        self.assertEqual([(r["rung"], r["provider"], r["model"], r["effort"], r["tier"]) for r in rows],
                         [("opus-high", "claude", "opus", "high", "t5")])

    def test_codex_never_borrows_claude(self):
        recs = [self.rec("opus-high", 600, 3_000_000) for _ in range(5)]
        recs += [self.rec("codex:gpt-6.2-sol-high", 300, 900_000, agent="codex") for _ in range(2)]
        cal = lm.calibration(None, recs)
        self.assertEqual(cal["codex:gpt-6.2-sol-high"][2], "default")
        self.assertEqual(cal["opus-high"][2], "calibrated(5)")
        rows = {r["rung"]: r for r in lm.calibration_table(recs)}
        self.assertEqual((rows["codex:gpt-6.2-sol-high"]["provider"], rows["codex:gpt-6.2-sol-high"]["done"]),
                         ("openai", 2))

    def test_key(self):
        self.assertEqual(lm.calibration_key({"rung": "opus-high"}), ("claude", "opus", "high"))
        self.assertEqual(lm.calibration_key({"rung": "codex:gpt-6.2-sol-medium"}),
                         ("openai", "gpt-6.2-sol", "medium"))

    def test_cost_per_finished_step_and_views(self):
        """S023 (§ 21.5, § 21.6): the Cost per finished step column, the Tier column, the tier beside the rung."""
        recs = [self.rec("opus-high", 600, 3_000_000, cost_usd=c, step="S%d" % i) for i, c in enumerate((1.0, 2.0, 4.0))]
        recs.append(self.rec("opus-high", 600, 3_000_000, step="S9"))         # unpriced: left out of the median
        row = lm.calibration_table(recs)[0]
        self.assertEqual((row["tier"], row["cost_median"]), ("t5", 2.0))
        self.assertIsNone(lm.calibration_table([self.rec("opus-high", 600, 1)])[0]["cost_median"])
        import status
        md = status.render_calibration([row])
        self.assertIn("| Rung | Tier | Done |", md)
        self.assertIn("| opus · high | t5 | 4 |", md)
        self.assertIn("| $2.00 |", md)
        self.assertEqual(status.tag_tier({"tier": "t5-xhigh"}), "t5")
        self.assertIsNone(status.tag_tier({"rung": "opus-high"}))
        self.assertEqual(status.ftier("t4", "opus · medium"), "t4 · opus · medium")
        self.assertEqual(status.ftier(None, "opus · medium"), "opus · medium")
        self.assertEqual(status.tier_start(None, "t4"), "opus-medium")

    def test_normalise_adds_tier(self):
        self.assertEqual(attempts.normalise({"rung": "sonnet-xhigh"})["tier"], "t3")
        self.assertEqual(attempts.normalise({"rung": "opus-high", "tier": "t6"})["tier"], "t6")


class Install(unittest.TestCase):
    def test_lists(self):
        sh = (KIT / "install.sh").read_text(encoding="utf-8")
        ps = (KIT / "win" / "install.ps1").read_text(encoding="utf-8")
        boot = (KIT / "make_bootstrap.sh").read_text(encoding="utf-8")
        for text in (sh, ps, boot):
            self.assertIn("engine/tiers.py", text)
            self.assertIn("tiers.conf.template", text)
        self.assertIn('if [ ! -f "$loop/tiers.conf" ]', sh)
        self.assertIn("'tiers.conf'", ps)

    def test_every_list_names_the_files_install_copies(self):
        """The one-file installer (make_bootstrap.sh) writes a kit home; install.sh stops when a file of its list is
        missing there."""
        def words(path, name):
            text = (KIT / path).read_text(encoding="utf-8")
            return set(re.search(r"^%s=\((.*?)\)" % name, text, re.S | re.M).group(1).split())
        files = words("install.sh", "files")
        self.assertIn("heavy.sh", files)
        self.assertEqual(files - words("make_bootstrap.sh", "kit_files"), set())
        ps = (KIT / "win" / "install.ps1").read_text(encoding="utf-8")
        listed = set(re.findall(r"'([^']+)'", re.search(r"\$files = @\((.*?)\)\n", ps, re.S).group(1)))
        self.assertEqual(files - listed, set())


if __name__ == "__main__":
    unittest.main()
