// Pure-function tests for kit/web/charts.js (CHARTS.md § 9, S008): scales, ticks, time ticks in a zone,
// tick formats per span (§ 7.4), number formats, colour slots by entity, crosshair lookup, LTTB.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const C = require("../charts.js");

const H = 3600, D = 86400;
const at = (s) => Date.parse(s) / 1000; // ISO with Z → epoch seconds

test("linear scale maps, inverts and clamps nothing", () => {
  const x = C.scaleLinear().domain([0, 10]).range([100, 200]);
  assert.equal(x(0), 100);
  assert.equal(x(5), 150);
  assert.equal(x(20), 300);
  assert.equal(x.invert(175), 7.5);
  const r = C.scaleLinear().domain([0, 10]).range([200, 100]); // y axis: inverted range
  assert.equal(r(10), 100);
  const z = C.scaleLinear().domain([3, 3]).range([0, 10]); // degenerate domain does not divide by zero
  assert.ok(Number.isFinite(z(3)));
});

test("linear nice ticks use 1, 2, 5 steps", () => {
  assert.deepEqual(C.scaleLinear().domain([0, 100]).ticks(5), [0, 20, 40, 60, 80, 100]);
  assert.deepEqual(C.scaleLinear().domain([0, 1]).ticks(5), [0, 0.2, 0.4, 0.6, 0.8, 1]);
  assert.deepEqual(C.scaleLinear().domain([0, 87]).ticks(4), [0, 20, 40, 60, 80]);
  assert.deepEqual(C.scaleLinear().domain([-3, 7]).ticks(5), [-2, 0, 2, 4, 6]);
  const n = C.scaleLinear().domain([0, 87]).nice(4);
  assert.deepEqual(n.domain(), [0, 100]);
  assert.deepEqual(C.scaleLinear().domain([0.13, 0.97]).nice(5).domain(), [0, 1]);
  assert.deepEqual(C.niceStep(0, 100, 5), 20);
  assert.deepEqual(C.niceStep(0, 12, 5), 2);
});

test("log scale maps decades evenly and ticks powers of ten", () => {
  const y = C.scaleLog().domain([1, 1000]).range([0, 300]);
  assert.ok(Math.abs(y(10) - 100) < 1e-9);
  assert.ok(Math.abs(y(100) - 200) < 1e-9);
  assert.ok(Math.abs(y.invert(200) - 100) < 1e-9);
  assert.deepEqual(C.scaleLog().domain([1, 1000]).ticks(), [1, 10, 100, 1000]);
  assert.deepEqual(C.scaleLog().domain([2, 30]).ticks(), [2, 5, 10, 20]);
  assert.deepEqual(C.scaleLog().domain([3, 870]).nice().domain(), [1, 1000]);
  assert.ok(Number.isFinite(y(0))); // non-positive values clamp to the domain floor
});

test("band scale splits the range with padding", () => {
  const b = C.scaleBand().domain(["a", "b", "c", "d"]).range([0, 100]).padding(0);
  assert.equal(b.bandwidth(), 25);
  assert.equal(b("a"), 0);
  assert.equal(b("c"), 50);
  assert.equal(b("zz"), undefined);
  const p = C.scaleBand().domain(["a", "b"]).range([0, 100]).padding(0.2);
  // step = 100 / (2 - 0.2 + 0.4) ; bandwidth = step * 0.8
  const step = 100 / 2.2;
  assert.ok(Math.abs(p.step() - step) < 1e-9);
  assert.ok(Math.abs(p.bandwidth() - step * 0.8) < 1e-9);
  assert.ok(Math.abs(p("a") - step * 0.2) < 1e-9);
});

test("time step picks the nice step list of § 7.4", () => {
  assert.equal(C.timeStep(6 * H, 6), H);
  assert.equal(C.timeStep(24 * H, 6), 6 * H);
  assert.equal(C.timeStep(24 * H, 12), 2 * H);
  assert.equal(C.timeStep(7 * D, 7), D);
  assert.equal(C.timeStep(7 * D, 4), 2 * D);
  assert.equal(C.timeStep(60 * D, 6), 30 * D); // a month
  assert.equal(C.timeStep(60 * 60, 6), 15 * 60);
});

test("time ticks align to the zone's local midnight, not UTC", () => {
  // GMT+3: local midnight 2 Dec = 1 Dec 21:00 UTC
  const t0 = at("2026-12-01T18:00:00Z"), t1 = at("2026-12-03T18:00:00Z");
  const ticks = C.scaleTime().domain([t0, t1]).tz(180).ticks(2);
  assert.deepEqual(ticks.map((t) => (t + 180 * 60) % D), ticks.map(() => 0));
  assert.equal(ticks[0], at("2026-12-01T21:00:00Z"));
  // GMT+5:30, 6 h step: 00:00, 06:00 … local
  const tz = 330, u0 = at("2026-12-01T00:00:00Z"), u1 = at("2026-12-02T00:00:00Z");
  const t6 = C.timeTicks(u0, u1, 6 * H, tz);
  assert.ok(t6.length >= 4);
  t6.forEach((t) => assert.equal((t + tz * 60) % (6 * H), 0));
  assert.equal(C.formatTick(t6[0], 6 * H, tz, u1 - u0), "06:00");
  // negative offset (GMT−9:30), 1 h step
  const n = C.timeTicks(u0, u0 + 3 * H, H, -570);
  n.forEach((t) => assert.equal(((t - 570 * 60) % H + H) % H, 0));
  // months: first of each month in the zone
  const m = C.timeTicks(at("2026-10-15T00:00:00Z"), at("2027-01-20T00:00:00Z"), 30 * D, 180);
  assert.deepEqual(m.map((t) => C.formatTick(t, 30 * D, 180, 97 * D)), ["1 Nov", "1 Dec", "1 Jan"]);
  // weeks start on Monday
  const w = C.timeTicks(at("2026-11-01T00:00:00Z"), at("2026-12-20T00:00:00Z"), 7 * D, 0);
  w.forEach((t) => assert.equal(new Date(t * 1000).getUTCDay(), 1));
  // the scale maps the domain onto the range
  const s = C.scaleTime().domain([t0, t1]).range([0, 480]);
  assert.equal(s(t0 + D), 240);
  assert.equal(s.invert(240), t0 + D);
});

