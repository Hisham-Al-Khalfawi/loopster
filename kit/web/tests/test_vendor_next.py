"""Vendor-neutral escalation and fallback (FEATURES § 21.4; S022): tiers.choose() and the runner calls
`tiers.py next` and `tiers.py can-run`: the start of tier and rung tags, the step keys (vendors:, local-only,
caps:), the three LOOPSTER_VENDOR_POLICY values, the usage-limit chain and the default Claude-only map (exactly 4.7)."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
import common  # noqa: E402
import controls  # noqa: E402
import metrics as lm  # noqa: E402
import tiers  # noqa: E402

LADDER = list(lm.LADDER)
CONF = {"cx": {"type": "codex"},
        "localai": {"type": "qwen", "provider": "local", "base_url": "http://localhost:8080/v1"},
        "lan": {"type": "qwen", "base_url": "http://127.0.0.1:9000/v1"},
        "plain": {"type": "custom", "command": "plain {prompt_file}"}}
MIXED = """t2 = claude:sonnet-medium cx:gpt-6.2-sol-low
t4 = claude:opus-medium cx:gpt-6.2-sol-medium
t5 = claude:opus-high claude:opus-xhigh cx:gpt-6.2-sol-high
"""


def tag(text):
    return common.parse_tag(text)


def ok(_rung):
    return ""


class DefaultMapIs47(unittest.TestCase):
    """With the built-in map every choice is the 4.7 planned rung: no switch, ever."""

    def setUp(self):
        self.m = tiers.load(None, agent_conf={}, ladder=LADDER)

    def test_rung_tags(self):
        for i, r in enumerate(LADDER):
            t = tag("{rung:%s est:1m}" % r)
            self.assertEqual(tiers.choose(self.m, t, "start", planned=r, usable=ok)["rung"], r)
            up = LADDER[min(i + 1, len(LADDER) - 1)]
            got = tiers.choose(self.m, t, "retry", planned=up, last=r, counted=1, usable=ok)
            self.assertEqual((got["rung"], got["switch"]), (up, ""), r)
        for pol in tiers.POLICIES:
            got = tiers.choose(self.m, tag("{rung:fable-high}"), "retry", planned="fable-high", last="fable-high",
                               counted=2, policy=pol, usable=ok)
            self.assertEqual((got["rung"], got["switch"]), ("fable-high", ""), pol)

    def test_tier_tags_start_on_planned(self):
        got = tiers.choose(self.m, tag("{tier:t4 est:1m}"), "start", planned="opus-medium", usable=ok)
        self.assertEqual(got, {"rung": "opus-medium", "tier": "t4", "switch": "", "from": ""})
        got = tiers.choose(self.m, tag("{tier:t5-xhigh}"), "retry", planned="fable-high", last="opus-xhigh",
                           counted=1, usable=ok)
        self.assertEqual((got["rung"], got["tier"], got["switch"]), ("fable-high", "t6", ""))

    def test_ceiling_holds_claude(self):
        # the 4.7 policy kept opus-medium (a ceiling): the tier order never lifts Claude above it
        got = tiers.choose(self.m, tag("{rung:opus-medium}"), "retry", planned="opus-medium", last="opus-medium",
                           counted=1, usable=ok)
        self.assertEqual((got["rung"], got["switch"]), ("opus-medium", ""))

    def test_limit_with_claude_only_waits(self):
        got = tiers.choose(self.m, tag("{tier:t4}"), "limit", planned="opus-medium",
                           usable=lambda r: "usage limit" if common.rung_agent(r) == "claude" else "")
        self.assertIn("wait", got)


class Mixed(unittest.TestCase):
    def setUp(self):
        t, p = tiers.parse(MIXED, CONF, LADDER)
        self.assertEqual(p, [])
        self.m = tiers.TierMap(t, p, LADDER, CONF)

    def test_vendors_key_moves_the_start(self):
        got = tiers.choose(self.m, tag("{tier:t2 vendors:cx}"), "start", planned="sonnet-medium", usable=ok)
        self.assertEqual(got, {"rung": "cx:gpt-6.2-sol-low", "tier": "t2", "switch": "not allowed: vendors",
                               "from": "sonnet-medium"})
        got = tiers.choose(self.m, tag("{tier:t2 vendors:cx}"), "retry", planned="sonnet-high",
                           last="cx:gpt-6.2-sol-low", counted=1, usable=ok)
        self.assertEqual((got["rung"], got["tier"], got["switch"]), ("cx:gpt-6.2-sol-medium", "t4", ""))

    def test_same_vendor_first_climbs_then_crosses(self):
        got = tiers.choose(self.m, tag("{tier:t4}"), "retry", planned="opus-high", last="opus-medium", counted=1,
                           usable=ok)
        self.assertEqual((got["rung"], got["switch"]), ("opus-high", ""))
        got = tiers.choose(self.m, tag("{rung:cx:gpt-6.2-sol-high}"), "retry", planned="opus-medium",
                           last="cx:gpt-6.2-sol-high", counted=1, usable=ok)
        self.assertEqual((got["rung"], got["switch"]), ("fable-high", "top of cx"))

    def test_switch_first(self):
        t = tag("{tier:t4}")
        got = tiers.choose(self.m, t, "retry", planned="opus-high", last="opus-medium", counted=1,
                           policy="switch-first", usable=ok)
        self.assertEqual((got["rung"], got["switch"], got["from"]),
                         ("cx:gpt-6.2-sol-medium", "retry, switch-first", "opus-medium"))
        got = tiers.choose(self.m, t, "retry", planned="opus-high", last="cx:gpt-6.2-sol-medium", counted=2,
                           policy="switch-first", failed=["opus-medium", "cx:gpt-6.2-sol-medium"], usable=ok)
        self.assertEqual((got["rung"], got["switch"]), ("cx:gpt-6.2-sol-high", ""))   # both failed: climb cx

    def test_pinned(self):
        t = tag("{tier:t2 vendors:cx}")
        got = tiers.choose(self.m, t, "retry", last="cx:gpt-6.2-sol-low", counted=1, policy="pinned",
                           first_agent="cx", usable=ok)
        self.assertEqual((got["rung"], got["switch"]), ("cx:gpt-6.2-sol-medium", ""))
        got = tiers.choose(self.m, tag("{tier:t4}"), "retry", planned="opus-high", last="opus-medium", counted=1,
                           policy="pinned", first_agent="claude", usable=ok)
        self.assertEqual(got["rung"], "opus-high")
        self.assertEqual(tiers.choose(self.m, tag("{tier:t4}"), "limit", planned="opus-medium", policy="pinned",
                                      usable=ok), {"wait": "pinned"})

    def test_limit_chain(self):
        lim = (lambda r: "usage limit" if common.rung_agent(r) == "claude" else "")
        got = tiers.choose(self.m, tag("{tier:t4}"), "limit", planned="opus-medium", usable=lim)
        self.assertEqual((got["rung"], got["switch"]), ("cx:gpt-6.2-sol-medium", "usage limit"))
        got = tiers.choose(self.m, tag("{tier:t4 vendors:claude}"), "limit", planned="opus-medium", usable=lim)
        self.assertIn("wait", got)

    def test_unusable_moves_within_the_tier(self):
        t, p = tiers.parse("t4 = cx:gpt-6.2-sol-medium claude:opus-medium\n", CONF, LADDER)
        m = tiers.TierMap(t, p, LADDER, CONF)
        got = tiers.choose(m, tag("{tier:t4}"), "start", planned="opus-medium",
                           usable=lambda r: "codex not found on PATH" if r.startswith("cx:") else "")
        self.assertEqual((got["rung"], got["switch"]), ("opus-medium", "unavailable: codex not found on PATH"))
        got = tiers.choose(m, tag("{tier:t4}"), "start", planned="opus-medium", usable=ok)
        self.assertEqual((got["rung"], got["switch"]), ("cx:gpt-6.2-sol-medium", ""))

    def test_local_only_and_caps(self):
        t, p = tiers.parse("t2 = claude:sonnet-medium localai:qwen3-coder lan:q2 plain:m1\n", CONF, LADDER)
        m = tiers.TierMap(t, p, LADDER, CONF)
        got = tiers.choose(m, tag("{tier:t2 local-only}"), "start", planned="sonnet-medium", usable=ok)
        self.assertEqual((got["rung"], got["switch"]), ("localai:qwen3-coder", "not allowed: local-only"))
        self.assertTrue(tiers.is_local("lan", CONF))
        self.assertFalse(tiers.is_local("cx", CONF))
        self.assertEqual(tiers.choose(self.m, tag("{tier:t2 local-only}"), "start", planned="sonnet-medium",
                                      usable=ok), {"defer": "local-only", "tier": "t2"})
        self.assertEqual(tiers.choose(m, tag("{tier:t2 vendors:plain caps:browser}"), "start",
                                      planned="sonnet-medium", usable=ok),
                         {"defer": "vendors:plain caps:browser", "tier": "t2"})
        got = tiers.choose(m, tag("{tier:t2 caps:browser,mcp}"), "start", planned="sonnet-medium", usable=ok)
        self.assertEqual(got["rung"], "sonnet-medium")


class Trial(unittest.TestCase):
    """`next --why trial` (§ 21.5, LOOPSTER_RUNG_TRIAL_VENDORS=1): the tier's next allowed, usable candidate of
    another vendor than the step's start; none -> {} (the runner keeps the 4.7 one-rung-down shift)."""

    def setUp(self):
        t, p = tiers.parse(MIXED + "t3 = claude:sonnet-high localai:qwen3-coder cx:gpt-6.2-sol-low\n", CONF, LADDER)
        self.assertEqual(p, [])
        self.m = tiers.TierMap(t, p, LADDER, CONF)

    def test_next_other_vendor(self):
        got = tiers.choose(self.m, tag("{tier:t4}"), "trial", planned="opus-medium", usable=ok)
        self.assertEqual(got, {"rung": "cx:gpt-6.2-sol-medium", "tier": "t4", "switch": "rung trial",
                               "from": "opus-medium"})
        got = tiers.choose(self.m, tag("{rung:opus-high}"), "trial", planned="opus-high", usable=ok)
        self.assertEqual((got["rung"], got["tier"]), ("cx:gpt-6.2-sol-high", "t5"))
        # the next one in the row: localai before cx
        got = tiers.choose(self.m, tag("{tier:t3}"), "trial", planned="sonnet-high", usable=ok)
        self.assertEqual(got["rung"], "localai:qwen3-coder")

    def test_keys_and_usable_honoured(self):
        t3 = "{tier:t3 %s}"
        self.assertEqual(tiers.choose(self.m, tag(t3 % "vendors:claude,cx"), "trial", planned="sonnet-high",
                                      usable=ok)["rung"], "cx:gpt-6.2-sol-low")
        self.assertEqual(tiers.choose(self.m, tag(t3 % "caps:browser"), "trial", planned="sonnet-high",
                                      usable=ok)["rung"], "cx:gpt-6.2-sol-low")
        self.assertEqual(tiers.choose(self.m, tag("{tier:t3}"), "trial", planned="sonnet-high",
                                      usable=lambda r: "not installed" if r.startswith("localai:") else "")["rung"],
                         "cx:gpt-6.2-sol-low")
        self.assertEqual(tiers.choose(self.m, tag(t3 % "vendors:claude"), "trial", planned="sonnet-high",
                                      usable=ok), {})
        self.assertEqual(tiers.choose(self.m, tag("{tier:t4}"), "trial", planned="opus-medium",
                                      usable=lambda r: "usage limit" if r.startswith("cx:") else ""), {})

    def test_none(self):
        self.assertEqual(tiers.choose(self.m, tag("{tier:t4}"), "trial", planned="opus-medium",
                                      policy="pinned", usable=ok), {})
        dm = tiers.load(None, agent_conf={}, ladder=LADDER)
        for t in ("{tier:t4}", "{rung:opus-high}"):
            self.assertEqual(tiers.choose(dm, tag(t), "trial", planned="opus-medium", usable=ok), {}, t)


