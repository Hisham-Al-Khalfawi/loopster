"""Machine finding tests (HUB-REMOTE § 1, § 8): where the user's own SSH sessions go. `parse_ssh_argv` reads a
process command line as data only: OpenSSH (terminal, VS Code Remote-SSH), PuTTY and plink forms, the `-l`/`-p`
checks, and the processes that are not login sessions (jump-host inner ssh, tunnels, git, scp, rsync, sftp)."""
import json
import os
import sys
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(KIT, "engine"))
import hubfind  # noqa: E402

P = hubfind.parse_ssh_argv


def found(dest, user=None, port=None):
    return {"dest": dest, "user": user, "port": port}


class OpenSSH(unittest.TestCase):
    def test_plain_host(self):
        self.assertEqual(P(["ssh", "server.example"]), found("server.example"))

    def test_user_at_host(self):
        self.assertEqual(P(["ssh", "me@server.example"]), found("server.example", "me"))

    def test_full_paths_and_exe(self):
        self.assertEqual(P(["/usr/bin/ssh", "box"]), found("box"))
        self.assertEqual(P([r"C:\Windows\System32\OpenSSH\ssh.exe", "me@box"]), found("box", "me"))
        self.assertEqual(P(["SSH.EXE", "box"]), found("box"))

    def test_l_and_p_joined_and_separate(self):
        self.assertEqual(P(["ssh", "-l", "me", "-p", "2222", "box"]), found("box", "me", 2222))
        self.assertEqual(P(["ssh", "-lme", "-p2222", "box"]), found("box", "me", 2222))

    def test_options_after_destination(self):
        self.assertEqual(P(["ssh", "box", "-p", "2200", "-l", "me"]), found("box", "me", 2200))

    def test_first_user_and_port_win(self):
        self.assertEqual(P(["ssh", "-l", "a", "b@box"]), found("box", "a"))
        self.assertEqual(P(["ssh", "b@box", "-l", "a"]), found("box", "b"))
        self.assertEqual(P(["ssh", "-p", "22", "box", "-p", "23"]), found("box", None, 22))

    def test_flags_grouped(self):
        self.assertEqual(P(["ssh", "-tt", "-vvv", "-4AC", "box"]), found("box"))
        self.assertEqual(P(["ssh", "-Ap2222", "box"]), found("box", None, 2222))

    def test_values_consumed(self):
        argv = ["ssh", "-i", "/home/me/.ssh/id", "-o", "ServerAliveInterval=30", "-L", "8080:localhost:80",
                "-E", "/tmp/log", "-b", "10.0.0.1", "-c", "aes128-ctr", "-m", "hmac-sha2-256", "-e", "none",
                "-I", "pkcs11", "-B", "eth0", "-S", "none", "-w", "0:1", "-D", "1080", "-R", "9000:x:22",
                "-P", "tag", "box"]
        self.assertEqual(P(argv), found("box"))

    def test_o_value_never_destination(self):
        self.assertEqual(P(["ssh", "-oProxyCommand=evil", "box"]), None)
        self.assertEqual(P(["ssh", "-o", "ServerAliveInterval=30", "box"]), found("box"))
        self.assertEqual(P(["ssh", "--", "-oProxyCommand=evil"]), None)

    def test_vscode_remote_ssh(self):
        argv = ["ssh", "-v", "-T", "-D", "54321", "-o", "ConnectTimeout=15", "devbox", "bash"]
        self.assertEqual(P(argv), found("devbox"))
        argv = [r"C:\Windows\System32\OpenSSH\ssh.exe", "-T", "-D", "61234", "-o", "ConnectTimeout=15",
                "devbox", "powershell"]
        self.assertEqual(P(argv), found("devbox"))

    def test_remote_command_kept_out(self):
        self.assertEqual(P(["ssh", "box", "ls", "-la", "-p", "9"]), found("box"))

    def test_uri(self):
        self.assertEqual(P(["ssh", "ssh://me@box:2222"]), found("box", "me", 2222))
        self.assertEqual(P(["ssh", "ssh://box"]), found("box"))
        self.assertEqual(P(["ssh", "-p", "22", "ssh://box:2222"]), found("box", None, 22))
        self.assertIsNone(P(["ssh", "ssh://box:0"]))
        self.assertIsNone(P(["ssh", "ssh://box:x"]))
        self.assertIsNone(P(["ssh", "ssh://box/path"]))
        self.assertIsNone(P(["ssh", "ssh://[::1]:22"]))

    def test_double_dash(self):
        self.assertEqual(P(["ssh", "-p", "2222", "--", "box", "-l", "x"]), found("box", None, 2222))


class Refused(unittest.TestCase):
    def test_not_a_login_session(self):
        for argv in (["ssh", "-W", "target:22", "jump"], ["ssh", "-Wtarget:22", "jump"],
                     ["ssh", "-G", "box"], ["ssh", "-V"], ["ssh", "-Q", "cipher"], ["ssh", "-O", "check", "box"],
                     ["ssh", "-N", "-f", "-L", "1:x:2", "box"], ["ssh", "-fN", "box"],
                     ["ssh", "-F", "/tmp/cfg", "box"], ["ssh", "-F/tmp/cfg", "box"]):
            self.assertIsNone(P(argv), argv)

    def test_foreground_tunnel_kept(self):
        self.assertEqual(P(["ssh", "-N", "-L", "1:x:2", "box"]), found("box"))

    def test_jump_hosts_skipped(self):
        self.assertIsNone(P(["ssh", "-J", "jump", "box"]))
        self.assertIsNone(P(["ssh", "-o", "ProxyJump=jump", "box"]))
        self.assertIsNone(P(["ssh", "-oproxycommand=nc x 22", "box"]))

    def test_git_scp_rsync_sftp(self):
        for argv in (["ssh", "git@code.example", "git-upload-pack 'me/repo.git'"],
                     ["ssh", "-o", "SendEnv=GIT_PROTOCOL", "git@code.example", "git-receive-pack", "'r.git'"],
                     ["ssh", "git@code.example", "git-upload-archive '/r'"],
                     ["ssh", "git@code.example", "git-lfs-authenticate r download"],
                     ["ssh", "git@code.example", "git-lfs-transfer r upload"],
                     ["ssh", "-x", "-oForwardAgent=no", "-l", "me", "box", "scp", "-t", "/tmp"],
                     ["ssh", "-l", "me", "box", "rsync", "--server", "-e.", "."],
                     ["ssh", "box", "/usr/bin/rsync --server"],
                     ["ssh", "-oForwardX11", "no", "-s", "box", "sftp"],
                     ["ssh", "box", "-s", "sftp"]):
            self.assertIsNone(P(argv), argv)

    def test_bad_user_and_port(self):
        for argv in (["ssh", "-l", "-x", "box"], ["ssh", "-l", "a b", "box"], ["ssh", "-l", "", "box"],
                     ["ssh", "-l", "me;rm", "box"], ["ssh", "-p", "0", "box"], ["ssh", "-p", "65536", "box"],
                     ["ssh", "-p", "22x", "box"], ["ssh", "-p", "+22", "box"], ["ssh", "@box"],
                     ["ssh", "a b@box"], ["ssh", "me@-box"], ["ssh", "-l"]):
            self.assertIsNone(P(argv), argv)

    def test_bad_destinations(self):
        for argv in (["ssh"], ["ssh", "-v"], ["ssh", "-"], ["ssh", "--", "-box"], ["ssh", "::1"],
                     ["ssh", "me@[::1]"], ["ssh", "fe80::1%eth0"], ["ssh", "box;id"], ["ssh", "$(id)"],
                     ["ssh", "box name"], ["ssh", "bo\x00x"], ["ssh", "b\u00f6x"], ["ssh", "box\n"]):
            self.assertIsNone(P(argv), argv)

    def test_unknown_option_and_program(self):
        self.assertIsNone(P(["ssh", "-Z", "box"]))
        self.assertIsNone(P(["sshd", "box"]))
        self.assertIsNone(P(["bash", "-c", "ssh box"]))
        self.assertIsNone(P([]))
        self.assertIsNone(P(None))
        self.assertIsNone(P(["ssh", 5]))

    def test_long_values_and_argv(self):
        self.assertIsNone(P(["ssh", "a" * 300]))
        self.assertIsNone(P(["ssh"] + ["-v"] * 5000 + ["box"]))


