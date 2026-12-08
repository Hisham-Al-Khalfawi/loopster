"""4.10 S010: tools/check_docs.py coverage check (every setting, `loopster` command and permission is named in
README.md or docs/) and plain-language check (step ids and spec references are errors; long sentences and long
paragraphs are warnings)."""
import importlib.util
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def load():
    spec = importlib.util.spec_from_file_location("check_docs_t", os.path.join(ROOT, "tools", "check_docs.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


D = load()


class CoverageTest(unittest.TestCase):
    NAMES = {"setting": ["LOOPSTER_TZ", "LOOPSTER_LIVE_VIEW"], "command": ["web", "gate"],
             "permission": ["runner.pause", "queue.edit"]}

    def test_named_and_missing(self):
        text = ("Set `LOOPSTER_TZ=UTC`. Run `loopster web` to open it.\n"
                "The token needs runner.pause.\n```\nloopster gate list\n```\n")
        gaps = D.check_coverage(text, self.NAMES)
        # code blocks count: an example command names the command
        self.assertEqual(gaps, [("setting", "LOOPSTER_LIVE_VIEW"), ("permission", "queue.edit")])

    def test_command_needs_the_loopster_word(self):
        # the generated help lists "  gate list|show …" without "loopster": that alone does not cover the command
        gaps = D.check_coverage("  gate list|show <id>\nloopster web start\n", {"command": ["web", "gate"]})
        self.assertEqual(gaps, [("command", "gate")])

    def test_windows_form_counts(self):
        self.assertEqual(D.check_coverage("loopster.ps1 gate list", {"command": ["gate"]}), [])

    def test_prefix_is_not_a_match(self):
        gaps = D.check_coverage("LOOPSTER_TZ_X and runner.pauses", {"setting": ["LOOPSTER_TZ"],
                                                                   "permission": ["runner.pause"]})
        self.assertEqual(gaps, [("setting", "LOOPSTER_TZ"), ("permission", "runner.pause")])

    def test_product_names_reads_the_kit(self):
        names = D.product_names()
        self.assertIn("LOOPSTER_ADOPT", names["setting"])
        self.assertIn("adopt", names["command"])
        self.assertIn("admin.tokens", names["permission"])


class PlainLanguageTest(unittest.TestCase):
    def test_step_id_and_spec_reference_are_errors(self):
        errors, _w = D.check_plain("docs/x.md", "Step S012 does it,\nsee OWNER-UX § 6.7.\n")
        self.assertEqual(len(errors), 2)
        self.assertTrue(errors[0].startswith("docs/x.md:1: step id 'S012'"))
        self.assertTrue(errors[1].startswith("docs/x.md:2: spec reference"))

    def test_code_is_ignored(self):
        text = "Type `defer S012` to set it aside.\n\n```\nS012 § 3\n```\n"
        errors, warnings = D.check_plain("docs/x.md", text)
        self.assertEqual((errors, warnings), ([], []))

    def test_old_names_section_and_comments_are_ignored(self):
        text = "<!-- names: old-begin -->\nOld S001 text.\n<!-- names: old-end -->\n<!-- S002 -->\n"
        self.assertEqual(D.check_plain("docs/x.md", text), ([], []))

    def test_long_sentence_warns(self):
        long = "Word " + " ".join(["word"] * 30) + "."
        errors, warnings = D.check_plain("docs/x.md", "Short one. " + long + "\n")
        self.assertEqual(errors, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("31 words", warnings[0])

    def test_thirty_words_is_fine(self):
        self.assertEqual(D.check_plain("docs/x.md", " ".join(["word"] * 30) + ".\n"), ([], []))

    def test_long_paragraph_warns(self):
        para = "One. Two. Three. Four. Five. Six. Seven.\n"
        errors, warnings = D.check_plain("docs/x.md", para)
        self.assertEqual(errors, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("7 sentences", warnings[0])

    def test_list_items_are_separate_paragraphs(self):
        text = "- One. Two. Three. Four.\n- Five. Six. Seven.\n"
        self.assertEqual(D.check_plain("docs/x.md", text), ([], []))

    def test_tables_and_headings_are_skipped(self):
        text = "# Step one\n\n| a | " + " ".join(["w"] * 40) + " |\n"
        self.assertEqual(D.check_plain("docs/x.md", text), ([], []))
        errors, _w = D.check_plain("docs/x.md", "## Run S001\n\n| S002 | x |\n")
        self.assertEqual(len(errors), 2)

    def test_link_target_is_not_text(self):
        errors, _w = D.check_plain("docs/x.md", "Read [the guide](release/FEATURES.md#s001).\n")
        self.assertEqual(errors, [])


class StrictTest(unittest.TestCase):
    def test_strict_makes_gaps_problems(self):
        problems, warnings = [], []
        D.report_gaps(["g1"], problems, warnings, strict=True)
        self.assertEqual((problems, warnings), (["g1"], []))
        problems, warnings = [], []
        D.report_gaps(["g1"], problems, warnings, strict=False)
        self.assertEqual((problems, warnings), ([], ["g1"]))


if __name__ == "__main__":
    unittest.main()
