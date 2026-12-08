"""Hub transport tests (FEATURES § 10.8, S022): hosts.conf parsing, the ssh argv, a fake `ssh` that records its
argv and prints fixture dumps (caching, errors, back-off, cmd.exe detection), the `--dump` command on a fixture
platform (same objects as the read-only API, writes nothing) and the GET-only hub routes."""
import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(KIT, "engine"))
sys.path.insert(0, HERE)
import hub  # noqa: E402
import server as web_server  # noqa: E402
from test_model import BETA, rec, write  # noqa: E402

LOOPSTER_WEB = os.path.join(KIT, "web", "server.py")

FAKE_SSH = r'''
import json, os, sys, time
argv = sys.argv[1:]
with open(os.environ["FAKE_SSH_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps(argv) + "\n")
dest, cmd = argv[-2], argv[-1]
conf = json.load(open(os.environ["FAKE_SSH_CONF"], encoding="utf-8")).get(dest, {})
mode = conf.get("mode", "dump")
if mode == "cmd" and cmd.startswith("python3"):
    sys.stderr.write("'python3' is not recognized as an internal or external command,\n")
    sys.exit(1)
if mode == "sleep":
    time.sleep(30)
if mode == "big":
    sys.stdout.write("x" * (3 * 1024 * 1024))
    sys.exit(0)
if mode == "junk":
    sys.stdout.write("hello")
    sys.exit(0)
if mode == "schema":
    sys.stdout.write(json.dumps({"dump": 1, "platforms": [{"id": "bad id; rm"}]}))
    sys.exit(0)
if mode == "hostkey":
    sys.stderr.write("No ED25519 host key is known for x and you have requested strict checking.\n"
                     "Host key verification failed.\n")
    sys.exit(255)
if mode == "old":
    sys.stderr.write("usage: server.py [-h]\nloop_web.py: error: unrecognized arguments: --dump summary\n")
    sys.exit(2)
dump = {"dump": 1, "kit_version": "4.1.0", "host_label": dest, "generated": 1, "tz": None, "extra": "dropped",
        "platforms": [{"id": "plat-1a2b3c", "name": "plat", "runner": True, "done": 2, "total": 5,
                       "running": ["S003"], "secret": "dropped", "program": "p" * 9000}]}
if " platform " in cmd:
    dump.update(snapshot={"program": "p"}, tree={"programs": []}, log={"events": [], "offset": 0})
sys.stdout.write(json.dumps(dump))
'''

HOSTS = """# hub hosts
[build-box]
ssh      = loop@build-box.example.net   # user@host
port     = 2222
identity = ~/.ssh/loop_hub_ed25519
os       = auto
interval = 15s
timeout  = 10s

[win]
ssh = me@winbox
os = windows
"""


def host(**kw):
    h = {"name": "h1", "ssh": "h1", "port": 22, "identity": None, "os": "posix", "interval": 15, "timeout": 10,
         "control": "off"}
    h.update(kw)
    return h


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class ParseTest(unittest.TestCase):
    def test_good_file(self):
        hosts = hub.parse_hosts(HOSTS)
        self.assertEqual([h["name"] for h in hosts], ["build-box", "win"])
        b, w = hosts
        self.assertEqual((b["ssh"], b["port"], b["identity"], b["os"], b["interval"], b["timeout"], b["control"]),
                         ("loop@build-box.example.net", 2222, "~/.ssh/loop_hub_ed25519", "auto", 15, 10, "off"))
        self.assertEqual((w["port"], w["os"], w["interval"], w["timeout"]), (22, "windows", 15, 10))
        self.assertEqual(hub.parse_hosts("[a]\nssh = a\ninterval = 2m\ncontrol = actions\n")[0]["interval"], 120)

    def test_refused(self):
        bad = ["[a]\nssh = -oProxyCommand=touch /tmp/x\n", "[a]\nssh = a b\n", "[a]\nssh = a;b\n",
               "[a]\nssh = -oProxyCommand=x\n", "[a]\nssh = a$(id)\n", "[a]\nssh = a\nproxy = x\n",
               "[a]\nssh = a\ninterval = 4s\n", "[a]\nssh = a\nport = 0\n", "[a]\nssh = a\nos = dos\n",
               "[a]\nssh = a\nidentity = -oX\n", "[a]\nssh = a\ncontrol = yes\n", "[local]\nssh = a\n",
               "[a b]\nssh = a\n", "[a]\nssh = a\n[a]\nssh = b\n", "[a]\nport = 22\n", "ssh = a\n",
               "".join("[h%d]\nssh = h\n" % i for i in range(21))]
        for text in bad:
            with self.subTest(text=text[:40]):
                self.assertRaises(hub.HostsError, hub.parse_hosts, text)

    def test_read_hosts_mode(self):
        if os.name == "nt":
            self.skipTest("POSIX file modes")
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        p = os.path.join(d, "hosts.conf")
        write(p, HOSTS)
        os.chmod(p, 0o600)
        self.assertEqual(len(hub.read_hosts(p)), 2)
        os.chmod(p, 0o666)
        self.assertRaises(hub.HostsError, hub.read_hosts, p)
        self.assertRaises(hub.HostsError, hub.read_hosts, os.path.join(d, "missing.conf"))