class PuttyPlink(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(P(["putty.exe", "-ssh", "me@box"]), found("box", "me"))
        self.assertEqual(P([r"C:\Program Files\PuTTY\PUTTY.EXE", "box"]), found("box"))
        self.assertEqual(P(["plink.exe", "-ssh", "-P", "2222", "-l", "me", "box"]), found("box", "me", 2222))
        self.assertEqual(P(["plink.exe", "-l", "me", "-P", "22", "box"]), found("box", "me", 22))

    def test_other_forms_skipped(self):
        for argv in (["putty.exe", "-load", "My session"], ["plink.exe", "-pw", "secret", "box"],
                     ["putty.exe", "-ssh", "box", "-P", "22"], ["plink.exe", "box", "ls"],
                     ["putty.exe", "-telnet", "box"], ["putty.exe", "-P", "99999", "box"],
                     ["putty.exe", "-l", "-x", "box"], ["putty.exe", "-P", "22", "-P", "23", "box"],
                     ["putty.exe"], ["putty.exe", "-ssh"], ["putty.exe", "-P"]):
            self.assertIsNone(P(argv), argv)


class NeverRuns(unittest.TestCase):
    def test_planted_values_are_data(self):
        # A planted command line is read as data: the answer only ever holds checked names and a number.
        for argv in (["ssh", "-oProxyCommand=touch /tmp/pwned", "box"], ["ssh", "box", "$(touch /tmp/pwned)"],
                     ["ssh", "`id`@box"], ["ssh", "-l", "$(id)", "box"]):
            r = P(argv)
            if r is not None:
                self.assertRegex(r["dest"], r"^[A-Za-z0-9._-]+\Z")
                self.assertTrue(r["user"] is None or isinstance(r["user"], str))
                self.assertEqual(set(r), {"dest", "user", "port"})


class LinuxProcs(unittest.TestCase):
    """The Linux reader reads a fake `/proc` (LOOPSTER_HUB_PROC_ROOT): only this user's ssh, putty and plink."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.env = dict(os.environ)
        os.environ.pop("LOOPSTER_HUB_PROCS", None)
        os.environ["LOOPSTER_HUB_PROC_ROOT"] = self.root

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.env)
        self.tmp.cleanup()

    def proc(self, pid, comm, argv):
        d = os.path.join(self.root, str(pid))
        os.makedirs(d)
        with open(os.path.join(d, "comm"), "w") as f:
            f.write(comm + "\n")
        with open(os.path.join(d, "cmdline"), "wb") as f:
            f.write(b"\0".join(a.encode() for a in argv) + b"\0")
        return d

    def test_own_ssh_listed_others_ignored(self):
        self.proc(101, "ssh", ["ssh", "-p", "2222", "me@server.example"])
        self.proc(102, "bash", ["bash"])
        self.proc(103, "plink", ["plink", "box"])
        os.makedirs(os.path.join(self.root, "self"))
        with open(os.path.join(self.root, "uptime"), "w") as f:
            f.write("1\n")
        got = sorted(hubfind.procs(system="linux"), key=lambda p: p["pid"])
        self.assertEqual(got, [{"pid": 101, "argv": ["ssh", "-p", "2222", "me@server.example"], "exe": "ssh"},
                               {"pid": 103, "argv": ["plink", "box"], "exe": "plink"}])

    def test_other_users_ssh_never_listed(self):
        self.proc(201, "ssh", ["ssh", "theirs.example"])
        real_uid = os.getuid()
        orig = hubfind.os.getuid
        hubfind.os.getuid = lambda: real_uid + 1
        try:
            self.assertEqual(hubfind.procs(system="linux"), [])
        finally:
            hubfind.os.getuid = orig

    def test_broken_entries_skipped(self):
        d = self.proc(301, "ssh", ["ssh", "box"])
        os.remove(os.path.join(d, "cmdline"))      # the process ended between the two reads
        self.proc(302, "ssh", [])                   # a kernel thread or a zombie: empty cmdline
        os.makedirs(os.path.join(self.root, "303"))  # no comm at all
        self.assertEqual(hubfind.procs(system="linux"), [])


class MacProcs(unittest.TestCase):
    """The macOS reader parses `ps -x -U <uid> -ww -o pid= -o args=` output (space-joined args)."""

    PS = "\n".join([
        "  101 /usr/bin/ssh -p 2222 me@server.example",
        "  102 -zsh",
        "  103 ssh -o ServerAliveInterval=30 box",
        "  104 ssh -oProxyCommand=nc box",
        "  105 ssh -F /tmp/my config box",
        "  106 ssh -J jump box",
        "  107 ssh -vJ jump box",
        "  108 ssh 'box'",
        "  109 ssh \"box\"",
        "  110 /Applications/Visual Studio Code.app/Contents/MacOS/Electron",
        "  111 ssh -i /Users/me/.ssh/id_rsa_jo box2",
        "garbage line",
        "  112",
        "",
    ])

    def test_parse_ps(self):
        got = hubfind.parse_ps(self.PS)
        self.assertEqual(got, [
            {"pid": 101, "argv": ["/usr/bin/ssh", "-p", "2222", "me@server.example"], "exe": "ssh"},
            {"pid": 111, "argv": ["ssh", "-i", "/Users/me/.ssh/id_rsa_jo", "box2"], "exe": "ssh"},
        ])

    def test_ps_command_reads_only_own_user(self):
        seen = {}

        def fake_run(argv):
            seen["argv"] = argv
            return self.PS
        orig = hubfind._run_ps
        hubfind._run_ps = fake_run
        env = dict(os.environ)
        os.environ.pop("LOOPSTER_HUB_PROCS", None)
        try:
            got = hubfind.procs(system="darwin")
        finally:
            hubfind._run_ps = orig
            os.environ.clear()
            os.environ.update(env)
        self.assertEqual(seen["argv"], ["ps", "-x", "-U", str(os.getuid()), "-ww", "-o", "pid=", "-o", "args="])
        self.assertEqual([p["pid"] for p in got], [101, 111])

    def test_ps_failure_is_empty(self):
        orig = hubfind._run_ps
        hubfind._run_ps = lambda argv: None
        try:
            self.assertEqual(hubfind.procs(system="darwin"), [])
        finally:
            hubfind._run_ps = orig


class WindowsProcs(unittest.TestCase):
    """The Windows reader's pure parts: the CommandLineToArgvW split, the token-SID owner match, the PowerShell
    fallback's output and the switch to a 60 s read when the ctypes reader fails (§ 1.1)."""

    ME = "S-1-5-21-1004336348-1177238915-682003330-1001"
    OTHER = "S-1-5-21-1004336348-1177238915-682003330-1002"

    def setUp(self):
        self.env = dict(os.environ)
        os.environ.pop("LOOPSTER_HUB_PROCS", None)
        self.orig = (hubfind._win_read, hubfind._run_powershell)
        hubfind._win_reset()

    def tearDown(self):
        hubfind._win_read, hubfind._run_powershell = self.orig
        hubfind._win_reset()
        os.environ.clear()
        os.environ.update(self.env)

    def test_split_like_commandlinetoargvw(self):
        split = hubfind.split_cmdline
        self.assertEqual(split(r'"C:\Program Files\OpenSSH\ssh.exe" -p 2222 me@box'),
                         [r"C:\Program Files\OpenSSH\ssh.exe", "-p", "2222", "me@box"])
        self.assertEqual(split(r"C:\Windows\System32\OpenSSH\ssh.exe  box  "),
                         [r"C:\Windows\System32\OpenSSH\ssh.exe", "box"])
        # Backslashes before a quote: 2n -> n and a quote mark; 2n+1 -> n and a literal quote; else literal.
        self.assertEqual(split(r'ssh a\\"b c" d'), ["ssh", "a\\b c", "d"])
        self.assertEqual(split(r'ssh a\"b c'), ["ssh", 'a"b', "c"])
        self.assertEqual(split(r"ssh a\\b"), ["ssh", r"a\\b"])
        self.assertEqual(split(r'ssh -i "C:\Users\me\.ssh\id ed" box'),
                         ["ssh", "-i", r"C:\Users\me\.ssh\id ed", "box"])
        # The program name ends at the next quote or space; backslashes there are plain characters.
        self.assertEqual(split('"C:\\x\\"box'), ["C:\\x\\", "box"])
        self.assertEqual(split('ssh "" box'), ["ssh", "", "box"])
        self.assertEqual(split('ssh "a""b"'), ["ssh", 'a"b'])
        self.assertEqual(split("ssh\tbox"), ["ssh", "box"])
        self.assertEqual(split(""), [])
        # A planted command line stays data: shell characters are plain argv text.
        self.assertEqual(split('ssh box & calc.exe | "x;y"'), ["ssh", "box", "&", "calc.exe", "|", "x;y"])

    def test_owner_match(self):
        m = hubfind.owner_match
        self.assertTrue(m(self.ME, self.ME))
        self.assertTrue(m(self.ME.lower(), self.ME))
        self.assertFalse(m(self.OTHER, self.ME))
        self.assertFalse(m("", ""))
        self.assertFalse(m(None, None))
        self.assertFalse(m(self.ME, None))
        self.assertFalse(m("S-1-5-21-*", "S-1-5-21-*"))

    def test_rows_keep_only_own_named_processes(self):
        raw = [(10, "ssh.exe", r"C:\Windows\System32\OpenSSH\ssh.exe me@box", self.ME),
               (11, "ssh.exe", "ssh.exe other@box", self.OTHER),
               (12, "cmd.exe", "cmd.exe /c ssh box", self.ME),
               (13, "PLINK.EXE", '"C:\\PuTTY\\plink.exe" -ssh me@box2', self.ME),
               (14, "ssh.exe", "", self.ME),
               (15, "ssh.exe", "ssh.exe " + "x" * (hubfind.MAX_ARG_LEN + 1), self.ME)]
        got = hubfind.win_rows(self.ME, raw)
        self.assertEqual(got, [
            {"pid": 10, "argv": [r"C:\Windows\System32\OpenSSH\ssh.exe", "me@box"], "exe": "ssh.exe"},
            {"pid": 13, "argv": ["C:\\PuTTY\\plink.exe", "-ssh", "me@box2"], "exe": "plink.exe"},
        ])
        self.assertEqual(hubfind.win_rows(None, raw), [])

    def test_parse_cim_output(self):
        import json
        text = json.dumps({"me": self.ME, "procs": [
            {"pid": 20, "name": "ssh.exe", "cmd": "ssh.exe -l me box", "sid": self.ME},
            {"pid": 21, "name": "ssh.exe", "cmd": "ssh.exe box", "sid": self.OTHER},
            {"pid": 22, "name": "ssh.exe", "cmd": None, "sid": self.ME},
            {"pid": "23", "name": "ssh.exe", "cmd": "ssh.exe box", "sid": self.ME}]})
        me, raw = hubfind.parse_cim(text)
        self.assertEqual(me, self.ME)
        self.assertEqual(hubfind.win_rows(me, raw), [{"pid": 20, "argv": ["ssh.exe", "-l", "me", "box"], "exe": "ssh.exe"}])
        # One process: PowerShell may print an object, not a list.
        one = json.dumps({"me": self.ME, "procs": {"pid": 30, "name": "ssh.exe", "cmd": "ssh.exe b", "sid": self.ME}})
        self.assertEqual([p["pid"] for p in hubfind.win_rows(*hubfind.parse_cim(one))], [30])
        for bad in ("", "not json", "[]", '{"procs": []}', '{"me": 5, "procs": []}', '{"me": "%s", "procs": 3}' % self.ME):
            self.assertIsNone(hubfind.parse_cim(bad), bad)

    def test_ctypes_reader_reads_every_15s(self):
        hubfind._win_read = lambda: (self.ME, [(40, "ssh.exe", "ssh.exe box", self.ME)])
        hubfind._run_powershell = lambda argv: self.fail("no fallback while ctypes works")
        self.assertEqual([p["pid"] for p in hubfind.procs(system="win32")], [40])
        self.assertEqual(hubfind.read_interval(), 15)

    def test_fallback_switches_to_60s(self):
        import json
        calls = []

        def broken():
            raise OSError("NtQueryInformationProcess: invalid info class")

        def fake_ps(argv):
            calls.append(argv)
            return json.dumps({"me": self.ME, "procs": [{"pid": 50, "name": "ssh.exe", "cmd": "ssh.exe box",
                                                         "sid": self.ME}]})
        hubfind._win_read = broken
        hubfind._run_powershell = fake_ps
        self.assertEqual([p["pid"] for p in hubfind.procs(system="win32", now=1000.0)], [50])
        self.assertEqual(hubfind.read_interval(), 60)
        self.assertEqual(calls[0][0].lower(), "powershell.exe")
        self.assertIn("Get-CimInstance Win32_Process", calls[0][-1])
        self.assertIn("GetOwnerSid", calls[0][-1])
        # Within 60 s the last answer is kept and PowerShell does not run again.
        self.assertEqual([p["pid"] for p in hubfind.procs(system="win32", now=1059.0)], [50])
        self.assertEqual(len(calls), 1)
        hubfind.procs(system="win32", now=1060.0)
        self.assertEqual(len(calls), 2)
        # The ctypes reader works again: back to 15 s.
        hubfind._win_read = lambda: (self.ME, [])
        self.assertEqual(hubfind.procs(system="win32", now=1125.0), [])
        self.assertEqual(hubfind.read_interval(), 15)

    def test_fallback_failure_is_empty(self):
        def broken():
            raise OSError("no snapshot")
        hubfind._win_read = broken
        hubfind._run_powershell = lambda argv: None
        self.assertEqual(hubfind.procs(system="win32", now=5.0), [])
        self.assertEqual(hubfind.read_interval(), 60)


class FixtureProcs(unittest.TestCase):
    """LOOPSTER_HUB_PROCS=<json file> replaces the readers with a fixture list (still filtered and checked)."""

    def test_fixture_list(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "procs.json")
            with open(path, "w") as f:
                json.dump([{"pid": 7, "argv": ["ssh", "box"], "exe": "ssh"},
                           {"pid": 8, "argv": ["vim"], "exe": "vim"},
                           {"pid": "x", "argv": ["ssh", "box"], "exe": "ssh"},
                           {"pid": 9, "argv": "ssh box", "exe": "ssh"},
                           {"pid": 10, "argv": ["C:\\ssh.exe", "box"], "exe": "SSH.EXE"}], f)
            env = dict(os.environ)
            os.environ["LOOPSTER_HUB_PROCS"] = path
            try:
                got = hubfind.procs(system="linux")
                os.environ["LOOPSTER_HUB_PROCS"] = os.path.join(tmp, "missing.json")
                missing = hubfind.procs(system="linux")
            finally:
                os.environ.clear()
                os.environ.update(env)
        self.assertEqual([p["pid"] for p in got], [7, 10])
        self.assertEqual(missing, [])


SSH_G_PLAIN = """user me
hostname box.example
port 22
hostkeyalias none
userknownhostsfile ~/.ssh/known_hosts ~/.ssh/known_hosts2
globalknownhostsfile /etc/ssh/ssh_known_hosts
proxyjump none
proxycommand none
"""


class Resolve(unittest.TestCase):
    """`resolve()` runs a stand-in `ssh -G` (LOOPSTER_HUB_SSH), never the real one, and checks what it reads (§ 1.3);
    `known()` asks a stand-in `ssh-keygen -F` (LOOPSTER_HUB_SSH_KEYGEN) about temporary known_hosts files only."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.env = dict(os.environ)
        self.home = os.path.join(self.dir, "home")
        os.makedirs(os.path.join(self.home, ".ssh"))
        self.out = os.path.join(self.dir, "ssh-g.txt")
        self.log = os.path.join(self.dir, "argv.log")
        ssh = os.path.join(self.dir, "ssh")
        with open(ssh, "w") as f:
            f.write('#!/bin/sh\nfor a in "$@"; do printf "%%s " "$a" >> "%s"; done; echo >> "%s"\n'
                    'cat "%s"\n' % (self.log, self.log, self.out))
        keygen = os.path.join(self.dir, "ssh-keygen")
        with open(keygen, "w") as f:
            f.write('#!/bin/sh\nfor a in "$@"; do printf "%%s " "$a" >> "%s"; done; echo >> "%s"\n'
                    '[ "$1" = "-F" ] && [ "$3" = "-f" ] || exit 2\n'
                    'grep -qxF -- "$2 ssh-ed25519 AAAA" "$4" || exit 1\necho "# Host $2 found: line 1"\n'
                    % (self.log, self.log))
        os.chmod(ssh, 0o755)
        os.chmod(keygen, 0o755)
        os.environ["HOME"] = self.home
        os.environ["LOOPSTER_HUB_SSH"] = ssh
        os.environ["LOOPSTER_HUB_SSH_KEYGEN"] = keygen
        hubfind.resolve_reset()

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.env)
        hubfind.resolve_reset()
        self.tmp.cleanup()

    def g(self, text):
        with open(self.out, "w") as f:
            f.write(text)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [line.split() for line in f.read().splitlines()]

    def known_hosts(self, *names):
        with open(os.path.join(self.home, ".ssh", "known_hosts"), "w") as f:
            f.write("".join("%s ssh-ed25519 AAAA\n" % n for n in names))

    def test_plain_alias(self):
        self.g(SSH_G_PLAIN)
        r = hubfind.resolve("box")
        self.assertEqual(r["identity"], "me@box.example:22")
        self.assertEqual((r["user"], r["hostname"], r["port"], r["hostkeyalias"], r["jump"]),
                         ("me", "box.example", 22, None, False))
        self.assertEqual(r["known_files"], [os.path.join(self.home, ".ssh", "known_hosts"),
                                            os.path.join(self.home, ".ssh", "known_hosts2"),
                                            "/etc/ssh/ssh_known_hosts"])
        # kept apart too, for the `-F none` argv of the probe (HUB-REMOTE § 1.4)
        self.assertEqual(r["known_user"], r["known_files"][:2])
        self.assertEqual(r["known_global"], ["/etc/ssh/ssh_known_hosts"])
        self.assertEqual(self.calls(), [["-G", "--", "box"]])

    def test_user_and_port_passed(self):
        self.g(SSH_G_PLAIN.replace("port 22", "port 2222"))
        r = hubfind.resolve("box", "me", 2222)
        self.assertEqual(r["identity"], "me@box.example:2222")
        self.assertEqual(self.calls(), [["-G", "-l", "me", "-p", "2222", "--", "box"]])

    def test_cached_ten_minutes(self):
        self.g(SSH_G_PLAIN)
        hubfind.resolve("box", now=1000)
        hubfind.resolve("box", now=1000 + 599)
        self.assertEqual(len(self.calls()), 1)
        hubfind.resolve("box", "me", now=1000 + 599)
        self.assertEqual(len(self.calls()), 2)
        hubfind.resolve("box", now=1000 + 601)
        self.assertEqual(len(self.calls()), 3)

    def test_jump_hosts_flagged(self):
        self.g(SSH_G_PLAIN.replace("proxyjump none", "proxyjump bastion"))
        self.assertTrue(hubfind.resolve("a")["jump"])
        hubfind.resolve_reset()
        self.g(SSH_G_PLAIN.replace("proxycommand none", "proxycommand nc -X 5 %h %p"))
        self.assertTrue(hubfind.resolve("a")["jump"])

    def test_jump_host_never_known(self):
        self.g(SSH_G_PLAIN.replace("proxyjump none", "proxyjump bastion"))
        self.known_hosts("box.example")
        r = hubfind.resolve("box")
        self.assertFalse(hubfind.known(r))
        self.assertFalse(any(c and c[0] == "-F" for c in self.calls()))

    def test_resolved_values_checked_again(self):
        for bad in (SSH_G_PLAIN.replace("user me", "user -oProxyCommand=x"),
                    SSH_G_PLAIN.replace("hostname box.example", "hostname -evil"),
                    SSH_G_PLAIN.replace("hostname box.example", "hostname a;b"),
                    SSH_G_PLAIN.replace("port 22", "port 70000"),
                    SSH_G_PLAIN.replace("port 22", "port x"),
                    SSH_G_PLAIN.replace("hostkeyalias none", "hostkeyalias -x"),
                    SSH_G_PLAIN.replace("hostname box.example\n", ""),
                    ""):
            hubfind.resolve_reset()
            self.g(bad)
            self.assertIsNone(hubfind.resolve("box"), bad)

    def test_bad_input_never_runs(self):
        self.assertIsNone(hubfind.resolve("-oProxyCommand=x"))
        self.assertIsNone(hubfind.resolve("box", "-x"))
        self.assertIsNone(hubfind.resolve("box", None, 0))
        self.assertEqual(self.calls(), [])

    def test_failing_ssh_is_none(self):
        os.environ["LOOPSTER_HUB_SSH"] = os.path.join(self.dir, "missing-ssh")
        self.assertIsNone(hubfind.resolve("box"))

    def test_known_port_22(self):
        self.g(SSH_G_PLAIN)
        self.known_hosts("box.example")
        self.assertTrue(hubfind.known(hubfind.resolve("box")))
        kh = os.path.join(self.home, ".ssh", "known_hosts")
        self.assertIn(["-F", "box.example", "-f", kh], self.calls())

    def test_known_other_port_bracketed(self):
        self.g(SSH_G_PLAIN.replace("port 22", "port 2222"))
        self.known_hosts("box.example")
        self.assertFalse(hubfind.known(hubfind.resolve("box")))
        self.known_hosts("[box.example]:2222")
        self.assertTrue(hubfind.known(hubfind.resolve("box")))

    def test_known_host_key_alias(self):
        self.g(SSH_G_PLAIN.replace("hostkeyalias none", "hostkeyalias boxkey").replace("port 22", "port 2222"))
        self.known_hosts("boxkey")
        r = hubfind.resolve("box")
        self.assertEqual(r["hostkeyalias"], "boxkey")
        self.assertTrue(hubfind.known(r))

    def test_unknown_and_missing_files(self):
        self.g(SSH_G_PLAIN)
        self.assertFalse(hubfind.known(hubfind.resolve("box")))
        # Missing files are not asked about; only the temporary home is ever named.
        for c in self.calls():
            if c and c[0] == "-F":
                self.assertTrue(c[3].startswith(self.home) or c[3] == "/etc/ssh/ssh_known_hosts", c)
        self.assertNotIn(os.path.join(self.home, ".ssh", "known_hosts2"), [c[3] for c in self.calls() if len(c) > 3])

    def test_no_write_under_ssh_dir(self):
        self.g(SSH_G_PLAIN)
        self.known_hosts("box.example")
        before = sorted(os.listdir(os.path.join(self.home, ".ssh")))
        hubfind.known(hubfind.resolve("box"))
        self.assertEqual(sorted(os.listdir(os.path.join(self.home, ".ssh"))), before)


PROBE_SSH = """#!/bin/sh
for a in "$@"; do printf '%%s\\n' "$a" >> "%(log)s"; done
echo ---- >> "%(log)s"
mode=$(cat "%(mode)s")
banner() { echo "debug1: Remote protocol version 2.0, remote software version $1" >&2; }
case "$mode" in
  allowed) banner "OpenSSH_8.9p1 Ubuntu-3ubuntu0.1"
           echo "debug1: Host '10.0.0.7' is known and matches the ED25519 host key." >&2
           echo '{"dump": 1, "kit_version": "4.12.0", "platforms": []}' ;;
  windows) banner "OpenSSH_for_Windows_8.1"; echo '{"dump": 1, "platforms": []}' ;;
  unforced) banner "OpenSSH_9.6"; echo '{"dump": 1, "forced": false, "platforms": []}' ;;
  notdump) banner "OpenSSH_9.6"; echo 'hello' ;;
  needkey) banner "OpenSSH_9.6"
           echo "debug1: Authentications that can continue: publickey,password" >&2
           echo "me@10.0.0.7: Permission denied (publickey,password)." >&2; exit 255 ;;
  hostkey) banner "dropbear_2022.83"
           echo "No ED25519 host key is known for [10.0.0.7]:2200 and you have requested strict checking." >&2
           echo "Host key verification failed." >&2; exit 255 ;;
  refused) echo "ssh: connect to host 10.0.0.7 port 2200: Connection refused" >&2; exit 255 ;;
  noname) echo "ssh: Could not resolve hostname box.example: Name or service not known" >&2; exit 255 ;;
  sleep) exec sleep 5 ;;
  bigerr) banner "OpenSSH_9.6"
          i=0; while [ $i -lt 3000 ]; do
            echo "debug3: padding line padding line padding line padding line padding line $i" >&2; i=$((i+1)); done
          echo "me@10.0.0.7: Permission denied (publickey)." >&2; exit 255 ;;
