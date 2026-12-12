"""`loopster hub allow` core (HUB-REMOTE.md § 1.7, 4.12): the hub's key blobs are checked, the POSIX forced commands
end with `--user`, and `authorized_keys` is written in a temporary home only (dedup, same-label replace, a line
without the hub's limits refused, file modes). Never this machine's `~/.ssh`."""
import base64
import os
import shlex
import stat
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(KIT, "engine"))
import hub  # noqa: E402

PREFIX = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"


def blob(n):
    return base64.b64encode(PREFIX + bytes([n]) * 32).decode()


READ, CTL, OTHER = blob(1), blob(2), blob(3)
PY = "/usr/bin/python3"
KITDIR = "/home/me/.claude/loopster"


class Blobs(unittest.TestCase):
    def test_good_blob(self):
        self.assertEqual(len(READ), 68)
        self.assertEqual(hub.check_blob(READ), READ)

    def test_bad_blobs(self):
        rsa = base64.b64encode(b"\x00\x00\x00\x07ssh-rsa" + b"\x01" * 40).decode()
        short = base64.b64encode(PREFIX + b"\x01" * 31).decode()
        long_ = base64.b64encode(PREFIX + b"\x01" * 33).decode()
        for bad in ("", "x", rsa, short, long_, READ + "=", READ[:-1] + "!", READ + " x", "ssh-ed25519 " + READ,
                    READ + "\n", READ.replace("A", "-", 1)):
            with self.assertRaises(hub.AllowError, msg=repr(bad)):
                hub.check_blob(bad)


class Forced(unittest.TestCase):
    def test_posix_commands_end_with_user(self):
        dump, ctl = hub.forced_commands(PY, KITDIR, "me")
        self.assertEqual(dump, "/usr/bin/python3 -B /home/me/.claude/loopster/web/server.py --dump --user me")
        self.assertEqual(ctl, "/usr/bin/python3 -B /home/me/.claude/loopster/web/server.py --remote-action --user me")

    def test_paths_are_quoted(self):
        dump, _ = hub.forced_commands("/opt/my py/python3", "/home/me/kit dir", "me")
        self.assertEqual(shlex.split(dump), ["/opt/my py/python3", "-B", "/home/me/kit dir/web/server.py", "--dump",
                                             "--user", "me"])

    def test_unsafe_values_refused(self):
        for py, kit, user in (('/usr/bin/py"thon', KITDIR, "me"), (PY, "/home/me/kit\n", "me"),
                              (PY, "relative/kit", "me"), ("python3", KITDIR, "me"), (PY, KITDIR, ""),
                              (PY, KITDIR, 'me"'), (PY, KITDIR, "a\\b"), (PY, KITDIR, "-me")):
            with self.assertRaises(hub.AllowError, msg=repr((py, kit, user))):
                hub.forced_commands(py, kit, user)

    def test_line_form(self):
        dump, _ = hub.forced_commands(PY, KITDIR, "me")
        self.assertEqual(hub.authorized_line(dump, READ, "hub1"),
                         'command="%s",restrict ssh-ed25519 %s loopster-hub@hub1' % (dump, READ))
        self.assertTrue(hub.authorized_line(dump, CTL, "hub1", control=True).endswith(" loopster-hub-ctl@hub1"))
        with self.assertRaises(hub.AllowError):
            hub.authorized_line(dump, READ, "bad label")


