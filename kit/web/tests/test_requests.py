"""Tests for the request queue of kit/controls.py (S005): request files, apply, locks, task actions.

Every test builds a fixture platform in a temporary directory (a git repo with the kit installed by
kit/install.sh and a small program installed by its loop/new_program.sh). No real platform is touched.
"""
import json
import os
import unittest

if os.name == "nt":  # kit/install.sh fixtures, fcntl locks: POSIX only (Windows: kit/win/tests)
    raise unittest.SkipTest("POSIX only")
import atexit  # noqa: E402
import fcntl  # noqa: E402
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT))
import controls  # noqa: E402

STEPS = """# Loop tasks — demo

## Context loading

- `cat loop/RULES.md`.

## T1 — first

- [ ] **S001** {rung:sonnet-high est:5m tok:1M} one. Verify: true
- [ ] **S002** {rung:opus-medium est:5m tok:1M} two. Verify: true
  - Note from S001: keep this note.
- [ ] **S003** {rung:opus-medium est:5m tok:1M} three. Verify: true

## T2 — second

- [ ] **S004** {rung:opus-high est:5m tok:1M} four. Verify: true
"""

STEP_LINE = re.compile(r"^- \[.\] \*\*(S[0-9a-z]+)\*\* (.*)$")


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from slowmark import slow  # noqa: E402  (run.py skips it unless --all or --slow)


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def step_texts(text):
    """{id: text after the checkbox and id} — the part a request must never change."""
    return {m.group(1): m.group(2) for m in map(STEP_LINE.match, text.splitlines()) if m}


_TEMPLATE = {}  # one installed platform per process; every test copies it (install.sh once, not per test)


def installed_platform():
    """A git repository with the kit installed and the `demo` program (STEPS) running; built once per process.
    An installed platform holds no absolute path, so a copy of it is a platform of its own."""
    if "repo" not in _TEMPLATE:
        base = Path(tempfile.mkdtemp(prefix="loopreq-template."))
        atexit.register(shutil.rmtree, base, True)
        repo = base / "plat"
        repo.mkdir()
        env = dict(os.environ, HOME=str(base / "home"), GIT_CONFIG_NOSYSTEM="1")
        for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "selftest@example.invalid"],
                    ["git", "config", "user.name", "selftest"]):
            subprocess.run(cmd, cwd=repo, check=True, env=env)
        (repo / "f").write_text("x\n", encoding="utf-8")
        subprocess.run(["git", "add", "f"], cwd=repo, check=True, env=env)
        subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True, env=env)
        subprocess.run([str(KIT / "install.sh"), str(repo)], check=True, env=env, capture_output=True)
        steps = base / "steps.md"
        steps.write_text(STEPS, encoding="utf-8")
        subprocess.run([str(repo / "loop" / "new_program.sh"), "demo", str(steps), "--no-start"],
                       check=True, env=env, capture_output=True, cwd=repo)
        _TEMPLATE["repo"] = repo
    return _TEMPLATE["repo"]