esac
"""

RESOLVED = {"identity": "me@10.0.0.7:2200", "user": "me", "hostname": "10.0.0.7", "port": 2200,
            "hostkeyalias": None, "jump": False, "known_user": ["/tmp/kh-user"], "known_global": ["/tmp/kh-global"],
            "known_files": ["/tmp/kh-user", "/tmp/kh-global"]}


class Probe(unittest.TestCase):
    """`probe()` runs the hub's summary poll against a stand-in `ssh` (LOOPSTER_HUB_SSH), never a real host, and keeps
    only the result, the machine's system and the banner (HUB-REMOTE § 1.4)."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.env = dict(os.environ)
        self.log = os.path.join(self.dir, "argv.log")
        self.mode = os.path.join(self.dir, "mode")
        ssh = os.path.join(self.dir, "ssh")
        with open(ssh, "w") as f:
            f.write(PROBE_SSH % {"log": self.log, "mode": self.mode})
        os.chmod(ssh, 0o755)
        os.environ["LOOPSTER_HUB_SSH"] = ssh

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.env)
        self.tmp.cleanup()

    def run_mode(self, mode, resolved=None, **kw):
        with open(self.mode, "w") as f:
            f.write(mode)
        return hubfind.probe(resolved or RESOLVED, key="/k/hub_ed25519", **kw)

    def calls(self):
        try:
            with open(self.log) as f:
                text = f.read()
        except OSError:
            return []
        return [c.strip("\n").split("\n") for c in text.split("----\n") if c.strip()]

    def test_exact_argv(self):
        self.run_mode("allowed")
        (argv,) = self.calls()
        self.assertEqual(argv[:9], ["-v", "-T", "-F", "none", "-l", "me", "-p", "2200",
                                    "-o"])
        for opt in ('UserKnownHostsFile="/tmp/kh-user"', 'GlobalKnownHostsFile="/tmp/kh-global"', "BatchMode=yes",
                    "StrictHostKeyChecking=yes", "IdentitiesOnly=yes", "IdentityAgent=none",
                    "PasswordAuthentication=no", "KbdInteractiveAuthentication=no", "ControlMaster=no",
                    "ControlPath=none", "UpdateHostKeys=no", "RemoteCommand=none"):
            self.assertEqual(argv[argv.index(opt) - 1], "-o", opt)
        self.assertEqual(argv[argv.index('IdentityFile="/k/hub_ed25519"') - 1], "-o")
        self.assertNotIn("-i", argv)
        self.assertEqual(argv[-3:-1], ["--", "10.0.0.7"])
        self.assertTrue(argv[-1].endswith("--dump summary"), argv[-1])

    def test_allowed(self):
        r = self.run_mode("allowed")
        self.assertEqual((r["result"], r["system"], r["banner"]), ("allowed", "posix", "OpenSSH_8.9p1"))
        self.assertEqual(r["dump"]["kit_version"], "4.12.0")

    def test_windows_banner(self):
        r = self.run_mode("windows")
        self.assertEqual((r["result"], r["system"], r["banner"]), ("allowed", "windows", "OpenSSH_for_Windows_8.1"))

    def test_each_result(self):
        for mode, result, system in (("needkey", "needs key", "posix"), ("hostkey", "host key", "unknown"),
                                     ("refused", "unreachable", "unknown"), ("noname", "unreachable", "unknown"),
                                     ("unforced", "unforced", "posix"), ("notdump", "error", "posix")):
            r = self.run_mode(mode)
            self.assertEqual((r["result"], r["system"]), (result, system), mode)
            self.assertNotIn("dump", r, mode)
            self.assertLessEqual(set(r), {"result", "system", "banner", "message"}, mode)
            self.assertNotIn("10.0.0.7", json.dumps(r) if mode != "notdump" else "", mode)

    def test_timeout_is_unreachable(self):
        r = self.run_mode("sleep", timeout=1)
        self.assertEqual(r["result"], "unreachable")

    def test_stderr_cap(self):
        """Only the first 64 KB of stderr is read: the banner is kept, the rest is never held in memory."""
        import hub
        r = self.run_mode("bigerr")
        self.assertEqual((r["system"], r["banner"]), ("posix", "OpenSSH_9.6"))
        self.assertEqual((r["result"], r["message"]), ("error", "ssh failed (exit 255)"))  # no stderr text kept
        ssh = [os.environ["LOOPSTER_HUB_SSH"]]
        rc, out, err, problem = hub.run_ssh(ssh, 10)
        self.assertEqual(rc, 255)
        self.assertLessEqual(len(err.encode("utf-8")), hub.MAX_STDERR)
        self.assertGreater(len(err), hub.MAX_STDERR - 8192)

    def test_never_probes_a_jump_host_or_a_bad_path(self):
        for bad in (dict(RESOLVED, jump=True), dict(RESOLVED, known_user=['/tmp/a"b']), None, {}):
            r = hubfind.probe(bad, key="/k/hub_ed25519")
            self.assertEqual(r["result"], "skipped")
        self.assertEqual(self.calls(), [])

    def test_banner_parsing(self):
        B = hubfind.parse_banner
        self.assertEqual(B("debug1: Remote protocol version 2.0, remote software version OpenSSH_9.6\n"),
                         ("posix", "OpenSSH_9.6"))
        self.assertEqual(B("debug1: Remote protocol version 2.0, remote software version OpenSSH_for_Windows_9.5\n"),
                         ("windows", "OpenSSH_for_Windows_9.5"))
        self.assertEqual(B("debug1: Remote protocol version 2.0, remote software version dropbear\n"),
                         ("unknown", "dropbear"))
        self.assertEqual(B("no banner"), ("unknown", None))
        self.assertEqual(B("remote software version $(id)\n"), ("unknown", None))
        self.assertEqual(B("remote software version " + "A" * 200 + "\n"), ("unknown", None))


