"""The alias table (RENAME.md § 5): its bash and PowerShell twins match it; the notice prints once per day; an old
LOOP_* setting is still read everywhere (old key only, new key only, both: new wins, unset)."""
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "engine"))
import aliases  # noqa: E402


def sh_table(name):
    text = (KIT / "aliases.sh").read_text()
    m = re.search(rf'^LOOPSTER_ALIAS_{name}="([^"]*)"$', text, re.M)
    return dict(p.split("=", 1) for p in m.group(1).split())


def ps_table(name):
    text = (KIT / "win" / "aliases.ps1").read_text()
    m = re.search(rf"^\$LoopsterAlias{name} = \[ordered\]@\{{(.*)\}}$", text, re.M)
    return dict(re.findall(r"'([^']*)' = '([^']*)'", m.group(1)))


class Twins(unittest.TestCase):
    def test_twins_match_the_python_table(self):
        for name, table in (("COMMANDS", aliases.COMMANDS), ("PATHS", aliases.PATHS), ("SETTINGS", aliases.SETTINGS),
                            ("MARKERS", aliases.MARKERS)):
            self.assertEqual(sh_table(name), table, "kit/aliases.sh " + name)
            self.assertEqual(ps_table(name.capitalize()), table, "kit/win/aliases.ps1 " + name)

    def test_web_twin_matches_storage(self):
        text = (KIT / "web" / "aliases.js").read_text()
        block = re.search(r"var STORAGE = \{(.*?)\};", text, re.S).group(1)
        self.assertEqual(dict(re.findall(r'"([^"]+)": "([^"]+)"', block)), aliases.STORAGE)


class Notice(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="aliases-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        aliases._printed.clear()

    def say(self, today, home=None):
        out = io.StringIO()
        printed = aliases.notice("loop-kit", "loopster", home=home or self.home, stream=out, today=today)
        return printed, out.getvalue()

    def test_once_per_day(self):
        printed, text = self.say("2026-12-08")
        self.assertTrue(printed)
        self.assertEqual(text.strip(), 'Loopster: "loop-kit" is now "loopster"; the old name works until Loopster 5.0.')
        self.assertEqual(json.loads((self.home / "alias-notices.json").read_text()), {"loop-kit": "2026-12-08"})
        aliases._printed.clear()                      # a new process, same day: silent
        self.assertEqual(self.say("2026-12-08"), (False, ""))
        aliases._printed.clear()                      # the next day: once more
        self.assertTrue(self.say("2026-12-09")[0])

    def test_unwritable_home_prints_once_per_process(self):
        missing = self.home / "nope"
        self.assertTrue(self.say("2026-12-08", home=missing)[0])
        self.assertFalse(self.say("2026-12-08", home=missing)[0])
        self.assertFalse(missing.exists())

    def test_kit_home_prefers_new_names(self):
        env = {k: os.environ.get(k) for k in ("LOOPSTER_HOME", "LOOP_KIT_HOME", "CLAUDE_CONFIG_DIR")}
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in env.items()])
        for k in env:
            os.environ.pop(k, None)
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.home)
        self.assertEqual(aliases.kit_home(), self.home / "loopster")          # nothing installed yet
        (self.home / "loop-kit").mkdir()
        self.assertEqual(aliases.kit_home(), self.home / "loop-kit")          # not moved by setup yet
        (self.home / "loopster").mkdir()
        self.assertEqual(aliases.kit_home(), self.home / "loopster")
        os.environ["LOOP_KIT_HOME"] = str(self.home / "old")
        self.assertEqual(aliases.kit_home(), self.home / "old")
        os.environ["LOOPSTER_HOME"] = str(self.home / "new")
        self.assertEqual(aliases.kit_home(), self.home / "new")


if __name__ == "__main__":
    unittest.main()


class SettingRule(unittest.TestCase):
    def test_rule_and_exceptions(self):
        self.assertEqual(aliases.setting_new("LOOP_TZ"), "LOOPSTER_TZ")
        self.assertEqual(aliases.setting_new("LOOP_KIT_HOME"), "LOOPSTER_HOME")
        self.assertIsNone(aliases.setting_new("LOOPSTER_TZ"))
        self.assertIsNone(aliases.setting_new("SOFT_LIMIT"))       # the unprefixed keys keep their names
        self.assertIsNone(aliases.setting_new("LOOP_"))
        self.assertEqual(aliases.setting_old("LOOPSTER_TZ"), "LOOP_TZ")
        self.assertEqual(aliases.setting_old("LOOPSTER_HOME"), "LOOP_KIT_HOME")
        self.assertIsNone(aliases.setting_old("SOFT_LIMIT"))