class Fixture(unittest.TestCase):
    def setUp(self):
        template = installed_platform()
        self.tmp = Path(tempfile.mkdtemp(prefix="loopreq."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "plat"
        shutil.copytree(template, self.repo, symlinks=True)
        env = dict(os.environ, HOME=str(self.tmp / "home"), GIT_CONFIG_NOSYSTEM="1")
        self.env = env
        self.loop = self.repo / "loop"
        self.tasks = self.loop / "TASKS.md"
        self.head0 = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(git(self.repo, "status", "--short"), "")

    def request(self, action, **args):
        return controls.make_request(self.loop, action, args, source="cli")

    def apply(self, **kw):
        return controls.apply_requests(self.loop, **kw)

    def pending(self):
        return sorted(p.name for p in (self.loop / ".state" / "requests").glob("*.json"))

    def assert_clean_owner_commit(self, action, paths=("loop/TASKS.md",)):
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"), f"chore(loop): owner {action} via cli")
        changed = git(self.repo, "diff", "--name-only", "HEAD~1", "HEAD").split()
        self.assertEqual(sorted(changed), sorted(paths))
        self.assertEqual(git(self.repo, "status", "--short"), "")


class RequestFileTests(Fixture):
    def test_shape_and_order(self):
        a = self.request("note", step="S002", text="first")
        b = self.request("note", context=True, text="second")
        names = self.pending()
        self.assertEqual(names, [a["id"] + ".json", b["id"] + ".json"])
        self.assertRegex(a["id"], r"^[0-9]{8}T[0-9]{6}\.[0-9]{6}-[0-9a-f]{6}$")
        data = json.loads((self.loop / ".state" / "requests" / names[0]).read_text(encoding="utf-8"))
        for k in ("id", "action", "args", "source", "actor", "created", "program"):
            self.assertIn(k, data)
        self.assertEqual(data["program"], "demo")
        self.assertEqual(data["action"], "note")
        log = controls.read_log(self.loop)
        self.assertEqual([e["kind"] for e in log], ["request", "request"])
        res = self.apply()
        self.assertEqual(res["applied"], 2)
        applied = [e["id"] for e in controls.read_log(self.loop) if e["kind"] == "apply"]
        self.assertEqual(applied, [a["id"], b["id"]])

    def test_bad_request_refused_and_logged(self):
        for action, args in (("note", {"step": "S999", "text": "x"}), ("note", {"step": "S002", "text": ""}),
                             ("note", {"step": "S002", "text": "# heading"}),
                             ("note", {"step": "S002", "text": "a <!-- b"}),
                             ("note", {"step": "S002", "text": "x" * 1001}),
                             ("note", {"step": "bad id", "text": "x"}),
                             ("bogus", {})):
            with self.assertRaises(controls.ControlError, msg=f"{action} {args}"):
                self.request(action, **args)
        self.assertEqual(self.pending(), [])
        self.assertTrue(all(e["result"].startswith("rejected") for e in controls.read_log(self.loop)))

    def test_cancel(self):
        r = self.request("note", step="S002", text="never")
        controls.cancel_request(self.loop, r["id"])
        self.assertEqual(self.pending(), [])
        failed = json.loads((self.loop / ".state" / "requests" / "failed" / (r["id"] + ".json")).read_text(encoding="utf-8"))
        self.assertEqual(failed["reason"], "cancelled by owner")
        with self.assertRaises(controls.ControlError):
            controls.cancel_request(self.loop, r["id"])
        self.assertEqual(self.apply()["applied"], 0)
        self.assertNotIn("never", self.tasks.read_text(encoding="utf-8"))


class ApplyTests(Fixture):
    def test_note_under_step(self):
        before = step_texts(self.tasks.read_text(encoding="utf-8"))
        self.request("note", step="S002", text="  owner   says\thi  ")
        res = self.apply()
        self.assertEqual((res["applied"], res["failed"], res["pending"]), (1, 0, 0))
        lines = self.tasks.read_text(encoding="utf-8").splitlines()
        i = lines.index("  - Note from S001: keep this note.")
        self.assertRegex(lines[i + 1], r"^  - Note from owner \(\d{4}-\d{2}-\d{2}\): owner says hi$")
        self.assertTrue(lines[i + 2].startswith("- [ ] **S003**"))
        self.assertEqual(step_texts(self.tasks.read_text(encoding="utf-8")), before)
        self.assert_clean_owner_commit("note")
        done = list((self.loop / ".state" / "requests" / "done").glob("*.json"))
        self.assertEqual(len(done), 1)
        d = json.loads(done[0].read_text(encoding="utf-8"))
        self.assertEqual(d["result"], "ok")
        self.assertEqual(d["commit"], git(self.repo, "rev-parse", "--short", "HEAD"))
        self.assertEqual(controls.read_log(self.loop)[-1]["kind"], "apply")

    def test_context_note(self):
        self.request("note", context=True, text="applies to all")
        self.apply()
        lines = self.tasks.read_text(encoding="utf-8").splitlines()
        i = lines.index("- `cat loop/RULES.md`.")
        self.assertRegex(lines[i + 1], r"^- Note from owner \(\d{4}-\d{2}-\d{2}\): applies to all$")
        self.assertEqual(lines[i + 2], "")
        self.assert_clean_owner_commit("note")

    @slow
    def test_append_step(self):
        before = step_texts(self.tasks.read_text(encoding="utf-8"))
        self.request("append-step", text="{rung:sonnet-high est:5m tok:1M} five. Verify: true")
        self.apply()
        lines = self.tasks.read_text(encoding="utf-8").rstrip("\n").splitlines()
        self.assertEqual(lines[-1], "- [ ] **S005** {rung:sonnet-high est:5m tok:1M} five. Verify: true")
        after = step_texts(self.tasks.read_text(encoding="utf-8"))
        self.assertEqual({k: v for k, v in after.items() if k != "S005"}, before)
        self.assert_clean_owner_commit("append-step")
        # plan_lint (S031): `after:` an earlier step of the active program is accepted
        self.request("append-step", text="{rung:sonnet-high est:5m tok:1M after:S001} after one. Verify: true")
        self.apply()
        # an id equal to the next free one is accepted; another id is refused
        self.request("append-step", text="**S007** {rung:sonnet-high est:5m tok:1M} six. Verify: true")
        with self.assertRaises(controls.ControlError):
            self.request("append-step", text="**S009** {rung:sonnet-high est:5m tok:1M} y. Verify: true")

    def test_append_step_validator(self):
        for text in ("{rung:sonnet-high est:5m tok:1M} no verify clause",
                     "{rung:nope-high est:5m tok:1M} bad rung. Verify: true",
                     "no tag at all. Verify: true",
                     "{rung:sonnet-high} no est or tok. Verify: true",
                     "{rung:sonnet-high est:5m tok:1M} two\nlines. Verify: true",
                     "{rung:sonnet-high est:5m tok:1M after:S099} after a missing step. Verify: true",
                     "{rung:sonnet-high est:5m} broken tag. Verify: true {"):
            with self.assertRaises(controls.ControlError, msg=text):
                self.request("append-step", text=text)
        self.assertEqual(self.pending(), [])

    def test_defer_and_undefer(self):
        before = step_texts(self.tasks.read_text(encoding="utf-8"))
        self.request("defer", step="S003", reason="not now")
        self.apply()
        text = self.tasks.read_text(encoding="utf-8")
        self.assertIn("- [~] **S003**", text)
        lines = text.splitlines()
        i = next(n for n, l in enumerate(lines) if l.startswith("- [~] **S003**"))
        self.assertRegex(lines[i + 1], r"^  - Deferred \d{4}-\d{2}-\d{2}: not now$")
        oq = (self.repo / "loop" / "OWNER_QUEUE.md").read_text(encoding="utf-8").splitlines()
        self.assertEqual(oq[0], "# Owner queue")
        self.assertRegex(oq[-1], r"^- \d{4}-\d{2}-\d{2} · three\. Verify: true · demo S003 · owner: review the "
                                 r"deferred step, its diagnosis S003dx and dependents none · meanwhile: 0/5 steps "
                                 r"of demo completed; the runner moved on$")
        self.assert_clean_owner_commit("defer", ("loop/TASKS.md", "loop/OWNER_QUEUE.md"))
        st = self.loop / ".state"
        (st / "attempts").write_text("demo S003 2 opus-high 0 0 0\ndemo S004 1 opus-high 0 0 0\n", encoding="utf-8")
        (st / "interrupts").write_text("demo S003 1\n", encoding="utf-8")
        self.request("undefer", step="S003")
        self.apply()
        lines = self.tasks.read_text(encoding="utf-8").splitlines()
        i = lines.index(next(l for l in lines if l.startswith("- [ ] **S003**")))
        self.assertRegex(lines[i + 1], r"^  - Deferred ")
        self.assertRegex(lines[i + 2], r"^  - Undeferred \d{4}-\d{2}-\d{2} by owner$")
        self.assertEqual(step_texts(self.tasks.read_text(encoding="utf-8")), before)
        self.assertEqual((st / "attempts").read_text(encoding="utf-8"), "demo S004 1 opus-high 0 0 0\n")
        self.assertEqual((st / "interrupts").read_text(encoding="utf-8"), "")
        self.assert_clean_owner_commit("undefer")

    def test_refusals(self):
        text = self.tasks.read_text(encoding="utf-8").replace("- [ ] **S001**", "- [x] **S001**")
        self.tasks.write_text(text, encoding="utf-8")
        git(self.repo, "commit", "-qm", "tick", "--", "loop/TASKS.md")
        for action, args in (("note", {"step": "S001", "text": "x"}), ("defer", {"step": "S001"}),
                             ("undefer", {"step": "S002"})):
            with self.assertRaises(controls.ControlError, msg=action):
                self.request(action, **args)
        (self.loop / ".state").mkdir(exist_ok=True)
        (self.loop / ".state" / "current").write_text("program=demo\nstep=S002\n", encoding="utf-8")
        with self.assertRaisesRegex(controls.ControlError, "kill"):
            self.request("defer", step="S002")

    def test_revalidated_at_apply(self):
        self.request("note", step="S002", text="late")
        text = self.tasks.read_text(encoding="utf-8").replace("- [ ] **S002**", "- [x] **S002**")
        self.tasks.write_text(text, encoding="utf-8")
        git(self.repo, "commit", "-qm", "tick", "--", "loop/TASKS.md")
        res = self.apply()
        self.assertEqual(res["failed"], 1)
        failed = list((self.loop / ".state" / "requests" / "failed").glob("*.json"))
        self.assertIn("reason", json.loads(failed[0].read_text(encoding="utf-8")))
        self.assertNotIn("late", self.tasks.read_text(encoding="utf-8"))
        self.assertEqual(git(self.repo, "status", "--short"), "")

    def test_dirty_tasks_waits(self):
        self.request("note", step="S002", text="wait for me")
        with open(self.tasks, "a", encoding="utf-8") as f:
            f.write("\n")
        res = self.apply()
        self.assertEqual((res["applied"], res["pending"]), (0, 1))
        self.assertIn("waiting: loop/TASKS.md has uncommitted changes", res["reasons"])
        self.assertEqual(len(self.pending()), 1)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head0)
        git(self.repo, "commit", "-qm", "worker", "--", "loop/TASKS.md")
        self.assertEqual(self.apply()["applied"], 1)

    def test_busy_loop_lock_returns_at_once(self):
        self.request("note", step="S002", text="later")
        fd = os.open(self.loop / ".lock", os.O_RDWR | os.O_CREAT, 0o644)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        t0 = time.monotonic()
        res = self.apply()
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertEqual((res["applied"], res["pending"]), (0, 1))
        self.assertTrue(res["busy"])
        self.assertNotIn("later", self.tasks.read_text(encoding="utf-8"))
        # the runner itself applies with --as-runner while holding the lock
        res = self.apply(as_runner=True)
        self.assertEqual(res["applied"], 1)
        self.assertEqual(json.loads((self.loop / ".state" / "requests" / "done").glob("*.json").__next__()
                                    .read_text(encoding="utf-8"))["applied_by"], "runner")

    @slow
    def test_busy_start_lock_waits_then_pending(self):
        self.request("note", step="S002", text="later")
        (self.loop / ".state").mkdir(exist_ok=True)
        fd = os.open(self.loop / ".state" / "start.lock", os.O_RDWR | os.O_CREAT, 0o644)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        t0 = time.monotonic()
        res = self.apply(start_wait=1.0)
        took = time.monotonic() - t0
        self.assertTrue(0.9 <= took < 3, took)
        self.assertEqual((res["applied"], res["pending"]), (0, 1))
        self.assertEqual(controls.START_LOCK_WAIT, 10)

    def test_marker_cleared_and_no_foreign_paths(self):
        (self.repo / "f").write_text("owner edit\n", encoding="utf-8")       # a foreign dirty file is never committed
        self.request("note", step="S004", text="x")
        self.apply()
        self.assertEqual(git(self.repo, "diff", "--name-only", "HEAD~1", "HEAD"), "loop/TASKS.md")
        self.assertEqual(git(self.repo, "status", "--short"), "M f")
        self.assertFalse((self.loop / ".state" / "runner-commit").exists())


QSTEPS = """# Loop tasks — {slug}

## Context loading

- `cat loop/RULES.md`.

## T1 — only

- [ ] **S001** {{rung:sonnet-high est:5m tok:1M}} one. Verify: true
"""


class OverrideTests(Fixture):
    def overrides(self):
        return json.loads((self.loop / ".state" / "controls.json").read_text(encoding="utf-8"))["overrides"]

    def test_set_and_clear(self):
        controls.override_set(self.loop, "demo", "S002", "opus-high")
        controls.override_set(self.loop, "demo", "T2", "sonnet-high")
        self.assertEqual(self.overrides(), {"demo": {"S002": "opus-high", "T2": "sonnet-high"}})
        self.assertEqual(git(self.repo, "status", "--short"), "")      # no committed file changes
        self.assertEqual(self.tasks.read_text(encoding="utf-8").count("opus-high"), 1)
        controls.override_clear(self.loop, "demo", "S002")
        self.assertEqual(self.overrides(), {"demo": {"T2": "sonnet-high"}})
        with self.assertRaises(controls.ControlError):
            controls.override_clear(self.loop, "demo", "S002")
        controls.override_clear(self.loop, clear_all=True)
        self.assertEqual(self.overrides(), {})
        log = [e for e in controls.read_log(self.loop) if e["kind"] == "override"]
        self.assertEqual([e["result"] for e in log].count("ok"), 4)
        self.assertEqual(len(log), 5)                               # the refused clear is logged too

    def test_refusals(self):
        text = self.tasks.read_text(encoding="utf-8").replace("- [ ] **S004**", "- [x] **S004**")
        self.tasks.write_text(text, encoding="utf-8")
        for args, why in ((("demo", "S004", "opus-high"), "step is done"),
                          (("demo", "T2", "opus-high"), "no pending step"),
                          (("demo", "S999", "opus-high"), "no step"),
                          (("other", "S002", "opus-high"), "not the active program"),
                          (("demo", "S002", "gpt-high"), "ladder"),
                          (("demo", "T9", "opus-high"), "no phase")):
            with self.assertRaises(controls.ControlError, msg=str(args)) as cm:
                controls.override_set(self.loop, *args)
            self.assertIn(why, str(cm.exception))
        self.assertFalse((self.loop / ".state" / "controls.json").exists())

    def test_cli(self):
        r = subprocess.run([sys.executable, "-B", str(KIT / "controls.py"), "--loop-dir", str(self.loop),
                            "override", "set", "--program", "demo", "--target", "S003", "--rung", "opus-xhigh"],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.overrides(), {"demo": {"S003": "opus-xhigh"}})


class QueueTests(Fixture):
    def setUp(self):
        super().setUp()
        self.queue = self.loop / "queue"
        for i, slug in enumerate(("alpha", "beta", "gamma")):
            f = self.tmp / f"{slug}.md"
            f.write_text(QSTEPS.format(slug=slug), encoding="utf-8")
            subprocess.run([str(self.loop / "new_program.sh"), slug, str(f), "--no-start"], check=True,
                           env=self.env, capture_output=True, cwd=self.repo)
            # distinct timestamp prefixes, like real queueing one second apart (renamed, not slept for)
            q = next(self.queue.glob(f"*-{slug}.md"))
            q.rename(self.queue / f"2026010100000{i}-{slug}.md")
        self.names = sorted(p.name for p in self.queue.glob("*.md"))
        self.assertEqual(len(self.names), 3)

    def first(self):
        out = subprocess.run("ls loop/queue/*.md | sort | head -1", shell=True, cwd=self.repo,
                             capture_output=True, text=True).stdout.strip()
        return Path(out).name

    @slow
    def test_reorder(self):
        order = [self.names[2], self.names[0], self.names[1]]
        self.request("queue-reorder", order=order)
        res = self.apply()
        self.assertEqual(res["applied"], 1, res)
        self.assertTrue(self.first().endswith("-gamma.md"), self.first())
        now = sorted(p.name for p in self.queue.glob("*.md"))
        self.assertEqual([n.split("-", 1)[1] for n in now], ["gamma.md", "alpha.md", "beta.md"])
        self.assertEqual(git(self.repo, "status", "--short"), "")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head0)     # nothing committed

    @slow
    def test_reorder_refused_and_queue_changed(self):
        with self.assertRaises(controls.ControlError):
            self.request("queue-reorder", order=self.names[:2])
        with self.assertRaises(controls.ControlError):
            self.request("queue-reorder", order=self.names[:2] + ["../x.md"])
        self.request("queue-reorder", order=list(reversed(self.names)))
        (self.queue / self.names[0]).unlink()
        res = self.apply()
        self.assertEqual(res["failed"], 1)
        self.assertIn("queue changed", res["results"][0]["info"])

    @slow
    def test_hold_release_remove_restore(self):
        a, b = self.names[0], self.names[1]
        self.request("queue-hold", entry=a)
        self.assertEqual(self.apply()["applied"], 1)
        self.assertTrue((self.queue / "held" / a).is_file())
        self.assertTrue(self.first().endswith("-beta.md"))
        with self.assertRaises(controls.ControlError):
            self.request("queue-release", entry=b)          # not held
        self.request("queue-release", entry=a)
        self.request("queue-remove", entry=b)
        self.assertEqual(self.apply()["applied"], 2)
        self.assertTrue((self.queue / a).is_file())
        self.assertTrue((self.queue / "removed" / b).is_file())
        self.assertFalse((self.queue / b).exists())
        self.request("queue-restore", entry=b)
        self.assertEqual(self.apply()["applied"], 1)
        self.assertTrue((self.queue / b).is_file())
        (self.queue / "removed").mkdir(exist_ok=True)
        (self.queue / "removed" / a).write_text("dup", encoding="utf-8")
        with self.assertRaises(controls.ControlError):
            self.request("queue-restore", entry=a)          # name taken
        for bad in (".hidden", "-x.md", "a/b.md", "missing.md"):
            with self.assertRaises(controls.ControlError, msg=bad):
                self.request("queue-hold", entry=bad)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head0)

    @slow
    def test_queue_program(self):
        self.request("queue-program", slug="delta", text=QSTEPS.format(slug="delta"))
        res = self.apply()
        self.assertEqual(res["applied"], 1, res)
        self.assertIn("queued", res["results"][0]["info"])
        self.assertEqual(len(list(self.queue.glob("*-delta.md"))), 1)
        for slug, text in (("alpha", QSTEPS.format(slug="x")), ("demo", QSTEPS.format(slug="x")),
                           ("Bad Slug", QSTEPS.format(slug="x"))):
            with self.assertRaises(controls.ControlError, msg=slug):
                self.request("queue-program", slug=slug, text=text)
        with self.assertRaises(controls.ControlError) as cm:
            self.request("queue-program", slug="eps", text="# no context section\n")
        self.assertIn("Context loading", str(cm.exception))
        with self.assertRaises(controls.ControlError):
            self.request("queue-program", slug="eps", text="x" * 16000)


