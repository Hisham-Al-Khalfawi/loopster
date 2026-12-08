"""T3 integration test (S042): sessions, accounts, scheduled controls, chat and remote buttons working together on
fixture platforms, once with the Linux runner (runner.sh) and once with the PowerShell runner (runner.ps1).

Three installed fixture platforms (alpha, beta, gamma) under a temporary LOOPSTER_WEB_ROOTS, one fake `claude` (.py) for
the workers, `claude agents --json` and `claude --cloud`, a stand-in tmux and a fake `ssh` that runs the REAL
`server.py --remote-action` on a fixture platform. The flow:

1. alpha has `pause-after-step S001`; its runner ticks S001 and holds (reason `schedule <rule id>`).
2. While alpha is held: a chat note for S002 (queued, the runner is active); through the hub and the fake ssh a
   settings change and an append-step on the `full` host, a `full` verb refused on the `actions` host.
3. beta has `resume-after alpha S001`: the machine scheduler (one tick) starts beta, which runs to its end.
4. gamma has `start-at +2h`: a tick now starts nothing, a tick with the fake clock 2 h later starts it.
5. The hub's `release` button (fake ssh, `actions` verb) lets alpha go on: the S002 worker sees the chat note in
   its step, the appended step runs too.
6. accounts, sessions (from `claude agents --json`) and a cloud session show in the local page's routes.

No real platform, crontab, tmux server, ssh or claude is touched. Slow (two runners): `run.py --slow` or `--all`.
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
sys.path.insert(0, str(KIT))
import server as web_server  # noqa: E402
import scheduled  # noqa: E402
import scheduler  # noqa: E402
import sessions  # noqa: E402
from slowmark import slow  # noqa: E402
from test_hub_action import FAKE_SSH  # noqa: E402

TOKEN = "t3-integration-token-0123456789abcdef"
CLOUD_ID = "session_01T3integrationAB"
NOTE = "chat says: use the blue fixture"
WIN = os.name == "nt"

# The one fake claude. Workers: log the first pending step's block as the worker sees it, tick it, commit, print the
# marker. `agents --json`: one interactive session in alpha. `--cloud <task>`: a claude.ai/code link.
# `-p --cloud <id>`: the message from stdin is logged, {"ok": true}. `auth status` / `plugin list`: no step ticked.
FAKE_CLAUDE = r'''#!/usr/bin/env python3
import json, os, re, subprocess, sys
a = sys.argv[1:]
def log(obj):
    with open(os.environ["FAKE_T3_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps(obj) + "\n")
if a[:1] == ["agents"]:
    print(json.dumps([{"cwd": os.environ["FAKE_T3_CWD"], "kind": "interactive", "startedAt": 1796500000000,
                       "pid": 4242, "status": "waiting", "waitingFor": "permission prompt",
                       "sessionId": "0f8fad5b-d9cb-469f-a165-70867728950e", "name": "t3 session"}]))
    sys.exit(0)
if a[:1] in (["auth"], ["plugin"]):  # the runner's daily sign-in check and plugin list: never a worker
    print("[]" if a[:1] == ["plugin"] else "")
    sys.exit(0)
if "--cloud" in a:
    if "-p" in a:
        log({"cloud_send": a[a.index("--cloud") + 1], "stdin": sys.stdin.read()})
        print(json.dumps({"ok": True}))
    else:
        log({"cloud_create": a[a.index("--cloud") + 1]})
        print("Started https://claude.ai/code/" + os.environ["FAKE_T3_CLOUD"])
    sys.exit(0)
if sys.stdin is not None and not sys.stdin.isatty():
    sys.stdin.read()
p = os.path.join("loopster", "TASKS.md")
s = open(p, encoding="utf-8", newline="").read()
lines = s.splitlines()
i = next((k for k, x in enumerate(lines) if x.startswith("- [ ] **")), None)
if i is None:
    print("ALL_TASKS_COMPLETE"); sys.exit(0)
sid = re.match(r"- \[ \] \*\*(S[0-9a-z]+)\*\*", lines[i]).group(1)
j = i + 1
while j < len(lines) and lines[j].startswith("  "):
    j += 1
log({"root": os.path.realpath(os.getcwd()), "step": sid, "block": lines[i:j]})
open(p, "w", encoding="utf-8", newline="").write(re.sub(r"(?m)^- \[ \]", "- [x]", s, count=1))
dn = subprocess.DEVNULL
subprocess.run(["git", "add", p], stdout=dn, check=True)
subprocess.run(["git", "commit", "-qm", "step %s [%s]" % (sid, sid)], stdout=dn, check=True)
print("STEP_DONE %s" % sid if "- [ ] **" in open(p, encoding="utf-8").read() else "ALL_TASKS_COMPLETE")
'''

# Stand-in tmux (no server): new-session runs its command detached, every other call fails (as selftest.sh).
FAKE_TMUX = r'''#!/usr/bin/env bash
[ "${1:-}" = new-session ] || exit 1
shift; dir=.
while [ $# -gt 1 ]; do case "$1" in -c) dir="$2"; shift 2 ;; -s|-t) shift 2 ;; *) shift ;; esac; done
cd "$dir" || exit 1
nohup bash -c "$1" </dev/null >/dev/null 2>&1 &
'''

# For the PowerShell flow the scheduler's start of beta/gamma must start runner.ps1: on Linux the scheduler runs
# loopster/start.sh, so the fixture's start.sh starts the PowerShell runner detached (start.ps1 is Windows-shaped).
PS_START = '''#!/bin/sh
nohup pwsh -NoProfile -File loopster/runner.ps1 </dev/null >loopster/ps-runner.out 2>&1 &
echo "loop started"
'''

PROGRAM = ("# Loop tasks — {slug}\n\n## Context loading\n- none\n\n## T1 — test\n\n"
           "- [ ] **S001** {{rung:sonnet-medium est:1m tok:1k}} one. Verify: `true` exits 0.\n"
           "- [ ] **S002** {{rung:sonnet-medium est:1m tok:1k}} two. Verify: `true` exits 0.\n")

WORKER_KEYS = ("LOOPSTER_TURN_BUDGET", "LOOPSTER_MAX_CONTINUES", "LOOPSTER_TURN_STATE", "LOOPSTER_STEP_ID", "LOOPSTER_WORKER_LEAN",
               "LOOPSTER_WORKER_MCP", "LOOPSTER_WORKER_CLAUDEAI", "LOOPSTER_WORKER_MEMORY", "LOOPSTER_WORKER_HOOKS",
               "LOOPSTER_WORKER_PLUGINS_DROP", "LOOPSTER_CONTROLS_SRC", "CLAUDE_CONFIG_DIR", "MAX_ITERATIONS")


def wait_for(cond, secs, step=0.2):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return bool(cond())


def read(p):
    try:
        return Path(p).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


class Flow(unittest.TestCase):
    """One flow per runner; each builds its own temporary machine."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="t3-int-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.procs = []
        self.addCleanup(self.stop_all)
        self.kit_home = self.tmp / "kit-home"
        self.kit_home.mkdir()
        self.projects = self.tmp / "projects"
        self.projects.mkdir()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.claude = self.bin / "fake_claude.py"
        self.claude.write_text(FAKE_CLAUDE, encoding="utf-8")
        self.claude.chmod(0o755)
        tmux = self.bin / "tmux"
        tmux.write_text(FAKE_TMUX, encoding="utf-8")
        tmux.chmod(0o755)
        self.flog = self.tmp / "fake.log"
        env = {"LOOPSTER_HOME": str(self.kit_home), "LOOPSTER_WEB_ROOTS": str(self.projects),
               "LOOPSTER_WEB_STATE": str(self.tmp / "web-state"), "LOOPSTER_POLICY": str(self.tmp / "no-policy.json"),
               "LOOPSTER_CONFIG": str(self.tmp / "no-config.env"), "LOOPSTER_CRONTAB_BIN": str(self.tmp / "no-crontab"),
               "LOOPSTER_CLAUDE_BIN": str(self.claude), "PAUSE_SECONDS": "0", "LOOPSTER_TZ": "+03:00",
               "LOOPSTER_PLAN_USAGE": str(self.tmp / "no-usage.json"), "HOME": str(self.tmp / "home"),
               "PATH": str(self.bin) + os.pathsep + os.environ.get("PATH", ""), "FAKE_T3_LOG": str(self.flog),
               "FAKE_T3_CLOUD": CLOUD_ID, "LOOPSTER_CONTROLS_ACTOR": "t3-integration",
               "GIT_CONFIG_NOSYSTEM": "1"}
        (self.tmp / "home").mkdir()
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        for k in WORKER_KEYS:
            os.environ.pop(k, None)
        sessions.clear_cache()
        self.addCleanup(sessions.clear_cache)
        live = mock.patch.object(scheduled, "_live_roots", lambda: [])   # no tmux / crontab of this machine
        live.start()
        self.addCleanup(live.stop)

    def stop_all(self):
        for pr in self.procs:
            if pr.poll() is None:
                pr.kill()
                pr.wait(10)
        # runners the scheduler started (stand-in tmux / PS_START) end by themselves; give them time
        for name in ("alpha", "beta", "gamma"):
            wait_for(lambda n=name: not (self.projects / n / "loopster" / ".lock").exists()
                     or not self.runner_active(self.projects / n), 20)

    def runner_active(self, root):
        import os_compat
        return os_compat.runner_active(Path(root) / "loopster")

    # ---- fixtures ----
    def git(self, root, *args):
        subprocess.run(["git", *args], cwd=root, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def platform(self, name, ps):
        root = self.projects / name
        root.mkdir()
        self.git(root, "init", "-q")
        self.git(root, "config", "user.email", "t3@example.invalid")
        self.git(root, "config", "user.name", "t3")
        (root / "f").write_text("x\n", encoding="utf-8")
        self.git(root, "add", "f")
        self.git(root, "commit", "-qm", "init")
        r = subprocess.run(["bash", str(KIT / "install.sh"), str(root)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        rules = root / "loopster" / "RULES.md"
        rules.write_text("".join(x for x in read(rules).splitlines(True) if "PROJECT-SPECIFICS-PENDING" not in x),
                         encoding="utf-8")
        if ps:
            st = root / "loopster" / "start.sh"
            st.write_text(PS_START, encoding="utf-8")
            st.chmod(0o755)
        self.git(root, "add", "-A", "loopster")
        self.git(root, "commit", "-qm", "fixture loop")
        md = self.tmp / (name + ".md")
        md.write_text(PROGRAM.format(slug=name), encoding="utf-8")
        r = subprocess.run(["bash", "loopster/new_program.sh", name, str(md), "--no-start"], cwd=root,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        return Path(os.path.realpath(str(root)))

    def ctl(self, root, *args):
        r = subprocess.run([sys.executable, "-B", "loopster/controls.py", *args], cwd=root, capture_output=True,
                           text=True, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout + r.stderr

    def tasks(self, root):
        return read(Path(root) / "loopster" / "TASKS.md")

    def log(self, root):
        return read(Path(root) / "loopster" / "loopster.log")

    def finished(self, root, slug):
        return f"archived program {slug}" in self.log(root) and not self.runner_active(root)

    def worker_lines(self):
        return [json.loads(x) for x in read(self.flog).splitlines() if x.strip()]

    def runner(self, root, ps):
        argv = (["pwsh", "-NoProfile", "-File", "loopster/runner.ps1"] if ps else ["bash", "loopster/runner.sh"])
        out = open(self.tmp / (root.name + ".runner.out"), "wb")
        self.addCleanup(out.close)
        pr = subprocess.Popen(argv, cwd=root, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
        self.procs.append(pr)
        return pr

    # ---- servers ----
    def hub(self, alpha, beta):
        d = self.tmp / "hub"
        d.mkdir()
        script = d / "fake_ssh.py"
        script.write_text(FAKE_SSH, encoding="utf-8")
        pol = {}
        for host, cap in (("ha", "full"), ("hb", "actions")):
            pol[host] = d / (host + ".policy.json")
            pol[host].write_text(json.dumps({"version": 1, "remote_control": cap}), encoding="utf-8")
        self.pid = {"ha": scheduled.platform_id(str(alpha)), "hb": scheduled.platform_id(str(beta))}
        conf = {"ha": {"policy": str(pol["ha"]), "root": str(alpha), "pid": self.pid["ha"], "cap": "full"},
                "hb": {"policy": str(pol["hb"]), "root": str(beta), "pid": self.pid["hb"], "cap": "actions"}}
        (d / "conf.json").write_text(json.dumps(conf), encoding="utf-8")
        self.sshlog = d / "argv.log"
        os.environ.update(FAKE_SSH_LOG=str(self.sshlog), FAKE_SSH_CONF=str(d / "conf.json"),
                          FAKE_LOOP_WEB=str(KIT / "web" / "server.py"))
        hosts = d / "hosts.conf"
        hosts.write_text("[ha]\nssh = ha\ncontrol = full\n[hb]\nssh = hb\ncontrol = full\n", encoding="utf-8")
        os.chmod(hosts, 0o600)
        httpd = web_server.make_server(0, roots=[], token=TOKEN, hosts=str(hosts),
                                     ssh=[sys.executable, "-B", str(script)])
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return httpd.server_address[1]

    def page(self, roots):
        httpd = web_server.make_server(0, roots=[str(r) for r in roots], token=TOKEN)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return httpd.server_address[1]

    def req(self, port, method, path, body=None, token=TOKEN):
        data = json.dumps(body).encode() if body is not None else None
        h = {"Host": "127.0.0.1:%d" % port, "Origin": "http://127.0.0.1:%d" % port}
        if data is not None:
            h.update({"Content-Type": "application/json", "Content-Length": str(len(data))})
        if token:
            h["X-Loop-Token"] = token
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        try:
            return r.status, json.loads(raw) if raw else None
        except ValueError:
            return r.status, raw

    def remote_calls(self):
        """The control commands the fake ssh ran (the hub's dump reads are not counted)."""
        return len([x for x in read(self.sshlog).splitlines() if "--remote-action" in x])

    def act(self, port, host, verb, args=None):
        return self.req(port, "POST", "/api/hub/action", {"h": host, "p": self.pid[host], "verb": verb,
                                                          "args": args or {}})

    # ---- the flow ----
    def flow(self, ps):
        alpha, beta, gamma = (self.platform(n, ps) for n in ("alpha", "beta", "gamma"))
        os.environ["FAKE_T3_CWD"] = str(alpha)
        pid_alpha = scheduled.platform_id(str(alpha))

        # 1. scheduled controls on the three platforms, through each platform's own controls.py
        rc, out = self.ctl(alpha, "schedule", "add", "pause-after-step", "S001")
        self.assertEqual(rc, 0, out)
        rc, out = self.ctl(beta, "schedule", "add", "resume-after", pid_alpha, "S001")
        self.assertEqual(rc, 0, out)
        rc, out = self.ctl(gamma, "schedule", "add", "start-at", "+2h")
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(scheduler.read_platforms()), sorted(str(r) for r in (alpha, beta, gamma)))

        # alpha's runner: S001, then the scheduled hold
        self.runner(alpha, ps)
        self.assertTrue(wait_for(lambda: "kind=hold" in read(alpha / "loopster/.state/wait"), 90),
                        self.log(alpha)[-3000:])
        self.assertRegex(read(alpha / "loopster/.state/owner_hold"), r"(?m)^reason=schedule r[0-9a-f]{8}$")
        self.assertIn("- [x] **S001**", self.tasks(alpha))
        self.assertIn("- [ ] **S002**", self.tasks(alpha))
        self.assertRegex(self.log(alpha), r"schedule fired: pause-after-step S001 \(r[0-9a-f]{8}\)")

        # 2. a chat note for the next step while the runner holds (queued, applied by the runner)
        import chat
        r = chat.send(str(alpha), "note:S002", NOTE)
        self.assertTrue(r.get("ok", True), r)

        # remote buttons through the hub and the fake ssh: full host = settings + append-step; actions host
        # refuses a full verb before any ssh call
        port = self.hub(alpha, beta)
        code, r = self.act(port, "ha", "control", {"op": "set", "key": "PAUSE_SECONDS", "value": "0"})
        self.assertEqual(code, 200, r)
        code, r = self.act(port, "ha", "append-step",
                           {"text": "{rung:sonnet-medium est:1m tok:1k} hub three. Verify: `true` exits 0."})
        self.assertIn(code, (200, 202), r)                                 # 202: queued, the runner applies it
        n = self.remote_calls()
        code, r = self.act(port, "hb", "append-step",
                           {"text": "{rung:sonnet-medium est:1m tok:1k} refused. Verify: `true` exits 0."})
        self.assertEqual(code, 403, r)
        self.assertEqual(self.remote_calls(), n)                           # refused on the hub: no action sent
        self.assertNotIn("refused", self.tasks(beta))

        # 3. the machine scheduler: beta starts once alpha's S001 is done; gamma's start-at is not due yet
        now = int(time.time())
        fired = scheduler.tick(now)
        self.assertTrue(any("resume-after" in x for x in fired), fired)
        self.assertFalse(any("start-at" in x for x in fired), fired)
        self.assertTrue(wait_for(lambda: self.finished(beta, "beta"), 120), self.log(beta)[-3000:])
        self.assertNotIn("- [ ] **", self.tasks(beta))
        self.assertFalse((gamma / "loopster" / "loopster.log").exists() and "step done" in self.log(gamma))

        # 4. start-at with the fake clock, 2 h later
        fired = scheduler.tick(now + 2 * 3600 + 60)
        self.assertTrue(any("start-at" in x for x in fired), fired)
        self.assertTrue(wait_for(lambda: self.finished(gamma, "gamma"), 120), self.log(gamma)[-3000:])
        self.assertEqual(scheduler.tick(now + 3 * 3600), [])               # nothing fires twice

        # 5. the hub's release button lets alpha go on; the S002 worker sees the chat note
        code, r = self.act(port, "ha", "release")
        self.assertEqual(code, 200, r)
        self.assertTrue(wait_for(lambda: self.finished(alpha, "alpha"), 120), self.log(alpha)[-3000:])
        self.assertEqual(self.procs[0].wait(30), 0)
        work = [w for w in self.worker_lines() if w.get("root") == str(alpha)]
        self.assertEqual([w["step"] for w in work], ["S001", "S002", "S003"])
        s002 = "\n".join(work[1]["block"])
        self.assertIn("Note from owner", s002)
        self.assertIn(NOTE, s002)
        self.assertIn("hub three", work[2]["block"][0])
        for w in self.worker_lines():
            if "step" in w and w["root"] == str(beta):
                self.assertNotIn("refused", "\n".join(w["block"]))
        self.assertEqual(self.remote_calls(), 3)                           # control, append-step, release

        # 6. accounts, sessions and a cloud session in the local page
        conf = self.kit_home / "accounts.conf"
        (self.tmp / "home" / ".claude-work").mkdir()
        conf.write_text("[default]\nconfig_dir = ~/.claude\n\n[work]\nconfig_dir = ~/.claude-work\n",
                        encoding="utf-8")
        os.chmod(conf, 0o600)
        import cloud
        r = cloud.create("t3 cloud task", root=str(alpha), platform=pid_alpha)
        self.assertTrue(r["ok"], r)
        r = chat.send(str(alpha), "cloud:" + CLOUD_ID, "hello cloud")
        self.assertTrue(r.get("ok", True), r)
        self.assertIn({"cloud_send": CLOUD_ID, "stdin": "hello cloud"}, self.worker_lines())
        wp = self.page([alpha, beta, gamma])
        st, d = self.req(wp, "GET", "/api/accounts")
        self.assertEqual(st, 200, d)
        self.assertEqual(sorted(a["label"] for a in d["accounts"]), ["default", "work"])
        st, d = self.req(wp, "GET", "/api/sessions")
        self.assertEqual(st, 200, d)
        found = [s for a in d["accounts"] for s in (a.get("sessions") or [])]
        self.assertTrue(found, d)
        self.assertTrue(all(s["platform"] == pid_alpha for s in found), found)
        self.assertTrue(all(s["actions"] == [] for s in found), found)    # interactive sessions are view-only
        st, d = self.req(wp, "GET", "/api/cloud")
        self.assertEqual(st, 200, d)
        self.assertEqual([s["id"] for s in d["sessions"]], [CLOUD_ID])
        st, body = self.req(wp, "GET", "/")
        self.assertEqual(st, 200)
        self.assertIn(b'id="chat"', body if isinstance(body, bytes) else json.dumps(body).encode())

    @slow
    @unittest.skipIf(WIN or not shutil.which("bash") or not shutil.which("git"), "needs bash and git")
    def test_linux_runner(self):
        self.flow(ps=False)

    @slow
    @unittest.skipIf(WIN or not shutil.which("bash") or not shutil.which("pwsh") or not shutil.which("git"),
                     "needs pwsh, bash and git (the fixtures install with install.sh)")
    def test_powershell_runner(self):
        self.flow(ps=True)


if __name__ == "__main__":
    unittest.main()