class FourCases(unittest.TestCase):
    """Old key only, new key only, both (new wins, no notice for the old one), unset."""
    CASES = (({"LOOP_TZ": "+1"}, "+1", "LOOP_TZ"), ({"LOOPSTER_TZ": "+2"}, "+2", None),
             ({"LOOP_TZ": "+1", "LOOPSTER_TZ": "+2"}, "+2", None), ({}, None, None))

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="aliases-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        aliases._printed.clear()

    def test_env_compat(self):
        for given, want, old in self.CASES:
            env, err = dict(given, OTHER="x"), io.StringIO()
            came = aliases.env_compat(env, home=self.home, stream=err)
            aliases._printed.clear()
            (self.home / "alias-notices.json").unlink(missing_ok=True)
            self.assertEqual(env.get("LOOPSTER_TZ"), want, given)
            self.assertEqual(came, {"LOOPSTER_TZ": old} if old else {}, given)
            self.assertEqual('"LOOP_TZ" is now "LOOPSTER_TZ"' in err.getvalue(), bool(old), given)
            self.assertEqual(env["OTHER"], "x")

    def test_map_keys(self):
        for given, want, old in self.CASES:
            warned = []
            out, came = aliases.map_keys(dict(given, SOFT_LIMIT="9m"), warn=lambda o, n: warned.append(o))
            self.assertEqual(out.get("LOOPSTER_TZ"), want, given)
            self.assertNotIn("LOOP_TZ", out)
            self.assertEqual(out["SOFT_LIMIT"], "9m")
            self.assertEqual(came, {"LOOPSTER_TZ": old} if old else {}, given)
            self.assertEqual(warned, [old] if old else [], given)

    def test_config_env(self):
        sys.path.insert(0, str(KIT))
        import config as loop_config
        for given, want, old in self.CASES:
            values, warnings = loop_config.parse("".join(f"{k}={v}\n" for k, v in given.items()))
            self.assertEqual(warnings, [], given)
            self.assertEqual(values.get("LOOPSTER_TZ"), want, given)
            self.assertNotIn("LOOP_TZ", values)
            self.assertEqual(values.old, {"LOOPSTER_TZ": old} if old else {}, given)


