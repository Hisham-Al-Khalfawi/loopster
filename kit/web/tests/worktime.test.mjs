// OWNER-UX § 6i: kit/web/worktime.js on the shared cases (worktime_cases.json, also run by test_worktime.py):
// the invariant "parent = sum of its children, to the second" for steps, topics, the program and the build.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const here = dirname(fileURLToPath(import.meta.url));
const WT = require(join(here, "..", "worktime.js"));
const NEST = require(join(here, "..", "nest.js"));
const CASES = JSON.parse(readFileSync(join(here, "worktime_cases.json"), "utf8")).cases;

test("shared cases: steps, topics, program and wall clock", () => {
  for (const c of CASES) {
    const r = WT.program(c.steps, c.now);
    assert.deepEqual(r.steps, c.expect.steps, c.name);
    assert.deepEqual(r.topics.slice(0, c.expect.topics.length), c.expect.topics, c.name);
    assert.equal(r.program, c.expect.program, c.name);
    assert.equal(WT.wall(c.steps.flatMap((s) => s.spans || []), c.now), c.expect.wall, c.name);
  }
});

test("invariant: every parent equals the sum of its children, to the second, at every tick", () => {
  for (const c of CASES) {
    for (let dt = 0; dt < 5; dt++) { // the 1 s ticker: same rule each second
      const now = c.now + dt, r = WT.program(c.steps, now);
      const par = NEST.parents(c.steps.map((s) => s.id)), kids = NEST.children(par);
      for (const s of c.steps) {
        const own = WT.stepSecs(s.secs, s.run_started, now);
        assert.equal(r.steps[s.id], own + (kids[s.id] || []).reduce((a, k) => a + r.steps[k], 0), c.name + " " + s.id);
      }
      assert.equal(r.program, r.topics.reduce((a, b) => a + b, 0), c.name);
      assert.equal(WT.build([r.program, 5]), r.program + 5);
    }
  }
});

test("running steps advance by one second per tick; finished ones stay", () => {
  const c = CASES.find((x) => x.name === "three levels");
  const a = WT.program(c.steps, c.now), b = WT.program(c.steps, c.now + 1);
  assert.equal(b.steps.S013y1 - a.steps.S013y1, 1);
  assert.equal(b.steps.S013 - a.steps.S013, 1);
  assert.equal(b.program - a.program, 1);
  assert.equal(b.steps.S014, a.steps.S014);
});

test("stepSecs and wallText", () => {
  assert.equal(WT.stepSecs(null), 0);
  assert.equal(WT.stepSecs(59.5), 60);
  assert.equal(WT.stepSecs(10, 100, 130.7), 40);
  assert.equal(WT.stepSecs(10, 200, 130), 10);
  assert.equal(WT.wallText(100, 60, String), "wall 60");
  assert.equal(WT.wallText(100, 100, String), "");
});
