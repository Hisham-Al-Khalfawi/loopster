// Pure-function tests for kit/web/drawer.js (DRAWER.md § 2, § 5 S004): width clamp, stored state, hash, mode.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const D = require("../drawer.js");

test("clampWidth keeps 360–720 and defaults junk to 460", () => {
  assert.equal(D.clampWidth(300), 360);
  assert.equal(D.clampWidth(900), 720);
  assert.equal(D.clampWidth(500), 500);
  assert.equal(D.clampWidth(500.6), 501);
  assert.equal(D.clampWidth(NaN), 460);
  assert.equal(D.clampWidth("abc"), 460);
  assert.equal(D.clampWidth(undefined), 460);
  assert.equal(D.clampWidth("600"), 600);
});

test("clampWidth with a viewport caps so the docked content keeps 480 px, never below 360", () => {
  assert.equal(D.clampWidth(700, 1400), 700);
  assert.equal(D.clampWidth(700, 1200), 700); // 1200 - 480 = 720, 700 fits
  assert.equal(D.clampWidth(700, 1000), 520);
  assert.equal(D.clampWidth(700, 700), 360);
  assert.equal(D.clampWidth(300, 1000), 360);
});

test("parseState falls back to closed 460 on junk, missing or wrong types", () => {
  const def = { open: false, w: 460 };
  assert.deepEqual(D.parseState(null), def);
  assert.deepEqual(D.parseState(undefined), def);
  assert.deepEqual(D.parseState(""), def);
  assert.deepEqual(D.parseState("{not json"), def);
  assert.deepEqual(D.parseState("42"), def);
  assert.deepEqual(D.parseState("[1,2]"), def);
  assert.deepEqual(D.parseState('{"open":"yes","w":"wide"}'), def);
  assert.deepEqual(D.parseState('{"open":true}'), { open: true, w: 460 });
  assert.deepEqual(D.parseState('{"open":true,"w":555}'), { open: true, w: 555 });
  assert.deepEqual(D.parseState('{"open":false,"w":9999}'), { open: false, w: 720 });
});

test("serializeState round-trips through parseState", () => {
  for (const s of [{ open: true, w: 600 }, { open: false, w: 360 }, { open: true, w: 460 }]) {
    assert.deepEqual(D.parseState(D.serializeState(s)), s);
  }
  assert.deepEqual(JSON.parse(D.serializeState({ open: 1, w: 50 })), { open: true, w: 360 });
  assert.deepEqual(JSON.parse(D.serializeState(null)), { open: false, w: 460 });
});

test("parseHash finds controls alone, with a panel and with token in any order", () => {
  assert.deepEqual(D.parseHash("#controls"), { controls: true, panel: null });
  assert.deepEqual(D.parseHash("#controls=history"), { controls: true, panel: "history" });
  assert.deepEqual(D.parseHash("#controls&token=x"), { controls: true, panel: null });
  assert.deepEqual(D.parseHash("#token=x&controls"), { controls: true, panel: null });
  assert.deepEqual(D.parseHash("#token=x&controls=runner"), { controls: true, panel: "runner" });
  assert.deepEqual(D.parseHash("#other"), { controls: false, panel: null });
  assert.deepEqual(D.parseHash("#controlsx"), { controls: false, panel: null });
  assert.deepEqual(D.parseHash(""), { controls: false, panel: null });
  assert.deepEqual(D.parseHash(undefined), { controls: false, panel: null });
  assert.deepEqual(D.parseHash("#controls=bad%20id<"), { controls: true, panel: null });
});

test("stripControlsHash removes only the controls item", () => {
  assert.equal(D.stripControlsHash("#controls"), "");
  assert.equal(D.stripControlsHash("#controls=history&x=1"), "#x=1");
  assert.equal(D.stripControlsHash("#a&controls"), "#a");
  assert.equal(D.stripControlsHash("#other"), "#other");
  assert.equal(D.stripControlsHash(""), "");
});

test("drawerMode docks at 1200 px and up", () => {
  assert.equal(D.drawerMode(1199), "overlay");
  assert.equal(D.drawerMode(1200), "docked");
  assert.equal(D.drawerMode(375), "overlay");
});

