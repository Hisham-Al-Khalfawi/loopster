"""The scoped token store (FEATURES § 13.2, § 13.3, § 13.11): create with a random secret stored only as a SHA-256
hash, constant-time verify, list, revoke, revoke all, expiry, last-used at most once a minute, owner-only
tokens.json under a lock with atomic replace, corrupt or tampered files refused without a crash, concurrent
writers, admin-only permissions refused at create."""
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "engine"))
sys.path.insert(0, str(KIT))
import tokens  # noqa: E402

NOW = 1_800_000_000
DAY = 86400


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.store = tokens.Store(self.home / "tokens.json")

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, label="ops", perms=("runner.pause",), **kw):
        kw.setdefault("now", NOW)
        return self.store.create(label, list(perms), created_by="cli:test", **kw)


class Create(Base):
    def test_create_and_verify(self):
        entry, secret = self.make(perms=["hub.full"])
        self.assertRegex(entry["id"], r"^t[0-9a-f]{8}\Z")
        self.assertRegex(secret, r"^lt1\.t[0-9a-f]{8}\.[A-Za-z0-9_-]{43}\Z")
        self.assertTrue(secret.startswith("lt1.%s." % entry["id"]))
        self.assertEqual(entry["perms"], ["hub.actions", "hub.full", "hub.view"])
        self.assertEqual(entry["expires"], NOW + 30 * DAY)
        self.assertEqual(entry["platforms"], "*")
        self.assertEqual(entry["hosts"], "*")
        self.assertNotIn("hash", entry)
        st, e = self.store.verify(secret, now=NOW + 5)
        self.assertEqual(st, "ok")
        self.assertEqual(e["id"], entry["id"])
        self.assertNotIn("hash", e)

    def test_only_hash_on_disk_owner_only(self):
        entry, secret = self.make()
        raw = (self.home / "tokens.json").read_text()
        self.assertNotIn(secret, raw)
        self.assertNotIn(secret.split(".")[2], raw)
        data = json.loads(raw)
        self.assertEqual(data["tokens"], 1)
        self.assertEqual(data["items"][0]["hash"], "sha256:" + hashlib.sha256(secret.encode()).hexdigest())
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE((self.home / "tokens.json").stat().st_mode), 0o600)
        self.assertEqual([p.name for p in self.home.iterdir() if p.name.startswith("tokens.json.")], [])

    def test_windows_acl_before_data_and_refused_without_it(self):
        """Windows (S053): the temp file gets its owner-only ACL while still empty, before the hashes are written
        (the rename keeps it); when icacls fails the write is refused and tokens.json stays as it was."""
        from unittest import mock
        calls = []

        def acl(path, folder=False):
            calls.append((Path(path).name, Path(path).stat().st_size))
            return True
        self.make()   # the lock is POSIX here; only the write path runs as on Windows
        path = self.home / "tokens.json"
        with mock.patch.object(tokens.os_compat, "IS_WINDOWS", True), \
                mock.patch.object(tokens.os_compat, "owner_only", side_effect=acl):
            tokens._atomic_write(path, b'{"x": 1}\n')
        self.assertTrue(calls, "no ACL set on Windows")
        self.assertTrue(calls[0][0].startswith("tokens.json.") and calls[0][1] == 0, calls)
        before = path.read_bytes()
        with mock.patch.object(tokens.os_compat, "IS_WINDOWS", True), \
                mock.patch.object(tokens.os_compat, "owner_only", return_value=False):
            with self.assertRaises(OSError):
                tokens._atomic_write(path, b'{"y": 2}\n')
        self.assertEqual((self.home / "tokens.json").read_bytes(), before)
        self.assertEqual([p.name for p in self.home.iterdir() if p.name.startswith("tokens.json.")], [])

    def test_bad_tokens(self):
        entry, secret = self.make()
        for bad in ("", "x", secret + "A", secret[:-1] + ("A" if secret[-1] != "A" else "B"),
                    "lt1.t00000000." + "A" * 43, "lt1.%s.%s" % (entry["id"], "A" * 43), None, 5,
                    secret.replace("lt1.", "lt2.")):
            self.assertEqual(self.store.verify(bad, now=NOW)[0], "bad", repr(bad)[:20])

    def test_refusals(self):
        for perms in (["admin.tokens"], ["admin.rotate", "runner.pause"], ["no.such"], []):
            with self.assertRaises(tokens.RefusedError):
                self.make(perms=perms)
        with self.assertRaises(tokens.RefusedError):
            self.make(perms=["policy.channel"], platforms=["alpha-123456"])
        for label in ("", "-x", "a" * 33, "with space", "ü", "lt1.ops", "salt1.x"):  # lt1.: tokens.log refuses it
            with self.assertRaises(tokens.RefusedError):
                self.make(label=label)
        for days in (0, 366, -1, "7"):
            with self.assertRaises(tokens.RefusedError):
                self.make(expires_days=days)
        self.make(label="ops")
        with self.assertRaises(tokens.RefusedError):
            self.make(label="ops")
        self.assertFalse((self.home / "tokens.json").read_text().count("admin."))

    def test_scope_and_never(self):
        entry, secret = self.make(platforms=["alpha-123456", "beta-abcdef"], hosts=["build1"], expires_days=None)
        self.assertEqual(entry["platforms"], ["alpha-123456", "beta-abcdef"])
        self.assertEqual(entry["hosts"], ["build1"])
        self.assertIsNone(entry["expires"])
        self.assertEqual(self.store.verify(secret, now=NOW + 3650 * DAY)[0], "ok")

    def test_max_active(self):
        for i in range(tokens.MAX_ACTIVE):
            self.make(label="t%d" % i)
        with self.assertRaises(tokens.RefusedError):
            self.make(label="extra")


