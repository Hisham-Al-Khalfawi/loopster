"""T4 integration test (S054, FEATURES § 13): admin and scoped tokens working together on fixture platforms and
the hub, once with the tokens made by the bash CLI (`kit/bin/loopster token …`) and POSIX remotes, once with the
PowerShell CLI (`kit/bin/loopster.ps1 token …`) and Windows remotes (`os = windows`, the Windows control command).

Two local fixture platforms (alpha, beta) under one server (a free port), two remote fixture platforms reached
through a fake `ssh` that runs the REAL `server.py --remote-action` with its own `LOOPSTER_POLICY`: host `ha`
(remote cap `full`) and host `hb` (remote cap `actions`). The tokens live in a temp `<kit home>/tokens.json` that
the CLI writes and the server reads. The flow:

1. a viewer token reads the token-only views (sessions, chat, the hub's accounts and sessions parts, a hub read
   verb) but every write answers 403 naming the permission, and nothing changes;
2. an operator token pauses platform A and the remote host at `actions`, and cannot use a `full` verb;
3. an editor token appends a step on the `full` host; the `actions` host still refuses it;
4. a token scoped to platform A pauses A and is refused on B; without sessions.view the hub cards lose their
   accounts and sessions;
5. a revoked token's next request answers 401 "token revoked" (4.1 has no token-bearing stream route: `/events`
   needs no token and the Work view / Live screen routes come later, so there is no open stream to close);
6. an expired token answers 401 "token expired";
7. the admin token still does everything, and sees every token with its state;
8. no secret is written into any log, audit line or answer other than the CLI's create.

No real platform, ssh or claude is touched. Slow (CLI processes, two flows): `run.py --slow` or `--all`.
"""
import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(KIT / "web"))
sys.path.insert(0, str(KIT / "engine"))
import server as web_server  # noqa: E402
import hub  # noqa: E402
import scheduled  # noqa: E402
import test_controls_api as base  # noqa: E402
from slowmark import slow  # noqa: E402
from test_hub_action import FAKE_SSH  # noqa: E402

TOKEN = "t4-integration-admin-token-0123456789abcdef"
WIN = os.name == "nt"
FAKE_CLAUDE = "#!/usr/bin/env python3\nprint('[]')\n"   # `claude agents --json`: no sessions
STEP = "{rung:sonnet-medium est:1m tok:1k} %s. Verify: `true` exits 0."