class Write(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name
        self.ak = os.path.join(self.home, ".ssh", "authorized_keys")

    def tearDown(self):
        self.tmp.cleanup()

    def allow(self, label="hub1", read=READ, control=CTL, python=PY, kit=KITDIR):
        return hub.allow(label, read, control, home=self.home, user="me", python=python, kit=kit)

    def lines(self):
        with open(self.ak, encoding="utf-8") as f:
            return f.read().splitlines()

    def put(self, *lines):
        os.makedirs(os.path.dirname(self.ak), mode=0o700, exist_ok=True)
        with open(self.ak, "w", encoding="utf-8") as f:
            f.write("".join(line + "\n" for line in lines))

    def test_creates_folder_and_file_with_modes(self):
        res = self.allow()
        self.assertEqual(res["added"], 2)
        self.assertEqual(res["file"], self.ak)
        lines = self.lines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith('command="/usr/bin/python3 -B /home/me/.claude/loopster/web/server.py '
                                            '--dump --user me",restrict ssh-ed25519 ' + READ))
        self.assertIn("--remote-action --user me", lines[1])
        self.assertTrue(lines[1].endswith(CTL + " loopster-hub-ctl@hub1"))
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.ak)).st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(self.ak).st_mode), 0o600)

    def test_read_key_only(self):
        res = hub.allow("hub1", READ, None, home=self.home, user="me", python=PY, kit=KITDIR)
        self.assertEqual(res["added"], 1)
        self.assertEqual(len(self.lines()), 1)

    def test_same_key_twice_refused(self):
        with self.assertRaises(hub.AllowError):
            self.allow(control=READ)
        self.assertFalse(os.path.exists(self.ak))

    def test_keeps_other_lines_and_mode(self):
        self.put("# my comment", "ssh-ed25519 " + OTHER + " me@laptop", "")
        if os.name == "posix":
            os.chmod(self.ak, 0o644)
        self.allow()
        lines = self.lines()
        self.assertEqual(lines[:3], ["# my comment", "ssh-ed25519 " + OTHER + " me@laptop", ""])
        self.assertEqual(len(lines), 5)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(self.ak).st_mode), 0o600)

    def test_no_final_newline_kept_apart(self):
        os.makedirs(os.path.dirname(self.ak), mode=0o700)
        with open(self.ak, "w", encoding="utf-8") as f:
            f.write("ssh-ed25519 " + OTHER + " me@laptop")
        self.allow()
        self.assertEqual(self.lines()[0], "ssh-ed25519 " + OTHER + " me@laptop")
        self.assertEqual(len(self.lines()), 3)

    def test_dedup(self):
        self.allow()
        before = self.lines()
        res = self.allow()
        self.assertEqual(res["added"], 0)
        self.assertEqual(res["kept"], 2)
        self.assertEqual(self.lines(), before)

    def test_same_label_replaced(self):
        self.allow()
        new_read, new_ctl = blob(7), blob(8)
        res = self.allow(read=new_read, control=new_ctl)
        self.assertEqual(res["replaced"], 2)
        text = "\n".join(self.lines())
        self.assertNotIn(READ, text)
        self.assertNotIn(CTL, text)
        self.assertIn(new_read, text)
        self.assertEqual(len(self.lines()), 2)

    def test_moved_kit_replaces_own_line(self):
        self.allow()
        res = self.allow(kit="/home/me/elsewhere/loopster")
        self.assertEqual(res["replaced"], 2)
        self.assertEqual(len(self.lines()), 2)
        self.assertIn("/home/me/elsewhere/loopster/web/server.py", self.lines()[0])

    def test_other_label_untouched(self):
        self.allow(label="hubA")
        self.allow(label="hubB", read=blob(7), control=blob(8))
        self.assertEqual(len(self.lines()), 4)

    def test_unrestricted_line_refused(self):
        for line in ("ssh-ed25519 " + READ + " me@hub", 'from="10.0.0.1" ssh-ed25519 ' + READ,
                     'command="/bin/sh" ssh-ed25519 ' + READ + " x", "restrict ssh-ed25519 " + READ):
            self.put("ssh-ed25519 " + OTHER + " keep", line)
            with self.assertRaises(hub.AllowError, msg=line) as cm:
                self.allow()
            self.assertIn("without the hub's limits", str(cm.exception))
            self.assertEqual(self.lines(), ["ssh-ed25519 " + OTHER + " keep", line])

    def test_other_restricted_form_refused(self):
        line = 'command="/usr/local/bin/other",restrict ssh-ed25519 ' + CTL + " someone"
        self.put(line)
        with self.assertRaises(hub.AllowError):
            self.allow()
        self.assertEqual(self.lines(), [line])

    def test_quoted_option_with_spaces_parsed(self):
        line = 'command="echo \\"a b\\" ssh-ed25519 %s",restrict ssh-ed25519 %s other' % (READ, OTHER)
        self.put(line)
        self.allow()
        self.assertEqual(self.lines()[0], line)
        self.assertEqual(len(self.lines()), 3)

    def test_bad_label_and_blob_write_nothing(self):
        for kw in ({"label": "a b"}, {"label": ""}, {"read": "x"}, {"control": "not-a-key"}):
            with self.assertRaises(hub.AllowError, msg=repr(kw)):
                self.allow(**kw)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".ssh")))



