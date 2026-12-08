// Pure-function tests for the Live screen's step buttons and history mode (OWNER-UX § 6f.2, 4.5 S009g;
// kit/web/live.js): which button a step gets (live, history, not started, locked, hidden), the attempt separators
// and removed-stream lines, the history items in order across pages, and the jump-to-attempt targets.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const L = require("../live.js");

test("stepButton: running → live, finished/failed/deferred/retried → history, not started → disabled", () => {
  const on = (state, attempts) => L.stepButtonState({ state, attempts }, true, true, "button");
  assert.equal(on("running").mode, "live");
  assert.equal(on("finishing").mode, "live");
  for (const st of ["done", "failed", "deferred", "stuck", "skipped"]) {
    const b = on(st, 1);
    assert.equal(b.mode, "history", st);
    assert.equal(b.disabled, false);
  }
  const p = on("pending", 0);
  assert.equal(p.mode, "none");
  assert.equal(p.disabled, true);
  assert.equal(p.title, "not started yet");
  assert.equal(on("pending", 2).mode, "history"); // retried: earlier attempts exist
  assert.equal(on("done", 0).mode, "history"); // a done step always has a session (or its summary)
});

test("stepButton: hidden when LOOPSTER_LIVE_VIEW is off or the View says hidden; locked says how to unlock", () => {
  assert.equal(L.stepButtonState({ state: "done" }, false, true, "button").show, false);
  assert.equal(L.stepButtonState({ state: "done" }, undefined, true, "button").show, false);
  assert.equal(L.stepButtonState({ state: "done" }, true, true, "hidden").show, false);
  const k = L.stepButtonState({ state: "done" }, true, false, "button");
  assert.equal(k.show, true);
  assert.equal(k.mode, "locked");
  assert.match(k.title, /unlock/i);
  assert.match(k.title, /Write token/);
  // a pending step stays "not started yet" even when locked
  assert.equal(L.stepButtonState({ state: "pending" }, true, false, "button").title, "not started yet");
});

test("sepText: rung, model, outcome and why; running and removed attempts", () => {
  assert.equal(L.sepText({ attempt: 1, rung: "opus-high", model: "opus", outcome: "failed", why: "tests failed" }),
    "── Attempt 1 · opus-high · opus · failed: tests failed ──");
  assert.equal(L.sepText({ attempt: 2, rung: "fable-high", model: "", outcome: "running" }), "── Attempt 2 · fable-high · running ──");
  assert.ok(!/undefined|null/.test(L.sepText({})));
  const fmt = (t) => "D" + t;
  assert.equal(L.removedText({ attempt: 1, removed: 100, count: 0 }, fmt),
    "The session stream of this attempt was removed by retention on D100; only its summary is kept.");
  assert.equal(L.removedText({ attempt: 1, removed: null, count: 4 }, fmt), "");
  assert.equal(L.summaryText({ events: 12, errors: 1, tokens: 3400, outcome: "ok", final: "STEP_DONE S1", secs: 90 }, { span: (x) => x + "s", tok: (x) => x + "t" }),
    "Summary: 12 events · 1 error · 90s · 3400t tokens · outcome ok · STEP_DONE S1");
  assert.equal(L.summaryText(null), "");
});

test("histItems: separators before each attempt's first line, removed attempts in place, pages continue", () => {
  const atts = [
    { attempt: 1, first: 0, count: 2 },
    { attempt: 2, first: 2, count: 0, removed: 50 },
    { attempt: 3, first: 2, count: 2 },
  ];
  const ev = (g, a) => ({ g, a, kind: "message", text: "e" + g });
  let r = L.histItems(atts, [ev(0, 1), ev(1, 1)], 0, true);
  assert.deepEqual(r.items.map((x) => (x.sep ? "S" + x.sep.attempt : x.ev.text)), ["S1", "e0", "e1"]);
  assert.equal(r.emitted, 1);
  r = L.histItems(atts, [ev(2, 3), ev(3, 3)], r.emitted, false);
  assert.deepEqual(r.items.map((x) => (x.sep ? "S" + x.sep.attempt : x.ev.text)), ["S2", "S3", "e2", "e3"]);
  assert.equal(r.emitted, 3);
  // an attempt with no lines at the very end appears once nothing more is to come
  r = L.histItems([{ attempt: 1, first: 0, count: 1 }, { attempt: 2, first: 1, count: 0 }], [ev(0, 1)], 0, false);
  assert.deepEqual(r.items.map((x) => (x.sep ? "S" + x.sep.attempt : x.ev.text)), ["S1", "e0", "S2"]);
  // the provisional partial of a running last attempt is not a history line
  r = L.histItems([{ attempt: 1, first: 0, count: 2 }], [ev(0, 1), { g: 1, a: 1, kind: "partial", text: "typ" }], 0, false);
  assert.equal(r.items.length, 2);
});

test("histMerge: pages append by g, a re-sent partial is replaced", () => {
  const a = [{ g: 0 }, { g: 1, kind: "partial" }];
  assert.deepEqual(L.histMerge(a, [{ g: 1, kind: "message" }, { g: 2 }]).map((e) => e.g + (e.kind || "")), ["0", "1message", "2"]);
  assert.deepEqual(L.histMerge([], [{ g: 0 }]).map((e) => e.g), [0]);
  assert.deepEqual(L.histMerge([{ g: 0 }, { g: 1 }], [{ g: 1 }]).map((e) => e.g), [0, 1]);
});

test("history lines are plain text with every output line (nothing folded away from the browser's find)", () => {
  const text = Array.from({ length: 30 }, (_, i) => "out " + i).join("\n");
  const l = L.lineOf({ kind: "tool_result", tool: "Bash", status: "ok", text }, { full: true });
  assert.equal(l.body.length, 30);
  assert.equal(l.hidden, 0);
  assert.equal(L.lineOf({ kind: "tool_result", tool: "Bash", status: "ok", text }).hidden, 10);
});
