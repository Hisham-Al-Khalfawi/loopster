// Nested steps (OWNER-UX § 6h, 4.5 S004): kit/web/nest.js on the cases shared with kit/engine/nesting.py
// (nesting_cases.json: the owner's examples and the step ids of every archived program), the tree layout
// (children under parents, cross-topic children, three levels), the filtered re-rooting, the roll-up and the
// forced-open rule.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const N = require("../nest.js");
const CASES = JSON.parse(readFileSync(new URL("./nesting_cases.json", import.meta.url), "utf8")).cases;

test("shared cases agree with the Python helper", () => {
  assert.ok(CASES.length >= 12);
  for (const c of CASES) {
    const par = N.parents(c.ids), got = {};
    for (const [k, v] of Object.entries(par)) if (v) got[k] = v;
    assert.deepEqual(got, c.parents, c.name);
    for (const id of c.ids) assert.equal(N.parentOf(id, c.ids), c.parents[id] || null, c.name + " " + id);
    for (const [id, want] of Object.entries(c.paths || {})) assert.equal(N.pathText(id, par), want, c.name);
  }
});

test("owner examples", () => {
  const par = N.parents(["S013", "S013y", "S013y1", "S028", "S028a", "S028dx", "S0281"]);
  assert.equal(par.S028a, "S028"); assert.equal(par.S028dx, "S028"); assert.equal(par.S013y1, "S013y");
  assert.equal(par.S0281, null); assert.equal(N.depth("S013y1", par), 2);
  assert.deepEqual(N.path("S013y1", par), ["S013", "S013y", "S013y1"]);
  assert.deepEqual(N.children(par).S028, ["S028a", "S028dx"]);
});

test("layout: children under parents at every depth, a cross-topic child in its parent's topic", () => {
  const items = [
    { id: "S001", topic: 0 }, { id: "S002", topic: 0 }, { id: "S002a", topic: 0 }, { id: "S003", topic: 0 },
    { id: "S004", topic: 1 }, { id: "S002b", topic: 1 }, { id: "S002b1", topic: 1 }, { id: "S0021", topic: 1 }];
  const L = N.layout(items);
  assert.deepEqual(L[0].map((r) => [r.id, r.depth, r.home]), [
    ["S001", 0, null], ["S002", 0, null], ["S002a", 1, null], ["S002b", 1, 1], ["S002b1", 2, 1], ["S003", 0, null]]);
  assert.deepEqual(L[1].map((r) => r.id), ["S004", "S0021"]);
  assert.equal(L[0][1].hasKids, true); assert.equal(L[0][3].hasKids, true); assert.equal(L[0][4].hasKids, false);
  // every step once
  assert.equal(L[0].length + L[1].length, items.length);
});

test("prune: a shown child whose parent is filtered out moves up", () => {
  const items = [{ id: "S002", topic: 0 }, { id: "S002a", topic: 0 }, { id: "S002a1", topic: 0 }, { id: "S003", topic: 0 }];
  const L = N.layout(items)[0], par = N.parents(items.map((x) => x.id));
  const keep = new Set(["S002", "S002a1", "S003"]);
  const P = N.prune(L, (id) => keep.has(id), par);
  assert.deepEqual(P.map((r) => [r.id, r.depth, r.parent]), [["S002", 0, null], ["S002a1", 1, "S002"], ["S003", 0, null]]);
  assert.equal(P[0].hasKids, true);
  const Q = N.prune(L, (id) => id !== "S002", par);
  assert.deepEqual(Q.map((r) => [r.id, r.depth]), [["S002a", 0], ["S002a1", 1], ["S003", 0]]);
});

test("roll-up and forced open", () => {
  const r = N.rollup([{ state: "done" }, { state: "done" }, { state: "running" }, { state: "pending", marks: ["parked"] }, { state: "pending" }]);
  assert.equal(r.n, 5); assert.equal(r.done, 2);
  assert.equal(r.text, "2/5 sub-steps done · ▶ a sub-step runs · ⏸ a sub-step waits");
  assert.equal(N.rollup([{ state: "done" }]).text, "1/1 sub-step done");
  assert.equal(N.forcedOpen([{ state: "done" }, { state: "pending" }]), false);
  assert.equal(N.forcedOpen([{ state: "finishing" }]), true);
  assert.equal(N.forcedOpen([{ state: "pending", marks: ["waiting"] }]), true);
  assert.equal(N.runsIn("T4 — Live screen"), "runs in T4");
  assert.equal(N.runsIn("Extras"), "runs in Extras");
});