class Command(unittest.TestCase):
    """`loopster hub allow --level`, `hub forget`, hub-keys.log and the printout, in a temporary home."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)
        self.kit = os.path.join(self.tmp.name, "kit")
        self.state = os.path.join(self.tmp.name, "state")
        self.policy = os.path.join(self.tmp.name, "policy", "policy.json")
        self.env = {"HOME": self.home, "LOOPSTER_HOME": self.kit, "LOOPSTER_WEB_STATE": self.state,
                    "LOOPSTER_POLICY": self.policy, "LOOPSTER_CONFIG": ""}
        self.saved = {k: os.environ.get(k) for k in self.env}
        os.environ.update(self.env)

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def run_hub(self, *argv):
        import contextlib
        import io
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = hub.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def keys(self):
        try:
            with open(os.path.join(self.home, ".ssh", "authorized_keys"), encoding="utf-8") as f:
                return [ln for ln in f.read().splitlines() if ln.strip()]
        except FileNotFoundError:
            return []

    def log(self):
        import json
        path = os.path.join(self.state, "hub-keys.log")
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(ln) for ln in f if ln.strip()]
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        return rows

    def remote_control(self):
        import json
        with open(self.policy, encoding="utf-8") as f:
            return json.load(f).get("remote_control")

    def test_level_sets_policy_and_prints_old_and_new(self):
        code, out, _ = self.run_hub("allow", "--hub", "hubA", "--read", READ, "--control", CTL, "--level", "actions")
        self.assertEqual(code, 0)
        self.assertEqual(len(self.keys()), 2)
        self.assertEqual(self.remote_control(), "actions")
        self.assertIn("was: Summary only", out)
        self.assertIn("now: Runner buttons", out)
        self.assertIn("hub forget --hub hubA", out)
        self.assertIn(hub.STATEMENT, out)
        code, out, _ = self.run_hub("allow", "--hub", "hubA", "--read", READ, "--control", CTL, "--level", "off")
        self.assertEqual(self.remote_control(), "off")
        self.assertIn("was: Runner buttons", out)

    def test_no_level_keeps_policy(self):
        code, out, _ = self.run_hub("allow", "--hub", "hubA", "--read", READ)
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(self.policy))
        self.assertIn("Level on this machine (unchanged): Summary only", out)
        self.assertEqual(len(self.keys()), 1)

    def test_bad_level_writes_nothing(self):
        code, _, err = self.run_hub("allow", "--hub", "hubA", "--read", READ, "--level", "root")
        self.assertNotEqual(code, 0)
        self.assertIn("level", err)
        self.assertEqual(self.keys(), [])
        self.assertFalse(os.path.exists(self.policy))
        self.assertFalse(os.path.exists(os.path.join(self.state, "hub-keys.log")))

    def test_refused_key_is_plain_error(self):
        os.makedirs(os.path.join(self.home, ".ssh"))
        with open(os.path.join(self.home, ".ssh", "authorized_keys"), "w") as f:
            f.write("ssh-ed25519 " + READ + " me\n")
        code, _, err = self.run_hub("allow", "--hub", "hubA", "--read", READ, "--level", "full")
        self.assertEqual(code, 1)
        self.assertIn("without the hub's limits", err)
        self.assertFalse(os.path.exists(self.policy))

    def test_log_has_fingerprints_not_keys(self):
        self.run_hub("allow", "--hub", "hubA", "--read", READ, "--control", CTL, "--level", "full")
        rows = self.log()
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["op"], r["hub"], r["level"]), ("allow", "hubA", "full"))
        self.assertEqual(r["keys"], [hub.fingerprint(READ), hub.fingerprint(CTL)])
        self.assertTrue(r["keys"][0].startswith("SHA256:"))
        self.assertTrue(r["file"].endswith("authorized_keys"))
        with open(os.path.join(self.state, "hub-keys.log"), encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn(READ, text)
        self.assertNotIn(CTL, text)

    def test_fingerprint_matches_ssh_keygen_form(self):
        import hashlib
        want = "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(READ)).digest()).decode().rstrip("=")
        self.assertEqual(hub.fingerprint(READ), want)

    def test_forget_removes_only_that_hub(self):
        self.run_hub("allow", "--hub", "hubA", "--read", READ, "--control", CTL)
        self.run_hub("allow", "--hub", "hubB", "--read", blob(7))
        with open(os.path.join(self.home, ".ssh", "authorized_keys"), "a") as f:
            f.write("ssh-ed25519 " + OTHER + " mine\n")
        code, out, _ = self.run_hub("forget", "--hub", "hubA")
        self.assertEqual(code, 0)
        self.assertIn("Removed 2", out)
        lines = self.keys()
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].endswith("loopster-hub@hubB"))
        self.assertEqual(lines[1], "ssh-ed25519 " + OTHER + " mine")
        rows = self.log()
        self.assertEqual(rows[-1]["op"], "forget")
        self.assertEqual(rows[-1]["keys"], [hub.fingerprint(READ), hub.fingerprint(CTL)])
        mode = stat.S_IMODE(os.stat(os.path.join(self.home, ".ssh", "authorized_keys")).st_mode)
        self.assertEqual(mode, 0o600)

    def test_forget_unknown_hub_changes_nothing(self):
        code, out, _ = self.run_hub("forget", "--hub", "nohub")
        self.assertEqual(code, 0)
        self.assertIn("No key of the hub nohub", out)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".ssh")))
        code, _, err = self.run_hub("forget", "--hub", "a b")
        self.assertEqual(code, 2)


class UserCheck(unittest.TestCase):
    """`server.py --dump` and `--remote-action` refuse to run under another account than `--user` names."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.server = os.path.join(KIT, "web", "server.py")
        self.env = dict(os.environ, HOME=self.tmp.name, LOOPSTER_HOME=os.path.join(self.tmp.name, "kit"),
                        LOOPSTER_WEB_STATE=os.path.join(self.tmp.name, "state"), LOOPSTER_CONFIG="",
                        LOOPSTER_WEB_ROOTS=os.path.join(self.tmp.name, "none"))

    def tearDown(self):
        self.tmp.cleanup()

    def run_server(self, *argv, stdin=b""):
        import subprocess
        return subprocess.run([sys.executable, "-B", self.server] + list(argv), input=stdin, env=self.env,
                              capture_output=True, timeout=60)

    def test_dump_under_another_account_refused(self):
        import json
        done = self.run_server("--dump", "--user", "someone-else-x")
        self.assertEqual(done.returncode, 2)
        obj = json.loads(done.stdout.decode())
        self.assertIn("another account", obj["error"])
        self.assertNotIn("platforms", obj)

    def test_remote_action_under_another_account_refused(self):
        import json
        done = self.run_server("--remote-action", "--user", "someone-else-x", stdin=b'{"remote_action":1}')
        self.assertEqual(done.returncode, 2)
        obj = json.loads(done.stdout.decode())
        self.assertFalse(obj["ok"])
        self.assertEqual(obj["status"], 403)
        self.assertIn("another account", obj["error"])

    def test_same_account_accepted(self):
        import getpass
        import json
        done = self.run_server("--dump", "--user", getpass.getuser())
        self.assertEqual(done.returncode, 0, done.stderr[-400:])
        self.assertNotIn("error", json.loads(done.stdout.decode()))


