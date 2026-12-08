// Pure-function tests for the § 14.9a E scopes of kit/web/depmap.js (S023): Project lanes in run order, unique node
// ids over programs that share step ids, collapse and the summary node, the default expansion within the node
// limit, refusing an expansion past it, the 400-node limit and its message in any scope, a 400-node project under
// 600 ms with no overlap, hash round trip with dscope/dtopic, CSV program/topic columns, file names per scope,
// markup in titles exported as text.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const M = require("../depmap.js");

function rows(n, opts) {
  opts = opts || {};
  const out = [];
  for (let i = 1; i <= n; i++) {
    const id = "S" + String(i).padStart(3, "0"), st = opts.state ? opts.state(i) : "waiting";
    out.push({ id, title: (opts.title || "Step ") + id, section: i <= n / 2 ? "T1 — First" : "T2 — Second",
      deps: i > 1 ? ["S" + String(i - 1).padStart(3, "0")] : [], state: st, display_state: st, held_by: [], problem: null,
      topic: i <= n / 2 ? "T1" : "T2" });
  }
  return out;
}
function prog(key, slug, kind, n, opts) {
  const steps = n === null ? null : rows(n, opts);
  const edges = steps ? steps.flatMap((s) => s.deps.map((d) => [d, s.id])) : null;
  const done = steps ? steps.filter((s) => s.display_state === "done").length : 4;
  return { key, slug, kind, held: !!(opts && opts.held), total: steps ? steps.length : 4, done, steps, edges };
}
function project() {
  return { scope: "project", programs: [
    prog("a:2026-11-01-old", "old", "archived", null),
    prog("a:2026-12-01-older", "older", "archived", 4, { state: () => "done" }),
    prog("active:demo", "demo", "active", 6, { state: (i) => (i === 3 ? "blocked" : i < 3 ? "done" : "waiting") }),
    prog("q:010-next", "next", "queued", 4),
    prog("q:020-held", "held", "queued", 2, { held: true })], total: 20, limit: 2000, truncated: true, message: "m" };
}
function overlaps(lay) {
  const n = lay.nodes;
  for (let i = 0; i < n.length; i++) for (let j = i + 1; j < n.length; j++) {
    const a = n[i], b = n[j];
    if (a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h) return [a.id, b.id];
  }
  return null;
}

test("project scope: one lane per program in run order, unique ids, arrows only inside lanes", () => {
  const d = project(), exp = { "a:2026-12-01-older": true, "active:demo": true, "q:010-next": true, "q:020-held": true };
  const lay = M.projectLayout(d, { expanded: exp });
  assert.deepEqual(lay.lanes.map((l) => [l.key, l.kind, l.expanded]), [
    ["a:2026-11-01-old", "archived", false], ["a:2026-12-01-older", "archived", true], ["active:demo", "active", true],
    ["q:010-next", "queued", true], ["q:020-held", "held", true]]);
  for (let i = 1; i < lay.lanes.length; i++) assert.ok(lay.lanes[i].y >= lay.lanes[i - 1].y + lay.lanes[i - 1].h + 32);
  assert.ok(lay.lanes.every((l) => l.x === lay.lanes[0].x));
  const ids = lay.nodes.map((n) => n.id);
  assert.equal(new Set(ids).size, ids.length);
  assert.ok(lay.byId["active:demo|S001"] && lay.byId["q:010-next|S001"]);
  assert.equal(lay.byId["active:demo|S001"].label, "S001");
  assert.ok(lay.edges.every((e) => e.from.split("|")[0] === e.to.split("|")[0]));
  assert.equal(lay.edges.length, 3 + 5 + 3 + 1);
  assert.equal(overlaps(lay), null);
  const lane = lay.lanes[2];
  assert.ok(lay.nodes.filter((n) => n.lane === "active:demo").every((n) => n.y >= lane.y && n.y + n.h <= lane.y + lane.h));
});