def machine_r(host="build-box.example", user="me", port=22, alias=None):
    return {"identity": "%s@%s:%d" % (user, host, port), "user": user, "hostname": host, "port": port,
            "hostkeyalias": alias, "jump": False, "known_user": ["/h/.ssh/known_hosts"],
            "known_global": ["/etc/ssh/ssh_known_hosts"], "known_files": ["/h/.ssh/known_hosts"]}


class Machines(unittest.TestCase):
    """The remembered-machines file (HUB-REMOTE § 1.5)."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "hub-machines.json")

    def tearDown(self):
        self.tmp.cleanup()

    def store(self, taken=()):
        return hubfind.Machines(self.path, taken=taken)

    def test_round_trip_and_mode(self):
        m = self.store()
        with m.transaction():
            e = m.add("me@build-box", None, machine_r(), now=1000)
            m.allow(e["name"], now=1100, kit_version="4.12.0", os_name="posix")
        st = os.stat(self.path)
        if os.name != "nt":
            self.assertEqual(st.st_mode & 0o777, 0o600)
        again = self.store()
        self.assertIsNone(again.error)
        self.assertEqual(again.machines, m.machines)
        got = again.get("build-box")
        self.assertEqual((got["state"], got["control"], got["ssh"], got["host"], got["first_seen"], got["allowed_at"]),
                         ("allowed", "off", "me@build-box", "build-box.example", 1000, 1100))
        r = hubfind.machine_resolved(got)
        self.assertEqual((r["user"], r["hostname"], r["port"], r["known_user"], r["known_global"], r["jump"]),
                         ("me", "build-box.example", 22, ["/h/.ssh/known_hosts"], ["/etc/ssh/ssh_known_hosts"], False))
        with open(self.path) as f:
            self.assertEqual(json.load(f)["version"], 1)

    def test_missing_file_is_empty(self):
        m = self.store()
        self.assertEqual((m.machines, m.ignored, m.error), ([], [], None))
        self.assertFalse(os.path.exists(self.path))

    def test_broken_file_is_kept_aside(self):
        for text in ("{not json", '{"version": 1, "machines": [{"name": "x"}], "ignored": []}',
                     '{"version": 9, "machines": [], "ignored": []}', "[]"):
            with open(self.path, "w") as f:
                f.write(text)
            m = self.store()
            self.assertEqual(m.machines, [])
            self.assertTrue(m.error)
            self.assertFalse(os.path.exists(self.path))
            with open(self.path + ".bad") as f:
                self.assertEqual(f.read(), text)
            os.unlink(self.path + ".bad")

    def test_names_from_alias_or_host_and_clashes(self):
        m = self.store(taken=["box"])
        with m.transaction():
            a = m.add("me@build-box", None, machine_r(), now=1)  # typed alias
            b = m.add("build-box.example", None, machine_r(user="ci"), now=1)  # first label of the host
            c = m.add("box", None, machine_r(host="box.example"), now=1)  # hosts.conf name taken
            d = m.add("local", None, machine_r(host="local.example"), now=1)
            e = m.add("10.0.0.7", None, machine_r(host="10.0.0.7"), now=1)
        self.assertEqual([x["name"] for x in (a, b, c, d, e)], ["build-box", "build-box-2", "box-2", "local-2",
                                                               "10.0.0.7"])
        self.assertEqual(m.add("me@build-box", None, machine_r(), now=2)["name"], "build-box")  # same identity
        self.assertEqual(len(m.machines), 5)

    def test_resolved_values_refreshed(self):
        m = self.store()
        with m.transaction():
            m.add("box", None, machine_r(host="box.example"), now=1)
            m.add("box", None, machine_r(host="box.example", alias="box-key"), now=5)
        e = m.get("box")
        self.assertEqual((e["key_alias"], e["last_seen"]), ("box-key", 5))

    def test_found_dropped_ten_minutes_after_last_session(self):
        m = self.store()
        with m.transaction():
            m.add("a", None, machine_r(host="a.example"), now=0)
            m.add("b", None, machine_r(host="b.example"), now=0)
            m.allow("b", now=1, kit_version="4.12.0", os_name="posix")
        m.sessions_seen({"me@a.example:22"}, now=300)
        self.assertEqual(m.get("a")["last_seen"], 300)
        m.sessions_seen(set(), now=800)
        self.assertIsNotNone(m.get("a"))
        m.sessions_seen(set(), now=901)
        self.assertIsNone(m.get("a"))
        self.assertIsNotNone(m.get("b"))  # allowed stays with no session open

    def test_remove_with_open_pids(self):
        m = self.store()
        with m.transaction(now=100):  # the save drops rows whose 24 h ran out by then
            m.add("box", None, machine_r(host="box.example"), now=0)
            self.assertTrue(m.remove("box", pids=[4242, 4243], now=100))
        self.assertIsNone(m.get("box"))
        ident = "me@box.example:22"
        self.assertTrue(m.ignoring(ident, [4242], now=200))
        self.assertTrue(m.ignoring(ident, [4242, 4243], now=200))
        self.assertFalse(m.ignoring(ident, [4242, 5000], now=200))  # a new session finds it again
        self.assertFalse(m.ignoring(ident, [4242], now=100 + 86400 + 1))  # 24 h
        self.assertFalse(m.ignoring("me@other.example:22", [4242], now=200))
        self.assertFalse(m.remove("box", pids=[], now=100))
        again = self.store()
        self.assertEqual(again.ignored, [{"identity": ident, "pids": [4242, 4243], "until": 100 + 86400}])

    def test_not_now_hides_without_deleting(self):
        m = self.store()
        with m.transaction(now=10):
            m.add("box", None, machine_r(host="box.example"), now=0)
            self.assertTrue(m.hide("box", pids=[7], now=10))
        self.assertIsNotNone(m.get("box"))
        self.assertTrue(m.ignoring("me@box.example:22", [7], now=11))

    def test_thirty_machine_limit(self):
        m = self.store()
        with m.transaction():
            for i in range(hubfind.MAX_MACHINES):
                self.assertIsNotNone(m.add("m%d" % i, None, machine_r(host="m%d.example" % i), now=0))
            self.assertIsNone(m.add("extra", None, machine_r(host="extra.example"), now=0))
            self.assertTrue(m.full)
        self.assertEqual(len(self.store().machines), 30)
        with open(self.path) as f:
            data = json.load(f)
        data["machines"].append(dict(data["machines"][0], name="z31"))
        with open(self.path, "w") as f:
            json.dump(data, f)
        self.assertTrue(self.store().error)  # a file over the limit is broken

    def test_bad_resolved_values_are_refused(self):
        m = self.store()
        for bad in (dict(machine_r(), jump=True), dict(machine_r(), user="a b"), dict(machine_r(), port=0),
                    dict(machine_r(), known_user=['/a"b'])):
            self.assertIsNone(m.add("box", None, bad, now=0))
        self.assertEqual(m.machines, [])

    def test_control_and_ssh_port_kept(self):
        m = self.store()
        with m.transaction():
            m.add("me@box", 2222, machine_r(host="box.example", port=2222), now=0)
            self.assertTrue(m.set_control("box", "actions"))
            self.assertFalse(m.set_control("box", "root"))
        e = self.store().get("box")
        self.assertEqual((e["control"], e["ssh_port"], e["port"]), ("actions", 2222, 2222))



FINDER_SSH = """#!/bin/sh
dir="%(dir)s"
if [ "$1" = "-G" ]; then
  for a in "$@"; do dest="$a"; done
  echo "$dest" >> "$dir/resolved.log"
  [ -f "$dir/g-$dest" ] || exit 255
  cat "$dir/g-$dest"; exit 0
