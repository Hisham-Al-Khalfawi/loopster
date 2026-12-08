// Pure-function tests for kit/web/editor.js (4.1 S021, FEATURES § 9.7): render, reorder, renumber, estimate totals.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { spawnSync } from "node:child_process";
import { readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

const require = createRequire(import.meta.url);
const E = require("../editor.js");
const HERE = path.dirname(fileURLToPath(import.meta.url));
const KIT = path.resolve(HERE, "..", "..");

function draft2() {
  const d = E.blankDraft();
  d.sections.shift(); // the Context loading section (no steps)
  d.sections[0].steps.push(E.newStep("S002"));
  d.sections.push({ title: "T2 — Second", context: "Context: x.", blank_before: true, steps: [E.newStep("S003"), E.newStep("S004")] });
  return d;
}
const ids = (d) => d.sections.map((s) => s.steps.map((x) => x.id).join(",")).join("|");

test("stepLine and render follow engine/common.py's text", () => {
  const st = Object.assign(E.newStep("S007"), { text: "Do it.", rung: "opus-high", est: "14m", tok: "3.0M", after: ["S001", "S002"], par: true,
    files: "`a.py`", verify: "tests pass" });
  assert.equal(E.stepLine(st), "- [ ] **S007** {rung:opus-high est:14m tok:3.0M after:S001,S002 par} Do it. Files: `a.py` Verify: tests pass");
  st.tag_raw = "{rung:opus-high odd}";
  assert.equal(E.stepLine(st), "- [ ] **S007** {rung:opus-high odd} Do it. Files: `a.py` Verify: tests pass");
  E.setField(st, "est", "10m");
  assert.equal(st.tag_raw, "");
  assert.equal(st.est_auto, false);
  const d = E.blankDraft(); d.slug = "demo"; d.title = "Demo"; d.sections[1].steps[0].text = "First.";
  assert.equal(E.render(d), "<!-- program: demo -->\n# Loopster tasks — Demo\n\n## Context loading\n- `cat loopster/RULES.md` (project rules).\n\n" +
    "## T1 — First topic\n\n- [ ] **S001** First.\n");  // empty context = one blank line, as in Python
});

test("render matches the Python renderer on every template (draft_parse → JS render = text)", (t) => {
  const dir = path.join(KIT, "templates");
  let names = [];
  try { names = readdirSync(dir).filter((n) => n.endsWith(".md")); } catch (e) { names = []; }
  if (!names.length) { t.skip("no templates"); return; }
  const py = "import json,sys;sys.path.insert(0,sys.argv[1]);import common;" +
    "print(json.dumps([[open(f).read(),common.draft_parse(open(f).read())] for f in sys.argv[2:]]))";
  const r = spawnSync("python3", ["-B", "-c", py, path.join(KIT, "engine"), ...names.map((n) => path.join(dir, n))], { encoding: "utf8" });
  if (r.status !== 0) { t.skip("python3 not available: " + r.stderr.slice(0, 200)); return; }
  for (const [text, d] of JSON.parse(r.stdout)) assert.equal(E.render(d), text.replace(/\n*$/, "\n"));
});

test("moveStep: within a section, across section ends, and stops at the ends", () => {
  const d = draft2();
  assert.deepEqual(E.moveStep(d, 0, 0, 1), { si: 0, ti: 1 });
  assert.equal(ids(d), "S002,S001|S003,S004");
  assert.deepEqual(E.moveStep(d, 0, 1, 1), { si: 1, ti: 0 });
  assert.equal(ids(d), "S002|S001,S003,S004");
  assert.deepEqual(E.moveStep(d, 1, 0, -1), { si: 0, ti: 1 });
  assert.equal(ids(d), "S002,S001|S003,S004");
  assert.equal(E.moveStep(d, 0, 0, -1), null);
  assert.equal(E.moveStep(d, 1, 1, 1), null);
});

test("moveSection and moveTo (drag and drop)", () => {
  const d = draft2();
  assert.equal(E.moveSection(d, 0, 1), 1);
  assert.equal(ids(d), "S003,S004|S001,S002");
  assert.equal(E.moveSection(d, 0, -1), null);
  assert.deepEqual(E.moveTo(d, { si: 0, ti: 0 }, { si: 0, ti: 2 }), { si: 0, ti: 1 });  // to the end of its own section
  assert.equal(ids(d), "S004,S003|S001,S002");
  assert.deepEqual(E.moveTo(d, { si: 1, ti: 1 }, { si: 0, ti: 0 }), { si: 0, ti: 0 });
  assert.equal(ids(d), "S002,S004,S003|S001");
});

test("renumber gives S001… in file order and follows after: references", () => {
  const d = draft2();
  E.moveSection(d, 0, 1);  // S003,S004 | S001,S002
  d.sections[1].steps[1].after = ["S004", "S009"];
  d.sections[1].steps[1].tag_raw = "{after:S004,S009}";
  const map = E.renumber(d);
  assert.equal(ids(d), "S001,S002|S003,S004");
  assert.equal(map.S004, "S002");
  assert.deepEqual(d.sections[1].steps[1].after, ["S002"]);
  assert.equal(d.sections[1].steps[1].tag_raw, "");
  assert.equal(E.nextId(d), "S005");
});

test("afterChoices offers earlier steps only; keyMove reads Alt and Alt+Shift arrows", () => {
  const d = draft2();
  assert.deepEqual(E.afterChoices(d, 1, 1), ["S001", "S002", "S003"]);
  assert.deepEqual(E.afterChoices(d, 0, 0), []);
  assert.deepEqual(E.keyMove({ altKey: true, key: "ArrowUp" }), { kind: "step", dir: -1 });
  assert.deepEqual(E.keyMove({ altKey: true, shiftKey: true, key: "ArrowDown" }), { kind: "section", dir: 1 });
  assert.equal(E.keyMove({ key: "ArrowUp" }), null);
  assert.equal(E.keyMove({ altKey: true, ctrlKey: true, key: "ArrowUp" }), null);
});

test("estimate totals, per-step lookup, lint issues by step and formats", () => {
  const est = { steps: [{ id: "S001", rung: "opus-high", minutes: 14, tokens: 3e6, est_auto: true, tok_auto: false }],
    total: { steps: 3, minutes: 95.5, tokens: 4200000 },
    per_rung: { "opus-high": { steps: 1, minutes: 14, tokens: 3e6 }, "sonnet-medium": { steps: 2, minutes: 81.5, tokens: 1.2e6 } } };
  const t = E.estTotals(est);
  assert.equal(t.steps, 3); assert.equal(t.auto, 1);
  assert.deepEqual(t.rows.map((r) => r.rung), ["sonnet-medium", "opus-high"]);
  assert.equal(E.estFor(est, "S001").minutes, 14);
  assert.equal(E.estFor(est, "S404"), null);
  assert.deepEqual(E.estTotals(null), { steps: 0, minutes: 0, tokens: 0, rows: [], auto: 0 });
  const by = E.issuesByStep({ errors: [{ id: "E5", step: "S001", line: 4, msg: "bad rung" }, { id: "E1", step: null, line: 2, msg: "x" }],
    warnings: [{ id: "W5", step: "S001", line: 4, msg: "shared files" }] });
  assert.deepEqual(by.S001.map((i) => i.kind + ":" + i.id), ["error:E5", "warning:W5"]);
  assert.equal(by._.length, 1);
  assert.equal(E.fmtMin(95.5), "1h 36m"); assert.equal(E.fmtMin(14), "14m");
  assert.equal(E.fmtTok(3e6), "3.0M"); assert.equal(E.fmtTok(4500), "5k"); assert.equal(E.fmtTok(12), "12");
});

test("slug, note line, submit target and base text", () => {
  assert.equal(E.slugify("  Loop Kit 4.1: Editor! "), "loop-kit-4-1-editor");
  assert.ok(E.validSlug("a-b1")); assert.ok(!E.validSlug("-a")); assert.ok(!E.validSlug("A"));
  assert.equal(E.noteLine("  check   the port ", "2026-12-06"), "  - Note from owner (2026-12-06): check the port");
  assert.equal(E.target({ base: "new" }), "queue");
  assert.equal(E.target({ base: "queued:002-x.md" }), "queued:002-x.md");
  assert.equal(E.target({ base: "running" }), "running");
  assert.equal(E.baseText("queued:002-x.md"), "queued 002-x.md");
});

test("nestInfo: sub-steps under their parent, read-only (OWNER-UX § 6h, 4.5 S005)", () => {
  const N = require("../nest.js");
  const d = E.blankDraft();
  d.sections.shift();
  d.sections[0].title = "T1 — First";
  d.sections[0].steps = ["S001", "S002", "S002a", "S002a1", "S0021"].map(E.newStep);
  d.sections.push({ title: "T2 — Second", context: "", blank_before: true, steps: ["S003", "S002b"].map(E.newStep) });
  const n = E.nestInfo(d, N);
  assert.deepEqual([n.S001.depth, n.S002.depth, n.S002a.depth, n.S002a1.depth, n.S0021.depth, n.S002b.depth], [0, 0, 1, 2, 0, 1]);
  assert.equal(n.S002a1.path, "S002 › S002a › S002a1");
  assert.equal(n.S002a1.parent, "S002a");
  assert.equal(n.S0021.parent, null);
  assert.deepEqual(n.S002.kids, ["S002a", "S002b"]);
  assert.equal(n.S002.desc, 3);
  assert.equal(n.S002b.away, "T1"); // shown in the tree under its parent in T1
  assert.equal(n.S002a.away, null);
  assert.equal(E.nestText(n.S002b), "sub-step of S002 › S002b · its parent is in T1");
  assert.equal(E.nestText(n.S002), "3 sub-steps");
  assert.equal(E.nestText(n.S002a), "sub-step of S002 › S002a · 1 sub-step");
  assert.equal(E.nestText(n.S001), "");
  assert.deepEqual(E.nestInfo(d, null), {}); // nest.js not loaded: no nesting, nothing breaks
  // the draft is unchanged: nesting is display only
  assert.equal(ids(d), "S001,S002,S002a,S002a1,S0021|S003,S002b");
});
