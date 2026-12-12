// Pure-function tests for the Live screen (OWNER-UX § 6f.2, 4.5 S009f; kit/web/live.js): events → lines, folding,
// edit diffs, the timer text, the poll merge with a provisional partial event, follow decisions (a step ends and the
// next starts, parallel picks, pinned against following), the wait words, the status line, prefs and the toggles.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const L = require("../live.js");

test("lineOf: tool calls, results, messages, todos, ends", () => {
  assert.deepEqual([L.lineOf({ kind: "tool_call", tool: "Bash", target: "ls" }).text, L.lineOf({ kind: "tool_call", tool: "Bash", target: "ls" }).cls], ["● Bash(ls)", "call"]);
  assert.equal(L.lineOf({ kind: "tool_call", tool: "Bash", target: "x", running: true }).cls, "call running");
  const r = L.lineOf({ kind: "tool_result", tool: "Bash", status: "exit 1", summary: "Bash exit 1: boom", text: "boom\nmore" });
  assert.equal(r.cls, "bad");
  assert.equal(r.text, "└ Bash exit 1: boom");
  assert.deepEqual(r.body, ["boom", "more"]);
  assert.equal(r.hidden, 0);
  assert.equal(L.lineOf({ kind: "message", summary: "Hi", text: "Hi\nthere" }).text, "Hi\nthere");
  assert.equal(L.lineOf({ kind: "partial", text: "typing" }).cls, "msg partial");
  const td = L.lineOf({ kind: "todo", summary: "1/3 done", todos: [{ content: "a", status: "completed" }, { content: "b", status: "in_progress" }, { content: "c", status: "pending" }] });
  assert.deepEqual(td.todos.map((t) => t.mark + " " + t.text), ["☒ a", "▸ b", "☐ c"]);
  assert.equal(L.lineOf({ kind: "tool_result", tool: "Edit", status: "ok", summary: "Edit ok: ok", text: "ok" }).body, undefined);
  assert.equal(L.lineOf({ kind: "end", status: "ok", summary: "STEP_DONE S1" }).text, "■ STEP_DONE S1");
  assert.equal(L.lineOf({ kind: "end", status: "error" }).cls, "bad");
  for (const k of ["start", "thinking", "error", "segment", "truncated", "weird", undefined]) {
    assert.ok(!/undefined/.test(L.lineOf({ kind: k }).text), String(k));
  }
});

test("fold: output folds after 20 lines, click shows all", () => {
  const text = Array.from({ length: 25 }, (_, i) => "line " + i).join("\n");
  const r = L.lineOf({ kind: "tool_result", tool: "Bash", status: "ok", text });
  assert.equal(r.body.length, 20);
  assert.equal(r.hidden, 5);
  assert.equal(r.all.length, 25);
  assert.deepEqual(L.fold("a\nb", 20), { shown: ["a", "b"], hidden: 0, all: ["a", "b"] });
  assert.equal(L.fold("", 20).shown.length, 0);
  assert.equal(L.fold(Array(21).fill("x").join("\n")).hidden, 1);
});

test("editDiff: Edit, MultiEdit and Write as coloured lines; a cut input gives none", () => {
  const e = { kind: "tool_call", tool: "Edit", input: JSON.stringify({ file_path: "a.py", old_string: "x = 1", new_string: "x = 2\ny = 3" }) };
  assert.deepEqual(L.editDiff(e), [{ cls: "del", text: "- x = 1" }, { cls: "add", text: "+ x = 2" }, { cls: "add", text: "+ y = 3" }]);
  assert.deepEqual(L.lineOf(e).diff.length, 3);
  const m = { tool: "MultiEdit", input: JSON.stringify({ edits: [{ old_string: "a", new_string: "b" }, { old_string: "c", new_string: "d" }] }) };
  assert.deepEqual(L.editDiff(m).map((x) => x.cls), ["del", "add", "meta", "del", "add"]);
  assert.deepEqual(L.editDiff({ tool: "Write", input: JSON.stringify({ content: "new\n" }) }), [{ cls: "add", text: "+ new" }]);
  assert.deepEqual(L.editDiff({ tool: "Edit", input: "{\"old_str", cut: true }), []);
  assert.deepEqual(L.editDiff({ tool: "Bash", input: "{}" }), []);
});

test("timerText: seconds, minutes, hours", () => {
  assert.equal(L.timerText(8.7), "8s");
  assert.equal(L.timerText(65), "1m 05s");
  assert.equal(L.timerText(3723), "1h 02m 03s");
  assert.equal(L.timerText(-1), "–");
  assert.equal(L.timerText(null), "–");
});

test("mergeLive: the provisional partial is replaced, never doubled", () => {
  let have = [{ i: 0, kind: "start" }, { i: 1, kind: "partial", text: "Look" }];
  have = L.mergeLive(have, [{ i: 1, kind: "partial", text: "Looking at" }]);
  assert.deepEqual(have.map((e) => [e.i, e.kind, e.text]), [[0, "start", undefined], [1, "partial", "Looking at"]]);
  have = L.mergeLive(have, [{ i: 1, kind: "message", text: "Looking at it." }, { i: 2, kind: "tool_call" }]);
  assert.deepEqual(have.map((e) => e.kind), ["start", "message", "tool_call"]);
  assert.deepEqual(L.mergeLive(have, [{ i: 2, kind: "tool_call" }]).length, 3);
});