fi
host=""; next=""
for a in "$@"; do
  if [ "$next" = 1 ]; then host="$a"; next=2; fi
  [ "$a" = "--" ] && [ -z "$next" ] && next=1
done
echo "$host" >> "$dir/probes.log"
mode=$(cat "$dir/mode-$host" 2>/dev/null || echo needkey)
echo "debug1: Remote protocol version 2.0, remote software version OpenSSH_9.6" >&2
case "$mode" in
  allowed) echo '{"dump": 1, "kit_version": "4.12.0", "platforms": []}' ;;
  *) echo "me@$host: Permission denied (publickey)." >&2; exit 255 ;;
esac
"""

FINDER_KEYGEN = """#!/bin/sh
grep -q "^$2 " "$4" || exit 1
echo "# Host $2 found: line 1"
"""


class Finder(unittest.TestCase):
    """The finder loop (HUB-REMOTE § 1.6) with fixture processes, a stand-in `ssh` and `ssh-keygen` and a fake clock:
    never a real host, never this machine's `~/.ssh`."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.env = dict(os.environ)
        self.known = os.path.join(self.dir, "known_hosts")
        open(self.known, "w").close()
        for name, text in (("ssh", FINDER_SSH % {"dir": self.dir}), ("ssh-keygen", FINDER_KEYGEN)):
            path = os.path.join(self.dir, name)
            with open(path, "w") as f:
                f.write(text)
            os.chmod(path, 0o755)
        self.procs_file = os.path.join(self.dir, "procs.json")
        self.set_procs([])
        os.environ["HOME"] = os.path.join(self.dir, "home")
        os.environ["LOOPSTER_HUB_SSH"] = os.path.join(self.dir, "ssh")
        os.environ["LOOPSTER_HUB_SSH_KEYGEN"] = os.path.join(self.dir, "ssh-keygen")
        os.environ["LOOPSTER_HUB_PROCS"] = self.procs_file
        hubfind.resolve_reset()
        self.store = hubfind.Machines(os.path.join(self.dir, "hub-machines.json"))

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.env)
        hubfind.resolve_reset()
        self.tmp.cleanup()

    def machine(self, alias, host, known=True, jump=False, port=22):
        with open(os.path.join(self.dir, "g-" + alias), "w") as f:
            f.write("user me\nhostname %s\nport %d\nhostkeyalias none\nuserknownhostsfile %s\n"
                    "globalknownhostsfile none\nproxyjump %s\nproxycommand none\n"
                    % (host, port, self.known, "jump.example" if jump else "none"))
        if known:
            with open(self.known, "a") as f:
                f.write("%s ssh-ed25519 AAAA\n" % host)

    def mode(self, host, mode):
        with open(os.path.join(self.dir, "mode-" + host), "w") as f:
            f.write(mode)

    def set_procs(self, rows):
        with open(self.procs_file, "w") as f:
            json.dump([{"pid": pid, "argv": argv, "exe": argv[0]} for pid, argv in rows], f)

    def lines(self, name):
        try:
            with open(os.path.join(self.dir, name)) as f:
                return f.read().split()
        except OSError:
            return []

    def finder(self, **kw):
        kw.setdefault("key", os.path.join(self.dir, "hub_ed25519"))
        return hubfind.Finder(self.store, **kw)

    def test_found_then_allowed(self):
        self.machine("box", "box.example")
        self.set_procs([(100, ["ssh", "me@box"])])
        f = self.finder()
        view = f.tick(1000)
        e = self.store.get("box")
        self.assertEqual((e["state"], e["ssh"], e["host"]), ("found", "me@box", "box.example"))
        self.assertEqual([r["name"] for r in view["found"]], ["box"])
        self.assertEqual(view["found"][0]["result"], "needs key")
        self.assertEqual(self.lines("probes.log"), ["box.example"])
        f.tick(1005)  # before the next read: nothing runs
        self.assertEqual(len(self.lines("probes.log")), 1)
        self.mode("box.example", "allowed")
        f.tick(1015)
        e = hubfind.Machines(self.store.path).get("box")  # written to the file
        self.assertEqual((e["state"], e["os"], e["kit_version"], e["allowed_at"]),
                         ("allowed", "posix", "4.12.0", 1015))
        f.tick(1030)
        f.tick(1045)
        self.assertEqual(len(self.lines("probes.log")), 2)  # an allowed machine is the poller's, not the finder's
        self.assertEqual(f.tick(1060)["found"], [])

    def test_closed_session_keeps_allowed_drops_found(self):
        self.machine("box", "box.example")
        self.machine("other", "other.example")
        self.mode("box.example", "allowed")
        self.set_procs([(100, ["ssh", "me@box"]), (101, ["ssh", "other"])])
        f = self.finder()
        f.tick(1000)
        self.assertEqual(self.store.get("box")["state"], "allowed")
        self.assertEqual(self.store.get("other")["state"], "found")
        self.set_procs([])
        f.tick(1300)
        self.assertIsNotNone(self.store.get("other"))  # kept 10 minutes after its last session
        f.tick(1000 + hubfind.FOUND_KEEP + 30)
        self.assertIsNone(self.store.get("other"))
        self.assertEqual(self.store.get("box")["state"], "allowed")
        self.assertEqual(hubfind.Machines(self.store.path).get("box")["state"], "allowed")

    def test_skipped_sessions_and_hints(self):
        self.machine("box", "box.example")  # a hosts.conf host: no card
        self.machine("far", "far.example", jump=True)
        self.machine("new", "new.example", known=False)
        self.machine("putty-box", "putty.example", known=False)
        self.machine("keep", "keep.example")
        self.set_procs([(100, ["ssh", "me@box"]), (101, ["ssh", "far"]), (102, ["ssh", "new"]),
                        (103, ["putty.exe", "-ssh", "me@putty-box"]),
                        (106, ["ssh", "-o", "SetEnv=PW=s3cret-pw", "-i", "/x/s3cret-key", "keep"]),
                        (104, ["ssh", "-W", "x:22", "box"]), (105, ["ssh", "git@box", "git-upload-pack", "r"])])
        f = self.finder(hosts=[{"name": "box", "ssh": "me@box", "port": 22}])
        view = f.tick(1000)
        self.assertEqual([e["name"] for e in self.store.machines], ["keep"])
        self.assertEqual(self.lines("probes.log"), ["keep.example"])
        self.assertEqual(sorted((h["kind"], h["ssh"]) for h in view["hints"]),
                         [("jump", "far"), ("putty", "me@putty-box")])
        with open(self.store.path) as fh:
            text = fh.read()
        self.assertNotIn("s3cret", text + json.dumps(view) + repr(f.__dict__))

    def test_remove_and_not_now_hold_only_open_sessions(self):
        self.machine("box", "box.example")
        self.set_procs([(100, ["ssh", "box"])])
        f = self.finder()
        f.tick(1000)
        with self.store.transaction(1001):
            self.store.remove("box", [100], 1001)
        f.tick(1015)
        self.assertIsNone(self.store.get("box"))  # the session still open does not bring it back
        self.assertEqual(len(self.lines("probes.log")), 1)
        self.set_procs([(100, ["ssh", "box"]), (200, ["ssh", "box"])])
        f.tick(1030)
        self.assertEqual(self.store.get("box")["state"], "found")  # a new session finds it again
        with self.store.transaction(1031):
            self.store.hide("box", [100, 200], 1031)
        view = f.tick(1045)
        self.assertEqual(view["found"], [])  # "Not now": kept, not shown, not probed
        self.assertIsNotNone(self.store.get("box"))
        self.assertEqual(len(self.lines("probes.log")), 2)

    def test_probe_schedule_and_check_now(self):
        times = []
        rows = [{"pid": 100, "argv": ["ssh", "box"], "exe": "ssh"}]
        self.machine("box", "box.example")

        def fake_probe(resolved, key=None, ssh=None):
            times.append(clock[0])
            return {"result": "needs key", "system": "posix", "banner": "OpenSSH_9.6", "message": None}
        clock = [0]
        f = self.finder(procs_fn=lambda now=None: rows, probe_fn=fake_probe)
        for t in range(1000, 2200, 15):
            clock[0] = t
            f.tick(t)
        fast = [t for t in times if t < 1600]
        self.assertEqual(fast, list(range(1000, 1600, 15)))  # every 15 s for the first 10 minutes
        self.assertEqual([t for t in times if t >= 1600], [1885, 2185])  # then every 5 minutes while a session is open
        clock[0] = 2190
        self.assertTrue(f.check_now("box", 2190))
        self.assertFalse(f.check_now("box", 2192))  # at most once every 5 s
        f.tick(2190)
        self.assertEqual(times[-1], 2190)
        self.assertFalse(f.check_now("nobody", 2200))

    def test_flood_stops_at_the_limit(self):
        import threading
        import time as _time
        rows = []
        for i in range(hubfind.MAX_MACHINES + 10):
            self.machine("m%d" % i, "m%d.example" % i)
            rows.append({"pid": 1000 + i, "argv": ["ssh", "m%d" % i], "exe": "ssh"})
        for i in range(hubfind.MAX_DESTS + 20):
            rows.append({"pid": 5000 + i, "argv": ["ssh", "planted%d" % i], "exe": "ssh"})
        lock, now_running, most = threading.Lock(), [0], [0]

        def fake_probe(resolved, key=None, ssh=None):
            with lock:
                now_running[0] += 1
                most[0] = max(most[0], now_running[0])
            _time.sleep(0.02)
            with lock:
                now_running[0] -= 1
            return {"result": "needs key", "system": "unknown", "banner": None, "message": None}
        f = self.finder(procs_fn=lambda now=None: rows, probe_fn=fake_probe)
        view = f.tick(1000)
        self.assertEqual(len(self.store.machines), hubfind.MAX_MACHINES)
        self.assertTrue(view["full"])
        self.assertLessEqual(most[0], hubfind._hub().MAX_PARALLEL)
        self.assertGreater(most[0], 1)
        self.assertLessEqual(len(self.lines("resolved.log")), hubfind.MAX_DESTS)


