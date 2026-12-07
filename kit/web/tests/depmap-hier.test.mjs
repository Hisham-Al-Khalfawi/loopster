// Pure-function tests for the § 14.9a F–G hierarchy and topic colours of kit/web/depmap.js (S024): idLevel over the
// id grammar, border count and the L<n> badge in the scene and the exported SVG, 🧩 with its "inserted under" tooltip,
// topic colours (neighbours differ, the same view gives the same colours, 3:1 contrast in both themes with the WCAG
// formula, one phase → none, legend rows, the striped fallback), markup in topic names exported as text.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const M = require("../depmap.js");

test("idLevel: level and parent from the id grammar", () => {
  const cases = [["S013", 1, null], ["S008a", 2, "S008"], ["S005dx", 2, "S005"], ["S013y", 2, "S013"], ["S013y6", 3, "S013y"],
    ["S005dx1", 3, "S005dx"], ["S008a1b", 4, "S008a1"], ["S008a1b2", 5, "S008a1b"], ["S0281", 1, null], ["S013y12", 3, "S013y"],
    ["X12", 1, null], ["", 1, null], ["S01-3", 1, null], ["active:x|S013y6", 3, "S013y"]];
  for (const [id, level, parent] of cases) assert.deepEqual(M.idLevel(id), { level, parent }, id);
});

function step(id, extra) {
  return Object.assign({ id, title: "Title of " + id, section: "T1 — One", deps: [], state: "waiting", display_state: "waiting", held_by: [] }, extra || {});
}
function groupOf(items, id) { return items.find((it) => it.t === "g" && it.id === id); }
function flat(it) { return [it].concat((it.k || []).flatMap(flat)); }

test("borders: level n → n borders (at most 4), 3 px apart; level 5+ gets an L<n> badge; text moves in", () => {
  const ids = ["S013", "S008a", "S013y6", "S008a1b", "S008a1b2"];
  const lay = M.layout({ program: "p", key: "active:p", steps: ids.map((id) => step(id)) });
  const items = M.scene(lay, {});
  const want = { S013: 1, S008a: 2, S013y6: 3, S008a1b: 4, S008a1b2: 4 };
  for (const id of ids) {
    const g = groupOf(items, id), all = flat(g), n = lay.byId[id];
    const boxes = all.filter((x) => x.c === "dm-box" || x.c === "dm-box-in");
    assert.equal(boxes.length, want[id], id);
    boxes.forEach((b, i) => { assert.equal(b.a.x, n.x + 3 * i); assert.equal(b.a.width, n.w - 6 * i); });
    const idText = all.find((x) => x.c === "dm-id");
    assert.ok(idText.a.x >= n.x + 8 + 3 * (want[id] - 1), id + " text inside its borders");
    const badge = all.find((x) => x.c === "dm-badge-t");
    assert.equal(badge ? badge.x : null, id === "S008a1b2" ? "L5" : null, id);
  }
  // an unchanged 4.3 node: one box, id at x + 8, no 🧩
  const top = flat(groupOf(items, "S013"));
  assert.equal(top.find((x) => x.c === "dm-id").a.x, lay.byId.S013.x + 8);
  assert.equal(top.filter((x) => x.c === "dm-ins").length, 0);
});

test("🧩 before inserted ids with its own 'inserted under' tooltip; the node tip gains that line; title cut shorter", () => {
  const long = "A long title that is cut in the node";
  const lay = M.layout({ program: "p", key: "active:p", steps: [step("S013", { title: long }), step("S013y6", { title: long })] });
  const items = M.scene(lay, {});
  const ins = flat(groupOf(items, "S013y6")), top = flat(groupOf(items, "S013"));
  const mark = ins.find((x) => x.c === "dm-ins");
  assert.equal(mark.x, M.INSERTED);
  assert.equal(mark.k[0].t, "title");
  assert.equal(mark.k[0].x, "inserted under S013y");
  assert.match(ins[1].x, /\ninserted under S013y/);
  assert.doesNotMatch(top[1].x, /inserted under/);
  const tIns = ins.find((x) => x.c === "dm-title").x, tTop = top.find((x) => x.c === "dm-title").x;
  assert.equal(tIns.length, tTop.length - 2);
});

test("Export SVG keeps the borders, the badge and the 🧩", () => {
  const lay = M.layout({ program: "p", key: "active:p", steps: ["S013", "S013y6", "S008a1b2"].map((id) => step(id)) });
  const svg = M.svgText(lay, M.LIGHT, "Dependencies");
  assert.equal((svg.match(/<rect [^>]*fill="none" stroke="#5b6470" stroke-width="1"/g) || []).length, 2 + 3); // inner borders
  assert.equal((svg.match(/<rect [^>]*rx="6" fill="#ffffff" stroke="#5b6470"/g) || []).length, 3 + 1); // outer boxes + the L5 badge
  assert.match(svg, />L5</);
  assert.match(svg, /🧩<title>inserted under S013y<\/title>/);
  assert.match(svg, /<title>inserted under S008a1b<\/title>/);
});