test("a collapsed lane is one summary node in its worst state, without arrows; a summary program cannot expand", () => {
  const d = project(), lay = M.projectLayout(d, { expanded: {} });
  assert.equal(lay.nodes.length, 5);
  assert.equal(lay.edges.length, 0);
  const act = lay.byId["active:demo|lane"];
  assert.equal(act.collapsed, true);
  assert.equal(act.state, "blocked");
  assert.equal(act.label, "demo · 2/6");
  assert.equal(lay.nodeOf["active:demo|S004"], "active:demo|lane");
  assert.equal(lay.byId["a:2026-12-01-older|lane"].state, "done");
  const sum = M.projectLayout(d, { expanded: { "a:2026-11-01-old": true } });
  assert.equal(sum.lanes[0].expanded, false);
  assert.equal(sum.lanes[0].summary, true);
  const items = M.scene(lay, {});
  const toggles = items.filter((it) => it.c && it.c.indexOf("dm-lane") === 0).map((it) => it.k[1].a);
  assert.deepEqual(toggles.map((a) => [a["data-lane"], a["aria-expanded"], a.role]).slice(0, 2),
    [["a:2026-11-01-old", "false", "button"], ["a:2026-12-01-older", "false", "button"]]);
});

test("default expansion: the active lane, then queued, then archived newest first, within the node limit", () => {
  const d = project();
  assert.deepEqual(M.defaultLanes(d, false), { "active:demo": true, "q:010-next": true, "q:020-held": true, "a:2026-12-01-older": true });
  // limit 12: 5 lanes; active adds 5 → 10; next adds 3 → 13 > 12 (skipped); held adds 1 → 11; older adds 3 → 14 (skipped)
  assert.deepEqual(M.defaultLanes(d, false, 12), { "active:demo": true, "q:020-held": true });
  assert.equal(M.drawnCount(d, { "active:demo": true }, false), 10);
  assert.equal(M.drawnCount(d, { "active:demo": true }, true), 9);        // S001, S002 → one `T1 · 2 done` group
  assert.equal(M.canExpand(d, { "active:demo": true }, "q:010-next", false, 12), false);
  assert.equal(M.canExpand(d, { "active:demo": true }, "q:020-held", false, 12), true);
  assert.match(M.LANE_MSG, /^Too many steps on screen \(limit 400\): collapse a phase first or turn on Hide done\.$/);
});

test("node limit: 400 nodes drawn in display order with the message, in any scope", () => {
  const big = { program: "big", key: "active:big", steps: rows(450) };
  big.edges = big.steps.flatMap((s) => s.deps.map((x) => [x, s.id]));
  const lay = M.limitNodes(M.layout(big), 400);
  assert.equal(lay.nodes.length, 400);
  assert.equal(lay.nodes[399].id, "S400");
  assert.ok(lay.edges.every((e) => lay.byId[e.from] && lay.byId[e.to]));
  assert.equal(lay.message, "Showing 400 of 450 steps. Collapse a phase, turn on Hide done, or pick Phase, Topic or Step.");
  assert.equal(M.limitNodes(M.layout({ steps: rows(5) }), 400).message, undefined);
});

test("a 400-node project lays out under 600 ms with no overlap", () => {
  const d = { programs: [] };
  for (let k = 0; k < 4; k++) d.programs.push(prog("a:p" + k, "p" + k, k === 3 ? "active" : "archived", 99));
  const exp = M.defaultLanes(d, false);
  assert.equal(Object.keys(exp).length, 4);
  const t0 = performance.now();
  const lay = M.projectLayout(d, { expanded: exp });
  M.scene(lay, {});
  assert.ok(performance.now() - t0 < 600, "took " + (performance.now() - t0));
  assert.equal(lay.nodes.length, 396);
  assert.equal(overlaps(lay), null);
});

