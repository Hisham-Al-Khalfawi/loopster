// Pure-function tests for kit/web/drawer.js (DRAWER.md § 2, § 5 S004): width clamp, stored state, hash, mode.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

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

test("formKeys: a group's keys in catalogue order; Worker also holds the LOOPSTER_SANDBOX* Safety keys (S027)", () => {
  const cat = [
    { key: "LOOPSTER_WORKER_LEAN", group: "Worker" }, { key: "MAX_ITERATIONS", group: "Worker" },
    { key: "LOOPSTER_SANDBOX", group: "Safety" }, { key: "SOFT_LIMIT", group: "Time" },
    { key: "LOOPSTER_SANDBOX_NET", group: "Safety" }, { key: "LOOPSTER_VERIFY", group: "Safety" }, null, { group: "Worker" },
  ];
  assert.deepEqual(D.formKeys(cat, "Worker").map((k) => k.key), ["LOOPSTER_WORKER_LEAN", "LOOPSTER_SANDBOX", "LOOPSTER_SANDBOX_NET"]);
  assert.deepEqual(D.formKeys(cat, "Time").map((k) => k.key), ["SOFT_LIMIT"]);
  assert.deepEqual(D.formKeys(cat, "Safety").map((k) => k.key), ["LOOPSTER_SANDBOX", "LOOPSTER_SANDBOX_NET", "LOOPSTER_VERIFY"]);
  assert.deepEqual(D.formKeys(undefined, "Worker"), []);
});

// Undo step dialog (S034, FEATURES § 4.5): the dry-run plan → rendered lists and the submit rule.
const PLAN = {
  step: "S012", program: "demo", start: "abc",
  commits: [
    { sha: "1111111aaaa", subject: "chore(loopster): handoff S012", files: [], loop_files: ["loopster/PROGRESS.md"] },
    { sha: "2222222bbbb", subject: "feat(x): thing [S012]", files: ["src/a.py", "src/b.py"], loop_files: ["loopster/TASKS.md"] },
  ],
  files: ["src/a.py", "src/b.py"], inserted: [], later: [], refusals: [], warnings: [],
};