// ---------- topic colours ----------
function lum(hex) {
  const h = hex.replace("#", "");
  const c = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
function contrast(a, b) { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); }

test("palette: 8 Okabe–Ito hues, each at least 3:1 against the page background and the node fills of its theme", () => {
  assert.equal(M.TOPIC_PAL.length, 8);
  assert.equal(new Set(M.TOPIC_PAL.map((p) => p[1])).size, 8);
  assert.equal(new Set(M.TOPIC_PAL.map((p) => p[2])).size, 8);
  // app.css: --bg and the --dm-*-soft fills (light, dark)
  const light = ["#ffffff", "#dcfce7", "#e5e7eb", "#fee2e2", "#eef1f5"], dark = ["#0f1115", "#14361f", "#2b3039", "#4a1d1d", "#161a21"];
  for (const [name, l, d] of M.TOPIC_PAL) {
    for (const f of light) assert.ok(contrast(l, f) >= 3, name + " light on " + f + ": " + contrast(l, f).toFixed(2));
    for (const f of dark) assert.ok(contrast(d, f) >= 3, name + " dark on " + f + ": " + contrast(d, f).toFixed(2));
  }
  assert.equal(M.isDark("#0f1115"), true);
  assert.equal(M.isDark("#ffffff"), false);
  assert.equal(M.isDark("rgb(15, 17, 21)"), true);
});

function rows(n, sections, prefix) {
  const out = [];
  for (let i = 1; i <= n; i++) {
    const id = "S" + String(i).padStart(3, "0"), sec = sections[Math.floor((i - 1) * sections.length / n)];
    out.push(step(id, { section: sec, deps: i > 1 ? ["S" + String(i - 1).padStart(3, "0")] : [], topic: sec.split(" ")[0], title: (prefix || "") + id }));
  }
  return out;
}
function prog(key, slug, kind, steps) {
  return { key, slug, kind, held: false, total: steps.length, done: 0, steps, edges: steps.flatMap((s) => s.deps.map((d) => [d, s.id])) };
}
function project() {
  return { scope: "project", programs: [
    prog("a:old", "old", "archived", rows(12, ["T1 — Alpha", "T2 — Beta", "T3 — Gamma"])),
    prog("active:cur", "cur", "active", rows(16, ["T1 — First", "T2 — Second", "T3 — Third", "T4 — Fourth"])),
    prog("q:next", "next", "queued", rows(8, ["T1 — Later", "T2 — Much later"]))] };
}
function expandAll(data) { const e = {}; data.programs.forEach((p) => { e[p.key] = true; }); return e; }

test("topic colours: every drawn topic coloured, neighbours never equal, the same view gives the same colours", () => {
  const data = project(), lay = M.projectLayout(data, { expanded: expandAll(data) });
  assert.equal(lay.topics.length, 9);
  const by = {};
  lay.topics.forEach((t) => { by[t.key] = t; });
  for (const t of lay.topics) {
    assert.ok(t.nbrs.length > 0, t.key);
    for (const k of t.nbrs) assert.notEqual(by[k].colour, t.colour, t.key + " vs " + k);
    assert.equal(t.striped, false);
  }
  // previous and next in the lane are neighbours; overlapping topics of the lane above/below too
  assert.ok(by["active:cur|T2 — Second"].nbrs.includes("active:cur|T1 — First"));
  assert.ok(by["active:cur|T2 — Second"].nbrs.includes("active:cur|T3 — Third"));
  assert.ok(by["active:cur|T1 — First"].nbrs.includes("a:old|T1 — Alpha"));
  assert.ok(by["active:cur|T1 — First"].nbrs.includes("q:next|T1 — Later"));
  const again = M.projectLayout(project(), { expanded: expandAll(data) });
  assert.deepEqual(again.topics.map((t) => [t.key, t.colour]), lay.topics.map((t) => [t.key, t.colour]));
  // nodes carry their topic and draw a 4 px band in the theme's colour; the tip names the topic
  const n = lay.nodes.find((x) => x.id === "active:cur|S001"), items = M.scene(lay, { dark: true });
  const band = flat(groupOf(items, n.id)).find((x) => x.c === "dm-tband");
  assert.equal(band.a.stroke, M.TOPIC_PAL[by[n.topic].colour][2]);
  assert.equal(band.a["stroke-width"], 4);
  assert.match(flat(groupOf(items, n.id))[1].x, /\ntopic: T1 — First/);
  const light = flat(groupOf(M.scene(lay, {}), n.id)).find((x) => x.c === "dm-tband");
  assert.equal(light.a.stroke, M.TOPIC_PAL[by[n.topic].colour][1]);
});

