// OWNER-UX § 6n.1 (4.7 S008c): the tests level on the page — the tree badge, the source in words, the override
// rows of the Overrides panel, the targets the Tests field accepts, the POST body, and the editor's {tests:…} tag.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const D = require("../drawer.js");
const E = require("../editor.js");

test("the five levels, amber only for fast and off", () => {
  assert.deepEqual(D.TESTS_LEVELS, ["full", "smart", "changed", "fast", "off"]);
  assert.equal(D.testsAmber("fast"), true);
  assert.equal(D.testsAmber("off"), true);
  assert.equal(D.testsAmber("changed"), false);
  assert.equal(D.testsAmber("full"), false);
});

test("testsBadge: none at the platform default, a badge when the level differs", () => {
  assert.equal(D.testsBadge("smart", "LOOPSTER_TESTS", "smart"), null);
  assert.equal(D.testsBadge("full", "LOOPSTER_TESTS_AT_REVIEW", "full"), null);
  assert.equal(D.testsBadge(null, null, "smart"), null);
  assert.equal(D.testsBadge("bogus", "tag", "smart"), null);
  const b = D.testsBadge("changed", "override:S012", "smart");
  assert.equal(b.text, "tests changed");
  assert.equal(b.amber, false);
  assert.match(b.title, /override of step S012/);
  assert.match(b.title, /default for this step is smart/);
  const f = D.testsBadge("fast", "tag", "smart");
  assert.equal(f.amber, true);
  assert.equal(D.testsBadge("off", "override:T3", "full").amber, true);
  // a tag that says what the settings say anyway is no difference
  assert.equal(D.testsBadge("smart", "tag", "smart"), null);
});

test("testsSource says each source in words", () => {
  assert.equal(D.testsSource("override:S012a"), "override of step S012a");
  assert.equal(D.testsSource("override:T3"), "override of topic T3");
  assert.equal(D.testsSource("override:loop-kit-4-7-behaviour-tests"), "override of the whole phase loop-kit-4-7-behaviour-tests");
  assert.match(D.testsSource("tag"), /tag/);
  assert.match(D.testsSource("LOOPSTER_TESTS_AT_REVIEW"), /review and release/);
  assert.match(D.testsSource("LOOPSTER_TESTS"), /project setting/);
  assert.equal(D.testsSource(""), "unknown");
});

test("testsOverrideRows: sorted [slug, target, level], junk dropped", () => {
  assert.deepEqual(D.testsOverrideRows(null), []);
  assert.deepEqual(D.testsOverrideRows({ b: { S2: "full", T1: "changed" }, a: { a: "fast", S9: 3 }, c: "x" }),
    [["a", "a", "fast"], ["b", "S2", "full"], ["b", "T1", "changed"]]);
});

test("testsTargetOk: a step id, a topic id or the phase's own slug", () => {
  assert.equal(D.testsTargetOk("S012", "p"), true);
  assert.equal(D.testsTargetOk(" S012a ", "p"), true);
  assert.equal(D.testsTargetOk("T3", "p"), true);
  assert.equal(D.testsTargetOk("my-phase", "my-phase"), true);
  assert.equal(D.testsTargetOk("other", "my-phase"), false);
  assert.equal(D.testsTargetOk("", "my-phase"), false);
  assert.equal(D.testsTargetOk("s012", "p"), false);
  assert.equal(D.testsTargetOk("S012; rm", "p"), false);
});

test("testsRequest: set with a level, clear only the tests kind without one", () => {
  assert.deepEqual(D.testsRequest("p", "S012", "full"),
    { op: "override", verb: "set", program: "p", target: "S012", tests: "full" });
  assert.deepEqual(D.testsRequest("p", " T3 ", ""),
    { op: "override", verb: "clear", kind: "tests", program: "p", target: "T3" });
  assert.deepEqual(D.testsRequest("p", "p", null),
    { op: "override", verb: "clear", kind: "tests", program: "p", target: "p" });
});

test("the editor writes tests: in the tag after tok, before after: and par", () => {
  const st = { id: "S001", mark: " ", text: "Do it.", rung: "opus-high", est: "12m", tok: "3M", tests: "changed",
    par: true, after: ["S000"], files: "", verify: "", tag_raw: "", notes: [] };
  assert.equal(E.stepLine(st), "- [ ] **S001** {rung:opus-high est:12m tok:3M tests:changed after:S000 par} Do it.");
  E.setField(st, "tests", "");
  assert.equal(E.stepLine(st), "- [ ] **S001** {rung:opus-high est:12m tok:3M after:S000 par} Do it.");
  const raw = Object.assign({}, st, { tag_raw: "{rung:opus-high odd:1}" });
  E.setField(raw, "tests", "full");
  assert.equal(raw.tag_raw, "", "a tag field edit replaces a raw tag");
  assert.match(E.stepLine(raw), /tests:full/);
});
