#!/usr/bin/env python3
"""The scoped token store (FEATURES § 13.2, § 13.3, § 13.11).

`<kit home>/tokens.json`, owner-only, parsed never sourced:

    {"tokens": 1, "items": [{"id": "t1a2b3c4d", "label": "ops", "hash": "sha256:<64 hex>", "perms": [...],
      "platforms": "*" | [ids], "hosts": "*" | [names], "created": <epoch>, "expires": <epoch> | null,
      "last_used": <epoch> | null, "revoked": <epoch> | null, "created_by": "cli:<user>"}, ...]}

A token is `lt1.<id>.<43 characters of base64url>` (`secrets.token_urlsafe(32)`); only the SHA-256 of the whole
token is stored. Writers hold `<kit home>/tokens.lock` and replace the file atomically. A corrupt or tampered
file refuses every scoped token (verify -> "unreadable") and is never written over, except by revoke_all, which
moves it aside and starts an empty store. Readers keep the parsed store and re-read it when the file's
(mtime_ns, size, inode) changes, so a revoke takes effect at the next request.

API: Store(path).create(label, perms, platforms, hosts, expires_days, created_by) -> (entry, secret);
verify(secret) -> (status, entry) with status ok | bad | revoked | expired | unreadable; list(); get(id);
revoke(id, by); revoke_all(by); touch(id). Entries returned never hold the hash. log_event(path, text).
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))  # kit folder: os_compat
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import os_compat  # noqa: E402
import permissions  # noqa: E402

VERSION = 1
ID_RE = re.compile(r"^t[0-9a-f]{8}\Z")
LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}\Z")
SECRET_RE = re.compile(r"^lt1\.(t[0-9a-f]{8})\.[A-Za-z0-9_-]{43}\Z")
HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}\Z")
SCOPE_ITEM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}\Z")
BY_RE = re.compile(r"^[A-Za-z0-9_.:@ -]{1,80}\Z")
KEYS = ("id", "label", "hash", "perms", "platforms", "hosts", "created", "expires", "last_used", "revoked",
        "created_by")
DAY = 86400
DEFAULT_DAYS = 30
MAX_DAYS = 365
MAX_ACTIVE = 100
KEEP_ENDED = 30 * DAY        # revoked and expired entries are kept this long, then dropped at the next write
TOUCH_EVERY = 60             # last_used is written at most once a minute per token
LOCK_WAIT = 10
LOG_MAX = 1 << 20
_DUMMY = "sha256:" + hashlib.sha256(b"loopster-no-such-token").hexdigest()


class TokenError(Exception):
    pass


class RefusedError(TokenError):
    """A request the store refuses (CLI exit 3, web 400)."""


class CorruptError(TokenError):
    """tokens.json is unreadable or tampered with."""


def kit_home():
    import config  # noqa: E402
    return Path(config.kit_home())


def default_path():
    return kit_home() / "tokens.json"


def _hash(secret):
    return "sha256:" + hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _scope_ok(v):
    return v == "*" or (isinstance(v, list) and len(v) <= 200 and all(
        isinstance(x, str) and SCOPE_ITEM_RE.match(x) for x in v))


def _check_item(it):
    if not isinstance(it, dict) or set(it) != set(KEYS):
        return False
    return bool(isinstance(it["id"], str) and ID_RE.match(it["id"])
                and isinstance(it["label"], str) and LABEL_RE.match(it["label"])
                and isinstance(it["hash"], str) and HASH_RE.match(it["hash"])
                and isinstance(it["perms"], list) and all(isinstance(p, str) and len(p) <= 64 for p in it["perms"])
                and _scope_ok(it["platforms"]) and _scope_ok(it["hosts"])
                and _num(it["created"])
                and all(it[k] is None or _num(it[k]) for k in ("expires", "last_used", "revoked"))
                and isinstance(it["created_by"], str) and len(it["created_by"]) <= 80)


def parse(raw):
    """The items of a tokens.json text (bytes), or CorruptError."""
    try:
        data = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    except (ValueError, UnicodeDecodeError):
        raise CorruptError("tokens.json is not JSON")
    if not isinstance(data, dict) or data.get("tokens") != VERSION or not isinstance(data.get("items"), list):
        raise CorruptError("tokens.json: unknown version or shape")
    seen = set()
    for it in data["items"]:
        if not _check_item(it):
            raise CorruptError("tokens.json: an entry has a wrong field")
        if it["id"] in seen:
            raise CorruptError("tokens.json: duplicate id %s" % it["id"])
        seen.add(it["id"])
    return data["items"]


def state(it, now):
    if it["revoked"] is not None:
        return "revoked"
    if it["expires"] is not None and now >= it["expires"]:
        return "expired"
    return "active"


def _prune(items, now):
    """Drop revoked and expired entries that ended KEEP_ENDED ago or more."""
    return [it for it in items if state(it, now) == "active"
            or now - (it["revoked"] if it["revoked"] is not None else it["expires"]) < KEEP_ENDED]


def public(it, now=None):
    """An entry without its hash; perms limited to ids the catalogue knows (an unknown id grants nothing)."""
    known = permissions.by_id()
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in it.items() if k != "hash"}
    out["perms"] = [p for p in it["perms"] if p in known and not known[p]["admin_only"]]
    if now is not None:
        out["state"] = state(it, now)
    return out


def log_event(path, text):
    """Append one line to tokens.log (owner-only, trimmed to its last LOG_MAX bytes). Refuses token-like text."""
    if "lt1." in text or "sha256:" in text or "\n" in text:
        raise ValueError("a token event line must not hold a secret, a hash or a line break")
    path = Path(path)
    if not path.parent.exists():
        os_compat.private_dir(path.parent)
    line = "%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), text)
    try:
        if path.exists() and path.stat().st_size > LOG_MAX:
            tail = path.read_bytes()[-LOG_MAX // 2:]
            tail = tail[tail.find(b"\n") + 1:]
            _atomic_write(path, tail)
    except OSError:
        pass
    fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)
    os_compat.owner_only(path)


def _atomic_write(path, data):
    """Write DATA to PATH through a temp file and a rename. Windows: the temp file gets its owner-only ACL while
    still empty (icacls; the rename keeps it, WINDOWS § 5.2), and the write is refused when icacls fails."""
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        if os_compat.IS_WINDOWS:  # icacls on the closed, still empty file, then reopen (as web_server.write_token)
            os.close(fd)
            fd = None
            if not os_compat.owner_only(tmp):
                raise OSError("icacls could not restrict %s to the current user" % tmp)
            fd = os.open(tmp, os.O_WRONLY | os.O_TRUNC | getattr(os, "O_BINARY", 0))
        with os.fdopen(fd, "wb") as f:
            fd = None
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os_compat.replace(tmp, str(path))
    except BaseException:
        if fd is not None:
            os.close(fd)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    if os_compat.IS_WINDOWS:
        os_compat.owner_only(path)


class Store:
    def __init__(self, path=None):
        self.path = Path(path) if path else default_path()
        self.lock_path = self.path.with_name(self.path.stem + ".lock")
        self._key = None
        self._items = None
        self._error = None
        self._mx = threading.Lock()  # one server Store serves many request threads: key and items change together

    # ---- reading -------------------------------------------------------------------------------------------
    def _stat_key(self):
        try:
            st = os.stat(str(self.path))
        except FileNotFoundError:
            return None
        return (st.st_mtime_ns, st.st_size, st.st_ino)

    def _read_file(self):
        """The items on disk ([] when the file is missing), or CorruptError."""
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return []
        except OSError:
            raise CorruptError("tokens.json cannot be read")
        return parse(raw)

    def _cached(self):
        """The parsed store, re-read when the file changes; CorruptError while it is unreadable."""
        with self._mx:
            key = self._stat_key()
            if key != self._key or (self._items is None and self._error is None):
                self._key = key
                try:
                    self._items, self._error = self._read_file(), None
                except CorruptError as e:
                    self._items, self._error = None, e
            if self._error is not None:
                raise self._error
            return self._items

    def unreadable(self):
        """The reason tokens.json is refused, or None."""
        try:
            self._cached()
            return None
        except CorruptError as e:
            return str(e)

    def list(self, now=None):
        now = time.time() if now is None else now
        return [public(it, now) for it in self._cached()]

    def get(self, tid, now=None):
        now = time.time() if now is None else now
        for it in self._cached():
            if it["id"] == tid:
                return public(it, now)
        return None

    def verify(self, secret, now=None):
        """(status, entry): ok, bad (not a token, unknown id, wrong secret), revoked, expired, unreadable."""
        now = time.time() if now is None else now
        try:
            items = self._cached()
        except CorruptError:
            return "unreadable", None
        m = SECRET_RE.match(secret) if isinstance(secret, str) else None
        found = None
        if m:
            for it in items:
                if it["id"] == m.group(1):
                    found = it
        stored = found["hash"] if found else _DUMMY
        given = _hash(secret) if isinstance(secret, str) else _hash("")
        match = hmac.compare_digest(stored.encode(), given.encode())  # always one compare, known id or not
        if not (found and match and m):
            return "bad", None
        st = state(found, now)
        if st != "active":
            return st, public(found, now)
        return "ok", public(found, now)

    # ---- writing -------------------------------------------------------------------------------------------
    def _write(self, items):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps({"tokens": VERSION, "items": items}, indent=1, sort_keys=True) + "\n"
        _atomic_write(self.path, data.encode("utf-8"))
        with self._mx:
            self._key, self._items, self._error = None, None, None

    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        return os_compat.lock(self.lock_path, wait=LOCK_WAIT)  # created 0600

    def _mutate(self, fn, now):
        """Run fn(items) under the lock on the items read from disk; write them when fn returns truthy."""
        with self._locked() as lk:
            if not lk.ok:
                raise RefusedError("tokens.json is busy (lock held), try again")
            items = self._read_file()
            result = fn(items)
            if result is not False:
                self._write(_prune(items, now))
            return result

    def create(self, label, perms, platforms="*", hosts="*", expires_days=DEFAULT_DAYS, created_by="cli",
               now=None):
        """A new scoped token: (entry without hash, secret). The secret is returned once and never stored."""
        now = int(time.time() if now is None else now)
        if not isinstance(label, str) or not LABEL_RE.match(label) or "lt1." in label:
            raise RefusedError("label: 1-32 of A-Z a-z 0-9 . _ -, starting with a letter or digit, not holding the token prefix")
        for name, v in (("platforms", platforms), ("hosts", hosts)):
            if not _scope_ok(v) or v == []:
                raise RefusedError("%s: \"*\" or a list of ids" % name)
        if expires_days is not None and (isinstance(expires_days, bool) or not isinstance(expires_days, int)
                                         or not 1 <= expires_days <= MAX_DAYS):
            raise RefusedError("expires: 1-%d days or never" % MAX_DAYS)
        if not isinstance(created_by, str) or not BY_RE.match(created_by):
            raise RefusedError("created_by: bad actor")
        try:
            perms = permissions.normalize(perms, platforms)
        except permissions.GrantError as e:
            raise RefusedError(str(e))
        out = {}

        def add(items):
            active = [it for it in items if state(it, now) == "active"]
            if any(it["label"] == label for it in active):
                raise RefusedError("label %s is already used by an active token" % label)
            if len(active) >= MAX_ACTIVE:
                raise RefusedError("at most %d active tokens" % MAX_ACTIVE)
            used = {it["id"] for it in items}
            tid = "t" + secrets.token_hex(4)
            while tid in used:
                tid = "t" + secrets.token_hex(4)
            secret = "lt1.%s.%s" % (tid, secrets.token_urlsafe(32))
            it = {"id": tid, "label": label, "hash": _hash(secret), "perms": perms,
                  "platforms": sorted(platforms) if platforms != "*" else "*",
                  "hosts": sorted(hosts) if hosts != "*" else "*", "created": now,
                  "expires": None if expires_days is None else now + expires_days * DAY,
                  "last_used": None, "revoked": None, "created_by": created_by}
            items.append(it)
            out["entry"], out["secret"] = public(it, now), secret
            return True

        self._mutate(add, now)
        return out["entry"], out["secret"]

    def revoke(self, tid, by="cli", now=None):
        """Revoke one token (BY is the caller's actor, for its own log line). RefusedError for an unknown id."""
        now = int(time.time() if now is None else now)

        def rev(items):
            for it in items:
                if it["id"] == tid:
                    if it["revoked"] is None:
                        it["revoked"] = now
                    return True
            raise RefusedError("no token %s" % str(tid)[:20])

        return self._mutate(rev, now)

    def revoke_all(self, by="cli", now=None):
        """Revoke every active token; the number revoked. A corrupt store is moved aside and replaced by an
        empty one (so every scoped token ends)."""
        now = int(time.time() if now is None else now)
        with self._locked() as lk:
            if not lk.ok:
                raise RefusedError("tokens.json is busy (lock held), try again")
            try:
                items = self._read_file()
            except CorruptError:
                aside = self.path.with_name("%s.corrupt-%d" % (self.path.name, now))
                os_compat.replace(str(self.path), str(aside))
                self._write([])
                return 0
            n = 0
            for it in items:
                if state(it, now) == "active":
                    it["revoked"] = now
                    n += 1
            self._write(_prune(items, now))
            return n

    def touch(self, tid, now=None):
        """Record last_used (merged under the lock) when the stored value is a minute old or more. True when
        written. Never raises: a busy lock, a corrupt store or an unknown id are skipped."""
        now = int(time.time() if now is None else now)
        try:
            for it in self._cached():
                if it["id"] == tid:
                    if it["last_used"] is not None and now - it["last_used"] < TOUCH_EVERY:
                        return False
                    break
            else:
                return False
        except CorruptError:
            return False

        def mark(items):
            for it in items:
                if it["id"] == tid and (it["last_used"] is None or now - it["last_used"] >= TOUCH_EVERY):
                    it["last_used"] = now
                    return True
            return False

        try:
            return bool(self._mutate(mark, now))
        except (TokenError, OSError):
            return False


# ---- command line: `loopster token …` (FEATURES § 13.8) -----------------------------------------------------
# Admin on the command line = the OS user who owns <kit home> (§ 13.1); it reads and writes tokens.json directly
# and needs no running `loopster web`. Exit codes as § 0.2: 0 ok, 1 cancelled, 2 usage, 3 refused.
EXPIRES_RE = re.compile(r"^(\d{1,4})d\Z")


class _Usage(Exception):
    pass


def _cli_user():
    import getpass
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001  (no user name in the environment)
        user = ""
    return re.sub(r"[^A-Za-z0-9_.@-]", "_", user)[:40] or "user"


def _admin_check(home):
    """None when this process may act as the admin, else the reason (POSIX: euid must own <kit home>)."""
    if os.name == "nt" or not home.exists():
        return None  # Windows: the owner-only ACL on tokens.json refuses other users' writes
    owner = home.stat().st_uid
    if os.geteuid() != owner:
        return "token commands are admin only: run them as the owner of %s (uid %d)" % (home, owner)
    return None


def _web_state():
    import config  # noqa: E402
    return Path(os.environ.get("LOOPSTER_WEB_STATE") or (Path(config.kit_home()) / "web" / "state"))


def _web_port():
    import config  # noqa: E402
    try:
        return int(config.get("LOOPSTER_WEB_PORT", warn=False) or 8765)
    except ValueError:
        return 8765


def _platform_ids(given):
    """Platform ids for --platform values (an id or a platform folder); RefusedError for an unknown one."""
    web = HERE.parent / "web"
    if str(web) not in sys.path:
        sys.path.insert(0, str(web))
    import server as web_server  # noqa: E402  (discovery: tmux, crontab or scheduled tasks, LOOPSTER_WEB_ROOTS)
    known = {web_server.platform_id(root): root for root in web_server.Registry().discover()}
    out = []
    for v in given:
        pid = v
        if pid not in known and os.path.isdir(v):
            pid = web_server.platform_id(os.path.realpath(v))
        if pid not in known:
            raise RefusedError("unknown platform %s (loopster web shows the ids; known: %s)"
                               % (v[:80], ", ".join(sorted(known)) or "none"))
        out.append(pid)
    return sorted(set(out))


def _host_names(given):
    import hub  # noqa: E402
    path = hub.default_hosts_file()
    try:
        names = {h["name"] for h in hub.read_hosts(path)}
    except hub.HostsError as e:
        raise RefusedError("--host needs hosts.conf: %s" % e)
    for v in given:
        if v not in names:
            raise RefusedError("unknown host %s (hosts.conf has: %s)" % (v[:80], ", ".join(sorted(names)) or "none"))
    return sorted(set(given))


def _when(t, never="never"):
    return never if t is None else time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def _scope_text(entry):
    return "platforms=%s hosts=%s" % tuple(v if v == "*" else ",".join(v) for v in (entry["platforms"],
                                                                                    entry["hosts"]))


def _table(rows, head):
    w = [max(len(str(r[i])) for r in [head] + rows) for i in range(len(head))]
    return "\n".join("  ".join(str(c).ljust(w[i]) for i, c in enumerate(r)).rstrip() for r in [head] + rows)


def _cmd_create(a, store, actor, log):
    if not a.perm and not a.preset:
        raise _Usage("token create needs --perm <id>… or --preset <name> (see: loopster token catalog)")
    expires = DEFAULT_DAYS
    if a.expires is not None:
        m = EXPIRES_RE.match(a.expires)
        if a.expires == "never":
            expires = None
        elif m:
            expires = int(m.group(1))
        else:
            raise _Usage("--expires: <n>d (1-%d days) or never" % MAX_DAYS)
    try:
        perms = (permissions.preset(a.preset) if a.preset else []) + list(a.perm or [])
    except permissions.GrantError as e:
        raise RefusedError(str(e))
    store._cached()  # a corrupt store refuses before anything else is checked
    platforms = _platform_ids(a.platform) if a.platform else "*"
    hosts = _host_names(a.host) if a.host else "*"
    entry, secret = store.create(a.label, perms, platforms=platforms, hosts=hosts, expires_days=expires,
                                 created_by=actor)
    log_event(log, "create %s %s %d perms %s by %s" % (entry["id"], entry["label"], len(entry["perms"]),
                                                      _scope_text(entry), actor))
    url = "http://127.0.0.1:%d/#token=%s" % (_web_port(), secret)
    if a.json:
        print(json.dumps({"ok": True, "token": entry, "secret": secret, "url": url}, indent=1))
        return 0
    print("token %s (%s): %d permissions, %s, expires %s" % (entry["id"], entry["label"], len(entry["perms"]),
                                                             _scope_text(entry), _when(entry["expires"])))
    print("secret (shown once, never again): %s" % secret)
    print("link: %s" % url)
    risky = [p for p in entry["perms"] if permissions.by_id()[p]["risk"] == permissions.RUNS]
    if risky:
        print("runs code: whoever holds it can make Loopster workers, sessions or hub hosts run new instructions "
              "(%s)" % ", ".join(risky))
    return 0


def _cmd_list(a, store):
    now = time.time()
    items = store.list(now)
    if a.json:
        print(json.dumps({"tokens": items}, indent=1))
        return 0
    if not items:
        print("no scoped tokens (create one: loopster token create --label <text> --preset viewer)")
        return 0
    rows = [(t["id"], t["label"], len(t["perms"]), _scope_text(t), _when(t["created"]), _when(t["expires"]),
             _when(t["last_used"], "-"), t["state"]) for t in items]
    print(_table(rows, ("ID", "LABEL", "PERMS", "SCOPE", "CREATED", "EXPIRES", "LAST USED", "STATE")))
    return 0


def _cmd_show(a, store):
    t = store.get(a.id, time.time())
    if t is None:
        raise RefusedError("no token %s" % a.id[:20])
    cat = permissions.by_id()
    perms = [{"id": p, "label": cat[p]["label"], "risk": cat[p]["risk"], "scope": cat[p]["scope"]}
             for p in t["perms"]]
    if a.json:
        print(json.dumps({"token": t, "permissions": perms}, indent=1))
        return 0
    for k, v in (("id", t["id"]), ("label", t["label"]), ("state", t["state"]), ("scope", _scope_text(t)),
                 ("created", "%s by %s" % (_when(t["created"]), t["created_by"])),
                 ("expires", _when(t["expires"])), ("last used", _when(t["last_used"], "-")),
                 ("revoked", _when(t["revoked"], "-")), ("permissions", len(perms))):
        print("%-12s %s" % (k + ":", v))
    print(_table([("  " + p["id"], p["risk"], p["label"]) for p in perms], ("  ID", "RISK", "ALLOWS")))
    return 0


def _cmd_revoke(a, store, actor, log):
    t = store.get(a.id, time.time())
    if t is None:
        raise RefusedError("no token %s" % a.id[:20])
    store.revoke(a.id, by=actor)
    if t["state"] == "revoked":
        print("token %s (%s) was already revoked" % (t["id"], t["label"]))
        return 0
    log_event(log, "revoke %s by %s" % (t["id"], actor))
    print("revoked %s (%s): it is refused from the next request" % (t["id"], t["label"]))
    return 0


def _cmd_revoke_all(a, store, actor, log):
    if not a.yes:
        try:
            n = sum(1 for t in store.list() if t["state"] == "active")
            what = "%d active scoped token%s" % (n, "" if n == 1 else "s")
        except CorruptError:
            what = "every scoped token (tokens.json is unreadable: it is moved aside)"
        sys.stdout.write("Revoke %s? The admin token stays. Type yes: " % what)
        sys.stdout.flush()
        if sys.stdin.readline().strip().lower() != "yes":
            print("cancelled: nothing revoked")
            return 1
    n = store.revoke_all(by=actor)
    log_event(log, "revoke-all %d by %s" % (n, actor))
    print("revoked %d scoped token%s; the admin token is unchanged" % (n, "" if n == 1 else "s"))
    return 0


def _cmd_catalog(a):
    cat = permissions.catalogue()
    if a.group:
        groups = []
        for e in cat:
            if e["group"] not in groups:
                groups.append(e["group"])
        want = a.group.strip().lower()
        cat = [e for e in cat if e["group"].lower() == want]
        if not cat:
            raise _Usage("unknown group %s (groups: %s)" % (a.group[:40], ", ".join(groups)))
    presets = {n: permissions.preset(n) for n in permissions.PRESETS}
    if a.json:
        print(json.dumps({"catalogue": cat, "presets": presets}, indent=1))
        return 0
    group = None
    w = max(len(e["id"]) for e in cat)
    for e in cat:
        if e["group"] != group:
            group = e["group"]
            print("%s%s" % ("" if e is cat[0] else "\n", group))
        risk = e["risk"] + (" (cannot be granted)" if e["admin_only"] else "")
        print("  %s  %-14s %-8s %s" % (e["id"].ljust(w), e["risk"], e["scope"], e["allows"])
              if not e["admin_only"] else "  %s  %s, %s: %s" % (e["id"].ljust(w), risk, e["scope"], e["allows"]))
    if not a.group:
        print("\nPresets (--preset <name>):")
        for n, ps in presets.items():
            print("  %-9s %d permissions: %s" % (n, len(permissions.normalize(ps)), ", ".join(ps)))
    print("\n\"runs code\": whoever holds it can make Loopster workers, sessions or hub hosts run new instructions.")
    return 0


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="loopster token",
                                 description="Scoped tokens for loopster web (admin only: the owner of the kit home).")
    sub = ap.add_subparsers(dest="cmd", metavar="create|list|show|revoke|revoke-all|catalog")
    c = sub.add_parser("create", help="a new scoped token; prints its secret once")
    c.add_argument("--label", required=True)
    c.add_argument("--perm", action="extend", nargs="+", metavar="ID", help="permission ids (token catalog)")
    c.add_argument("--preset", metavar="NAME", help="viewer, operator or editor")
    c.add_argument("--platform", action="extend", nargs="+", metavar="ID", help="platform ids or folders (default all)")
    c.add_argument("--host", action="extend", nargs="+", metavar="NAME", help="hosts.conf names (default all)")
    c.add_argument("--expires", metavar="<n>d|never", help="default %dd" % DEFAULT_DAYS)
    c.add_argument("--json", action="store_true")
    s = sub.add_parser("list", help="every token: id, label, permissions, scope, dates, state")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("show", help="one token with its permissions")
    s.add_argument("id")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("revoke", help="revoke one token")
    s.add_argument("id")
    s = sub.add_parser("revoke-all", help="revoke every scoped token (asks unless --yes)")
    s.add_argument("--yes", action="store_true")
    s = sub.add_parser("catalog", help="every permission: what it allows, its risk; the presets")
    s.add_argument("--group")
    s.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_usage(sys.stderr)
        return 2
    try:
        if a.cmd == "catalog":
            return _cmd_catalog(a)
        home = kit_home()
        why = _admin_check(home)
        if why:
            raise RefusedError(why)
        store, actor, log = Store(home / "tokens.json"), "cli:" + _cli_user(), _web_state() / "tokens.log"
        if a.cmd == "create":
            return _cmd_create(a, store, actor, log)
        if a.cmd == "list":
            return _cmd_list(a, store)
        if a.cmd == "show":
            return _cmd_show(a, store)
        if a.cmd == "revoke":
            return _cmd_revoke(a, store, actor, log)
        return _cmd_revoke_all(a, store, actor, log)
    except _Usage as e:
        print("loopster token: %s" % e, file=sys.stderr)
        return 2
    except CorruptError as e:
        print("loopster token: refused: %s; `loopster token revoke-all` moves it aside and starts an empty store "
              "(every scoped token ends)" % e, file=sys.stderr)
        return 3
    except RefusedError as e:
        print("loopster token: refused: %s" % e, file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