test("tick formats follow the span (§ 7.4)", () => {
  const t = at("2026-12-01T11:00:00Z"); // 14:00 GMT+3, a Tuesday
  assert.equal(C.formatTick(t, H, 180, 24 * H), "14:00");
  assert.equal(C.formatTick(t, 12 * H, 180, 3 * D), "Tue 14:00");
  assert.equal(C.formatTick(at("2026-12-01T21:00:00Z"), D, 180, 3 * D), "Wed 2 Dec"); // day start
  assert.equal(C.formatTick(t, 2 * D, 180, 20 * D), "1 Dec");
  assert.equal(C.formatTime(at("2026-12-02T11:23:00Z"), 180), "Wed 2 Dec 14:23 GMT+3");
  assert.equal(C.tzLabel(330), "GMT+5:30");
  assert.equal(C.tzLabel(-570), "GMT−9:30");
  assert.equal(C.tzLabel(0), "GMT+0");
});

test("number formats (§ 7.4)", () => {
  assert.equal(C.fmtCount(2845), "2,845");
  assert.equal(C.fmtTokens(850), "850");
  assert.equal(C.fmtTokens(12400), "12.4k");
  assert.equal(C.fmtTokens(3100000), "3.1M");
  assert.equal(C.fmtCost(12.5), "$12.50");
  assert.equal(C.fmtCost(1234.4), "$1,234");
  assert.equal(C.fmtPct(0.075), "7.5 %");
  assert.equal(C.fmtPct(0.42), "42 %");
  assert.equal(C.fmtPace(1.123), "1.12×");
  assert.equal(C.fmtDuration(45), "45s");
  assert.equal(C.fmtDuration(720), "12m");
  assert.equal(C.fmtDuration(3900), "1h 05m");
  assert.equal(C.fmtDuration(2 * D + 3 * H), "2d 3h");
  assert.equal(C.fmtCount(null), "–");
});

test("colour slots follow the entity, never the rank", () => {
  const slot = C.slotter();
  assert.equal(slot("a"), 1);
  assert.equal(slot("b"), 2);
  assert.equal(slot("a"), 1); // stable
  for (const k of ["c", "d", "e", "f", "g", "h"]) slot(k);
  assert.equal(slot("h"), 8);
  assert.equal(slot("i"), "other"); // a 9th series folds, never a generated hue
  assert.equal(C.rungSlot("haiku-low"), 1);
  assert.equal(C.rungSlot("opus-high"), 6);
  assert.equal(C.rungSlot("fable-high"), 8);
  assert.equal(C.rungSlot("gpt-max"), "other");
  assert.equal(C.rungSlot("b", ["a", "b"]), 2);
});

test("crosshair lookup: nearest index and value at a time", () => {
  const xs = [10, 20, 30, 40];
  assert.equal(C.nearestIndex(xs, 24), 1);
  assert.equal(C.nearestIndex(xs, 26), 2);
  assert.equal(C.nearestIndex(xs, -5), 0);
  assert.equal(C.nearestIndex(xs, 99), 3);
  const pts = [[10, 1], [20, 2], [30, 3]];
  assert.equal(C.valueAt(pts, 5), null); // before the first point
  assert.equal(C.valueAt(pts, 25), 2);   // cumulative: last point at or before t
  assert.equal(C.valueAt(pts, 30), 3);
  assert.equal(C.valueAt(pts, 99), 3);
  assert.deepEqual(C.unionXs([{ points: [[1, 0], [3, 0]] }, { points: [[2, 0], [3, 0]] }]), [1, 2, 3]);
});

test("lttb keeps the ends and the size", () => {
  const pts = Array.from({ length: 1000 }, (_, i) => [i, Math.sin(i / 20)]);
  const out = C.lttb(pts, 100);
  assert.equal(out.length, 100);
  assert.deepEqual(out[0], pts[0]);
  assert.deepEqual(out[99], pts[999]);
  assert.equal(C.lttb(pts.slice(0, 5), 100).length, 5);
});

test("line path skips gaps", () => {
  const x = (v) => v, y = (v) => v;
  assert.equal(C.linePath([[0, 0], [1, 2], [2, 3]], x, y), "M0,0L1,2L2,3");
  assert.equal(C.linePath([[0, 0], [1, null], [2, 3]], x, y), "M0,0M2,3");
  assert.equal(C.areaPath([[0, 1], [2, 3]], x, y, 10), "M0,1L2,3L2,10L0,10Z");
});

