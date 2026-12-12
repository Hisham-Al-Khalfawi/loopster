// OWNER-UX § 6k.3 3–4 (4.5 S009q): the top bar keeps only ☰, the brand lockup and the project selector (right end);
// every other item moves into the left panel's "Page" group, in the spec's order, on all three pages (/hub and
// /sessions their own subset plus a Dashboard link). One element per id, the Logs and Dependencies chips are gone,
// #logs-badge sits on the panel's Logs button, rail tooltips say what each item does.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const P = require("../panel.js");
const page = (f) => readFileSync(new URL("../" + f, import.meta.url), "utf8");
const PAGES = { index: "index.html", hub: "overview.html", sessions: "sessions.html" };

test("the Page group's order per page", () => {
  const keys = (p) => P.pageItems(p).map((x) => x.key);
  // 4.5 S009v (OWNER-UX § 6k.4 2): ⚙ Settings between the lock and 🎛 Controls; Time zone and View left the group
  // 4.5 S009f: the Live screen item after Controls (hidden unless the project turns it on)
  // 4.6 S004 (OWNER-UX § 6g): 📖 Docs after the alerts (the top bar keeps only ☰, the brand and the selector)
  assert.deepEqual(keys("index"), ["conn", "monitor", "lock", "settings", "controls", "live", "alerts", "docs", "sessions", "hosts"]);
  assert.deepEqual(keys("hub"), ["conn", "lock", "settings", "sessions", "dashboard"]);
  assert.deepEqual(keys("sessions"), ["conn", "settings", "hosts", "dashboard"]);
  assert.deepEqual(keys("nope"), []);
});

test("every item has a label, an icon and a rail tip saying what it does (not only its name)", () => {
  for (const p of Object.keys(PAGES)) {
    for (const it of P.pageItems(p)) {
      assert.ok(it.label && it.icon, it.key);
      assert.ok(it.tip.length > it.label.length + 10, it.key + ": tip too short");
      assert.notEqual(it.tip.trim().toLowerCase(), it.label.toLowerCase(), it.key);
      assert.match(it.tip, /^[A-Z]/, it.key);
    }
  }
});

test("each page's markup holds the Page group rows in the helper's order, inside the left panel", () => {
  for (const [p, f] of Object.entries(PAGES)) {
    const html = page(f);
    const nav = html.match(/<nav id="left-panel"[\s\S]*?<\/nav>/);
    assert.ok(nav, f + ": left panel");
    assert.match(nav[0], /id="lp-page"/, f);
    const rows = [...nav[0].matchAll(/data-item="([a-z]+)"/g)].map((m) => m[1]);
    assert.deepEqual(rows, P.pageItems(p).map((x) => x.key), f);
    assert.match(html, /<script src="\/panel\.js" defer><\/script>/, f + " loads panel.js");
    assert.match(html, /id="lp-open"[^>]*aria-controls="left-panel"/, f + " has ☰");
  }
});

