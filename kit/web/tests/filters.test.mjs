// Pure-function tests for kit/web/filters.js (OWNER-UX § 6j, 4.4 S009): the Finished steps, Logs, Step dialog and
// tree filters, "showing N of M", the deep-link items and the browser memory, and the /api/log query for events
// older than the page's window.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const F = require("../filters.js");
const D = require("../cardlog.js");

const T0 = Date.parse("2026-12-06T10:00:00Z") / 1000;

test("count text, clear and active", () => {
  assert.equal(F.countText(3, 10), "showing 3 of 10");
  assert.deepEqual(F.empty("step"), { st: "", att: "", path: "" });
  assert.equal(F.active("finished", { rung: "opus-high", q: "", from: "2026-12-06" }), 2);
  assert.deepEqual(F.clean("step", { st: " DONE ", other: "x" }), { st: "DONE", att: "", path: "" });
});

test("deep link items: read, write, keep other items, the link wins over memory", () => {
  const h = "#token=abc&dlg=finished&rung=opus-high&q=S00%201&deps=x";
  assert.deepEqual(F.fromHash(h, "finished"), Object.assign(F.empty("finished"), { rung: "opus-high", q: "S00 1" }));
  assert.equal(F.fromHash("#dlg=finished", "finished"), null);
  assert.equal(F.withHash(h, "finished", { pace: "slower" }), "#token=abc&dlg=finished&deps=x&pace=slower");
  assert.equal(F.withHash("#tq=a", "tree", {}), "");
  assert.deepEqual(F.restore("finished", JSON.stringify({ rung: "x" }), h).rung, "opus-high");
  assert.equal(F.restore("finished", JSON.stringify({ rung: "x" }), "#dlg=finished").rung, "x");
  assert.equal(F.restore("finished", "not json", "").rung, "");
  assert.deepEqual(F.items("step", { st: "DONE", att: "" }), { st: "DONE" });
});

test("every dialog filter key travels with the dialog's deep link and none clashes with the tree's", () => {
  ["finished", "logs", "step"].forEach((n) => F.SETS[n].keys.forEach((k) => {
    const st = { dlg: n === "step" ? "step" : n, step: "S001", prog: "active:x" };
    st[k] = "v w";
    const h = D.withDlg("#token=t", st);
    assert.equal(D.dlgHash(h)[k], "v w", n + "." + k);
    assert.equal(D.withDlg(h, null), "#token=t");
    assert.ok(F.SETS.tree.keys.indexOf(k) < 0);
  }));
  assert.equal(D.withDlg("#tq=a&dlg=logs&kind=stop", { dlg: "finished" }), "#tq=a&dlg=finished");
});

test("amounts and zone stamps", () => {
  assert.equal(F.amount("250k"), 250000);
  assert.equal(F.amount("1.5M"), 1500000);
  assert.equal(F.amount(" 12 "), 12);
  assert.equal(F.amount("abc"), null);
  assert.equal(F.amount(""), null);
  assert.equal(F.localStamp(T0, 0), "2026-12-06T10:00");
  assert.equal(F.localStamp(T0, 180), "2026-12-06T13:00");
  assert.equal(F.localStamp(T0 + 15 * 3600, 180), "2026-12-07T04:00");
  assert.equal(F.stampEpoch("2026-12-06T13:00", 180), T0);
  assert.equal(F.stampEpoch("2026-12-06", 0), T0 - 10 * 3600);
  assert.equal(F.stampEpoch("yesterday", 0), null);
  assert.ok(F.inRange("2026-12-06T23:30", "2026-12-06", "2026-12-06"));
  assert.ok(!F.inRange("2026-12-07T00:00", "", "2026-12-06"));
  assert.ok(!F.inRange("", "2026-12-06", ""));
});

const FIN = [
  { id: "S001", name: "Charts part one", prog: "p-44", pkey: "a:44", phase: "T1", rung: "opus-high", final_rung: "opus-high", attempts: 1, ended: T0, secs: 600, est_secs: 780, pace: 1.3, tokens: 2.5e6 },
  { id: "S002", name: "Charts check", prog: "p-44", pkey: "a:44", phase: "T1", rung: "opus-medium", final_rung: "opus-high", attempts: 2, ended: T0 + 3600, secs: 1500, est_secs: 420, pace: 0.28, tokens: 4e6 },
  { id: "S003", name: "Tree filter", prog: "p-45", pkey: "active:45", phase: "T2", rung: "opus-medium", final_rung: "opus-medium", attempts: 3, ended: T0 + 86400, secs: 300, est_secs: 420, pace: 1.4, tokens: 9e5 },
];
const finIds = (f, tz) => FIN.filter((o) => F.finMatch(o, f, tz || 0)).map((o) => o.id);

