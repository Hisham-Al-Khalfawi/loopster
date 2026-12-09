"""Credit and billing errors of API-key agents (4.11 S017): `base.billing_hit` on one short documented sample per
provider, checked before the rate-limit pattern (`cli.py limit` says `billing` and no `hit`), never on Claude's own
usage-limit texts, rate limits or ordinary failures; `base.capture_sample` keeps the masked last 20 lines of the first
unmatched failure per agent and never overwrites it; `cli.py sample`. No key, token, account id or e-mail is real."""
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
sys.path.insert(0, str(KIT))
from agents import base  # noqa: E402

CLI = KIT / "engine" / "agents" / "cli.py"

# One short sample per provider, as the provider documents it (no key, no account id).
SAMPLES = {
    # https://openrouter.ai/docs/api-reference/errors (402: insufficient credits)
    "openrouter": 'API Error: 402 {"error":{"code":402,"message":"Insufficient credits. Add more using '
                  'https://openrouter.ai/settings/credits"}}',
    # https://platform.openai.com/docs/guides/error-codes (429 insufficient_quota)
    "openai": "API Error: 429 You exceeded your current quota, please check your plan and billing details.",
    # https://api-docs.deepseek.com/quick_start/error_codes (402 Insufficient Balance)
    "deepseek": 'API Error: 402 {"error":{"message":"Insufficient Balance","type":"unknown_error"}}',
    # https://www.alibabacloud.com/help/en/model-studio/error-code (400 Arrearage)
    "dashscope": 'API Error: 400 {"code":"Arrearage","message":"Access denied, please make sure your account is '
                 'in good standing."}',
    # https://ai.google.dev/gemini-api/docs/troubleshooting (400 FAILED_PRECONDITION: enable billing)
    "gemini": "API Error: 400 FAILED_PRECONDITION: Gemini API free tier is not available in your country. "
              "Please enable billing on your project in Google AI Studio.",
}
MORE_BILLING = {
    # https://openrouter.ai/docs/api-reference/errors (402 with a max_tokens hint)
    "openrouter": "402 This request requires more credits, or fewer max_tokens. You requested up to 32000 tokens, "
                  "but can only afford 1200.",
    # https://platform.openai.com/docs/guides/error-codes (the code form)
    "openai": '{"error":{"type":"insufficient_quota","code":"insufficient_quota"}}',
    # https://cloud.google.com/apis/design/errors (BILLING_DISABLED)
    "gemini": "403 This API method requires billing to be enabled. Please enable billing on project and retry. "
              "reason: BILLING_DISABLED",
}
NOT_BILLING = [
    # Claude's own usage-limit texts (3.x runner cases)
    "Claude AI usage limit reached|1765000000",
    "You've hit your limit · resets 3pm (Europe/Berlin)",
    "5-hour limit reached ∙ resets 3pm",
    "Claude usage limit reached. Your limit will reset at 7pm (UTC).",
    # rate limits of the providers
    "API Error: 429 Rate limit exceeded: free-models-per-min. Retry in 30 seconds",
    "429 RESOURCE_EXHAUSTED: You exceeded your current quota, please check your plan and billing details. "
    "For more information on this error, head to: https://ai.google.dev/gemini-api/docs/rate-limits.",
    "API Error: 429 Too Many Requests",
    # ordinary failures
    "Error: tests failed (3 of 120)",
    "API Error: 401 Incorrect API key provided",
    "",
]


def tail20(n):
    return "\n".join(f"line {i}" for i in range(n))


class BillingHit(unittest.TestCase):
    def test_each_provider_sample(self):
        for prov, text in SAMPLES.items():
            with self.subTest(prov=prov):
                self.assertEqual(base.billing_hit(text), prov)
        for prov, text in MORE_BILLING.items():
            with self.subTest(prov=prov, more=True):
                self.assertEqual(base.billing_hit(text), prov)

    def test_not_billing(self):
        for text in NOT_BILLING:
            with self.subTest(text=text[:40]):
                self.assertIsNone(base.billing_hit(text))

    def test_reads_the_end_of_the_output(self):
        self.assertEqual(base.billing_hit(SAMPLES["deepseek"] + "\n" + tail20(5)), "deepseek")
        self.assertIsNone(base.billing_hit(SAMPLES["deepseek"] + "\n" + tail20(25)))
        self.assertIsNone(base.billing_hit(None))