test("the top bar keeps only ☰, the brand, the Overview link and (on /) the selector with its dot at the right end", () => {
  for (const [p, f] of Object.entries(PAGES)) {
    const html = page(f);
    const top = html.match(/<header class="top">([\s\S]*?)<\/header>/)[1];
    const ids = [...top.matchAll(/\bid="([^"]+)"/g)].map((m) => m[1]);
    const allowed = new Set(["lp-open", "about-open", "logo", "logo-word", "brand-ver", "platform", "runner-dot",
      "platform-btn", "platform-name", "platform-list", // the picker (§ 6k.3 5, S009r)
      "overview-link", // 4.8 S009 (FEATURES § 19.1): the Overview link before the picker
      "health-nav", // the top bar's health chips (health.js)
      "machine-field", "machine-dot", "machine", "machine-level"]); // 4.12 S010b: the hub's Machine picker (hidden)
    for (const id of ids) assert.ok(allowed.has(id), `${f}: #${id} must not be in the top bar`);
    if (p === "index") {
      const end = top.match(/<span class="top-end">([\s\S]*?)<\/span>\s*$/);
      assert.ok(end, "top-end is the last item");
      assert.deepEqual([...end[1].matchAll(/\bid="([^"]+)"/g)].map((m) => m[1]), ["health-nav", "overview-link", "machine-field", "machine-dot", "machine", "machine-level", "platform-btn", "runner-dot", "platform-name", "platform", "platform-list"]);
      assert.match(end[1], /id="platform-btn"[^>]*aria-haspopup="listbox"[^>]*aria-expanded="false"/);
      assert.match(end[1], /id="platform"[^>]*hidden/, "the native select stays for its value and change event, hidden");
      assert.match(end[1], /id="platform-list"[^>]*role="listbox"[^>]*hidden/);
    } else {
      assert.doesNotMatch(top, /id="platform"/, f);
    }
    // every page: the health chips first in the right end, and health.js loaded
    assert.match(top, /<span class="top-end"><span id="health-nav" class="health-nav"><\/span>/, f + ": health chips");
    assert.match(html, /<script src="\/health\.js" defer><\/script>/, f + " loads health.js");
  }
});

test("one element per id; the Logs and Dependencies chips are gone; moved ids are kept", () => {
  for (const f of Object.values(PAGES)) {
    const html = page(f), seen = {};
    for (const m of html.matchAll(/\bid="([^"]+)"/g)) { assert.ok(!seen[m[1]], `${f}: #${m[1]} twice`); seen[m[1]] = 1; }
    assert.doesNotMatch(html, /id="(logs-open|deps-open)"/, f);
  }
  const idx = page("index.html");
  for (const id of ["conn-dot", "conn-text", "updated", "mon-slot", "tz", "lock", "settings-open", "ctl-open", "ctl-badge",
    "alert-sound", "alert-mute", "sessions-link", "hub-link"]) assert.match(idx, new RegExp(`id="${id}"`), id);
  assert.doesNotMatch(idx, /id="logs-badge"/, "#logs-badge is the panel's Logs button badge, built by panel.js");
  assert.match(page("overview.html"), /id="hub-lock"/);
  assert.match(page("sessions.html"), /<main>[\s\S]*id="sess-all"/, "#sess-all moved into the page body");
});

test("a section can name its badge element (the Logs button's #logs-badge)", () => {
  const src = page("panel.js");
  assert.match(src, /badgeId/);
  const app = page("app.js");
  assert.match(app, /badgeId:\s*"logs-badge"/);
  assert.doesNotMatch(app, /\$\("(logs-open|deps-open)"\)/);
});

test("⚙ Settings replaces View on every page; #tz lives in the Settings dialog's Time tab; 🎛 Controls", () => {
  for (const f of Object.values(PAGES)) {
    const html = page(f);
    assert.doesNotMatch(html, /id="view-open"/, f + ": View button gone");
    const nav = html.match(/<nav id="left-panel"[\s\S]*?<\/nav>/)[0];
    assert.match(nav, /<button id="settings-open"[^>]*aria-controls="settings-dlg"[^>]*>⚙ Settings</, f);
    const dlg = html.match(/<dialog id="settings-dlg"[\s\S]*?<\/dialog>/);
    assert.ok(dlg, f + ": static Settings dialog");
    assert.match(dlg[0], /role="tablist"/, f);
    assert.match(dlg[0], /id="settings-q"[^>]*type="search"|type="search"[^>]*id="settings-q"/, f + ": search box");
    assert.ok(html.indexOf('id="settings-dlg"') > html.indexOf("</main>"), f + ": dialog outside main");
  }
  const idx = page("index.html");
  const dlg = idx.match(/<dialog id="settings-dlg"[\s\S]*?<\/dialog>/)[0];
  assert.match(dlg, /id="settings-p-time"[\s\S]*<select id="tz"/, "#tz inside the Time tab");
  assert.doesNotMatch(idx.match(/<nav id="left-panel"[\s\S]*?<\/nav>/)[0], /id="tz"/);
  assert.match(idx, /<button id="ctl-open"[^>]*>🎛 Controls</);
  assert.equal(P.pageItems("index").find((x) => x.key === "settings").icon, "⚙");
  assert.equal(P.pageItems("index").find((x) => x.key === "controls").icon, "🎛");
});

test("keyboard order: the top bar comes before the left panel in the markup (§ 6k.3: ☰, brand, selector, then the panel)", () => {
  // 4.5 S009s: the browser check found Tab reaching every panel row before the brand and the project selector
  for (const [p, f] of Object.entries(PAGES)) {
    const h = page(f), hdr = h.indexOf('<header class="top"'), nav = h.indexOf('<nav id="left-panel"');
    assert.ok(hdr > 0 && nav > 0, p + ": header and panel present");
    assert.ok(hdr < nav, p + ": <header> before <nav id=left-panel>");
  }
});