class SaveDefaultsTests(Fixture):
    def conf(self):
        return (self.loop / "models.conf").read_text(encoding="utf-8")

    @slow
    def test_save_defaults(self):
        controls.set_value(self.loop, "LOOP_DEFAULT_RUNG", "sonnet-high")
        controls.set_value(self.loop, "PAUSE_SECONDS", "7")
        self.request("save-defaults")
        res = self.apply()
        self.assertEqual(res["applied"], 1, res)
        self.assert_clean_owner_commit("save-defaults", paths=("loop/models.conf",))
        conf = self.conf()
        self.assertIn('LOOP_DEFAULT_RUNG="sonnet-high"', conf)
        self.assertNotIn('LOOP_DEFAULT_RUNG="opus-medium"', conf)       # replaced in place
        self.assertIn("# --- saved by owner ", conf)
        self.assertIn('PAUSE_SECONDS="7"', conf)
        ov = json.loads((self.loop / ".state" / "controls.json").read_text(encoding="utf-8"))
        self.assertEqual(ov["values"], {})
        self.assertEqual(controls.effective(self.loop)["LOOP_DEFAULT_RUNG"], ("sonnet-high", "models.conf"))

    def test_ere_value_round_trips_through_models_conf(self):
        # S008: an ERE may hold '"' and '\\'; models.conf must keep it byte for byte (single quotes)
        pat = 'a"b|c\\\\d|e\\.f'
        controls.set_value(self.loop, "LOOP_RUNG_TRIAL_PIN_RE", pat)
        controls.set_value(self.loop, "PAUSE_SECONDS", "7")
        self.request("save-defaults")
        self.assertEqual(self.apply()["applied"], 1)
        self.assertEqual(controls.effective(self.loop)["LOOP_RUNG_TRIAL_PIN_RE"], (pat, "models.conf"))
        self.assertEqual(controls.effective(self.loop)["PAUSE_SECONDS"], ("7", "models.conf"))

    def test_keys_subset_and_refusals(self):
        with self.assertRaises(controls.ControlError):
            self.request("save-defaults")                   # overlay empty
        controls.set_value(self.loop, "PAUSE_SECONDS", "7")
        controls.set_value(self.loop, "STALL_LIMIT", "4")
        with self.assertRaises(controls.ControlError):
            self.request("save-defaults", keys=["SOFT_LIMIT"])   # not in the overlay
        self.request("save-defaults", keys=["STALL_LIMIT"])
        self.assertEqual(self.apply()["applied"], 1)
        ov = json.loads((self.loop / ".state" / "controls.json").read_text(encoding="utf-8"))
        self.assertEqual(ov["values"], {"PAUSE_SECONDS": "7"})

    def test_dirty_models_conf_waits(self):
        controls.set_value(self.loop, "PAUSE_SECONDS", "7")
        with open(self.loop / "models.conf", "a", encoding="utf-8") as f:
            f.write("# owner edit\n")
        self.request("save-defaults")
        res = self.apply()
        self.assertEqual((res["applied"], res["pending"]), (0, 1))
        self.assertIn("models.conf has uncommitted changes", res["reasons"][0])
        git(self.repo, "commit", "-qam", "owner")
        self.assertEqual(self.apply()["applied"], 1)


