"""Connection check and fault scope kit/engine/connectivity.py (FEATURES § 14.2, S006): hosts (API host from
ANTHROPIC_BASE_URL, git remote host forms), DNS/TCP/TLS/proxy checks through a fake resolver and connector (no test
opens a real connection), the 15 s budget, the 60 s cache, the CLI error patterns (same list as the runners'
ENV_FAULT_RE), and the `Fault scope:` parser for PROGRESS entries and parallel handoffs."""
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
import connectivity as cn  # noqa: E402


class FakeNet:
    """Resolver + connector: `dns_fail` / `tcp_fail` map host → error text; records every call."""

    def __init__(self, dns_fail=None, tcp_fail=None, dns_ms=0.0):
        self.dns_fail, self.tcp_fail, self.calls = dict(dns_fail or {}), dict(tcp_fail or {}), []
        self.dns_ms = dns_ms

    def resolve(self, host, port, timeout):
        self.calls.append(("dns", host, port, round(timeout, 1)))
        if host in self.dns_fail:
            raise OSError(self.dns_fail[host])

    def connect(self, host, port, timeout, tls, proxy):
        self.calls.append(("tcp", host, port, tls, proxy))
        if host in self.tcp_fail:
            raise OSError(self.tcp_fail[host])


class Hosts(unittest.TestCase):
    def test_api_host_default_and_base_url(self):
        self.assertEqual(cn.api_target({}), ("api.anthropic.com", 443))
        self.assertEqual(cn.api_target({"ANTHROPIC_BASE_URL": "https://gw.example.test:8443/v1"}),
                         ("gw.example.test", 8443))
        self.assertEqual(cn.api_target({"ANTHROPIC_BASE_URL": "http://127.0.0.1:4000"}), ("127.0.0.1", 4000))
        self.assertEqual(cn.api_target({"ANTHROPIC_BASE_URL": "  "}), ("api.anthropic.com", 443))

    def test_remote_url_forms(self):
        cases = {
            "git@github.com:me/repo.git": ("github.com", 22),
            "ssh://git@gitlab.example.test/me/repo.git": ("gitlab.example.test", 22),
            "ssh://git@host.test:2222/r.git": ("host.test", 2222),
            "https://github.com/me/repo.git": ("github.com", 443),
            "https://user@code.test:8443/r": ("code.test", 8443),
            "http://plain.test/r": ("plain.test", 80),
            "/srv/git/repo.git": None,
            "../other": None,
            "file:///srv/git/repo.git": None,
            "": None,
        }
        for url, want in cases.items():
            self.assertEqual(cn.remote_target(url), want, url)

    def test_git_remote_url_prefers_upstream_then_origin(self):
        with tempfile.TemporaryDirectory() as d:
            def git(*a):
                subprocess.run(["git", "-C", d, *a], check=True, capture_output=True)
            git("init", "-q", "-b", "main")
            self.assertEqual(cn.git_remote_url(d), "")          # no remote
            git("remote", "add", "origin", "git@origin.test:o/r.git")
            self.assertEqual(cn.git_remote_url(d), "git@origin.test:o/r.git")
            git("remote", "add", "up", "https://up.test/o/r.git")
            git("config", "branch.main.remote", "up")
            self.assertEqual(cn.git_remote_url(d), "https://up.test/o/r.git")
        self.assertEqual(cn.git_remote_url("/nonexistent/dir/for/test"), "")