class Lifecycle(Base):
    def test_expire(self):
        entry, secret = self.make(expires_days=1)
        self.assertEqual(self.store.verify(secret, now=NOW + DAY - 1)[0], "ok")
        self.assertEqual(self.store.verify(secret, now=NOW + DAY)[0], "expired")
        self.assertEqual(self.store.list(now=NOW + DAY)[0]["state"], "expired")
        self.make(label="ops", now=NOW + DAY)  # an expired label is free again

    def test_revoke(self):
        a, sa = self.make(label="a")
        b, sb = self.make(label="b")
        self.store.revoke(a["id"], by="cli:test", now=NOW + 10)
        self.assertEqual(self.store.verify(sa, now=NOW + 11)[0], "revoked")
        self.assertEqual(self.store.verify(sb, now=NOW + 11)[0], "ok")
        states = {e["label"]: e["state"] for e in self.store.list(now=NOW + 11)}
        self.assertEqual(states, {"a": "revoked", "b": "active"})
        with self.assertRaises(tokens.RefusedError):
            self.store.revoke("t00000000", by="cli:test")
        self.assertEqual(self.store.revoke_all(by="cli:test", now=NOW + 20), 1)
        self.assertEqual(self.store.verify(sb, now=NOW + 21)[0], "revoked")
        for e in self.store.list(now=NOW + 21):
            self.assertNotIn("hash", e)

    def test_old_entries_dropped_after_30_days(self):
        a, _ = self.make(label="a")
        self.store.revoke(a["id"], by="cli:test", now=NOW)
        self.make(label="b", now=NOW + 29 * DAY)
        self.assertEqual(len(self.store.list(now=NOW + 29 * DAY)), 2)
        self.make(label="c", now=NOW + 31 * DAY)
        self.assertEqual(sorted(e["label"] for e in self.store.list(now=NOW + 31 * DAY)), ["b", "c"])

    def test_last_used_at_most_once_a_minute(self):
        entry, secret = self.make()
        path = self.home / "tokens.json"
        self.assertTrue(self.store.touch(entry["id"], now=NOW + 100))
        m1 = path.stat().st_mtime_ns
        self.assertFalse(self.store.touch(entry["id"], now=NOW + 130))
        self.assertEqual(path.stat().st_mtime_ns, m1)
        self.assertEqual(self.store.get(entry["id"])["last_used"], NOW + 100)
        self.assertTrue(self.store.touch(entry["id"], now=NOW + 160))
        self.assertEqual(self.store.get(entry["id"])["last_used"], NOW + 160)
        self.assertFalse(self.store.touch("t00000000", now=NOW + 300))

    def test_cached_reader_sees_changes(self):
        a, sa = self.make(label="a")
        other = tokens.Store(self.home / "tokens.json")
        self.assertEqual(other.verify(sa, now=NOW)[0], "ok")
        self.store.revoke(a["id"], by="cli:test", now=NOW + 1)
        self.assertEqual(other.verify(sa, now=NOW + 2)[0], "revoked")

    def test_no_stale_answer_while_another_thread_rereads(self):
        # S055: a request thread must never pair the new file's stat key with the old items (revoked = ok)
        import threading
        a, sa = self.make(label="a")
        server = tokens.Store(self.home / "tokens.json")
        self.assertEqual(server.verify(sa, now=NOW)[0], "ok")  # cache primed
        self.store.revoke(a["id"], by="cli:test", now=NOW + 1)
        started, go, real, got = threading.Event(), threading.Event(), server._read_file, []

        def slow():
            started.set()
            go.wait(5)
            return real()

        server._read_file = slow
        t1 = threading.Thread(target=lambda: got.append(server.verify(sa, now=NOW + 2)[0]))
        t1.start()
        self.assertTrue(started.wait(5))
        server._read_file = real
        t2 = threading.Thread(target=lambda: got.append(server.verify(sa, now=NOW + 2)[0]))
        t2.start()
        t2.join(0.3)
        go.set()
        t1.join(5)
        t2.join(5)
        self.assertEqual(got, ["revoked", "revoked"])


