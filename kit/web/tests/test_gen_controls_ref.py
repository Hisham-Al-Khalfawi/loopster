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
        rec = C.CATALOGUE["LOOP_SANDBOX"]["help"]
        cells = row(G.generate(), "`LOOP_SANDBOX`")
        self.assertTrue(cells[1].startswith(G.cell(rec["what"])), cells[1])
        if rec["caution"]:
            self.assertIn(G.cell(rec["caution"]), cells[1])

    def test_preset_intent_is_its_record(self):
        gen = G.generate()
        for name in C.BUILTIN_PRESETS:
            rec = C.ACTION_HELP[name]
            cells = row(gen, name)
            self.assertTrue(cells[2].startswith(G.cell(rec["what"])), (name, cells[2]))
            if rec["caution"]:
                self.assertIn(G.cell(rec["caution"]), cells[2])

    def test_check_names_a_key_without_record(self):
        spec = {k: v for k, v in C.CATALOGUE["LOOP_SANDBOX"].items() if k != "help"}
        err = io.StringIO()
        with mock.patch.dict(C.CATALOGUE, {"LOOP_TEST_NO_RECORD": spec}), contextlib.redirect_stderr(err), \
                contextlib.redirect_stdout(io.StringIO()):
            rc = G.main(["--check"])
        self.assertNotEqual(rc, 0)
        self.assertIn("LOOP_TEST_NO_RECORD", err.getvalue())

    def test_check_names_a_preset_without_record(self):
        err = io.StringIO()
        with mock.patch.dict(C.BUILTIN_PRESETS, {"Test preset": {"SOFT_LIMIT": None}}), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = G.main(["--check"])
        self.assertNotEqual(rc, 0)
        self.assertIn("Test preset", err.getvalue())


if __name__ == "__main__":
    unittest.main()