test("badgeCount: every pending request plus failed ones finished in the last 24 h", () => {
  const now = 1_800_000_000;
  const rq = {
    pending: [{ id: "a" }, { id: "b" }],
    failed: [{ finished: now - 60 }, { finished: now - 86_399 }, { finished: now - 86_401 }, { finished: now + 5 }],
  };
  assert.equal(D.badgeCount(rq, now), 2 + 3);
  assert.equal(D.badgeCount({ pending: [{}], failed: [] }, now), 1);
  assert.equal(D.badgeCount({ pending: [], failed: [{ finished: now - 2 * 86_400 }] }, now), 0);
});

test("badgeCount tolerates missing or junk fields", () => {
  const now = 1_800_000_000;
  assert.equal(D.badgeCount(undefined, now), 0);
  assert.equal(D.badgeCount(null, now), 0);
  assert.equal(D.badgeCount({}, now), 0);
  assert.equal(D.badgeCount({ pending: "x", failed: 7 }, now), 0);
  assert.equal(D.badgeCount({ failed: [{}, null, { finished: "soon" }, { finished: now - 10 }] }, now), 1);
  assert.equal(D.badgeCount({ pending: [{}], failed: [{ finished: now - 10 }] }, NaN), 1);
});

test("formKeys: a group's keys in catalogue order; Worker also holds the LOOP_SANDBOX* Safety keys (S027)", () => {
  const cat = [
    { key: "LOOP_WORKER_LEAN", group: "Worker" }, { key: "MAX_ITERATIONS", group: "Worker" },
    { key: "LOOP_SANDBOX", group: "Safety" }, { key: "SOFT_LIMIT", group: "Time" },
    { key: "LOOP_SANDBOX_NET", group: "Safety" }, { key: "LOOP_VERIFY", group: "Safety" }, null, { group: "Worker" },
  ];
  assert.deepEqual(D.formKeys(cat, "Worker").map((k) => k.key), ["LOOP_WORKER_LEAN", "LOOP_SANDBOX", "LOOP_SANDBOX_NET"]);
  assert.deepEqual(D.formKeys(cat, "Time").map((k) => k.key), ["SOFT_LIMIT"]);
  assert.deepEqual(D.formKeys(cat, "Safety").map((k) => k.key), ["LOOP_SANDBOX", "LOOP_SANDBOX_NET", "LOOP_VERIFY"]);
  assert.deepEqual(D.formKeys(undefined, "Worker"), []);
});

// Undo step dialog (S034, FEATURES § 4.5): the dry-run plan → rendered lists and the submit rule.
const PLAN = {
  step: "S012", program: "demo", start: "abc",
  commits: [
    { sha: "1111111aaaa", subject: "chore(loop): handoff S012", files: [], loop_files: ["loop/PROGRESS.md"] },
    { sha: "2222222bbbb", subject: "feat(x): thing [S012]", files: ["src/a.py", "src/b.py"], loop_files: ["loop/TASKS.md"] },
  ],
  files: ["src/a.py", "src/b.py"], inserted: [], later: [], refusals: [], warnings: [],
};

test("undoView lists commits newest first with short shas, files and a summary", () => {
  const v = D.undoView(PLAN);
  assert.equal(v.step, "S012");
  assert.deepEqual(v.commits.map((c) => c.sha), ["1111111", "2222222"]);
  assert.deepEqual(v.commits[1].files, ["src/a.py", "src/b.py"]);
  assert.deepEqual(v.commits[0].loopFiles, ["loop/PROGRESS.md"]);
  assert.equal(v.blocked, false);
  assert.equal(v.needsForce, false);
  assert.match(v.summary, /^2 commits reverted, newest first; 2 code files restored/);
});

test("undoView: refusals block, warnings need --force, empty plans block", () => {
  const r = D.undoView({ ...PLAN, refusals: [{ n: 2, text: "step S012 is running" }] });
  assert.equal(r.blocked, true);
  assert.deepEqual(r.refusals, ["(2) step S012 is running"]);
  const w = D.undoView({ ...PLAN, warnings: [{ n: 6, text: "S013 changed src/a.py" }], later: [{ step: "S013", files: ["src/a.py"] }] });
  assert.equal(w.blocked, false);
  assert.equal(w.needsForce, true);
  assert.deepEqual(w.later, ["S013: src/a.py"]);
  const e = D.undoView({ step: "S012", commits: [] });
  assert.equal(e.blocked, true);
  assert.deepEqual(D.undoView(null).refusals, ["no commit of this step to revert"]);
  assert.match(D.undoView({ step: "S1", commits: [{ sha: "abcdef12", files: ["x"] }], files: ["x"] }).summary, /^1 commit reverted.*1 code file restored/);
});