class Check(unittest.TestCase):
    def test_all_ok_checks_dns_then_tcp_with_tls_on_443(self):
        net = FakeNet()
        r = cn.check([("api.anthropic.com", 443), ("github.com", 22)], resolver=net.resolve, connector=net.connect,
                     env={})
        self.assertTrue(r["ok"])
        self.assertEqual(r["kind"], "")
        self.assertEqual([c["check"] for c in r["checks"]], ["dns", "tls", "dns", "tcp"])
        self.assertTrue(all(c["ok"] for c in r["checks"]))
        self.assertIn(("tcp", "api.anthropic.com", 443, True, None), net.calls)
        self.assertIn(("tcp", "github.com", 22, False, None), net.calls)
        self.assertEqual(net.calls[0][3], 3.0)     # DNS timeout 3 s

    def test_dns_failure_is_down_and_skips_connect(self):
        net = FakeNet(dns_fail={"api.anthropic.com": "timed out"})
        r = cn.check([("api.anthropic.com", 443)], resolver=net.resolve, connector=net.connect, env={})
        self.assertFalse(r["ok"])
        self.assertEqual(r["kind"], "connection")
        self.assertEqual(r["checks"][-1]["host"], "api.anthropic.com")
        self.assertEqual(r["checks"][-1]["check"], "dns")
        self.assertEqual(r["checks"][-1]["error"], "timed out")
        self.assertNotIn("tcp", [c[0] for c in net.calls])
        self.assertEqual(set(r["checks"][-1]), {"host", "check", "ok", "ms", "error"})

    def test_remote_failure_is_down(self):
        net = FakeNet(tcp_fail={"github.com": "connection refused"})
        r = cn.check([("api.anthropic.com", 443), ("github.com", 22)], resolver=net.resolve, connector=net.connect,
                     env={})
        self.assertFalse(r["ok"])
        self.assertEqual(cn.summary(r), "github.com tcp: connection refused")

    def test_proxy_connects_to_proxy(self):
        net = FakeNet()
        r = cn.check([("api.anthropic.com", 443)], resolver=net.resolve, connector=net.connect,
                     env={"https_proxy": "http://proxy.test:3128"})
        self.assertTrue(r["ok"])
        self.assertIn(("dns", "proxy.test", 3128, 3.0), net.calls)
        self.assertIn(("tcp", "api.anthropic.com", 443, True, ("proxy.test", 3128)), net.calls)
        self.assertEqual(r["checks"][-1]["check"], "proxy")

    def test_budget_stops_after_15_seconds(self):
        t = [0.0]

        def clock():
            return t[0]

        def slow_resolve(host, port, timeout):
            t[0] += 8.0

        r = cn.check([("a.test", 443), ("b.test", 443), ("c.test", 22)], resolver=slow_resolve,
                     connector=lambda *a: None, env={}, clock=clock)
        self.assertFalse(r["ok"])
        self.assertEqual(r["checks"][-1]["error"], "check budget (15 s) used up")

    def test_proxy_connect_reply_parsing(self):
        self.assertTrue(cn.connect_ok(b"HTTP/1.1 200 Connection established\r\n\r\n"))
        self.assertTrue(cn.connect_ok(b"HTTP/1.0 200 OK\r\n"))
        self.assertFalse(cn.connect_ok(b"HTTP/1.1 407 Proxy Authentication Required\r\n"))
        self.assertFalse(cn.connect_ok(b""))

    def test_cache(self):
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d) / "connection.json"
            calls = []

            def run():
                calls.append(1)
                return {"ok": True, "kind": "", "checks": []}
            r1 = cn.cached(run, str(cache), max_age=60, now=1000.0)
            r2 = cn.cached(run, str(cache), max_age=60, now=1059.0)
            r3 = cn.cached(run, str(cache), max_age=60, now=1061.0)
            self.assertEqual(len(calls), 2)
            self.assertEqual(r1, r2)
            self.assertTrue(r3["ok"])
            cache.write_text("{broken", encoding="utf-8")
            cn.cached(run, str(cache), max_age=60, now=1062.0)
            self.assertEqual(len(calls), 3)


class Classify(unittest.TestCase):
    def test_patterns_match_runners(self):
        lib = (KIT / "lib.sh").read_text(encoding="utf-8")
        ps = (KIT / "win" / "runner.ps1").read_text(encoding="utf-8")
        sh_re = re.search(r"^ENV_FAULT_RE='([^']*)'", lib, re.M).group(1)
        ps_re = re.search(r"^\$script:ENV_FAULT_RE = '([^']*)'", ps, re.M).group(1)
        self.assertEqual(cn.CLI_ERROR_PATTERN, sh_re)
        self.assertEqual(cn.CLI_ERROR_PATTERN, ps_re)

    def test_classify_last_five_lines(self):
        for line in ("Error: connect ECONNREFUSED 1.2.3.4:443", "TypeError: fetch failed", "API Error: 529 Overloaded",
                     "getaddrinfo ENOTFOUND api.anthropic.com", "HTTP 503", "socket hang up"):
            self.assertEqual(cn.classify(f"work\n{line}\n"), "connection", line)
        self.assertEqual(cn.classify("all fine\nSTEP_DONE S1\n"), "")
        self.assertEqual(cn.classify("ECONNRESET\n" + "ok\n" * 5), "")      # older than the last 5 lines
        self.assertEqual(cn.classify(""), "")


