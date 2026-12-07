// Pure-function tests for kit/web/explain.js (OWNER-UX § 4, 4.4 S003): every chart's caption, "How to read"
// and "Right now" text; the text follows the view (scope, zoom, zone, clock, hidden chips, hidden series)
// and the Explanations level; the empty data case never says NaN or undefined.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const X = require("../explain.js");
const C = require("../charts.js");

const at = (s) => Date.parse(s) / 1000;
const NOW = at("2026-12-06T12:00:00Z");
const view = (o) => Object.assign({ project: "acme-shop", scope: { level: "build" }, zoom: null, series: null, tz: 0, clock: "24",
  level: "full", hidden: [], now: NOW }, o || {});
const bad = /NaN|undefined|null|\[object/;

// Timeline data as /api/timeline gives it: two phases, a retry, a running attempt, two parallel workers, waits
const TL = { key: "build", now: NOW, lanes: [{ key: "a", name: "4.3-look" }, { key: "b", name: "4.4-layout" }],
  attempts: [[0, NOW - 4 * 3600, NOW - 3 * 3600, "opus-high", "done", 1, "S001"],
    [1, NOW - 2 * 3600, NOW - 5400, "sonnet-high", "incomplete", 1, "S002", "w1"],
    [1, NOW - 5400, NOW - 3600, "opus-high", "done", 2, "S002", "w1"],
    [1, NOW - 1800, null, "opus-medium", "running", 1, "S003", "w2"]],
  waits: [{ from: NOW - 3 * 3600, to: NOW - 2 * 3600, kind: "usage_wait" }, { from: NOW - 900, to: NOW - 600, kind: "env_fault" }], workers: ["w1", "w2"] };

// one empty and one typical data set per chart
const CASES = {
  "pg": [{ series: [] }, { series: [{ name: "4.3-look", last: 100, finish: null }, { name: "4.4-layout", last: 20, finish: NOW + 7200 }], fmt: (v) => v + " %" }],
  "ov-burndown": [{ total: 0 }, { total: 12, done: 3, finish: NOW + 3600 }],
  "ov-burnup": [{}, { steps: 25, time: 31.4, total: 12 }],
  "ov-completion": [{ rows: [] }, { rows: [{ slug: "4.4-layout", state: "active", done: 2, left: 11, deferred: 0 }, { slug: "4.3-look", done: 9, left: 0, deferred: 1 }, { slug: "4.2-deps", done: 8, left: 0, deferred: 0 }] }],
  "det-done": [{ points: [] }, { points: [{ secs: 600, est_secs: 900, rung: "opus-high" }, { secs: 1200, est_secs: 600, rung: "sonnet-medium" }, { secs: 300, est_secs: 600, rung: "opus-high" }] }],
  "det-avg": [{ rows: [], phase: "4.4-layout" }, { rows: [{ name: "T1", mean_secs: 900, mean_est_secs: 600 }, { name: "T2", mean_secs: 300, mean_est_secs: 600 }] }],
  "det-remaining": [{ steps: 0 }, { steps: 9, expected_secs: 7200, expected_tokens: 2.5e7, pace: 1.2, finish: NOW + 6000 }],
  "det-current": [{}, { id: "S003", secs: 480, est_secs: 780, tokens: 1.2e6, est_tokens: 3.2e6 }],
  "ov-pace-time": [{ points: [] }, { points: [[NOW - 7200, 0.9], [NOW - 3600, 1.0], [NOW - 600, 1.18]] }],
  "ov-pace": [{ rows: [] }, { rows: [{ slug: "4.2-deps", pace: 1.4 }, { slug: "4.3-look", pace: 0.7 }] }],
  "ov-phases": [{ rows: [] }, { rows: [{ name: "T1", n: 3, expected_secs: 1800, actual_secs: 2700 }, { name: "T2", n: 1, expected_secs: 600, actual_secs: 300 }] }],
  // Tokens and usage, Models, Quality (S004)
  "det-tokens": [{ plan: {}, cum: [] }, { plan: { seven_day: { used_percentage: 41.6, resets_at: NOW + 86400 }, five_hour: { used_percentage: 12 } },
    cum: [[NOW - 7200, 1e6, 2e6], [NOW - 3600, 3e6, 4e6]], last_hour: 9e5, day_rate: 6e5 }],
  "ov-tokens-hour": [{ rows: [] }, { rows: [[NOW - 7200, 2e5], [NOW - 3600, 8e5], [NOW, 0]] }],
  "ov-cost": [{ rows: [] }, { rows: [{ rung: "opus-high", cost: 30, steps: 4 }, { rung: "sonnet-medium", cost: 10, steps: 9 }] }],
  "det-providers": [{ rows: [] }, { by: "provider", unit: "day", tz: 0, buckets: [NOW - 86400, NOW], series: [{ name: "claude", values: [2e6, 1e6], total: 3e6 }, { name: "openai", values: [0, 1e6], total: 1e6 }],
    rows: [{ name: "Anthropic", attempts: 6, finished: 4, counted: 5 }, { name: "OpenAI", attempts: 2, finished: 1, counted: 2 }] }],
  "det-models": [{ rows: [] }, { by: "model", unit: "day", buckets: [], series: [], rows: [{ name: "claude · opus · high", attempts: 3, finished: 3, counted: 3 }] }],
  "det-people": [{ rows: [] }, { by: "person", unit: "day", buckets: [], series: [], rows: [{ name: "alice", attempts: 4, finished: 2, counted: 4 }, { name: "bob", attempts: 1, finished: 1, counted: 1 }] }],
  "det-rungs": [{ rows: [] }, { rows: [{ rung: "opus-high", attempts: 4, secs: 3600, tokens: 9e6, cost: 30 }, { rung: "sonnet-medium", attempts: 9, secs: 1200, tokens: 4e6, cost: 10 }] }],
  "ov-mix": [{ rows: [] }, { rows: [{ rung: "opus-high", steps: 4, tokens: 9e6 }, { rung: "sonnet-medium", steps: 12, tokens: 3e6 }] }],
  "ov-mix-time": [{ hours: [], rungs: {} }, { hours: [NOW - 7200, NOW - 3600, NOW], rungs: { "opus-high": [1e5, 3e5, 0], "sonnet-medium": [1e5, 1e5, 0] } }],
  "det-quality": [{ rows: [] }, { rows: [{ rung: "opus-high", done: 8, retry_rate: 12.5, critical_per_10: 0, important_per_10: 1.25 }, { rung: "sonnet-medium", done: 5, retry_rate: 0, critical_per_10: 2, important_per_10: 2 }] }],
  "det-trial": [{ rows: [] }, { rows: [{ arm: "A", done: 6, retry_rate: 10, defects_per_10: 1, median_tokens: 2e6, median_cost: 1.2 }, { arm: "B", done: 5, retry_rate: 20, defects_per_10: 0.5, median_tokens: 3e6, median_cost: 1.8 }] }],
  "det-verify": [{ rows: [] }, { rows: [{ rung: "opus-high", passed: 7, reopened: 1, unchecked: 0 }, { rung: "sonnet-medium", passed: 3, reopened: 2, unchecked: 1 }] }],
  // Timeline and Activity (S005)
  "timeline": [{ lanes: [], attempts: [], waits: [] }, TL],
  "activity": [{ cells: [] }, { cells: [[at("2026-12-05T00:00:00Z"), 9, 2], [at("2026-12-05T00:00:00Z"), 22, 1], [at("2026-12-06T00:00:00Z"), 9, 3]], days: 28 }]
};

test("every chart on the page (each slot of every group, plus Timeline and Activity) has a caption, How to read and Right now", () => {
  const groups = C.CHART_GROUPS;
  assert.equal(groups.length, 7);
  // a group without slots is one chart itself (Timeline, Activity): its texts are keyed by the group id
  const slots = groups.flatMap((g) => (g.slots.length ? g.slots : [g.id]));
  assert.ok(slots.length >= 22);
  assert.ok(slots.includes("timeline") && slots.includes("activity"));
  for (const s of slots) {
    const t = X.CHART_TEXT[s];
    assert.ok(t, "texts for " + s);
    assert.ok(typeof t.caption === "string" && t.caption.length > 10, s);
    assert.ok(Array.isArray(t.howToRead) && t.howToRead.length >= 2, s);
    assert.equal(typeof t.rightNow, "function", s);
    assert.ok(CASES[s], "test cases for " + s);
  }
});

for (const [slot, [empty, typical]] of Object.entries(CASES)) {
  test(slot + ": empty data says what is missing, typical data gives a reading", () => {
    for (const d of [undefined, null, empty]) {
      const s = X.CHART_TEXT[slot].rightNow(view(), d);
      assert.ok(typeof s === "string" && s.length > 10, slot + " empty: " + s);
      assert.doesNotMatch(s, bad, slot + " empty: " + s);
    }
    const s = X.CHART_TEXT[slot].rightNow(view(), typical);
    assert.doesNotMatch(s, bad, slot + ": " + s);
    assert.notEqual(s, X.CHART_TEXT[slot].rightNow(view(), empty), slot + " typical differs from empty");
  });
}

test("typical readings name the facts on screen", () => {
  const r = (slot, v) => X.CHART_TEXT[slot].rightNow(view(v), CASES[slot][1]);
  assert.match(r("ov-burndown"), /^9 of 12 steps left; at the current pace the last one finishes 13:00\.$/);
  assert.match(r("ov-burnup"), /^25 % of the steps done and 31 % of the expected time \(12 steps written so far\)\.$/);
  assert.match(r("ov-completion"), /^1 of 3 phases complete; 4\.4-layout is running with 11 steps left; 1 step deferred\.$/);
  assert.match(r("det-done"), /3 done steps: 1 took longer than expected/);
  assert.match(r("det-done"), /fastest rung .* opus · high at 1\.67×/);
  assert.match(r("det-avg"), /furthest over: T1 at 15m against 10m expected/);
  assert.match(r("det-remaining"), /9 steps left, about 2h of expected work; at the build's pace of 1\.20× that is about 1h 40m, finishing 13:40, 25\.0M tokens/);
  assert.match(r("det-current"), /S003 has run 8m of 13m expected \(62 %\); 1\.2M tokens of 3\.2M expected so far/);
  assert.match(r("ov-pace-time"), /Pace now is 1\.18× — faster than expected; up from 0\.90× at 10:00/);
  assert.match(r("ov-pace"), /1 of 2 phases faster or on pace; slowest is 4\.3-look at 0\.70×/);
  assert.match(r("ov-phases"), /Biggest overrun: T1, 45m actual against 30m expected/);
  assert.match(r("pg"), /4\.3-look is furthest at 100 %; the last projected finish is 4\.4-layout at 14:00/);
});

test("Tokens, Models and Quality readings name the facts on screen", () => {
  const r = (slot, v) => X.CHART_TEXT[slot].rightNow(view(v), CASES[slot][1]);
  assert.match(r("det-tokens"), /^42 % of the week used \(resets Mon 12:00\); 12 % of the 5-hour window used; 3\.0M tokens used by done steps against 4\.0M expected \(75 %\); 900k in the last hour against a 24-hour average of 600k\/h\.$/);
  assert.match(r("ov-tokens-hour"), /^1\.0M tokens in 48 hours over 2 busy hours; peak 800k in the hour ending 11:00\.$/);
  assert.match(r("ov-cost"), /^\$40\.00 cost-equivalent over 2 rungs; opus · high is the largest share at 75 % \(\$30\.00\)\.$/);
  assert.match(r("det-rungs"), /^2 rungs; opus · high took the most time, 1h \(75 %\); opus · high used the most tokens, 9\.0M, and the most cost-equivalent is opus · high at \$30\.00\.$/);
  assert.match(r("ov-mix"), /^sonnet · medium finished 75 % of 16 done steps; opus · high has the largest token share at 75 %\.$/);
  assert.match(r("ov-mix-time"), /^600k tokens in 48 hours; opus · high used the most \(67 %\); in the latest busy hour \(11:00\) it was opus · high\.$/);
  assert.match(r("det-quality"), /^1 of 2 rungs needed retries; highest retry rate is opus · high at 12\.5 %; most defects: sonnet · medium with 4\.0 per 10 done steps \(1 rung with critical ones\)\.$/);
  assert.match(r("det-trial"), /^2 arms compared over 11 done steps; arm “A” is lowest on 3 of 4 measures \(lowest retry rate: “A”, defects: “B”, tokens per step: “A”, cost per step: “A”\)\.$/);
  assert.match(r("det-verify"), /^14 verified attempts: 10 passed, 3 reopened, 1 unchecked; most reopened: sonnet · medium at 40 % of its checked attempts\.$/);
});

test("Tokens, Models and Quality texts adapt to zoom, zone, hidden tokens and scope", () => {
  const z = [NOW - 8000, NOW - 5000];
  assert.match(X.explain("ov-tokens-hour", view({ zoom: z }), CASES["ov-tokens-hour"][1]).now, /^200k tokens in the zoomed range over 1 busy hour; peak 200k in the hour ending 10:00\.$/);
  assert.match(X.explain("ov-tokens-hour", view({ zoom: [NOW - 90000, NOW - 86400] }), CASES["ov-tokens-hour"][1]).now, /No tokens in the zoomed range/);
  assert.match(X.explain("ov-mix-time", view({ zoom: z, tz: 180, clock: "12" }), CASES["ov-mix-time"][1]).now, /200k tokens in the zoomed range; .*latest busy hour \(1:00 PM\)/);
  assert.match(X.explain("det-tokens", view({ zoom: z }), CASES["det-tokens"][1]).now, /1\.0M tokens used by done steps up to the end of the zoomed range against 2\.0M expected \(50 %\)/);
  for (const slot of ["det-rungs", "ov-mix"]) {
    const on = X.explain(slot, view(), CASES[slot][1]), off = X.explain(slot, view({ hidden: ["tokens"] }), CASES[slot][1]);
    assert.match(on.now, /9\.0M|token share/, slot); assert.doesNotMatch(off.now, /9\.0M|token share/, slot);
    assert.match(off.now, /Tokens are hidden — turn on the Tokens view to compare/, slot);
    assert.match(off.context, /tokens hidden/, slot);
  }
  const ph = view({ scope: { level: "phase", name: "4.4-layout" } });
  for (const slot of ["ov-cost", "det-rungs", "ov-mix", "det-quality", "det-trial", "det-verify", "det-tokens"])
    assert.match(X.explain(slot, ph, CASES[slot][0]).now, /phase 4\.4-layout/, slot);
  assert.match(X.explain("det-trial", view(), { rows: [{ arm: "A", done: 3 }] }).now, /Only arm “A” has finished steps \(3\): nothing to compare yet/);
  assert.match(X.explain("det-quality", view(), { rows: [{ rung: "opus-high", done: 2, retry_rate: 0 }] }).now, /^No retries in 1 rung; no review defects recorded\.$/);
});

test("the text changes with the scope", () => {
  const b = X.explain("det-done", view(), { points: [] }), p = X.explain("det-done", view({ scope: { level: "phase", name: "4.4-layout" } }), { points: [] });
  assert.match(b.now, /the whole build/); assert.match(p.now, /phase 4\.4-layout/);
  assert.match(b.context, /^acme-shop · the whole build · times in UTC, 24 h clock$/);
  assert.match(p.context, /acme-shop · phase 4\.4-layout/);
  assert.match(X.explain("pg", view({ scope: { level: "project" } }), { series: [] }).now, /all projects/);
});

test("the text changes with the zoom range, time zone and clock", () => {
  const d = CASES["ov-pace-time"][1];
  const z = X.explain("ov-pace-time", view({ zoom: [NOW - 8000, NOW - 3000] }), d);
  assert.match(z.now, /at the end of the zoomed range is 1\.00× — on pace; up from 0\.90× at 10:00/);
  assert.match(z.context, /zoomed to 09:46–11:10/);
  const tz = X.explain("ov-pace-time", view({ tz: 180, clock: "12" }), d);
  assert.match(tz.now, /up from 0\.90× at 1:00 PM/);
  assert.match(tz.context, /times in GMT\+3, 12 h clock/);
  assert.match(X.explain("ov-pace-time", view({ zoom: [NOW - 90000, NOW - 86400] }), d).now, /No pace point in the zoomed range/);
  assert.match(X.explain("pg", view({ zoom: [NOW - 3600, NOW] }), CASES.pg[1]).now, /in the zoomed range/);
});

test("hidden chips and hidden series change the text", () => {
  const d = CASES["det-current"][1];
  const on = X.explain("det-current", view(), d), off = X.explain("det-current", view({ hidden: ["tokens"] }), d);
  assert.match(on.now, /1\.2M tokens/); assert.doesNotMatch(off.now, /1\.2M/);
  assert.match(off.now, /Tokens are hidden — turn on the Tokens view to compare/);
  assert.match(off.context, /tokens hidden — turn on the Tokens view to compare/);
  assert.doesNotMatch(X.explain("det-remaining", view({ hidden: ["tokens"] }), CASES["det-remaining"][1]).now, /tokens expected/);
  const pg = CASES.pg[1];
  const one = X.explain("pg", view({ series: ["4.4-layout"] }), pg);
  assert.match(one.now, /^Showing 1 of 2 series\. 4\.4-layout is furthest at 20 %/);
  assert.match(X.explain("pg", view({ series: [] }), pg).now, /Every series is hidden/);
});

test("the Explanations level: off shows nothing, short has no How to read, full has all", () => {
  const d = CASES["ov-pace"][1];
  const off = X.explain("ov-pace", view({ level: "off" }), d), short = X.explain("ov-pace", view({ level: "short" }), d), full = X.explain("ov-pace", view(), d);
  assert.deepEqual([off.caption, off.now, off.howToRead.length], ["", "", 0]);
  assert.ok(short.caption && short.now); assert.equal(short.howToRead.length, 0);
  assert.ok(full.caption && full.now && full.howToRead.length >= 2);
  assert.equal(X.explain("ov-pace", view({ level: "bogus" }), d).level, "short");
  assert.equal(X.explain("no-such-chart", view(), d), null);
});

test("a rightNow that throws is caught, not shown as a crash", () => {
  X.CHART_TEXT.__boom = { caption: "x", howToRead: ["a", "b"], rightNow: () => { throw new Error("bad data"); } };
  try { assert.match(X.explain("__boom", view(), {}).now, /No reading: bad data/); } finally { delete X.CHART_TEXT.__boom; }
});

test("formatters", () => {
  assert.equal(X.dur(45), "45s"); assert.equal(X.dur(600), "10m"); assert.equal(X.dur(6000), "1h 40m"); assert.equal(X.dur(200000), "2d 7h");
  assert.equal(X.dur(NaN), "–"); assert.equal(X.tzName(-150), "GMT−2:30"); assert.equal(X.when(NOW - 86400, view()), "Sat 12:00");
});

test("Timeline: lanes, retries, running, parallel workers and waits; follows zoom, zone and clock", () => {
  const r = (v) => X.CHART_TEXT.timeline.rightNow(view(v), TL);
  assert.equal(r(), "4 attempts at 3 steps in 2 of 2 phases; 1 retry; 1 running now; 2 workers ran in parallel lanes; waited 1h 5m in 2 wait bands, mostly usage limit.");
  const z = r({ zoom: [NOW - 5 * 3600, NOW - 2.5 * 3600] });
  assert.match(z, /^1 attempt at 1 step between 07:00 and 09:30 in 1 of 2 phases; no retries; waited 30m in 1 wait band, mostly usage limit\.$/);
  assert.match(r({ zoom: [NOW - 5 * 3600, NOW - 2.5 * 3600], tz: 180, clock: "12" }), /between 10:00 AM and 12:30 PM/);
  assert.match(r({ zoom: [NOW - 9 * 3600, NOW - 8 * 3600] }), /^No attempt ran between 03:00 and 04:00; 4 attempts in all\.$/);
  const ph = X.CHART_TEXT.timeline.rightNow(view({ scope: { level: "phase", name: "4.4-layout" } }), Object.assign({}, TL, { key: "p2" }));
  assert.match(ph, / in 2 of 2 topics;/);
  assert.match(X.CHART_TEXT.timeline.rightNow(view({ scope: { level: "phase", name: "4.4-layout" } }), { attempts: [] }), /phase 4\.4-layout/);
  assert.match(X.explain("timeline", view({ zoom: [NOW - 3600, NOW] }), TL).context, /zoomed to 11:00–12:00 · times in UTC/);
});

test("Activity: busiest hour and day in the view's zone and clock", () => {
  const d = CASES.activity[1], r = (v) => X.CHART_TEXT.activity.rightNow(view(v), d);
  assert.equal(r(), "6 steps done on 2 days; busiest hour 09:00–10:00 UTC (5), busiest day Sun 6 (3); 22 hours of the day with no step done.");
  assert.match(r({ tz: 180 }), /busiest hour 12:00–13:00 GMT\+3 \(5\)/);
  assert.match(r({ tz: 180, clock: "12" }), /busiest hour 12:00 PM–1:00 PM GMT\+3/);
  assert.match(r({ tz: 180 }), /busiest day Sun 6 \(4\)/); // 22:00 UTC on the 5th is 01:00 on the 6th in GMT+3
});

test("Models mix: the agent split appears only when other agents ran", () => {
  const r = (rows) => X.CHART_TEXT["ov-mix"].rightNow(view(), { rows });
  assert.doesNotMatch(r(CASES["ov-mix"][1].rows), /by agent/);
  assert.match(r([{ rung: "opus-high", steps: 6, tokens: 9e6 }, { rung: "codex:gpt-5-high", steps: 2, tokens: 3e6 }]), /by agent: claude 75 %, codex 25 %/);
});

// 4.8 S013 (FEATURES § 19.3): the project page's Providers, Models and People charts
test("project page panels: Right now counts attempts and the finished share", () => {
  const r = (slot, i) => X.CHART_TEXT[slot].rightNow({ tz: 0 }, CASES[slot][i]);
  assert.equal(r("det-providers", 0), "No attempts in the range yet.");
  assert.match(r("det-providers", 1), /^4\.0M tokens over 2 days across 2 providers; claude is the largest at 75 %.* 8 attempts across 2 providers; 71 % of the counted ones finished\.$/);
  assert.equal(r("det-models", 1), "3 attempts across 1 model; 100 % of the counted ones finished.");
  assert.equal(r("det-people", 1), "5 attempts across 2 persons; 60 % of the counted ones finished.");
});