class Flow(unittest.TestCase):
    """One flow per shell; each builds its own temporary machine."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="t4-int-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.kit_home = self.tmp / "kit-home"
        self.kit_home.mkdir()
        (self.tmp / "home").mkdir()
        claude = self.tmp / "fake_claude.py"
        claude.write_text(FAKE_CLAUDE, encoding="utf-8")
        claude.chmod(0o755)
        self.state = self.tmp / "web-state"
        env = {"LOOPSTER_HOME": str(self.kit_home), "LOOPSTER_WEB_ROOTS": str(self.tmp / "roots"),
               "LOOPSTER_WEB_STATE": str(self.state), "LOOPSTER_POLICY": str(self.tmp / "no-policy.json"),
               "LOOPSTER_CONFIG": "", "LOOPSTER_CLAUDE_BIN": str(claude), "LOOPSTER_WEB_PORT": "8799",
               "HOME": str(self.tmp / "home"), "GIT_CONFIG_NOSYSTEM": "1"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        self.secrets = []

    # ---- fixtures ----
    def platforms(self):
        self.alpha = Path(os.path.realpath(str(base.make_platform(self.tmp, "alpha", "3.7"))))
        self.beta = Path(os.path.realpath(str(base.make_platform(self.tmp, "beta", "3.7"))))
        far = self.tmp / "remote"
        self.ralpha = Path(os.path.realpath(str(base.make_platform(far, "ralpha", "3.7"))))
        self.rbeta = Path(os.path.realpath(str(base.make_platform(far, "rbeta", "3.7"))))
        self.pid = {n: scheduled.platform_id(str(r)) for n, r in
                    (("alpha", self.alpha), ("beta", self.beta), ("ha", self.ralpha), ("hb", self.rbeta))}

    def hub_fixture(self, ps):
        d = self.tmp / "hub"
        d.mkdir()
        script = d / "fake_ssh.py"
        script.write_text(FAKE_SSH, encoding="utf-8")
        conf = {}
        for host, root, cap in (("ha", self.ralpha, "full"), ("hb", self.rbeta, "actions")):
            pol = d / (host + ".policy.json")
            pol.write_text(json.dumps({"version": 1, "remote_control": cap}), encoding="utf-8")
            conf[host] = {"policy": str(pol), "root": str(root), "pid": self.pid[host], "cap": cap}
        (d / "conf.json").write_text(json.dumps(conf), encoding="utf-8")
        self.sshlog = d / "argv.log"
        os.environ.update(FAKE_SSH_LOG=str(self.sshlog), FAKE_SSH_CONF=str(d / "conf.json"),
                          FAKE_LOOP_WEB=str(KIT / "web" / "server.py"))
        osline = "os = windows\n" if ps else ""
        self.hosts = self.kit_home / "hosts.conf"    # the CLI checks --host names against this file
        self.hosts.write_text("[ha]\nssh = ha\ncontrol = full\n%s[hb]\nssh = hb\ncontrol = full\n%s"
                              % (osline, osline), encoding="utf-8")
        os.chmod(self.hosts, 0o600)
        return [sys.executable, "-B", str(script)]

    def server(self, ssh):
        httpd = web_server.make_server(0, roots=[str(self.alpha), str(self.beta)], token=TOKEN, hosts=str(self.hosts),
                                     ssh=ssh, tokens_path=str(self.kit_home / "tokens.json"))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.port = httpd.server_address[1]

    # ---- the token CLI ----
    def cli(self, ps, *args):
        argv = (["pwsh", "-NoProfile", "-File", str(KIT / "bin" / "loopster.ps1")] if ps
                else ["bash", str(KIT / "bin" / "loopster")]) + ["token", *args]
        r = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
        return r.returncode, r.stdout, r.stderr

    def create(self, ps, label, *args):
        rc, out, err = self.cli(ps, "create", "--label", label, *args, "--json")
        self.assertEqual(rc, 0, (out + err)[-2000:].replace("lt1.", "lt1-"))
        d = json.loads(out[out.index("{"):])
        self.assertTrue(d["secret"].startswith("lt1.%s." % d["token"]["id"]))
        self.secrets.append(d["secret"])
        return d["token"]["id"], d["secret"]

    # ---- requests ----
    def req(self, method, path, body=None, token=TOKEN):
        data = json.dumps(body).encode() if body is not None else None
        h = {"Host": "127.0.0.1:%d" % self.port, "Origin": "http://127.0.0.1:%d" % self.port}
        if data is not None:
            h.update({"Content-Type": "application/json", "Content-Length": str(len(data))})
        if token:
            h["X-Loop-Token"] = token
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        for s in self.secrets:
            self.assertNotIn(s.encode(), raw, path)                     # a secret is never sent back
        try:
            return r.status, json.loads(raw) if raw else None
        except ValueError:
            return r.status, raw

    def action(self, token, name, action, args=None):
        return self.req("POST", "/api/action", {"p": self.pid[name], "action": action, "args": args or {}}, token)

    def act(self, token, host, verb, args=None):
        return self.req("POST", "/api/hub/action", {"h": host, "p": self.pid[host], "verb": verb,
                                                     "args": args or {}}, token)

    def remote_calls(self):
        try:
            lines = self.sshlog.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        return [json.loads(x) for x in lines if "--remote-action" in x]

    def hold(self, root):
        p = root / "loopster" / ".state" / "owner_hold"
        return p.read_text(encoding="utf-8") if p.exists() else None

    def audit(self, root):
        p = root / "loopster" / ".state" / "controls.log"
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

    def tasks(self, root):
        return (root / "loopster" / "TASKS.md").read_text(encoding="utf-8")

    def denied(self, got, perm):
        code, r = got
        self.assertEqual((code, r.get("permission")), (403, perm), r)
        self.assertIn("needs permission " + perm, r["error"])

    # ---- the flow ----
    def flow(self, ps):
        self.platforms()
        ssh = self.hub_fixture(ps)
        viewer, vsec = self.create(ps, "viewer", "--preset", "viewer")
        oper, osec = self.create(ps, "operator", "--preset", "operator")
        editor, esec = self.create(ps, "editor", "--preset", "editor")
        scoped, ssec = self.create(ps, "only-alpha", "--perm", "runner.pause", "runner.release",
                                   "--platform", self.pid["alpha"])
        doomed, dsec = self.create(ps, "doomed", "--preset", "operator")
        late, lsec = self.create(ps, "late", "--preset", "operator", "--expires", "1d")
        raw = (self.kit_home / "tokens.json").read_text(encoding="utf-8")
        self.assertIn("sha256:", raw)
        for s in self.secrets:
            self.assertNotIn(s, raw)                                     # only hashes on disk
        self.server(ssh)

        # 1. viewer: token-only reads work, every write is refused with the permission, nothing changes
        code, me = self.req("GET", "/api/token/me", token=vsec)
        self.assertEqual((code, me["admin"], me["id"], me["label"]), (200, False, viewer, "viewer"), me)
        self.assertEqual(sorted(me["perms"]), sorted(["view.work", "view.live", "chat.view", "sessions.view",
                                                      "hub.view"]))
        for path in ("/api/sessions", "/api/accounts", "/api/cloud", "/api/chat?p=" + self.pid["alpha"]):
            code, r = self.req("GET", path, token=vsec)
            self.assertEqual(code, 200, (path, r))
            self.assertEqual(self.req("GET", path, token=None)[0], 401, path)
        code, d = self.req("GET", "/api/hub/hosts", token=vsec)
        self.assertEqual(code, 200, d)
        local = [c for c in d["hosts"] if c.get("local")][0]
        self.assertIn("accounts", local)                                # sessions.view: the parts stay
        code, r = self.act(vsec, "hb", "controls-show")                 # a hub read verb with hub.view
        self.assertEqual(code, 200, r)
        n = len(self.remote_calls())
        self.denied(self.action(vsec, "alpha", "pause", {"hours": "1"}), "runner.pause")
        self.denied(self.req("POST", "/api/control", {"p": self.pid["alpha"], "op": "set", "key": "PAUSE_SECONDS",
                                                      "value": "7"}, vsec), "settings.time")
        self.denied(self.action(vsec, "alpha", "append-step", {"text": STEP % "viewer step"}),
                    "request.append-step")
        self.denied(self.act(vsec, "hb", "pause", {"hours": "1"}), "hub.actions")
        self.denied(self.req("GET", "/api/tokens", token=vsec), "admin.tokens")
        self.denied(self.req("POST", "/api/tokens", {"action": "create", "label": "x", "preset": "viewer"}, vsec),
                    "admin.tokens")
        self.assertEqual(len(self.remote_calls()), n)                   # refused on the hub: nothing sent
        self.assertIsNone(self.hold(self.alpha))
        self.assertIsNone(self.hold(self.rbeta))
        self.assertNotIn("viewer step", self.tasks(self.alpha))

        # 2. operator: pauses platform A and the remote `actions` host; a `full` verb is refused
        code, r = self.action(osec, "alpha", "pause", {"hours": "2", "reason": "operator pause"})
        self.assertEqual(code, 200, r)
        self.assertIn("by=web:%s:operator" % oper, self.hold(self.alpha))
        self.assertEqual(self.audit(self.alpha)[-1]["actor"], "web:%s:operator" % oper)
        code, r = self.act(osec, "hb", "pause", {"hours": "1", "reason": "remote pause"})
        self.assertEqual(code, 200, r)
        self.assertIsNotNone(self.hold(self.rbeta))
        last = self.audit(self.rbeta)[-1]
        self.assertEqual(last["src"], "hub")
        self.assertTrue(last["actor"].startswith("hub:") and last["actor"].endswith(":" + oper), last)
        self.denied(self.act(osec, "ha", "append-step", {"text": STEP % "operator step"}), "hub.full")
        self.denied(self.req("POST", "/api/control", {"p": self.pid["alpha"], "op": "set", "key": "PAUSE_SECONDS",
                                                      "value": "7"}, osec), "settings.time")
        self.assertEqual(self.action(osec, "alpha", "release")[0], 200)
        self.assertEqual(self.act(osec, "hb", "release")[0], 200)
        self.assertIsNone(self.hold(self.alpha))
        self.assertIsNone(self.hold(self.rbeta))

        # 3. editor: appends a step on the `full` host; the `actions` host refuses the same verb (its level)
        n = len(self.remote_calls())
        code, r = self.act(esec, "ha", "append-step", {"text": STEP % "editor hub step"})
        self.assertIn(code, (200, 202), r)
        self.assertIn("editor hub step", self.tasks(self.ralpha))
        self.assertTrue(self.audit(self.ralpha)[-1]["actor"].endswith(":" + editor))
        code, r = self.act(esec, "hb", "append-step", {"text": STEP % "refused step"})
        self.assertEqual(code, 403, r)
        self.assertNotIn("refused step", self.tasks(self.rbeta))
        self.assertEqual(len(self.remote_calls()), n + 1)               # only the allowed one went out
        code, r = self.action(esec, "alpha", "append-step", {"text": STEP % "editor local step"})
        self.assertIn(code, (200, 202), r)
        self.assertIn("editor local step", self.tasks(self.alpha))

        # 4. scoped to platform A: works on A, refused on B; no sessions.view: hub cards lose those parts
        self.assertEqual(self.action(ssec, "alpha", "pause", {"hours": "1"})[0], 200)
        self.assertIn("by=web:%s:only-alpha" % scoped, self.hold(self.alpha))
        self.assertEqual(self.action(ssec, "alpha", "release")[0], 200)
        code, r = self.action(ssec, "beta", "pause", {"hours": "1"})
        self.assertEqual(code, 403, r)
        self.assertIn("token not valid for this project", r["error"])
        self.assertIsNone(self.hold(self.beta))
        self.denied(self.act(ssec, "hb", "pause", {"hours": "1"}), "hub.actions")
        self.denied(self.req("GET", "/api/sessions", token=ssec), "sessions.view")
        code, d = self.req("GET", "/api/hub/hosts", token=ssec)
        self.assertEqual(code, 200, d)
        for c in d["hosts"]:
            self.assertNotIn("accounts", c, c.get("name"))
            self.assertNotIn("sessions", c, c.get("name"))

        # 5. revoke: works before, 401 "token revoked" on the very next request
        self.assertEqual(self.action(dsec, "beta", "pause", {"hours": "1"})[0], 200)
        rc, out, err = self.cli(ps, "revoke", doomed)
        self.assertEqual(rc, 0, out + err)
        code, r = self.action(dsec, "beta", "release")
        self.assertEqual((code, r["error"]), (401, "token revoked"), r)
        self.assertIsNotNone(self.hold(self.beta))                      # the release did not happen
        self.assertEqual(self.req("GET", "/api/token/me", token=dsec)[0], 401)
        self.assertEqual(self.act(dsec, "hb", "pause", {"hours": "1"})[0], 401)

        # 6. expired: the store's expiry passed (rewrite the entry as a day older than its expiry)
        self.assertEqual(self.req("GET", "/api/token/me", token=lsec)[0], 200)
        tj = self.kit_home / "tokens.json"
        data = json.loads(tj.read_text(encoding="utf-8"))
        for it in data["items"]:
            if it["id"] == late:
                it["expires"] = int(time.time()) - 60
        tj.write_text(json.dumps(data), encoding="utf-8")
        os.chmod(tj, 0o600)
        code, r = self.action(lsec, "alpha", "pause", {"hours": "1"})
        self.assertEqual((code, r["error"]), (401, "token expired"), r)
        self.assertIsNone(self.hold(self.alpha))

        # 7. the admin token still does everything
        self.assertEqual(self.action(TOKEN, "beta", "release")[0], 200)
        self.assertEqual(self.action(TOKEN, "alpha", "pause", {"hours": "1"})[0], 200)
        self.assertEqual(self.action(TOKEN, "alpha", "release")[0], 200)
        code, r = self.req("POST", "/api/control", {"p": self.pid["beta"], "op": "set", "key": "PAUSE_SECONDS",
                                                    "value": "7"})
        self.assertEqual(code, 200, r)
        self.assertEqual(self.act(TOKEN, "hb", "pause", {"hours": "1"})[0], 200)
        self.assertEqual(self.act(TOKEN, "hb", "release")[0], 200)
        code, r = self.act(TOKEN, "ha", "append-step", {"text": STEP % "admin hub step"})
        self.assertIn(code, (200, 202), r)
        self.assertIn("admin hub step", self.tasks(self.ralpha))
        code, r = self.req("GET", "/api/sessions")
        self.assertEqual(code, 200, r)
        code, d = self.req("GET", "/api/hub/hosts")
        self.assertIn("accounts", [c for c in d["hosts"] if c.get("local")][0])
        code, d = self.req("GET", "/api/tokens")
        self.assertEqual(code, 200, d)
        state = {t["id"]: t.get("state") for t in d["tokens"]}
        self.assertEqual((state[doomed], state[late], state[oper]), ("revoked", "expired", "active"), state)
        code, r = self.req("POST", "/api/tokens", {"action": "revoke", "id": viewer})
        self.assertEqual(code, 200, r)
        self.assertEqual(self.req("GET", "/api/sessions", token=vsec)[0], 401)

        # 8. the remote calls used the platform's control command; no secret in any log or audit line
        cmd = hub.WINDOWS_CTL_CMD if ps else hub.POSIX_CTL_CMD
        calls = self.remote_calls()
        self.assertTrue(calls)
        self.assertTrue(all(argv[-1] == cmd for argv in calls), calls[-1])
        logs = [self.state / "tokens.log", self.state / "hub-actions.log", self.sshlog]
        logs += [r / "loopster" / ".state" / "controls.log" for r in (self.alpha, self.beta, self.ralpha, self.rbeta)]
        for p in [x for x in self.state.rglob("*") if x.is_file()] + logs:
            text = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
            for s in self.secrets + [TOKEN]:
                self.assertNotIn(s, text, str(p))
        tlog = (self.state / "tokens.log").read_text(encoding="utf-8")
        self.assertIn("revoke %s by cli:" % doomed, tlog)
        self.assertIn("revoke %s by web:admin:" % viewer, tlog)

    @slow
    @unittest.skipIf(WIN or not shutil.which("bash") or not shutil.which("git"),
                     "needs bash and git (the fixtures install with install.sh)")
    def test_linux_server_bash_cli(self):
        self.flow(ps=False)

    @slow
    @unittest.skipIf(WIN or not shutil.which("bash") or not shutil.which("pwsh") or not shutil.which("git"),
                     "needs pwsh, bash and git (the fixtures install with install.sh)")
    def test_powershell_cli_windows_remotes(self):
        self.flow(ps=True)


if __name__ == "__main__":
    unittest.main()
