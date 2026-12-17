"""OWNER-UX § 6b (4.6 S005a): tools/gen_controls_ref.py prints the help records of kit/controls.py, so the
dashboard tips, `controls.py explain` and docs/controls.md never disagree."""
import contextlib
import importlib.util
import io
import os
import sys
import unittest
from unittest import mock

KIT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ROOT = os.path.dirname(KIT)
sys.path.insert(0, KIT)
import controls as C  # noqa: E402


def load_gen():
    saved = dict(os.environ)
    try:
        spec = importlib.util.spec_from_file_location("gen_controls_ref_t",
                                                      os.path.join(ROOT, "tools", "gen_controls_ref.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        os.environ.clear()
        os.environ.update(saved)
    return mod


G = load_gen()


def row(gen, first_cell):
    for line in gen.splitlines():
        if line.startswith("| %s |" % first_cell):
            return [c.strip() for c in line.strip("|").split(" | ")]
    raise AssertionError("no row for %s" % first_cell)


class FromHelpRecords(unittest.TestCase):
    def test_no_own_tables(self):
        self.assertFalse(hasattr(G, "MEANING"))
        self.assertFalse(hasattr(G, "PRESET_INTENT"))

    def test_setting_meaning_is_its_record(self):
        rec = C.CATALOGUE["LOOPSTER_SANDBOX"]["help"]
        cells = row(G.generate(), "`LOOPSTER_SANDBOX`")
        self.assertTrue(cells[1].startswith(G.cell(rec["what"])), cells[1])
        if rec["caution"]:
            self.assertIn(G.cell(rec["caution"]), cells[1])

    def test_web_column_names_the_form(self):
        # The web page has forms for the vendor keys (Tiers and vendors tab) and the Warnings group
        # (kit/web/drawer.js VENDOR_KEYS and LAYOUT); the reference must not call them read only.
        gen = G.generate()
        for key in ("LOOPSTER_VENDOR_POLICY", "LOOPSTER_RUNG_TRIAL_VENDORS", "LOOPSTER_LIMIT_FALLBACK",
                    "LOOPSTER_LIMIT_FALLBACK_MAX_RUNG"):
            line = next(l for l in gen.splitlines() if l.startswith("| `%s`" % key))
            self.assertTrue(line.endswith("| Vendors settings |"), line)
        for key in ("LOOPSTER_WARN_TIME_PCT", "LOOPSTER_WARN_TOKENS_PCT"):
            line = next(l for l in gen.splitlines() if l.startswith("| `%s`" % key))
            self.assertTrue(line.endswith("| Warnings settings |"), line)

    def test_label_beside_key(self):
        gen = G.generate()
        labelled = [k for k, s in C.CATALOGUE.items() if s.get("label") and s["label"] != k]
        self.assertTrue(labelled)
        for key in labelled:
            line = next(l for l in gen.splitlines() if l.startswith("| `%s`" % key))
            self.assertTrue(line.startswith("| `%s` (%s) |" % (key, C.CATALOGUE[key]["label"])), line)
        plain = next(k for k, s in C.CATALOGUE.items() if not s.get("label"))
        self.assertIn("| `%s` |" % plain, gen)

    def test_preset_intent_is_its_record(self):
        gen = G.generate()
        for name in C.BUILTIN_PRESETS:
            rec = C.ACTION_HELP[name]
            cells = row(gen, name)
            self.assertTrue(cells[2].startswith(G.cell(rec["what"])), (name, cells[2]))
            if rec["caution"]:
                self.assertIn(G.cell(rec["caution"]), cells[2])

    def test_machine_load_levels_in_policy_table(self):
        # 4.11 S027: the five machine-load warning levels are policy keys; the generated Machine policy table
        # lists each with its range and default from controls.HEALTH_LEVELS and its help record.
        gen = G.generate()
        for key, (label, default, lo, hi) in C.HEALTH_LEVELS.items():
            cells = row(gen, "`%s` (%s)" % (key, label))
            self.assertIn("%s–%s" % (lo, hi), cells[2], key)
            self.assertEqual(cells[3], "`%s`" % default, key)
            self.assertTrue(cells[4].startswith(G.cell(C.ACTION_HELP[key]["what"])), (key, cells[4]))

    def test_capacity_keys_in_policy_table(self):
        gen = G.generate()     # 4.13: memory kept free and the load that stops new starts
        for key, (label, _default, lo, hi) in C.CAPACITY_LEVELS.items():
            cells = row(gen, "`%s` (%s)" % (key, label))
            self.assertIn("%s–%s" % (lo, hi), cells[2], key)
            self.assertTrue(cells[4].startswith(G.cell(C.ACTION_HELP[key]["what"])), (key, cells[4]))

    def test_check_names_a_key_without_record(self):
        spec = {k: v for k, v in C.CATALOGUE["LOOPSTER_SANDBOX"].items() if k != "help"}
        err = io.StringIO()
        with mock.patch.dict(C.CATALOGUE, {"LOOPSTER_TEST_NO_RECORD": spec}), contextlib.redirect_stderr(err), \
                contextlib.redirect_stdout(io.StringIO()):
            rc = G.main(["--check"])
        self.assertNotEqual(rc, 0)
        self.assertIn("LOOPSTER_TEST_NO_RECORD", err.getvalue())

    def test_check_names_a_preset_without_record(self):
        err = io.StringIO()
        with mock.patch.dict(C.BUILTIN_PRESETS, {"Test preset": {"SOFT_LIMIT": None}}), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = G.main(["--check"])
        self.assertNotEqual(rc, 0)
        self.assertIn("Test preset", err.getvalue())


if __name__ == "__main__":
    unittest.main()