class ArgvTest(unittest.TestCase):
    def test_exact_options(self):
        h = hub.parse_hosts(HOSTS)[0]
        argv = hub.ssh_argv(h, hub.remote_command(h), ssh=["ssh"])
        self.assertEqual(argv, [
            "ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ForwardAgent=no",
            "-o", "ForwardX11=no", "-o", "ClearAllForwardings=yes", "-o", "PermitLocalCommand=no",
            "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2",
            "-o", "IdentitiesOnly=yes", "-i", os.path.expanduser("~/.ssh/loop_hub_ed25519"),
            "-p", "2222", "--", "loop@build-box.example.net",
            "python3 -B ~/.claude/loop-kit/web/loop_web.py --dump summary"])

    def test_remote_commands(self):
        h = host()
        self.assertEqual(hub.remote_command(h, "platform", "plat-1a2b3c"),
                         "python3 -B ~/.claude/loop-kit/web/loop_web.py --dump platform plat-1a2b3c")
        self.assertEqual(hub.remote_command(host(os="windows")),
                         'py -3 -B "%USERPROFILE%\\.claude\\loop-kit\\web\\loop_web.py" --dump summary')
        for bad in ("a b", "x;y", "$(id)", "", None, "-x" * 100):
            self.assertRaises(ValueError, hub.remote_command, h, "platform", bad)
        self.assertRaises(ValueError, hub.remote_command, h, "shell")
        self.assertNotIn("-A", hub.ssh_argv(h, "x", ssh=["ssh"]))


class FakeSsh(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="loop-hub-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.script = os.path.join(self.d, "fake_ssh.py")
        write(self.script, FAKE_SSH)
        self.log = os.path.join(self.d, "argv.log")
        self.conf = os.path.join(self.d, "conf.json")
        self.configure({})
        old = {k: os.environ.get(k) for k in ("FAKE_SSH_LOG", "FAKE_SSH_CONF")}
        os.environ.update(FAKE_SSH_LOG=self.log, FAKE_SSH_CONF=self.conf)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in old.items()])
        self.ssh = [sys.executable, "-B", self.script]

    def configure(self, conf):
        write(self.conf, json.dumps(conf))

    def calls(self):
        try:
            with open(self.log, encoding="utf-8") as f:
                return [json.loads(x) for x in f]
        except OSError:
            return []


