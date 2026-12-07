// OWNER-UX § 6k.3 5 (4.5 S009r): each project's status dot in the selector (brand.js projectDot) and the
// listbox picker's keyboard model (pickerKey, typeAhead).
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const B = require("../brand.js");
const row = (o) => Object.assign({ id: "p1", name: "web-shop", monitored: true, runner_active: false, steps_done: 3, steps_total: 3 }, o);

test("running: purple claw colour, the step in words", () => {
  const d = B.projectDot(row({ runner_active: true, step: "S013", steps_done: 2, steps_total: 5 }));
  assert.deepEqual(d, { state: "running", colourVar: "--claw-running", words: "web-shop — running S013" });
});

test("paused by the user: grey, words say so", () => {
  const d = B.projectDot(row({ stop_flag: true, steps_done: 2, steps_total: 5 }));
  assert.equal(d.state, "paused");
  assert.equal(d.colourVar, "--claw-paused");
  assert.match(d.words, /^web-shop — paused by the user/);
});

test("stopping (4.5 S009z): pink, running but set to stop, the reason in words", () => {
  const d = B.projectDot(row({ runner_active: true, step: "S013", stop_flag: true, steps_done: 2, steps_total: 5 }));
  assert.deepEqual(d, { state: "stopping", colourVar: "--claw-stopping", words: "web-shop — running but set to stop (stop flag: stops after S013)" });
  const u = B.projectDot(row({ runner_active: true, step: "S013", stop_pending: { kind: "upgrade", at: "program" }, steps_done: 2, steps_total: 5 }));
  assert.equal(u.state, "stopping");
  assert.match(u.words, /kit upgrade after its program/);
});

test("stopped: red, the reason after a colon", () => {
  const env = B.projectDot(row({ runner_active: true, wait: { kind: "env" }, steps_done: 2, steps_total: 5 }));
  assert.equal(env.state, "stopped");
  assert.equal(env.colourVar, "--claw-stopped");
  assert.equal(env.words, "web-shop — stopped: environment fault back-off");
  const crash = B.projectDot(row({ steps_done: 2, steps_total: 5 }));
  assert.equal(crash.state, "stopped");
  assert.match(crash.words, /^web-shop — stopped: runner not running with 3 steps pending/);
});

test("idle: the neutral brand colour", () => {
  const d = B.projectDot(row({}));
  assert.deepEqual(d, { state: "none", colourVar: "--body-none", words: "web-shop — not running, no steps pending" });
});

test("never amber: plan usage is account-wide, not a project's state", () => {
  for (const o of [{}, { runner_active: true }, { stop_flag: true, steps_total: 9 }, { wait: { kind: "usage" }, runner_active: true }]) {
    assert.notEqual(B.projectDot(row(o)).state, "warn");
  }
});

test("monitoring off: the hollow ring, whatever the row says", () => {
  const d = B.projectDot({ id: "old", name: "old-repo", monitored: false, runner_active: true });
  assert.deepEqual(d, { state: "off", colourVar: "--dot-off", words: "old-repo — monitoring off" });
});

test("unknown project: none colour, 'state not known'", () => {
  assert.deepEqual(B.projectDot(null), { state: "none", colourVar: "--body-none", words: "state not known" });
  assert.deepEqual(B.projectDot(undefined, "ghost"), { state: "none", colourVar: "--body-none", words: "ghost — state not known" });
  assert.equal(B.projectDot("junk").words, "state not known");
});

test("the logo's per-state switches do not apply: the row alone decides", () => {
  // projectDot takes no view and no toggles: a running row is running whatever the logo shows
  assert.equal(B.projectDot.length <= 2, true);
  assert.equal(B.projectDot(row({ runner_active: true })).words, "web-shop — running");
});

test("picker keys: arrows, Home/End, Enter/Space choose, Escape and Tab close", () => {
  assert.deepEqual(B.pickerKey("ArrowDown", 0, 3), { index: 1, action: "move" });
  assert.deepEqual(B.pickerKey("ArrowDown", 2, 3), { index: 2, action: "move" });
  assert.deepEqual(B.pickerKey("ArrowUp", 0, 3), { index: 0, action: "move" });
  assert.deepEqual(B.pickerKey("ArrowUp", 2, 3), { index: 1, action: "move" });
  assert.deepEqual(B.pickerKey("Home", 2, 3), { index: 0, action: "move" });
  assert.deepEqual(B.pickerKey("End", 0, 3), { index: 2, action: "move" });
  assert.deepEqual(B.pickerKey("PageDown", 0, 3), { index: 2, action: "move" });
  assert.deepEqual(B.pickerKey("Enter", 1, 3), { index: 1, action: "choose" });
  assert.deepEqual(B.pickerKey(" ", 1, 3), { index: 1, action: "choose" });
  assert.deepEqual(B.pickerKey("Escape", 1, 3), { index: 1, action: "close" });
  assert.deepEqual(B.pickerKey("Tab", 1, 3), { index: 1, action: "close" });
  assert.deepEqual(B.pickerKey("x", 1, 3), { index: 1, action: "none" });
  assert.deepEqual(B.pickerKey("ArrowDown", -1, 3), { index: 0, action: "move" });
  assert.deepEqual(B.pickerKey("ArrowDown", 0, 0), { index: -1, action: "none" });
});

test("type-ahead: prefix match, case-insensitive, a repeated letter cycles", () => {
  const names = ["alpha", "Beta", "bravo", "charlie"];
  assert.equal(B.typeAhead("b", names, 0), 1);
  assert.equal(B.typeAhead("b", names, 1), 2); // same letter again: the next one
  assert.equal(B.typeAhead("b", names, 2), 1); // wraps
  assert.equal(B.typeAhead("br", names, 1), 2);
  assert.equal(B.typeAhead("be", names, 1), 1); // a longer prefix stays on a match
  assert.equal(B.typeAhead("CH", names, 0), 3);
  assert.equal(B.typeAhead("z", names, 0), -1);
  assert.equal(B.typeAhead("", names, 0), -1);
});

test("the dot colours come from the logo variables; monitoring off is a ring", () => {
  const css = readFileSync(new URL("../app.css", import.meta.url), "utf8");
  for (const s of ["running", "paused", "stopping", "stopped"]) {
    assert.match(css, new RegExp(`\\.pdot\\[data-state="${s}"\\]\\s*\\{[^}]*background:\\s*var\\(--claw-${s}\\)`), s);
  }
  assert.match(css, /\.pdot\[data-state="none"\]\s*\{[^}]*background:\s*var\(--body-none,\s*var\(--logo-body\)\)/);
  assert.match(css, /\.pdot\[data-state="off"\]\s*\{[^}]*background:\s*transparent[^}]*border:[^};]*var\(--dot-off\)/);
});
