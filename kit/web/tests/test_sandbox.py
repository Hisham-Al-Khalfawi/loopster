"""engine/sandbox.py (FEATURES § 1, S026): worker sandbox settings per mode, the check, the CLI, and the
`domains` / `paths` catalogue types in controls.py. Temp directories only; no real claude, docker or bwrap run."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "engine"))
import controls  # noqa: E402
import common  # noqa: E402
import sandbox  # noqa: E402

HOME = "/home/u"
KITH = "/home/u/.claude/loop-kit"
REPO = "/srv/acme-shop"
LOOP = REPO + "/loopster"


def build(mode, plat="linux", **values):
    vals = {k: "" for k in sandbox.KEYS}
    vals.update(LOOPSTER_SANDBOX=mode, LOOPSTER_SANDBOX_IMAGE="loopster-worker:4", LOOPSTER_SANDBOX_ENGINE="auto",
                LOOPSTER_SANDBOX_FIREWALL="0")
    vals.update(values)
    return sandbox.build(mode, LOOP, REPO, vals, home=HOME, kit_home=KITH, plat=plat,
                         which=lambda n: f"/usr/bin/{n}", ids=(1000, 1000))


class TypeTests(unittest.TestCase):
    def ok(self, key, value, want):
        self.assertEqual(controls.validate_value(key, value), want, value)

    def bad(self, key, value):
        with self.assertRaises(controls.ControlError, msg=f"{key}={value!r} accepted"):
            controls.validate_value(key, value)

    def test_domains(self):
        self.ok("LOOPSTER_SANDBOX_NET", "", "")
        self.ok("LOOPSTER_SANDBOX_NET", "*", "*")
        self.ok("LOOPSTER_SANDBOX_NET", "github.com, *.github.com  pypi.org:443", "github.com *.github.com pypi.org:443")
        for v in ("*.*", "git_hub", "a..b", "-x.com", "x.com:99999", "x.com:0", "*foo.com", "http://x.com",
                  "x.com/path", "* github.com", "'x.com'", "x$y.com", "a\\b"):
            self.bad("LOOPSTER_SANDBOX_NET", v)

    def test_paths(self):
        self.ok("LOOPSTER_SANDBOX_READ", "", "")
        self.ok("LOOPSTER_SANDBOX_READ", "/srv/data  ~/notes ~", "/srv/data ~/notes ~")
        self.ok("LOOPSTER_SANDBOX_WRITE", "C:/work/cache", "C:/work/cache")
        for v in ("relative/dir", "/srv/../etc", "~/a/..", "~user/x", "/a\"b", "$HOME/x", "/a`b", "C:\\x",
                  "/a/./b"):
            self.bad("LOOPSTER_SANDBOX_DENY", v)

    def test_catalogue_entries(self):
        c = controls.CATALOGUE
        self.assertEqual(c["LOOPSTER_SANDBOX"]["default"], "off")
        self.assertEqual(c["LOOPSTER_SANDBOX"]["choices"], sandbox.MODES)
        for k in sandbox.KEYS:
            self.assertEqual(c[k]["group"], "Safety", k)
            self.assertEqual(c[k]["since"], "4.0", k)
            self.assertEqual(c[k]["applies"], "attempt start", k)
        self.assertEqual(c["LOOPSTER_SANDBOX_NET"]["type"], "domains")
        for k in ("LOOPSTER_SANDBOX_READ", "LOOPSTER_SANDBOX_WRITE", "LOOPSTER_SANDBOX_DENY"):
            self.assertEqual(c[k]["type"], "paths")
        self.assertEqual(c["LOOPSTER_SANDBOX_IMAGE"]["default"], "loopster-worker:4")
        self.bad("LOOPSTER_SANDBOX", "on")
        self.bad("LOOPSTER_SANDBOX_IMAGE", "bad image")
        self.ok("LOOPSTER_SANDBOX_IMAGE", "ghcr.io/acme/worker:4.0", "ghcr.io/acme/worker:4.0")
        self.bad("LOOPSTER_SANDBOX_ENGINE", "lxc")
        self.bad("LOOPSTER_SANDBOX_FIREWALL", "yes")


class BuildTests(unittest.TestCase):
    def test_off_is_empty(self):
        r = build("off")
        self.assertEqual(r, {"mode": "off", "ok": True, "reason": "", "drop": [], "add": [], "settings": {},
                             "wrap": [], "env": {}, "files": {}})

    def test_repo(self):
        r = build("repo", LOOPSTER_SANDBOX_NET="github.com *.github.com", LOOPSTER_SANDBOX_WRITE="/srv/cache",
                  LOOPSTER_SANDBOX_DENY="~/secret", LOOPSTER_SANDBOX_READ="/srv/data", LOOPSTER_WORKER_MCP="docs")
        self.assertTrue(r["ok"], r["reason"])
        self.assertEqual(r["drop"], ["--dangerously-skip-permissions"])
        self.assertEqual(r["add"], ["--permission-mode", "dontAsk"])
        self.assertEqual(r["wrap"], [])
        self.assertEqual(r["env"], {"LOOPSTER_SANDBOX": "repo"})
        sb, perm = r["settings"]["sandbox"], r["settings"]["permissions"]
        self.assertEqual((sb["enabled"], sb["autoAllowBashIfSandboxed"], sb["allowUnsandboxedCommands"],
                          sb["failIfUnavailable"], sb["excludedCommands"]), (True, True, False, True, []))
        self.assertEqual(sb["network"], {"allowedDomains": ["github.com", "*.github.com"], "strictAllowlist": True})
        self.assertEqual(sb["filesystem"]["allowWrite"], ["/tmp", "/srv/cache"])
        self.assertEqual(sb["filesystem"]["allowRead"], ["/srv/data"])
        deny = sb["filesystem"]["denyRead"]
        for p in ("~/.ssh", "~/.aws", "~/.gnupg", "~/.config/gh", "~/.netrc", "~/.docker/config.json", "~/.kube",
                  "~/.claude/.credentials.json", KITH + "/web", KITH + "/config.env", KITH + "/secrets",
                  "~/secret"):
            self.assertIn(p, deny)
        self.assertTrue(perm["blockWritesOutsideWorkingDirectories"])
        self.assertNotIn("blockReadsOutsideWorkingDirectories", perm)
        for a in ("Bash", "Read", "Edit", "Write", "WebSearch", "WebFetch(domain:github.com)",
                  "WebFetch(domain:*.github.com)", "mcp__docs__*"):
            self.assertIn(a, perm["allow"])
        self.assertNotIn("WebFetch", perm["allow"])
        for d in ("Agent", "Edit(~/.claude/**)", "Read(~/.ssh/**)", "Read(//home/u/.claude/loop-kit/web/**)",
                  "Read(~/secret)", "Read(~/secret/**)"):
            self.assertIn(d, perm["deny"])
        self.assertEqual(r["files"], {})

    def test_net_empty_and_star(self):
        r = build("repo")
        self.assertEqual(r["settings"]["sandbox"]["network"]["allowedDomains"], [])
        self.assertFalse(any(a.startswith("WebFetch") for a in r["settings"]["permissions"]["allow"]))
        r = build("repo", LOOPSTER_SANDBOX_NET="*")
        self.assertIn("WebFetch", r["settings"]["permissions"]["allow"])
        self.assertEqual(r["settings"]["sandbox"]["network"]["allowedDomains"], ["*"])

    def test_other_platforms_denied(self):
        vals = {k: "" for k in sandbox.KEYS}
        r = sandbox.build("repo", LOOP, REPO, dict(vals, LOOPSTER_SANDBOX_READ="/srv/acme-api/docs"), home=HOME,
                          kit_home=KITH, plat="linux", which=lambda n: n, ids=(1, 1),
                          other_platforms=["/srv/acme-api", REPO, "/srv/acme-web"])
        deny = r["settings"]["sandbox"]["filesystem"]["denyRead"]
        self.assertIn("/srv/acme-web", deny)
        self.assertNotIn(REPO, deny)                       # never the worker's own repository
        self.assertIn("/srv/acme-api", deny)
        self.assertIn("/srv/acme-api/docs", r["settings"]["sandbox"]["filesystem"]["allowRead"])

    def test_worktree_adds_git_and_state(self):
        vals = {k: "" for k in sandbox.KEYS}
        wt = LOOP + "/.worktrees/S005"
        r = sandbox.build("repo", LOOP, wt, vals, home=HOME, kit_home=KITH, plat="linux", which=lambda n: n,
                          ids=(1, 1), repo_root=REPO)
        aw = r["settings"]["sandbox"]["filesystem"]["allowWrite"]
        self.assertIn(REPO + "/.git", aw)
        self.assertIn(LOOP + "/.state", aw)
        r = build("repo")
        self.assertNotIn(REPO + "/.git", r["settings"]["sandbox"]["filesystem"]["allowWrite"])

    def test_strict(self):
        r = build("strict", LOOPSTER_SANDBOX_NET="github.com", LOOPSTER_SANDBOX_READ="/srv/data", LOOPSTER_WORKER_MCP="docs")
        self.assertTrue(r["ok"])
        perm, fs = r["settings"]["permissions"], r["settings"]["sandbox"]["filesystem"]
        self.assertTrue(perm["blockReadsOutsideWorkingDirectories"])
        self.assertNotIn("/tmp", fs["allowWrite"])
        self.assertIn("~", fs["denyRead"])
        self.assertIn(REPO, fs["allowRead"])
        self.assertIn("/srv/data", fs["allowRead"])
        self.assertNotIn("~/.ssh", fs["allowRead"])
        for d in ("WebSearch", "WebFetch"):
            self.assertIn(d, perm["deny"])
            self.assertNotIn(d, perm["allow"])
        self.assertFalse(any(a.startswith(("WebFetch", "mcp__")) for a in perm["allow"]))
        empty = LOOP + "/.state/sandbox-mcp-empty.json"
        self.assertEqual(r["add"], ["--permission-mode", "dontAsk", "--strict-mcp-config", "--mcp-config", empty,
                                    "--setting-sources", ""])
        self.assertEqual(json.loads(r["files"][empty]), {"mcpServers": {}})
        r = build("strict", LOOPSTER_SANDBOX_NET="*")
        self.assertIn("WebSearch", r["settings"]["permissions"]["allow"])
        self.assertNotIn("WebSearch", r["settings"]["permissions"]["deny"])

    def test_process(self):
        r = build("process", LOOPSTER_SANDBOX_NET="pypi.org", LOOPSTER_SANDBOX_WRITE="/srv/cache")
        self.assertTrue(r["ok"])
        srt = LOOP + "/.state/srt-settings.json"
        self.assertEqual(r["drop"], [])
        self.assertEqual(r["add"], [])
        self.assertEqual(r["wrap"], ["/usr/bin/srt", "--settings", srt])
        self.assertEqual(r["settings"], {"sandbox": {"enabled": False},
                                         "permissions": {"blockWritesOutsideWorkingDirectories": True}})
        s = json.loads(r["files"][srt])
        self.assertEqual(s["network"]["allowedDomains"],
                         ["api.anthropic.com", "claude.ai", "platform.claude.com", "pypi.org"])
        for p in (REPO, "~/.claude", "~/.claude.json", "/tmp", "/srv/cache"):
            self.assertIn(p, s["filesystem"]["allowWrite"])
        for p in ("~/.claude/settings.json", "~/.claude/settings.local.json", "~/.claude/CLAUDE.md",
                  "~/.claude/skills", "~/.claude/agents", "~/.claude/commands", "~/.claude/hooks",
                  "~/.claude/plugins", KITH):
            self.assertIn(p, s["filesystem"]["denyWrite"])
        self.assertIn("~/.ssh", s["filesystem"]["denyRead"])
        self.assertNotIn("~/.claude/.credentials.json", s["filesystem"]["denyRead"])   # OAuth refresh
        self.assertIn("/private/tmp", json.loads(build("process", plat="darwin")["files"][srt])["filesystem"]["allowWrite"])

    def test_container(self):
        r = build("container", LOOPSTER_SANDBOX_NET="github.com", LOOPSTER_SANDBOX_ENGINE="podman")
        self.assertTrue(r["ok"], r["reason"])
        self.assertEqual(r["drop"], [])
        self.assertEqual(r["wrap"][:13], ["/usr/bin/podman", "run", "--rm", "-i", "--init", "--user", "1000:1000",
                                          "--mount", f"type=bind,source={REPO},target={REPO}", "-w", REPO,
                                          "--env-file", LOOP + "/.state/container.env"])
        self.assertEqual(r["wrap"][-1], "loopster-worker:4")     # read-only machinery mounts between (S035a)
        self.assertEqual(r["bin"], "claude")
        self.assertEqual(r["path_map"], {REPO: REPO})
        sb = r["settings"]["sandbox"]
        self.assertTrue(sb["enableWeakerNestedSandbox"])
        self.assertEqual(sb["network"]["allowedDomains"], ["github.com"])
        fw = build("container", LOOPSTER_SANDBOX_FIREWALL="1")["wrap"]
        self.assertIn("NET_ADMIN", fw)
        self.assertIn("LOOPSTER_SANDBOX_FIREWALL=1", fw)
        self.assertEqual(build("container")["wrap"][0], "/usr/bin/docker")      # auto: docker first

    def test_container_windows(self):
        r = build("container", plat="windows")
        self.assertTrue(r["ok"], r["reason"])
        self.assertNotIn("--user", r["wrap"])
        target = "/workspace/acme-shop"
        self.assertIn(f"type=bind,source={REPO},target={target}", r["wrap"])
        self.assertEqual(r["path_map"], {REPO: target})

    def test_windows_refuses_host_modes(self):
        for m in ("repo", "strict", "process"):
            r = build(m, plat="windows")
            self.assertFalse(r["ok"], m)
            self.assertIn("native Windows", r["reason"])
            self.assertEqual(r["wrap"], [])

    def test_container_no_engine(self):
        vals = {k: "" for k in sandbox.KEYS}
        vals.update(LOOPSTER_SANDBOX_ENGINE="auto", LOOPSTER_SANDBOX_IMAGE="i:1", LOOPSTER_SANDBOX_FIREWALL="0")
        r = sandbox.build("container", LOOP, REPO, vals, home=HOME, kit_home=KITH, plat="linux",
                          which=lambda n: None, ids=(1, 1))
        self.assertFalse(r["ok"])
        self.assertIn("docker or podman", r["reason"])

    def test_merge_settings(self):
        base = {"hooks": {"Stop": [1]}, "permissions": {"allow": ["Skill"], "deny": ["X"]}, "env": {"A": "1"}}
        extra = {"permissions": {"allow": ["Bash", "Skill"], "blockWritesOutsideWorkingDirectories": True},
                 "sandbox": {"enabled": True}}
        m = sandbox.merge_settings(base, extra)
        self.assertEqual(m["permissions"]["allow"], ["Skill", "Bash"])
        self.assertEqual(m["permissions"]["deny"], ["X"])
        self.assertTrue(m["permissions"]["blockWritesOutsideWorkingDirectories"])
        self.assertEqual(m["hooks"], {"Stop": [1]})
        self.assertEqual(base["permissions"]["allow"], ["Skill"])           # inputs untouched



GUARD_FILES = ["runner.sh", "start.sh", "status.py", "controls.py", "start.ps1", "TASKS.md", "PROGRESS.md",
               "OWNER_QUEUE.md", "models.conf", "selftest.log", "selftest.pid", "README.md"]


def gbuild(mode, workdir=REPO, plat="linux", exists=lambda p: True, **values):
    vals = {k: "" for k in sandbox.KEYS}
    vals.update(LOOPSTER_SANDBOX=mode, LOOPSTER_SANDBOX_IMAGE="loopster-worker:4", LOOPSTER_SANDBOX_ENGINE="auto",
                LOOPSTER_SANDBOX_FIREWALL="0")
    vals.update(values)
    return sandbox.build(mode, LOOP, workdir, vals, home=HOME, kit_home=KITH, plat=plat,
                         which=lambda n: f"/usr/bin/{n}", ids=(1000, 1000), repo_root=REPO,
                         listdir=lambda d: list(GUARD_FILES), exists=exists)


def guarded_paths(base, git=REPO):
    """The machinery under one loop directory that a confined worker must not write (S035a)."""
    return [base + "/" + n for n in ("models.conf", ".state/controls.json", ".state/requests", "PROMPT.md",
                                     "VERIFY_PROMPT.md", "verify.conf", "engine", "__pycache__", "runner.sh",
                                     "start.sh", "status.py", "controls.py", "start.ps1")] + \
        ([git + "/.git/hooks", git + "/.git/config"] if git else [])


WRITABLE = [LOOP + "/" + n for n in ("TASKS.md", "PROGRESS.md", "OWNER_QUEUE.md", "selftest.log", "selftest.pid",
                                     ".state", ".state/handoff", ".state/turn-budget", "README.md")]


class MachineryDenyTests(unittest.TestCase):
    """S035a: a confined worker cannot change what the unconfined runner runs or reads next."""

    def _perm_rules(self, deny):
        for tool in ("Edit", "Write"):
            for r in ("//srv/acme-shop/loopster/models.conf", "//srv/acme-shop/loopster/.state/controls.json",
                      "//srv/acme-shop/loopster/.state/requests/**", "//srv/acme-shop/loopster/engine/**",
                      "//srv/acme-shop/loopster/*.sh", "//srv/acme-shop/loopster/*.py", "//srv/acme-shop/loopster/*.ps1",
                      "//srv/acme-shop/loopster/PROMPT.md", "//srv/acme-shop/loopster/VERIFY_PROMPT.md",
                      "//srv/acme-shop/loopster/verify.conf", "//srv/acme-shop/.git/hooks/**",
                      "//srv/acme-shop/.git/config"):
                self.assertIn(f"{tool}({r})", deny)
        self.assertFalse(any("TASKS.md" in d or "PROGRESS.md" in d or "OWNER_QUEUE" in d for d in deny))

    def test_repo_and_strict(self):
        for mode in ("repo", "strict"):
            r = gbuild(mode)
            self.assertTrue(r["ok"], r["reason"])
            dw = r["settings"]["sandbox"]["filesystem"]["denyWrite"]
            for p in guarded_paths(LOOP):
                self.assertIn(p, dw, (mode, p))
            for p in WRITABLE:
                self.assertNotIn(p, dw, (mode, p))
            self.assertFalse(any("*" in p for p in dw), dw)          # globs are not honoured on Linux: exact paths
            self._perm_rules(r["settings"]["permissions"]["deny"])

    def test_process(self):
        r = gbuild("process")
        s = json.loads(r["files"][LOOP + "/.state/srt-settings.json"])
        dw = s["filesystem"]["denyWrite"]
        for p in guarded_paths(LOOP) + ["~/.claude/settings.json", KITH]:
            self.assertIn(p, dw)
        for p in WRITABLE:
            self.assertNotIn(p, dw)
        self.assertFalse(any("*" in p for p in dw), dw)

    def test_container_readonly_mounts(self):
        r = gbuild("container")
        w = r["wrap"]
        self.assertEqual(w[-1], "loopster-worker:4")
        for p in guarded_paths(LOOP):
            self.assertIn(f"type=bind,source={p},target={p},readonly", w)
        self.assertFalse(any(("TASKS.md" in x or "PROGRESS.md" in x) for x in w))
        # the repository mount comes first, the read-only mounts over it after
        self.assertLess(w.index(f"type=bind,source={REPO},target={REPO}"),
                        w.index(f"type=bind,source={LOOP}/models.conf,target={LOOP}/models.conf,readonly"))
        self.assertEqual(r["files"], {})

    def test_container_missing_paths(self):
        r = gbuild("container", exists=lambda p: False)
        w = r["wrap"]
        # the runner reads these when present: they are created (no-op content) and then mounted read-only
        ov = LOOP + "/.state/controls.json"
        self.assertEqual(json.loads(r["files"][ov]), {"version": 1, "updated": 0, "values": {}, "overrides": {}})
        self.assertIn(LOOP + "/.state/requests/.keep", r["files"])
        self.assertIn(LOOP + "/__pycache__/.keep", r["files"])
        for p in (ov, LOOP + "/.state/requests", LOOP + "/__pycache__"):
            self.assertIn(f"type=bind,source={p},target={p},readonly", w)
        # other missing paths cannot be bind-mounted: no mount (docker refuses a missing source)
        self.assertFalse(any(f"source={LOOP}/models.conf," in x for x in w))

    def test_container_windows_targets(self):
        r = gbuild("container", plat="windows")
        self.assertIn(f"type=bind,source={LOOP}/models.conf,target=/workspace/acme-shop/loopster/models.conf,readonly",
                      r["wrap"])

    def test_worktree_same_paths(self):
        wt = LOOP + "/.worktrees/S005"
        r = gbuild("repo", workdir=wt)
        dw = r["settings"]["sandbox"]["filesystem"]["denyWrite"]
        for p in guarded_paths(LOOP) + guarded_paths(wt + "/loopster", git=None):
            self.assertIn(p, dw)
        self.assertNotIn(wt + "/loopster/TASKS.md", dw)
        self.assertIn(REPO + "/.git", r["settings"]["sandbox"]["filesystem"]["allowWrite"])
        self.assertIn("Edit(//srv/acme-shop/loopster/.worktrees/S005/loopster/*.py)", r["settings"]["permissions"]["deny"])
        s = json.loads(gbuild("process", workdir=wt)["files"][LOOP + "/.state/srt-settings.json"])
        self.assertIn(wt + "/loopster/runner.sh", s["filesystem"]["denyWrite"])
        c = gbuild("container", workdir=wt)["wrap"]
        self.assertIn(f"type=bind,source={wt}/loopster/engine,target={wt}/loopster/engine,readonly", c)

    def test_off_untouched(self):
        self.assertEqual(gbuild("off"), {"mode": "off", "ok": True, "reason": "", "drop": [], "add": [],
                                         "settings": {}, "wrap": [], "env": {}, "files": {}})

    def test_real_listing(self):
        with tempfile.TemporaryDirectory() as d:
            loop = Path(d) / "loopster"
            (loop / "engine").mkdir(parents=True)
            for n in ("runner.sh", "status.py", "TASKS.md", "x.log"):
                (loop / n).write_text("x\n", encoding="utf-8")
            vals = {k: "" for k in sandbox.KEYS}
            r = sandbox.build("repo", loop.as_posix(), d, vals, home=HOME, kit_home=KITH, plat="linux",
                              which=lambda n: n, ids=(1, 1))
            dw = r["settings"]["sandbox"]["filesystem"]["denyWrite"]
            self.assertIn(f"{loop.as_posix()}/runner.sh", dw)
            self.assertIn(f"{loop.as_posix()}/status.py", dw)
            self.assertNotIn(f"{loop.as_posix()}/TASKS.md", dw)
            self.assertNotIn(f"{loop.as_posix()}/x.log", dw)


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sbx."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cfg = self.tmp / "claude"
        self.cfg.mkdir()
        # the runner's self-test exports LOOPSTER_CLAUDE_BIN (a stand-in path): check() must look up plain `claude`
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("LOOPSTER_CLAUDE_BIN", None)

    def check(self, mode, have=("claude", "bwrap", "socat", "srt", "rg", "docker", "podman", "sh", "unshare"), plat="linux",
              runs=None, **values):
        runs = runs or {}
        calls = []

        def run(argv):
            calls.append(argv)
            for prefix, res in runs.items():
                if " ".join(argv).startswith(prefix):
                    return res
            if argv[-1] == "--version":
                return 0, "2.1.333 (Claude Code)"
            return 0, ""

        vals = {k: "" for k in sandbox.KEYS}
        vals.update(LOOPSTER_SANDBOX_ENGINE="auto", LOOPSTER_SANDBOX_IMAGE="loopster-worker:4", LOOPSTER_SANDBOX_FIREWALL="0")
        vals.update(values)
        r = sandbox.check(mode, vals, plat=plat, which=lambda n: f"/usr/bin/{n}" if n in have else None, run=run,
                          claude_config=str(self.cfg))
        return r, calls

    def test_off_and_ok(self):
        self.assertTrue(self.check("off")[0]["ok"])
        r, calls = self.check("repo")
        self.assertTrue(r["ok"], r["reason"])
        self.assertIn(["/usr/bin/bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "true"], calls)

    def test_missing_tools(self):
        self.assertEqual(self.check("repo", have=("claude", "socat"))[0]["reason"], "bubblewrap not installed")
        self.assertEqual(self.check("repo", have=("claude", "bwrap"))[0]["reason"], "socat not installed")
        self.assertEqual(self.check("strict", have=("bwrap", "socat"))[0]["reason"], "claude not found")
        self.assertIn("srt", self.check("process", have=("claude", "bwrap", "socat", "rg"))[0]["reason"])
        self.assertIn("ripgrep", self.check("process", have=("claude", "bwrap", "socat", "srt"))[0]["reason"])
        self.assertTrue(self.check("repo", have=("claude",), plat="darwin")[0]["ok"])   # Seatbelt built in

    def test_verify_needs_srt_in_repo_and_strict(self):
        # FEATURES § 2.3 (S029): verify commands run under srt, so LOOPSTER_VERIFY != off needs it in repo/strict
        have = ("claude", "bwrap", "socat", "sh", "unshare")
        self.assertTrue(self.check("repo", have=have)[0]["ok"])
        self.assertTrue(self.check("repo", have=have, LOOPSTER_VERIFY="off")[0]["ok"])
        for mode in ("repo", "strict"):
            r = self.check(mode, have=have, LOOPSTER_VERIFY="commands")[0]
            self.assertFalse(r["ok"])
            self.assertIn("srt", r["reason"])
        self.assertTrue(self.check("strict", have=have + ("srt",), LOOPSTER_VERIFY="full")[0]["ok"])

    def test_old_claude_and_bwrap_probe(self):
        r, _ = self.check("repo", runs={"/usr/bin/claude --version": (0, "2.1.300 (Claude Code)")})
        self.assertIn("2.1.314", r["reason"])
        r, _ = self.check("repo", runs={"/usr/bin/bwrap": (1, "bwrap: setting up uid map: Permission denied")})
        self.assertIn("bubblewrap cannot start", r["reason"])

    NESTED = "/usr/bin/bwrap --ro-bind / / --dev /dev --proc /proc --unshare-user"

    def test_nested_userns_probe(self):
        # S028a: Ubuntu's unpriv_bwrap profile lets plain bwrap start but denies a nested user namespace
        r, calls = self.check("repo", runs={self.NESTED: (1, "unshare: write failed /proc/self/uid_map")})
        self.assertFalse(r["ok"])
        self.assertIn("bubblewrap cannot nest a user namespace", r["reason"])
        self.assertIn("kernel.apparmor_restrict_unprivileged_userns=0", r["reason"])
        self.assertIn(["/usr/bin/bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
                       "--unshare-user", "/usr/bin/sh", "-c", "unshare -U -r true"], calls)
        r, _ = self.check("strict", runs={self.NESTED: (1, "")})
        self.assertIn("cannot nest", r["reason"])
        r, _ = self.check("process", runs={self.NESTED: (1, "")})
        self.assertIn("cannot nest", r["reason"])
        r, _ = self.check("repo")
        self.assertTrue(r["ok"], r["reason"])
        self.assertIn("bubblewrap nested userns", r["checks"])
        # no unshare on PATH: the probe is skipped with a note, the check still passes
        r, calls = self.check("repo", have=("claude", "bwrap", "socat", "sh"))
        self.assertTrue(r["ok"], r["reason"])
        self.assertFalse(any("--unshare-user" in c for c in calls))
        self.assertTrue(any("skipped" in c for c in r["checks"]))

    def test_user_excluded_commands(self):
        (self.cfg / "settings.json").write_text(json.dumps({"sandbox": {"excludedCommands": ["docker"]}}), encoding="utf-8")
        self.assertEqual(self.check("repo")[0]["reason"], "excludedCommands set in user settings")
        self.assertTrue(self.check("process")[0]["ok"])

    def test_windows(self):
        r, _ = self.check("repo", plat="windows")
        self.assertFalse(r["ok"])
        self.assertIn("native Windows", r["reason"])
        self.assertTrue(self.check("container", plat="windows")[0]["ok"])

    def test_container(self):
        r, _ = self.check("container", have=("claude",))
        self.assertIn("docker or podman", r["reason"])
        r, _ = self.check("container", runs={"/usr/bin/docker info": (1, "Cannot connect")})
        self.assertIn("docker is not running", r["reason"])
        r, _ = self.check("container", runs={"/usr/bin/docker image inspect": (1, "No such image")})
        self.assertIn("loopster-worker:4", r["reason"])


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sbxcli."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.loop = self.tmp / "loopster"
        (self.loop / ".state").mkdir(parents=True)

    def cli(self, *args, **env):
        e = {k: v for k, v in os.environ.items() if k not in controls.CATALOGUE}
        e.update(LOOPSTER_CONFIG="", HOME=str(self.tmp), **env)
        return subprocess.run([sys.executable, "-B", str(KIT / "engine" / "sandbox.py"), *args],
                              capture_output=True, text=True, env=e)

    def test_usage(self):
        self.assertEqual(self.cli().returncode, 2)
        self.assertEqual(self.cli("argv", "--mode", "bogus", "--loop-dir", str(self.loop)).returncode, 2)

    def test_argv_off_and_repo(self):
        r = self.cli("argv", "--loop-dir", str(self.loop), "--workdir", str(self.tmp), "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["mode"], "off")
        if os.name == "nt":  # the srt modes (strict, repo) are POSIX only: Windows refuses them
            return
        out = self.loop / ".state" / "worker-settings.json"
        out.write_text(json.dumps({"hooks": {"Stop": []}}), encoding="utf-8")
        r = self.cli("argv", "--mode", "strict", "--loop-dir", str(self.loop), "--workdir", str(self.tmp), "--json",
                     "--settings-out", str(out), LOOPSTER_SANDBOX_NET="github.com")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(d["settings"]["sandbox"]["network"]["allowedDomains"], ["github.com"])
        merged = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(merged["hooks"], {"Stop": []})
        self.assertTrue(merged["permissions"]["blockReadsOutsideWorkingDirectories"])
        self.assertEqual(json.loads((self.loop / ".state" / "sandbox-mcp-empty.json").read_text(encoding="utf-8")),
                         {"mcpServers": {}})

    def test_argv_bad_value_from_env(self):
        r = self.cli("argv", "--mode", "repo", "--loop-dir", str(self.loop), "--json", LOOPSTER_SANDBOX_NET="a b$c")
        d = json.loads(r.stdout)                       # fail closed: a bad value never widens the sandbox
        self.assertEqual((r.returncode, d["ok"]), (1, False))
        self.assertIn("LOOPSTER_SANDBOX_NET", d["reason"])

    def test_check_json_exit(self):
        r = self.cli("check", "--mode", "off", "--loop-dir", str(self.loop), "--json")
        self.assertEqual((r.returncode, json.loads(r.stdout)["ok"]), (0, True))
        r = self.cli("check", "--mode", "process", "--loop-dir", str(self.loop), "--json", PATH=str(self.tmp))
        d = json.loads(r.stdout)
        self.assertEqual((r.returncode, d["ok"]), (1, False))
        self.assertTrue(d["reason"])


FAKE_ENGINE = """#!{py}
import json, os, sys
name = os.path.basename(sys.argv[0])
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps([name] + sys.argv[1:]) + "\\n")
a = sys.argv[1:]
if a[:1] == ["build"]:
    sys.exit(int(os.environ.get("FAKE_BUILD_RC", "0")))
