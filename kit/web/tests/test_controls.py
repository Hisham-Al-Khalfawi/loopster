"""Tests for kit/controls.py core (S003): types, cross-key rules, precedence, overlay I/O, CLI.

Every test works in a temporary directory; no real platform is touched.
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT))
import controls  # noqa: E402

LADDER = controls.DEFAULT_LADDER.split()


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from slowmark import slow  # noqa: E402  (run.py skips it unless --all or --slow)


def check(key, value, ladder=LADDER):
    return controls.validate_value(key, value, ladder)


class TypeTests(unittest.TestCase):
    def ok(self, key, value, want=None):
        got = check(key, value)
        self.assertEqual(got, value if want is None else want, f"{key}={value!r}")

    def bad(self, key, value):
        with self.assertRaises(controls.ControlError, msg=f"{key}={value!r} accepted"):
            check(key, value)

    def test_duration(self):
        for v in ("15m", "1m", "24h", "60"):
            self.ok("SOFT_LIMIT", v)
        # S008: normalised to what runner.sh to_seconds reads (no d suffix, no leading zero = octal)
        self.ok("SOFT_LIMIT", "1d", "24h")
        self.ok("SOFT_LIMIT", "08m", "8m")
        self.ok("FABLE_FALLBACK_WAIT", "2d", "48h")
        self.ok("FABLE_FALLBACK_WAIT", "00", "0")
        for v in ("59", "25h", " 15m", "15M", "15 m", "1234567m", "", "1.5h", "2d"):
            self.bad("SOFT_LIMIT", v)
        self.ok("FABLE_FALLBACK_WAIT", "0")
        self.ok("FABLE_FALLBACK_WAIT", "48h")
        self.bad("FABLE_FALLBACK_WAIT", "49h")

    def test_int(self):
        self.ok("PAUSE_SECONDS", "0")
        self.ok("PAUSE_SECONDS", "3600")
        self.ok("PAUSE_SECONDS", "08", "8")          # S008: bash arithmetic reads 08 as bad octal
        self.ok("LOOPSTER_GUARD_WEEKLY", "085", "85")
        self.ok("LOOPSTER_DAY_TOKEN_CAP", "020M", "20M")
        for v in ("3601", "-1", "1.0", "", "1e3", "0x10"):
            self.bad("PAUSE_SECONDS", v)
        self.ok("LOOPSTER_TURN_BUDGET", "0")      # 0 allowed outside the range
        self.ok("LOOPSTER_TURN_BUDGET", "10")
        self.bad("LOOPSTER_TURN_BUDGET", "9")
        self.bad("LOOPSTER_TURN_BUDGET", "1001")
        self.bad("STALL_LIMIT", "0")
        self.ok("LOOPSTER_ESCALATE_BY", "2")
        self.bad("LOOPSTER_ESCALATE_BY", "3")

    def test_auto_int(self):     # 4.13: LOOPSTER_PARALLEL = auto or a whole number 1-64
        for v, want in (("auto", "auto"), ("AUTO", "auto"), ("1", "1"), ("8", "8"), ("064", "64")):
            self.ok("LOOPSTER_PARALLEL", v, want)
        for v in ("0", "65", "many", "", "-1", "2.5", "auto 3"):
            with self.assertRaises(controls.ControlError) as e:
                check("LOOPSTER_PARALLEL", v)
            self.assertIn("must be auto or a whole number from 1 to 64", str(e.exception), v)
        spec = controls.CATALOGUE["LOOPSTER_PARALLEL"]
        self.assertEqual((spec["default"], spec["label"], spec["help"]["range"]), ("auto", "Steps at once", "auto, or 1-64"))

    def test_ratio(self):
        for v in ("0", "1.0", "1", "20", "2.5"):
            self.ok("LOOPSTER_RELATIVE_CAP", v)
        for v in ("0.5", "20.1", "1.25", "100", "-1", ".5"):
            self.bad("LOOPSTER_RELATIVE_CAP", v)
        self.ok("LOOPSTER_STEP_TOKEN_CAP", "50")

    def test_count(self):
        for v in ("0", "200M", "10G", "5000k", "123456789"):
            self.ok("LOOPSTER_PROGRAM_TOKEN_BUDGET", v)
        for v in ("11G", "200m", "1.5M", "M", "1234567890"):
            self.bad("LOOPSTER_PROGRAM_TOKEN_BUDGET", v)

    def test_money(self):
        for v in ("0", "12.5", "12.50", "1000000"):
            self.ok("LOOPSTER_DAY_COST_CAP", v)
        for v in ("12.555", "1000000.01", "$5", "-1", "1,000"):
            self.bad("LOOPSTER_DAY_COST_CAP", v)

    def test_percent(self):
        self.ok("LOOPSTER_GUARD_WEEKLY", "0")
        self.ok("LOOPSTER_GUARD_WEEKLY", "100")
        self.bad("LOOPSTER_GUARD_WEEKLY", "101")
        self.bad("LOOPSTER_GUARD_WEEKLY", "50%")

    def test_bool_enum(self):
        self.ok("LOOPSTER_ESCALATE", "0")
        self.ok("LOOPSTER_ESCALATE", "1")
        for v in ("true", "yes", "2", ""):
            self.bad("LOOPSTER_ESCALATE", v)
        self.ok("LOOPSTER_RUNG_TRIAL", "alternate")
        self.bad("LOOPSTER_RUNG_TRIAL", "on")

    def test_rung_and_rungs(self):
        self.ok("LOOPSTER_DEFAULT_RUNG", "opus-high")
        self.bad("LOOPSTER_DEFAULT_RUNG", "opus-max")
        self.bad("LOOPSTER_DEFAULT_RUNG", "")          # empty not allowed here
        self.ok("LOOPSTER_FLOOR_RUNG", "")             # empty = none
        with self.assertRaises(controls.ControlError):
            check("LOOPSTER_DEFAULT_RUNG", "haiku-low", ladder=["sonnet-high", "opus-high"])
        self.ok("LOOPSTER_ALLOWED_RUNGS", "opus-high sonnet-high", "sonnet-high opus-high")
        self.ok("LOOPSTER_ALLOWED_RUNGS", "")
        self.bad("LOOPSTER_ALLOWED_RUNGS", "opus-high opus-high")
        self.bad("LOOPSTER_ALLOWED_RUNGS", "opus-high nope-low")

    def test_ladder(self):
        self.ok("LOOPSTER_LADDER", "sonnet-high opus-high")
        for v in ("", "opus-max", "opus-high opus-high", "Opus-high", " ".join(["a-low"] * 1 + [f"m{i}-low" for i in range(12)])):
            self.bad("LOOPSTER_LADDER", v)

    def test_windows(self):
        for v in ("daily 22:00-07:00", "mon-fri 09:00-17:00", "sat,sun 00:00-24:00",
                  "mon 08:00-12:00;tue 13:00-18:30", ""):
            self.ok("LOOPSTER_RUN_WINDOWS", v)
        for v in ("daily 25:00-07:00", "daily 22:00", "funday 01:00-02:00", "mon 09:60-10:00",
                  "daily 10:00-10:00", "mon-xyz 01:00-02:00", ";".join(["daily 01:00-02:00"] * 15),
                  "daily 24:00-02:00"):
            self.bad("LOOPSTER_RUN_WINDOWS", v)

    def test_tz(self):
        self.ok("LOOPSTER_RUN_TZ", "UTC")
        if os.name != "nt":  # no tzdata on Windows without the tzdata package
            self.ok("LOOPSTER_RUN_TZ", "Europe/Istanbul")
        self.ok("LOOPSTER_RUN_TZ", "")
        for v in ("Mars/Olympus", "../etc/passwd", "utc+3"):
            self.bad("LOOPSTER_RUN_TZ", v)

    def test_names(self):
        self.ok("LOOPSTER_WORKER_MCP", "github, linear", "github linear")
        self.ok("LOOPSTER_WORKER_PLUGINS_DROP", "caveman superpowers")
        self.bad("LOOPSTER_WORKER_MCP", "bad name!")
        self.bad("LOOPSTER_WORKER_MCP", " ".join(f"n{i}" for i in range(33)))

    def test_ere(self):
        self.ok("LOOPSTER_RUNG_TRIAL_PIN_RE", r"(^|[^a-z])(recon|plan)\b")
        self.bad("LOOPSTER_RUNG_TRIAL_PIN_RE", "(unclosed")
        self.bad("LOOPSTER_RUNG_TRIAL_PIN_RE", "a'b")
        self.bad("LOOPSTER_RUNG_TRIAL_PIN_RE", "x" * 401)

    def test_forbidden_characters(self):
        for v in ("15m\n", "a$b", 'a"b', "a`b", "a\\b", "a\x00b"):
            self.bad("LOOPSTER_WORKER_MCP", v)
        self.bad("LOOPSTER_RUNG_TRIAL_PIN_RE", "a\nb")
        self.bad("LOOPSTER_RUNG_TRIAL_PIN_RE", "a$(id)")

    def test_unknown_key(self):
        with self.assertRaises(controls.ControlError):
            check("LOOPSTER_OWNER_QUEUE", "x")
        with self.assertRaises(controls.ControlError):
            check("NOPE", "1")

    def test_catalogue_defaults_valid(self):
        for key, entry in controls.CATALOGUE.items():
            self.assertEqual(check(key, entry["default"]), entry["default"], key)


class CapacityPolicyTests(unittest.TestCase):
    def test_keys_in_and_out_of_range(self):     # 4.13: memory kept free, load that stops new starts
        for k, good, want in (("keep_free_memory_gb", "1", 1), ("keep_free_memory_gb", "2.5", 2.5),
                              ("keep_free_memory_gb", "512", 512), ("start_max_load_per_cpu", "0.5", 0.5),
                              ("start_max_load_per_cpu", "10", 10)):
            self.assertEqual(controls.policy_cli_changes(k, [good]), {k: want})
            self.assertEqual(controls.validate_policy({k: want}), {k: want})
        for k, v in (("keep_free_memory_gb", "0.9"), ("keep_free_memory_gb", "513"), ("keep_free_memory_gb", "2.55"),
                     ("keep_free_memory_gb", "x"), ("start_max_load_per_cpu", "0.4"),
                     ("start_max_load_per_cpu", "10.1"), ("start_max_load_per_cpu", "")):
            with self.assertRaises(controls.ControlError, msg=(k, v)):
                controls.policy_cli_changes(k, [v])
            with self.assertRaises(controls.ControlError, msg=(k, v)):
                controls.validate_policy({k: v})
        with self.assertRaises(controls.ControlError):
            controls.policy_cli_changes("keep_free_memory_gb", ["1", "2"])

    def test_labels_and_help(self):
        for k, (label, default, lo, hi) in controls.CAPACITY_LEVELS.items():
            rec = controls.help_record(k)[2]
            self.assertRegex(label, r"^[A-Za-z ]+$")
            self.assertEqual(controls.ACTION_HELP[k]["label"], label)
            self.assertIn(f"{lo}-{hi}", rec["range"])
        self.assertEqual(controls.CAPACITY_LEVELS["start_max_load_per_cpu"][1], 1.25)
        self.assertTrue(controls.help_record("keep_free_memory_gb")[2]["default"].startswith("not set"))

    def test_same_ranges_as_the_capacity_check(self):     # it reads the policy itself and repeats them
        sys.path.insert(0, str(Path(controls.__file__).parent / "engine"))
        import capacity
        self.assertEqual(capacity.POLICY_RANGE, {k: v[2:] for k, v in controls.CAPACITY_LEVELS.items()})
        self.assertEqual(capacity.LOAD_FULL, controls.CAPACITY_LEVELS["start_max_load_per_cpu"][1])


class PlatformCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="loopctl."))
        self.loop = self.tmp / "loopster"
        (self.loop / ".state").mkdir(parents=True)
        self.env = {}
        p = mock.patch.dict(os.environ, {"LOOPSTER_CONFIG": ""})   # never the machine's config.env (kit 4.0)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def conf(self, text):
        (self.loop / "models.conf").write_text(text, encoding="utf-8")

    def eff(self):
        return controls.effective(self.loop, environ=self.env)


class CrossKeyTests(PlatformCase):
    def test_ceiling_below_floor(self):
        controls.set_value(self.loop, "LOOPSTER_FLOOR_RUNG", "opus-high", environ=self.env)
        with self.assertRaisesRegex(controls.ControlError, "ceiling below floor"):
            controls.set_value(self.loop, "LOOPSTER_CEILING_RUNG", "sonnet-high", environ=self.env)
        controls.set_value(self.loop, "LOOPSTER_CEILING_RUNG", "opus-high", environ=self.env)

    def test_allowed_between_floor_and_ceiling(self):
        controls.set_value(self.loop, "LOOPSTER_FLOOR_RUNG", "opus-medium", environ=self.env)
        with self.assertRaises(controls.ControlError):
            controls.set_value(self.loop, "LOOPSTER_ALLOWED_RUNGS", "haiku-low sonnet-high", environ=self.env)
        controls.set_value(self.loop, "LOOPSTER_ALLOWED_RUNGS", "haiku-low opus-high", environ=self.env)

    def test_ladder_change_refused_when_key_outside(self):
        with self.assertRaises(controls.ControlError):   # default rung opus-medium not in it
            controls.set_value(self.loop, "LOOPSTER_LADDER", "sonnet-high opus-high", environ=self.env)

    def test_soft_limit_below_timeout(self):
        with self.assertRaises(controls.ControlError):
            controls.set_value(self.loop, "SOFT_LIMIT", "60m", environ=self.env)
        controls.set_value(self.loop, "ITERATION_TIMEOUT", "2h", environ=self.env)
        controls.set_value(self.loop, "SOFT_LIMIT", "60m", environ=self.env)
        with self.assertRaises(controls.ControlError):
            controls.set_value(self.loop, "LOOPSTER_RELATIVE_CAP_FLOOR", "3h", environ=self.env)

    def test_full_test_timeout(self):   # 4.12.1: empty default, never below ITERATION_TIMEOUT
        self.assertEqual(controls.validate_value("LOOPSTER_FULL_TEST_TIMEOUT", ""), "")
        controls.set_value(self.loop, "LOOPSTER_FULL_TEST_TIMEOUT", "8h", environ=self.env)
        with self.assertRaisesRegex(controls.ControlError, "must not be below ITERATION_TIMEOUT"):
            controls.set_value(self.loop, "LOOPSTER_FULL_TEST_TIMEOUT", "30m", environ=self.env)
        with self.assertRaises(controls.ControlError):   # below the 5m minimum
            controls.set_value(self.loop, "LOOPSTER_FULL_TEST_TIMEOUT", "2m", environ=self.env)
        with self.assertRaisesRegex(controls.ControlError, "must not be below ITERATION_TIMEOUT"):
            controls.set_value(self.loop, "ITERATION_TIMEOUT", "9h", environ=self.env)
        controls.unset_value(self.loop, "LOOPSTER_FULL_TEST_TIMEOUT", environ=self.env)
        controls.set_value(self.loop, "ITERATION_TIMEOUT", "9h", environ=self.env)   # empty = no rule

    def test_unset_checks_rules(self):
        controls.set_value(self.loop, "ITERATION_TIMEOUT", "2h", environ=self.env)
        controls.set_value(self.loop, "SOFT_LIMIT", "90m", environ=self.env)
        with self.assertRaises(controls.ControlError):
            controls.unset_value(self.loop, "ITERATION_TIMEOUT", environ=self.env)
        with self.assertRaises(controls.ControlError):   # not in the overlay
            controls.unset_value(self.loop, "PAUSE_SECONDS", environ=self.env)


class PrecedenceTests(PlatformCase):
    def test_layers(self):
        e = self.eff()
        self.assertEqual(e["SOFT_LIMIT"], ("15m", "default"))
        self.env["SOFT_LIMIT"] = "20m"
        self.assertEqual(self.eff()["SOFT_LIMIT"], ("20m", "env"))
        self.conf('SOFT_LIMIT="25m"\nLOOPSTER_WORKER_MCP="a\nb"\n')
        self.assertEqual(self.eff()["SOFT_LIMIT"], ("25m", "models.conf"))
        if os.name != "nt":  # multi-line quoted values need bash (Windows reader: one line per key)
            self.assertEqual(self.eff()["LOOPSTER_WORKER_MCP"], ("a b", "models.conf"))
        controls.set_value(self.loop, "SOFT_LIMIT", "30m", environ=self.env)
        self.assertEqual(self.eff()["SOFT_LIMIT"], ("30m", "overlay"))
        self.assertEqual(controls.get_value(self.loop, "SOFT_LIMIT", environ=self.env), "30m")

    def test_parallel_number_already_set_stays(self):     # 4.13: only the default became automatic
        self.assertEqual(self.eff()["LOOPSTER_PARALLEL"], ("auto", "default"))
        self.conf('LOOPSTER_PARALLEL="1"\n')
        self.assertEqual(self.eff()["LOOPSTER_PARALLEL"], ("1", "models.conf"))
        controls.set_value(self.loop, "LOOPSTER_PARALLEL", "AUTO", environ=self.env)
        self.assertEqual(self.eff()["LOOPSTER_PARALLEL"], ("auto", "overlay"))
        controls.set_value(self.loop, "LOOPSTER_PARALLEL", "1", environ=self.env)
        self.assertEqual(self.eff()["LOOPSTER_PARALLEL"], ("1", "overlay"))

    def test_models_conf_not_given_env_values(self):
        # The environment does not leak into the models.conf layer.
        self.env["PAUSE_SECONDS"] = "7"
        self.conf("# nothing\n")
        self.assertEqual(self.eff()["PAUSE_SECONDS"], ("7", "env"))

    @unittest.skipIf(os.name == "nt", "Windows reads models.conf without bash (test_controls_win)")
    def test_models_conf_runs_only_in_bash(self):
        marker = self.tmp / "marker"
        self.conf(f'touch "{marker}"\nSTALL_LIMIT=5\n')
        self.assertEqual(self.eff()["STALL_LIMIT"], ("5", "models.conf"))
        # Sourced with a fixed argv: bash -c <script> <file>, never through a shell string.
        with mock.patch.object(controls.subprocess, "run", wraps=subprocess.run) as run:
            self.eff()
        argv = run.call_args[0][0]
        self.assertEqual(argv[:2], ["bash", "-c"])
        self.assertEqual(argv[-1], str(self.loop / "models.conf"))
        self.assertNotIn("shell", run.call_args[1])

    def test_env_defaults_file_used_when_runner_active(self):
        (self.loop / ".state" / "env-defaults").write_text("SOFT_LIMIT=40m\nNOT_A_KEY=1\n", encoding="utf-8")
        with mock.patch.object(controls, "runner_active", return_value=True):
            e = controls.effective(self.loop)
        self.assertEqual(e["SOFT_LIMIT"], ("40m", "env"))

    def test_invalid_overlay_ignored_whole(self):
        (self.loop / ".state" / "controls.json").write_text("{not json", encoding="utf-8")
        e, errors = controls.effective(self.loop, environ=self.env, with_errors=True)
        self.assertEqual(e["SOFT_LIMIT"], ("15m", "default"))
        self.assertTrue(any("overlay" in m for m in errors))
        out = run_cli(self.loop, "show")
        self.assertIn("error", out.stdout.lower() + out.stderr.lower())

    def test_invalid_overlay_key_dropped(self):
        (self.loop / ".state" / "controls.json").write_text(json.dumps(
            {"version": 1, "values": {"LOOPSTER_DEFAULT_RUNG": "nope-low", "PAUSE_SECONDS": "9"}}), encoding="utf-8")
        e, errors = controls.effective(self.loop, environ=self.env, with_errors=True)
        self.assertEqual(e["PAUSE_SECONDS"], ("9", "overlay"))
        self.assertEqual(e["LOOPSTER_DEFAULT_RUNG"][1], "default")
        self.assertTrue(any("LOOPSTER_DEFAULT_RUNG" in m for m in errors))


class OverlayWriteTests(PlatformCase):
    def test_atomic_write_mode_and_shape(self):
        controls.set_value(self.loop, "PAUSE_SECONDS", "5", environ=self.env)
        path = self.loop / ".state" / "controls.json"
        if os.name != "nt":  # POSIX modes (Windows: profile ACL)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["values"], {"PAUSE_SECONDS": "5"})
        self.assertEqual(data["overrides"], {})
        self.assertIsInstance(data["updated"], int)
        self.assertTrue((self.loop / ".state" / "controls.lock").exists())

    def test_crash_before_replace_keeps_old_file(self):
        controls.set_value(self.loop, "PAUSE_SECONDS", "5", environ=self.env)
        path = self.loop / ".state" / "controls.json"
        before = path.read_text(encoding="utf-8")
        with mock.patch.object(controls.os, "replace", side_effect=OSError("crash")):
            with self.assertRaises(OSError):
                controls.set_value(self.loop, "PAUSE_SECONDS", "6", environ=self.env)
        self.assertEqual(path.read_text(encoding="utf-8"), before)
        leftovers = [p.name for p in (self.loop / ".state").iterdir() if p.name.startswith(".controls")]
        self.assertEqual(leftovers, [])

    def test_reset_keeps_overrides(self):
        path = self.loop / ".state" / "controls.json"
        path.write_text(json.dumps({"version": 1, "values": {"PAUSE_SECONDS": "5"},
                                    "overrides": {"demo": {"S001": "opus-high"}}}), encoding="utf-8")
        controls.reset(self.loop)
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["values"], {})
        self.assertEqual(data["overrides"], {"demo": {"S001": "opus-high"}})
        with self.assertRaises(controls.ControlError):
            controls.reset(self.loop)

    def test_unknown_key_refused(self):
        with self.assertRaises(controls.ControlError):
            controls.set_value(self.loop, "LOOPSTER_OWNER_QUEUE", "x", environ=self.env)
        self.assertFalse((self.loop / ".state" / "controls.json").exists())


def run_cli(loop, *args, env=None):
    e = {k: v for k, v in os.environ.items() if k not in controls.CATALOGUE}
    e.update(env or {})
    return subprocess.run([sys.executable, "-B", str(KIT / "controls.py"), "--loop-dir", str(loop), *args],
                          capture_output=True, text=True, env=e, timeout=30)


class CliTests(PlatformCase):
    def test_help(self):
        r = subprocess.run([sys.executable, "-B", str(KIT / "controls.py"), "--help"],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0)
        for word in ("get", "set", "unset", "reset", "show", "env"):
            self.assertIn(word, r.stdout)

    @slow
    def test_set_get_unset_show(self):
        r = run_cli(self.loop, "set", "PAUSE_SECONDS", "5")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(run_cli(self.loop, "get", "PAUSE_SECONDS").stdout.strip(), "5")
        r = run_cli(self.loop, "set", "PAUSE_SECONDS", "99999")
        self.assertNotEqual(r.returncode, 0)
        r = run_cli(self.loop, "set", "NOPE", "1")
        self.assertNotEqual(r.returncode, 0)
        data = json.loads(run_cli(self.loop, "show", "--json").stdout)
        self.assertEqual(data["values"]["PAUSE_SECONDS"], {"value": "5", "source": "overlay"})
        self.assertEqual(data["values"]["SOFT_LIMIT"]["source"], "default")
        self.assertIn("PAUSE_SECONDS", run_cli(self.loop, "show").stdout)
        self.assertEqual(run_cli(self.loop, "unset", "PAUSE_SECONDS").returncode, 0)
        self.assertEqual(run_cli(self.loop, "get", "PAUSE_SECONDS").stdout.strip(), "2")
        run_cli(self.loop, "set", "PAUSE_SECONDS", "5")
        self.assertEqual(run_cli(self.loop, "reset").returncode, 0)
        self.assertEqual(run_cli(self.loop, "get", "PAUSE_SECONDS").stdout.strip(), "2")

    def test_env_prints_only_whitelisted_raw(self):
        self.conf('LOOPSTER_OWNER_QUEUE="x.md"\nLOOPSTER_RUN_WINDOWS="daily 22:00-07:00"\n')
        r = run_cli(self.loop, "env", env={"LOOPSTER_CLAUDE_BIN": "/bin/true"})
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        keys = [ln.split("=", 1)[0] for ln in lines]
        self.assertEqual(sorted(keys), sorted(controls.CATALOGUE))
        self.assertIn("LOOPSTER_RUN_WINDOWS=daily 22:00-07:00", lines)   # raw, not shell-quoted
        self.assertNotIn("LOOPSTER_OWNER_QUEUE", keys)
        self.assertNotIn("LOOPSTER_CLAUDE_BIN", keys)


def log_lines(loop):
    p = loop / ".state" / "controls.log"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


class AuditUndoTests(PlatformCase):
    def test_set_writes_audit_line(self):
        controls.set_value(self.loop, "PAUSE_SECONDS", "5", environ=self.env)
        (e,) = log_lines(self.loop)
        for f in ("t", "src", "actor", "kind", "key", "old", "new", "result", "id"):
            self.assertIn(f, e)
        self.assertEqual((e["kind"], e["key"], e["old"], e["new"], e["result"]),
                         ("set", "PAUSE_SECONDS", None, "5", "ok"))
        self.assertEqual(e["src"], "cli")
        self.assertNotIn("token", json.dumps(e).lower())

    def test_rejected_set_logged_and_not_undoable(self):
        with self.assertRaises(controls.ControlError):
            controls.set_value(self.loop, "PAUSE_SECONDS", "99999", environ=self.env)
        (e,) = log_lines(self.loop)
        self.assertTrue(e["result"].startswith("rejected: "))
        with self.assertRaisesRegex(controls.ControlError, "nothing to undo"):
            controls.undo(self.loop, environ=self.env)

    def test_set_undo_restores_previous(self):
        controls.set_value(self.loop, "PAUSE_SECONDS", "5", environ=self.env)
        controls.set_value(self.loop, "PAUSE_SECONDS", "9", environ=self.env)
        controls.undo(self.loop, environ=self.env)
        self.assertEqual(self.eff()["PAUSE_SECONDS"], ("5", "overlay"))
        controls.undo(self.loop, environ=self.env)
        self.assertEqual(self.eff()["PAUSE_SECONDS"][1], "default")
        with self.assertRaisesRegex(controls.ControlError, "nothing to undo"):   # undo of undo refused
            controls.undo(self.loop, environ=self.env)
        kinds = [e["kind"] for e in log_lines(self.loop)]
        self.assertEqual(kinds, ["set", "set", "undo", "undo", "undo"])
        self.assertTrue(log_lines(self.loop)[-1]["result"].startswith("rejected"))

    def test_undo_unset_and_reset(self):
        controls.set_value(self.loop, "PAUSE_SECONDS", "5", environ=self.env)
        controls.set_value(self.loop, "STALL_LIMIT", "4", environ=self.env)
        controls.unset_value(self.loop, "PAUSE_SECONDS", environ=self.env)
        controls.undo(self.loop, environ=self.env)
        self.assertEqual(self.eff()["PAUSE_SECONDS"], ("5", "overlay"))
        controls.reset(self.loop)
        controls.undo(self.loop, environ=self.env)
        ov, _ = controls.read_overlay(self.loop)
        self.assertEqual(ov["values"], {"PAUSE_SECONDS": "5", "STALL_LIMIT": "4"})

    def test_undo_refused_when_old_value_now_invalid(self):
        controls.set_value(self.loop, "LOOPSTER_FLOOR_RUNG", "sonnet-high", environ=self.env)
        controls.set_value(self.loop, "LOOPSTER_FLOOR_RUNG", "opus-high", environ=self.env)
        self.conf('LOOPSTER_LADDER="haiku-low opus-medium opus-high opus-xhigh fable-high"\n')
        with self.assertRaisesRegex(controls.ControlError, "LOOPSTER_FLOOR_RUNG"):
            controls.undo(self.loop, environ=self.env)

    def test_long_text_cut(self):
        controls.audit(self.loop, "request", "note", None, "x" * 500)
        e = log_lines(self.loop)[-1]
        self.assertEqual(len(e["new"]), 201)
        self.assertTrue(e["new"].endswith("…"))

    def test_rotation(self):
        p = self.loop / ".state" / "controls.log"
        p.write_text("{}\n" * (controls.LOG_MAX // 3 + 1), encoding="utf-8")
        controls.set_value(self.loop, "PAUSE_SECONDS", "5", environ=self.env)
        self.assertTrue((self.loop / ".state" / "controls.log.1").exists())
        self.assertEqual(len(log_lines(self.loop)), 1)
        controls.undo(self.loop, environ=self.env)   # entry found after rotation
        self.assertEqual(self.eff()["PAUSE_SECONDS"][1], "default")

    def test_log_cli(self):
        for v in ("1", "2", "3"):
            run_cli(self.loop, "set", "PAUSE_SECONDS", v)
        r = run_cli(self.loop, "log", "--n", "2", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = json.loads(r.stdout)
        self.assertEqual([x["new"] for x in rows], ["2", "3"])
        out = run_cli(self.loop, "log").stdout
        self.assertEqual(out.count("PAUSE_SECONDS"), 3)

    def test_cli_set_log_undo(self):
        run_cli(self.loop, "set", "PAUSE_SECONDS", "5")
        run_cli(self.loop, "set", "PAUSE_SECONDS", "7")
        r = run_cli(self.loop, "undo")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(run_cli(self.loop, "get", "PAUSE_SECONDS").stdout.strip(), "5")


class PresetTests(PlatformCase):
    def setUp(self):
        super().setUp()
        self.pfile = self.tmp / "presets.json"
        self.patch = mock.patch.dict(os.environ, {"LOOPSTER_PRESETS": str(self.pfile)})
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        super().tearDown()

    def values(self):
        return controls.read_overlay(self.loop)[0]["values"]

    def test_builtins_give_their_values(self):
        names = [n for n, _ in controls.list_presets()]
        for n in ("Balanced", "Economy", "Quality", "Night only", "Protect interactive"):
            self.assertIn(n, names)
        for name, want in controls.BUILTIN_PRESETS.items():
            if name == "Balanced":
                continue
            controls.apply_preset(self.loop, "Balanced", environ=self.env) if self.values() else None
            controls.apply_preset(self.loop, name, environ=self.env)
            got = self.values()
            for k, v in want.items():
                if v is None:
                    self.assertNotIn(k, got, name)
                else:
                    self.assertEqual(got[k], v, f"{name} {k}")

    def test_null_unsets_others_kept_overrides_untouched(self):
        ov, _ = controls.read_overlay(self.loop)
        controls.set_value(self.loop, "LOOPSTER_CEILING_RUNG", "opus-xhigh", environ=self.env)
        controls.set_value(self.loop, "PAUSE_SECONDS", "5", environ=self.env)
        ov, _ = controls.read_overlay(self.loop)
        ov["overrides"] = {"p": {"S001": "opus-high"}}
        controls._atomic_write(controls.overlay_path(self.loop), ov)
        controls.apply_preset(self.loop, "Quality", environ=self.env)
        v = self.values()
        self.assertNotIn("LOOPSTER_CEILING_RUNG", v)
        self.assertEqual(v["PAUSE_SECONDS"], "5")
        self.assertEqual(v["LOOPSTER_FLOOR_RUNG"], "opus-medium")
        self.assertEqual(controls.read_overlay(self.loop)[0]["overrides"], {"p": {"S001": "opus-high"}})
        e = log_lines(self.loop)[-1]
        self.assertEqual((e["kind"], e["key"]), ("preset", "Quality"))
        controls.undo(self.loop, environ=self.env)
        self.assertEqual(self.values(), {"LOOPSTER_CEILING_RUNG": "opus-xhigh", "PAUSE_SECONDS": "5"})

    def test_balanced_clears(self):
        controls.apply_preset(self.loop, "Economy", environ=self.env)
        controls.apply_preset(self.loop, "Balanced", environ=self.env)
        self.assertEqual(self.values(), {})

    def test_refused_on_ladder_without_rung(self):
        self.conf('LOOPSTER_LADDER="haiku-low sonnet-high opus-medium opus-xhigh fable-high"\n')
        with self.assertRaises(controls.ControlError):
            controls.apply_preset(self.loop, "Economy", environ=self.env)
        self.assertEqual(self.values(), {})

    def test_unknown_preset(self):
        with self.assertRaisesRegex(controls.ControlError, "no preset"):
            controls.apply_preset(self.loop, "Nope", environ=self.env)

    def test_owner_save_apply_delete(self):
        with self.assertRaisesRegex(controls.ControlError, "no values"):
            controls.save_preset(self.loop, "Mine")
        controls.set_value(self.loop, "PAUSE_SECONDS", "5", environ=self.env)
        controls.save_preset(self.loop, "Mine")
        data = json.loads(self.pfile.read_text(encoding="utf-8"))
        self.assertEqual(data, {"version": 1, "presets": {"Mine": {"PAUSE_SECONDS": "5"}}})
        self.assertIn(("Mine", "owner"), [(n, k) for n, k in controls.list_presets()])
        controls.reset(self.loop)
        controls.apply_preset(self.loop, "Mine", environ=self.env)
        self.assertEqual(self.values(), {"PAUSE_SECONDS": "5"})
        controls.delete_preset("Mine")
        self.assertEqual(json.loads(self.pfile.read_text(encoding="utf-8"))["presets"], {})
        with self.assertRaises(controls.ControlError):
            controls.delete_preset("Mine")

    def test_builtin_name_and_bad_name_refused(self):
        controls.set_value(self.loop, "PAUSE_SECONDS", "5", environ=self.env)
        for bad in ("Economy", "economy", "x/y", "", "a" * 41):
            with self.assertRaises(controls.ControlError, msg=bad):
                controls.save_preset(self.loop, bad)
        with self.assertRaises(controls.ControlError):
            controls.delete_preset("Quality")
        self.assertFalse(self.pfile.exists())

    def test_cli_preset(self):
        r = run_cli(self.loop, "preset", "list", env={"LOOPSTER_PRESETS": str(self.pfile)})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Night only", r.stdout)
        r = run_cli(self.loop, "preset", "apply", "Night only", env={"LOOPSTER_PRESETS": str(self.pfile)})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(run_cli(self.loop, "get", "LOOPSTER_RUN_WINDOWS").stdout.strip(), "daily 22:00-07:00")
        r = run_cli(self.loop, "preset", "save", "N2", env={"LOOPSTER_PRESETS": str(self.pfile)})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("N2", json.loads(self.pfile.read_text(encoding="utf-8"))["presets"])
        r = run_cli(self.loop, "preset", "delete", "N2", env={"LOOPSTER_PRESETS": str(self.pfile)})
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