test("Finished steps: outcome and every filter", () => {
  assert.deepEqual(FIN.map(F.outcome), ["first", "escalated", "retried"]);
  assert.deepEqual(finIds(F.empty("finished")), ["S001", "S002", "S003"]);
  assert.deepEqual(finIds({ phase: "p-45" }), ["S003"]);
  assert.deepEqual(finIds({ topic: "T1" }), ["S001", "S002"]);
  assert.deepEqual(finIds({ rung: "opus-high" }), ["S001", "S002"]);
  assert.deepEqual(finIds({ rung: "opus-medium" }), ["S002", "S003"]);
  assert.deepEqual(finIds({ outcome: "escalated" }), ["S002"]);
  assert.deepEqual(finIds({ outcome: "first" }), ["S001"]);
  assert.deepEqual(finIds({ from: "2026-12-06", to: "2026-12-06" }), ["S001", "S002"]);
  assert.deepEqual(finIds({ from: "2026-12-06T10:30" }), ["S002", "S003"]);
  // the zone moves the day: 21:00 UTC + 3 h is the next day
  assert.deepEqual(FIN.filter((o) => F.finMatch(Object.assign({}, o, { ended: T0 + 11 * 3600 }), { to: "2026-12-06" }, 180)).length, 0);
  assert.deepEqual(finIds({ dmin: "8", dmax: "20" }), ["S001"]);
  assert.deepEqual(finIds({ pace: "slower" }), ["S002"]);
  assert.deepEqual(finIds({ pace: "faster" }), ["S001", "S003"]);
  assert.deepEqual(finIds({ tmin: "1M", tmax: "3M" }), ["S001"]);
  assert.deepEqual(finIds({ q: "tree" }), ["S003"]);
  assert.deepEqual(finIds({ q: "s00" }), ["S001", "S002", "S003"]);
  assert.deepEqual(finIds({ phase: "p-44", outcome: "first", q: "charts" }), ["S001"]);
});

const EV = [
  { t: T0, type: "iteration_start", program: "p-44", step: "S009", text: "--- iteration 1 [p-44]: step S009" },
  { t: T0 + 60, type: "escalation", program: "p-44", step: "S009", text: "step S009 not finished on opus-high; escalates" },
  { t: T0 + 120, type: "usage_wait", program: null, step: null, text: "account usage limit reached; waiting" },
  { t: T0 + 180, type: "step_done", program: "p-44", step: "S009a", text: "step done: S009a [p-44]" },
  { t: T0 + 240, type: "stuck", program: "p-44", step: "S0090", text: "step S0090 stuck (3 attempts)" },
  { t: T0 + 300, type: "gate_open", program: "p-45", step: "S001", text: "gate open: S001" },
];
const logIdx = (f, tz) => EV.map((e, i) => (F.logMatch(e, f, { tz: tz || 0 }) ? i : -1)).filter((i) => i >= 0);

test("Logs: kind, program, step with children, time, text", () => {
  assert.deepEqual(logIdx(F.empty("logs")), [0, 1, 2, 3, 4, 5]);
  assert.deepEqual(logIdx({ kind: "attempt" }), [0]);
  assert.deepEqual(logIdx({ kind: "errors" }), [4]);
  assert.deepEqual(logIdx({ kind: "gate_open" }), [5]);
  assert.deepEqual(logIdx({ kind: "usage_wait" }), [2]);
  assert.deepEqual(logIdx({ phase: "p-45" }), [5]);
  assert.deepEqual(logIdx({ sid: "S009" }), [0, 1, 3]);
  assert.ok(F.stepIn("S009dx", "S009") && F.stepIn("S009a1", "S009") && !F.stepIn("S0090", "S009") && !F.stepIn(null, "S009"));
  assert.deepEqual(logIdx({ from: "2026-12-06T10:02", to: "2026-12-06T10:04" }), [2, 3, 4]);
  assert.deepEqual(logIdx({ from: "2026-12-06T13:04" }, 180), [4, 5]);
  assert.deepEqual(logIdx({ q: "usage" }), [2]);
  assert.deepEqual(logIdx({ q: "p-45" }), [5]);
  // every kind the filter offers maps to event types, and "errors only" covers the Logs badge's problem kinds
  F.LOG_KINDS.forEach((k) => assert.ok(k[2].length > 0 && k[1]));
  D.PROBLEM_KINDS.forEach((k) => assert.ok(F.kindTypes("errors").indexOf(k) >= 0, k));
});