test("hash: dscope and dtopic round trip; Phase scope keeps the 4.3 hash", () => {
  const h = M.withHash("#x=1", "active:loop-kit-4-4-layout", null, "topic", "T1 — a&b");
  assert.equal(h, "#x=1&deps=active%3Aloop-kit-4-4-layout&dscope=topic&dtopic=T1%20%E2%80%94%20a%26b");
  assert.deepEqual(M.parseHash(h), { key: "active:loop-kit-4-4-layout", step: null, scope: "topic", topic: "T1 — a&b" });
  assert.equal(M.withHash(h, "active:demo", "S003", "phase"), "#x=1&deps=active%3Ademo:S003");
  assert.deepEqual(M.parseHash("#deps=active%3Ademo:S003&dscope=step"), { key: "active:demo", step: "S003", scope: "step", topic: null });
  assert.equal(M.parseHash("#deps=active%3Ademo&dscope=bogus").scope, null);
  assert.equal(M.withHash(h, null), "#x=1");
});

test("CSV adds program and topic at the end; List rows of the project use the bare step ids", () => {
  const all = M.projectSteps(project());
  const csv = M.csvRows(all);
  assert.deepEqual(csv[0].slice(-2), ["program", "topic"]);
  const r = csv.find((x) => x[7] === "active:demo" && x[0] === "S002");
  assert.deepEqual([r[5], r[8]], ["S001", "T1"]);
  const phase = M.csvRows({ key: "active:demo", program: "demo", steps: rows(2) });
  assert.deepEqual(phase[1].slice(-2), ["active:demo", "T1"]);
});

test("file names per scope", () => {
  assert.equal(M.fileName("demo", "svg"), "deps-demo.svg");
  assert.equal(M.fileName("demo", "svg", "phase", "x"), "deps-demo.svg");
  assert.equal(M.fileName("demo", "csv", "project"), "deps-project.csv");
  assert.equal(M.fileName("demo", "svg", "topic", "T1"), "deps-demo-t1.svg");
  assert.equal(M.fileName("demo", "csv", "step", "S013y6"), "deps-demo-s013y6.csv");
});

test("a title or phase holding markup is exported as text", () => {
  const d = project();
  d.programs[2].slug = "<img src=x onerror=alert(1)>";
  d.programs[2].steps[3].title = "<img src=x onerror=alert(2)>";
  const svg = M.svgText(M.projectLayout(d, { expanded: { "active:demo": true } }), M.LIGHT, "Dependencies — project");
  assert.ok(!/<img/.test(svg));
  assert.ok(svg.indexOf("&lt;img src=x onerror=alert(1)&gt;") >= 0);
});

test("export titles and the list caption name the scope, never the phase or project (4.10.1 S003)", () => {
  const data = { program: "4.4-layout" };
  assert.equal(M.scopeTitle({ scope: "phase", key: "4.4-layout", data }), "");
  assert.equal(M.scopeTitle({ scope: "project", key: "4.4-layout", data }), "");
  assert.equal(M.scopeTitle({ scope: "topic", key: "4.4-layout", data, topic: "T1" }), "topic T1");
  assert.equal(M.scopeTitle({ scope: "step", key: "4.4-layout", data, focus: "S003" }), "step S003");
  assert.equal(M.exportTitle({ scope: "phase", key: "4.4-layout", data }), "Dependencies");
  assert.equal(M.exportTitle({ scope: "topic", key: "4.4-layout", data, topic: "T1" }), "Dependencies — topic T1");
  assert.equal(M.listCaption({ scope: "phase", key: "4.4-layout", data }), "Steps of this phase in file order");
  assert.equal(M.listCaption({ scope: "project", key: "4.4-layout", data }), "Steps of this project in file order");
  assert.equal(M.listCaption({ scope: "step", key: "4.4-layout", data, focus: "S003" }), "Steps of step S003 in file order");
  for (const sc of ["phase", "project", "topic", "step"]) {
    const d = { scope: sc, key: "4.4-layout", data, topic: "T1", focus: "S003" };
    assert.doesNotMatch(M.exportTitle(d) + M.listCaption(d), /4\.4-layout|acme/);
  }
});