class CliTests(Fixture):
    def cli(self, *args, stdin=None):
        return subprocess.run([sys.executable, "-B", str(KIT / "controls.py"), "--loop-dir", str(self.loop),
                               *args], capture_output=True, text=True, input=stdin, env=self.env)

    @slow
    def test_request_then_apply(self):
        r = self.cli("request", "note", "--step", "S003", "--text", "from the cli")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("applied", r.stdout)
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"), "chore(loop): owner note via cli")
        self.assertEqual(git(self.repo, "status", "--short"), "")
        r = self.cli("request", "append-step", "--no-apply",
                     stdin="{rung:opus-medium est:5m tok:1M} five. Verify: true\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.pending()), 1)
        r = self.cli("apply", "--json")
        self.assertEqual(json.loads(r.stdout)["applied"], 1)
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"), "chore(loop): owner append-step via cli")
        r = self.cli("request", "defer", "--step", "S001", "--source", "web")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"), "chore(loop): owner defer via web")
        r = self.cli("request", "note", "--step", "S999", "--text", "x")
        self.assertEqual(r.returncode, 2)
        r = self.cli("request", "note", "--step", "S002", "--text", "y", "--no-apply")
        rid = r.stdout.split()[1]
        self.assertEqual(self.cli("request-cancel", "--id", rid).returncode, 0)
        self.assertEqual(self.pending(), [])


if __name__ == "__main__":
    unittest.main()