class ControlsOldKeys(unittest.TestCase):
    """controls.py: env, models.conf and an old overlay; `show` marks an old key; get/set/unset take one."""
    def setUp(self):
        sys.path.insert(0, str(KIT))
        import controls
        self.C = controls
        self.tmp = Path(tempfile.mkdtemp(prefix="aliases-ctl-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.loop = self.tmp / "loop"
        (self.loop / ".state").mkdir(parents=True)
        p = mock.patch.dict(os.environ, {"LOOPSTER_CONFIG": "", "LOOPSTER_HOME": str(self.tmp / "kh")})
        p.start()
        self.addCleanup(p.stop)

    def eff(self, env=None, conf=None):
        (self.loop / "models.conf").unlink(missing_ok=True)
        if conf is not None:
            (self.loop / "models.conf").write_text(conf, encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()):
            e = self.C.effective(self.loop, environ=dict(env or {}))
        return e["LOOPSTER_GATE_TIMEOUT"], dict(self.C.OLD_FROM)

    def test_env_layer(self):
        self.assertEqual(self.eff({"LOOP_GATE_TIMEOUT": "50m"}), (("50m", "env"), {"LOOPSTER_GATE_TIMEOUT": "LOOP_GATE_TIMEOUT"}))
        self.assertEqual(self.eff({"LOOPSTER_GATE_TIMEOUT": "51m"}), (("51m", "env"), {}))
        self.assertEqual(self.eff({"LOOP_GATE_TIMEOUT": "50m", "LOOPSTER_GATE_TIMEOUT": "51m"}), (("51m", "env"), {}))
        self.assertEqual(self.eff({})[0][1], "default")

    def test_models_conf_layer(self):
        self.assertEqual(self.eff(conf="LOOP_GATE_TIMEOUT=52m\n"),
                         (("52m", "models.conf"), {"LOOPSTER_GATE_TIMEOUT": "LOOP_GATE_TIMEOUT"}))
        self.assertEqual(self.eff(conf="LOOPSTER_GATE_TIMEOUT=53m\n"), (("53m", "models.conf"), {}))
        self.assertEqual(self.eff(conf="LOOPSTER_GATE_TIMEOUT=53m\nLOOP_GATE_TIMEOUT=52m\n"),
                         (("53m", "models.conf"), {}))
        self.assertEqual(self.eff(conf="# nothing\n")[0][1], "default")

    def test_old_overlay_and_cli(self):
        def cli(*args):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = self.C.main(["--loop-dir", str(self.loop), *args])
            return rc, out.getvalue(), err.getvalue()
        ov = {"version": self.C.OVERLAY_VERSION, "updated": 1, "values": {"LOOP_GATE_TIMEOUT": "54m"}, "overrides": {}}
        self.C.overlay_path(self.loop).write_text(json.dumps(ov), encoding="utf-8")
        self.assertEqual(self.eff()[0], ("54m", "overlay"))          # an overlay written before 4.9
        rc, out, err = cli("set", "LOOP_GATE_TIMEOUT", "55m")
        self.assertEqual(rc, 0, err)
        self.assertIn("LOOPSTER_GATE_TIMEOUT=55m", out)
        self.assertIn("set as the new name of LOOP_GATE_TIMEOUT", out)
        self.assertIn('"LOOP_GATE_TIMEOUT" is now "LOOPSTER_GATE_TIMEOUT"', err)
        values = json.loads(self.C.overlay_path(self.loop).read_text(encoding="utf-8"))["values"]
        self.assertEqual(values, {"LOOPSTER_GATE_TIMEOUT": "55m"})
        self.assertEqual(cli("get", "LOOP_GATE_TIMEOUT")[1].strip(), "55m")
        self.assertEqual(cli("unset", "LOOP_GATE_TIMEOUT")[0], 0)
        (self.loop / "models.conf").write_text("LOOP_GATE_TIMEOUT=56m\n", encoding="utf-8")
        rc, out, err = cli("show", "--json")
        self.assertEqual(json.loads(out)["values"]["LOOPSTER_GATE_TIMEOUT"],
                         {"value": "56m", "source": "models.conf", "old_key": "LOOP_GATE_TIMEOUT"})
        rc, out, err = cli("show")
        line = next(l for l in out.splitlines() if "LOOPSTER_GATE_TIMEOUT" in l)
        self.assertIn("from old key LOOP_GATE_TIMEOUT", line)


class ClaudeMdOldNames(unittest.TestCase):
    """S020: setup never edits a CLAUDE.md outside its block; it reports old skill names there with the replacement."""

    def test_outside_block_only_and_replacement(self):
        text = ("# Rules\n<!-- loop-kit:begin -->\nloop-program in the old block\n<!-- loop-kit:end -->\n"
                "Use the loop-status skill or /loop-status watch; loopster:loop-program too.\n"
                "<!-- loopster:begin -->\nloop-status in the new block\n<!-- loopster:end -->\n"
                "loopster-program and loop-programs and my-loop-status stay.\n")
        found = aliases.claude_md_old_names(text)
        self.assertEqual([n for n, *_ in found], [5])
        n, olds, news, fixed = found[0]
        self.assertEqual(set(olds), {"loop-status", "/loop-status", "loopster:loop-program"})
        self.assertEqual(fixed, "Use the loopster-status skill or /loopster-status watch; loopster:program too.")

    def test_report_lines(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "CLAUDE.md")
            self.assertEqual(aliases.claude_md_report(p), [])
            with open(p, "w", encoding="utf-8") as f:
                f.write("Invoke the loop-program skill.\n")
            (line,) = aliases.claude_md_report(p, program="setup")
            self.assertIn("line 1 names the old \"loop-program\"", line)
            self.assertIn("owner: replace that line with: Invoke the loopster-program skill.", line)


class BuildGroup(unittest.TestCase):
    """RENAME.md § 8: the Build table (status.py `in_build`, the web's `model.py`) counts programs named before
    and after the rename (`loop-kit-…`, `loopster-…`) as one build, both ways round."""

    def test_old_and_new_slugs_are_one_build(self):
        sys.path.insert(0, str(KIT))
        try:
            import status
        finally:
            sys.path.remove(str(KIT))
        old, new = "loop-kit-4-8-public", "loopster-5-0-cleanup"  # names: old
        for prefix in ("loop-", "loopster-"):  # names: old
            self.assertTrue(status.in_build(old, prefix), prefix)
            self.assertTrue(status.in_build(new, prefix), prefix)
            self.assertFalse(status.in_build("acme-4-9", prefix), prefix)
        self.assertFalse(status.in_build(new, "acme-"))
        self.assertEqual(set(aliases.SLUG_PREFIXES), {"loop-", "loopster-"})  # names: old
