// The write token's shape check (kit/web/tokencheck.js): only the shapes the server issues are
// stored; anything else (a pasted `…`, a smart quote) keeps the page Locked with one fixed message.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const T = require("../tokencheck.js");

const ADMIN = "Ab0_-cdEFghIJklMNopQRstUVwxYZ0123456789_-xy"; // 43 url-safe characters
const SCOPED = "lt1.t0a1b2c3d." + ADMIN;

test("fixtures have the server's shapes", () => {
  assert.equal(ADMIN.length, 43);
});

test("an ellipsis (an example #token=… address) is refused", () => {
  assert.equal(T.clean("…"), null);
  assert.equal(T.valid("…"), false);
  assert.equal(T.clean(ADMIN.slice(0, 42) + "…"), null);
});

test("a valid token with a trailing space is accepted after trim", () => {
  assert.equal(T.clean(ADMIN + " "), ADMIN);
  assert.equal(T.clean("\t" + SCOPED + "\n"), SCOPED);
});

test("a token with a smart quote inside is refused", () => {
  assert.equal(T.clean(ADMIN.slice(0, 20) + "’" + ADMIN.slice(21)), null);
  assert.equal(T.clean("“" + ADMIN + "”"), null);
});

test("a valid admin token is accepted", () => {
  assert.equal(T.clean(ADMIN), ADMIN);
  assert.ok(T.ADMIN_RE.test(ADMIN));
});

test("a valid scoped token is accepted", () => {
  assert.equal(T.clean(SCOPED), SCOPED);
  assert.ok(T.SCOPED_RE.test(SCOPED));
});

test("other shapes are refused", () => {
  for (const v of ["", "   ", "abc123", ADMIN + "x", ADMIN.slice(1), "lt1.t0A1b2c3d." + ADMIN, "lt1.t0a1b2c3." + ADMIN,
    "#token=" + ADMIN, ADMIN.slice(0, 20) + " " + ADMIN.slice(21), null, undefined, 42]) {
    assert.equal(T.clean(v), null, JSON.stringify(v));
  }
});

test("the message names the problem and never the pasted text", () => {
  assert.equal(T.MSG, "Not a token: it holds characters a token never has (paste only the part after #token=)");
});

function store(v) {
  const m = new Map(v === undefined ? [] : [[T.KEY, v]]);
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, x) => m.set(k, String(x)), removeItem: (k) => m.delete(k), m };
}

test("a stored token that fails the check is dropped on page load", () => {
  const bad = store("…");
  assert.equal(T.dropBad(bad), true);
  assert.equal(bad.getItem(T.KEY), null);
  const good = store(ADMIN);
  assert.equal(T.dropBad(good), false);
  assert.equal(good.getItem(T.KEY), ADMIN);
  const spaced = store(SCOPED + " ");
  assert.equal(T.dropBad(spaced), false);
  assert.equal(spaced.getItem(T.KEY), SCOPED);
  assert.equal(T.dropBad(store()), false);
  assert.equal(T.dropBad(null), false);
});

test("every page loads the check after aliases.js and before its own script; the server serves it", async () => {
  const { readFileSync } = await import("node:fs");
  const web = new URL("../", import.meta.url);
  const read = (f) => readFileSync(new URL(f, web), "utf8");
  for (const [page, own] of [["index.html", "/app.js"], ["overview.html", "/hub.js"], ["sessions.html", "/sessions.js"]]) {
    const html = read(page);
    const at = html.indexOf('<script src="/tokencheck.js"></script>');
    assert.ok(at > html.indexOf('src="/aliases.js"') && html.indexOf('src="/aliases.js"') >= 0, page);
    assert.ok(at < html.indexOf('src="' + own + '"'), page);
  }
  assert.match(read("server.py"), /"\/tokencheck\.js": \("tokencheck\.js", "text\/javascript; charset=utf-8"\)/);
  for (const f of ["app.js", "hub.js", "sessions.js"]) {
    const src = read(f);
    assert.match(src, /function tokenSet\(t\) \{\n    if \(t\) \{ (var TC = win\.LoopsterTokenCheck; )?t = TC \? TC\.clean\(/, f);
    if (f !== "app.js") assert.ok(src.includes('var NOT_TOKEN = "' + T.MSG + '"'), f + " message matches tokencheck.js");
  }
});
