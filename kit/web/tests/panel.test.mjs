// Pure-function tests for kit/web/panel.js (OWNER-UX § 6k, 4.4 S011): the pins deep link (#pins=…), the link
// winning over the browser's memory, pins in left-panel order, the remembered state, the panel mode per width
// (off-canvas at 768 px and narrower), arrow keys inside the panel, live badges and the section registry.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const P = require("../panel.js");

test("the pins item of the address is read, decoded and deduplicated; no item = null, empty item = none", () => {
  assert.deepEqual(P.parsePins("#pins=steps,logs"), ["steps", "logs"]);
  assert.deepEqual(P.parsePins("#t=abc&pins=logs,logs,,finished&controls"), ["logs", "finished"]);
  assert.deepEqual(P.parsePins("#pins=step:prog%2C1/S004"), ["step:prog,1/S004"]);
  assert.equal(P.parsePins("#dlg=logs"), null);
  assert.equal(P.parsePins(""), null);
  assert.deepEqual(P.parsePins("#pins="), []);
});

test("withPins sets or drops the pins item and keeps the other items", () => {
  assert.equal(P.withPins("#dlg=logs&controls", ["steps", "logs"]), "#dlg=logs&controls&pins=steps,logs");
  assert.equal(P.withPins("#pins=a&deps=x", []), "#deps=x");
  assert.equal(P.withPins("#pins=a", null), "");
  assert.equal(P.withPins("", ["step:acme/S004", "a,b"]), "#pins=step:acme/S004,a%2Cb");
  // round trip
  const ids = ["det-build", "step:acme-shop/S010a", "x y"];
  assert.deepEqual(P.parsePins(P.withPins("#t=1", ids)), ids);
});

test("the link's pins win over the remembered ones; without a pins item the memory is used", () => {
  assert.deepEqual(P.restore("#pins=logs", ["finished"]), ["logs"]);
  assert.deepEqual(P.restore("#pins=", ["finished"]), []);
  assert.deepEqual(P.restore("#dlg=finished", ["finished", "logs", "finished"]), ["finished", "logs"]);
  assert.deepEqual(P.restore("", null), []);
});

test("pins appear in left-panel order; ids the panel does not list follow in pin order", () => {
  const order = ["steps", "finished", "logs", "det-build"];
  assert.deepEqual(P.normPins(["logs", "phase", "steps", "step:a/S1", "finished"], order),
    ["steps", "finished", "logs", "phase", "step:a/S1"]);
  assert.deepEqual(P.normPins(["b", "a"], []), ["b", "a"]);
});

test("togglePin adds at the end, removes, and never duplicates", () => {
  assert.deepEqual(P.togglePin(["a"], "b", true), ["a", "b"]);
  assert.deepEqual(P.togglePin(["a", "b"], "a", true), ["b", "a"]);
  assert.deepEqual(P.togglePin(["a", "b"], "a", false), ["b"]);
  assert.deepEqual(P.togglePin(null, "a", false), []);
});

test("the remembered state defaults to expanded and survives bad input", () => {
  assert.deepEqual(P.parseStore(null), { state: "expanded", pins: [] });
  assert.deepEqual(P.parseStore("{bad"), { state: "expanded", pins: [] });
  assert.deepEqual(P.parseStore('{"state":"rail","pins":["logs","logs",3]}'), { state: "rail", pins: ["logs", "3"] });
  assert.deepEqual(P.parseStore('{"state":"weird"}'), { state: "expanded", pins: [] });
  assert.deepEqual(JSON.parse(P.serializeStore({ state: "rail", pins: ["a"] })), { state: "rail", pins: ["a"] });
});

test("the panel is an off-canvas drawer at 768 px and narrower, else expanded or an icon rail", () => {
  assert.equal(P.NARROW, 768);
  assert.equal(P.mode("expanded", 768), "drawer");
  assert.equal(P.mode("rail", 375), "drawer");
  assert.equal(P.mode("rail", 769), "rail");
  assert.equal(P.mode("expanded", 1440), "expanded");
  assert.equal(P.mode(undefined, 1024), "expanded");
});

test("arrow keys, Home and End move between the panel's buttons and wrap", () => {
  assert.equal(P.navNext(4, 0, "ArrowDown"), 1);
  assert.equal(P.navNext(4, 3, "ArrowDown"), 0);
  assert.equal(P.navNext(4, 0, "ArrowUp"), 3);
  assert.equal(P.navNext(4, -1, "ArrowDown"), 0);
  assert.equal(P.navNext(4, -1, "ArrowUp"), 3);
  assert.equal(P.navNext(4, 2, "Home"), 0);
  assert.equal(P.navNext(4, 1, "End"), 3);
  assert.equal(P.navNext(4, 1, "ArrowLeft"), -1);
  assert.equal(P.navNext(0, 0, "ArrowDown"), -1);
});

