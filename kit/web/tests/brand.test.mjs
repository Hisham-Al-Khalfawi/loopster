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

// ---- logo state (OWNER-UX § 6c, 4.3 S005; per project with the paused state, § 6c.2 A–C, 4.4 S020) ----
const NOW = 1_800_000_000;
const plat = (o) => Object.assign({ id: "p", name: "alpha", runner_active: false, steps_done: 3, steps_total: 3,
  stop_flag: false, hold: false, stop_after: false, wait: null }, o);
const st = (v) => B.logoState(Object.assign({ conn: "live", now: NOW, plan: null, platforms: [], selected: null }, v));
const both = (r) => [r.body.state, r.claws.state];
// one project in a given state (alone: the claws copy the body)
const one = (o) => st({ platforms: [plat(o)], selected: "p" }).body;
const RUN = { runner_active: true, steps_done: 1, step: "S002" };

test("logo: the result names both parts and joins their reasons", () => {
  const r = st({ platforms: [plat()], selected: "p" });
  assert.deepEqual(Object.keys(r).sort(), ["body", "claws", "reason"]);
  assert.deepEqual(both(r), ["none", "none"]);
  assert.match(r.reason, /^Body: .+\. Claws: .+\.$/);
  assert.deepEqual(both(st({})), ["none", "none"]);
});