test("undoView lists commits newest first with short shas, files and a summary", () => {
  const v = D.undoView(PLAN);
  assert.equal(v.step, "S012");
  assert.deepEqual(v.commits.map((c) => c.sha), ["1111111", "2222222"]);
  assert.deepEqual(v.commits[1].files, ["src/a.py", "src/b.py"]);
  assert.deepEqual(v.commits[0].loopFiles, ["loopster/PROGRESS.md"]);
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

test("scheduled retry-now, resolve and skip: request, refusals, summary, rows and next (S023b)", () => {
  const now = 1800000000, at = now + 600, fmt = (t) => "T" + t;
  assert.deepEqual(D.schedRequest({ what: "skip", when: "time", at, step: "S004", reason: " probe broken ", note: "lunch" }, now),
    { action: "schedule-add", args: { kind: "skip", args: [String(at)], step: "S004", reason: "probe broken", note: "lunch" } });
  assert.deepEqual(D.schedRequest({ what: "resolve", when: "time", at, step: "S004", reason: "" }, now),
    { action: "schedule-add", args: { kind: "resolve", args: [String(at)], step: "S004" } });
  assert.deepEqual(D.schedRequest({ what: "retry-now", when: "time", at, step: "" }, now),
    { action: "schedule-add", args: { kind: "retry-now", args: [String(at)] } });
  assert.deepEqual(D.schedRequest({ what: "retry-now", when: "time", at, step: "S004" }, now).args.step, "S004");
  for (const f of [{ what: "skip", when: "time", at, step: "S004", reason: "" }, { what: "skip", when: "time", at, step: "", reason: "x" },
    { what: "resolve", when: "time", at, step: "" }, { what: "resolve", when: "time", at, step: "S0;4" },
    { what: "skip", when: "time", at, step: "S004", reason: "x".repeat(201) }, { what: "skip", when: "step", step: "S004", reason: "x" },
    { what: "resolve", when: "time", at: now - 1, step: "S004" }]) {
    const r = D.schedRequest(f, now);
    assert.equal(typeof r.error, "string", JSON.stringify(f));
  }
  const sum = (args) => D.schedSummary({ action: "schedule-add", args }, fmt);
  assert.equal(sum({ kind: "retry-now", args: [String(at)], step: "S004" }), "At T" + at + ", check blocked step S004 again (retry now).");
  assert.equal(sum({ kind: "retry-now", args: [String(at)] }), "At T" + at + ", check every blocked step again and end the current wait (retry now).");
  assert.equal(sum({ kind: "resolve", args: [String(at)], step: "S004" }), "At T" + at + ", mark blocked step S004 resolved: it runs next without a check.");
  assert.equal(sum({ kind: "skip", args: [String(at)], step: "S004", reason: "probe broken" }),
    "At T" + at + ", set step S004 aside (skip): the steps that do not depend on it run first. Reason: probe broken.");
  const rows = D.schedRows([{ id: "r00000001", kind: "skip", args: "S004 at x", step: "S004", reason: "probe broken", at, state: "pending", note: "n" },
    { id: "r00000002", kind: "retry-now", args: "at x", step: null, at, state: "failed", result: "failed: nothing to retry" }], fmt);
  assert.deepEqual(rows.map((r) => r.text), ["skip S004 at T" + at + " (probe broken) — n", "retry now at T" + at]);
  assert.equal(rows[1].result, "failed: nothing to retry");
  assert.equal(D.schedText({ kind: "skip", args: "2026-12-06 14:00 GMT+3", at, text: "skip S004 at 2026-12-06 14:00 GMT+3" }, fmt),
    "next scheduled: skip S004 at T" + at);
});

// ---------- problems (FEATURES § 14.8, S018) ----------
const PB = [
  { id: "blocked:S010", kind: "blocked", label: "Blocked", severity: "red", step: "S010", title: "Bash runner, return and waiting: re-check blocked steps after every finished step",
    since: 1000, reason: "probe exited 2", now: "runs the steps that do not depend on it (now: S012)", held_up: ["S011", "S014"],
    actions: ["retry-now", "resolve", "defer", "note"], detail: { parked: { ref: "loopster/parked/S010", files: ["a", "b"] } } },
  { id: "deferred:S005", kind: "deferred", label: "Deferred", severity: "amber", step: "S005", title: "Five", since: 2000, reason: "no db",
    now: "goes on without it", held_up: ["S014"], actions: ["undefer", "note"] },
  { id: "escalation:S012", kind: "escalation", label: "Escalated", severity: "info", step: "S012", title: "Twelve", since: 3000, reason: "x", now: "y", held_up: [], actions: ["note"] },
];

test("problemsAlarming keeps red and amber; problemsKey is the sorted id set", () => {
  assert.deepEqual(D.problemsAlarming(PB).map((p) => p.id), ["blocked:S010", "deferred:S005"]);
  assert.equal(D.problemsKey(PB), "blocked:S010|deferred:S005");
  assert.equal(D.problemsKey([PB[1], PB[0], PB[2]]), "blocked:S010|deferred:S005");
  assert.deepEqual(D.problemsAlarming(null), []);
  assert.deepEqual(D.problemsAlarming([null, 3, { kind: "x" }]), []);
});

test("bannerView: severity, one line per problem (60-char title), at most 3 then 'and n more', hide key", () => {
  assert.equal(D.bannerView([PB[2]], { age: () => "1m" }), null);
  const v = D.bannerView(PB, { age: (s) => (s === 1000 ? "25m" : "5m") });
  assert.equal(v.severity, "red");
  assert.equal(v.lines.length, 2);
  assert.equal(v.lines[0].id, "blocked:S010");
  assert.equal(v.lines[0].text, "Blocked · S010 " + PB[0].title.slice(0, 59) + "… · 25m · runs the steps that do not depend on it (now: S012)");
  assert.equal(v.lines[1].text, "Deferred · S005 Five · 5m · goes on without it");
  assert.equal(v.more, 0);
  assert.equal(v.collapsed, false);
  assert.equal(v.summary, "2 problems");
  assert.equal(D.bannerView(PB, { hidden: v.key }).collapsed, true);
  assert.equal(D.bannerView(PB, { hidden: "blocked:S010" }).collapsed, false);
  const many = [1, 2, 3, 4, 5].map((i) => ({ id: "killed:S" + i, kind: "killed", label: "Killed", severity: "amber", step: "S" + i, since: i }));
  const m = D.bannerView(many, {});
  assert.equal(m.severity, "amber");
  assert.equal(m.lines.length, 3);
  assert.equal(m.more, 2);
  assert.equal(D.bannerView([many[0]], {}).summary, "1 problem");
  assert.equal(D.bannerView([{ id: "connection:-", kind: "connection", label: "Connection lost", severity: "red", step: null, now: "waits" }], {}).lines[0].text,
    "Connection lost · waits");
});

test("bannerView: owner action and sign-in lines carry the action and the command to run (OWNER-UX § 6d.3)", () => {
  const oa = { id: "blocked:S007", kind: "blocked", label: "Blocked", severity: "red", step: "S007", title: "Seven",
    action: "install bubblewrap", command: "loopster controls request retry-now --step S007" };
  const si = { id: "signin:-", kind: "signin", label: "Sign-in expiring", severity: "red", step: null,
    action: "Claude Code sign-in expires 2026-12-09 10:00 UTC (in 2 days); renew it before then", command: "claude setup-token" };
  const v = D.bannerView([oa, si], {});
  assert.equal(v.lines[0].text, "Owner action · S007 Seven · install bubblewrap");
  assert.equal(v.lines[0].command, "loopster controls request retry-now --step S007");
  assert.equal(v.lines[1].text, "Sign-in expiring · Claude Code sign-in expires 2026-12-09 10:00 UTC (in 2 days); renew it before then");
  assert.equal(v.lines[1].command, "claude setup-token");
  assert.equal(D.bannerView(PB, {}).lines[0].command, null);
});

test("stepBadges: at most 2 per step, most severe first, every label in the tip; held up; skip ahead", () => {
  const b = D.stepBadges(PB, { skipAhead: { S012: ["S010"] } });
  assert.deepEqual(b.S010.badges.map((x) => [x.text, x.cls]), [["blocked", "pb-red"], ["parked", "pb-red-outline"]]);
  assert.match(b.S010.tip, /blocked: probe exited 2/);
  assert.deepEqual(b.S011.badges.map((x) => x.text), ["held up"]);
  assert.equal(b.S011.badges[0].tip, "held up by S010");
  assert.equal(b.S014.badges[0].tip, "held up by S010, S005");
  assert.deepEqual(b.S005.badges.map((x) => [x.text, x.cls]), [["deferred", "pb-grey"]]);
  assert.equal(b.S005.badges[0].tip, "no db");
  // S012: escalated (info) + skip ahead (blue): both shown, skip ahead tip names the blocked step
  assert.deepEqual(b.S012.badges.map((x) => x.text).sort(), ["escalated", "skip ahead"]);
  const three = D.stepBadges([
    { id: "env_fault:S3", kind: "env_fault", severity: "red", step: "S3", reason: "db down" },
    { id: "killed:S3", kind: "killed", severity: "amber", step: "S3", reason: "cap" },
    { id: "escalation:S3", kind: "escalation", severity: "info", step: "S3", reason: "r" }], {});
  assert.deepEqual(three.S3.badges.map((x) => x.text), ["env fault", "killed"]);
  assert.match(three.S3.tip, /escalated/);
  // a blocked step is not also "held up"
  const hb = D.stepBadges([PB[0], { id: "blocked:S011", kind: "blocked", severity: "red", step: "S011", held_up: [] }], {});
  assert.deepEqual(hb.S011.badges.map((x) => x.text), ["blocked"]);
});

test("problemActions maps known verbs to button labels and permissions; heldList cuts at 8", () => {
  assert.deepEqual(D.problemActions(["retry-now", "resolve", "skip", "defer", "undefer", "note", "bogus"]).map((a) => [a.verb, a.label, a.perm]), [
    ["retry-now", "Retry now", "request.retry-now"], ["resolve", "Mark resolved", "request.resolve"], ["skip", "Set aside (skip)", "request.skip"],
    ["defer", "Defer", "request.defer"], ["undefer", "Un-defer", "request.undefer"], ["note", "Add note", "request.note"]]);
  assert.deepEqual(D.problemActions(null), []);
  const ids = Array.from({ length: 11 }, (_, i) => "S" + i);
  assert.deepEqual(D.heldList(ids), { shown: ids.slice(0, 8), more: 3 });
  assert.deepEqual(D.heldList(null), { shown: [], more: 0 });
});

test("problemSource names where a reason came from; problemsSig changes with since, reason and next check", () => {
  assert.equal(D.problemSource({ reason_source: "progress" }), "from PROGRESS.md");
  assert.equal(D.problemSource({ reason_source: "log" }), "from loopster.log");
  assert.equal(D.problemSource({ reason_source: "blocked.json", detail: { block_kind: "probe" } }), "from the probe");
  assert.equal(D.problemSource({ reason_source: "owner" }), "from the owner");
  assert.equal(D.problemSource({}), "");
  const a = D.problemsSig(PB);
  assert.equal(D.problemsSig(PB.map((p) => Object.assign({}, p))), a);
  assert.notEqual(D.problemsSig([Object.assign({}, PB[0], { next_check: 5 })].concat(PB.slice(1))), a);
  assert.equal(D.problemsSig(null), "");
});

// OWNER-UX § 6k.4 5–6 (4.5 S009w): the drawer keeps the actions; the settings panels render in the Settings tabs.
test("layout: drawer panels are actions only, settings go to their tab", () => {
  assert.deepEqual(D.layout("drawer").panels, ["runner", "form-Parallel", "questions", "schedule", "tasks", "requests", "overrides"]);
  assert.deepEqual(D.layout("drawer").forms, ["Parallel"]); // 4.13: how many steps run at once, beside the runner
  // 4.5 S009x: browser alerts, outside channels and the Notifications form group share the Notifications tab
  assert.deepEqual(D.layout("notifications").panels, ["alerts", "notify", "form-Notifications"]);
  assert.deepEqual(D.layout("notifications").forms, ["Notifications"]);
  for (const p of ["alerts", "notify", "form-Notifications"]) assert.equal(D.panelPlace(p), "notifications", p);
  assert.deepEqual(D.layout("project").forms, ["Time", "Models", "Budget", "Retries", "Worker", "Runner"]);
  assert.deepEqual(D.layout("project").panels, ["form-Time", "form-Models", "form-Budget", "form-Retries", "form-Worker", "form-Runner", "presets", "history", "all"]);
  assert.deepEqual(D.layout("warnings").forms, ["Warnings"]);
  assert.deepEqual(D.layout("warnings").panels, ["warn-level", "form-Warnings"]);
  assert.deepEqual(D.layout("machine").panels, ["policy"]);
  assert.deepEqual(D.layout("access").panels, ["access-lock", "token", "tokens"]);
  assert.equal(D.layout("nowhere"), null);
  for (const p of ["policy", "token", "tokens", "presets", "history", "all", "form-Time", "form-Models"])
    assert.notEqual(D.panelPlace(p), "drawer", p);
  for (const p of ["runner", "schedule", "tasks", "requests", "overrides"]) assert.equal(D.panelPlace(p), "drawer", p);
  assert.equal(D.panelPlace("policy"), "machine");
  assert.equal(D.panelPlace("tokens"), "access");
  assert.equal(D.panelPlace("form-Warnings"), "warnings");
  assert.equal(D.panelPlace("nope"), null);
});

test("layout: an old kit's gated panels split between the drawer (actions) and This project (settings)", () => {
  const ids = (w) => D.gatedPanels(w).map((g) => g[0]);
  assert.deepEqual(ids("drawer"), ["overrides", "tasks", "requests"]);
  assert.deepEqual(ids("project"), ["form-Time", "form-Models", "form-Budget", "form-Retries", "form-Worker", "form-Runner", "presets", "history"]);
  assert.deepEqual(ids("machine"), []);
  for (const g of D.gatedPanels("project")) assert.ok(typeof g[1] === "string" && g[1].length > 0, g[0]);
});

// ---------- stage gates (OWNER-UX § 6.7, 4.7 S003) ----------
const GATE = { step: "S020", section: "T2 — Storage", status: "open", strategy: "wait-then-default", default_at: 1000 + 15120,
  seconds_left: 15120, holds: ["S021", "S022"], answers: { Q2: { value: "Yes", by: "cli:me", source: "cli" } },
  questions: [{ id: "Q1", text: "Which database?", options: ["PostgreSQL", "SQLite", "Keep files"], recommended: 1, affects: ["S021"] },
    { id: "Q2", text: "Keep the old format?", options: ["Yes", "No"], recommended: 0, affects: ["S024"] }] };
test("gateView: recommended option first, answers, time left counted from default_at", () => {
  const v = D.gateView(GATE, 1000);
  assert.equal(v.step, "S020");
  assert.equal(v.leftText, "4 h 12 min");
  assert.deepEqual(v.questions[0].options.map((o) => [o.n, o.text, o.recommended]), [[2, "SQLite", true], [1, "PostgreSQL", false], [3, "Keep files", false]]);
  assert.equal(v.questions[1].answer.value, "Yes");
  assert.equal(v.unanswered, 1);
  assert.equal(D.gateView(GATE, 1000 + 15120 - 30).leftText, "under a minute");
  assert.equal(D.gateView(Object.assign({}, GATE, { status: "answered" }), 1000), null);
  assert.equal(D.gateView(Object.assign({}, GATE, { status: "upcoming", default_at: null }), 1000).left, null);
  assert.equal(D.gateView(null), null);
});
test("gateRequest: option numbers, other text, all or nothing", () => {
  assert.deepEqual(D.gateRequest("S020", { Q1: { n: 2 } }, ["Q1"]), { step: "S020", answers: { Q1: "2" } });
  assert.deepEqual(D.gateRequest("S020", { Q1: { other: "  DuckDB  local " }, Q2: { n: 1 } }, ["Q1", "Q2"]),
    { step: "S020", answers: { Q1: "DuckDB local", Q2: "1" }, other: ["Q1"] });
  assert.equal(D.gateRequest("S020", { Q1: { n: 2 } }, ["Q1", "Q2"]), null);
  assert.equal(D.gateRequest("S020", { Q1: { other: "   " } }, ["Q1"]), null);
  assert.equal(D.gateRequest("S020", {}, []), null);
});
test("stepBadges: a gate gets 'questions', the steps it holds 'held'; problemActions: answer", () => {
  const b = D.stepBadges([{ id: "gate:S020", kind: "gate", step: "S020", reason: "2 questions to answer", held_up: ["S021"] }]);
  assert.equal(b.S020.badges[0].text, "questions");
  assert.equal(b.S021.badges[0].text, "held");
  assert.equal(b.S020.badges[0].tip, "2 questions to answer");
  const t = D.stepBadges([{ id: "gate:S020", kind: "gate", step: "S020", reason: "2 questions to answer", held_up: ["S021"],
    detail: { seconds_left: 15120 } }]);
  assert.equal(t.S020.badges[0].tip, "2 questions to answer · recommended answers taken in 4 h 12 min");
  assert.equal(t.S021.badges[0].tip, "waits for the answers at stage gate S020 · recommended answers taken in 4 h 12 min");
  assert.deepEqual(D.problemActions(["answer"]), [{ verb: "answer", label: "Answer…", perm: "request.gate-answer" }]);
});

test("stepBadges: a step set aside for an owner action shows 'owner action' with the action (4.7 S005)", () => {
  const b = D.stepBadges([{ id: "blocked:S030", kind: "blocked", severity: "red", step: "S030", reason: "owner:install bubblewrap",
    held_up: ["S031"], detail: { block_kind: "owner_action", owner_action: "install bubblewrap", parked: { ref: "loopster/parked/S030" } } }]);
  assert.equal(b.S030.badges[0].text, "owner action");
  assert.equal(b.S030.badges[0].tip, "waits for the owner: install bubblewrap");
  assert.equal(b.S030.badges[1].text, "parked");
  assert.equal(b.S031.badges[0].text, "held up");
});

// OWNER-UX § 6n (4.7 S008): the amber "tests reduced" note of the Settings form and the drawer.
test("testsReduced names a fast or off level, null otherwise", () => {
  assert.equal(D.testsReduced({}), null);
  assert.equal(D.testsReduced({ LOOPSTER_TESTS: { value: "smart" }, LOOPSTER_TESTS_AT_REVIEW: { value: "full" } }), null);
  assert.equal(D.testsReduced({ LOOPSTER_TESTS: { value: "full" } }), null);
  assert.equal(D.testsReduced({ LOOPSTER_TESTS: { value: "fast" } }),
    "tests reduced: fast (LOOPSTER_TESTS; review and release steps: full)");
  assert.equal(D.testsReduced({ LOOPSTER_TESTS: { value: "off" }, LOOPSTER_TESTS_AT_REVIEW: { value: "off" } }),
    "tests reduced: off (LOOPSTER_TESTS; review and release steps: off)");
  assert.equal(D.testsReduced({ LOOPSTER_TESTS: { value: "smart" }, LOOPSTER_TESTS_AT_REVIEW: { value: "off" } }),
    "tests reduced: off at review and release steps (LOOPSTER_TESTS_AT_REVIEW)");
  assert.equal(D.testsReduced({ LOOPSTER_TESTS: "fast" }), "tests reduced: fast (LOOPSTER_TESTS; review and release steps: full)");
});

test("stepBadges: a looping step (FEATURES § 18.3, 4.7 S018)", () => {
  const b = D.stepBadges([{ id: "looping:S004", kind: "looping", severity: "amber", step: "S004",
    reason: "repeat: pytest, 4 times after 1 redirect", held_up: [] }]);
  assert.deepEqual(b.S004.badges.map((x) => [x.text, x.cls]), [["looping", "pb-amber"]]);
  assert.match(b.S004.tip, /repeat: pytest, 4 times after 1 redirect/);
});

// FEATURES § 21.3–21.4 (4.8 S024): ⚙ Settings › Tiers and vendors
test("layout: the Tiers and vendors tab holds the tier map and the vendor keys", () => {
  assert.deepEqual(D.layout("tiers").panels, ["tiers", "form-Vendors"]);
  assert.deepEqual(D.layout("tiers").forms, ["Vendors"]);
  assert.equal(D.panelPlace("tiers"), "tiers");
  assert.equal(D.panelPlace("form-Vendors"), "tiers");
  const cat = [{ key: "LOOPSTER_PARALLEL", group: "Throughput" }, { key: "LOOPSTER_VENDOR_POLICY", group: "Throughput" },
    { key: "LOOPSTER_RUNG_TRIAL_VENDORS", group: "Throughput" }, { key: "SOFT_LIMIT", group: "Time" }];
  assert.deepEqual(D.formKeys(cat, "Vendors").map((k) => k.key), ["LOOPSTER_VENDOR_POLICY", "LOOPSTER_RUNG_TRIAL_VENDORS"]);
  assert.deepEqual(D.formKeys(cat, "Parallel").map((k) => k.key), ["LOOPSTER_PARALLEL"]);
  assert.equal(D.panelPlace("form-Parallel"), "drawer");
});

test("tierRows: candidates in order with their state, source and the edit text", () => {
  const view = { tiers: [
    { tier: "t4", custom: true, default: ["opus-medium"], candidates: [
      { rung: "opus-medium", agent: "claude", installed: true, usable: true, reason: "" },
      { rung: "codex:gpt-6.2-sol-medium", agent: "codex", installed: false, usable: false, reason: "codex not found on PATH" },
      { rung: "gemini:pro-high", agent: "gemini", installed: true, usable: false, reason: "usage limit" }] },
    { tier: "t2", custom: false, default: ["sonnet-medium"], candidates: [
      { rung: "codex:x-low", agent: "codex", installed: false, usable: false, reason: "" }] }] };
  const rows = D.tierRows(view);
  assert.deepEqual(rows.map((r) => r.tier), ["t4", "t2"]);
  assert.deepEqual(rows[0].candidates.map((c) => c.state), ["ok", "missing", "off"]);
  assert.equal(rows[0].text, "claude:opus-medium codex:gpt-6.2-sol-medium gemini:pro-high");
  assert.equal(rows[0].source, "tiers.conf");
  assert.equal(rows[0].none, false);
  assert.equal(rows[1].source, "default");
  assert.equal(rows[1].none, true);
  assert.deepEqual(D.tierRows(null), []);
  assert.deepEqual(D.tierRows({ tiers: [null, { tier: 3 }] }), []);
});

test("tierRequest: the POST body, or why the text is refused", () => {
  assert.deepEqual(D.tierRequest("t4", "  claude:opus-medium   codex:gpt-6.2-sol-medium "),
    { op: "tiers", verb: "set", tier: "t4", candidates: ["claude:opus-medium", "codex:gpt-6.2-sol-medium"] });
  assert.ok(D.tierRequest("t7", "claude:opus-high").error);
  assert.ok(D.tierRequest("t4", "").error);
  assert.ok(D.tierRequest("t4", "a:b ".repeat(7)).error);
  assert.ok(D.tierRequest("t4", "claude:opus-max").error);
  assert.ok(D.tierRequest("t4", "-rf").error);
});

// 4.13: how many steps run at once — automatic or a number
test("autoNumber: the two halves of an automatic-or-number setting", () => {
  assert.deepEqual(D.autoNumber("auto"), { auto: true, n: "" });
  assert.deepEqual(D.autoNumber(" AUTO "), { auto: true, n: "" });
  assert.deepEqual(D.autoNumber("6"), { auto: false, n: "6" });
  assert.deepEqual(D.autoNumber(""), { auto: false, n: "" });
  assert.deepEqual(D.autoNumber(undefined), { auto: false, n: "" });
});

test("decimalIn: an empty box is the default, else a number in range with one decimal", () => {
  assert.equal(D.decimalIn("", 1, 512), null);
  assert.equal(D.decimalIn("  ", 1, 512), null);
  assert.equal(D.decimalIn("4", 1, 512), 4);
  assert.equal(D.decimalIn("2.5", 1, 512), 2.5);
  for (const bad of ["0.9", "513", "2.55", "x", "-1", "1e2", "2,5"]) assert.ok(Number.isNaN(D.decimalIn(bad, 1, 512)), bad);
});

test("capacityPolicy: the two levels of the machine policy card, in use or default", () => {
  const rows = D.capacityPolicy({ keep_free_memory_gb: 4 });
  assert.deepEqual(rows.map((r) => [r.key, r.value, r.text]), [
    ["keep_free_memory_gb", "4", "4 GB"],
    ["start_max_load_per_cpu", "", "1.25 (default)"]]);
  assert.equal(D.capacityPolicy(null)[0].text, "20 % of the memory, 1 to 8 GB (default)");
  const py = readFileSync(new URL("../../controls.py", import.meta.url), "utf8");
  for (const r of rows) { // label and range as in kit/controls.py CAPACITY_LEVELS
    const m = new RegExp('"' + r.key + '": \\("([^"]+)", [^,]+, ([0-9.]+), ([0-9.]+)\\)').exec(py);
    assert.deepEqual([r.label, r.lo, r.hi], [m[1], Number(m[2]), Number(m[3])]);
  }
});

test("app.js: the two choices, the project page lines and the policy rows are wired", () => {
  const app = readFileSync(new URL("../app.js", import.meta.url), "utf8");
  assert.match(app, /t === "auto_int"/);
  assert.match(app, /capacity_lines/);
  assert.match(app, /LD\.capacityPolicy\(/);
});
