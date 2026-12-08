// Brief dialog content (kit/web/brief.js, FEATURES § 15.5, 4.2 S032): sources with stale rows marked, the shared
// part, topics as <details> with the current one open, the not-applicable list; every text as textContent.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const B = require("../brief.js");

function fakeDoc() { // just enough DOM: elements with className, attributes, children and textContent
  function node(tag) {
    const n = {
      tagName: tag.toUpperCase(), className: "", children: [], attrs: {}, _text: "", innerHTMLWrites: 0,
      appendChild(c) { this.children.push(c); return c; },
      setAttribute(k, v) { this.attrs[k] = String(v); },
      set textContent(v) { this._text = v; },
      get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); },
      set innerHTML(v) { this.innerHTMLWrites++; },
    };
    return n;
  }
  return { createElement: node };
}
function all(n, tag, out = []) {
  if (n.tagName === tag) out.push(n);
  n.children.forEach((c) => all(c, tag, out));
  return out;
}

const DATA = {
  version: 1, slug: "demo", file: "loopster/briefs/demo.md", built: "Built: 2026-12-06 10:00 UTC", state: "stale", stale: ["rules"],
  sources: [{ key: "rules", path: "loopster/RULES.md", part: "whole", state: "stale" },
    { key: "prompt", path: "loopster/PROMPT.md", part: "whole", state: "fresh" },
    { key: "spec", path: "docs/x.md", part: "whole", state: "missing" }],
  shared: "## Shared\n- never push",
  topics: [{ id: "T1", title: "first", text: "## Topic T1 — first" },
    { id: "T2", title: "second", text: "<img src=x onerror=alert(1)>" }],
  current_topic: "T2", not_applicable: ["- `rules` § \"Rules\": reason"],
};

test("sources, stale rows, topics with the current one open, not applicable", () => {
  const box = B.build(fakeDoc(), DATA);
  const rows = all(box, "TR");
  assert.equal(rows.length, 4);
  assert.equal(rows[1].className, "brief-stale");
  assert.equal(rows[2].className, "");
  assert.equal(rows[3].className, "brief-missing");
  const det = all(box, "DETAILS");
  assert.deepEqual(det.map((d) => "open" in d.attrs), [false, true]);
  assert.match(det[1].textContent, /current step/);
  assert.match(box.textContent, /Stale: rules changed/);
  assert.match(box.textContent, /never push/);
  assert.match(box.textContent, /reason/);
  assert.equal(B.title(DATA), "Brief · demo (stale)");
});

test("an HTML line is text, never markup", () => {
  const box = B.build(fakeDoc(), DATA);
  const pres = all(box, "PRE");
  assert.ok(pres.some((p) => p._text === "<img src=x onerror=alert(1)>"));
  assert.equal(all(box, "IMG").length, 0);
  const writes = [];
  (function walk(n) { writes.push(n.innerHTMLWrites); n.children.forEach(walk); })(box);
  assert.ok(writes.every((w) => w === 0));
});

test("unsupported kit and no data", () => {
  assert.match(B.build(fakeDoc(), { version: 1, unsupported: "kit older than 4.2" }).textContent, /kit older than 4\.2/);
  assert.match(B.build(fakeDoc(), null).textContent, /no data/);
});