// ---------- S009: line-chart interactions (pure parts) ----------
test("zoom from a drag maps pixels to times, ignores tiny drags, keeps a minimum span", () => {
  const d = [0, 1000], r = [100, 600]; // 2 s per px
  assert.deepEqual(C.zoomFromDrag(d, r, 200, 350), [200, 500]);
  assert.deepEqual(C.zoomFromDrag(d, r, 350, 200), [200, 500]); // right-to-left drag
  assert.equal(C.zoomFromDrag(d, r, 200, 202), null); // < 4 px is a click
  assert.deepEqual(C.zoomFromDrag(d, r, 50, 150), [0, 100]); // clamped to the plot
  const z = C.zoomFromDrag(d, r, 300, 306, 60); // 12 s drag, 60 s minimum around its centre
  assert.equal(z[1] - z[0], 60);
  assert.equal((z[0] + z[1]) / 2, 406);
});

test("clampDomain keeps a zoom inside the full range and at least minSpan wide", () => {
  assert.deepEqual(C.clampDomain([-50, 100], [0, 1000]), [0, 150]); // shifted, not shrunk
  assert.deepEqual(C.clampDomain([950, 1100], [0, 1000]), [850, 1000]);
  assert.deepEqual(C.clampDomain([-10, 2000], [0, 1000]), [0, 1000]);
  assert.deepEqual(C.clampDomain([500, 510], [0, 1000], 60), [475, 535]);
  assert.equal(C.isZoomed([0, 1000], [0, 1000]), false);
  assert.equal(C.isZoomed([10, 1000], [0, 1000]), true);
});

test("projection and p25–p75 band paths", () => {
  const x = (t) => t / 10, y = (v) => 100 - v;
  const proj = { from: [1000, 40], to: [2000, 100], band: { early: 1500, late: 3000 } };
  assert.equal(C.projPath(proj, x, y), "M100,60L200,0");
  assert.equal(C.bandPath(proj, x, y), "M100,60L150,0L300,0Z");
  assert.equal(C.bandPath({ from: [1000, 40], to: [2000, 100], band: null }, x, y), "");
  assert.equal(C.projPath(null, x, y), "");
  assert.equal(C.bandPath({ from: [1000, 40], to: [2000, 100], band: { early: 900, late: 3000 } }, x, y), "M100,60L100,0L300,0Z"); // early before now clamps to now
});

test("full x domain spans points, projections, band edges and waits", () => {
  const series = [{ points: [[100, 1], [200, 2]], projection: { from: [300, 2], to: [500, 9], band: { early: 450, late: 700 } } },
    { points: [[50, 0]] }];
  assert.deepEqual(C.fullDomain(series, [{ from: 20, to: 60 }]), [20, 700]);
  assert.deepEqual(C.fullDomain([], []), null);
  assert.deepEqual(C.fullDomain([{ points: [[100, 1]] }], []), [100, 100]);
});

test("waitAt finds the wait band under a time; open waits run to now", () => {
  const w = [{ from: 100, to: 200, kind: "usage_wait", text: "usage limit" }, { from: 300, to: null, kind: "env_fault", text: "db down" }];
  assert.equal(C.waitAt(w, 150).kind, "usage_wait");
  assert.equal(C.waitAt(w, 250), null);
  assert.equal(C.waitAt(w, 400, 500).kind, "env_fault");
  assert.equal(C.waitAt(w, 600, 500), null);
  assert.equal(C.waitLine(w[0]), "Wait (usage limit): usage limit");
  assert.equal(C.waitLine({ kind: "stopped", text: "" }), "Wait (runner stopped)");
});

test("stepLines describe a step marker: id, title, model · effort, time, expected", () => {
  const st = ["S004", "Decimate the series", "opus-high", 610, 720, 2];
  assert.deepEqual(C.stepLines(st), ["S004 — Decimate the series", "opus · high", "time 10m · expected 12m", "2 attempts"]);
  assert.deepEqual(C.stepLines(["S1", "", "haiku-low", null, null, 1]), ["S1", "haiku · low", "time – · expected –"]);
  assert.deepEqual(C.stepLines(null), []);
});

test("needsExact asks for exact points only when zoomed into a decimated series", () => {
  const dec = [{ exact: false, points: [] }], ex = [{ exact: true, points: [] }];
  assert.equal(C.needsExact(dec, [10, 20], [0, 100]), true);
  assert.equal(C.needsExact(ex, [10, 20], [0, 100]), false);
  assert.equal(C.needsExact(dec, [0, 100], [0, 100]), false);
});

// ---------- S010: bar, donut and bullet pure parts ----------
test("stack offsets: cumulative per row, negatives and junk clamped to 0, normalised rows", () => {
  const s = C.stackOffsets([[2, 3, 5], [1, -4, NaN], [0, 0, 0]]);
  assert.deepEqual(s[0], [[0, 2], [2, 5], [5, 10]]);
  assert.deepEqual(s[1], [[0, 1], [1, 1], [1, 1]]);
  assert.deepEqual(s[2], [[0, 0], [0, 0], [0, 0]]);
  const n = C.stackOffsets([[1, 3], [0, 0]], true);
  assert.deepEqual(n[0], [[0, 0.25], [0.25, 1]]);
  assert.deepEqual(n[1], [[0, 0], [0, 0]]);
});