test("undoCanSubmit needs the typed step id, and --force when the plan warns", () => {
  const v = D.undoView(PLAN);
  assert.equal(D.undoCanSubmit(v, false, ""), false);
  assert.equal(D.undoCanSubmit(v, false, "S013"), false);
  assert.equal(D.undoCanSubmit(v, false, " S012 "), true);
  const w = D.undoView({ ...PLAN, warnings: [{ n: 7, text: "inserted S012a is done" }] });
  assert.equal(D.undoCanSubmit(w, false, "S012"), false);
  assert.equal(D.undoCanSubmit(w, true, "S012"), true);
  const r = D.undoView({ ...PLAN, refusals: [{ n: 3, text: "dirty" }] });
  assert.equal(D.undoCanSubmit(r, true, "S012"), false);
  assert.equal(D.undoCanSubmit(null, true, "S012"), false);
});

test("schedText: the next scheduled control, a time rule's time in the page zone (S033)", () => {
  assert.equal(D.schedText(null), "");
  assert.equal(D.schedText({ text: "" }), "");
  assert.equal(D.schedText({ text: 5 }), "");
  assert.equal(D.schedText({ kind: "stop-after-step", args: "S003", at: null, text: "stop after S003" }), "next scheduled: stop after S003");
  const ns = { kind: "pause-at", args: "2026-12-06 15:00 GMT+3", at: 1796570000, text: "pause at 2026-12-06 15:00 GMT+3 (+1 more)" };
  assert.equal(D.schedText(ns, (t) => "T" + t), "next scheduled: pause at T1796570000 (+1 more)");
  assert.equal(D.schedText(ns), "next scheduled: pause at 2026-12-06 15:00 GMT+3 (+1 more)");
});

// Schedule panel (FEATURES § 12.6, S035)
const TREE = { programs: [
  { slug: "old", state: "done", phases: [{ steps: [{ id: "S001", title: "a", state: "done" }] }] },
  { slug: "cur", state: "active", phases: [
    { steps: [{ id: "S002", title: "b", state: "done" }, { id: "S003", title: "c", state: "running" }] },
    { steps: [{ id: "S004", title: "d", state: "pending" }, { id: "S005", title: "e", state: "deferred" }] }] },
  { slug: "next", state: "queued", phases: [{ steps: [{ id: "S001", title: "x", state: "pending" }] }] }] };

test("schedSteps: running and pending steps of the active program only", () => {
  assert.deepEqual(D.schedSteps(TREE).map((s) => s.id), ["S003", "S004"]);
  assert.deepEqual(D.schedSteps(null), []);
  const arr = { step_fields: ["id", "state", "name"], programs: [{ slug: "c", state: "active",
    phases: [{ steps: [["S001", "done", "a"], ["S002", "pending", "two"]] }] }] };
  assert.deepEqual(D.schedSteps(arr), [{ id: "S002", title: "two", state: "pending" }]);
  assert.deepEqual(D.schedSteps({ programs: [{ state: "active", phases: [{ steps: [{ id: "x;", state: "pending" }] }] }] }), []);
});

test("schedPrograms: active and queued program slugs", () => {
  assert.deepEqual(D.schedPrograms(TREE), [{ slug: "cur", state: "active" }, { slug: "next", state: "queued" }]);
  assert.deepEqual(D.schedPrograms({}), []);
});