test("live badges: nothing for zero or no value, 99+ above 99", () => {
  assert.equal(P.badgeText(0), "");
  assert.equal(P.badgeText(null), "");
  assert.equal(P.badgeText(NaN), "");
  assert.equal(P.badgeText(3), "3");
  assert.equal(P.badgeText(150), "99+");
  assert.equal(P.badgeText("2 gates"), "2 gates");
});

test("the registry keeps one entry per id in registration order", () => {
  const n = P.sections().length;
  P.register({ id: "t-a", label: "A" });
  P.register({ id: "t-b", label: "B" });
  P.register({ id: "t-a", label: "A2" });
  const s = P.sections().slice(n);
  assert.deepEqual(s.map((x) => x.id + ":" + x.label), ["t-a:A2", "t-b:B"]);
  assert.equal(P.get("t-b").label, "B");
  assert.equal(P.get("nope"), null);
});

test("CSP: the panel writes no innerHTML and no style attribute", () => {
  const src = readFileSync(new URL("../panel.js", import.meta.url), "utf8");
  assert.doesNotMatch(src, /innerHTML|insertAdjacentHTML|setAttribute\(\s*["']style/);
});

test("the dialog has a pin button wired through onPin (cardlog.js), the page loads panel.js", () => {
  const D = require("../cardlog.js");
  assert.equal(typeof D.onPin, "function");
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.match(html, /<script src="\/panel\.js" defer><\/script>[\s\S]*<script src="\/app\.js" defer>/);
  assert.match(html, /id="lp-open"[^>]*aria-controls="left-panel"/);
  assert.match(html, /<nav id="left-panel"/);
});

// 4.4 S012: every section below the Charts panel is a registry section; Step pins follow their id or the running step.
test("Step pins: step:<program key>/<id> and step:current round-trip; other ids are not Step pins", () => {
  assert.equal(P.stepPinId("loop-kit-4-4", "S003"), "step:loop-kit-4-4/S003");
  assert.deepEqual(P.parseStepPin("step:loop-kit-4-4/S003"), { program_key: "loop-kit-4-4", step: "S003", current: false });
  assert.deepEqual(P.parseStepPin("step:a/b/S003a"), { program_key: "a/b", step: "S003a", current: false });
  assert.deepEqual(P.parseStepPin(P.CURRENT_STEP), { program_key: null, step: null, current: true });
  assert.equal(P.parseStepPin("logs"), null);
  assert.equal(P.parseStepPin("step:"), null);
  assert.equal(P.parseStepPin("step:prog/"), null);
  assert.equal(P.parseStepPin(null), null);
  assert.deepEqual(P.stepPins(["logs", "step:p/S1", "steps", P.CURRENT_STEP]), ["step:p/S1", P.CURRENT_STEP]);
});

test("setSections replaces the registry in the given order and says whether the ids changed", () => {
  assert.equal(P.setSections([{ id: "x1", label: "X1" }, { id: "x2", label: "X2" }]), true);
  assert.deepEqual(P.sections().map((s) => s.id), ["x1", "x2"]);
  assert.equal(P.setSections([{ id: "x1", label: "X1 again" }, { id: "x2", label: "X2" }]), false);
  assert.equal(P.get("x1").label, "X1 again");
  assert.equal(P.setSections([{ id: "x2" }, { id: "x1" }, { id: "x2" }, null, { label: "no id" }]), true);
  assert.deepEqual(P.sections().map((s) => s.id), ["x2", "x1"]);
});

test("the page: nothing below the Charts panel renders unless pinned; every section is registered", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const parked = html.match(/<div id="parked"[^>]*>([\s\S]*?)<\/div>/);
  assert.ok(parked, "a parking place for unpinned sections");
  assert.match(parked[0], /<div id="parked" hidden/);
  for (const id of ["tree", "details", "chat"]) assert.match(parked[1], new RegExp('id="' + id + '"'));
  assert.match(html, /id="charts"[\s\S]*id="pins"[\s\S]*id="parked"/);
  const app = readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const reg = app.slice(app.indexOf("function panelSections("));
  for (const id of ["steps", "finished", "logs", "problems", "projects", "chat", "docs", "deps", "usage", "det-"])
    assert.match(reg, new RegExp('"' + id), "section " + id);
  assert.doesNotMatch(app, /pin: false, \/\/ a pinned Step/, "the Step dialog has its 📌");
  assert.match(app, /CURRENT_STEP/, "a Current step pin");
});