test("arc path: quarter ring, large-arc flag, full ring as two halves", () => {
  const q = C.arcPath(100, 100, 50, 80, 0, Math.PI / 2);
  assert.equal(q, "M100,20A80,80 0 0 1 180,100L150,100A50,50 0 0 0 100,50Z");
  const big = C.arcPath(0, 0, 10, 20, 0, 1.5 * Math.PI);
  assert.match(big, /A20,20 0 1 1 /);
  const full = C.arcPath(0, 0, 10, 20, 0, 2 * Math.PI);
  assert.equal((full.match(/A20,20/g) || []).length, 2);
  assert.equal((full.match(/A10,10/g) || []).length, 2);
  const pie = C.arcPath(0, 0, 0, 10, 0, Math.PI / 2); // no inner radius → wedge to the centre
  assert.equal(pie, "M0,-10A10,10 0 0 1 10,0L0,0Z");
});

test("donut folding: slices under 3 % and beyond the slot limit go to other", () => {
  const r = C.foldSlices([
    { key: "a", value: 50 }, { key: "b", value: 2 }, { key: "c", value: 45 }, { key: "d", value: 1 },
    { key: "e", value: 0 }, { key: "f", value: -3 }, { key: "g", value: 2 }]);
  assert.equal(r.total, 100);
  assert.deepEqual(r.slices.map((s) => s.key), ["a", "c", "other"]);
  assert.equal(r.slices[2].value, 5);
  assert.deepEqual(r.slices[2].folded.map((s) => s.key), ["b", "g", "d"]);
  const many = Array.from({ length: 12 }, (_, i) => ({ key: "k" + i, value: 10 }));
  const m = C.foldSlices(many, 0.03, 8);
  assert.equal(m.slices.length, 8);
  assert.equal(m.slices[7].key, "other");
  assert.equal(m.slices[7].value, 50);
  assert.deepEqual(C.foldSlices([{ key: "x", value: 1 }, { key: "y", value: 0.01 }]).slices.map((s) => s.key), ["x", "y"]); // one tiny slice stays itself
  assert.deepEqual(C.pieAngles([1, 1, 2]).map((a) => a.map((v) => +v.toFixed(4))), [[0, 1.5708], [1.5708, 3.1416], [3.1416, 6.2832]]);
});

test("bullet ranges: domain covers value, expected and ranges; over flag; gauge angle", () => {
  const b = C.bulletScale({ value: 30, expected: 20, ranges: [10, 20, 40] });
  assert.equal(b.max, 40);
  assert.equal(b.over, true);
  assert.deepEqual(b.bands, [[0, 10], [10, 20], [20, 40]]);
  const c = C.bulletScale({ value: 50, expected: 20, ranges: [10] });
  assert.equal(c.max, 50);
  assert.deepEqual(c.bands, [[0, 10]]);
  const d = C.bulletScale({ value: 5, expected: 20 });
  assert.equal(d.over, false);
  assert.equal(d.max, 20);
  assert.equal(C.bulletScale({ value: 0 }).max, 1); // never a zero span
  assert.equal(C.bulletScale({ value: 80, max: 100 }).max, 100); // fixed max (plan usage %)
  assert.equal(C.gaugeAngle(0), -Math.PI / 2);
  assert.equal(C.gaugeAngle(0.5), 0);
  assert.equal(C.gaugeAngle(2), Math.PI / 2);
});

test("bar helpers: label fit and rounded data end", () => {
  assert.equal(C.labelFits("42 %", 40), true);
  assert.equal(C.labelFits("1,234,567", 30), false);
  assert.equal(C.barPath(0, 0, 10, 20, 4, "top"), "M0,20V4Q0,0 4,0H6Q10,0 10,4V20Z");
  assert.equal(C.barPath(0, 0, 20, 10, 4, "right"), "M0,0H16Q20,0 20,4V6Q20,10 16,10H0Z");
  assert.equal(C.barPath(0, 0, 10, 20, 4, null), "M0,0H10V20H0Z");
  assert.equal(C.barPath(0, 0, 4, 20, 4, "top"), "M0,20V2Q0,0 2,0H2Q4,0 4,2V20Z"); // radius ≤ half the width
});

test("ink for labels inside a coloured mark follows its luminance", () => {
  assert.equal(C.inkFor("#f2a600"), "dark");
  assert.equal(C.inkFor("#257de0"), "light");
  assert.equal(C.inkFor("rgb(0, 0, 0)"), "light");
  assert.equal(C.inkFor(""), "dark");
});

// ---------- S011: histogram, scatter, heatmap, Gantt pure parts ----------
test("histogram binning: [edge_i, edge_i+1), last edge null = infinity", () => {
  const edges = [0, 2, 4, 10, null];
  assert.deepEqual(C.binCounts([0, 1.9, 2, 3, 9.99, 10, 500, -1, NaN, null], edges), [2, 2, 1, 2]);
  assert.deepEqual(C.binCounts([], edges), [0, 0, 0, 0]);
  assert.equal(C.binLabel(edges, 0), "0–2");
  assert.equal(C.binLabel(edges, 3), "10+");
  assert.deepEqual(C.binCounts([5, 15], [0, 10, 20]), [1, 1]);
  assert.deepEqual(C.binCounts([20], [0, 10, 20]), [0, 0]); // closed top edge excludes it
});

