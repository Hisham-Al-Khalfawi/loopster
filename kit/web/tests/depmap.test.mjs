// Pure-function tests for kit/web/depmap.js (FEATURES § 14.9, S019): layered layout by longest path, deterministic
// order, no overlap, 150 steps under 300 ms, hidden done steps collapse per section, the held-up chain, search,
// arrow-key navigation, fit scale floor, list/CSV rows (formula-safe through charts.js csvText), URL hash, SVG export.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const M = require("../depmap.js");
const C = require("../charts.js");

function step(id, deps, extra) {
  return Object.assign({ id, title: "Step " + id, section: "T1 — First", kind: deps === null ? "barrier" : "after", deps: deps || [],
    state: "waiting", display_state: "waiting", held_by: [], problem: null }, extra || {});
}
function data(steps) {
  const edges = [];
  steps.forEach((s) => s.deps.forEach((d) => edges.push([d, s.id])));
  return { program: "demo-prog", key: "active:demo-prog", steps, edges };
}
function overlaps(lay) {
  const n = lay.nodes;
  for (let i = 0; i < n.length; i++) for (let j = i + 1; j < n.length; j++) {
    const a = n[i], b = n[j];
    if (a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h) return [a.id, b.id];
  }
  return null;
}

test("layer = longest path; columns left to right; edges from dependency to dependent", () => {
  const d = data([step("S001", []), step("S002", ["S001"]), step("S003", ["S001"]), step("S004", ["S002", "S003"]), step("S005", [])]);
  const lay = M.layout(d);
  const L = Object.fromEntries(lay.nodes.map((n) => [n.id, n.layer]));
  assert.deepEqual(L, { S001: 0, S002: 1, S003: 1, S004: 2, S005: 0 });
  assert.ok(lay.byId.S004.x > lay.byId.S002.x && lay.byId.S002.x > lay.byId.S001.x);
  assert.equal(lay.edges.length, 4);
  assert.equal(overlaps(lay), null);
  assert.equal(lay.byId.S001.w, 132); assert.equal(lay.byId.S001.h, 40);
});

test("layout is deterministic and barycentre sweeps keep a dependent beside its dependency", () => {
  const d = data([step("A1", []), step("B1", []), step("B2", ["B1"]), step("A2", ["A1"])]);
  const one = JSON.stringify(M.layout(d).nodes.map((n) => [n.id, n.x, n.y]));
  const two = JSON.stringify(M.layout(d).nodes.map((n) => [n.id, n.x, n.y]));
  assert.equal(one, two);
  const lay = M.layout(d);
  assert.equal(lay.byId.A2.y, lay.byId.A1.y);
  assert.equal(lay.byId.B2.y, lay.byId.B1.y);
});

test("150 steps lay out in under 300 ms with no overlap; a chain of 150 barriers is one long row", () => {
  const steps = [];
  for (let i = 1; i <= 150; i++) {
    const id = "S" + String(i).padStart(3, "0"), deps = [];
    if (i > 1) deps.push("S" + String(i - 1).padStart(3, "0"));
    if (i > 7 && i % 3 === 0) deps.push("S" + String(i - 7).padStart(3, "0"));
    steps.push(step(id, deps, { section: "T" + Math.ceil(i / 12) + " — Part", state: i < 40 ? "done" : "waiting", display_state: i < 40 ? "done" : "waiting" }));
  }
  const t0 = performance.now();
  const lay = M.layout(data(steps));
  const ms = performance.now() - t0;
  assert.ok(ms < 300, "layout took " + ms + " ms");
  assert.equal(lay.nodes.length, 150);
  assert.equal(overlaps(lay), null);
  const bar = [];
  for (let i = 1; i <= 150; i++) bar.push(step("S" + i, i > 1 ? ["S" + (i - 1)] : [], { kind: "barrier" }));
  const bl = M.layout(data(bar));
  assert.equal(new Set(bl.nodes.map((n) => n.y)).size, 1);
  assert.equal(bl.cols.length, 150);
  assert.ok(M.fitScale(bl, 1200, 700) >= 11 / 12 - 1e-9); // fit never shrinks node text below 11 px
  assert.ok(M.fitScale(M.layout(data([step("S1", [])])), 1200, 700) <= 1.5);
});

test("hide done: the done steps of a section collapse into one node and their edges are dropped", () => {
  const dn = { state: "done", display_state: "done" };
  const d = data([step("S1", [], dn), step("S2", ["S1"], dn), step("S3", ["S2"]), step("S4", ["S3"], { section: "T2 — Second" })]);
  const lay = M.layout(d, { hideDone: true });
  assert.deepEqual(lay.nodes.map((n) => n.id), ["done:T1 — First", "S3", "S4"]);
  assert.equal(lay.byId["done:T1 — First"].label, "T1 · 2 done");
  assert.equal(lay.nodeOf.S2, "done:T1 — First");
  assert.deepEqual(lay.edges, [{ from: "S3", to: "S4" }]);
  assert.equal(M.layout(d).nodes.length, 4);
});

