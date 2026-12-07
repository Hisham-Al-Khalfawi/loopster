"""Step prerequisites kit/engine/needs.py (OWNER-UX § 6d.2, 4.7 S006): parsing, each kind's check with a fake
machine, per-OS install commands, the CLI (list, check, unmet) and `loop-kit doctor --needs`."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "engine"))
import common  # noqa: E402
import doctor  # noqa: E402
import needs  # noqa: E402


def machine(os_name="linux", paths=(), runs=None, hosts=(), environ=None, repo=".", signed=(True, "test")):
    m = needs.Machine(os_name=os_name, environ=environ or {}, repo=repo)
    m.which = lambda n: f"/usr/bin/{n}" if n in paths else None
    m.run = lambda argv, timeout=20: (runs or {}).get(" ".join(argv), (1, ""))
    m.connect = lambda h, p, timeout=5: f"{h}:{p}" in hosts
    m.signed_in = lambda: signed
    return m


class Parse(unittest.TestCase):
    def test_kinds(self):
        got = [(x["kind"], x["arg"]) for x in needs.parse("bwrap,pkg:socat,gh,gh:repo,docker,claude,host:a.b:22,env:K,file:x/y")]
        self.assertEqual(got, [("cmd", "bwrap"), ("pkg", "socat"), ("gh", ""), ("gh", "repo"), ("docker", ""),
                               ("signin", ""), ("host", "a.b:22"), ("env", "K"), ("file", "x/y")])

    def test_tag_and_line(self):
        self.assertEqual(common.parse_tag("{rung:opus-high needs:bwrap,gh:repo}")["needs"], ["bwrap", "gh:repo"])
        self.assertNotIn("needs", common.parse_tag("{rung:opus-high}"))
        self.assertEqual([x["text"] for x in needs.of_line("- [ ] **S1** {est:5m needs:jq} Do. Verify: `true`")], ["jq"])
        self.assertEqual(needs.of_line("- [ ] **S1** no tag needs:jq"), [])

    def test_problems(self):
        self.assertEqual(needs.problems(needs.parse("bwrap,gh:repo,env:A_B")), [])
        self.assertEqual(len(needs.problems(needs.parse("foo:bar,cmd:,env:a$b"))), 3)


class Checks(unittest.TestCase):
    def test_command_with_install_fix_per_os(self):
        r = needs.check_item(needs.parse("bwrap")[0], machine())
        self.assertFalse(r["ok"])
        self.assertIn("sudo apt-get install -y bubblewrap", r["fix"])
        self.assertTrue(needs.check_item(needs.parse("bwrap")[0], machine(paths=("bwrap",)))["ok"])
        self.assertIn("not available on macos", needs.check_item(needs.parse("bwrap")[0], machine("macos"))["fix"])
        self.assertEqual(needs.check_item(needs.parse("jq")[0], machine("macos"))["fix"], "brew install jq")
        self.assertEqual(needs.check_item(needs.parse("gh")[0], machine("windows"))["fix"], "winget install --id GitHub.cli")

    def test_package(self):
        runs = {"dpkg-query -W -f=${Status} socat": (0, "install ok installed")}
        self.assertTrue(needs.check_item(needs.parse("pkg:socat")[0], machine(paths=("dpkg-query",), runs=runs))["ok"])
        r = needs.check_item(needs.parse("pkg:socat")[0], machine(paths=("dpkg-query",)))
        self.assertFalse(r["ok"])
        self.assertIn("apt-get install -y socat", r["fix"])

    def test_gh_scopes(self):
        out = "Logged in to github.com\n  - Token scopes: 'gist', 'read:org', 'repo'"
        m = machine(paths=("gh",), runs={"gh auth status": (0, out)})
        self.assertTrue(needs.check_item(needs.parse("gh:repo")[0], m)["ok"])
        r = needs.check_item(needs.parse("gh:workflow")[0], m)
        self.assertEqual((r["ok"], r["fix"]), (False, "gh auth refresh -s workflow"))
        r = needs.check_item(needs.parse("gh")[0], machine(paths=("gh",)))
        self.assertEqual((r["ok"], r["fix"]), (False, "gh auth login"))

    def test_docker_accepts_podman(self):
        self.assertTrue(needs.check_item(needs.parse("docker")[0], machine(paths=("podman",), runs={"podman info": (0, "")}))["ok"])
        r = needs.check_item(needs.parse("docker")[0], machine(paths=("docker",)))
        self.assertFalse(r["ok"])
        self.assertIn("does not answer", r["detail"])
        self.assertFalse(needs.check_item(needs.parse("podman")[0], machine(paths=("docker",), runs={"docker info": (0, "")}))["ok"])

    def test_signin_host_env_file_unknown(self):
        self.assertFalse(needs.check_item(needs.parse("signin")[0], machine(signed=(False, "none")))["ok"])
        self.assertTrue(needs.check_item(needs.parse("host:example.org")[0], machine(hosts=("example.org:443",)))["ok"])
        self.assertFalse(needs.check_item(needs.parse("host:example.org:22")[0], machine(hosts=("example.org:443",)))["ok"])
        r = needs.check_item(needs.parse("env:SECRET_X")[0], machine(environ={"SECRET_X": "s3cr3t"}))
        self.assertTrue(r["ok"])
        self.assertNotIn("s3cr3t", json.dumps(r))
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        Path(tmp, "creds.txt").write_text("x")
        self.assertTrue(needs.check_item(needs.parse("file:creds.txt")[0], machine(repo=tmp))["ok"])
        self.assertFalse(needs.check_item(needs.parse("file:other.txt")[0], machine(repo=tmp))["ok"])
        r = needs.check_item(needs.parse("foo:bar")[0], machine())
        self.assertIsNone(r["ok"])
        self.assertEqual(needs.unmet([r]), [])


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.tasks = os.path.join(self.tmp, "TASKS.md")
        Path(self.tasks).write_text(
            "# t\n\n## T1\n\n- [x] **S001** {rung:opus-high needs:env:NEVER_SET_S006} Done. Verify: `true`\n"
            "- [ ] **S002** {rung:opus-high needs:file:present.txt,env:NEVER_SET_S006} Do. Verify: `true`\n"
            "- [ ] **S003** {rung:opus-high} Do. Verify: `true`\n", encoding="utf-8")
        Path(self.tmp, "present.txt").write_text("x")

    def cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = needs.main(list(args))
        return rc, out.getvalue()

    def test_list(self):
        rc, out = self.cli("list", "--tasks", self.tasks)
        self.assertEqual((rc, out.strip()), (0, "S002: file:present.txt, env:NEVER_SET_S006"))

    def test_unmet_and_check(self):
        os.environ.pop("NEVER_SET_S006", None)
        rc, out = self.cli("unmet", "--tasks", self.tasks, "--step", "S002", "--repo", self.tmp)
        self.assertEqual(rc, 1)
        self.assertTrue(out.startswith("unmet env:NEVER_SET_S006: NEVER_SET_S006 is not set"), out)
        self.assertNotIn("present.txt", out)
        self.assertEqual(self.cli("unmet", "--tasks", self.tasks, "--step", "S003")[0:2], (0, ""))
        rc, out = self.cli("check", "--needs", "file:present.txt", "--repo", self.tmp)
        self.assertEqual(rc, 0)
        self.assertIn("ok    need file:present.txt", out)
        self.assertEqual(self.cli("check", "--tasks", self.tasks)[0], 2)


class DoctorNeeds(unittest.TestCase):
    def test_doctor_needs_runs_only_the_needs(self):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = doctor.main(["--needs", "env:NEVER_SET_S006,file:kit", "--repo", str(KIT.parent), "--json"])
        rows = json.loads(out.getvalue())
        self.assertEqual(rc, 1)
        self.assertEqual([(r["check"], r["status"]) for r in rows],
                         [("need env:NEVER_SET_S006", "FAIL"), ("need file:kit", "ok")])
        self.assertTrue(rows[0]["fix"])


if __name__ == "__main__":
    unittest.main()