const run = (step, program = "demo", attempt = 1) => ({ program, step, attempt, rung: "opus-high", started: "1000" });

test("plan: follow mode moves to the next step when one ends and the next starts", () => {
  let p = L.plan({ state: "running", running: [run("S001")] }, {});
  assert.deepEqual(p.panes.map((x) => [x.key, x.running, x.pinned]), [["demo/S001", true, false]]);
  assert.equal(p.idle, null);
  assert.equal(p.panes[0].started, 1000);
  p = L.plan({ state: "between", next: "S002", running: [] }, {});
  assert.equal(p.panes.length, 0);
  assert.match(p.idle, /S002 starts next/);
  p = L.plan({ state: "running", running: [run("S002")] }, {});
  assert.deepEqual(p.panes.map((x) => x.key), ["demo/S002"]);
  // across a program boundary
  p = L.plan({ state: "boundary", next_program: "next-prog", running: [] }, {});
  assert.match(p.idle, /next-prog/);
  p = L.plan({ state: "running", running: [run("S001", "next-prog")] }, {});
  assert.deepEqual(p.panes.map((x) => x.key), ["next-prog/S001"]);
});

test("plan: parallel picks (default all) and the grid", () => {
  const f = { state: "running", running: [run("S003"), run("S004")] };
  let p = L.plan(f, {});
  assert.deepEqual(p.panes.map((x) => x.step), ["S003", "S004"]);
  assert.deepEqual(p.picker.map((x) => x.on), [true, true]);
  let prefs = L.togglePick({}, "demo/S004");
  p = L.plan(f, prefs);
  assert.deepEqual(p.panes.map((x) => x.step), ["S003"]);
  assert.deepEqual(p.picker.map((x) => x.on), [true, false]);
  prefs = L.togglePick(prefs, "demo/S003");
  p = L.plan(f, prefs);
  assert.equal(p.panes.length, 0);
  assert.match(p.idle, /none ticked/);
  prefs = L.togglePick(L.togglePick(prefs, "demo/S003"), "demo/S004");
  assert.deepEqual(L.visible(L.plan(f, prefs).panes, { layout: "grid" }), { mode: "grid", keys: ["demo/S003", "demo/S004"], cells: 2 });
  assert.deepEqual(L.visible(L.plan(f, prefs).panes, { layout: "tabs", sel: "demo/S004" }), { mode: "tabs", keys: ["demo/S004"], cells: 1 });
  assert.deepEqual(L.visible(L.plan(f, prefs).panes, { layout: "tabs", sel: "gone/S9" }).keys, ["demo/S003"]);
  assert.deepEqual([1, 2, 3, 4, 7].map(L.gridSize), [1, 2, 4, 4, 4]);
});

test("plan: a pinned pane stays on its step after it ends; unpinned panes follow", () => {
  let prefs = L.togglePin({}, "demo/S001");
  let p = L.plan({ state: "running", running: [run("S001")] }, prefs);
  assert.deepEqual(p.panes.map((x) => [x.key, x.pinned, x.running]), [["demo/S001", true, true]]);
  p = L.plan({ state: "running", running: [run("S002")] }, prefs);
  assert.deepEqual(p.panes.map((x) => [x.key, x.pinned, x.running]), [["demo/S001", true, false], ["demo/S002", false, true]]);
  assert.equal(p.idle, null);
  p = L.plan({ state: "between", next: "S003", running: [] }, prefs);
  assert.deepEqual(p.panes.map((x) => x.key), ["demo/S001"]);
  assert.match(p.idle, /S003/);
  prefs = L.togglePin(prefs, "demo/S001");
  assert.equal(L.plan({ state: "running", running: [run("S002")] }, prefs).panes.length, 1);
});

test("waitText: waits, stopped, done", () => {
  assert.equal(L.waitText({ state: "running" }), null);
  const w = L.waitText({ state: "waiting", wait: { kind: "usage", until: 2000, reason: "5-hour limit" }, next: "S005" }, 1900, () => "14:00");
  assert.equal(w, "Waiting for the plan's usage limit until 14:00 (in 1m 40s): 5-hour limit. Next: S005.");
  assert.match(L.waitText({ state: "waiting", wait: { kind: "odd" } }), /“odd”/);
  assert.match(L.waitText({ state: "stopped", next: "S2" }), /runner is stopped.*S2/);
  assert.match(L.waitText({ state: "done" }), /Every step is done/);
});

test("statusText: platform · step · rung · attempt · elapsed of expected · tokens · model", () => {
  const t = L.statusText({ platform: "demo", step: "S009f", rung: "opus-high", attempt: 2, elapsed: 190, est: 900, tokens: 1200000, estTokens: 4200000, model: "opus" },
    { span: (s) => Math.round(s / 60) + "m", tok: (n) => (n / 1e6).toFixed(1) + "M" });
  assert.equal(t, "demo · S009f · opus-high · attempt 2 · 3m 10s of 15m expected · 1.2M tokens of 4.2M · opus");
  assert.equal(L.statusText({ step: "S1", ended: true }), "S1 · ended");
});