test("lane packing: overlapping attempts get separate rows, free rows are reused", () => {
  const p = C.packLanes([[0, 10], [5, 15], [10, 20], [16, 18], [12, null]], 30);
  assert.deepEqual(p.row, [0, 1, 0, 1, 2]);
  assert.equal(p.rows, 3);
  assert.deepEqual(C.packLanes([], 0), { row: [], rows: 1 });
  const q = C.packLanes([[10, 20], [0, 5]]); // unsorted input keeps the input order in `row`
  assert.deepEqual(q.row, [0, 0]);
});

test("worker lanes (S006): parallel attempts sit on their worker's row, serial ones pack as before", () => {
  const p = C.packWorkerLanes([[0, 10, null], [12, null, "w2"], [12, 20, "w1"], [25, null, "w1"]], ["w1", "w2"], 30);
  assert.deepEqual(p.row, [0, 1, 0, 0]);
  assert.equal(p.rows, 2);
  const s = C.packWorkerLanes([[0, 10, null], [5, 15, null]], [], 30); // serial: same as packLanes
  assert.deepEqual(s, C.packLanes([[0, 10], [5, 15]], 30));
  assert.equal(C.packWorkerLanes([[0, 5, "w3"]], ["w1", "w2", "w3"]).rows, 3); // a lane keeps every worker's row
});

test("finishing (S006): a ticked step counts as running only while its own worker runs", () => {
  assert.equal(C.stepFinishing("done", "S003", "p", "active", { id: "S003", started: 5 }, "p"), true);
  assert.equal(C.stepFinishing("done", "S003", "p", "active", null, "p"), false);
});

test("sequential colour scale: quantiles of non-zero cells, ties merged, zero has no colour", () => {
  const s = C.seqScale([0, 1, 1, 2, 3, 4, 5, 6, 8, 10, 12]);
  assert.equal(s.steps.length, 5);
  assert.equal(s.step(0), 0);
  assert.equal(s.step(1), 1);
  assert.equal(s.step(12), 5);
  assert.equal(s.step(99), 5);
  assert.deepEqual(s.steps.map((x) => x.label), ["1", "2–3", "4–5", "6–8", "10–12"]);
  const t = C.seqScale([0, 3, 3, 3]); // one distinct value → one middle step
  assert.equal(t.steps.length, 1);
  assert.equal(t.step(3), 3);
  assert.equal(t.steps[0].label, "3");
  const u = C.seqScale([1, 2]);
  assert.deepEqual(u.steps.map((x) => x.cls), [1, 5]);
  assert.equal(C.seqScale([0, 0]).steps.length, 0);
});

test("scatter marker shapes in ladder order, ring for other", () => {
  assert.equal(C.MARKERS.length, 8);
  assert.equal(C.MARKERS[0], "circle");
  assert.equal(C.markerPath("square", 10, 10, 4), "M6,6H14V14H6Z");
  assert.match(C.markerPath("circle", 10, 10, 4), /^M6,10A4,4 0 1,0 14,10A4,4 0 1,0 6,10Z$/);
  assert.match(C.markerPath("triangle", 10, 10, 4), /^M10,/);
  C.MARKERS.concat(["ring"]).forEach((m) => assert.match(C.markerPath(m, 0, 0, 4), /^M/));
  assert.equal(C.rungMarker("haiku-low"), "circle");
  assert.equal(C.rungMarker("sonnet-medium"), "square");
  assert.equal(C.rungMarker("nope"), "ring");
});

test("heatmap cells shift from UTC to the display zone by whole hours", () => {
  const day = at("2026-12-01T00:00:00Z");
  assert.deepEqual(C.shiftCells([[day, 22, 4], [day, 3, 1]], 180), [[day, 6, 1], [day + D, 1, 4]]);
  assert.deepEqual(C.shiftCells([[day, 1, 2], [day, 0, 1]], -60), [[day - D, 23, 1], [day, 0, 2]]);
  assert.deepEqual(C.shiftCells([[day, 1, 2], [day, 2, 3]], 330), [[day, 7, 2], [day, 8, 3]]); // +5:30 → +6 h
  assert.deepEqual(C.shiftCells([[day, 5, 1], [day, 5, 2]], 0), [[day, 5, 3]]); // duplicates merge
});

test("gantt: outcome glyphs and words, retries and escalations per step", () => {
  assert.deepEqual(C.ganttOutcome("done"), { glyph: "✓", word: "done", cls: "ok" });
  assert.equal(C.ganttOutcome("env_fault").glyph, "⏸");
  assert.equal(C.ganttOutcome("failed").glyph, "✕");
  assert.equal(C.ganttOutcome("incomplete").glyph, "↻");
  assert.equal(C.ganttOutcome("running").word, "running");
  assert.equal(C.ganttOutcome(null).word, "unknown");
  // [lane, start, end, rung, outcome, attempt n, step id]
  const a = [[0, 0, 10, "sonnet-high", "incomplete", 1, "S1"], [0, 20, 30, "opus-medium", "done", 2, "S1"],
    [1, 5, 9, "opus-medium", "done", 1, "S2"], [0, 40, 50, "opus-high", "continue", 1, "S3"], [0, 50, 60, "opus-high", "done", 2, "S3"]];
  assert.deepEqual(C.ganttFlags(a), [{ retry: false, escalated: false }, { retry: true, escalated: true },
    { retry: false, escalated: false }, { retry: false, escalated: false }, { retry: true, escalated: false }]);
});

