"""OWNER-UX § 6b (4.6 S001): every controls catalogue entry, runner action, request, preset and machine policy key
has a help record; `controls.py explain` and `show --hints` print them."""
import os
import subprocess
import sys
import tempfile
import unittest

KIT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, KIT)
import controls as C  # noqa: E402

FIELDS = ("what", "when", "effect", "default", "range", "example", "caution")


def words(text):
    return " ".join(text.lower().replace("_", " ").replace("`", "").strip(" .").split())


class CatalogueHelp(unittest.TestCase):
    def test_every_key_has_a_full_record(self):
        for key, spec in C.CATALOGUE.items():
            rec = spec.get("help")
            self.assertIsInstance(rec, dict, key)
            for f in FIELDS:
                self.assertIn(f, rec, f"{key}: {f}")
                self.assertIsInstance(rec[f], str, f"{key}: {f}")
            for f in ("what", "when", "effect", "example"):
                self.assertTrue(rec[f].strip(), f"{key}: empty {f}")

    def test_what_does_not_repeat_the_label(self):
        for key, spec in C.CATALOGUE.items():
            what = words(spec["help"]["what"])
            self.assertNotIn(what, (words(key), words(spec.get("label", key))), key)
            self.assertFalse(what.startswith(words(key)), key)
            self.assertGreaterEqual(len(what.split()), 5, key)

    def test_default_matches_the_catalogue(self):
        for key, spec in C.CATALOGUE.items():
            self.assertEqual(spec["help"]["default"], spec["default"], key)

    def test_range_names_the_choices(self):
        for key, spec in C.CATALOGUE.items():
            if spec["type"] == "enum":
                for c in spec["choices"]:
                    self.assertIn(c, spec["help"]["range"], key)
            if spec["type"] in ("int", "duration") and spec.get("hi") is not None:
                self.assertTrue(spec["help"]["range"], key)

    def test_no_stray_records(self):
        self.assertEqual(set(C.HELP) - set(C.CATALOGUE), set())


class ActionHelp(unittest.TestCase):
    def test_every_action_request_preset_and_policy_key(self):
        names = list(C.RUNNER_ACTIONS) + list(C.REQUEST_ACTIONS) + list(C.BUILTIN_PRESETS)
        names += [k for k in C.POLICY_KEYS if k != "plan_guard"]
        names += ["plan_guard." + g for g in C.POLICY_GUARD_KEYS]
        for n in names:
            name, kind, rec = C.help_record(n)
            self.assertEqual(name, n)
            for f in ("what", "when", "effect", "example"):
                self.assertTrue(rec[f].strip(), f"{n}: empty {f}")
            self.assertNotEqual(words(rec["what"]), words(n), n)

    def test_policy_defaults(self):
        self.assertEqual(C.help_record("warn_usage_pct")[2]["default"], str(C.WARN_USAGE_DEFAULT))
        self.assertEqual(C.help_record("remote_control")[2]["default"], "off")

    def test_lookup_ignores_case_and_refuses_unknown(self):
        self.assertEqual(C.help_record("loop_sandbox")[0], "LOOP_SANDBOX")
        self.assertEqual(C.help_record("night only")[0], "Night only")
        with self.assertRaises(C.ControlError):
            C.help_record("NO_SUCH_KEY")


class Cli(unittest.TestCase):
    def run_cli(self, *args, cwd=None):
        return subprocess.run([sys.executable, "-B", os.path.join(KIT, "controls.py")] + list(args),
                              capture_output=True, text=True, cwd=cwd, timeout=60)

    def test_explain_prints_every_field(self):
        r = self.run_cli("explain", "LOOP_SANDBOX")
        self.assertEqual(r.returncode, 0, r.stderr)
        for f in FIELDS:
            self.assertRegex(r.stdout, rf"(?m)^  {f}:\s+\S")
        self.assertIn("container", r.stdout)

    def test_explain_unknown(self):
        r = self.run_cli("explain", "NO_SUCH_KEY")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no help", r.stderr)

    def test_show_hints(self):
        with tempfile.TemporaryDirectory() as tmp:
            ld = os.path.join(tmp, "loop")
            os.makedirs(ld)
            plain = self.run_cli("--loop-dir", ld, "show", cwd=tmp)
            hints = self.run_cli("--loop-dir", ld, "show", "--hints", cwd=tmp)
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertEqual(hints.returncode, 0, hints.stderr)
        self.assertNotIn(C.CATALOGUE["LOOP_SANDBOX"]["help"]["what"], plain.stdout)
        self.assertIn(C.CATALOGUE["LOOP_SANDBOX"]["help"]["what"], hints.stdout)
        self.assertEqual(len(hints.stdout.splitlines()), 2 * len(plain.stdout.splitlines()))


class PageRecords(unittest.TestCase):
    """4.6 S002: the page's ⓘ tips get the action records from /api/config `action_help` (loop_web.action_help)."""
    def test_action_help_served_with_every_field(self):
        sys.path.insert(0, os.path.join(KIT, "web"))
        import loop_web
        got = loop_web.action_help()
        self.assertEqual(set(got), set(C.ACTION_HELP))
        for name, rec in got.items():
            self.assertEqual(set(rec), {"kind"} | set(FIELDS), name)
            self.assertTrue(rec["what"] and rec["effect"], name)
            self.assertTrue(all(isinstance(v, str) for v in rec.values()), name)

    def test_tips_js_served_and_loaded_first(self):
        sys.path.insert(0, os.path.join(KIT, "web"))
        import loop_web
        self.assertEqual(loop_web.STATIC["/tips.js"][0], "tips.js")
        for page in ("index.html", "overview.html", "sessions.html"):
            with open(os.path.join(KIT, "web", page), encoding="utf-8") as f:
                html = f.read()
            self.assertLess(html.index('src="/tips.js"'), html.index('src="/view.js"'), page)


if __name__ == "__main__":
    unittest.main()