def _web_server():
    sys.path.insert(0, os.path.join(KIT, "web"))
    import server
    return server


class ServerFinds(unittest.TestCase):
    """The finder in a real server on a free port (HUB-REMOTE § 1.6): hub mode only, fixture processes, a stand-in
    `ssh`; an allowed machine joins the poller with the hub keys and the `-F none` form; `hosts.conf` wins."""

    setUp, tearDown = Finder.setUp, Finder.tearDown
    machine, mode, set_procs, lines = Finder.machine, Finder.mode, Finder.set_procs, Finder.lines

    def serve(self, **kw):
        import threading
        root = os.path.join(self.dir, "projects")
        os.makedirs(root, exist_ok=True)
        httpd = _web_server().make_server(0, roots=[root], **kw)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return httpd

    def get(self, httpd, path):
        import http.client
        port = httpd.server_address[1]
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        c.request("GET", path, headers={"Host": "127.0.0.1:%d" % port})
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, json.loads(body)

    def wait(self, fn, timeout=20):
        import time as _time
        end = _time.time() + timeout
        while _time.time() < end:
            got = fn()
            if got:
                return got
            _time.sleep(0.05)
        self.fail("timed out waiting")

    def test_found_then_host_card(self):
        hub = hubfind._hub()
        conf = os.path.join(self.dir, "hosts.conf")
        with open(conf, "w") as f:
            f.write("[conf1]\nssh = conf1.example\n")
        os.chmod(conf, 0o600)
        path = os.path.join(self.dir, "machines.json")
        self.machine("box", "box.example")
        self.machine("conf1.example", "conf1.example")
        self.set_procs([(100, ["ssh", "me@box"]), (101, ["ssh", "conf1.example"])])
        httpd = self.serve(hosts=conf, find=True, machines=path, find_every=0.05)
        e = self.wait(lambda: hubfind.Machines(path).get("box"))
        self.assertEqual((e["state"], e["host"]), ("found", "box.example"))
        self.assertEqual([m["name"] for m in hubfind.Machines(path).machines], ["box"])  # hosts.conf wins
        self.wait(lambda: [r["name"] for r in httpd.hub_found["found"]] == ["box"])
        st, data = self.get(httpd, "/api/hub/hosts")
        self.assertEqual([h["name"] for h in data["hosts"]], ["local", "conf1"])  # found: no card yet
        self.mode("box.example", "allowed")

        def check_now():  # the page's Check now: refused within 5 s of the last probe
            with httpd.hub_find_lock:
                return httpd.hub_finder.check_now("box")
        self.wait(check_now)
        self.wait(lambda: hubfind.Machines(path).get("box")["state"] == "allowed")
        cards = self.wait(lambda: [h for h in self.get(httpd, "/api/hub/hosts")[1]["hosts"] if h["name"] == "box"])
        self.assertTrue(cards[0]["ok"], cards[0])
        self.assertEqual((cards[0]["kit_version"], cards[0]["control"], cards[0]["level"]), ("4.12.0", "off", "off"))
        hosts = {h["name"]: h for h in self.get(httpd, "/api/hub/hosts")[1]["hosts"]}
        self.assertIs(hosts["box"].get("remembered"), True)  # the page offers Remove from this hub on it
        self.assertNotIn("remembered", hosts["conf1"])  # a hosts.conf host is never removed from the page
        self.assertNotIn("remembered", hosts["local"])
        h = httpd.hub_poller.hosts["box"]
        self.assertEqual((h["identity"], h["control_identity"]),
                         (os.path.expanduser(hub.KEY_PATH), os.path.expanduser(hub.CTL_KEY_PATH)))
        argv = hub.ssh_argv(h, "x")
        self.assertEqual(argv[argv.index("-F") + 1], "none")
        self.assertEqual(argv[-2:], ["box.example", "x"])
        self.assertIn('IdentityFile="%s"' % os.path.expanduser(hub.CTL_KEY_PATH), hub.action_argv(h))
        self.assertEqual(httpd.hub_poller.order, ["conf1", "box"])
        with httpd.hub_find_lock:  # the hub-side level, changed the way the page changes it
            store = httpd.hub_finder.store
            with store.transaction():
                store.set_control("box", "actions")
        self.wait(lambda: httpd.hub_poller.hosts["box"]["control"] == "actions")
        self.assertEqual(hubfind.Machines(path).get("box")["control"], "actions")

    def test_hosts_conf_name_wins(self):
        hub = hubfind._hub()
        poller = hub.Poller([{"name": "box", "ssh": "box.example", "port": 22, "identity": None, "os": "auto",
                              "interval": 15, "timeout": 10, "control": "off", "control_identity": None}])
        r = {"identity": "me@b.example:22", "user": "me", "hostname": "b.example", "port": 22, "hostkeyalias": None,
             "jump": False, "known_user": [], "known_global": [], "known_files": []}
        found = hub.found_host({"name": "box", "ssh": "box", "os": "posix", "control": "full"}, r)
        poller.set_found([found])
        self.assertEqual(poller.order, ["box"])
        self.assertIsNone(poller.hosts["box"].get("resolved"))  # the hosts.conf host stays
        other = hub.found_host({"name": "b", "ssh": "b", "os": "windows", "control": "bogus"}, r)
        poller.set_found([other])
        self.assertEqual((poller.order, poller.hosts["b"]["os"], poller.hosts["b"]["control"]),
                         (["box", "b"], "windows", "off"))
        poller.set_found([])
        self.assertEqual(poller.order, ["box"])

    def test_plain_dashboard_reads_no_processes(self):
        import threading
        calls = []
        orig = hubfind.procs
        hubfind.procs = lambda *a, **k: calls.append(1) or []
        self.addCleanup(setattr, hubfind, "procs", orig)
        httpd = self.serve()
        st, _ = self.get(httpd, "/api/overview")
        self.assertEqual(st, 200)
        self.assertIsNone(httpd.hub_finder)
        conf = os.path.join(self.dir, "hosts.conf")
        with open(conf, "w") as f:
            f.write("")
        hub_only = self.serve(hosts=conf)  # hub mode without the finder (the tests of the other hub parts)
        self.assertIsNone(hub_only.hub_finder)
        self.assertEqual(calls, [])
        self.assertFalse([t for t in threading.enumerate() if t.name == "loopster-hub-finder"])