// ---------- S012: chart frame (numbers toggle state, CSV, SVG export) ----------
test("numbers toggle state round trip, one key per panel id", () => {
  const m = new Map();
  const store = { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)) };
  assert.equal(C.numbersGet(store, "done"), false); // default: chart
  C.numbersSet(store, "done", true);
  assert.deepEqual([...m.keys()], ["loopster.numbers.done"]);
  assert.equal(C.numbersGet(store, "done"), true);
  assert.equal(C.numbersGet(store, "quality"), false);
  C.numbersSet(store, "done", false);
  assert.equal(C.numbersGet(store, "done"), false);
});

test("numbers toggle survives a storage that throws or is missing", () => {
  const bad = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("quota"); } };
  assert.equal(C.numbersGet(bad, "done"), false);
  assert.doesNotThrow(() => C.numbersSet(bad, "done", true));
  assert.equal(C.numbersGet(null, "done"), false);
  assert.doesNotThrow(() => C.numbersSet(null, "done", true));
});

test("CSV quotes commas, quotes and newlines and defuses formulas", () => {
  assert.equal(C.csvText([["a", "b,c", 'say "hi"', "two\nlines"]]), 'a,"b,c","say ""hi""","two\nlines"\r\n');
  assert.equal(C.csvText([[1, null, undefined, 0]]), "1,,,0\r\n");
  // a step title must not run as a spreadsheet formula; plain negative numbers stay numbers
  assert.equal(C.csvText([["=1+1", "@x", "+cmd", "-2.5", -3]]), "'=1+1,'@x,'+cmd,-2.5,-3\r\n");
  assert.equal(C.csvText([]), "");
});

test("export file names are plain slugs", () => {
  assert.equal(C.exportName("Tokens per hour (48 h)", "csv"), "tokens-per-hour-48-h.csv");
  assert.equal(C.exportName("../ — ", "svg"), "chart.svg");
});

test("SVG export inlines computed colours on every element", () => {
  const node = (style, children = []) => {
    const attrs = {};
    return { style, children, attrs, setAttribute: (k, v) => { attrs[k] = v; } };
  };
  const src = node({ fill: "rgb(0, 0, 0)", display: "none" }, [
    node({ fill: "none", stroke: "rgb(37, 125, 224)", "stroke-width": "2px", display: "inline" }),
    node({ fill: "rgb(91, 100, 112)", "font-size": "11px", display: "none" }),
  ]);
  const copy = node({}, [node({}), node({})]);
  C.inlineStyles(src, copy, (e) => ({ getPropertyValue: (p) => e.style[p] || "" }));
  assert.equal(copy.children[0].attrs.stroke, "rgb(37, 125, 224)");
  assert.equal(copy.children[0].attrs["stroke-width"], "2px");
  assert.equal(copy.children[0].attrs.display, undefined);
  assert.equal(copy.children[1].attrs["font-size"], "11px");
  assert.equal(copy.children[1].attrs.display, "none"); // hidden parts stay hidden
  assert.equal(copy.attrs.display, undefined); // but a chart behind the numbers toggle still exports visible
});

test("SVG export legend layout wraps entries into rows (S013: colour is never the only signal)", () => {
  assert.deepEqual(C.legendLayout([], 400), { items: [], height: 0 });
  const two = C.legendLayout([{ text: "A" }, { text: "B" }], 400);
  assert.deepEqual(two.items.map((i) => [i.x, i.y]), [[8, 17], [49, 17]]); // 8 + 14 + 6 + 7 + 14 = 49
  assert.equal(two.height, 34);
  const long = "x".repeat(40); // 14 + 6 + 260 = 280 px each: the second does not fit in 400
  const wrapped = C.legendLayout([{ text: long }, { text: long }, { text: "B" }], 400);
  assert.deepEqual(wrapped.items.map((i) => [i.x, i.y]), [[8, 17], [8, 35], [302, 35]]);
  assert.equal(wrapped.height, 52);
  assert.equal(wrapped.items[0].text, long);
});

// "%" column of the phases, topics and steps table: completion by time, not by step count.
test("workOf weighs a step max(expected, actual); done counts all, running the time so far, pending nothing", () => {
  assert.deepEqual(C.workOf("done", 600, 300), { w: 600, d: 600, done: true });
  assert.deepEqual(C.workOf("done", 600, 900), { w: 900, d: 900, done: true });
  assert.deepEqual(C.workOf("running", 600, 150), { w: 600, d: 150, done: false });
  assert.deepEqual(C.workOf("pending", 600, 120), { w: 600, d: 0, done: false });
  assert.deepEqual(C.workOf("deferred", 600, null), { w: 600, d: 0, done: false });
  assert.deepEqual(C.workOf("pending", null, undefined), { w: 0, d: 0, done: false });
});