test("logo: each project state — none, running, paused, stopped", () => {
  assert.equal(one({}).state, "none");
  assert.equal(one({ stop_flag: true }).state, "none"); // a stop flag with nothing pending
  let b = one(RUN);
  assert.equal(b.state, "running");
  assert.match(b.reason, /alpha running S002/);
  for (const kind of ["window", "slot"]) assert.equal(one({ ...RUN, wait: { kind } }).state, "running", kind);
  assert.equal(one({ ...RUN, stop_after: true }).state, "running"); // a stop after program that has not happened yet
  b = one({ steps_done: 1, stop_flag: true });
  assert.equal(b.state, "paused");
  assert.match(b.reason, /alpha paused by the user \(stop flag\)/);
  assert.match(one({ ...RUN, stop_flag: true }).reason, /stopping after S002/); // still finishing its step
  assert.equal(one({ ...RUN, stop_flag: true }).state, "paused");
  assert.match(one({ steps_done: 1, hold: true }).reason, /alpha paused by the user \(owner hold\)/);
  assert.equal(one({ ...RUN, wait: { kind: "hold" } }).state, "paused");
  b = one({ steps_done: 1, stop_after: true });
  assert.equal(b.state, "paused");
  assert.match(b.reason, /stopped after its program/);
  b = one({ steps_done: 1 });
  assert.equal(b.state, "stopped");
  assert.match(b.reason, /alpha stopped \(runner not running with 2 steps pending/);
});

test("logo: red wait kinds while the runner is alive; a dead runner's wait file is ignored", () => {
  const cases = { usage: /waiting out a usage limit/, env: /environment fault/, budget: /budget reached/,
    guard: /plan-usage guard/, blocked: /waiting on blocked steps/, gate: /stage gate/ };
  for (const [kind, re] of Object.entries(cases)) {
    const b = one({ ...RUN, wait: { kind, reason: "x" } });
    assert.equal(b.state, "stopped", kind);
    assert.match(b.reason, re, kind);
  }
  assert.equal(one({ runner_active: true, wait: { kind: "usage" } }).state, "stopped"); // nothing pending, usage wait
  assert.match(one({ steps_done: 1, wait: { kind: "usage" } }).reason, /runner not running/);
});

test("logo: paused never hides an error — stop flag with an env wait is red until the runner exits", () => {
  assert.equal(one({ ...RUN, stop_flag: true, wait: { kind: "env" } }).state, "stopped");
  assert.equal(one({ steps_done: 1, stop_flag: true, wait: { kind: "env" } }).state, "paused");
});

test("logo: selected stopped + other running → red body, purple claws", () => {
  const r = st({ selected: "a", platforms: [plat({ id: "a", name: "alpha", steps_done: 1 }),
    plat({ id: "b", name: "beta", ...RUN, step: "S013" })] });
  assert.deepEqual(both(r), ["stopped", "running"]);
  assert.match(r.reason, /^Body: alpha stopped .*\. Claws: beta running S013\.$/);
});

test("logo: selected running + other paused → purple body, grey claws; the claws never show the selected project", () => {
  const r = st({ selected: "a", platforms: [plat({ id: "a", name: "alpha", ...RUN }),
    plat({ id: "b", name: "beta", steps_done: 1, stop_flag: true })] });
  assert.deepEqual(both(r), ["running", "paused"]);
  assert.doesNotMatch(r.claws.reason, /alpha/);
  assert.doesNotMatch(r.body.reason, /beta/);
});

test("logo: no other project → claws equal the body; a claws switch still changes only the claws", () => {
  let r = st({ selected: "p", platforms: [plat(RUN)] });
  assert.deepEqual(both(r), ["running", "running"]);
  assert.equal(r.claws.reason, "same as the body (no other monitored project)");
  r = st({ selected: "p", platforms: [plat(RUN)], toggles: { claws: { running: false } } });
  assert.deepEqual(both(r), ["running", "none"]);
  assert.match(r.claws.reason, /nothing shown \(running is switched off for the claws\)/);
});

test("logo: every switch off per part → that part shows the worst remaining state, else none", () => {
  const ps = [plat({ id: "a", name: "alpha", ...RUN }), plat({ id: "b", name: "beta", steps_done: 1 }),
    plat({ id: "c", name: "gamma", steps_done: 1, hold: true }), plat({ id: "d", name: "delta", ...RUN })];
  const plan = { five_hour: { used_percentage: 95 } };
  const off = { running: false, paused: false, warn: false, stopped: false };
  // hub-like view: both parts see everything
  assert.deepEqual(both(st({ platforms: ps, plan })), ["stopped", "stopped"]);
  let r = st({ platforms: ps, plan, toggles: { body: { stopped: false } } });
  assert.deepEqual(both(r), ["warn", "stopped"]);
  r = st({ platforms: ps, plan, toggles: { body: { stopped: false, warn: false } } });
  assert.deepEqual(both(r), ["paused", "stopped"]);
  r = st({ platforms: ps, plan, toggles: { body: { stopped: false, warn: false, paused: false } } });
  assert.deepEqual(both(r), ["running", "stopped"]);
  r = st({ platforms: ps, plan, toggles: { body: off, claws: off } });
  assert.deepEqual(both(r), ["none", "none"]);
  assert.match(r.body.reason, /^nothing shown \(stopped, warn, paused and running are switched off for the body\)$/);
});

test("logo: precedence stopped > warn > paused > running > none", () => {
  const run = plat({ id: "a", name: "alpha", ...RUN });
  const pause = plat({ id: "b", name: "beta", steps_done: 1, stop_flag: true });
  const crash = plat({ id: "c", name: "gamma", steps_done: 1 });
  const amber = { five_hour: { used_percentage: 95 } };
  assert.equal(st({ platforms: [run] }).body.state, "running");
  assert.equal(st({ platforms: [run, pause] }).body.state, "paused");
  assert.equal(st({ platforms: [run, pause], plan: amber }).body.state, "warn");
  const r = st({ platforms: [run, pause, crash], plan: amber });
  assert.equal(r.body.state, "stopped");
  assert.match(r.body.reason, /^gamma stopped/);
});

test("logo: account-wide conditions count on both parts", () => {
  const ps = [plat({ id: "a", name: "alpha", ...RUN }), plat({ id: "b", name: "beta", ...RUN })];
  let r = st({ selected: "a", platforms: ps, plan: { seven_day: { used_percentage: 100 } } });
  assert.deepEqual(both(r), ["stopped", "stopped"]);
  assert.match(r.body.reason, /usage limit reached \(weekly at 100%\)/);
  r = st({ selected: "a", platforms: ps, plan: { five_hour: { used_percentage: 92 } } });
  assert.deepEqual(both(r), ["warn", "warn"]);
  assert.match(r.claws.reason, /5-hour session at 92%/);
  assert.equal(st({ plan: { seven_day: { used_percentage: 89.9 } } }).body.state, "none");
  assert.equal(st({ plan: { five_hour: { used_percentage: 95, resets_at: NOW - 10 } } }).body.state, "none");
  r = st({ selected: "a", conn: "lost", platforms: ps });
  assert.deepEqual(both(r), ["stopped", "stopped"]);
  assert.match(r.reason, /connection to the server lost/);
  assert.equal(st({ conn: "reconnecting" }).body.state, "none");
});

test("logo: unmonitored rows are ignored; an unmonitored selected project keeps only the account-wide conditions", () => {
  const ps = [plat({ id: "a", name: "alpha", steps_done: 1 }), { id: "b", name: "beta", monitored: false }];
  let r = st({ selected: "a", platforms: ps });
  assert.deepEqual(both(r), ["stopped", "stopped"]);
  assert.equal(r.claws.reason, "same as the body (no other monitored project)");
  r = st({ selected: "b", platforms: [plat({ id: "a", name: "alpha", ...RUN }), { id: "b", name: "beta", monitored: false }] });
  assert.deepEqual(both(r), ["none", "running"]);
  assert.equal(r.body.reason, "beta is not monitored");
  r = st({ selected: "b", platforms: [{ id: "b", name: "beta", monitored: false }], plan: { five_hour: { used_percentage: 93 } } });
  assert.deepEqual(both(r), ["warn", "warn"]);
});

test("logo: no selected project (hub, sessions) → both parts show every monitored project", () => {
  const r = st({ platforms: [plat({ id: "a", name: "alpha", ...RUN }), plat({ id: "b", name: "beta", steps_done: 1, stop_flag: true })] });
  assert.deepEqual(both(r), ["paused", "paused"]);
  assert.equal(r.body.reason, r.claws.reason);
  assert.doesNotMatch(r.reason, /same as the body/);
});

test("logo: a part's reason names at most three projects, then 'and n more'", () => {
  const ps = ["a", "b", "c", "d", "e"].map((n) => plat({ id: n, name: n, stop_flag: true, steps_done: 1 }));
  const r = st({ platforms: ps });
  assert.match(r.body.reason, /^a paused .*; b paused .*; c paused .*; and 2 more$/);
});

test("logo: state words for every state", () => {
  assert.deepEqual(Object.keys(B.LOGO_WORDS).sort(), ["none", "paused", "running", "stopped", "warn"]);
  assert.deepEqual(B.LOGO_ORDER, ["stopped", "warn", "paused", "running"]);
});
