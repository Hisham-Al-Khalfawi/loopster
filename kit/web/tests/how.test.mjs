// Pure-function tests for the "How it went" helpers in kit/web/cardlog.js (OWNER-UX § 6f.1, 4.5 S009c): the
// Finished steps table's cell (verdict chip, marks, top reason, tooltip), the Late / Retried / Upgraded filter
// chips (filters.js finMatch), the Step dialog tab's time bar and attempt rows, and what a locked tab leaves out.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const D = require("../cardlog.js");
const F = require("../filters.js");

const LATE = { verdict: "late", text: "late ×2.4", ratio: 2.43, top: "33 min running the full self-test: 3 runs, 7 failures on the first",
  retried: true, upgraded: true, waited: true, fault: false,
  reasons: ["33 min running the full self-test: 3 runs, 7 failures on the first", "6 min cut short by the usage limit"] };

test("howCell: verdict chip, marks in a fixed order, top line, tooltip with every reason", () => {
  const c = D.howCell(LATE);
  assert.equal(c.chip, "late ×2.4");
  assert.equal(c.cls, "how-late");
  assert.deepEqual(c.marks.map((m) => m.sym), ["↻", "⇧", "⏸"]);
  assert.equal(c.top, LATE.top);
  assert.match(c.tip, /^late ×2\.4 · retried · model or effort upgraded · waited/);
  assert.ok(c.tip.includes("\n- 6 min cut short by the usage limit"));
  const on = D.howCell({ verdict: "on_time", text: "on time", top: "", retried: false, upgraded: false, waited: false, fault: true, reasons: [] });
  assert.deepEqual([on.chip, on.cls, on.marks.map((m) => m.sym), on.top], ["on time", "how-on_time", ["⚠"], ""]);
  assert.equal(D.howCell({ verdict: "early", text: "early" }).cls, "how-early");
  assert.equal(D.howCell({ verdict: "unknown", text: "no estimate" }).chip, "no estimate");
  const none = D.howCell(null);
  assert.deepEqual([none.chip, none.cls, none.marks, none.top], ["–", "how-none", [], ""]);
});

test("finMatch: Late, Retried and Upgraded chips read the step's report", () => {
  const rows = [
    { id: "S1", how: LATE },
    { id: "S2", how: { verdict: "late", retried: false, upgraded: false } },
    { id: "S3", how: { verdict: "on_time", retried: true, upgraded: false } },
    { id: "S4", how: null },
  ];
  const ids = (f) => rows.filter((o) => F.finMatch(o, f, 0)).map((o) => o.id);
  assert.deepEqual(ids({ hlate: "1" }), ["S1", "S2"]);
  assert.deepEqual(ids({ hretry: "1" }), ["S1", "S3"]);
  assert.deepEqual(ids({ hup: "1" }), ["S1"]);
  assert.deepEqual(ids({ hlate: "1", hretry: "1" }), ["S1"]);
  assert.deepEqual(ids({}), ["S1", "S2", "S3", "S4"]);
  assert.ok(["hlate", "hretry", "hup"].every((k) => F.empty("finished")[k] === ""));
});

test("howBar: thinking, tests, builds, waits, other, then time not counted; shares of the whole", () => {
  const t = { thinking: 600, span: 2000, tools: { tests: 900, builds: 0, waits: 120, reads: 60, edits: 30, network: 10, other: 0 } };
  const b = D.howBar(t, 300);
  assert.deepEqual(b.map((x) => x.key), ["thinking", "tests", "waits", "other", "not_counted"]);
  assert.deepEqual(b.map((x) => x.secs), [600, 900, 120, 100, 300]);
  assert.equal(Math.round(b.reduce((a, x) => a + x.pct, 0)), 100);
  assert.equal(b[1].label, "tests");
  assert.equal(b[4].label, "not counted (waits)");
  assert.deepEqual(D.howBar(null, 0), []);
  assert.deepEqual(D.howBar(null, 120).map((x) => x.key), ["not_counted"]);
});

test("howAttempts: one row per attempt with rung, outcome, time, why and what changed", () => {
  const r = { attempts: [
    { attempt: 1, rung: "opus-xhigh", outcome: "handoff", secs: 1500, tokens: 5e6, why: "", changed: "" },
    { attempt: 2, rung: "fable-high", outcome: "done", secs: 600, tokens: 2e6, why: "attempt 1 handed off: parser rewrite", changed: "opus-xhigh → fable-high (another model: fable)" }] };
  const rows = D.howAttempts(r, (s) => Math.round(s / 60) + " min");
  assert.deepEqual(rows[0], ["1", "opus-xhigh", "handoff", "25 min", "–", "–"]);
  assert.deepEqual(rows[1], ["2", "fable-high", "done", "10 min", "attempt 1 handed off: parser rewrite", "opus-xhigh → fable-high (another model: fable)"]);
  assert.deepEqual(D.howAttempts({}, String), []);
});

test("howLists: a locked report shows no command; unlocked it lists the longest calls and repeats", () => {
  const r = { locked: false, longest: [{ secs: 900, kind: "tests", command: "bash kit/selftest.sh" }],
    repeats: [{ label: "the full self-test", runs: 3, failed_runs: 2, secs: 1980 }] };
  const u = D.howLists(r, (s) => Math.round(s / 60) + " min");
  assert.deepEqual(u.longest, ["15 min · tests · bash kit/selftest.sh"]);
  assert.deepEqual(u.repeats, ["the full self-test ×3 (2 failed) · 33 min"]);
  assert.equal(u.locked, false);
  const l = D.howLists({ locked: true, longest: [], repeats: [] }, String);
  assert.deepEqual([l.locked, l.longest, l.repeats], [true, [], []]);
  const odd = D.howLists({ locked: true, longest: r.longest, repeats: r.repeats }, String); // never trusts a locked answer
  assert.deepEqual([odd.longest, odd.repeats], [[], []]);
});
