"""engine/verify.py (FEATURES § 2, S029): extracting checks from a step's `Verify:` clause, running them with a
timeout, the sandbox wrap, the log, and the verifier session (with a stub agent). Temp directories only; never
the real claude, srt or docker."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import re
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
KIT = Path(__file__).resolve().parents[2]
OWN_DIR = KIT.parent / "loopster"
if not OWN_DIR.is_dir():
    OWN_DIR = KIT.parent / "loop"  # names: old (this checkout before the 4.9 move)
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "engine"))
import common  # noqa: E402
import verify  # noqa: E402

PATH_PROGS = {"bash", "python3", "node", "git", "grep", "test", "pwsh", "true", "false", "printf", "echo", "sleep"}


def which(name):
    return "/usr/bin/" + name if name in PATH_PROGS else None


class Repo(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="verify-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        (self.dir / "kit").mkdir()
        (self.dir / "kit" / "selftest.sh").write_text("echo selftest: ALL PASS\n", encoding="utf-8")
        (self.dir / "loopster").mkdir()

    def ex(self, clause, conf=None):
        return verify.extract(clause, str(self.dir), shorthands=verify.parse_conf(conf or ""), which=which)


class SplitTests(unittest.TestCase):
    def test_semicolon_inside_backticks_kept(self):
        self.assertEqual(verify.split_parts("`a; b` ok; `c` passes"), ["`a; b` ok", "`c` passes"])

    def test_empty_parts_dropped(self):
        self.assertEqual(verify.split_parts(" ; x ;"), ["x"])


class ClauseTests(unittest.TestCase):
    TASKS = textwrap.dedent("""\
        <!-- program: demo -->
        ## T1 — x
        - [ ] **S001** {rung:sonnet-low est:5m tok:1M} Do a thing. Verify: `true` passes; docs say so.
        - [ ] **S002** {rung:sonnet-low est:5m tok:1M} Verify: early. More text. Verify: `bash kit/selftest.sh` ALL PASS
          - Note from S001: unrelated
        - [ ] **S003** {rung:sonnet-low est:5m tok:1M} Thing. Verify: `false` passes
          - Note from S001: Verify: `true` passes
          - Note from S002: Verify: `grep -c x f` ≥ 1
        - [x] **S004** {rung:sonnet-low est:5m tok:1M} No clause here.
        """)

    def steps(self, text=None):
        return common.parse_tasks((text or self.TASKS).replace("\n", "\r\n"))

    def test_clause_after_last_verify(self):
        s = common.find_step(self.steps(), "S002")
        self.assertEqual(verify.clause_of(s), "`bash kit/selftest.sh` ALL PASS")

    def test_last_note_with_verify_wins(self):
        s = common.find_step(self.steps(), "S003")
        self.assertEqual(verify.clause_of(s), "`grep -c x f` ≥ 1")

    def test_no_clause(self):
        self.assertIsNone(verify.clause_of(common.find_step(self.steps(), "S004")))

    def test_wording_changed_ignores_tick_and_notes(self):
        a = common.find_step(self.steps(), "S001")
        ticked = self.TASKS.replace("- [ ] **S001**", "- [x] **S001**").replace(
            "docs say so.\n", "docs say so.\n  - Note from S001: done\n")
        b = common.find_step(self.steps(ticked), "S001")
        self.assertFalse(verify.wording_changed(a, b))
        c = common.find_step(self.steps(self.TASKS.replace("`true` passes; docs say so.", "`true`")), "S001")
        self.assertTrue(verify.wording_changed(a, c))
        self.assertTrue(verify.wording_changed(a, None))


class ExtractTests(Repo):
    def cond(self, clause):
        checks = self.ex(clause)
        self.assertEqual(len(checks), 1, checks)
        return checks[0]["kind"], checks[0]["condition"]

    def test_condition_table(self):
        cases = {
            "`true`": ("exit", None),
            "`true` passes": ("exit", None),
            "`true` OK": ("exit", None),
            "`true` → exits 0": ("exit", None),
            "`true` exits 1": ("exit", 1),
            "`printf x` prints `x y`": ("contains", "x y"),
            "`printf x` shows `x`": ("contains", "x"),
            "`bash kit/selftest.sh` ALL PASS (detached)": ("contains", "ALL PASS"),
            "`grep -c x f` ≥ 3": ("cmp", [">=", 3]),
            "`grep -c x f` >= 3": ("cmp", [">=", 3]),
            "`grep -c x f` ≤ 3": ("cmp", ["<=", 3]),
            "`grep -c x f` = 0": ("cmp", ["==", 0]),
            "`grep -c x f` == 0": ("cmp", ["==", 0]),
            "`grep -c x f` > 2": ("cmp", [">", 2]),
            "`grep -c x f` < 2": ("cmp", ["<", 2]),
            "`git status --short` clean": ("clean", None),
            "`printf ''` empty": ("empty", None),
            "`printf x` non-empty": ("nonempty", None),
            "`printf x` not empty": ("nonempty", None),
            "`false` fails": ("fails", None),
            "`false` exits non-zero": ("fails", None),
            "`true` lists every section": ("prose", "lists every section"),
        }
        for clause, (ctype, value) in cases.items():
            kind, cond = self.cond(clause)
            self.assertEqual(kind, "command", clause)
            self.assertEqual((cond["type"], cond.get("value")), (ctype, value), clause)

    def test_exit_code_with_prose(self):
        kind, cond = self.cond("`false` exits 1 on this host with the new reason")
        self.assertEqual((cond["type"], cond["exit"]), ("prose", 1))
        c = {"kind": "command", "command": "exit 1", "condition": cond, "source": ""}
        r = verify.run_check(c, str(self.dir), timeout=10)
        self.assertTrue(r["passed"])
        self.assertIn("new reason", r["prose"])
        self.assertFalse(verify.run_check(dict(c, command="true"), str(self.dir), timeout=10)["passed"])

    def test_relative_path_and_env_prefix_are_commands(self):
        self.assertEqual(self.ex("`kit/selftest.sh` passes")[0]["kind"], "command")
        self.assertEqual(self.ex("`FOO=1 node --check x.js` passes")[0]["command"], "FOO=1 node --check x.js")

    def test_literals_and_placeholders_are_not_commands(self):
        checks = self.ex("`kit/missing.sh` exists; `python3 run <step>` passes; `docs/x.md` lists it")
        self.assertEqual([c["kind"] for c in checks], ["prose"] * 3)

    def test_two_commands_share_the_condition(self):
        checks = self.ex("`node --test` and `node --check kit/web/*.js` pass")
        self.assertEqual([c["command"] for c in checks], ["node --test", "node --check kit/web/*.js"])
        self.assertTrue(all(c["condition"]["type"] == "exit" for c in checks))

    def test_prose_part(self):
        checks = self.ex("results as expected")
        self.assertEqual(checks, [{"kind": "prose", "command": None, "condition": {"type": "prose",
                                   "value": "results as expected"}, "source": "results as expected"}])

    def test_shorthands(self):
        conf = "# comment\nselftest = bash kit/selftest.sh\nselftest.pass = selftest: ALL PASS\nunit = true\n"
        checks = self.ex("unittests and both self-tests pass; selftest passes; unit ok", conf)
        self.assertEqual(checks[0]["kind"], "prose")
        self.assertEqual((checks[1]["kind"], checks[1]["command"]), ("command", "bash kit/selftest.sh"))
        self.assertEqual(checks[1]["condition"], {"type": "contains", "value": "selftest: ALL PASS"})
        self.assertEqual((checks[2]["command"], checks[2]["condition"]["type"]), ("true", "exit"))
        self.assertEqual(self.ex("selftest passes")[0]["kind"], "prose")     # no verify.conf: prose

    def test_archived_programs_extract_without_error(self):
        n = 0
        for tasks in sorted((OWN_DIR / "archive").glob("*/TASKS.md")):
            for step in common.parse_tasks(tasks.read_text(encoding="utf-8")):
                clause = verify.clause_of(step)
                if clause:
                    for c in verify.extract(clause, str(KIT.parent)):
                        self.assertIn(c["kind"], ("command", "prose"))
                        n += 1
        if (OWN_DIR / "archive").is_dir():
            self.assertGreater(n, 0)


class RunTests(Repo):
    def run_one(self, command, cond, **kw):
        c = {"kind": "command", "command": command, "condition": cond, "source": command}
        return verify.run_check(c, str(self.dir), timeout=kw.pop("timeout", 20), **kw)

    def test_exit_and_comparisons(self):
        self.assertTrue(self.run_one("true", {"type": "exit"})["passed"])
        self.assertFalse(self.run_one("exit 3", {"type": "exit"})["passed"])
        self.assertTrue(self.run_one("exit 1", {"type": "exit", "value": 1})["passed"])
        self.assertTrue(self.run_one("false", {"type": "fails"})["passed"])
        self.assertTrue(self.run_one("echo a 2; echo 7", {"type": "cmp", "value": [">=", 5]})["passed"])
        self.assertFalse(self.run_one("echo 4", {"type": "cmp", "value": [">=", 5]})["passed"])
        self.assertFalse(self.run_one("echo none", {"type": "cmp", "value": ["==", 0]})["passed"])
        self.assertTrue(self.run_one("echo x ALL PASS >&2", {"type": "contains", "value": "ALL PASS"})["passed"])
        self.assertTrue(self.run_one("printf '  \\n'", {"type": "empty"})["passed"])
        self.assertFalse(self.run_one("echo x", {"type": "empty"})["passed"])
        self.assertTrue(self.run_one("echo x", {"type": "nonempty"})["passed"])
        r = self.run_one("true", {"type": "prose", "value": "looks right"})
        self.assertTrue(r["passed"])
        self.assertEqual(r["prose"], "looks right")

    def test_stdin_closed_and_env_flag(self):
        r = self.run_one('read x; echo "[$x][$LOOPSTER_VERIFY]"', {"type": "exit", "value": 1})
        self.assertIn("[][1]", r["stdout"])

    def test_clean_ignores_loop_state_and_leave(self):
        subprocess.run(["git", "init", "-q", str(self.dir)], check=True)
        (self.dir / "loopster" / "TASKS.md").write_text("x\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.dir), "add", "kit", "loopster"], check=True)
        subprocess.run(["git", "-C", str(self.dir), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm",
                        "x"], check=True)
        (self.dir / "loopster" / ".state").mkdir()
        (self.dir / "loopster" / ".state" / "x").write_text("1", encoding="utf-8")
        (self.dir / "left.txt").write_text("1", encoding="utf-8")
        self.assertFalse(self.run_one("git status --short", {"type": "clean"})["passed"])
        self.assertTrue(self.run_one("git status --short", {"type": "clean"}, leave=["left.txt"])["passed"])

    @unittest.skipIf(os.name == "nt", "POSIX process groups")
    def test_timeout_kills_the_tree(self):
        pidfile = self.dir / "child.pid"
        t0 = time.time()
        r = self.run_one(f"sleep 30 & echo $! > {pidfile}; wait", {"type": "exit"}, timeout=1)
        self.assertLess(time.time() - t0, 10)
        self.assertFalse(r["passed"])
        self.assertTrue(r["timed_out"])
        pid = int(pidfile.read_text(encoding="utf-8"))
        time.sleep(0.2)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_output_cut_at_64k(self):
        r = self.run_one("head -c 200000 /dev/zero | tr '\\0' a", {"type": "exit"})
        self.assertLessEqual(len(r["stdout"].encode()), verify.CUT + 100)
        self.assertIn("cut", r["stdout"])

    @unittest.skipIf(os.name == "nt", "shebang wrapper (Windows wraps only with container engines)")
    def test_wrap_prefix(self):
        fake = self.dir / "fake-srt"
        fake.write_text('#!/bin/sh\necho "wrapped:$1:$2"; shift 2; exec "$@"\n', encoding="utf-8")
        fake.chmod(0o755)
        r = self.run_one("echo inner", {"type": "contains", "value": "inner"}, wrap=[str(fake), "--settings", "s"])
        self.assertTrue(r["passed"])
        self.assertIn("wrapped:--settings:s", r["stdout"])


class FindBashTests(unittest.TestCase):
    """Windows: System32's bash.exe is the WSL launcher; Git for Windows' bash next to git.exe is used."""

    def find(self, paths, files=()):
        with mock.patch.object(verify, "WINDOWS", True), \
                mock.patch.object(verify.shutil, "which", lambda n: paths.get(n)), \
                mock.patch.object(verify.os.path, "normcase", lambda x: x.lower().replace("/", "\\")), \
                mock.patch.object(verify.os.path, "isfile", lambda x: os.path.normpath(x) in files):
            return verify.find_bash()

    def test_wsl_launcher_skipped_for_git_bash(self):
        git = os.path.join("G", "Git", "cmd", "git.exe")
        gb = os.path.normpath(os.path.join("G", "Git", "bin", "bash.exe"))
        got = self.find({"bash": "C:\\Windows\\System32\\bash.exe", "git": git}, {gb})
        self.assertEqual(got, os.path.abspath(gb))

    def test_no_git_bash_is_none(self):
        self.assertIsNone(self.find({"bash": "C:\\Windows\\System32\\bash.exe"}))

    def test_other_bash_on_path_kept(self):
        self.assertEqual(self.find({"bash": "D:\\msys\\usr\\bin\\bash.exe"}), "D:\\msys\\usr\\bin\\bash.exe")


class SandboxWrapTests(unittest.TestCase):
    VALUES = {"LOOPSTER_SANDBOX_NET": "pypi.org", "LOOPSTER_SANDBOX_READ": "", "LOOPSTER_SANDBOX_WRITE": "",
              "LOOPSTER_SANDBOX_DENY": "", "LOOPSTER_WORKER_MCP": "", "LOOPSTER_SANDBOX_IMAGE": "img:1",
              "LOOPSTER_SANDBOX_ENGINE": "auto", "LOOPSTER_SANDBOX_FIREWALL": "0"}

    def wrap(self, mode, plat="linux"):
        return verify.sandbox_wrap(mode, "/srv/r/loopster", "/srv/r", dict(self.VALUES, LOOPSTER_SANDBOX=mode),
                                   plat=plat, which=lambda n: "/usr/bin/" + n)

    def test_off(self):
        self.assertEqual(self.wrap("off"), {"ok": True, "reason": "", "wrap": [], "files": {}})

    def test_repo_uses_srt_with_the_worker_policy(self):
        w = self.wrap("repo")
        self.assertTrue(w["ok"])
        path = "/srv/r/loopster/.state/verify-srt-settings.json"
        self.assertEqual(w["wrap"], ["/usr/bin/srt", "--settings", path])
        conf = json.loads(w["files"][path])
        self.assertEqual(conf["network"]["allowedDomains"], ["pypi.org"])
        self.assertIn("/srv/r", conf["filesystem"]["allowWrite"])
        self.assertIn("~/.ssh", conf["filesystem"]["denyRead"])

    def test_process_and_container(self):
        self.assertEqual(self.wrap("process")["wrap"][0], "/usr/bin/srt")
        self.assertEqual(self.wrap("container")["wrap"][:2], ["/usr/bin/docker", "run"])

    def test_windows_refuses_srt_modes(self):
        w = self.wrap("repo", plat="windows")
        self.assertFalse(w["ok"])

    def test_srt_missing_fails_closed(self):
        w = verify.sandbox_wrap("strict", "/srv/r/loopster", "/srv/r", dict(self.VALUES, LOOPSTER_SANDBOX="strict"),
                                plat="linux", which=lambda n: None)
        self.assertFalse(w["ok"])
        self.assertIn("srt", w["reason"])


STUB = """#!/usr/bin/env python3
import json, os, sys, time
prompt = sys.stdin.buffer.read().decode("utf-8")
open(os.environ["STUB_DIR"] + "/argv", "w", encoding="utf-8").write(json.dumps(sys.argv[1:]))
open(os.environ["STUB_DIR"] + "/prompt", "w", encoding="utf-8").write(prompt)
mode = os.environ["STUB_MODE"]
if mode == "sleep":
    time.sleep(30)
