// Tests for kit/web/aliases.js (RENAME.md §§ 5, 8; S019): browser storage keys saved before Loopster
// (`loopweb.*`, `loop.warnings.seen`, `loopWebAlerts`, `loopWebToken`, …) move once to `loopster.*` on first load.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const A = require("../aliases.js");

// A Storage stand-in with the Web Storage interface (length, key(i), getItem, setItem, removeItem).
function store(init) {
  const m = new Map(Object.entries(init || {}));
  return {
    get length() { return m.size; },
    key(i) { return [...m.keys()][i] ?? null; },
    getItem(k) { return m.has(k) ? m.get(k) : null; },
    setItem(k, v) { m.set(k, String(v)); },
    removeItem(k) { m.delete(k); },
    dump() { return Object.fromEntries(m); },
  };
}

test("newName maps prefixes and whole keys; other keys stay", () => {
  assert.equal(A.newName("loopweb.view"), "loopster.view");
  assert.equal(A.newName("loopweb.filter.tree"), "loopster.filter.tree");
  assert.equal(A.newName("loopweb.depmap.kit-1a2b"), "loopster.depmap.kit-1a2b");
  assert.equal(A.newName("loop.warnings.seen"), "loopster.warnings.seen");
  assert.equal(A.newName("loopWebAlerts"), "loopster.alerts");
  assert.equal(A.newName("loopWebAlertFired"), "loopster.alertfired");
  assert.equal(A.newName("loopWebToken"), "loopster.token");
  assert.equal(A.newName("loopster.view"), null);
  assert.equal(A.newName("other.key"), null);
  assert.equal(A.newName("loopwebview"), null);
});

test("migrate copies each old key to its new name, then removes the old key", () => {
  const s = store({ "loopweb.view": '{"v":1}', "loopweb.tz": "Asia/Riyadh", "loop.warnings.seen": "{}",
    "loopWebAlerts": '{"v":2}', "other": "x" });
  assert.equal(A.migrate(s), 4);
  assert.deepEqual(s.dump(), { "other": "x", "loopster.view": '{"v":1}', "loopster.tz": "Asia/Riyadh",
    "loopster.warnings.seen": "{}", "loopster.alerts": '{"v":2}' });
});

test("a new key already set wins; the old key is still removed", () => {
  const s = store({ "loopweb.view": "old", "loopster.view": "new" });
  assert.equal(A.migrate(s), 1);
  assert.deepEqual(s.dump(), { "loopster.view": "new" });
});

test("a second run finds nothing to move (once)", () => {
  const s = store({ "loopweb.panel": "p" });
  A.migrate(s);
  const after = s.dump();
  assert.equal(A.migrate(s), 0);
  assert.deepEqual(s.dump(), after);
});

test("the token moves in sessionStorage; a missing or throwing storage is ignored", () => {
  const ss = store({ "loopWebToken": "tok" });
  const blocked = { get localStorage() { throw new Error("SecurityError"); }, sessionStorage: ss };
  assert.equal(A.migrateAll(blocked), 1);
  assert.deepEqual(ss.dump(), { "loopster.token": "tok" });
  assert.equal(A.migrateAll({}), 0);
  const broken = { length: 1, key() { throw new Error("x"); } };
  assert.equal(A.migrate(broken), 0);
});

test("the table holds every old storage name of RENAME.md § 8", () => {
  assert.deepEqual(A.STORAGE, {
    "loopweb.": "loopster.",
    "loop.warnings.seen": "loopster.warnings.seen",
    "loopWebAlerts": "loopster.alerts",
    "loopWebAlertFired": "loopster.alertfired",
    "loopWebToken": "loopster.token",
  });
});
