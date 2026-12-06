// Pure-function tests for kit/web/brand.js (OWNER-UX § 6c, 4.3 S004): the name, the author credit and the
// About popover rows.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const B = require("../brand.js");

test("name and author credit", () => {
  assert.equal(B.NAME, "Loopster");
  assert.equal(B.AUTHOR, "Hisham Al-Khalfawi");
  assert.equal(B.LICENSE, "MIT");
});

test("about rows: version with or without v, author, licence", () => {
  const rows = B.aboutRows("4.3.0");
  assert.deepEqual(rows.slice(0, 3), [["Version", "v4.3.0"], ["Author", "Hisham Al-Khalfawi"], ["Licence", "MIT"]]);
  assert.equal(B.aboutRows("v4.3.0")[0][1], "v4.3.0");
  assert.equal(B.aboutRows(" ")[0][1], "unknown");
  assert.equal(B.aboutRows(undefined)[0][1], "unknown");
});

test("no source link while the repository is private", () => {
  assert.equal(B.REPO, "");
  assert.ok(!B.aboutRows("4.3.0").some((r) => r[0] === "Source"));
});

// ---- logo state (OWNER-UX § 6c "Logo state", 4.3 S005) ----
const NOW = 1_800_000_000;
const plat = (o) => Object.assign({ id: "p", name: "alpha", runner_active: false, steps_done: 3, steps_total: 3,
  stop_flag: false, hold: false, wait: null }, o);
const st = (v) => B.logoState(Object.assign({ conn: "live", now: NOW, plan: null, platforms: [] }, v));

test("logo: one idle platform with nothing pending → none", () => {
  const r = st({ platforms: [plat()] });
  assert.equal(r.state, "none");
  assert.match(r.reason, /^No glow: /);
  assert.equal(st({}).state, "none");
});

test("logo: a running runner → running (purple)", () => {
  const r = st({ platforms: [plat({ runner_active: true, steps_done: 1, step: "S002" }), plat({ id: "q", name: "beta" })] });
  assert.equal(r.state, "running");
  assert.match(r.reason, /^Purple: alpha running S002/);
});

test("logo: window and slot waits are purple while the runner is alive, a dead runner with nothing pending is none", () => {
  for (const kind of ["window", "slot"]) {
    assert.equal(st({ platforms: [plat({ runner_active: true, steps_done: 1, wait: { kind } })] }).state, "running");
  }
  assert.equal(st({ platforms: [plat({ stop_flag: true })] }).state, "none"); // stop flag, nothing pending
});

test("logo: usage window at 90% or more → warn (amber), resets in the past ignored", () => {
  const r = st({ platforms: [plat({ runner_active: true, steps_done: 1 })], plan: { five_hour: { used_percentage: 92 } } });
  assert.equal(r.state, "warn");
  assert.match(r.reason, /^Amber: 5-hour session at 92%/);
  assert.match(r.reason, /1 loop running/);
  assert.equal(st({ plan: { seven_day: { used_percentage: 90 } } }).state, "warn");
  assert.equal(st({ plan: { seven_day: { used_percentage: 89.9 } } }).state, "none");
  assert.equal(st({ plan: { five_hour: { used_percentage: 95, resets_at: NOW - 10 } } }).state, "none");
});

test("logo: usage window at 100% → stopped (red)", () => {
  const r = st({ plan: { seven_day: { used_percentage: 100 } } });
  assert.equal(r.state, "stopped");
  assert.match(r.reason, /^Red: usage limit reached \(weekly at 100%\)/);
});

test("logo: stop flag with pending steps → stopped", () => {
  const r = st({ platforms: [plat({ stop_flag: true, steps_done: 1, runner_active: true })] });
  assert.equal(r.state, "stopped");
  assert.match(r.reason, /alpha stopped by the user \(stop flag\)/);
});

test("logo: owner hold with pending steps → stopped", () => {
  assert.match(st({ platforms: [plat({ hold: true, steps_done: 1 })] }).reason, /^Red: alpha paused by the owner/);
});

test("logo: red wait kinds while the runner is alive", () => {
  const cases = { usage: /waiting out a usage limit/, env: /environment fault/, budget: /budget reached/,
    guard: /plan-usage guard/, blocked: /waiting on blocked steps/, gate: /stage gate/, hold: /paused by the owner/ };
  for (const [kind, re] of Object.entries(cases)) {
    const r = st({ platforms: [plat({ runner_active: true, steps_done: 1, wait: { kind, reason: "x" } })] });
    assert.equal(r.state, "stopped", kind);
    assert.match(r.reason, re, kind);
  }
});

test("logo: a dead runner with pending steps and no stop flag → stopped (crashed)", () => {
  const r = st({ platforms: [plat({ steps_done: 1 })] });
  assert.equal(r.state, "stopped");
  assert.match(r.reason, /alpha runner not running with 2 steps pending/);
});

test("logo: a wait file of a dead runner is ignored (the runner state wins)", () => {
  assert.match(st({ platforms: [plat({ steps_done: 1, wait: { kind: "usage" } })] }).reason, /runner not running/);
});

test("logo: connection lost → stopped; reconnecting alone is not", () => {
  const r = st({ conn: "lost", platforms: [plat({ runner_active: true, steps_done: 1 })] });
  assert.equal(r.state, "stopped");
  assert.match(r.reason, /connection to the server lost/);
  assert.equal(st({ conn: "reconnecting" }).state, "none");
});

test("logo: precedence red > amber > purple > none", () => {
  const run = plat({ id: "a", name: "alpha", runner_active: true, steps_done: 1 });
  const stop = plat({ id: "b", name: "beta", stop_flag: true, steps_done: 1 });
  const amber = { five_hour: { used_percentage: 95 } };
  assert.equal(st({ platforms: [run] }).state, "running");
  assert.equal(st({ platforms: [run], plan: amber }).state, "warn");
  const r = st({ platforms: [run, stop], plan: amber });
  assert.equal(r.state, "stopped");
  assert.match(r.reason, /^Red: beta stopped by the user \(stop flag\); 1 loop running/);
});

test("logo: the reason names at most three projects, then 'and n more'", () => {
  const ps = ["a", "b", "c", "d", "e"].map((n) => plat({ id: n, name: n, stop_flag: true, steps_done: 1 }));
  const r = st({ platforms: ps });
  assert.match(r.reason, /^Red: a stopped .*; b stopped .*; c stopped .*; and 2 more$/);
});

test("logo: state words for every state", () => {
  assert.deepEqual(Object.keys(B.LOGO_WORDS).sort(), ["none", "running", "stopped", "warn"]);
});
