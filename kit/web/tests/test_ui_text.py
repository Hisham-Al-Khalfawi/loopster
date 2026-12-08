"""Plain-language rule (4.10): tools/check_ui_text.py checks only new or changed screen text against its baseline."""
import importlib.util
import os
import subprocess
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
TOOL = os.path.join(ROOT, "tools", "check_ui_text.py")
spec = importlib.util.spec_from_file_location("check_ui_text_t", TOOL)
U = importlib.util.module_from_spec(spec)
spec.loader.exec_module(U)


def cat(**keys):
    return {k: dict(v) for k, v in keys.items()}


HELP = dict(what="How long a step may run before it is stopped.", when="Raise it for slow steps.",
            effect="From the next step on.", caution="")


class UiTextTest(unittest.TestCase):
    def entries(self, catalogue, actions=None, tips="", explain=""):
        return (U.collect_python(catalogue, actions or {}) + U.collect_tips(tips) + U.collect_explain(explain))

    def baseline(self, entries):
        return U.make_baseline(entries)

    def test_old_entry_passes(self):
        e = self.entries(cat(SOFT_LIMIT={"help": dict(HELP, what="See § 7.2 for SOFT_LIMIT.")}))
        self.assertEqual(U.check(e, self.baseline(e)), [])

    def test_changed_entry_with_section_sign_fails(self):
        old = self.entries(cat(SOFT_LIMIT={"label": "Step time limit", "help": HELP}))
        new = self.entries(cat(SOFT_LIMIT={"label": "Step time limit",
                                           "help": dict(HELP, effect="As CONTROLS § 7.2 says.")}))
        f = U.check(new, self.baseline(old))
        self.assertEqual([x["id"] for x in f], ["catalogue:SOFT_LIMIT.effect"])
        self.assertEqual(f[0]["status"], "changed")
        self.assertIn("spec reference", f[0]["errors"][0])

    def test_new_key_needs_label(self):
        base = self.baseline(self.entries(cat(SOFT_LIMIT={"help": HELP})))
        without = self.entries(cat(SOFT_LIMIT={"help": HELP}, LOOPSTER_NEW={"help": HELP}))
        f = U.check(without, base)
        self.assertTrue(any(x["id"] == "catalogue:LOOPSTER_NEW" and "label" in x["errors"][0] for x in f))
        with_label = self.entries(cat(SOFT_LIMIT={"help": HELP},
                                      LOOPSTER_NEW={"label": "Night pause", "help": HELP}))
        self.assertEqual([x for x in U.check(with_label, base) if x["errors"]], [])
        bad = self.entries(cat(LOOPSTER_NEW={"label": "LOOPSTER_NEW", "help": HELP}))
        self.assertTrue(any("2-4" in m for x in U.check(bad, U.make_baseline([])) for m in x["errors"]))

    def test_long_sentence_warns(self):
        long_ = " ".join(["word"] * 30) + "."
        e = self.entries(cat(SOFT_LIMIT={"label": "Step time limit", "help": dict(HELP, when=long_)}))
        f = U.check(e, U.make_baseline([]))
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0]["errors"], [])
        self.assertIn("30 words", f[0]["warnings"][0])

    def test_step_id_path_and_repeat(self):
        e = self.entries(cat(LOOPSTER_LIVE_VIEW={"label": "Live screen", "help": dict(
            HELP, what="Live view.", when="Added in S028.", effect="Read by kit/web/server.py at once.")}))
        f = {x["id"]: x["errors"] for x in U.check(e, U.make_baseline([]))}
        self.assertIn("repeats", f["catalogue:LOOPSTER_LIVE_VIEW.what"][0])
        self.assertIn("step id", f["catalogue:LOOPSTER_LIVE_VIEW.when"][0])
        self.assertIn("repository path", f["catalogue:LOOPSTER_LIVE_VIEW.effect"][0])

    def test_js_tables_are_read(self):
        tips = ('  var PAGE = {\n    "tz": r("Chooses the time zone.", "At once, " + "in this browser."),\n'
                '    "lock": r("Unlocks the page, see § 6b.", "At once.",\n      "When you want to.")\n  };\n')
        explain = ('  var CHART_TEXT = {\n    "pg": {\n      caption: "How far each step got.",\n'
                   '      howToRead: [\n        "Across: time.",\n        "Up: steps (S012)."\n      ],\n'
                   '      rightNow: function (v) { return "x" + "}"; }\n    }\n  };\n')
        e = self.entries({}, tips=tips, explain=explain)
        got = {x["id"]: x["text"] for x in e}
        self.assertEqual(got["tips:tz.effect"], "At once, in this browser.")
        self.assertEqual(got["tips:lock.when"], "When you want to.")
        self.assertEqual(got["explain:pg.caption"], "How far each step got.")
        self.assertEqual(got["explain:pg.howToRead.1"], "Up: steps (S012).")
        bad = {x["id"] for x in U.check(e, U.make_baseline([])) if x["errors"]}
        self.assertEqual(bad, {"tips:lock.what", "explain:pg.howToRead.1"})

    def test_tree_matches_baseline(self):
        r = subprocess.run([sys.executable, "-B", TOOL], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("0 with errors", r.stdout)


if __name__ == "__main__":
    unittest.main()