class PollTest(FakeSsh):
    def test_ok_dump_sanitised_and_cached(self):
        clock = Clock()
        p = hub.Poller([host()], ssh=self.ssh, clock=clock)
        c = p.cards()[0]
        self.assertTrue(c["ok"], c)
        self.assertEqual(c["kit_version"], "4.1.0")
        row = c["platforms"][0]
        self.assertNotIn("secret", row)
        self.assertEqual(len(row["program"]), hub.STR_MAX)
        self.assertEqual(len(self.calls()), 1)
        argv = self.calls()[0]
        self.assertEqual(argv[-1], "python3 -B ~/.claude/loop-kit/web/loop_web.py --dump summary")
        self.assertIn("BatchMode=yes", argv)
        clock.t += 5
        p.cards()  # second page load within interval: no new ssh
        self.assertEqual(len(self.calls()), 1)
        clock.t += 15
        p.cards()
        self.assertEqual(len(self.calls()), 2)

    def test_platform_scope(self):
        p = hub.Poller([host()], ssh=self.ssh, clock=Clock())
        e = p.entry("h1", "platform", "plat-1a2b3c")
        self.assertIsNone(e["error"])
        self.assertEqual(set(e["data"]) >= {"snapshot", "tree", "log"}, True)
        self.assertTrue(self.calls()[0][-1].endswith("--dump platform plat-1a2b3c"))

    def test_errors_and_backoff(self):
        cases = {"junk": "not JSON", "schema": "bad platform row", "hostkey": "host key not known: run `ssh h1`",
                 "old": "kit 3.x on h1: update it to 4.0", "big": "larger than 2 MB"}
        for mode, msg in cases.items():
            with self.subTest(mode=mode):
                self.configure({"h1": {"mode": mode}})
                clock = Clock()
                p = hub.Poller([host()], ssh=self.ssh, clock=clock)
                c = p.card("h1")
                self.assertFalse(c["ok"])
                self.assertIn(msg, c["error"])
                self.assertEqual(c["retry_at"], clock.t + 30)  # 2 × interval

    def test_backoff_doubles_and_keeps_last_good(self):
        clock = Clock()
        p = hub.Poller([host()], ssh=self.ssh, clock=clock)
        self.assertTrue(p.card("h1")["ok"])
        good_at = p.card("h1")["updated"]
        self.configure({"h1": {"mode": "junk"}})
        clock.t += 15
        c = p.card("h1")
        self.assertFalse(c["ok"])
        self.assertEqual(c["platforms"][0]["id"], "plat-1a2b3c")  # last good data kept
        self.assertEqual(c["updated"], good_at)
        n = len(self.calls())
        clock.t += 29
        p.card("h1")
        self.assertEqual(len(self.calls()), n)  # still backing off
        clock.t += 1
        c = p.card("h1")
        self.assertEqual(c["retry_at"], clock.t + 60)  # doubled
        for _ in range(8):
            clock.t = c["retry_at"]
            c = p.card("h1")
        self.assertEqual(c["retry_at"] - clock.t, hub.BACKOFF_MAX)

    def test_timeout(self):
        self.configure({"h1": {"mode": "sleep"}})
        p = hub.Poller([host(timeout=1)], ssh=self.ssh, clock=Clock())
        c = p.card("h1")
        self.assertIn("timed out after 3 s", c["error"])

    def test_auto_detects_windows(self):
        self.configure({"h1": {"mode": "cmd"}})
        p = hub.Poller([host(os="auto")], ssh=self.ssh, clock=Clock())
        self.assertTrue(p.card("h1")["ok"])
        cmds = [a[-1] for a in self.calls()]
        self.assertTrue(cmds[0].startswith("python3 "))
        self.assertTrue(cmds[1].startswith('py -3 -B "%USERPROFILE%'))
        self.assertEqual(p.card("h1")["os"], "windows")

    def test_no_shell(self):
        if os.name == "nt":
            self.skipTest("PATH lookup of a script")
        bindir = os.path.join(self.d, "bin")
        write(os.path.join(bindir, "ssh"), "#!%s\n%s" % (sys.executable, FAKE_SSH))
        os.chmod(os.path.join(bindir, "ssh"), 0o755)
        old = os.environ["PATH"]
        os.environ["PATH"] = bindir + os.pathsep + old
        self.addCleanup(os.environ.__setitem__, "PATH", old)
        self.assertTrue(hub.Poller([host(ssh="a@b")], clock=Clock()).card("h1")["ok"])
        self.assertEqual(self.calls()[0][-2:], ["a@b", "python3 -B ~/.claude/loop-kit/web/loop_web.py --dump summary"])

    def test_cli_test_and_key(self):
        conf = os.path.join(self.d, "hosts.conf")
        write(conf, "[h1]\nssh = h1\n[h2]\nssh = h2\n")
        os.chmod(conf, 0o600)
        self.configure({"h2": {"mode": "hostkey"}})
        env = dict(os.environ, LOOPSTER_HUB_SSH=self.script if os.name != "nt" else "")
        if os.name == "nt":
            self.skipTest("a .py is not an executable on Windows")
        os.chmod(self.script, 0o755)
        write(self.script, "#!%s\n%s" % (sys.executable, FAKE_SSH))
        done = subprocess.run([sys.executable, "-B", os.path.join(KIT, "engine", "hub.py"), "test", conf],
                              env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertRegex(done.stdout, r"h1\s+ok\s+kit 4.1.0, 1 platform")
        self.assertRegex(done.stdout, r"h2\s+FAIL host key not known")
        keygen = os.path.join(self.d, "ssh-keygen")
        write(keygen, "#!/bin/sh\nf=\"\"; while [ $# -gt 0 ]; do [ \"$1\" = -f ] && f=$2; shift; done\n"
                      "echo PRIVATE > \"$f\"; echo 'ssh-ed25519 AAAAC3Nza1 loop-hub' > \"$f.pub\"\n")
        os.chmod(keygen, 0o755)
        key = os.path.join(self.d, "keys", "hub_key")
        done = subprocess.run([sys.executable, "-B", os.path.join(KIT, "engine", "hub.py"), "key", "--key", key],
                              env=dict(env, LOOPSTER_HUB_SSH_KEYGEN=keygen), capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('command="python3 -B ~/.claude/loop-kit/web/loop_web.py --dump",restrict ssh-ed25519 '
                      'AAAAC3Nza1 loop-hub', done.stdout)
        self.assertIn('command="py -3 -B \\"%USERPROFILE%', done.stdout)
        self.assertNotIn("PRIVATE", done.stdout)


def git(root, *args):
    subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false"] + list(args), check=True, capture_output=True)


def steady_tree(tree):
    """TREE without the fields computed from the clock (projection points, hour buckets, projected finish):
    the dump child and this process may build the tree a second apart (S024: flaky across a second boundary)."""
    t = json.loads(json.dumps(tree))
    series = (t.get("aggregates") or {}).get("series") or {}
    for k in ("projection", "tokens_per_hour"):
        if k in series:
            series[k] = len(series[k]) > 0
    build = (t.get("status") or {}).get("build")
    if isinstance(build, dict) and "projected_finish" in build:
        build["projected_finish"] = build["projected_finish"] is not None
    return t


class DumpTest(FakeSsh):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="loop-hub-dump-")
        root = cls.root = os.path.realpath(os.path.join(cls.tmp, "plat"))
        lp = os.path.join(root, "loopster")
        write(os.path.join(lp, "runner.sh"), "#!/bin/bash\n")
        write(os.path.join(lp, "TASKS.md"), BETA)
        write(os.path.join(lp, "metrics.jsonl"), json.dumps(rec("x-beta", "S001", "done", 120, 50, "haiku-low")) + "\n")
        write(os.path.join(lp, "loopster.log"), "[2026-11-02 09:00:00 UTC] --- iteration 1 [x-beta]: step S001\n"
              "[2026-11-02 10:00:00 UTC] step done: S001 [x-beta]\n")
        git(root, "init", "-q")
        git(root, "add", "loopster")
        git(root, "commit", "-q", "-m", "chore(loopster): start program x-beta")
        cls.pid = web_server.platform_id(root)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def tree_state(self):
        out = {}
        for d, dirs, fs in os.walk(self.root):
            for f in fs:
                p = os.path.join(d, f)
                out[os.path.relpath(p, self.root)] = os.stat(p).st_mtime_ns
        return out

    def run_dump(self, *args, env=None):
        done = subprocess.run([sys.executable, "-B", LOOPSTER_WEB, "--root", self.root, "--dump"] + list(args),
                              env=dict(os.environ, **(env or {})), capture_output=True, text=True, timeout=120)
        return done.returncode, json.loads(done.stdout)

    def test_scope_parsing(self):
        S = web_server.dump_scope
        self.assertEqual(S([], {}), ("summary", None))
        self.assertEqual(S(["platform", "a-1"], {}), ("platform", "a-1"))
        self.assertEqual(S(["platform", "a b"], {}), ("summary", None))
        env = lambda c: {"SSH_ORIGINAL_COMMAND": c}  # noqa: E731
        self.assertEqual(S([], env(hub.POSIX_CMD + " platform x-1a")), ("platform", "x-1a"))
        self.assertEqual(S([], env(hub.WINDOWS_CMD + " platform x-1a")), ("platform", "x-1a"))
        self.assertEqual(S([], env(hub.POSIX_CMD + " summary")), ("summary", None))
        for junk in ("rm -rf ~", "--dump platform x; id", "--dump platform $(id)", "--dump platform x y",
                     "--dump tree x", "bash -i"):
            self.assertEqual(S([], env(junk)), ("summary", None), junk)

    def test_dump_equals_api_and_writes_nothing(self):
        before = self.tree_state()
        code, summ = self.run_dump()
        self.assertEqual(code, 0)
        self.assertEqual(summ["dump"], 1)
        self.assertEqual(set(summ) >= {"kit_version", "host_label", "generated", "tz", "platforms"}, True)
        row = summ["platforms"][0]
        api = web_server.Platform(self.root, ["arg"]).summary()
        for k, v in api.items():
            self.assertEqual(row[k], v, k)
        self.assertEqual((row["done"], row["total"], row["runner"]), (api["steps_done"], api["steps_total"], False))
        code, full = self.run_dump(env={"SSH_ORIGINAL_COMMAND": hub.POSIX_CMD + " platform " + self.pid})
        self.assertEqual(code, 0)
        plat = web_server.Platform(self.root, ["arg"])
        self.assertEqual(steady_tree(full["tree"]), steady_tree(json.loads(plat.tree()[2].decode())))
        self.assertEqual(full["log"], plat.log(200))
        snap = plat.snapshot()
        for k in ("program", "steps_total", "steps_done", "tree_version"):
            self.assertEqual(full["snapshot"][k], snap[k], k)
        self.assertEqual(hub.check_dump(full, "platform")["tree"], full["tree"])
        code, bad = self.run_dump("platform", "nope-000000")
        self.assertEqual((code, bad["error"]), (2, "unknown platform"))
        self.assertEqual(self.tree_state(), before)
        self.assertFalse([d for d, _, _ in os.walk(self.root) if d.endswith("__pycache__")])

    def test_hub_routes(self):
        self.configure({"h2": {"mode": "hostkey"}})
        conf = os.path.join(self.d, "hosts.conf")
        write(conf, "[h1]\nssh = h1\n[h2]\nssh = h2\n")
        if os.name != "nt":
            os.chmod(conf, 0o600)
        httpd = web_server.make_server(0, roots=[self.root], hosts=conf, ssh=self.ssh)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        port = httpd.server_address[1]

        def get(path, method="GET"):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
            c.request(method, path, headers={"Host": "127.0.0.1:%d" % port})
            r = c.getresponse()
            body = r.read()
            c.close()
            return r.status, body

        st, body = get("/api/hub/hosts")
        self.assertEqual(st, 200)
        data = json.loads(body)
        self.assertTrue(data["read_only"])
        names = [(h["name"], h["ok"]) for h in data["hosts"]]
        self.assertEqual(names, [("local", True), ("h1", True), ("h2", False)])
        self.assertEqual(data["hosts"][0]["platforms"][0]["id"], self.pid)
        self.assertIn("host key not known", data["hosts"][2]["error"])
        st, body = get("/api/hub/platform?h=h1&p=plat-1a2b3c")
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body)["tree"], {"programs": []})
        st, body = get("/api/hub/platform?h=local&p=" + self.pid)
        self.assertEqual((st, json.loads(body)["tree"]["programs"][0]["slug"]), (200, "x-beta"))
        self.assertEqual(get("/api/hub/platform?h=nope&p=x")[0], 404)
        self.assertEqual(get("/api/hub/platform?h=h1&p=a%20b")[0], 400)
        self.assertNotEqual(get("/api/hub/hosts", "POST")[0], 200)
        self.assertEqual([r for r in web_server.POST_ROUTES if "hub" in r], ["/api/hub/action"])  # § 12.7 only
        plain = web_server.make_server(0, roots=[self.root])
        self.addCleanup(plain.server_close)
        self.assertIsNone(plain.hub_poller)


if __name__ == "__main__":
    unittest.main()