PROGRESS = """# Loop progress log

---

### S4 — ENV_FAULT — 2026-12-06 10:00 UTC
- Did: postgres down
- Fault scope: machine
- Probe: `pg_isready`

### S5 — ENV_FAULT — 2026-12-06 10:05 UTC
- Did: owner file dirty
- Handoff: none

### S5 — DONE — 2026-12-06 10:30 UTC
- Fault scope: machine

### S6 — ENV_FAULT — 2026-12-06 11:00 UTC
- Did: network gone
- Fault scope: Machine

### S6 — ENV_FAULT — 2026-12-06 11:10 UTC
- Did: database
- Fault scope: step

### S7 — ENV_FAULT — 2026-12-06 12:00 UTC
- Fault scope: weather
"""

HANDOFF = """status: ENV_FAULT
marker: LOOPSTER_ENV_FAULT
--- progress
### S9 — ENV_FAULT — 2026-12-06 12:00 UTC
- Did: no network
- Fault scope: machine
--- probe
curl -sI https://example.test
"""


class Scope(unittest.TestCase):
    def test_scope_of_last_env_fault_entry(self):
        self.assertEqual(cn.fault_scope(PROGRESS, "S4"), ("machine", ""))
        self.assertEqual(cn.fault_scope(PROGRESS, "S5"), ("step", ""))        # no line; a DONE entry never counts
        self.assertEqual(cn.fault_scope(PROGRESS, "S6"), ("step", ""))        # the last entry wins
        self.assertEqual(cn.fault_scope(PROGRESS, "S8"), ("step", ""))        # no entry at all
        self.assertEqual(cn.fault_scope(PROGRESS, "S7"),
                         ("step", 'fault scope: unknown value "weather" for S7; using step'))
        self.assertEqual(cn.fault_scope(HANDOFF, "S9"), ("machine", ""))
        self.assertEqual(cn.fault_scope(PROGRESS.replace("\n", "\r\n"), "S4"), ("machine", ""))

    def test_scope_value_is_case_insensitive(self):
        text = "### S6 — ENV_FAULT — 2026-12-06 11:00 UTC\n- Fault scope: Machine\n"
        self.assertEqual(cn.fault_scope(text, "S6"), ("machine", ""))

    def test_step_id_does_not_match_prefix(self):
        self.assertEqual(cn.fault_scope(PROGRESS, "S"), ("step", ""))
        text = "### S40 — ENV_FAULT — x\n- Fault scope: machine\n"
        self.assertEqual(cn.fault_scope(text, "S4"), ("step", ""))


OWNER_FAULTS = """### S4 — ENV_FAULT — 2026-12-07 10:00 UTC
- Did: the sandbox needs bubblewrap
- Kind: owner — install bubblewrap: `sudo apt install bubblewrap`
- Fault scope: step
- Probe: `command -v bwrap`

### S5 — ENV_FAULT — 2026-12-07 10:05 UTC
- Did: the database is restarting
- Kind: transient

### S6 — ENV_FAULT — 2026-12-07 10:10 UTC
- Kind: owner

### S7 — ENV_FAULT — 2026-12-07 10:15 UTC
- Kind: weather

### S8 — ENV_FAULT — 2026-12-07 10:20 UTC
- Kind: owner
- Owner action: sign in again with `claude setup-token`

### S9 — ENV_FAULT — 2026-12-07 10:25 UTC
- Kind: owner — the disk is full
- Fault scope: machine
"""


