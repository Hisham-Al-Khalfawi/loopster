// Step state dots and parent triangles (OWNER-UX § 6l, 4.5 S007): kit/web/stepstate.js on the cases shared with
// kit/engine/stepstate.py (stepstate_cases.json): every state, every precedence pair, parallel children, three levels.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const SS = require("../stepstate.js");
const CASES = JSON.parse(readFileSync(new URL("./stepstate_cases.json", import.meta.url), "utf8"));

test("every state agrees with the Python helper", () => {
  const keys = new Set();
  for (const c of CASES.states) {
    const got = SS.stepState(c.in);
    assert.equal(got.key, c.key, c.name);
    assert.equal(got.text, c.text, c.name);
    keys.add(got.key);
  }
  assert.deepEqual([...keys].sort(), [...SS.KEYS].sort());
});

test("every precedence pair", () => {
  for (const c of CASES.rollups) assert.equal(SS.rollup(c.in), c.key, c.name);
  const order = ["halt", "retry", "run"];
  order.forEach((hi, i) => {
    for (const lo of order.slice(i + 1).concat(["done", "todo"])) {
      assert.equal(SS.rollup([lo, hi]), hi); assert.equal(SS.rollup([hi, lo]), hi);
    }
  });
});

test("three levels", () => {
  for (const c of CASES.trees) assert.deepEqual(SS.treeRollup(c.steps, c.parents), c.want, c.name);
});

test("labels, blinking and bad input", () => {
  assert.equal(SS.stepState(null).key, "todo");
  assert.equal(SS.rollup(["odd"]), "todo");
  assert.equal(SS.blinks("run"), true); assert.equal(SS.blinks("retry"), true);
  assert.equal(SS.blinks("done"), false); assert.equal(SS.blinks("halt"), false); assert.equal(SS.blinks("todo"), false);
  assert.equal(SS.rollupText("halt"), "a sub-step is halted");
  assert.equal(SS.rollupText("done"), "all finished");
  // the shared blink clock: a negative delay that puts every mark on the same phase of one 2 s cycle
  assert.equal(SS.blinkDelay(0), "0ms"); assert.equal(SS.blinkDelay(2500), "-500ms"); assert.equal(SS.blinkDelay(4000), "0ms");
});