test("Logs: the server is asked only for events older than a full window", () => {
  assert.equal(F.olderQuery({ kind: "stop" }, T0, false, 0), null); // the window holds the whole log
  assert.equal(F.olderQuery(F.empty("logs"), T0, true, 0), null); // no filter
  assert.equal(F.olderQuery({ from: "2026-12-06T11:00" }, T0, true, 0), null); // range starts inside the window
  assert.equal(F.olderQuery({ kind: "attempt" }, T0, true, 0), "&until=" + T0 + "&kind=iteration_start%2Citeration_end%2Ccontinue");
  assert.equal(F.olderQuery({ from: "2026-12-06T09:00", q: "x" }, T0, true, 0), "&until=" + T0 + "&since=" + (T0 - 3600));
});

test("Step dialog: PROGRESS status and attempt, Commits path", () => {
  const P = [{ status: "INCOMPLETE" }, { status: "ENV_FAULT" }, { status: "FAILED" }, { status: "CONTINUE" }, { status: "DONE" }];
  const att = F.progAttempts(P);
  assert.deepEqual(att, [1, 2, 2, 3, 3]);
  assert.deepEqual(P.filter((e, i) => F.progMatch(e, att[i], { st: "DONE" })).length, 1);
  assert.deepEqual(P.map((e, i) => F.progMatch(e, att[i], { att: "2" })), [false, true, true, false, false]);
  assert.ok(F.PROGRESS_STATUSES.indexOf("ENV_FAULT") >= 0 && F.PROGRESS_STATUSES.length === 7);
  assert.ok(F.commitMatch({ subject: "feat(web): filters [S009]", files: ["kit/web/filters.js"] }, { path: "web/filters" }));
  assert.ok(F.commitMatch({ subject: "feat(web): filters [S009]" }, { path: "filters" }));
  assert.ok(!F.commitMatch({ subject: "docs", files: ["README.md"] }, { path: "kit/" }));
  assert.ok(F.commitMatch({ subject: "docs" }, {}));
});

test("tree: state, model · effort, topic, attention, text", () => {
  const o = (id, state, rung, name) => ({ id, state, rung, final_rung: rung, name });
  const ctx = (marks) => ({ topic: "T1", prog: "p-44", marks: marks || [] });
  assert.ok(F.treeMatch(o("S001", "finishing", "opus-high"), { tstate: "running" }, ctx()));
  assert.ok(!F.treeMatch(o("S001", "pending", "opus-high"), { tstate: "running" }, ctx()));
  assert.ok(F.treeMatch(o("S001", "pending", "opus-high"), { tstate: "blocked" }, ctx(["blocked"])));
  assert.ok(F.treeMatch(o("S001", "pending", "opus-high"), { trung: "opus-high" }, ctx()));
  assert.ok(!F.treeMatch(o("S001", "pending", "opus-high"), { ttopic: "T2" }, ctx()));
  assert.ok(F.treeMatch(o("S001", "deferred", "x"), { tattn: "1" }, ctx()));
  assert.ok(F.treeMatch(o("S001", "pending", "x"), { tattn: "1" }, ctx(["parked"])));
  assert.ok(F.treeMatch(o("S001", "pending", "x"), { tattn: "1" }, ctx(["gate"])));
  assert.ok(!F.treeMatch(o("S001", "pending", "x"), { tattn: "1" }, ctx()));
  assert.ok(F.treeMatch(o("S001", "pending", "x", "Left panel"), { tq: "left" }, ctx()));
  assert.ok(F.treeMatch(o("S001", "pending", "x", "Left panel"), { tq: "p-44" }, ctx()));
  assert.ok(!F.treeMatch(o("S001", "pending", "x", "Left panel"), { tq: "zzz" }, ctx()));
});

test("filters.js is served and loaded by the page, CSP-safe", () => {
  const src = readFileSync(new URL("../filters.js", import.meta.url), "utf8");
  assert.ok(!/innerHTML|eval\(|new Function/.test(src));
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.ok(html.indexOf('<script src="/filters.js" defer></script>') >= 0);
  const py = readFileSync(new URL("../loop_web.py", import.meta.url), "utf8");
  assert.ok(py.indexOf('"/filters.js": ("filters.js"') >= 0);
});