test("a running step over its expected time stays below 100 %", () => {
  const r = C.workOf("running", 600, 1200);
  assert.equal(r.w, 1200);
  assert.ok(C.workFrac(C.workSum([r])) < 1);
  assert.equal(C.workFrac(C.workSum([r])), 0.99);
});

test("parent % is time-weighted, not step-counted", () => {
  // one long done step (1 h) and three short pending steps (10 min each): 1 of 4 steps, but 2/3 of the time
  const items = [C.workOf("done", 3600, 3000), C.workOf("pending", 600), C.workOf("pending", 600), C.workOf("pending", 600)];
  assert.equal(C.workFrac(C.workSum(items)).toFixed(4), (3600 / 5400).toFixed(4));
  // the actual time counts when it is bigger than the expected time
  const over = [C.workOf("done", 600, 1800), C.workOf("pending", 600)];
  assert.equal(C.workFrac(C.workSum(over)), 0.75);
});

test("the parent's % equals the weighted mean of its children's", () => {
  const a = [C.workOf("done", 600, 700), C.workOf("running", 1200, 300)];
  const b = [C.workOf("pending", 900), C.workOf("done", 300, 200)];
  const ga = C.workSum(a), gb = C.workSum(b), all = C.workSum(a.concat(b));
  const mean = (C.workFrac(ga) * ga.w + C.workFrac(gb) * gb.w) / (ga.w + gb.w);
  assert.ok(Math.abs(C.workFrac(all) - mean) < 1e-12);
});

test("workFill gives steps without times the mean weight of the others, 1 s when none has one", () => {
  const items = C.workFill([C.workOf("done", 600), C.workOf("done", null), C.workOf("pending", 1200), C.workOf("pending", null)]);
  assert.equal(items[1].w, 900); assert.equal(items[1].d, 900);
  assert.equal(items[3].w, 900); assert.equal(items[3].d, 0);
  const none = C.workFill([C.workOf("done", null), C.workOf("pending", null)]);
  assert.equal(C.workFrac(C.workSum(none)), 0.5);
  assert.equal(C.workFrac(C.workSum([])), null);
});

// "finishing": ticked in TASKS.md while its worker is still the runner's current step.
test("stepFinishing: ticked step that is still the active program's current step", () => {
  const cur = { id: "S003", started: 1796498394 };
  assert.equal(C.stepFinishing("done", "S003", "p41", "active", cur, "p41"), true);
  assert.equal(C.stepFinishing("done", "S003", "p41", "active", cur, null), true);       // snapshot without program
  assert.equal(C.stepFinishing("running", "S003", "p41", "active", cur, "p41"), false);  // not ticked yet
  assert.equal(C.stepFinishing("done", "S002", "p41", "active", cur, "p41"), false);     // another step
  assert.equal(C.stepFinishing("done", "S003", "p40", "archived", cur, "p41"), false);   // same id, other program
  assert.equal(C.stepFinishing("done", "S003", "p40", "active", cur, "p41"), false);
  assert.equal(C.stepFinishing("done", "S003", "p41", "active", null, "p41"), false);    // worker exited
  assert.equal(C.stepFinishing("done", "S003", "p41", "active", { id: "S003" }, "p41"), false); // no start time
});

test("a tier-tagged step shows its tier before the model and effort (FEATURES § 21.6, S023)", () => {
  assert.equal(C.tierRungName("t4", "opus-medium"), "t4 · opus · medium");
  assert.equal(C.tierRungName("t2", "codex:gpt-6.2-sol-low"), "t2 · codex: gpt-6.2-sol · low");
  assert.equal(C.tierRungName(null, "opus-high"), "opus · high");
  assert.equal(C.tierRungName("t9", "opus-high"), "opus · high");
  assert.equal(C.tierRungName("t5", null), "t5 · –");
});

test("rung names keep an agent prefix and group by agent (FEATURES § 6.7, S013)", () => {
  assert.equal(C.rungName("opus-high"), "opus · high");
  assert.equal(C.rungName("codex:gpt-6.2-sol-high"), "codex: gpt-6.2-sol · high");
  assert.equal(C.rungName("stub:m1"), "stub: m1");
  assert.equal(C.rungName("gemini:gemini-3-pro"), "gemini: gemini-3-pro");
  assert.equal(C.rungAgent("codex:gpt-6.2"), "codex");
  assert.equal(C.rungAgent("opus-high"), "claude");
});

test("rwMerge: sums and counts add up, ratios come from the sums (FEATURES § 17.4)", () => {
  const a = { read_secs: 30, work_secs: 70, read_tokens: 100, work_tokens: 300, read_turns: 3, work_turns: 4, attempts: 1, rw_attempts: 1, rw_timed: 1, rw_pending: 0 };
  const b = { read_secs: null, work_secs: null, read_tokens: 10, work_tokens: 30, attempts: 2, rw_attempts: 1, rw_timed: 0, rw_pending: 0 };
  const m = C.rwMerge([a, b, null]);
  assert.equal(m.read_secs, 30); assert.equal(m.read_tokens, 110); assert.equal(m.attempts, 3); assert.equal(m.rw_timed, 1);
  assert.equal(m.read_pct_time, 0.3); assert.equal(m.read_pct_tokens, 110 / 440);
  const e = C.rwMerge([]);
  assert.equal(e.read_secs, null); assert.equal(e.read_pct_time, null); assert.equal(e.attempts, 0);
});

