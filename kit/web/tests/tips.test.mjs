// ⓘ information tips (OWNER-UX § 6b, 4.6 S002): kit/web/tips.js pure helpers: records from a help dict, a
// string or nothing; the short and More texts; a disabled control's reason; the action records from /api/config;
// the popover stays inside the viewport (375 px too); every data-tipkey the pages carry has a page record.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const T = require("../tips.js");
const here = new URL("..", import.meta.url);

test("normalize keeps the six fields with text, takes a string as what, drops empty records", () => {
  assert.deepEqual(T.normalize({ what: " a ", when: "", effect: "b", other: "x" }), { what: "a", effect: "b" });
  assert.deepEqual(T.normalize("one line"), { what: "one line" });
  assert.equal(T.normalize(""), null);
  assert.equal(T.normalize(null), null);
  assert.equal(T.normalize({ what: "", effect: "" }), null);
  assert.equal(T.normalize(42), null);
});

test("short text is what + effect; More lists when, default, range, example, caution in that order", () => {
  const rec = { what: "W.", when: "Wh.", effect: "E.", default: "0", range: "0-9", example: "x 1", caution: "C." };
  assert.equal(T.shortText(rec), "W. E.");
  assert.deepEqual(T.moreRows(rec).map((r) => r[0]), ["When to use", "Default", "Range", "Example", "Caution"]);
  assert.deepEqual(T.moreRows({ what: "W." }), []);
  assert.equal(T.shortText(null), "");
});

test("a disabled control's tip says why, even when it has no record of its own", () => {
  assert.equal(T.withWhy({ what: "W." }, "Unlock to change").why, "Not available now: Unlock to change.");
  assert.equal(T.withWhy({ what: "W." }, null).why, undefined);
  assert.deepEqual(T.withWhy(null, "Server is read-only"), { why: "Not available now: Server is read-only." });
  assert.equal(T.withWhy(null, ""), null);
});

test("lookup: the kit's action records win, then the page table, then action:<name>", () => {
  T.setActionHelp({});
  assert.equal(T.lookup("stop").what.indexOf("stop after the step") > 0, true);
  assert.equal(T.lookup("pause"), null);
  assert.equal(T.setActionHelp({ pause: { what: "Holds the runner.", effect: "At once.", kind: "runner action" }, bad: "" }), 1);
  assert.deepEqual(T.lookup("pause"), { what: "Holds the runner.", effect: "At once." });
  assert.equal(T.lookup("nothing-here"), null);
  assert.equal(T.lookup(""), null);
  T.setActionHelp(null);
  assert.equal(T.lookup("pause"), null);
  // the kit catalogue's setting records (/api/config setting_help): a platform whose kit predates them
  assert.equal(T.setActionHelp({ pause: { what: "Holds." } }, { LOOPSTER_SANDBOX: { what: "Runs each step in a container.", effect: "Next step." } }), 2);
  assert.equal(T.lookup("LOOPSTER_SANDBOX").effect, "Next step.");
  T.setActionHelp(null);
});

test("every page record has a what and an effect that do not just repeat each other", () => {
  for (const [k, v] of Object.entries(T.PAGE)) {
    assert.ok(v.what && v.what.length > 15, k + ": what");
    assert.ok(v.effect, k + ": effect");
    assert.notEqual(v.what, v.effect, k);
  }
});

test("the popover stays inside the viewport: below the button, above when no room, clamped at 375 px", () => {
  assert.deepEqual(T.place({ left: 100, top: 50, bottom: 66 }, 300, 120, 1440, 900), { left: 100, top: 70, width: 300 });
  // near the right edge of a phone: pulled left, inside 8 px margins
  const p = T.place({ left: 350, top: 50, bottom: 66 }, 300, 120, 375, 667);
  assert.equal(p.left, 375 - 8 - 300);
  // wider than the phone: shrunk to the viewport
  const w = T.place({ left: 10, top: 50, bottom: 66 }, 600, 120, 375, 667);
  assert.deepEqual([w.left, w.width], [8, 359]);
  // near the bottom: above the button
  assert.equal(T.place({ left: 10, top: 600, bottom: 616 }, 200, 150, 375, 667).top, 600 - 4 - 150);
  // taller than the viewport: top margin
  assert.equal(T.place({ left: 10, top: 300, bottom: 316 }, 200, 900, 375, 667).top, 8);
});

