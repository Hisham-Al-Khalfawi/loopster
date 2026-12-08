// OWNER-UX § 6k.3 1–2 (4.5 S009p): the top bar is fixed, one line, --topbar-h tall; the left panel, its backdrop,
// the Controls drawer, its backdrop and the page body start under it; no script changes the bar's size or place.
// LOOPSTER_TOPBAR_CSS=<file> runs the CSS checks against another copy of app.css (to see them fail on an old one).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const here = (f) => new URL("../" + f, import.meta.url);
const css = readFileSync(process.env.LOOPSTER_TOPBAR_CSS || here("app.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

// Every rule whose selector list contains `sel` exactly (outside @media too), as declaration text.
function rules(sel) {
  const out = [], re = /([^{}]+)\{([^{}]*)\}/g;
  let m;
  while ((m = re.exec(css))) {
    const sels = m[1].split(",").map((s) => s.trim().replace(/^@media[^{]*$/, ""));
    if (sels.includes(sel)) out.push(m[2]);
  }
  return out;
}
const decl = (sel) => rules(sel).join(";");

test("the top bar is fixed, full width, one line and --topbar-h tall", () => {
  const d = decl(".top");
  assert.match(d, /position:\s*fixed/);
  assert.match(d, /top:\s*0/);
  assert.match(d, /left:\s*0/);
  assert.match(d, /right:\s*0/);
  assert.match(d, /height:\s*var\(--topbar-h\)/);
  assert.match(d, /flex-wrap:\s*nowrap/);
  assert.doesNotMatch(d, /sticky/);
  const z = Number((d.match(/z-index:\s*(\d+)/) || [])[1]);
  for (const s of [".lp", ".lp-backdrop", ".ctl-drawer", ".ctl-backdrop"]) {
    for (const r of rules(s)) {
      const zz = (r.match(/z-index:\s*(\d+)/) || [])[1];
      if (zz) assert.ok(z > Number(zz), `.top z-index ${z} above ${s} ${zz}`);
    }
  }
  assert.ok(z < 60, "below the full-screen program editor");
});

test("--topbar-h is set on :root and the body starts under the bar", () => {
  // 4.5 S009y: the height is calc() of the Logo size scale, so the fixed bar always fits the logo
  assert.match(decl(":root"), /--logo-px:\s*calc\(80px \* var\(--logo-scale\)\)/);
  assert.match(decl(":root"), /--topbar-h:\s*calc\(var\(--logo-px\) \+ \d+px\)/);
  assert.match(decl(":root"), /--logo-px:\s*calc\(60px \* min\(var\(--logo-scale\), 1\)\)/); // phones never grow past 1×
  assert.match(decl("body"), /padding-top:\s*var\(--topbar-h\)/);
  assert.match(decl("html"), /scroll-padding-top:\s*var\(--topbar-h\)/);
});

test("panel, drawer and their backdrops start under the bar", () => {
  assert.match(decl(".lp"), /top:\s*var\(--topbar-h\)/);
  assert.match(decl(".lp-backdrop"), /inset:\s*var\(--topbar-h\) 0 0 0/);
  assert.match(decl(".ctl-drawer"), /top:\s*var\(--topbar-h\)/);
  assert.match(decl(".ctl-backdrop"), /inset:\s*var\(--topbar-h\) 0 0 0/);
  for (const s of [".lp", ".ctl-drawer"]) assert.doesNotMatch(decl(s), /(^|;)\s*top:\s*0\b/);
});

test("no rule sizes or places the top bar from the panel or drawer state", () => {
  const re = /([^{}]+)\{([^{}]*)\}/g;
  let m;
  while ((m = re.exec(css))) {
    const sel = m[1];
    if (/(lp-expanded|lp-rail|lp-drawer|drawer-docked|drawer-overlay)[^,]*\.top\b/.test(sel)) assert.fail("rule moves the top bar: " + sel.trim());
    if (/(^|[\s,>])(header\.)?\.?top\b/.test(sel) && /--lp-w|--drawer-w/.test(m[2])) assert.fail("top bar uses a panel width: " + sel.trim());
  }
});

test("panel.js and drawer.js never touch the top bar", () => {
  for (const f of ["panel.js", "drawer.js"]) {
    const src = readFileSync(here(f), "utf8");
    assert.doesNotMatch(src, /header\.top|querySelector\(["']\.top\b|getElementsByTagName\(["']header/, f);
    for (const m of src.matchAll(/\.style\.setProperty\(["']([^"']+)/g)) assert.ok(/^--(lp|drawer)-w/.test(m[1]), f + " sets " + m[1]);
  }
});

test("each page has the one top bar", () => {
  for (const f of ["index.html", "overview.html", "sessions.html"]) {
    const html = readFileSync(here(f), "utf8");
    assert.equal((html.match(/<header class="top">/g) || []).length, 1, f);
  }
});