if a[:2] == ["image", "inspect"]:
    sys.exit(int(os.environ.get("FAKE_INSPECT_RC", "0")))
if a[:1] == ["run"]:
    print(os.environ.get("FAKE_RUN_OUT", "2.1.334 (Claude Code)"))
    sys.exit(int(os.environ.get("FAKE_RUN_RC", "0")))
sys.exit(0)
"""


class ImageTokenTests(unittest.TestCase):
    """S004a: `image build|check` and `token set` against a fake docker/podman on PATH."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sbximg."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for n in ("docker", "podman"):
            f = self.bin / n
            f.write_text(FAKE_ENGINE.format(py=sys.executable), encoding="utf-8")
            f.chmod(0o755)
        self.log = self.tmp / "engine.log"
        self.kith = self.tmp / "kit"

    def cli(self, *args, stdin="", **env):
        e = {k: v for k, v in os.environ.items() if k not in controls.CATALOGUE}
        e.update(LOOPSTER_CONFIG="", HOME=str(self.tmp), PATH=str(self.bin), FAKE_LOG=str(self.log),
                 LOOPSTER_HOME=str(self.kith))
        e.update(env)
        return subprocess.run([sys.executable, "-B", str(KIT / "engine" / "sandbox.py"), *args],
                              input=stdin, capture_output=True, text=True, env=e)

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]

    @unittest.skipIf(os.name == "nt", "the fake engine is a shebang script")
    def test_build_argv_per_engine(self):
        ctx = (KIT / "engine" / "container").as_posix()
        r = self.cli("image", "build", "--json")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        d = json.loads(r.stdout)
        self.assertTrue(d["ok"])
        self.assertEqual(self.calls(), [["docker", "build", "-t", "loopster-worker:4", "--build-arg",
                                         "CLAUDE_CODE_VERSION=latest", "-f", ctx + "/Dockerfile", ctx]])
        self.log.unlink()
        r = self.cli("image", "build", "--claude-version", "2.1.334", LOOPSTER_SANDBOX_ENGINE="podman",
                     LOOPSTER_SANDBOX_IMAGE="acme/worker:7")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls()[0][:6], ["podman", "build", "-t", "acme/worker:7", "--build-arg",
                                               "CLAUDE_CODE_VERSION=2.1.334"])
        r = self.cli("image", "build", "--claude-version", "1.0; rm -rf /")
        self.assertEqual(r.returncode, 1)                       # a version is digits and dots (or latest/stable)
        r = self.cli("image", "build", "--json", FAKE_BUILD_RC="3")
        d = json.loads(r.stdout)
        self.assertEqual((r.returncode, d["ok"]), (1, False))
        self.assertIn("build failed", d["reason"])

    @unittest.skipIf(os.name == "nt", "the fake engine is a shebang script")
    def test_check(self):
        r = self.cli("image", "check", "--json")
        d = json.loads(r.stdout)
        self.assertEqual((r.returncode, d["ok"], d["version"]), (0, True, "2.1.334"), r.stderr)
        self.assertEqual(self.calls(), [["docker", "image", "inspect", "loopster-worker:4"],
                                        ["docker", "run", "--rm", "loopster-worker:4", "claude", "--version"]])
        r = self.cli("image", "check", "--json", FAKE_INSPECT_RC="1")
        d = json.loads(r.stdout)
        self.assertEqual((r.returncode, d["ok"]), (1, False))
        self.assertIn("not built", d["reason"])
        r = self.cli("image", "check", FAKE_RUN_RC="127", FAKE_RUN_OUT="claude: not found")
        self.assertEqual(r.returncode, 1)
        self.assertIn("claude --version failed", r.stdout)
        r = self.cli("image", "check", "--json", PATH=str(self.tmp))       # no engine at all
        self.assertEqual((r.returncode, json.loads(r.stdout)["ok"]), (1, False))

    @unittest.skipIf(os.name == "nt", "the fake engine is a shebang script")
    def test_loop_dir_values(self):
        loop = self.tmp / "loopster"
        (loop / ".state").mkdir(parents=True)
        (loop / "models.conf").write_text("LOOPSTER_SANDBOX_ENGINE=podman\n", encoding="utf-8")
        r = self.cli("image", "check", "--loop-dir", str(loop))
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(self.calls()[0][0], "podman")

    def test_token_set(self):
        tok = "sk-ant-oat01-" + "Zq9" * 20
        r = self.cli("token", "set", "--json", stdin=tok + "\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        f = self.kith / "secrets" / "claude-token"
        self.assertEqual(f.read_text(encoding="utf-8").strip(), tok)
        if os.name != "nt":
            self.assertEqual(f.stat().st_mode & 0o777, 0o600)
            self.assertEqual(f.parent.stat().st_mode & 0o777, 0o700)
        self.assertNotIn(tok, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout)["path"], f.as_posix())
        # the token never reaches an engine argv (the fake engine is a shebang script: POSIX only)
        if os.name != "nt":
            self.cli("image", "build")
            self.cli("image", "check")
            self.assertTrue(self.calls())
            self.assertNotIn(tok, self.log.read_text(encoding="utf-8"))
        for bad in ("", "two words", "a\tb"):
            r = self.cli("token", "set", stdin=bad + "\n")
            self.assertEqual(r.returncode, 1, bad)
            self.assertEqual(f.read_text(encoding="utf-8").strip(), tok)        # unchanged

    def test_dockerfile(self):
        d = KIT / "engine" / "container"
        text = (d / "Dockerfile").read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^FROM node:")
        self.assertRegex(text, r"(?m)^ARG CLAUDE_CODE_VERSION")
        for pkg in ("git", "python3", "bubblewrap", "socat"):
            self.assertRegex(text, rf"\b{pkg}\b")
        self.assertRegex(text, r"(?m)^USER (?!root)")
        self.assertIn("@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}", text)
        ep = (d / "entrypoint.sh").read_text(encoding="utf-8")
        self.assertIn('"${LOOPSTER_SANDBOX_FIREWALL:-0}" = "1"', ep)    # the firewall runs only when asked for
        self.assertTrue((d / "init-firewall.sh").exists())
        if shutil.which("bash") and os.name != "nt":  # Windows runners' bash may be the WSL launcher
            for n in ("entrypoint.sh", "init-firewall.sh"):
                self.assertEqual(subprocess.run(["bash", "-n", str(d / n)]).returncode, 0, n)

    def test_firewall_argv(self):
        r = build("container", LOOPSTER_SANDBOX_NET="github.com", LOOPSTER_SANDBOX_FIREWALL="1")
        w = r["wrap"]
        self.assertEqual(w[w.index("--user") + 1], "0:0")  # root for iptables; the entrypoint drops to the ids
        self.assertIn("LOOPSTER_UID=1000", w)
        self.assertIn("LOOPSTER_GID=1000", w)
        allow = next(x for x in w if x.startswith("LOOPSTER_FIREWALL_ALLOW="))
        self.assertEqual(allow.split("=", 1)[1].split(), list(sandbox.ANTHROPIC_HOSTS) + ["github.com"])
        w = build("container", plat="windows", LOOPSTER_SANDBOX_FIREWALL="1")["wrap"]
        self.assertEqual(w[w.index("--user") + 1], "0:0")
        self.assertNotIn("LOOPSTER_UID=1000", w)


if __name__ == "__main__":
    unittest.main()
