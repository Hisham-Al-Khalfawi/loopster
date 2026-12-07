// Overview page, part 3 (4.8 S011, FEATURES § 19.1 item 5): the graphs. Tokens and cost over time stacked by a
// breakdown (project, provider, model, account, person; default provider), steps finished per bucket, pace per
// project, plan usage per account (lines from the samples; fewer than two samples: bars of the current values);
// each chart has its explanation, Show numbers and Export SVG/CSV through charts.js chartCard.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const O = require("../overview.js");
const X = require("../explain.js");
const read = (f) => readFileSync(new URL("../" + f, import.meta.url), "utf8");

const DAY = 86400, T0 = Date.parse("2026-12-05T21:00:00Z") / 1000; // midnight in GMT+3
const SER = {
  buckets: [T0, T0 + DAY, T0 + 2 * DAY],
  by: {
    provider: {
      "Anthropic": { tokens: [100, 0, 300], cost: [1, null, 3], steps: [1, 0, 2] },
      "Other": { tokens: [500, 500, 500], cost: [null, null, null], steps: [0, 1, 0] },
      "OpenAI": { tokens: [0, 900, 0], cost: [null, 2.5, null], steps: [0, 2, 0] },
      "Empty": { tokens: [0, 0, 0], cost: [null, null, null], steps: [0, 0, 0] }
    },
    project: { "shop": { tokens: [1, 2, 3], cost: [null, null, null], steps: [1, 1, 1] } }
  },
  pace: { shop: [null, 1.2, 0.8], blog: [null, null, null] },
  plan: { main: [{ t: T0, five_hour: 10, seven_day: 40 }, { t: T0 + 600, five_hour: 15, seven_day: 41 }] }
};

test("breakdowns: five, provider first and the default; a bad value falls back to provider", () => {
  assert.deepEqual(O.BREAKDOWNS.map((b) => b[0]), ["provider", "project", "model", "account", "person"]);
  assert.equal(O.breakdownOf("model"), "model");
  assert.equal(O.breakdownOf("nope"), "provider");
  assert.equal(O.breakdownOf(undefined), "provider");
  assert.deepEqual(O.GRAPHS.map((g) => g.slot), ["ovw-tokens", "ovw-cost", "ovw-steps", "ovw-pace", "ovw-plan"]);
});

test("bucket labels: days in the display zone, hours with the clock", () => {
  assert.equal(O.bucketLabel(T0, "day", 180), "6 Dec");
  assert.equal(O.bucketLabel(T0 + 3600 * 14, "hour", 180, "24"), "6 Dec 14:00");
  assert.equal(O.bucketLabel(T0 + 3600 * 14, "hour", 180, "12"), "6 Dec 2 pm");
  assert.equal(O.bucketLabel(T0, "hour", 180, "12"), "6 Dec 12 am");
});

test("axis ticks: hours alone, the day at midnight; days as the label", () => {
  assert.equal(O.tickLabel(T0 + 3600 * 14, "hour", 180, "24"), "14:00");
  assert.equal(O.tickLabel(T0, "hour", 180, "24"), "6 Dec");
  assert.equal(O.tickLabel(T0 + 3600 * 13, "hour", 180, "12"), "1 pm");
  assert.equal(O.tickLabel(T0, "day", 180), "6 Dec");
});

test("zone of the answer's day buckets gives the display offset; hours fall back", () => {
  assert.equal(O.bucketZone({ buckets: [T0], }, "day", 0), 180);
  assert.equal(O.bucketZone({ buckets: [T0] }, "hour", 60), 60);
  assert.equal(O.bucketZone({}, "day", 120), 120);
});

test("stack data: series by total (Other last), empty series left out, cost keeps unpriced buckets empty", () => {
  const tok = O.stackData(SER, "provider", "tokens");
  assert.deepEqual(tok.series.map((s) => s.name), ["OpenAI", "Anthropic", "Other"]);
  assert.equal(tok.total, 2800);
  assert.deepEqual(tok.buckets, SER.buckets);
  const cost = O.stackData(SER, "provider", "cost");
  assert.deepEqual(cost.series.map((s) => s.name), ["Anthropic", "OpenAI"]);
  assert.deepEqual(cost.series[0].values, [1, null, 3]);
  assert.equal(cost.total, 6.5);
  assert.deepEqual(O.stackData(SER, "provider", "steps").series.map((s) => s.name), ["Anthropic", "OpenAI", "Other"]);
  assert.deepEqual(O.stackData(null, "provider", "tokens"), { buckets: [], series: [], total: 0 });
  assert.deepEqual(O.stackData(SER, "person", "tokens").series, []);
});

