"""Tests for kit/loop_config.py, the machine config layer (GENERALIZE §§ 2, 4 S006).

Every test works in temporary directories; the real ~/.claude is never read: LOOP_CONFIG, LOOP_KIT_HOME,
HOME and CLAUDE_CONFIG_DIR are set per test.
"""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT))
import loop_config  # noqa: E402
import controls  # noqa: E402

ISOLATE = ("LOOP_CONFIG", "LOOP_KIT_HOME", "CLAUDE_CONFIG_DIR", "LOOP_TZ", "LOOP_WEB_PORT", "LOOP_WEB_ROOTS",
           "LOOP_SSH_HINT", "SOFT_LIMIT", "PAUSE_SECONDS")


class ConfigCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="loopcfg."))
        self.cfg = self.tmp / "config.env"
        env = {k: v for k, v in os.environ.items() if k not in ISOLATE}
        home = str(self.tmp / "home")  # USERPROFILE: what expanduser reads on Windows
        env.update(HOME=home, USERPROFILE=home, LOOP_CONFIG=str(self.cfg))
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        loop_config.clear_cache()

    def write(self, text, newline="\n"):
        self.cfg.write_text(text.replace("\n", newline), encoding="utf-8")
        # a new mtime for the per-mtime cache even when two writes fall in the same clock tick
        st = self.cfg.stat()
        os.utime(self.cfg, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))

    def load_quiet(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            data = loop_config.load()
        return data, err.getvalue()


class ParseTests(ConfigCase):
    def test_grammar(self):
        pwn = self.tmp / "pwn"
        self.write("# comment\n\nLOOP_WEB_PORT=9000\nLOOP_SSH_HINT='me@box'\nLOOP_TZ=\"+3\"\n"
                   f"LOOP_PERF_ROOT=$(touch {pwn})\nnot a line\nLOOP_NOT_A_KEY=1\n  # indented comment\n")
        data, err = self.load_quiet()
        self.assertEqual(data["LOOP_WEB_PORT"], "9000")
        self.assertEqual(data["LOOP_SSH_HINT"], "me@box")
        self.assertEqual(data["LOOP_TZ"], "+3")
        self.assertEqual(data["LOOP_PERF_ROOT"], f"$(touch {pwn})")   # a literal, never run
        self.assertFalse(pwn.exists())
        self.assertNotIn("LOOP_NOT_A_KEY", data)
        self.assertIn("not a line", err)
        self.assertIn("LOOP_NOT_A_KEY", err)
        self.assertEqual(err.count("\n"), 2, err)

    def test_crlf_and_runner_keys(self):
        self.write("LOOP_WEB_PORT=9001\nSOFT_LIMIT=20m\nLOOP_LADDER=a b\n", newline="\r\n")
        data, err = self.load_quiet()
        self.assertEqual(data, {"LOOP_WEB_PORT": "9001", "SOFT_LIMIT": "20m", "LOOP_LADDER": "a b"})
        self.assertEqual(err, "")

    def test_no_file_and_empty_path(self):
        self.assertEqual(self.load_quiet(), ({}, ""))
        os.environ["LOOP_CONFIG"] = ""
        self.assertIsNone(loop_config.config_path())
        self.assertEqual(self.load_quiet(), ({}, ""))
        os.environ["LOOP_CONFIG"] = "/dev/null"
        self.assertEqual(self.load_quiet(), ({}, ""))

    def test_quiet_mode(self):
        self.write("garbage\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            loop_config.load(warn=False)
        self.assertEqual(err.getvalue(), "")

    def test_cache_follows_mtime(self):
        self.write("LOOP_WEB_PORT=9000\n")
        self.assertEqual(loop_config.load()["LOOP_WEB_PORT"], "9000")
        self.write("LOOP_WEB_PORT=9002\n")
        self.assertEqual(loop_config.load()["LOOP_WEB_PORT"], "9002")


class KitHomeTests(ConfigCase):
    def test_resolution(self):
        home = self.tmp / "home"
        self.assertEqual(loop_config.kit_home(), home / ".claude" / "loop-kit")
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.tmp / "cc")
        self.assertEqual(loop_config.kit_home(), self.tmp / "cc" / "loop-kit")
        os.environ["LOOP_KIT_HOME"] = str(self.tmp / "kh")
        self.assertEqual(loop_config.kit_home(), self.tmp / "kh")

    def test_default_config_path(self):
        del os.environ["LOOP_CONFIG"]
        os.environ["LOOP_KIT_HOME"] = str(self.tmp / "kh")
        self.assertEqual(loop_config.config_path(), self.tmp / "kh" / "config.env")


class PrecedenceTests(ConfigCase):
    def test_machine_key(self):
        self.assertEqual(loop_config.get("LOOP_WEB_PORT"), "8765")
        self.write("LOOP_WEB_PORT=9000\n")
        self.assertEqual(loop_config.get("LOOP_WEB_PORT"), "9000")
        os.environ["LOOP_WEB_PORT"] = "9100"
        self.assertEqual(loop_config.get("LOOP_WEB_PORT"), "9100")
        self.assertEqual(loop_config.get("LOOP_WEB_PORT", flag="9200"), "9200")
        self.assertEqual(loop_config.get("LOOP_WEB_PORT", flag=None), "9100")

    def test_explicit_default_and_tilde(self):
        self.assertEqual(loop_config.get("LOOP_PERF_ROOT", "x"), "x")
        self.write("LOOP_PERF_ROOT=~/p\n")
        self.assertEqual(loop_config.get("LOOP_PERF_ROOT"), str(self.tmp / "home" / "p"))

    def test_runner_key_layers(self):
        loop = self.tmp / "loop"
        (loop / ".state").mkdir(parents=True)
        env = {}
        self.assertEqual(controls.effective(loop, environ=env)["SOFT_LIMIT"], ("15m", "default"))
        self.write("SOFT_LIMIT=20m\n")
        self.assertEqual(controls.effective(loop, environ=env)["SOFT_LIMIT"], ("20m", "config"))
        env["SOFT_LIMIT"] = "25m"
        self.assertEqual(controls.effective(loop, environ=env)["SOFT_LIMIT"], ("25m", "env"))
        (loop / "models.conf").write_text('SOFT_LIMIT="30m"\n', encoding="utf-8")
        self.assertEqual(controls.effective(loop, environ=env)["SOFT_LIMIT"], ("30m", "models.conf"))
        controls.set_value(loop, "SOFT_LIMIT", "35m", environ=env)
        self.assertEqual(controls.effective(loop, environ=env)["SOFT_LIMIT"], ("35m", "overlay"))
        self.assertIn("config", controls.SOURCES)

    def test_show_names_the_config_layer(self):
        loop = self.tmp / "loop"
        (loop / ".state").mkdir(parents=True)
        self.write("PAUSE_SECONDS=7\nLOOP_WEB_PORT=9000\n")
        out = subprocess.run([sys.executable, "-B", str(KIT / "controls.py"), "--loop-dir", str(loop), "show"],
                             capture_output=True, text=True, env=dict(os.environ), timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        line = [ln for ln in out.stdout.splitlines() if ln.startswith("PAUSE_SECONDS ")][0]
        self.assertEqual(line.split()[1:], ["config", "7"])
        self.assertNotIn("LOOP_WEB_PORT", out.stdout)   # machine keys are not runner keys


class TzTests(ConfigCase):
    WINTER = 1767225600   # 2026-01-01 00:00 UTC
    SUMMER = 1782864000   # 2026-07-01 00:00 UTC

    def tz(self, value):
        os.environ["LOOP_TZ"] = value
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            return loop_config.tz_offset(self.WINTER), loop_config.tz_label(self.WINTER), err.getvalue()

    def test_fixed_forms(self):
        self.assertEqual(self.tz("+3")[:2], (3 * 3600, "GMT+3"))
        self.assertEqual(self.tz("3")[:2], (3 * 3600, "GMT+3"))
        self.assertEqual(self.tz("+05:30")[:2], (5 * 3600 + 1800, "GMT+5:30"))
        self.assertEqual(self.tz("-9.5")[:2], (-(9 * 3600 + 1800), "GMT−9:30"))
        self.assertEqual(self.tz("0")[:2], (0, "GMT+0"))

    def test_local(self):
        local = time.localtime(self.WINTER).tm_gmtoff
        off, label, err = self.tz("local")
        self.assertEqual((off, err), (local, ""))
        del os.environ["LOOP_TZ"]
        self.assertEqual(loop_config.tz_offset(self.WINTER), local)   # default is the system zone

    def test_invalid_falls_back_to_local(self):
        off, _, err = self.tz("Mars/Olympus")
        self.assertEqual(off, time.localtime(self.WINTER).tm_gmtoff)
        self.assertIn("LOOP_TZ", err)
        self.assertEqual(self.tz("+15")[0], time.localtime(self.WINTER).tm_gmtoff)

    def test_iana_zone(self):
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo("Europe/Berlin")
        except Exception:   # no zoneinfo data on this machine
            self.skipTest("zoneinfo data missing")
        os.environ["LOOP_TZ"] = "Europe/Berlin"
        self.assertEqual(loop_config.tz_offset(self.WINTER), 3600)
        self.assertEqual(loop_config.tz_offset(self.SUMMER), 7200)
        self.assertEqual(loop_config.tz_label(self.SUMMER), "GMT+2")
        os.environ["LOOP_TZ"] = "Europe/Istanbul"
        self.assertEqual(loop_config.tz_offset(self.SUMMER), 3 * 3600)

    def test_file_value_and_tz_spec(self):
        self.write("LOOP_TZ=+05:30\n")
        self.assertEqual(loop_config.tz_spec(), ("fixed", 330))
        self.assertEqual(loop_config.tz_offset(), 19800)


class WebRootsTests(ConfigCase):
    def test_default(self):
        self.assertEqual(loop_config.web_roots(), [str(self.tmp / "home" / "projects")])

    def test_split_and_expand(self):
        os.environ["LOOP_WEB_ROOTS"] = os.pathsep.join(["~/a", str(self.tmp / "b"), ""])
        self.assertEqual(loop_config.web_roots(), [str(self.tmp / "home" / "a"), str(self.tmp / "b")])


if __name__ == "__main__":
    unittest.main()