KEYS_KEYGEN = """#!/bin/sh
if [ "$1" = "-q" ]; then
  for a in "$@"; do f="$a"; done
  echo "made" > "$f"; echo "ssh-ed25519 AAAA made" > "$f.pub"; exit 0
fi
grep -q "^$2 " "$4" || exit 1
echo "# Host $2 found: line 1"
"""


class ServerMachines(unittest.TestCase):
    """The page's found list and machine actions (HUB-REMOTE § 1.8): `found` in /api/hub/hosts and every
    POST /api/hub/machines op with and without `hub.machines` / `hub.levels`; keys never replaced; the audit line."""

    ADMIN = "admin-token-for-hub-machines-" + "z" * 20
    setUp_finder, tearDown = Finder.setUp, Finder.tearDown
    machine, mode, set_procs = Finder.machine, Finder.mode, Finder.set_procs
    serve, get, wait = ServerFinds.serve, ServerFinds.get, ServerFinds.wait

    def setUp(self):
        self.setUp_finder()
        keygen = os.path.join(self.dir, "keygen2")
        with open(keygen, "w") as f:
            f.write(KEYS_KEYGEN)
        os.chmod(keygen, 0o755)
        os.environ["LOOPSTER_HUB_SSH_KEYGEN"] = keygen
        os.environ["LOOPSTER_WEB_STATE"] = os.path.join(self.dir, "state")
        import tokens
        self.tokens = tokens.Store(os.path.join(self.dir, "tokens.json"))

    def token(self, perms, **kw):
        return self.tokens.create("t%d" % len(self.tokens.list()), perms, **kw)[1]

    def req(self, httpd, method, path, body=None, token=None):
        import http.client
        port = httpd.server_address[1]
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        h = {"Host": "127.0.0.1:%d" % port}
        data = None
        if token:
            h["X-Loop-Token"] = token
        if method == "POST":
            data = json.dumps(body).encode()
            h.update({"Origin": "http://127.0.0.1:%d" % port, "Content-Type": "application/json",
                      "Content-Length": str(len(data))})
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, json.loads(raw) if raw else None

    def post(self, httpd, body, token):
        return self.req(httpd, "POST", "/api/hub/machines", body, token)

    def audit(self):
        try:
            with open(os.path.join(self.dir, "state", "hub-machines.log")) as f:
                return [json.loads(x) for x in f.read().splitlines()]
        except OSError:
            return []

    def test_found_list_and_ops_need_their_permissions(self):
        conf = os.path.join(self.dir, "hosts.conf")
        open(conf, "w").close()
        os.chmod(conf, 0o600)
        path = os.path.join(self.dir, "machines.json")
        self.machine("box", "box.example")
        self.set_procs([(100, ["ssh", "me@box"])])
        httpd = self.serve(hosts=conf, find=True, machines=path, find_every=0.05, token=self.ADMIN,
                           tokens_path=os.path.join(self.dir, "tokens.json"))
        self.wait(lambda: [r["name"] for r in httpd.hub_found["found"]] == ["box"])
        none, view = self.token(["hub.view"]), self.token(["hub.machines"])
        lv, lv_other = self.token(["hub.levels"]), self.token(["hub.levels"], hosts=["other"])
        # the found list: only with hub.machines
        for tok in (None, none):
            st, d = self.req(httpd, "GET", "/api/hub/hosts", token=tok)
            self.assertEqual(st, 200)
            self.assertNotIn("found", d)
        for tok in (view, self.ADMIN):
            st, d = self.req(httpd, "GET", "/api/hub/hosts", token=tok)
            self.assertEqual([r["name"] for r in d["found"]["found"]], ["box"])
            self.assertEqual(d["found"]["full"], False)
        # every op: refused without its permission, nothing logged
        for op in ("keys", "check", "hide", "remove"):
            st, d = self.post(httpd, {"op": op, "name": "box"}, none)
            self.assertEqual(st, 403, (op, d))
            st, d = self.post(httpd, {"op": op, "name": "box"}, lv)
            self.assertEqual(st, 403, (op, d))
        for tok in (view, lv_other):
            st, d = self.post(httpd, {"op": "level", "name": "box", "level": "actions"}, tok)
            self.assertEqual(st, 403, d)
        self.assertEqual(self.audit(), [])
        self.assertEqual(self.post(httpd, {"op": "bogus", "name": "box"}, view)[0], 400)
        self.assertEqual(self.post(httpd, {"op": "level", "name": "box", "level": "max"}, lv)[0], 400)
        self.assertEqual(self.post(httpd, {"op": "hide", "name": "nobody"}, view)[0], 404)
        # level (hub.levels): the hub's side for the machine
        st, d = self.post(httpd, {"op": "level", "name": "box", "level": "actions"}, lv)
        self.assertEqual(st, 200, d)
        with httpd.hub_find_lock:
            self.assertEqual(httpd.hub_finder.store.get("box")["control"], "actions")
        self.assertEqual(hubfind.Machines(path).get("box")["control"], "actions")
        # check (hub.machines): refused within 5 s of the last probe, then accepted
        self.wait(lambda: self.post(httpd, {"op": "check", "name": "box"}, view)[0] == 200, timeout=15)
        # keys: an existing key is never replaced, a missing one is made
        ssh_dir = os.path.join(os.environ["HOME"], ".ssh")
        os.makedirs(ssh_dir, exist_ok=True)
        read_key = os.path.join(ssh_dir, "loop_hub_ed25519")
        with open(read_key, "w") as f:
            f.write("KEEP")
        st, d = self.post(httpd, {"op": "keys"}, view)
        self.assertEqual(st, 200, d)
        self.assertEqual((d["created"], d["kept"]), (["control"], ["read"]), d)
        with open(read_key) as f:
            self.assertEqual(f.read(), "KEEP")
        self.assertTrue(os.path.exists(os.path.join(ssh_dir, "loop_hub_ctl_ed25519.pub")))
        st, d = self.post(httpd, {"op": "keys"}, view)
        self.assertEqual((d["created"], d["kept"]), ([], ["read", "control"]))
        # hide: off the found list for the sessions open now
        st, d = self.post(httpd, {"op": "hide", "name": "box"}, view)
        self.assertEqual(st, 200, d)
        self.wait(lambda: httpd.hub_found["found"] == [])
        # remove: gone from the file, the forget line for the machine
        st, d = self.post(httpd, {"op": "remove", "name": "box"}, view)
        self.assertEqual(st, 200, d)
        self.assertIn("hub forget --hub ", d["forget"])
        self.assertIsNone(hubfind.Machines(path).get("box"))
        # the audit line: time, op, machine, level, actor; never a token
        rows = self.audit()
        self.assertEqual([r["op"] for r in rows], ["level", "check", "keys", "keys", "hide", "remove"])
        self.assertEqual((rows[0]["machine"], rows[0]["level"]), ("box", "actions"))
        self.assertTrue(all(set(r) == {"t", "op", "machine", "level", "actor"} for r in rows), rows)
        self.assertTrue(rows[1]["actor"].startswith("web:"), rows[1])
        with open(os.path.join(self.dir, "state", "hub-machines.log")) as f:
            text = f.read()
        for tok in (view, lv, self.ADMIN):
            self.assertNotIn(tok, text)
        if os.name == "posix":
            self.assertEqual(os.stat(os.path.join(self.dir, "state", "hub-machines.log")).st_mode & 0o777, 0o600)

    def test_tokens_list_remembered_machines(self):
        conf = os.path.join(self.dir, "hosts.conf")
        with open(conf, "w") as f:
            f.write("[conf1]\nssh = conf1.example\n")
        os.chmod(conf, 0o600)
        kh = os.path.join(self.dir, "kithome")
        os.makedirs(kh)
        os.environ["LOOPSTER_HOME"] = kh
        os.rename(conf, os.path.join(kh, "hosts.conf"))
        m = hubfind.Machines(os.path.join(kh, "hub-machines.json"))
        with m.transaction(1000):
            m.add("me@build-box", None, machine_r(), now=1000)
        httpd = self.serve(token=self.ADMIN, tokens_path=os.path.join(self.dir, "tokens.json"))
        st, d = self.req(httpd, "GET", "/api/tokens", token=self.ADMIN)
        self.assertEqual((st, d["hosts"]), (200, ["conf1", "build-box"]), d)