test("every data-tipkey in the pages and in app.js / hub.js / editor.js has a page record", () => {
  const ids = new Set();
  for (const f of ["index.html", "overview.html", "sessions.html", "app.js", "hub.js", "editor.js"]) {
    const src = readFileSync(new URL(f, here), "utf8");
    for (const m of src.matchAll(/data-tipkey="([^"]+)"/g)) ids.add(m[1]);
    for (const m of src.matchAll(/tipId\("([^"]+)"/g)) ids.add(m[1]);
    for (const m of src.matchAll(/"((?:field|hub|panel|action):[a-z-]+)"/g)) ids.add(m[1]);
  }
  assert.ok(ids.size >= 5, "the pages carry tips: " + [...ids].join(", "));
  for (const id of ids) assert.ok(T.lookup(id), "no ⓘ record for " + id);
});

test("tips.js is loaded before view.js and app.js on the pages that show tips", () => {
  for (const f of ["index.html", "overview.html"]) {
    const src = readFileSync(new URL(f, here), "utf8");
    const t = src.indexOf('src="/tips.js"'), v = src.indexOf('src="/view.js"');
    assert.ok(t > 0 && t < v, f);
  }
});

test("Learn more (§ 6g): a record keeps its doc target; without one the control's id picks the docs page", () => {
  assert.deepEqual(T.normalize({ what: "W.", doc: "sandbox#modes" }), { what: "W.", doc: "sandbox#modes" });
  assert.equal(T.normalize({ doc: "sandbox" }), null);
  assert.equal(T.docFor("LOOPSTER_SANDBOX"), "controls");
  assert.equal(T.docFor("lock"), "web-dashboard#the-write-token");
  assert.equal(T.docFor("tz"), "web-dashboard#time-zone");
  assert.equal(T.docFor("field:title"), "program-editor");
  assert.equal(T.docFor("hub:refresh"), "hub");
  assert.equal(T.docFor("stop"), "web-dashboard#the-controls-drawer");
  assert.equal(T.docFor("action:schedule-add"), "web-dashboard#the-controls-drawer");
  assert.equal(T.docFor(undefined), "web-dashboard");
});

test("the popover opens inside the button's open dialog (a modal dialog would cover it), else the page", () => {
  // Regression: every ⓘ in the Settings dialog showed nothing: the popover sat on the body, under the modal dialog.
  const dlg = { tagName: "DIALOG" };
  const inDialog = { closest: (sel) => (sel === "dialog[open]" ? dlg : null) };
  const onPage = { closest: () => null };
  assert.equal(T.hostFor(inDialog), dlg);
  assert.equal(T.hostFor(onPage), null); // no document in Node: the page body is the fallback in the browser
  assert.equal(T.hostFor(null), null);
});

test("the ⓘ buttons are 11 px with a 21 px click area", () => {
  const css = readFileSync(new URL("app.css", here), "utf8");
  for (const cls of ["tip-btn", "view-tip-btn", "logo-tip-btn"]) {
    const rule = new RegExp("\\n\\." + cls + " \\{[^}]*width: 11px; height: 11px;").test(css);
    assert.ok(rule, cls + " is 11 px");
    assert.ok(css.includes("." + cls + "::after { content: \"\"; position: absolute; inset: -5px;"), cls + " keeps a 21 px click area");
  }
  assert.ok(/\.tip-pop \{[^}]*inset: auto; margin: 0;/.test(css), "the popover undoes the [popover] centring");
});

test("a setting's tip title: its label first and the key small after it; without a label just the key", () => {
  assert.deepEqual(T.titleParts("Live screen", "LOOPSTER_LIVE_VIEW"), { label: "Live screen", key: "LOOPSTER_LIVE_VIEW" });
  assert.deepEqual(T.titleParts("SOFT_LIMIT", "SOFT_LIMIT"), { label: "SOFT_LIMIT", key: null });
  assert.deepEqual(T.titleParts("Stop", undefined), { label: "Stop", key: null });
  const app = readFileSync(new URL("app.js", here), "utf8");
  const calls = app.match(/tipAdd\(null, k\.label \|\| k\.key, [^\n]*\)/g) || [];
  assert.ok(calls.length >= 2, "the settings table and the forms add a tip per key");
  calls.forEach((c) => assert.match(c, /key: k\.key/, c));
});

test("health tips (4.11 S015): the Machine line and the five machine-load warning levels", () => {
  const m = T.lookup("ov:machine");
  assert.ok(m && /How busy this computer is/.test(m.what) && /Only figures this system provides are shown/.test(m.what));
  for (const [key, fig] of [["warn_load_per_cpu", "load per processor"], ["warn_cpu_pressure_pct", "CPU pressure"],
    ["warn_cpu_busy_pct", "processor"], ["warn_free_memory_pct", "free memory"], ["warn_free_disk_gb", "free disk"]]) {
    const r = T.lookup("policy:" + key);
    assert.ok(r && r.what.startsWith("Warn when") && r.what.includes(fig), key);
  }
});