class Settings(unittest.TestCase):
    def test_rung_policy_takes_tier_settings(self):
        vals = {k: c["default"] for k, c in controls.CATALOGUE.items()}
        vals.update(LOOPSTER_LADDER=" ".join(LADDER), LOOPSTER_DEFAULT_RUNG="t4", LOOPSTER_FLOOR_RUNG="t3")
        got = controls.rung_policy(vals, "t9", step="S001")
        self.assertEqual((got["base"], got["planned"]), ("opus-medium", "opus-medium"))
        got = controls.rung_policy(vals, "haiku-low", step="S001")
        self.assertEqual(got["base"], "sonnet-high")
        self.assertEqual(controls.tier_settings({"LOOPSTER_FABLE_FALLBACK": "t5-xhigh"}, LADDER),
                         {"LOOPSTER_FABLE_FALLBACK": "opus-xhigh"})
        self.assertEqual(controls.CATALOGUE["LOOPSTER_VENDOR_POLICY"]["default"], "same-vendor-first")
        self.assertEqual(controls.validate_value("LOOPSTER_VENDOR_POLICY", "pinned", LADDER), "pinned")


class Cli(unittest.TestCase):
    def test_next_and_can_run(self):
        with tempfile.TemporaryDirectory() as d:
            loop = Path(d) / "loopster"
            loop.mkdir()
            (loop / "TASKS.md").write_text(
                "# t\n\n## T1\n\n- [ ] **S001** {tier:t4 est:1m} A. Verify: `true`.\n"
                "- [ ] **S002** {tier:t2 local-only est:1m} B. Verify: `true`.\n"
                "- [ ] **S003** {rung:opus-high est:1m} C. Verify: `true`.\n", encoding="utf-8")
            env = dict(os.environ, LOOPSTER_HOME=d, LOOPSTER_LADDER=" ".join(LADDER))

            def run(*a):
                p = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "tiers.py"), *a, "--loop", str(loop)],
                                   capture_output=True, text=True, env=env)
                return p.returncode, p.stdout
            self.assertEqual(run("next", "--step", "S001", "--planned", "opus-medium"),
                             (0, "agent=claude\nrung=opus-medium\ntier=t4\n"))
            self.assertEqual(run("next", "--step", "S003", "--why", "retry", "--planned", "opus-xhigh", "--last",
                                 "opus-high", "--counted", "1"), (0, "agent=claude\nrung=opus-xhigh\ntier=t5\n"))
            self.assertEqual(run("next", "--step", "S002", "--planned", "sonnet-medium"),
                             (0, "defer=local-only\ntier=t2\n"))
            self.assertEqual(run("can-run", "S001")[0], 0)
            self.assertEqual(run("can-run", "S002"), (1, "defer=local-only\n"))
            self.assertEqual(run("next", "--step", "S009")[0], 2)
            # --why trial: no other vendor in the default map -> empty output, exit 0
            self.assertEqual(run("next", "--step", "S001", "--why", "trial", "--planned", "opus-medium"), (0, ""))
            Path(d, "agents.conf").write_text("[cx]\ntype = custom\ncommand = true {prompt_file}\n", encoding="utf-8")
            (loop / "tiers.conf").write_text("t4 = claude:opus-medium cx:m1\n", encoding="utf-8")
            self.assertEqual(run("next", "--step", "S001", "--why", "trial", "--planned", "opus-medium"),
                             (0, "agent=cx\nrung=cx:m1\ntier=t4\nswitch=rung trial\nfrom=opus-medium\n"))


if __name__ == "__main__":
    unittest.main()