class Corrupt(Base):
    def write(self, text):
        (self.home / "tokens.json").write_text(text)

    def good_data(self):
        entry, secret = self.make()
        return json.loads((self.home / "tokens.json").read_text()), secret

    def test_missing_file_is_empty(self):
        self.assertEqual(self.store.list(now=NOW), [])
        self.assertEqual(self.store.verify("lt1.t00000000." + "A" * 43, now=NOW)[0], "bad")

    def test_tampered_files_refused_never_crash(self):
        data, secret = self.good_data()
        item = data["items"][0]
        cases = ["not json", "[]", "null", json.dumps({"tokens": 2, "items": []}),
                 json.dumps({"tokens": 1, "items": {}}),
                 json.dumps({"tokens": 1, "items": [dict(item, hash="sha256:abc")]}),
                 json.dumps({"tokens": 1, "items": [dict(item, hash="md5:" + "0" * 64)]}),
                 json.dumps({"tokens": 1, "items": [dict(item, perms="runner.pause")]}),
                 json.dumps({"tokens": 1, "items": [dict(item, expires="soon")]}),
                 json.dumps({"tokens": 1, "items": [dict(item, id="../x")]}),
                 json.dumps({"tokens": 1, "items": [dict(item, platforms=5)]}),
                 json.dumps({"tokens": 1, "items": [dict(item, revoked=True)]}),
                 json.dumps({"tokens": 1, "items": [item, dict(item, label="other")]}),
                 json.dumps({"tokens": 1, "items": [{k: v for k, v in item.items() if k != "hash"}]}),
                 "\x00\xff garbage"]
        for text in cases:
            self.write(text)
            before = (self.home / "tokens.json").read_bytes()
            st, e = self.store.verify(secret, now=NOW)
            self.assertEqual(st, "unreadable", text[:60])
            self.assertIsNone(e)
            with self.assertRaises(tokens.CorruptError):
                self.store.list(now=NOW)
            with self.assertRaises(tokens.CorruptError):
                self.make(label="new")
            with self.assertRaises(tokens.CorruptError):
                self.store.revoke(item["id"], by="cli:test")
            self.assertFalse(self.store.touch(item["id"], now=NOW + 999))
            self.assertEqual((self.home / "tokens.json").read_bytes(), before)  # never written over

    def test_revoke_all_repairs(self):
        data, secret = self.good_data()
        self.write("not json")
        self.assertEqual(self.store.revoke_all(by="cli:test", now=NOW + 5), 0)
        aside = [p.name for p in self.home.iterdir() if p.name.startswith("tokens.json.corrupt-")]
        self.assertEqual(len(aside), 1)
        self.assertEqual(self.store.list(now=NOW + 5), [])
        self.assertEqual(self.store.verify(secret, now=NOW + 5)[0], "bad")
        self.make(label="fresh", now=NOW + 6)

    def test_unknown_permission_ids_grant_nothing(self):
        data, secret = self.good_data()
        data["items"][0]["perms"] = ["future.thing", "runner.pause"]
        self.write(json.dumps(data))
        st, e = self.store.verify(secret, now=NOW)
        self.assertEqual(st, "ok")
        self.assertEqual(e["perms"], ["runner.pause"])


WRITER = r"""
import sys
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[2])
import tokens
s = tokens.Store(sys.argv[3])
for i in range(int(sys.argv[5])):
    s.create("%s-%d" % (sys.argv[4], i), ["runner.pause"], created_by="cli:test")
"""


class Concurrent(Base):
    def test_concurrent_writers_lose_nothing(self):
        script = self.home / "w.py"
        script.write_text(WRITER)
        procs = [subprocess.Popen([sys.executable, "-B", str(script), str(KIT / "engine"), str(KIT),
                                   str(self.home / "tokens.json"), "w%d" % n, "8"]) for n in range(4)]
        for p in procs:
            self.assertEqual(p.wait(timeout=60), 0)
        labels = sorted(e["label"] for e in self.store.list())
        self.assertEqual(labels, sorted("w%d-%d" % (n, i) for n in range(4) for i in range(8)))
        self.assertEqual(len({e["id"] for e in self.store.list()}), 32)
        self.assertEqual([p.name for p in self.home.iterdir() if p.name.startswith("tokens.json.")], [])


class Log(Base):
    def test_event_log_has_no_secret(self):
        entry, secret = self.make()
        tokens.log_event(self.home / "tokens.log", "create %s %s 1 perms all by cli:test" % (entry["id"], "ops"))
        text = (self.home / "tokens.log").read_text()
        self.assertIn("create %s ops" % entry["id"], text)
        self.assertNotIn(secret.split(".")[2][:8], text)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE((self.home / "tokens.log").stat().st_mode), 0o600)
        with self.assertRaises(ValueError):
            tokens.log_event(self.home / "tokens.log", "leak " + secret)


if __name__ == "__main__":
    unittest.main()