def cli(*args, env=None):
    p = subprocess.run([sys.executable, "-B", str(CLI), *args], capture_output=True, text=True, env=env)
    return p.returncode, (json.loads(p.stdout) if p.stdout.strip() else None)


class LimitOrder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def txt(self, text):
        p = self.d / "a.txt"
        p.write_text(text, encoding="utf-8")
        return str(p)

    def test_billing_before_rate_limit(self):
        f = self.txt("API Error: 429 rate limit\n" + SAMPLES["openai"] + "\n")
        rc, j = cli("limit", "--agent", "codex", "--txt", f, "--rc", "1", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(j["billing"], "openai")
        self.assertFalse(j["hit"])
        self.assertIsNone(j["reset_secs"])

    def test_rate_limit_still_a_limit(self):
        f = self.txt("API Error: 429 Rate limit exceeded. Retry in 30 seconds\n")
        rc, j = cli("limit", "--agent", "gemini", "--txt", f, "--rc", "1", "--json")
        self.assertTrue(j["hit"])
        self.assertNotIn("billing", j)

    def test_claude_keeps_its_path(self):
        f = self.txt(SAMPLES["openrouter"] + "\n")
        rc, j = cli("limit", "--agent", "claude", "--txt", f, "--json")
        self.assertNotIn("billing", j)


class CaptureSample(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.loop = Path(self.tmp.name) / "loopster"
        self.loop.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_keeps_masked_last_20_lines_once(self):
        key = "sk-or-v1-" + "a1b2c3d4" * 6
        text = tail20(30) + f"\nAuthorization: Bearer {key}\nmail ops@example.org org-AbCdEfGh1234567890\n" \
                            "project #123456789012 failed\nError: something new\n"
        path = base.capture_sample(str(self.loop), "openrouter", text, secrets=(key,))
        self.assertEqual(Path(path), self.loop / ".state" / "agent-errors" / "openrouter.txt")
        kept = Path(path).read_text(encoding="utf-8")
        self.assertEqual(len(kept.rstrip("\n").split("\n")), 20)
        self.assertTrue(kept.endswith("Error: something new\n"))
        for leak in (key, "a1b2c3d4", "ops@example.org", "AbCdEfGh1234567890", "123456789012"):
            self.assertNotIn(leak, kept)
        self.assertEqual(os.stat(path).st_mode & 0o077, 0)
        # never overwritten
        self.assertIsNone(base.capture_sample(str(self.loop), "openrouter", "Error: another\n"))
        self.assertTrue(Path(path).read_text(encoding="utf-8").endswith("Error: something new\n"))
        # one per agent
        self.assertIsNotNone(base.capture_sample(str(self.loop), "deepseek", "Error: other agent\n"))

    def test_matched_or_empty_text_is_not_kept(self):
        self.assertIsNone(base.capture_sample(str(self.loop), "a", SAMPLES["dashscope"]))
        self.assertIsNone(base.capture_sample(str(self.loop), "b", "API Error: 429 rate limit reached\n"))
        self.assertIsNone(base.capture_sample(str(self.loop), "c", "  \n\n"))
        self.assertFalse((self.loop / ".state" / "agent-errors").exists())

    def test_agent_name_is_a_safe_file_name(self):
        path = base.capture_sample(str(self.loop), "../x/y", "Error: z\n")
        self.assertEqual(Path(path).parent, self.loop / ".state" / "agent-errors")

    def test_cli_sample(self):
        f = Path(self.tmp.name) / "a.txt"
        f.write_text("Error: unknown provider failure\n", encoding="utf-8")
        rc, j = cli("sample", "--agent", "gemini", "--txt", str(f), "--loop", str(self.loop), "--json")
        self.assertEqual(rc, 0)
        self.assertTrue(j["kept"].endswith("gemini.txt"))
        rc, j = cli("sample", "--agent", "gemini", "--txt", str(f), "--loop", str(self.loop), "--json")
        self.assertIsNone(j["kept"])
        rc, j = cli("sample", "--agent", "claude", "--txt", str(f), "--loop", str(self.loop), "--json")
        self.assertIsNone(j["kept"])
        f.write_text(SAMPLES["openai"] + "\n", encoding="utf-8")
        rc, j = cli("sample", "--agent", "codex", "--txt", str(f), "--loop", str(self.loop), "--json")
        self.assertIsNone(j["kept"])


if __name__ == "__main__":
    unittest.main()