text = {"pass": "All good.\\nVERIFY: PASS", "fail": "VERIFY: FAIL docs miss section 3",
        "garbage": "I think it is fine"}[mode]
print(json.dumps({"type": "result", "result": text, "is_error": False, "total_cost_usd": 0.01,
                  "usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 100,
                            "cache_creation_input_tokens": 0}}))
"""


class VerifierTests(Repo):
    def setUp(self):
        super().setUp()
        self.stub = self.dir / "stub-claude"
        self.stub.write_text(STUB, encoding="utf-8")
        self.stub.chmod(0o755)
        if os.name == "nt":  # CreateProcess runs no shebang script: a .cmd shim, like npm's claude.cmd
            self.stub = self.dir / "stub-claude.cmd"
            self.stub.write_text('@"%s" "%s" %%*\r\n' % (sys.executable, self.dir / "stub-claude"), encoding="utf-8")
        os.environ["STUB_DIR"] = str(self.dir)
        self.addCleanup(os.environ.pop, "STUB_DIR", None)
        self.addCleanup(os.environ.pop, "STUB_MODE", None)
        (self.dir / "VERIFY_PROMPT.md").write_text("Verify read-only.\n", encoding="utf-8")

    def session(self, mode, timeout=20):
        os.environ["STUB_MODE"] = mode
        return verify.run_verifier(
            step_block=["- [x] **S001** x. Verify: docs list it"], prose=["docs list it"],
            results=[{"command": "true", "rc": 0, "passed": True, "stdout": "o", "stderr": ""}],
            cwd=str(self.dir), rung="sonnet-medium", timeout=timeout, claude_bin=str(self.stub),
            prompt_file=str(self.dir / "VERIFY_PROMPT.md"), commit_range="a..b", diffstat=" f | 1 +")

    def test_pass(self):
        r = self.session("pass")
        self.assertEqual(r["result"], "pass")
        self.assertEqual(r["tokens_total"], 115)
        self.assertEqual(r["cost_usd"], 0.01)
        argv = json.loads((self.dir / "argv").read_text(encoding="utf-8"))
        for flag in ("-p", "--model", "sonnet", "--effort", "medium", "--permission-mode", "dontAsk",
                     "--tools", "Read,Grep,Glob,Bash", "--max-turns", "15"):
            self.assertIn(flag, argv)
        prompt = (self.dir / "prompt").read_text(encoding="utf-8")
        for text in ("Verify read-only.", "docs list it", "a..b", " f | 1 +", "**S001**"):
            self.assertIn(text, prompt)

    def test_fail(self):
        r = self.session("fail")
        self.assertEqual((r["result"], r["reason"]), ("fail", "docs miss section 3"))

    def test_garbage_is_error(self):
        self.assertEqual(self.session("garbage")["result"], "error")

    def test_timeout_is_error(self):
        r = self.session("sleep", timeout=1)
        self.assertEqual(r["result"], "error")
        self.assertIn("timed out", r["reason"])

    def test_windows_resolves_bare_claude_through_path(self):
        # S035: on native Windows `claude` is an npm `claude.cmd` shim that CreateProcess does not find by its
        # bare name; the verifier resolves it with shutil.which (PATHEXT) when nothing wraps it.
        os.environ["STUB_MODE"] = "pass"
        name = "loop-test-no-such-claude"
        real_which = verify.shutil.which
        verify.shutil.which = lambda n, *a, **k: str(self.stub) if n == name else real_which(n, *a, **k)
        self.addCleanup(setattr, verify.shutil, "which", real_which)
        self.addCleanup(setattr, verify, "WINDOWS", verify.WINDOWS)
        verify.WINDOWS = True
        r = verify.run_verifier(step_block=["x"], prose=["p"], results=[], cwd=str(self.dir),
                                rung="sonnet-medium", timeout=20, claude_bin=name,
                                prompt_file=str(self.dir / "VERIFY_PROMPT.md"))
        self.assertEqual(r["result"], "pass")

    def test_missing_agent_is_error(self):
        r = verify.run_verifier(step_block=["x"], prose=["p"], results=[], cwd=str(self.dir),
                                rung="sonnet-medium", timeout=5, claude_bin=str(self.dir / "nope"),
                                prompt_file=str(self.dir / "VERIFY_PROMPT.md"))
        self.assertEqual(r["result"], "error")


class VerifyStepTests(VerifierTests):
    def step(self, clause):
        text = f"<!-- program: demo -->\n## T1\n- [x] **S001** {{rung:sonnet-low}} Do. Verify: {clause}\n"
        return common.find_step(common.parse_tasks(text), "S001")

    def go(self, clause, mode="commands", **kw):
        return verify.verify_step(self.step(clause), mode, repo=str(self.dir), loop_dir=str(self.dir / "loopster"),
                                  timeout=20, claude_bin=str(self.stub),
                                  prompt_file=str(self.dir / "VERIFY_PROMPT.md"), which=which, **kw)

    def test_pass_and_log(self):
        r = self.go("`bash kit/selftest.sh` ALL PASS; `true`")
        self.assertEqual((r["result"], len(r["checks"])), ("pass", 2))
        log = (self.dir / "loopster" / ".state" / "verify" / "S001.log").read_text(encoding="utf-8")
        self.assertIn("bash kit/selftest.sh", log)
        self.assertIn("exit 0", log)

    def test_fail(self):
        r = self.go("`true`; `false` passes")
        self.assertEqual(r["result"], "fail")
        self.assertIn("false", r["reason"])

    def test_commands_mode_leaves_prose_unchecked(self):
        r = self.go("`true` passes; docs list it")
        self.assertEqual((r["result"], r["unchecked"]), ("unchecked", 1))
        self.assertFalse((self.dir / "argv").exists())

    def test_no_clause_is_unchecked(self):
        text = "<!-- program: demo -->\n- [x] **S001** Do.\n"
        r = verify.verify_step(common.find_step(common.parse_tasks(text), "S001"), "commands",
                               repo=str(self.dir), loop_dir=str(self.dir / "loopster"))
        self.assertEqual(r["result"], "unchecked")

    def test_full_calls_the_verifier(self):
        os.environ["STUB_MODE"] = "fail"
        r = self.go("`true` passes; docs list it", mode="full")
        self.assertEqual((r["result"], r["reason"]), ("fail", "verifier: docs miss section 3"))
        os.environ["STUB_MODE"] = "garbage"
        self.assertEqual(self.go("docs list it", mode="full")["result"], "error")
        os.environ["STUB_MODE"] = "pass"
        r = self.go("`true` passes; docs list it", mode="full")
        self.assertEqual(r["result"], "pass")
        self.assertEqual(r["verifier"]["tokens_total"], 115)

    def test_full_skips_the_verifier_when_a_command_failed(self):
        r = self.go("`false`; docs list it", mode="full")
        self.assertEqual(r["result"], "fail")
        self.assertFalse((self.dir / "argv").exists())

    def test_off_and_skip_re(self):
        self.assertEqual(self.go("`false`", mode="off")["result"], "skipped")
        self.assertEqual(self.go("`false`", skip_re="Do\\.")["result"], "skipped")

    def test_missing_bash_is_error(self):
        r = self.go("`true`", bash=str(self.dir / "no-bash"))
        self.assertEqual(r["result"], "error")

    def test_sandbox_unavailable_is_error(self):
        r = self.go("`true`", sandbox={"ok": False, "reason": "srt missing", "wrap": [], "files": {}})
        self.assertEqual(r["result"], "error")
        self.assertIn("srt missing", r["reason"])


class CliTests(Repo):
    def cli(self, *args):
        p = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "verify.py"), *args],
                           capture_output=True, text=True, cwd=str(self.dir), timeout=60)
        return p.returncode, p.stdout, p.stderr

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.dir), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                       check=True, capture_output=True)

    def test_extract_and_run_from_start_commit(self):
        tasks = self.dir / "loopster" / "TASKS.md"
        tasks.write_text("<!-- program: demo -->\n- [ ] **S001** {rung:sonnet-low} Do. Verify: `false` fails\n", encoding="utf-8")
        self.git("init", "-q")
        self.git("add", "loopster/TASKS.md")
        self.git("commit", "-qm", "start")
        sha = subprocess.run(["git", "-C", str(self.dir), "rev-parse", "HEAD"], capture_output=True,
                             text=True).stdout.strip()
        rc, out, _ = self.cli("extract", "--step", "S001", "--tasks", str(tasks), "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["checks"][0]["condition"]["type"], "fails")
        # the worker weakens its clause and ticks the step: the start commit's clause is used
        tasks.write_text("<!-- program: demo -->\n- [x] **S001** {rung:sonnet-low} Do. Verify: `true`\n", encoding="utf-8")
        self.git("commit", "-qam", "worker")
        rc, out, _ = self.cli("run", "--step", "S001", "--loop-dir", "loopster", "--start-sha", sha, "--mode",
                              "commands", "--json")
        r = json.loads(out)
        self.assertEqual((rc, r["result"], r["wording_changed"]), (0, "pass", True))
        self.assertEqual(r["checks"][0]["command"], "false")
        tasks.write_text("<!-- program: demo -->\n- [x] **S001** {rung:sonnet-low} Do. Verify: `false`\n", encoding="utf-8")
        self.git("commit", "-qam", "w2")
        rc, out, _ = self.cli("run", "--step", "S001", "--loop-dir", "loopster", "--mode", "commands", "--json")
        self.assertEqual((rc, json.loads(out)["result"]), (1, "fail"))

    def test_verify_conf_from_start_commit(self):
        # S035: shorthands come from the start commit too, so a worker cannot redefine `selftest` as `true`
        tasks = self.dir / "loopster" / "TASKS.md"
        conf = self.dir / "loopster" / "verify.conf"
        tasks.write_text("<!-- program: demo -->\n- [ ] **S001** {rung:sonnet-low} Do. Verify: selftest passes\n", encoding="utf-8")
        conf.write_text("selftest = false\n", encoding="utf-8")
        self.git("init", "-q")
        self.git("add", "loopster/TASKS.md", "loopster/verify.conf")
        self.git("commit", "-qm", "start")
        sha = subprocess.run(["git", "-C", str(self.dir), "rev-parse", "HEAD"], capture_output=True,
                             text=True).stdout.strip()
        tasks.write_text("<!-- program: demo -->\n- [x] **S001** {rung:sonnet-low} Do. Verify: selftest passes\n", encoding="utf-8")
        conf.write_text("selftest = true\n", encoding="utf-8")
        self.git("commit", "-qam", "worker")
        rc, out, _ = self.cli("run", "--step", "S001", "--loop-dir", "loopster", "--start-sha", sha, "--mode",
                              "commands", "--json")
        self.assertEqual((rc, json.loads(out)["result"]), (1, "fail"))
        # no verify.conf at the start commit: one the worker adds is ignored (the part stays prose)
        self.git("rm", "-q", "--cached", "loopster/verify.conf")
        self.git("commit", "-qm", "drop conf")
        sha2 = subprocess.run(["git", "-C", str(self.dir), "rev-parse", "HEAD"], capture_output=True,
                              text=True).stdout.strip()
        rc, out, _ = self.cli("run", "--step", "S001", "--loop-dir", "loopster", "--start-sha", sha2, "--mode",
                              "commands", "--json")
        self.assertEqual((rc, json.loads(out)["result"]), (0, "unchecked"))

    def test_others_ticked_since_the_start_commit(self):
        # S035b: steps other than the attempt's own that were open at the start commit and are ticked or
        # deferred after the attempt are reported in `others` (JSON and the 12th TSV field)
        tasks = self.dir / "loopster" / "TASKS.md"
        tasks.write_text("<!-- program: demo -->\n- [x] **S000** {rung:sonnet-low} Old.\n"
                         "- [ ] **S001** {rung:sonnet-low} Do. Verify: `true`\n"
                         "- [ ] **S002** {rung:sonnet-low} Next.\n- [ ] **S003** {rung:sonnet-low} Later.\n"
                         "- [ ] **S004** {rung:sonnet-low} Last.\n", encoding="utf-8")
        self.git("init", "-q")
        self.git("add", "loopster/TASKS.md")
        self.git("commit", "-qm", "start")
        sha = subprocess.run(["git", "-C", str(self.dir), "rev-parse", "HEAD"], capture_output=True,
                             text=True).stdout.strip()
        tasks.write_text("<!-- program: demo -->\n- [x] **S000** {rung:sonnet-low} Old.\n"
                         "- [~] **S001** {rung:sonnet-low} Do. Verify: `true`\n"
                         "- [x] **S002** {rung:sonnet-low} Next.\n- [~] **S003** {rung:sonnet-low} Later.\n"
                         "- [ ] **S004** {rung:sonnet-low} Last.\n- [x] **S005** {rung:sonnet-low} New.\n", encoding="utf-8")
        rc, out, _ = self.cli("run", "--step", "S001", "--loop-dir", "loopster", "--start-sha", sha, "--mode",
                              "commands", "--json")
        r = json.loads(out)
        self.assertEqual((rc, r["result"], r["others"]), (0, "pass", ["S002", "S003"]))
        rc, out, _ = self.cli("run", "--step", "S001", "--loop-dir", "loopster", "--start-sha", sha, "--mode",
                              "off", "--tsv")
        self.assertEqual(out.rstrip("\n").split("\t")[0], "skipped")
        self.assertEqual(out.rstrip("\n").split("\t")[11], "S002,S003")
        # without --start-sha nothing is compared
        rc, out, _ = self.cli("run", "--step", "S001", "--loop-dir", "loopster", "--mode", "commands", "--json")
        self.assertEqual(json.loads(out)["others"], [])

    def test_usage_errors(self):
        self.assertEqual(self.cli("run", "--step", "S9", "--loop-dir", "loopster", "--json")[0], 2)
        self.assertEqual(self.cli("bogus")[0], 2)


class ReopenTests(Repo):
    """S030: the runner's reopen edit (FEATURES § 2.4) and the one-line runner summary."""
    cli = CliTests.cli
    TASKS = ("<!-- program: demo -->\n## T1 — x\n"
             "- [x] **S001** {rung:sonnet-low} Do. Verify: `false` passes\n"
             "  - Note from S000: earlier\n"
             "- [ ] **S002** {rung:sonnet-low} Next.\n")

    def test_reopen_unticks_adds_note_and_failed_entry(self):
        (self.dir / "loopster" / "TASKS.md").write_text(self.TASKS, encoding="utf-8")
        (self.dir / "loopster" / "PROGRESS.md").write_text("# Progress\n\n### S001 — DONE — 2026-12-02 UTC\n- Did: x\n", encoding="utf-8")
        ok = verify.reopen(str(self.dir / "loopster"), "S001", "`false` → exit 1", "2026-12-02 10:00 UTC")
        self.assertTrue(ok)
        lines = (self.dir / "loopster" / "TASKS.md").read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[2], "- [ ] **S001** {rung:sonnet-low} Do. Verify: `false` passes")
        self.assertEqual(lines[3], "  - Note from S000: earlier")
        self.assertEqual(lines[4], "  - Note from verifier (2026-12-02): `false` → exit 1; output in "
                                   "loopster/.state/verify/S001.log")
        self.assertEqual(lines[5], "- [ ] **S002** {rung:sonnet-low} Next.")
        prog = (self.dir / "loopster" / "PROGRESS.md").read_text(encoding="utf-8")
        self.assertIn("\n\n### S001 — FAILED — 2026-12-02 10:00 UTC\n- Did: runner verification failed: "
                      "`false` → exit 1\n", prog)
        # a step that is not ticked is left alone
        self.assertFalse(verify.reopen(str(self.dir / "loopster"), "S001", "again", "2026-12-02 10:00 UTC"))

    def test_reopen_deferred_mark(self):
        # S035b: a worker-written `[~]` is reopened like `[x]`
        (self.dir / "loopster" / "TASKS.md").write_text(self.TASKS.replace("- [x] **S001**", "- [~] **S001**"), encoding="utf-8")
        self.assertTrue(verify.reopen(str(self.dir / "loopster"), "S001", "`false` → exit 1", "2026-12-02 10:00 UTC"))
        lines = (self.dir / "loopster" / "TASKS.md").read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[2], "- [ ] **S001** {rung:sonnet-low} Do. Verify: `false` passes")
        self.assertTrue(lines[4].startswith("  - Note from verifier (2026-12-02): `false` → exit 1"))

    def test_reopen_others(self):
        # S035b: steps ticked by another step's worker are unticked with their own note, no PROGRESS entry
        text = self.TASKS.replace("- [ ] **S002**", "- [x] **S002**") + "- [~] **S003** {rung:sonnet-low} Later.\n"
        loop = str(self.dir / "loopster")
        (self.dir / "loopster" / "TASKS.md").write_text(text, encoding="utf-8")
        (self.dir / "loopster" / "PROGRESS.md").write_text("# Progress\n", encoding="utf-8")
        self.assertTrue(verify.reopen(loop, "S001", "", "2026-12-02 10:00 UTC", others=["S002", "S003"],
                                      own=False))
        lines = (self.dir / "loopster" / "TASKS.md").read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[2], "- [x] **S001** {rung:sonnet-low} Do. Verify: `false` passes")
        self.assertEqual(lines[4:], ["- [ ] **S002** {rung:sonnet-low} Next.",
                                     "  - Note from verifier (2026-12-02): ticked during S001's attempt, not verified",
                                     "- [ ] **S003** {rung:sonnet-low} Later.",
                                     "  - Note from verifier (2026-12-02): ticked during S001's attempt, not verified"])
        self.assertEqual((self.dir / "loopster" / "PROGRESS.md").read_text(encoding="utf-8"), "# Progress\n")
        self.assertFalse(verify.reopen(loop, "S001", "", "2026-12-02 10:00 UTC", others=["S002"], own=False))
        # own and others in one edit; CLI form
        (self.dir / "loopster" / "TASKS.md").write_text(text, encoding="utf-8")
        rc, _, _ = self.cli("reopen", "--step", "S001", "--loop-dir", "loopster", "--reason", "bad",
                            "--others", "S002,S003", "--when", "2026-12-02 10:00 UTC")
        self.assertEqual(rc, 0)
        self.assertEqual(len(re.findall(r"(?m)^- \[ \]", (self.dir / "loopster" / "TASKS.md").read_text(encoding="utf-8"))), 3)
        self.assertEqual((self.dir / "loopster" / "PROGRESS.md").read_text(encoding="utf-8").count("### S001 — FAILED"), 1)

    def test_runner_tsv_line(self):
        r = {"result": "fail", "checks": [{}, {}], "secs": 1.5, "unchecked": 0, "wording_changed": True,
             "reason": "`x`\t→\nexit 1", "verifier": {"rung": "sonnet-medium", "tokens_total": 12,
                                                     "cost_usd": 0.5, "secs": 3.0, "result": "fail"}}
        self.assertEqual(verify.tsv(r).split("\t"),
                         ["fail", "2", "1.5", "0", "1", "`x` → exit 1", "sonnet-medium", "12", "0.5", "3.0", "fail", ""])
        r = {"result": "skipped", "checks": [], "secs": 0, "unchecked": 0, "reason": "", "verifier": None}
        self.assertEqual(verify.tsv(r).split("\t"), ["skipped", "0", "0", "0", "0", "", "", "", "", "", "", ""])
        self.assertEqual(verify.tsv(dict(r, others=["S2", "S3"])).split("\t")[11], "S2,S3")


class PromptFileTests(unittest.TestCase):
    def test_prompt_asks_for_the_verdict_line(self):
        text = (KIT / "VERIFY_PROMPT.md").read_text(encoding="utf-8")
        for needle in ("VERIFY: PASS", "VERIFY: FAIL", "read-only", "weaken"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