WINKIT = "C:\\Users\\me\\.claude\\loopster"
DEFAULT_SSHD = """# default sshd_config
#PubkeyAuthentication yes
AuthorizedKeysFile\t.ssh/authorized_keys
Subsystem\tsftp\tsftp-server.exe

Match Group administrators
       AuthorizedKeysFile __PROGRAMDATA__/ssh/administrators_authorized_keys
"""
ICACLS_STANDIN = """import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "icacls.calls"), "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
sys.exit(1 if os.path.exists(os.path.join(here, "icacls.fail")) else 0)
"""


class Windows(unittest.TestCase):
    """The Windows form of `hub allow` (HUB-REMOTE.md § 1.7, § 7): cmd.exe forced commands with `--user`, the
    administrators file when the account is an administrator and sshd_config has the default Match block, its ACL
    through a stand-in icacls. A fake ProgramData and home only."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        self.pd = os.path.join(self.tmp.name, "ProgramData")
        os.makedirs(os.path.join(self.pd, "ssh"))
        os.makedirs(self.home)
        self.sshd(DEFAULT_SSHD)
        self.bin = os.path.join(self.tmp.name, "bin")
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "icacls.py"), "w") as f:
            f.write(ICACLS_STANDIN)
        from unittest import mock
        p = mock.patch.object(hub, "ICACLS", [sys.executable, "-B", os.path.join(self.bin, "icacls.py")])
        p.start()
        self.addCleanup(p.stop)
        self.admin_file = os.path.join(self.pd, "ssh", "administrators_authorized_keys")
        self.user_file = os.path.join(self.home, ".ssh", "authorized_keys")

    def tearDown(self):
        self.tmp.cleanup()

    def sshd(self, text):
        with open(os.path.join(self.pd, "ssh", "sshd_config"), "w") as f:
            f.write(text)

    def calls(self):
        import json
        try:
            with open(os.path.join(self.bin, "icacls.calls")) as f:
                return [json.loads(ln) for ln in f if ln.strip()]
        except FileNotFoundError:
            return []

    def allow(self, admin, label="hub1", control=CTL):
        return hub.allow(label, READ, control, home=self.home, user="me", python="py -3", kit=WINKIT,
                         system="windows", programdata=self.pd, admin=admin)

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()

    def test_forced_commands_cmd_form_with_user(self):
        dump, ctl = hub.forced_commands("py -3", WINKIT, "me", system="windows")
        self.assertEqual(dump, 'py -3 -B "C:\\Users\\me\\.claude\\loopster\\web\\server.py" --dump --user me')
        self.assertEqual(ctl, 'py -3 -B "C:\\Users\\me\\.claude\\loopster\\web\\server.py" --remote-action --user me')
        dump, _ = hub.forced_commands("python", "C:/Program Files/loopster/", "Jo Smith", system="windows")
        self.assertEqual(dump, 'python -B "C:\\Program Files\\loopster\\web\\server.py" --dump --user "Jo Smith"')
        self.assertFalse(dump.startswith('"'))

    def test_windows_unsafe_values_refused(self):
        for py, kit, user in (("C:\\Python\\python.exe", WINKIT, "me"), ('"py" -3', WINKIT, "me"),
                              ("py -3", "C:\\a\"b", "me"), ("py -3", "C:\\%USERPROFILE%\\kit", "me"),
                              ("py -3", "relative\\kit", "me"), ("py -3", "/home/me/kit", "me"),
                              ("py -3", "C:\\kit\n", "me"), ("py -3", WINKIT, 'me"'), ("py -3", WINKIT, "-me"),
                              ("py -3", WINKIT, "a\\b"), ("py -3", WINKIT, "")):
            with self.assertRaises(hub.AllowError, msg=repr((py, kit, user))):
                hub.forced_commands(py, kit, user, system="windows")

    def test_line_escapes_quotes_for_sshd(self):
        dump, _ = hub.forced_commands("py -3", WINKIT, "me", system="windows")
        line = hub.authorized_line(dump, READ, "hub1")
        self.assertEqual(line, 'command="py -3 -B \\"C:\\Users\\me\\.claude\\loopster\\web\\server.py\\" --dump '
                               '--user me",restrict ssh-ed25519 %s loopster-hub@hub1' % READ)
        opts, kt, b64, comment = hub.split_key_line(line)
        self.assertEqual((kt, b64, comment), ("ssh-ed25519", READ, "loopster-hub@hub1"))
        self.assertTrue(opts.endswith(",restrict"))

    def test_admin_with_default_block_writes_administrators_file(self):
        res = self.allow(admin=True)
        self.assertEqual(res["file"], self.admin_file)
        self.assertEqual(res["added"], 2)
        lines = self.read(self.admin_file)
        self.assertEqual(len(lines), 2)
        self.assertIn('--dump --user me",restrict ssh-ed25519 ' + READ, lines[0])
        self.assertFalse(os.path.exists(self.user_file))
        calls = self.calls()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1:], ["/inheritance:r", "/grant:r", "*S-1-5-32-544:F", "*S-1-5-18:F"])
        self.assertEqual(os.path.dirname(calls[0][0]), os.path.join(self.pd, "ssh"))  # the ACL is set before rename
        self.assertEqual(sorted(os.listdir(os.path.join(self.pd, "ssh"))),
                         ["administrators_authorized_keys", "sshd_config"])
        again = self.allow(admin=True)
        self.assertEqual((again["added"], again["kept"]), (0, 2))

    def test_not_admin_writes_user_file_with_its_acl(self):
        res = self.allow(admin=False)
        self.assertEqual(res["file"], self.user_file)
        self.assertEqual(len(self.read(self.user_file)), 2)
        self.assertFalse(os.path.exists(self.admin_file))
        self.assertEqual(self.calls()[0][1:], ["/inheritance:r", "/grant:r", "me:F", "*S-1-5-18:F"])

    def test_admin_without_default_block_uses_user_file(self):
        for text in (DEFAULT_SSHD.replace("Match Group", "#Match Group").replace("       Authorized", "#Authorized"),
                     "AuthorizedKeysFile .ssh/authorized_keys\n"):
            self.sshd(text)
            self.assertEqual(self.allow(admin=True)["file"], self.user_file)
        os.unlink(os.path.join(self.pd, "ssh", "sshd_config"))
        self.assertEqual(self.allow(admin=True)["file"], self.user_file)

    def test_failed_icacls_writes_nothing(self):
        open(os.path.join(self.bin, "icacls.fail"), "w").close()
        with self.assertRaises(hub.AllowError):
            self.allow(admin=True)
        self.assertEqual(os.listdir(os.path.join(self.pd, "ssh")), ["sshd_config"])

    def test_admin_who_cannot_write_gets_two_commands(self):
        from unittest import mock
        with mock.patch.object(hub, "_write_private", side_effect=PermissionError("denied")):
            res = self.allow(admin=True)
        self.assertEqual(res["added"], 0)
        self.assertFalse(os.path.exists(self.admin_file))
        add, acl = res["pending"]
        self.assertTrue(add.startswith("Add-Content -Path '%s' -Value '" % self.admin_file))
        self.assertIn(READ + " loopster-hub@hub1'", add)
        self.assertIn(CTL + " loopster-hub-ctl@hub1'", add)
        self.assertEqual(acl, "icacls '%s' /inheritance:r /grant:r '*S-1-5-32-544:F' '*S-1-5-18:F'" % self.admin_file)

    def test_cmd_allow_prints_the_two_commands(self):
        import contextlib
        import io
        from unittest import mock
        res = {"added": 0, "kept": 0, "replaced": 0, "file": self.admin_file, "lines": [],
               "pending": ["Add-Content -Path 'x' -Value 'y'", "icacls 'x' /inheritance:r"]}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(hub, "allow", return_value=res), mock.patch.object(hub, "log_keys") as log, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = hub.main(["allow", "--hub", "hub1", "--read", READ])
        self.assertEqual(code, 1)
        self.assertIn("administrator", out.getvalue())
        self.assertIn("Add-Content -Path 'x' -Value 'y'", out.getvalue())
        self.assertIn("icacls 'x' /inheritance:r", out.getvalue())
        self.assertTrue(log.call_args[0][0].get("pending"))

    def test_forget_on_windows_admin(self):
        self.allow(admin=True)
        res = hub.forget("hub1", home=self.home, system="windows", programdata=self.pd, admin=True)
        self.assertEqual((res["removed"], res["file"]), (2, self.admin_file))
        self.assertEqual(self.read(self.admin_file), [])


if __name__ == "__main__":
    unittest.main()