test("topic colours also cover collapsed `· done` groups; collapsed lanes count as phases but draw no band", () => {
  const data = project();
  data.programs[1].steps.slice(0, 4).forEach((s) => { s.state = s.display_state = "done"; });
  const lay = M.projectLayout(data, { expanded: { "active:cur": true }, hideDone: true });
  assert.equal(lay.lanes.length, 3);
  assert.equal(lay.topics.length, 4);
  const grp = lay.nodes.find((x) => x.collapsed && /done:/.test(x.id));
  assert.equal(grp.topic, "active:cur|T1 — First");
  assert.ok(flat(groupOf(M.scene(lay, {}), grp.id)).some((x) => x.c === "dm-tband"));
  const laneNode = lay.nodes.find((x) => x.id === "a:old|lane");
  assert.equal(laneNode.topic, undefined);
  assert.ok(!flat(groupOf(M.scene(lay, {}), laneNode.id)).some((x) => x.c === "dm-tband"));
});

test("one phase → no colours (Phase scope and a one-program project look as in 4.3)", () => {
  const one = { scope: "project", programs: [prog("active:cur", "cur", "active", rows(8, ["T1 — First", "T2 — Second"]))] };
  const lay = M.projectLayout(one, { expanded: { "active:cur": true } });
  assert.deepEqual(lay.topics, []);
  assert.deepEqual(M.topicLegend(lay), []);
  assert.ok(!M.scene(lay, {}).flatMap(flat).some((x) => /dm-tband|dm-tswatch/.test(x.c || "")));
  assert.doesNotMatch(M.svgText(lay, M.LIGHT, "x"), />Topics</);
  const phase = M.layout({ program: "cur", key: "active:cur", steps: rows(8, ["T1 — First", "T2 — Second"]) });
  assert.ok(!M.scene(phase, {}).flatMap(flat).some((x) => /dm-tband|dm-tswatch/.test(x.c || "")));
});

test("legend rows: `<phase> · <topic> <name, 24 characters>`, live and in the exported SVG with inline colours", () => {
  const data = project();
  data.programs[0].steps[0].section = "T1 — Alpha with a much longer name than fits";
  data.programs[0].steps.slice(1, 4).forEach((s) => { s.section = data.programs[0].steps[0].section; });
  const lay = M.projectLayout(data, { expanded: expandAll(data) });
  const leg = M.topicLegend(lay);
  assert.equal(leg.length, lay.topics.length);
  assert.equal(leg[0].text, "old · T1 Alpha with a much longe…");
  assert.equal(leg.find((l) => l.key === "q:next|T2 — Much later").text, "next · T2 Much later");
  const svg = M.svgText(lay, M.LIGHT, "Dependencies");
  assert.match(svg, />Topics</);
  for (const l of leg) assert.ok(svg.includes(">" + l.text + "<"), l.text);
  assert.ok(svg.includes('stroke="' + M.TOPIC_PAL[leg[0].colour][1] + '"'));
  const dark = M.svgText(lay, Object.assign({}, M.LIGHT, { bg: "#0f1115" }), "Dependencies");
  assert.ok(dark.includes('stroke="' + M.TOPIC_PAL[leg[0].colour][2] + '"'));
});

test("striped fallback: when all 8 colours are taken by neighbours the least used one is taken, striped", () => {
  const n = 9, nbrs = [];
  for (let i = 0; i < n; i++) nbrs.push([...Array(n).keys()].filter((j) => j !== i));
  const out = M.greedyColours(nbrs);
  assert.deepEqual(out.slice(0, 8).map((c) => c.colour), [0, 1, 2, 3, 4, 5, 6, 7]);
  assert.ok(out.slice(0, 8).every((c) => !c.striped));
  assert.deepEqual(out[8], { colour: 0, striped: true });
  const n2 = [[1], [0, 2], [1]];
  assert.deepEqual(M.greedyColours(n2).map((c) => c.colour), [0, 1, 0]);
});

test("a topic name or step title holding markup is exported as text", () => {
  const data = project(), bad = "T9 — <img src=x onerror=alert(1)>";
  data.programs[2].steps.forEach((s) => { s.section = bad; s.title = "<img src=x onerror=alert(2)>"; });
  const lay = M.projectLayout(data, { expanded: expandAll(data) });
  const svg = M.svgText(lay, M.LIGHT, "Dependencies");
  assert.doesNotMatch(svg, /<img/);
  assert.match(svg, /&lt;img src=x onerror=alert\(1\)&gt;/);
});