class FaultKind(unittest.TestCase):
    """OWNER-UX § 6d.1 (4.7 S005): `- Kind: owner|transient` in a worker's ENV_FAULT entry."""

    def test_owner_with_action_text(self):
        self.assertEqual(cn.fault_kind(OWNER_FAULTS, "S4"),
                         ("owner", "install bubblewrap: `sudo apt install bubblewrap`", ""))

    def test_transient_missing_and_unknown(self):
        self.assertEqual(cn.fault_kind(OWNER_FAULTS, "S5"), ("transient", "", ""))
        self.assertEqual(cn.fault_kind(OWNER_FAULTS, "S3"), ("transient", "", ""))            # no entry: as 4.2
        self.assertEqual(cn.fault_kind(PROGRESS, "S4"), ("transient", "", ""))         # no Kind line
        self.assertEqual(cn.fault_kind(OWNER_FAULTS, "S7"),
                         ("transient", "", 'fault kind: unknown value "weather" for S7; using transient'))

    def test_owner_without_text_and_owner_action_line(self):
        self.assertEqual(cn.fault_kind(OWNER_FAULTS, "S6"),
                         ("owner", "see the ENV_FAULT entry of S6 in loopster/PROGRESS.md", ""))
        self.assertEqual(cn.fault_kind(OWNER_FAULTS, "S8"), ("owner", "sign in again with `claude setup-token`", ""))

    def test_machine_scope_wins(self):
        # a fault of the whole machine sets no step aside: the loop waits as 4.2 does
        self.assertEqual(cn.fault_kind(OWNER_FAULTS, "S9"), ("transient", "", ""))

    def test_last_entry_wins_and_crlf(self):
        text = OWNER_FAULTS + "\n### S4 — ENV_FAULT — 2026-12-07 11:00 UTC\n- Kind: transient\n"
        self.assertEqual(cn.fault_kind(text, "S4"), ("transient", "", ""))
        self.assertEqual(cn.fault_kind(OWNER_FAULTS.replace("\n", "\r\n"), "S4")[0], "owner")

    def test_kind_cli(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "PROGRESS.md"
            p.write_text(OWNER_FAULTS, encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = cn.main(["kind", "--progress", str(p), "--step", "S4"])
            self.assertEqual((code, out.getvalue()), (0, "owner install bubblewrap: `sudo apt install bubblewrap`\n"))
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = cn.main(["kind", "--progress", str(p), "--step", "S7"])
            self.assertEqual((code, out.getvalue()), (0, "transient\n"))
            self.assertIn("unknown value", err.getvalue())


class Cli(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cn.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_scope_cli(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "PROGRESS.md"
            p.write_text(PROGRESS, encoding="utf-8")
            self.assertEqual(self.run_cli("scope", "--progress", str(p), "--step", "S4"), (0, "machine\n", ""))
            code, out, err = self.run_cli("scope", "--progress", str(p), "--step", "S7")
            self.assertEqual((code, out), (0, "step\n"))
            self.assertIn('fault scope: unknown value "weather" for S7; using step', err)
            self.assertEqual(self.run_cli("scope", "--progress", str(Path(d) / "none.md"), "--step", "S4")[:2],
                             (0, "step\n"))

    def test_classify_cli(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "out.txt"
            p.write_text("x\nError: getaddrinfo EAI_AGAIN api.anthropic.com\n", encoding="utf-8")
            self.assertEqual(self.run_cli("classify", "--text-file", str(p))[:2], (0, "connection\n"))
            p.write_text("STEP_DONE S1\n", encoding="utf-8")
            self.assertEqual(self.run_cli("classify", "--text-file", str(p))[:2], (0, "\n"))

    def test_check_cli_uses_injected_net(self):
        net = FakeNet(dns_fail={"api.anthropic.com": "timed out"})
        orig = (cn.default_resolver, cn.default_connector)
        cn.default_resolver, cn.default_connector = net.resolve, net.connect
        try:
            with tempfile.TemporaryDirectory() as d:
                code, out, _ = self.run_cli("check", "--json", "--repo", d, "--no-remote")
                self.assertEqual(code, 0)
                r = json.loads(out)
                self.assertEqual((r["ok"], r["kind"]), (False, "connection"))
                self.assertEqual(r["checks"][0]["host"], "api.anthropic.com")
                code, out, _ = self.run_cli("check", "--repo", d, "--no-remote")
                self.assertEqual((code, out), (0, "down api.anthropic.com dns: timed out\n"))
                net.dns_fail.clear()
                code, out, _ = self.run_cli("check", "--repo", d, "--no-remote")
                self.assertEqual((code, out), (0, "ok\n"))
        finally:
            cn.default_resolver, cn.default_connector = orig

    def test_usage_errors(self):
        self.assertEqual(self.run_cli()[0], 2)
        self.assertEqual(self.run_cli("scope", "--step", "S1")[0], 2)
        self.assertEqual(self.run_cli("bogus")[0], 2)


if __name__ == "__main__":
    unittest.main()
