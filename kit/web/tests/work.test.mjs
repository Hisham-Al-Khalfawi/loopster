// Pure-function tests for the Step details Work tab helpers in kit/web/cardlog.js (OWNER-UX § 6f, 4.5 S009):
// event → feed line, files touched, the elapsed/tokens meter, PROGRESS fields, diff line classes, the poll merge,
// which view a step gets (locked, live, done, waiting).
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const D = require("../cardlog.js");
const fmt = { span: (s) => Math.round(s / 60) + "m", tok: (n) => (n / 1e6).toFixed(1) + "M" };

test("workLine: one line per event kind, no undefined", () => {
  const cases = [
    [{ kind: "tool_call", tool: "Bash", target: "ls -la", detail: "List files" }, "call", "● Bash(ls -la)"],
    [{ kind: "tool_result", tool: "Bash", status: "ok", summary: "Bash ok: total 4" }, "ok", "└ Bash ok: total 4"],
    [{ kind: "tool_result", tool: "Bash", status: "exit 1", summary: "Bash exit 1: boom" }, "bad", "└ Bash exit 1: boom"],
    [{ kind: "message", summary: "Done." }, "msg", "Done."],
    [{ kind: "thinking", summary: "thinking (3 s)" }, "think", "∴ thinking (3 s)"],
    [{ kind: "todo", summary: "2/5 done" }, "todo", "☐ 2/5 done"],
    [{ kind: "error", summary: "API error" }, "bad", "✗ API error"],
    [{ kind: "end", status: "ok", summary: "STEP_DONE S001" }, "end", "■ STEP_DONE S001"],
    [{ kind: "end", status: "error", summary: "" }, "bad", "■ session ended (error)"],
    [{ kind: "segment" }, "seg", "── resumed ──"],
    [{ kind: "start", summary: "session started on opus" }, "seg", "session started on opus"],
    [{ kind: "weird" }, "", "weird"],
  ];
  for (const [e, cls, text] of cases) {
    const l = D.workLine(e);
    assert.equal(l.cls, cls, JSON.stringify(e));
    assert.equal(l.text, text);
    assert.doesNotMatch(l.text, /undefined|null|NaN/);
  }
});

test("workFiles: edited files from tool calls, then the summary's, once each, in order", () => {
  const evs = [
    { kind: "tool_call", tool: "Read", target: "a.py" },
    { kind: "tool_call", tool: "Edit", target: "b.py" },
    { kind: "tool_call", tool: "Write", target: "c.py" },
    { kind: "tool_call", tool: "Edit", target: "b.py" },
    { kind: "tool_call", tool: "MultiEdit", target: "" },
  ];
  assert.deepEqual(D.workFiles(evs, { files: ["c.py", "d.py"] }), ["b.py", "c.py", "d.py"]);
  assert.deepEqual(D.workFiles([], null), []);
});

test("workMeter: elapsed and tokens against expected", () => {
  assert.equal(D.workMeter(600, 780, 1.2e6, 3.2e6, fmt), "elapsed 10m of 13m expected · tokens 1.2M of 3.2M expected");
  assert.equal(D.workMeter(600, null, 0, null, fmt), "elapsed 10m · tokens –");
  assert.equal(D.workMeter(null, 780, 5e5, 3.2e6, fmt), "elapsed – of 13m expected · tokens 0.5M of 3.2M expected");
});

test("progressFields: the Did / Verified / Decision / Handoff lines, continuation lines joined", () => {
  const text = "### S001 — DONE — 2026-12-07 10:00 UTC\n- Did: built X\n  and Y\n- Verified: `node --test` 12 pass\n" +
    "- Decision (Claude-chosen): A — because\n- Commit: abc\n- Handoff: none\n- Notes added: S002";
  assert.deepEqual(D.progressFields(text), [["Did", "built X and Y"], ["Verified", "`node --test` 12 pass"],
    ["Decision (Claude-chosen)", "A — because"], ["Handoff", "none"]]);
  assert.deepEqual(D.progressFields(""), []);
});

test("diffCls: added, removed, hunk and file header lines", () => {
  assert.equal(D.diffCls("+x"), "add");
  assert.equal(D.diffCls("-x"), "del");
  assert.equal(D.diffCls("+++ b/x"), "meta");
  assert.equal(D.diffCls("--- a/x"), "meta");
  assert.equal(D.diffCls("@@ -1 +1 @@"), "hunk");
  assert.equal(D.diffCls(" x"), "");
});

test("workMerge: a poll answer appends only events not seen yet", () => {
  const have = [{ i: 0 }, { i: 1 }];
  assert.deepEqual(D.workMerge(have, [{ i: 1 }, { i: 2 }, { i: 3 }]).map((e) => e.i), [0, 1, 2, 3]);
  assert.deepEqual(D.workMerge([], null), []);
});

test("workView: locked never asks for activity; else live, done, waiting or none", () => {
  assert.equal(D.workView("running", false), "locked");
  assert.equal(D.workView("done", false), "locked");
  assert.equal(D.workView("running", true), "live");
  assert.equal(D.workView("finishing", true), "live");
  assert.equal(D.workView("done", true), "done");
  assert.equal(D.workView("failed", true), "done");
  assert.equal(D.workView("stuck", true), "done");
  for (const s of ["waiting", "blocked", "parked", "deferred", "env_fault"]) assert.equal(D.workView(s, true), "waiting", s);
  assert.equal(D.workView("pending", true), "none");
  assert.equal(D.workView("", true), "none");
});