if __name__ == "__main__":
    unittest.main()


def blob(seed):
    import base64
    import hub
    return base64.b64encode(hub.ED25519_HEAD + bytes([seed]) * 32).decode()


class PasteLines(unittest.TestCase):
    """The one line to paste on a found machine (HUB-REMOTE § 1.7) and the hint rows (§ 1.3)."""

    SAFE = __import__("re").compile(r"^[A-Za-z0-9 ._+/=-]*\Z")

    def test_lines_per_system(self):
        import hub
        r, c = blob(1), blob(2)
        lines = hub.paste_lines("hubby", r, c, "full")
        tail = "hub allow --hub hubby --level full --read %s --control %s" % (r, c)
        self.assertEqual(lines, {
            "posix": "~/.claude/loopster/bin/loopster " + tail,
            "cmd": '"%USERPROFILE%\\.claude\\loopster\\bin\\loopster.cmd" ' + tail,
            "powershell": '& "$env:USERPROFILE\\.claude\\loopster\\bin\\loopster.cmd" ' + tail})
        for kind, prefix in hub.PASTE_PREFIX.items():
            self.assertTrue(lines[kind].startswith(prefix + " "))
            self.assertRegex(lines[kind][len(prefix):], self.SAFE)
        # no level without hub.levels; no control key when there is none
        plain = hub.paste_lines("hubby", r, None, None)
        self.assertEqual(plain["posix"], "~/.claude/loopster/bin/loopster hub allow --hub hubby --read " + r)
        for bad in (("hu;b", r, c, None), ("hubby", "AAAA", c, None), ("hubby", r, "$(x)", None),
                    ("hubby", r, c, "full; rm"), ("hubby", r, c, "max"), ("", r, c, None)):
            with self.assertRaises(ValueError, msg=bad):
                hub.paste_lines(*bad)

    def test_pub_blob(self):
        import hub
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "k.pub")
            self.assertIsNone(hub.pub_blob(p))
            with open(p, "w") as f:
                f.write("ssh-ed25519 %s loop-hub\n" % blob(3))
            self.assertEqual(hub.pub_blob(p), blob(3))
            with open(p, "w") as f:
                f.write("ssh-ed25519 AAAA made\n")
            self.assertIsNone(hub.pub_blob(p))

    def test_found_view_rows_and_hints(self):
        import hub
        view = {"found": [{"name": "box", "ssh": "me@box", "system": "windows"},
                          {"name": "pi", "ssh": "pi", "system": "unknown", "control": "x"}],
                "hints": [{"kind": "jump", "ssh": "me@inner"}, {"kind": "putty", "ssh": "me@tty"}],
                "full": False, "error": None}
        out = hub.found_view(view, "hubby", blob(1), blob(2), {"box": "actions", "pi": None})
        box, pi = out["found"]
        self.assertEqual(box["line"], "cmd")
        self.assertIn("--level actions", box["lines"]["cmd"])
        self.assertEqual(pi["line"], "posix")
        self.assertNotIn("--level", pi["lines"]["posix"])
        self.assertEqual(out["keys"], {"read": True, "control": True})
        self.assertNotIn("lines", view["found"][0])  # the finder's view is not changed
        jump, putty = out["hints"]
        self.assertEqual(jump["text"], "Found me@inner, reached through another computer. The hub uses only its own "
                         "key and does not go that way. To show it here, add it to the hub's machine list by hand "
                         "(see the hub guide).")
        self.assertEqual(putty["text"], "Found me@tty from PuTTY. The hub's SSH does not know its host key yet: run "
                         "`ssh me@tty` once in a terminal and check the fingerprint.")
        # no read key yet: no line, the card offers "Create the hub keys"
        none = hub.found_view(view, "hubby", None, None, {})
        self.assertIsNone(none["found"][0]["lines"])
        self.assertEqual(none["keys"], {"read": False, "control": False})


class ServerPasteLines(unittest.TestCase):
    """/api/hub/hosts `found` rows carry the paste lines, the detected system's tab and the hint texts; `--level`
    only for a token holding `hub.levels` once a level was chosen (HUB-REMOTE § 1.7)."""

    ADMIN = ServerMachines.ADMIN
    setUp, tearDown, token, req, post = (ServerMachines.setUp, ServerMachines.tearDown, ServerMachines.token,
                                        ServerMachines.req, ServerMachines.post)
    setUp_finder, machine, mode, set_procs = Finder.setUp, Finder.machine, Finder.mode, Finder.set_procs
    serve, get, wait = ServerFinds.serve, ServerFinds.get, ServerFinds.wait

    def test_found_rows_carry_lines(self):
        conf = os.path.join(self.dir, "hosts.conf")
        open(conf, "w").close()
        os.chmod(conf, 0o600)
        self.machine("box", "box.example")
        self.set_procs([(100, ["ssh", "me@box"])])
        httpd = self.serve(hosts=conf, find=True, machines=os.path.join(self.dir, "machines.json"), find_every=0.05,
                           token=self.ADMIN, tokens_path=os.path.join(self.dir, "tokens.json"))
        self.wait(lambda: [r["name"] for r in httpd.hub_found["found"]] == ["box"])
        view, both = self.token(["hub.machines"]), self.token(["hub.machines", "hub.levels"])
        st, d = self.req(httpd, "GET", "/api/hub/hosts", token=view)
        self.assertEqual(st, 200, d)
        self.assertIsNone(d["found"]["found"][0]["lines"])  # no hub keys yet
        self.assertEqual(d["found"]["keys"], {"read": False, "control": False})
        ssh_dir = os.path.join(os.environ["HOME"], ".ssh")
        os.makedirs(ssh_dir, exist_ok=True)
        for name, seed in (("loop_hub_ed25519.pub", 1), ("loop_hub_ctl_ed25519.pub", 2)):
            with open(os.path.join(ssh_dir, name), "w") as f:
                f.write("ssh-ed25519 %s loop-hub\n" % blob(seed))
        self.assertEqual(self.post(httpd, {"op": "level", "name": "box", "level": "actions"}, both)[0], 200)
        st, d = self.req(httpd, "GET", "/api/hub/hosts", token=view)
        row = d["found"]["found"][0]
        self.assertEqual(row["line"], "posix")
        self.assertIn("--read %s --control %s" % (blob(1), blob(2)), row["lines"]["posix"])
        self.assertNotIn("--level", row["lines"]["posix"])
        self.assertEqual(d["found"]["keys"], {"read": True, "control": True})
        st, d = self.req(httpd, "GET", "/api/hub/hosts", token=both)
        for kind in ("posix", "cmd", "powershell"):
            self.assertIn(" --level actions --read ", d["found"]["found"][0]["lines"][kind])