test("schedRequest: every owner choice maps to one action", () => {
  const now = 1800000000;
  assert.deepEqual(D.schedRequest({ what: "pause", when: "now", indefinite: true }, now), { action: "pause", args: { indefinite: true } });
  assert.deepEqual(D.schedRequest({ what: "pause", when: "now", hours: "2" }, now), { action: "pause", args: { hours: "2" } });
  assert.deepEqual(D.schedRequest({ what: "pause", when: "time", at: now + 600 }, now),
    { action: "schedule-add", args: { kind: "pause-at", args: [String(now + 600)], indefinite: true } });
  assert.deepEqual(D.schedRequest({ what: "pause", when: "step", step: "S004", hours: "1.5" }, now),
    { action: "schedule-add", args: { kind: "pause-after-step", args: ["S004"], hours: "1.5" } });
  assert.deepEqual(D.schedRequest({ what: "pause", when: "step", step: "S004", until: now + 7200 }, now),
    { action: "schedule-add", args: { kind: "pause-after-step", args: ["S004"], until: String(now + 7200) } });
  assert.deepEqual(D.schedRequest({ what: "pause", when: "program" }, now), { action: "stop-after-program", args: { program: "current", stay: true } });
  assert.deepEqual(D.schedRequest({ what: "stop", when: "step", step: "S003" }, now),
    { action: "schedule-add", args: { kind: "stop-after-step", args: ["S003"] } });
  assert.deepEqual(D.schedRequest({ what: "resume", when: "now" }, now), { action: "resume", args: {} });
  assert.deepEqual(D.schedRequest({ what: "start", when: "time", at: now + 60 }, now),
    { action: "schedule-add", args: { kind: "start-at", args: [String(now + 60)] } });
  assert.deepEqual(D.schedRequest({ what: "resume", when: "time", at: now + 60 }, now),
    { action: "schedule-add", args: { kind: "resume-at", args: [String(now + 60)] } });
  assert.deepEqual(D.schedRequest({ what: "resume", when: "other", platform: "meta-abc123", target: "S007" }, now),
    { action: "schedule-add", args: { kind: "resume-after", args: ["meta-abc123", "S007"] } });
  assert.deepEqual(D.schedRequest({ what: "resume", when: "other", platform: "p-1", target: "prog-a" }, now).args.args, ["p-1", "prog-a"]);
});

test("schedRequest refuses bad picks with a plain reason", () => {
  const now = 1800000000;
  for (const f of [{ what: "pause", when: "time", at: now - 5 }, { what: "pause", when: "time", at: now + 31 * 86400 },
    { what: "pause", when: "time", at: null }, { what: "pause", when: "step", step: "" }, { what: "pause", when: "step", step: "S1;x" },
    { what: "resume", when: "other", platform: "", target: "S1" }, { what: "resume", when: "other", platform: "p", target: "" },
    { what: "pause", when: "step", step: "S004", hours: "0.1" }, { what: "pause", when: "step", step: "S004", until: now - 1 },
    { what: "stop", when: "time", at: now + 60 }, { what: "rm", when: "now" }, null]) {
    const r = D.schedRequest(f, now);
    assert.equal(typeof r.error, "string", JSON.stringify(f));
    assert.ok(r.error.length > 3);
  }
});

test("schedSummary: one plain sentence per request for the confirm dialog", () => {
  const fmt = (t) => "T" + t;
  assert.equal(D.schedSummary({ action: "schedule-add", args: { kind: "pause-after-step", args: ["S004"], hours: "2" } }, fmt),
    "Pause the runner for 2 h right after step S004 is done.");
  assert.equal(D.schedSummary({ action: "schedule-add", args: { kind: "resume-at", args: ["1800000600"] } }, fmt),
    "Resume or start the runner at T1800000600.");
  assert.equal(D.schedSummary({ action: "schedule-add", args: { kind: "resume-after", args: ["p-1", "S007"] } }, fmt),
    "Resume or start the runner when S007 is done in project p-1.");
  assert.equal(D.schedSummary({ action: "pause", args: { indefinite: true } }, fmt), "Pause the runner now, until released.");
});

test("schedRows: pending first with Cancel, then the 5 newest others", () => {
  const rules = [];
  for (let i = 0; i < 7; i++) rules.push({ id: "r0000000" + i, kind: "pause-at", args: "x", at: 100 + i, state: "fired", result: "paused" });
  rules.push({ id: "rffffffff", kind: "stop-after-step", args: "S004", at: null, state: "pending", note: "lunch" });
  const rows = D.schedRows(rules, (t) => "T" + t);
  assert.equal(rows.length, 6);
  assert.deepEqual(rows[0], { id: "rffffffff", text: "stop after S004 — lunch", state: "pending", cancel: true, result: "" });
  assert.equal(rows[1].id, "r00000006");
  assert.equal(rows[1].text, "pause at T106");
  assert.equal(rows[1].cancel, false);
  assert.equal(rows[1].result, "paused");
  assert.deepEqual(D.schedRows(null), []);
});