test("slots: colours follow the tokens order of the breakdown so one label has one colour in every chart; Other is grey", () => {
  const m = O.slotMap(SER, "provider");
  assert.equal(m.Other, "other");
  assert.equal(m.OpenAI, 1);
  assert.equal(m.Anthropic, 2);
});

test("bar rows: one row per bucket, values in series order", () => {
  const sd = O.stackData(SER, "provider", "tokens");
  const r = O.barRows(sd, "day", 180);
  assert.equal(r.length, 3);
  assert.equal(r[0].label, "6 Dec");
  assert.deepEqual(r[1].values, sd.series.map((s) => s.values[1]));
});

test("pace lines: one per project with a point per bucket that finished steps; no line without points", () => {
  const p = O.paceLines(SER);
  assert.deepEqual(p.map((l) => l.name), ["shop"]);
  assert.deepEqual(p[0].points, [[T0 + DAY, 1.2], [T0 + 2 * DAY, 0.8]]);
  assert.deepEqual(O.paceLines({}), []);
});

test("plan usage: lines when an account has two samples; else bars of the current values (samples or account plan)", () => {
  const g = O.planGraph(SER.plan, []);
  assert.equal(g.mode, "line");
  assert.deepEqual(g.lines.map((l) => l.name), ["main · 5-hour", "main · weekly"]);
  assert.deepEqual(g.lines[1].points, [[T0, 40], [T0 + 600, 41]]);
  const one = O.planGraph({ main: [{ t: T0, five_hour: 10, seven_day: null }] },
    [{ label: "team", server: "box", plan: { five_hour: { used_percentage: 55 }, seven_day: { used_percentage: 20 } } }]);
  assert.equal(one.mode, "bar");
  assert.deepEqual(one.current, [{ account: "main", five_hour: 10, seven_day: null }, { account: "team@box", five_hour: 55, seven_day: 20 }]);
  assert.equal(O.planGraph({}, [{ label: "x" }]).mode, "none");
});

test("explanations: each overview graph has texts; empty and typical readings", () => {
  const view = { scope: { level: "project" }, tz: 180, clock: "24", level: "full", hidden: [] };
  const sd = O.stackData(SER, "provider", "tokens");
  const typical = {
    "ovw-tokens": { unit: "day", tz: 180, buckets: sd.buckets, series: sd.series, by: "provider" },
    "ovw-cost": { unit: "day", tz: 180, buckets: sd.buckets, series: O.stackData(SER, "provider", "cost").series, by: "provider" },
    "ovw-steps": { unit: "day", tz: 180, buckets: sd.buckets, series: O.stackData(SER, "provider", "steps").series, by: "provider" },
    "ovw-pace": { lines: O.paceLines(SER) },
    "ovw-plan": O.planGraph(SER.plan, [])
  };
  for (const g of O.GRAPHS) {
    const t = X.CHART_TEXT[g.slot];
    assert.ok(t && t.caption.length > 10 && t.howToRead.length >= 2, g.slot);
    for (const d of [undefined, null, {}]) {
      const s = t.rightNow(view, d);
      assert.ok(typeof s === "string" && s.length > 10, g.slot + ": " + s);
      assert.doesNotMatch(s, /NaN|undefined|null|\[object/, g.slot);
    }
    const s = t.rightNow(view, typical[g.slot]);
    assert.doesNotMatch(s, /NaN|undefined|null|\[object/, g.slot + ": " + s);
    assert.notEqual(s, t.rightNow(view, {}), g.slot);
  }
  assert.match(X.CHART_TEXT["ovw-tokens"].rightNow(view, typical["ovw-tokens"]), /3k tokens/);
  assert.match(X.CHART_TEXT["ovw-tokens"].rightNow(view, typical["ovw-tokens"]), /Other|OpenAI/);
  assert.match(X.CHART_TEXT["ovw-pace"].rightNow(view, typical["ovw-pace"]), /shop/);
  assert.match(X.CHART_TEXT["ovw-plan"].rightNow(view, typical["ovw-plan"]), /main/);
});

test("page: the graphs section, the breakdown picker and charts.js/explain.js before overview.js", () => {
  const html = read("overview.html");
  assert.match(html, /id="ov-graphs"/);
  assert.match(html, /id="ov-breakdown"/);
  assert.match(html, /id="ov-graphs-list"/);
  const i = (s) => html.indexOf(s);
  assert.ok(i('src="/charts.js"') > 0 && i('src="/charts.js"') < i('src="/overview.js"'));
  assert.ok(i('src="/explain.js"') > 0 && i('src="/explain.js"') < i('src="/overview.js"'));
  const js = read("overview.js");
  assert.match(js, /chartCard\(/);
  assert.match(js, /LoopExplain\.attach|EX\.attach/);
  assert.match(js, /renderGraphs\(d\)/);
  assert.match(read("charts.js"), /opts\.catTick \?/);
});
