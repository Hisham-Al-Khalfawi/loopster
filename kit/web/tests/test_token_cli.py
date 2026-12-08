"""The token CLI (FEATURES § 13.8): `loop-kit token create|list|show|revoke|revoke-all|catalog` through
engine/tokens.py. Admin on the command line = the OS user who owns <kit home>; secret printed once with the
#token= link; unknown platform ids and host names refused (exit 3), usage errors exit 2; tokens.log lines with
actor cli:<user>; a corrupt store refuses everything but revoke-all, which repairs it."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
TOKENS = KIT / "engine" / "tokens.py"
LOOPKIT = KIT / "engine" / "cli.py"
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
import permissions  # noqa: E402
import tokens  # noqa: E402


class TokenCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.home.mkdir()
        self.state = base / "state"
        roots = base / "roots"
        (roots / "alpha" / "loopster").mkdir(parents=True)
        (roots / "alpha" / "loopster" / "runner.sh").write_text("# fixture\n")
        self.alpha = "alpha-" + __import__("hashlib").sha1(
            os.path.realpath(str(roots / "alpha")).encode()).hexdigest()[:6]
        (self.home / "hosts.conf").write_text("[box1]\nssh = me@box1\n")
        os.chmod(self.home / "hosts.conf", 0o600)
        self.env = dict(os.environ, LOOPSTER_HOME=str(self.home), LOOPSTER_WEB_STATE=str(self.state), LOOPSTER_CONFIG="",
                        LOOPSTER_WEB_ROOTS=str(roots), LOOPSTER_WEB_PORT="8799")

    def tearDown(self):
        self.tmp.cleanup()

    def tok(self, *args, stdin=None, via_loopkit=False, shell="bash"):
        if via_loopkit:
            argv = [sys.executable, "-B", str(LOOPKIT), "--kit", str(KIT), "--shell", shell, "token", *args]
        else:
            argv = [sys.executable, "-B", str(TOKENS), *args]
        return subprocess.run(argv, env=self.env, input=stdin or "", capture_output=True, text=True, timeout=60)

    def store(self):
        return tokens.Store(self.home / "tokens.json")

    def log(self):
        p = self.state / "tokens.log"
        return p.read_text() if p.exists() else ""

    # --- create ---------------------------------------------------------------------------------------
    def test_create_prints_secret_once_and_link(self):
        r = self.tok("create", "--label", "ops", "--preset", "operator", "--expires", "7d")
        self.assertEqual(r.returncode, 0, r.stderr)
        m = re.search(r"lt1\.(t[0-9a-f]{8})\.[A-Za-z0-9_-]{43}", r.stdout)
        self.assertTrue(m, r.stdout)
        secret, tid = m.group(0), m.group(1)
        self.assertIn("http://127.0.0.1:8799/#token=" + secret, r.stdout)
        self.assertEqual(self.store().verify(secret)[0], "ok")
        e = self.store().get(tid)
        self.assertEqual(e["perms"], permissions.normalize(permissions.preset("operator")))
        self.assertEqual(e["expires"] - e["created"], 7 * 86400)
        self.assertTrue(e["created_by"].startswith("cli:"))
        self.assertNotIn(secret, (self.home / "tokens.json").read_text())
        log = self.log()
        self.assertRegex(log, r"create %s ops %d perms platforms=\* hosts=\* by cli:" % (tid, len(e["perms"])))
        self.assertNotIn("lt1.", log)
        # list and show never print the secret again
        for args in (("list",), ("show", tid), ("list", "--json"), ("show", tid, "--json")):
            out = self.tok(*args).stdout
            self.assertNotIn(secret, out)
            self.assertNotIn("sha256:", out)

    def test_create_json_and_scope(self):
        r = self.tok("create", "--label", "one", "--perm", "runner.pause", "runner.release", "--platform",
                     self.alpha, "--host", "box1", "--expires", "never", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(d["token"]["platforms"], [self.alpha])
        self.assertEqual(d["token"]["hosts"], ["box1"])
        self.assertIsNone(d["token"]["expires"])
        self.assertTrue(d["secret"].startswith("lt1." + d["token"]["id"] + "."))
        self.assertEqual(d["url"], "http://127.0.0.1:8799/#token=" + d["secret"])
        self.assertNotIn("hash", d["token"])

    def test_create_refusals(self):
        cases = [
            (3, ("--label", "x", "--perm", "admin.tokens")),                       # admin only
            (3, ("--label", "x", "--perm", "no.such")),                            # unknown id
            (3, ("--label", "x", "--perm", "runner.pause", "--platform", "nope-abc123")),  # unknown platform
            (3, ("--label", "x", "--perm", "runner.pause", "--host", "nohost")),   # unknown host
            (3, ("--label", "x", "--preset", "operator", "--platform", self.alpha)),  # machine perm + platform
            (3, ("--label", "x", "--preset", "nosuch")),                           # unknown preset
            (3, ("--label", "bad label", "--perm", "runner.pause")),
            (3, ("--label", "x", "--perm", "runner.pause", "--expires", "400d")),
            (2, ("--label", "x")),                                                  # no perm, no preset
            (2, ("--perm", "runner.pause")),                                        # no label
            (2, ("--label", "x", "--perm", "runner.pause", "--expires", "soon")),
        ]
        machine = [e["id"] for e in permissions.catalogue() if e["scope"] == "machine"
                   and not e["admin_only"]]
        cases.append((3, ("--label", "x", "--perm", machine[0], "--platform", self.alpha)))
        for code, args in cases:
            r = self.tok("create", *args)
            self.assertEqual(r.returncode, code, (args, r.stdout, r.stderr))
            self.assertNotIn("lt1.", r.stdout + r.stderr)
        self.assertEqual(self.store().list(), [])
        self.assertEqual(self.tok("create", "--label", "dup", "--perm", "runner.pause").returncode, 0)
        r = self.tok("create", "--label", "dup", "--perm", "runner.pause")
        self.assertEqual(r.returncode, 3)
        self.assertIn("already used", r.stderr)

    def test_platform_given_as_path(self):
        root = Path(self.env["LOOPSTER_WEB_ROOTS"]) / "alpha"
        r = self.tok("create", "--label", "p", "--perm", "runner.pause", "--platform", str(root), "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["token"]["platforms"], [self.alpha])

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "POSIX, not root")
    def test_other_user_refused(self):
        r = subprocess.run([sys.executable, "-B", "-c",
                            "import sys, os; sys.argv=['tokens.py','list']; sys.path.insert(0, %r); "
                            "os.geteuid = lambda: os.getuid() + 1; import runpy; "
                            "runpy.run_path(%r, run_name='__main__')" % (str(KIT / "engine"), str(TOKENS))],
                           env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("owner", r.stderr)

    # --- list, show, revoke -----------------------------------------------------------------------------
    def test_list_show_revoke(self):
        d = json.loads(self.tok("create", "--label", "viewer1", "--preset", "viewer", "--json").stdout)
        tid = d["token"]["id"]
        r = self.tok("list")
        self.assertEqual(r.returncode, 0, r.stderr)
        for word in ("ID", "LABEL", "PERMS", "SCOPE", "CREATED", "EXPIRES", "LAST USED", "STATE", tid, "viewer1",
                     "active"):
            self.assertIn(word, r.stdout)
        rows = json.loads(self.tok("list", "--json").stdout)["tokens"]
        self.assertEqual([(t["id"], t["state"]) for t in rows], [(tid, "active")])
        r = self.tok("show", tid)
        self.assertEqual(r.returncode, 0, r.stderr)
        cat = permissions.by_id()
        for p in d["token"]["perms"]:
            self.assertIn(p, r.stdout)
            self.assertIn(cat[p]["label"], r.stdout)
        sj = json.loads(self.tok("show", tid, "--json").stdout)
        self.assertEqual(sj["token"]["id"], tid)
        self.assertEqual([p["id"] for p in sj["permissions"]], d["token"]["perms"])
        self.assertTrue(all(p["risk"] for p in sj["permissions"]))
        self.assertEqual(self.tok("show", "t00000000").returncode, 3)
        self.assertEqual(self.tok("revoke", "t00000000").returncode, 3)
        r = self.tok("revoke", tid)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.store().verify(d["secret"])[0], "revoked")
        self.assertIn("revoked", self.tok("list").stdout)
        self.assertRegex(self.log(), r"revoke %s by cli:" % tid)

    def test_revoke_all_asks_unless_yes(self):
        for label in ("a1", "a2"):
            self.assertEqual(self.tok("create", "--label", label, "--perm", "runner.pause").returncode, 0)
        r = self.tok("revoke-all", stdin="no\n")
        self.assertEqual(r.returncode, 1)
        self.assertEqual({t["state"] for t in self.store().list()}, {"active"})
        r = self.tok("revoke-all", stdin="yes\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual({t["state"] for t in self.store().list()}, {"revoked"})
        self.assertRegex(self.log(), r"revoke-all 2 by cli:")
        self.assertEqual(self.tok("create", "--label", "a3", "--perm", "runner.pause").returncode, 0)
        r = self.tok("revoke-all", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("1", r.stdout)

    def test_corrupt_store(self):
        (self.home / "tokens.json").write_text("{not json")
        for args in (("list",), ("show", "t00000000"), ("revoke", "t00000000"),
                     ("create", "--label", "x", "--perm", "runner.pause")):
            r = self.tok(*args)
            self.assertEqual(r.returncode, 3, (args, r.stderr))
            self.assertIn("revoke-all", r.stderr)
        self.assertEqual(self.tok("catalog").returncode, 0)
        r = self.tok("revoke-all", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(list(self.home.glob("tokens.json.corrupt-*")))
        self.assertEqual(self.tok("list", "--json").returncode, 0)

    # --- catalog --------------------------------------------------------------------------------------
    def test_catalog_prints_every_entry(self):
        r = self.tok("catalog")
        self.assertEqual(r.returncode, 0, r.stderr)
        for e in permissions.catalogue():
            self.assertIn(e["id"], r.stdout)
            self.assertIn(e["allows"], r.stdout)
        self.assertIn("runs code", r.stdout)
        for name in permissions.PRESETS:
            self.assertIn(name, r.stdout)
        j = json.loads(self.tok("catalog", "--json").stdout)
        self.assertEqual([e["id"] for e in j["catalogue"]], permissions.ids())
        self.assertEqual(set(j["presets"]), set(permissions.PRESETS))
        r = self.tok("catalog", "--group", "hub")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("hub.full", r.stdout)
        self.assertNotIn("runner.pause", r.stdout)
        r = self.tok("catalog", "--group", "nosuch")
        self.assertEqual(r.returncode, 2)
        self.assertIn("Runner", r.stderr)

    def test_usage(self):
        self.assertEqual(self.tok().returncode, 2)
        self.assertEqual(self.tok("frob").returncode, 2)
        self.assertEqual(self.tok("--help").returncode, 0)

    def test_through_loop_kit_both_shells(self):
        for shell in ("bash", "pwsh"):
            r = self.tok("catalog", via_loopkit=True, shell=shell)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("hub.full", r.stdout)
        r = self.tok("create", "--label", "lk", "--perm", "runner.pause", via_loopkit=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([t["label"] for t in self.store().list()], ["lk"])


if __name__ == "__main__":
    unittest.main()