test("prefs, hash, toggles and theme", () => {
  assert.deepEqual(L.parsePrefs("bad json"), { off: [], pins: [], layout: "tabs", wrap: true, sel: "" });
  const p = L.parsePrefs(L.serializePrefs({ off: ["demo/S1", "demo/S1", "x"], pins: ["a/S1", "b/S2", "c/S3", "d/S4", "e/S5"], layout: "grid", wrap: false }));
  assert.deepEqual(p.off, ["demo/S1"]);
  assert.equal(p.pins.length, 4);
  assert.equal(p.layout, "grid");
  assert.equal(p.wrap, false);
  assert.equal(L.hasLive("#pins=steps&live"), true);
  assert.equal(L.hasLive("#lively"), false);
  assert.equal(L.withLive("#pins=steps", true), "#pins=steps&live");
  assert.equal(L.withLive("#live", false), "");
  assert.equal(L.buttonShown("button", true), true);
  assert.equal(L.buttonShown("hidden", true), false);
  assert.equal(L.buttonShown("open", false), false);
  const f = { state: "running", running: [run("S2"), run("S1")] };
  assert.equal(L.autoOpen("open", f, ""), "demo/S1,demo/S2");
  assert.equal(L.autoOpen("open", f, "demo/S1,demo/S2"), null);
  assert.equal(L.autoOpen("button", f, ""), null);
  assert.equal(L.autoOpen("open", { state: "between" }, ""), null);
  assert.deepEqual(["system", "dark", "light", undefined].map(L.theme), ["dark", "dark", "light", "dark"]);
});

// 4.12 S010e (HUB-REMOTE.md § 2.3, § 5.3): a remote project's Live screen reads through the hub bridge
const R = require("../remote.js");
test("remote Live screen: follow with pins, panes and history through the hub; a local pane unchanged", () => {
  const ctx = { h: "box", p: "demo" };
  // a local project: the same paths as before, no pins
  assert.equal(L.followPath("demo", "local", ["prog/S1"]), "/api/live-follow?p=demo");
  assert.equal(L.followPath("demo", undefined, ["prog/S1"]), "/api/live-follow?p=demo");
  assert.equal(L.livePath("demo", "active:prog", "S1", 2, 7), "/api/live?p=demo&program=active%3Aprog&step=S1&attempt=2&since=7&limit=2000");
  assert.equal(L.livePath("demo", "active:prog", "S1", null, 0), "/api/live?p=demo&program=active%3Aprog&step=S1&since=0&limit=2000");
  assert.equal(L.historyPath("demo", "done:1", "S2", 0, 400), "/api/live-history?p=demo&program=done%3A1&step=S2&from=0&limit=400");
  assert.equal(R.read(L.livePath("demo", "active:prog", "S1", null, 0), {}).local, true);
  // a remote project: follow names the pins (slug/step), deduplicated, bad ones dropped
  const f = L.followPath("demo", "box", ["prog/S1", "prog/S1", "bad", "other/S9b"]);
  assert.equal(f, "/api/live-follow?p=demo&pins=" + encodeURIComponent("prog/S1,other/S9b"));
  assert.equal(L.followPath("demo", "box", []), "/api/live-follow?p=demo");
  assert.equal(R.read(f, ctx).url, "/api/hub/live-follow?h=box&p=demo&pins=" + encodeURIComponent("prog/S1,other/S9b"));
  const lp = L.livePath("demo", "active:prog", "S1", 1, 5);
  assert.equal(R.read(lp, ctx).url, "/api/hub/get?h=box&path=" + encodeURIComponent(lp));
  const hp = L.historyPath("demo", "done:1", "S2", 400, 400);
  assert.equal(R.read(hp, ctx).url, "/api/hub/get?h=box&path=" + encodeURIComponent(hp));
  // the screen starts over when the machine or the project changes
  assert.notEqual(L.screenKey("local", "demo"), L.screenKey("box", "demo"));
  assert.equal(L.screenKey(undefined, "demo"), L.screenKey("local", "demo"));
  // the error words: the 409 refusal's own text, as the local page shows a route's error
  assert.equal(L.errWord({ status: 404, data: {} }), "off");
  assert.equal(L.errWord({ status: 403, data: {} }), "locked");
  assert.equal(L.errWord({ status: 409, data: { error: "box shows only its summary.", needs: "view" } }), "box shows only its summary.");
  assert.equal(L.errWord({ status: 502, data: {} }), "HTTP 502");
  // the project row: the remote machine's row (its own live_view), never this machine's row of the same id
  const local = [{ id: "demo", live_view: false }], remote = [{ id: "demo", h: "box", live_view: true }];
  assert.equal(L.rowOf({ pid: "demo", platforms: local }, null).live_view, false);
  assert.equal(L.rowOf({ pid: "demo", h: "box", platforms: local }, remote).live_view, true);
  assert.equal(L.rowOf({ pid: "demo", h: "box", platforms: local }, []), null);
});