test("rwCell: empty, pending, n/a, partial star and tooltips", () => {
  const fmt = (v) => "<" + v + ">";
  assert.deepEqual(C.rwCell(null, "read_secs", "time", fmt), { text: "", title: "" });
  assert.deepEqual(C.rwCell(C.rwMerge([]), "read_secs", "time", fmt), { text: "", title: "" });
  assert.equal(C.rwCell({ attempts: 2, rw_pending: 1, read_secs: 5 }, "read_secs", "time", fmt).text, "…");
  const none = C.rwMerge([{ attempts: 2 }]);
  assert.equal(C.rwCell(none, "read_secs", "time", fmt).text, "n/a");
  assert.equal(C.rwCell(none, null, "pct", null).text, "n/a");
  const full = C.rwMerge([{ read_secs: 25, work_secs: 75, read_tokens: 50, work_tokens: 50, read_turns: 4, attempts: 1, rw_attempts: 1, rw_timed: 1 }]);
  const c = C.rwCell(full, "read_secs", "time", fmt);
  assert.equal(c.text, "<25>"); assert.match(c.title, /25 s · 4 turns/);
  assert.equal(C.rwCell(full, null, "pct", null).text, "25 · 50");
  const part = C.rwMerge([full, { attempts: 1 }]);
  const p = C.rwCell(part, "read_tokens", "tokens", fmt);
  assert.equal(p.text, "<50>*"); assert.match(p.title, /1 of 2 attempts have no transcript/);
  assert.equal(C.rwCell(part, null, "pct", null).text, "25 · 50*");
});

test("colsParse: hidden columns kept, junk shows every column", () => {
  const keys = ["state", "reading", "worktok"];
  assert.deepEqual(C.colsParse(JSON.stringify({ reading: false, other: false }), keys), { state: true, reading: false, worktok: true });
  for (const raw of [null, "", "{", "[]", "5", JSON.stringify({ reading: 0 })]) {
    assert.deepEqual(C.colsParse(raw, keys), { state: true, reading: true, worktok: true });
  }
});

// 4.4 S001 (OWNER-UX § 3): one Charts panel, groups in a fixed order, every chart in exactly one group slot.
test("chart groups follow the OWNER-UX § 3 order and no chart slot repeats", () => {
  assert.deepEqual(C.CHART_GROUPS.map((g) => g.title),
    ["Progress", "Time", "Tokens and usage", "Models", "Quality", "Timeline", "Activity"]);
  const slots = C.CHART_GROUPS.flatMap((g) => g.slots);
  assert.equal(new Set(slots).size, slots.length);
  for (const s of ["pg", "ov-burndown", "ov-burnup", "ov-completion", "det-done", "det-avg", "det-remaining", "det-current",
    "ov-pace-time", "ov-pace", "ov-phases", "det-tokens", "ov-tokens-hour", "ov-cost", "det-rungs", "ov-mix", "ov-mix-time",
    "det-quality", "det-trial", "det-verify"]) assert.ok(slots.includes(s), s);
  assert.equal(C.chartGroupOf("det-current"), "time");
  assert.equal(C.chartGroupOf("ov-cost"), "tokens");
  assert.equal(C.chartGroupOf("det-trial"), "quality");
  assert.equal(C.chartGroupOf("nope"), null);
  assert.equal(C.chartGroupDom(C.CHART_GROUPS[5]), "timeline");
  assert.equal(C.chartGroupDom(C.CHART_GROUPS[1]), "cg-time");
  assert.equal(C.chartSlotChip("det-trial"), "trial");
  assert.equal(C.chartSlotChip("det-done"), "time");
  assert.equal(C.chartSlotChip("ov-burndown"), "");
});

test("verify results per rung count passed and reopened attempts, empty without marks", () => {
  assert.deepEqual(C.verifyByRung([]), []);
  assert.deepEqual(C.verifyByRung([{ rung: "opus-high", verify: "" }, { rung: "opus-high" }]), []);
  assert.deepEqual(C.verifyByRung([
    { rung: "opus-high", verify: "✓" }, { rung: "sonnet-medium", verify: "✗✓" },
    { rung: "opus-high", verify: "!?" }, { rung: "", verify: "✓" },
  ]), [
    { rung: "opus-high", passed: 1, reopened: 1, unchecked: 1 },
    { rung: "sonnet-medium", passed: 1, reopened: 1, unchecked: 0 },
    { rung: "unknown", passed: 1, reopened: 0, unchecked: 0 },
  ]);
});

test("a chart redraws at once on its first width report, later ones wait (no flicker on live updates)", () => {
  // first report after the page is laid out: drawn at 1241 px before its neighbours were added, the grid gives 615
  assert.equal(C.resizeAction(true, 615, 1241), "now");
  assert.equal(C.resizeAction(true, 615, 615), "none"); // drawn at the right width: nothing to do
  assert.equal(C.resizeAction(true, 0, 1241), "none"); // not shown (a hidden panel): nothing to do
  assert.equal(C.resizeAction(false, 800, 615), "later"); // a window resize: debounced
  assert.equal(C.resizeAction(false, 615, 615), "none");
});