test("held-up chain: blocked/parked/deferred roots and every dependent; edges inside the chain are red", () => {
  const d = data([step("S1", [], { display_state: "blocked" }), step("S2", ["S1"], { held_by: ["S1"] }), step("S3", ["S2"]),
    step("S4", []), step("S5", ["S4"], { display_state: "parked" })]);
  const lay = M.layout(d);
  assert.deepEqual(Object.keys(lay.chain.all).sort(), ["S1", "S2", "S3", "S5"]);
  const sc = M.scene(lay, {});
  const red = sc.filter((i) => i.t === "path" && /dm-edge-chain/.test(i.c)).length;
  assert.equal(red, 2);
  const s2 = sc.find((i) => i.id === "S2");
  assert.match(s2.c, /dm-chain/); assert.match(s2.c, /dm-held/);
  assert.match(sc.find((i) => i.id === "S5").c, /dm-st-parked/);
  // selection dims everything outside the selected node's upstream and downstream chain
  const sel = M.scene(lay, { selected: "S2" });
  assert.doesNotMatch(sel.find((i) => i.id === "S1").c, /dm-dim/);
  assert.match(sel.find((i) => i.id === "S4").c, /dm-dim/);
});

test("search by id or title, case-insensitive; arrow keys move along edges and inside a column", () => {
  const d = data([step("S001", [], { title: "Write the Spec" }), step("S002", ["S001"], { title: "Graph" }), step("S003", ["S001"], { title: "Spec part two" })]);
  const lay = M.layout(d);
  assert.deepEqual(M.search(lay, "spec"), ["S001", "S003"]);
  assert.deepEqual(M.search(lay, "s002"), ["S002"]);
  assert.deepEqual(M.search(lay, "zzz"), []);
  assert.equal(M.neighbor(lay, "S001", "ArrowRight"), "S002");
  assert.equal(M.neighbor(lay, "S002", "ArrowLeft"), "S001");
  assert.equal(M.neighbor(lay, "S002", "ArrowDown"), "S003");
  assert.equal(M.neighbor(lay, "S003", "ArrowUp"), "S002");
  assert.equal(M.neighbor(lay, "S003", "ArrowDown"), null);
});

test("list and CSV rows: reduced depends_on, holds_up = closure size, formula-safe through csvText", () => {
  const d = data([step("S1", [], { title: "=cmd()" }), step("S2", ["S1"]), step("S3", ["S2"])]);
  const rows = M.csvRows(d);
  assert.deepEqual(rows[0], ["id", "title", "section", "state", "kind", "depends_on", "holds_up", "program", "topic"]); // § 14.9a: program,topic at the end
  assert.deepEqual(rows[1].slice(5, 7), ["", 2]);
  assert.deepEqual(rows[3].slice(5, 7), ["S2", 0]);
  const text = C.csvText(rows);
  assert.match(text, /^S1,'=cmd\(\)/m);
  assert.equal(M.fileName("loop-kit-5-0-dependencies", "csv"), "deps-loop-kit-5-0-dependencies.csv");
});

test("URL hash deps=<program key>[:<step>] round-trips beside other items", () => {
  const h = M.withHash("#controls=queue", "active:my-prog", "S004");
  assert.equal(h, "#controls=queue&deps=active%3Amy-prog:S004");
  assert.deepEqual(M.parseHash(h), { key: "active:my-prog", step: "S004", scope: null, topic: null });
  assert.deepEqual(M.parseHash(M.withHash("", "q:2026-12-06-x", null)), { key: "q:2026-12-06-x", step: null, scope: null, topic: null });
  assert.equal(M.withHash(h, null), "#controls=queue");
  assert.equal(M.parseHash("#controls"), null);
});

test("SVG export: standalone, inline colours, the legend, every step, escaped text", () => {
  const d = data([step("S1", [], { title: "a <b> & c", display_state: "done" }), step("S2", ["S1"], { display_state: "blocked" })]);
  const svg = M.svgText(M.layout(d), M.LIGHT, "Dependencies — demo");
  assert.match(svg, /^<svg xmlns="http:\/\/www.w3.org\/2000\/svg"/);
  assert.match(svg, /a &lt;b&gt; &amp; c/);
  assert.doesNotMatch(svg, /class=/);
  assert.match(svg, /fill="#fee2e2"/); // blocked: red fill
  for (const l of M.legend()) assert.ok(svg.includes(">" + l.text + "<"), l.text);
  assert.ok(svg.includes(">S1<") && svg.includes(">S2<"));
});
