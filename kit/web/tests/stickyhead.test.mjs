// Sticky table headers (kit 4.5): every table's header row stays in place while its rows
// scroll inside the nearest scroll container, and a live re-render keeps that scroll position.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const V = require("../view.js");
const css = readFileSync(new URL("../app.css", import.meta.url), "utf8");
const src = (f) => readFileSync(new URL("../" + f, import.meta.url), "utf8");

function fakeRoot(ws) { return { querySelectorAll: (sel) => (assert.equal(sel, V.TABLE_SCROLLERS), ws) }; }

test("keepTableScroll restores each table scroller by position after a re-render", () => {
  const before = [{ scrollTop: 120, scrollLeft: 30 }, { scrollTop: 0, scrollLeft: 0 }];
  let ws = before;
  const root = { querySelectorAll: () => ws };
  const restore = V.keepTableScroll(root);
  ws = [{ scrollTop: 0, scrollLeft: 0 }, { scrollTop: 0, scrollLeft: 0 }]; // drawn again from scratch
  restore();
  assert.equal(ws[0].scrollTop, 120);
  assert.equal(ws[0].scrollLeft, 30);
  assert.equal(ws[1].scrollTop, 0);
});

test("keepTableScroll copes with fewer tables, no root and no scrollers", () => {
  let ws = [{ scrollTop: 50, scrollLeft: 0 }, { scrollTop: 70, scrollLeft: 0 }];
  const root = { querySelectorAll: () => ws };
  const restore = V.keepTableScroll(root);
  ws = [{ scrollTop: 0, scrollLeft: 0 }];
  restore();
  assert.equal(ws[0].scrollTop, 50);
  V.keepTableScroll(null)();
  V.keepTableScroll(fakeRoot([]))();
});

test("one shared CSS rule: thead sticky at top 0, opaque, above the rows, bottom border kept", () => {
  const m = css.match(/\nthead th\s*\{([^}]*)\}/);
  assert.ok(m, "a shared `thead th` rule");
  assert.match(m[1], /position:\s*sticky/);
  assert.match(m[1], /top:\s*var\(--thead-top, 0\)/);
  assert.match(m[1], /background:\s*var\(--surface\)/);
  assert.match(m[1], /z-index:\s*[1-9]/);
  assert.match(m[1], /box-shadow:\s*inset 0 -1px 0 var\(--border\)/);
  assert.match(css, /thead tr \+ tr th\s*\{[^}]*--thead-top/, "stacked offsets for a second header row");
  assert.doesNotMatch(css, /\.tree th, \.fin th \{[^}]*position: sticky/, "no second sticky rule for the tree");
});

test("table scrollers scroll both ways with a max height", () => {
  const m = css.match(/\.tablewrap, \.tscroll\s*\{([^}]*)\}/);
  assert.ok(m, "a shared scroller rule");
  assert.match(m[1], /overflow:\s*auto/);
  assert.match(m[1], /max-height:/);
  assert.equal(V.TABLE_SCROLLERS, ".tablewrap, .tscroll");
});

test("re-renders keep the table scroll: tree, dialogs, pinned sections, controls, hub, sessions", () => {
  assert.match(src("app.js"), /keepTableScroll\(hostEl\("tree"\)\)/);
  assert.match(src("app.js"), /keepTableScroll\(root\)[^\n]*\n[^\n]*renderDrawerHead/);
  assert.match(src("cardlog.js"), /keepTableScroll/);
  assert.match(src("panel.js"), /keepTableScroll/);
  assert.match(src("hub.js"), /"tscroll"/);
  assert.match(src("sessions.js"), /"tscroll"/);
});
