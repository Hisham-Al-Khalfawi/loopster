"""4.10 S022, S024 (FEATURES § 23.5, § 23.6, § 23.7, § 23.8): which AI did each step — the attempts.py helpers (PROVIDER_SHORT,
provider_slot, step_providers, multi_provider), the per-step `provider`/`providers` and per-project `multi_provider`,
`provider_badges`, `show_provider_badges`, `provider_names` fields of `status.py --json` and the web model, and the
LOOPSTER_PROVIDER_BADGES catalogue entry. Three fixtures: Claude-only, two providers, fallback."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(KIT, "engine"))
sys.path.insert(0, os.path.join(KIT, "web"))
sys.path.insert(0, KIT)
import attempts as ATT  # noqa: E402
import status as S  # noqa: E402
import controls  # noqa: E402
import model as M  # noqa: E402


def att(prog, step, rung, outcome, started, attempt=1, **extra):
    r = {"program": prog, "step": step, "outcome": outcome, "secs": 300, "tokens_total": 1000, "rung": rung,
         "base_rung": rung, "started": started, "ended": started + 300, "attempt": attempt, "est_secs": 600,
         "est_tokens": 1000000, "est_source": "tag"}
    r.update(extra)
    return r


def tasks(prog, ids_done, ids_open=()):
    lines = ["<!-- program: %s -->" % prog, "# Loop tasks — %s" % prog, "", "## T1 — Work", ""]
    lines += ["- [x] **%s** {rung:opus-high est:10m tok:1M} Step %s. Verify: ok." % (i, i) for i in ids_done]
    lines += ["- [ ] **%s** {rung:opus-high est:10m tok:1M} Step %s. Verify: ok." % (i, i) for i in ids_open]
    return "\n".join(lines) + "\n"


ARCH_CLAUDE = [att("pb-old", "S001", "opus-high", "done", 100),
               # a 4.7-style line: no agent, no provider
               {"program": "pb-old", "step": "S002", "outcome": "done", "rung": "sonnet-high", "secs": 200,
                "started": 500, "ended": 700}]

FIXTURES = {
    "claude": [
        att("pb-new", "S001", "opus-high", "done", 1000, agent="claude", provider="claude"),
        {"program": "pb-new", "step": "S002", "outcome": "done", "rung": "opus-high", "secs": 200, "started": 2000,
         "ended": 2200},
        {"program": "pb-new", "kind": "verify", "step": "S002", "rung": "codex:gpt-6.2-sol-high", "agent": "codex",
         "provider": "openai", "started": 2300, "ended": 2400},
    ],
    "two": [
        att("pb-new", "S001", "opus-high", "done", 1000),
        att("pb-new", "S002", "deepseek:deepseek-v4", "done", 2000, agent="deepseek", provider="deepseek",
            model="deepseek-v4", effort=None),
    ],
    "openrouter": [
        att("pb-new", "S001", "or:anthropic/claude-sonnet-4.5", "done", 1000, agent="or", provider="openrouter",
            model="anthropic/claude-sonnet-4.5", effort=None),
        att("pb-new", "S002", "opus-high", "done", 2000),
    ],
    "fallback": [
        att("pb-new", "S001", "opus-high", "limit", 1000, account="default"),
        att("pb-new", "S001", "codex:gpt-6.2-sol-high", "done", 2000, attempt=2, agent="codex", account="work"),
        att("pb-new", "S002", "opus-high", "done", 3000),
    ],
}


class Helpers(unittest.TestCase):
    def test_short_names_and_slots(self):
        want = {"claude": ("Claude", 0), "openrouter": ("OpenRouter", 1), "qwen": ("Qwen", 2), "google": ("Google", 4),
                "deepseek": ("DeepSeek", 5), "openai": ("OpenAI", 6), "local": ("Local", 7)}
        for pid, (short, slot) in want.items():
            self.assertEqual(ATT.PROVIDER_SHORT[pid], short)
            self.assertEqual(ATT.provider_short(pid), short)
            self.assertEqual(ATT.provider_slot(pid), slot)
        self.assertEqual(ATT.provider_short("mistral"), "mistral")

    def test_slot_of_other_ids_is_fnv1a(self):
        def fnv(s):
            h = 0x811C9DC5
            for b in s.encode("utf-8"):
                h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
            return h
        # fixed table, also used by the JS twin's test (S023)
        table = {"mistral": fnv("mistral") % 8, "custom": fnv("custom") % 8, "x": fnv("x") % 8}
        self.assertEqual(fnv(""), 0x811C9DC5)
        self.assertEqual(fnv("a"), 0xE40C292C)   # the published FNV-1a 32-bit vector
        for pid, slot in table.items():
            self.assertEqual(ATT.provider_slot(pid), slot)
            self.assertIn(ATT.provider_slot(pid), range(8))

    def test_step_providers_claude_only(self):
        sp = ATT.step_providers(FIXTURES["claude"])
        self.assertEqual(sp["S001"]["provider"], "claude")
        self.assertEqual(sp["S002"]["provider"], "claude")      # old line reads as its agent's provider
        self.assertEqual(len(sp["S002"]["providers"]), 1)       # the verify line is no attempt
        self.assertEqual(sp["S001"]["providers"][0], {"n": 1, "provider": "claude", "agent": "claude",
                                                      "model": "opus", "effort": "high", "account": "default",
                                                      "outcome": "done"})
        self.assertNotIn("S003", sp)

    def test_step_providers_fallback(self):
        sp = ATT.step_providers(FIXTURES["fallback"])
        self.assertEqual(sp["S001"]["provider"], "openai")
        self.assertEqual([p["provider"] for p in sp["S001"]["providers"]], ["claude", "openai"])
        self.assertEqual([p["n"] for p in sp["S001"]["providers"]], [1, 2])
        self.assertEqual(sp["S001"]["providers"][1]["agent"], "codex")
        self.assertEqual(sp["S001"]["providers"][1]["account"], "work")
        self.assertEqual(sp["S001"]["providers"][0]["outcome"], "limit")

    def test_step_providers_running(self):
        sp = ATT.step_providers(FIXTURES["claude"], running={"S003": {"rung": "codex:gpt-6.2-sol-high",
                                                                      "agent": "codex"}})
        self.assertEqual(sp["S003"]["provider"], "openai")
        self.assertEqual(sp["S003"]["providers"][-1]["outcome"], "running")

    def test_multi_provider(self):
        self.assertFalse(ATT.multi_provider([FIXTURES["claude"], ARCH_CLAUDE]))
        self.assertTrue(ATT.multi_provider([FIXTURES["two"]]))
        self.assertTrue(ATT.multi_provider([FIXTURES["fallback"], ARCH_CLAUDE]))
        self.assertTrue(ATT.multi_provider([FIXTURES["claude"], [att("x", "S1", "codex:gpt-6.2-sol-high", "done", 1,
                                                                        agent="codex")]]))
        self.assertFalse(ATT.multi_provider([]))

    def test_show_badges(self):
        self.assertFalse(ATT.show_provider_badges("auto", False))
        self.assertTrue(ATT.show_provider_badges("auto", True))
        self.assertTrue(ATT.show_provider_badges("always", False))
        self.assertFalse(ATT.show_provider_badges("never", True))
        self.assertFalse(ATT.show_provider_badges("bogus", False))   # an unknown value reads as auto

    def test_provider_names(self):
        self.assertEqual(ATT.provider_names(["openai", "claude", "mistral"]), {
            "claude": {"short": "Claude", "name": "Claude (Anthropic)", "slot": 0},
            "openai": {"short": "OpenAI", "name": "OpenAI", "slot": 6},
            "mistral": {"short": "mistral", "name": "mistral", "slot": ATT.provider_slot("mistral")}})


class OpenRouterMaker(unittest.TestCase):
    """4.11 S020: a step finished through OpenRouter carries the maker; the provider stays openrouter."""

    def test_step_providers_maker(self):
        recs = [att("pb", "S001", "opus-high", "limit", 1000),
                att("pb", "S001", "or:anthropic/claude-sonnet-4.5", "done", 2000, attempt=2, agent="or",
                    provider="openrouter", model="anthropic/claude-sonnet-4.5", effort=None)]
        sp = ATT.step_providers(recs)["S001"]
        self.assertEqual((sp["provider"], sp["maker"]), ("openrouter", "Anthropic"))
        self.assertNotIn("maker", sp["providers"][0])
        self.assertEqual(sp["providers"][1]["maker"], "Anthropic")
        self.assertNotIn("maker", ATT.step_providers(FIXTURES["claude"])["S001"])

    def test_names_keep_billing_id(self):
        self.assertEqual(ATT.provider_names(["openrouter"])["openrouter"]["name"], "OpenRouter")

    def test_rung_table_shows_maker(self):
        out = []
        S.render_done_by_rung(out, {"rungs": {"or:anthropic/claude-sonnet-4.5": {
            "provider": "openrouter", "maker": "Anthropic", "attempts": 1, "done": 1, "secs": 60, "tokens": 10,
            "pct_tokens": 100, "cost": None, "pct_cost": 0}}})
        self.assertIn("OpenRouter · Anthropic", "\n".join(out))


class Fixture(unittest.TestCase):
    def make(self, name, badges=None):
        self.tmp = tempfile.mkdtemp(prefix="loop-provbadge-")
        self.addCleanup(shutil.rmtree, self.tmp)
        lp = self.loop = os.path.join(self.tmp, "loopster")
        arch = os.path.join(lp, "archive", "20261101-1000-pb-old")
        os.makedirs(arch)
        os.makedirs(os.path.join(lp, ".state"))
        with open(os.path.join(arch, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write(tasks("pb-old", ["S001", "S002"]))
        with open(os.path.join(arch, "metrics.jsonl"), "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(r) + "\n" for r in ARCH_CLAUDE))
        with open(os.path.join(lp, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write(tasks("pb-new", ["S001", "S002"], ["S003"]))
        with open(os.path.join(lp, "metrics.jsonl"), "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(r) + "\n" for r in FIXTURES[name]))
        if badges:
            with open(os.path.join(lp, "models.conf"), "w", encoding="utf-8") as f:
                f.write('LOOPSTER_PROVIDER_BADGES="%s"\n' % badges)
        env = os.environ.get("LOOPSTER_WEB_STATE")
        os.environ["LOOPSTER_WEB_STATE"] = os.path.join(self.tmp, "state")
        self.addCleanup(lambda: os.environ.pop("LOOPSTER_WEB_STATE", None) if env is None
                        else os.environ.__setitem__("LOOPSTER_WEB_STATE", env))
        return S.collect(lp, now=9000, runner_active=False, facts={})

    def steps_of(self, d):
        return {s["id"]: s for s in d["done_steps"]}

    def tree_steps(self):
        tree = M.build_tree(self.loop, runner_active=False)
        act = [p for p in tree["programs"] if p["state"] == "active"][0]
        return {r["id"]: r for ph in act["phases"] for r in ph["steps"]}

    def test_claude_only(self):
        d = self.make("claude")
        self.assertIs(d["multi_provider"], False)
        self.assertEqual(d["provider_badges"], "auto")
        self.assertIs(d["show_provider_badges"], False)
        self.assertEqual(sorted(d["provider_names"]), ["claude"])
        st = self.steps_of(d)
        self.assertEqual(st["S001"]["provider"], "claude")
        self.assertEqual(d["remaining_list"][0]["provider"], None)
        self.assertEqual(d["remaining_list"][0]["providers"], [])
        rows = self.tree_steps()
        self.assertEqual(rows["S002"]["provider"], "claude")
        self.assertEqual(rows["S003"]["providers"], [])
        json.dumps(d, default=str)

    def test_claude_only_always(self):
        d = self.make("claude", badges="always")
        self.assertEqual(d["provider_badges"], "always")
        self.assertIs(d["show_provider_badges"], True)

    def test_two_providers(self):
        d = self.make("two")
        self.assertIs(d["multi_provider"], True)
        self.assertIs(d["show_provider_badges"], True)
        st = self.steps_of(d)
        self.assertEqual((st["S001"]["provider"], st["S002"]["provider"]), ("claude", "deepseek"))
        self.assertEqual(d["provider_names"]["deepseek"], {"short": "DeepSeek", "name": "DeepSeek", "slot": 5})
        self.assertEqual(self.tree_steps()["S002"]["provider"], "deepseek")

    def test_two_providers_never(self):
        d = self.make("two", badges="never")
        self.assertIs(d["multi_provider"], True)
        self.assertIs(d["show_provider_badges"], False)

    def test_openrouter_maker_on_tree_rows(self):
        # 4.11 S026: the web tree's step rows carry the maker too, so the badge reads "OpenRouter · Anthropic"
        self.make("openrouter")
        rows = self.tree_steps()
        self.assertEqual((rows["S001"]["provider"], rows["S001"]["maker"]), ("openrouter", "Anthropic"))
        self.assertNotIn("maker", rows["S002"])     # a row without a maker gains no key

    def test_fallback(self):
        d = self.make("fallback")
        self.assertIs(d["multi_provider"], True)
        st = self.steps_of(d)
        self.assertEqual(st["S001"]["provider"], "openai")
        self.assertEqual([p["agent"] for p in st["S001"]["providers"]], ["claude", "codex"])
        row = self.tree_steps()["S001"]
        self.assertEqual(row["provider"], "openai")
        self.assertEqual(len(row["providers"]), 2)
        self.assertEqual(sorted(d["provider_names"]), ["claude", "openai"])


PROV_KEYS = ("show_provider_badges", "multi_provider", "provider_badges", "provider_names")


def strip_prov(d):
    """D as a 4.9 status.py gave it: no § 23 fields (top level; `provider`/`providers` of every step entry, the
    aggregate rows keep their own `provider`), so the CLI views must print the 4.9 lines."""
    if isinstance(d, dict):
        step = "id" in d or "step" in d
        return {k: strip_prov(v) for k, v in d.items()
                if k not in PROV_KEYS and not (step and k in ("provider", "providers"))}
    if isinstance(d, list):
        return [strip_prov(v) for v in d]
    return d


class Cli(Fixture):
    """4.10 S024 (FEATURES § 23.5, § 23.3): `[<provider>]` after the step id in status.py --steps, the table,
    --step and dashboard.py; Claude-only output equal to the 4.9 output."""

    def setUp(self):
        import termcolor
        import dashboard
        self.TC, self.D = termcolor, dashboard
        old = (dashboard.STEP_PAINT, dashboard.USE_COLOR)
        self.addCleanup(lambda: (setattr(dashboard, "STEP_PAINT", old[0]), setattr(dashboard, "USE_COLOR", old[1])))

    def views(self, d, paint=None):
        D = self.D
        D.STEP_PAINT, D.USE_COLOR = paint, paint is not None
        st = json.loads(json.dumps(d, default=str))
        items = [dict(x) for x in st.get("remaining_list") or []]
        return [S.render(d, False, paint), S.render_steps(d, False, paint),
                "\n".join(D.finished_lines(st, 9000, lambda s: "", room=120)),
                "\n".join(D.pending_lines(items, 140, None, lambda s: s, badges=st.get("show_provider_badges")))]

    def test_badge_text(self):
        bt = self.TC.badge_text
        self.assertEqual(bt({"provider": "openai", "providers": [{"provider": "claude"}, {"provider": "openai"}]},
                            True), " [openai +1]")
        self.assertEqual(bt({"provider": "deepseek", "providers": [{"provider": "deepseek"}]}, True), " [deepseek]")
        self.assertEqual(bt({"provider": "deepseek"}, False), "")
        self.assertEqual(bt({"provider": None, "providers": []}, True), "")

    def test_claude_only_equals_4_9(self):
        d = self.make("claude")
        for paint in (None, self.TC.Painter(256), self.TC.Painter(16)):
            self.assertEqual(self.views(d, paint), self.views(strip_prov(d), paint))
        w = S.step_work(self.loop, None, "S001")
        self.assertEqual(S.render_step_work(w), S.render_step_work(strip_prov(w)))
        self.assertNotIn("[claude]", "\n".join(self.views(d)))

    def test_claude_only_always(self):
        d = self.make("claude", badges="always")
        table, steps, fin, _ = self.views(d)
        self.assertIn("  - S001 [claude] — Step S001", steps)
        self.assertIn("| S001 [claude] |", table)
        self.assertIn("S001 [claude] · Step S001", fin)

    def test_two_providers_plain(self):
        d = self.make("two")
        table, steps, fin, pend = self.views(d)
        self.assertIn("  - S002 [deepseek] — Step S002", steps)
        self.assertIn("  - S003 — Step S003", steps)      # no attempt: no badge
        self.assertIn("| S002 [deepseek] |", table)
        self.assertIn("S002 [deepseek] · Step S002", fin)
        self.assertNotIn("[", pend.replace("[todo]", ""))
        w = S.step_work(self.loop, None, "S002")
        self.assertTrue(S.render_step_work(w).startswith("S002 [deepseek] · pb-new — Step S002\n"))
        self.assertEqual(w["provider"], "deepseek")

    def test_two_providers_never(self):
        d = self.make("two", badges="never")
        self.assertEqual(self.views(d), self.views(strip_prov(d)))

    def test_fallback_colour(self):
        d = self.make("fallback")
        p = self.TC.Painter(256)
        table, steps, fin, _ = self.views(d, p)
        green = p.sgr("done")
        want = " [\x1b[38;5;175mopenai\x1b[0m\x1b[%sm +1]" % green   # slot 6, dark code; state colour resumes
        self.assertIn("S001" + want + " — Step S001", steps)
        self.assertIn("S001" + want + " · Step S001", fin)
        self.assertIn("| S001" + want + " |", table)
        light = self.TC.Painter(256, "light")
        self.assertIn("\x1b[38;5;132mopenai", self.views(d, light)[1])
        self.assertIn("\x1b[35mopenai", self.views(d, self.TC.Painter(16))[1])
        self.assertIn("S001 [openai +1] — Step S001", self.views(d)[1])   # plain: same characters
        w = S.step_work(self.loop, None, "S001")
        self.assertEqual(S.render_step_work(w, p).split("\n")[0],
                         "S001 [\x1b[38;5;175mopenai\x1b[0m +1] · pb-new — Step S001")

    def test_pending_retry_badge_keeps_columns(self):
        x = {"id": "S003", "rung": "opus-high", "est_secs": 600, "est_tokens": 1000, "name": "Step S003",
             "section": "", "provider": "openai", "providers": [{"provider": "openai"}]}
        plain = dict(x, provider=None, providers=[])
        on = self.D.pending_lines([x], 140, None, lambda s: s, badges=True)[-1]
        off = self.D.pending_lines([plain], 140, None, lambda s: s, badges=True)[-1]
        self.assertIn("[openai] Step S003", on)
        self.assertEqual(on.index("[openai]"), off.index("Step S003"))
        self.assertEqual(self.D.pending_lines([x], 140, None, lambda s: s), self.D.pending_lines([plain], 140, None,
                                                                                                  lambda s: s))


class Wire(unittest.TestCase):
    def test_tree_and_snapshot_carry_the_fields(self):
        import server
        self.assertTrue({"provider", "providers"} <= set(server.STEP_FIELDS))
        self.assertNotIn("provider", server.RW_STEP_FIELDS)
        self.assertIn("maker", server.STEP_FIELDS)        # 4.11 S026: the compact tree rows carry the maker
        self.assertNotIn("maker", server.RW_STEP_FIELDS)
        self.assertTrue({"multi_provider", "provider_badges", "show_provider_badges", "provider_names"}
                        <= set(server.SNAPSHOT_KEYS))


class Setting(unittest.TestCase):
    def test_catalogue_entry(self):
        spec = controls.CATALOGUE["LOOPSTER_PROVIDER_BADGES"]
        self.assertEqual((spec["group"], spec["type"], spec["default"], spec["since"], spec["applies"]),
                         ("Runner", "enum", "auto", "4.10", "next"))
        self.assertEqual(tuple(spec["choices"]), ("auto", "always", "never"))
        self.assertEqual(spec.get("label"), "Provider badges")
        self.assertTrue(spec["help"]["what"] and spec["help"]["caution"])

    def test_validation(self):
        self.assertEqual(controls.validate_value("LOOPSTER_PROVIDER_BADGES", "always"), "always")
        with self.assertRaises(controls.ControlError):
            controls.validate_value("LOOPSTER_PROVIDER_BADGES", "sometimes")


if __name__ == "__main__":
    unittest.main()
