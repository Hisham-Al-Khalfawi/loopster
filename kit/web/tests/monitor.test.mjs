// Pure-function tests for kit/web/monitor.js (OWNER-UX § 6c.2 D, 4.4 S022): the page sends no request naming an
// unmonitored project (POST /api/monitor is the only exception), the switch is disabled without a token that holds
// view.monitor and hidden on a read-only server, the picker text and the "Monitoring is off" panel, a 409 from any
// route means another viewer turned it off, and the switch is a role="switch" with aria-checked.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const M = require("../monitor.js");
const ROWS = [{ id: "a1", name: "alpha", monitored: true, runner_active: true, program: "p1" },
  { id: "b2", name: "beta", monitored: false }, { id: "c3", name: "gamma" }];

test("unmonitored rows: isOff, offIds and monitoredRows (a row without the field is monitored)", () => {
  assert.equal(M.isOff(ROWS, "b2"), true);
  assert.equal(M.isOff(ROWS, "a1"), false);
  assert.equal(M.isOff(ROWS, "c3"), false);
  assert.equal(M.isOff(ROWS, "zz"), false);
  assert.equal(M.isOff(null, "b2"), false);
  assert.deepEqual(M.offIds(ROWS), ["b2"]);
  assert.deepEqual(M.monitoredRows(ROWS).map((r) => r.id), ["a1", "c3"]);
});

test("no request names an unmonitored project, except POST /api/monitor", () => {
  for (const path of ["/api/snapshot?p=b2", "/api/tree?p=b2", "/events?p=b2", "/api/log?p=b2&since=4",
    "/api/deps?scope=project&p=b2", "/api/controls?x=1&p=b%32", "/api/undo-plan?p=b2&step=S001"]) {
    assert.equal(M.blocked(path, ROWS), true, path);
  }
  for (const path of ["/api/snapshot?p=a1", "/api/snapshot?p=c3", "/api/platforms", "/api/config", "/api/monitor",
    "/api/monitor?p=b2", "/api/snapshot?pp=b2", "/api/snapshot"]) {
    assert.equal(M.blocked(path, ROWS), false, path);
  }
  assert.equal(M.pidOf("/x?a=1&p=b2#y"), "b2");
  assert.equal(M.pidOf("/x"), null);
});

test("a 409 'monitoring off' answer from any route means another viewer turned it off", () => {
  assert.equal(M.offAnswer(409, { error: "monitoring off", monitored: false }), true);
  assert.equal(M.offAnswer(409, { ok: false, error: "monitoring off", field: null, monitored: false }), true);
  assert.equal(M.offAnswer(409, { error: "busy" }), false);
  assert.equal(M.offAnswer(200, { monitored: false }), false);
  assert.equal(M.offAnswer(409, null), false);
});

test("the picker greys an unmonitored project with 'monitoring off' and keeps the other labels", () => {
  assert.equal(M.label(ROWS[0]), "● alpha — p1");
  assert.equal(M.label(ROWS[1]), "○ beta — monitoring off");
  assert.equal(M.label(ROWS[2]), "○ gamma");
});

test("the switch: hidden read-only, disabled without a token or the permission, usable with it", () => {
  const ro = M.switchState({ readOnly: true, token: true });
  assert.equal(ro.hidden, true); assert.equal(ro.disabled, true);
  const none = M.switchState({ token: false });
  assert.equal(none.hidden, false); assert.equal(none.disabled, true);
  assert.match(none.why, /view\.monitor/);
  const scoped = M.switchState({ token: true, why: "needs permission view.monitor" });
  assert.equal(scoped.disabled, true); assert.equal(scoped.why, "needs permission view.monitor");
  assert.deepEqual(M.switchState({ token: true, why: null }), { hidden: false, disabled: false, why: null });
  const t = M.switchTitle(true, "alpha", none);
  assert.match(t, /alpha is on/); assert.match(t, /Disabled: Unlock/); assert.match(t, /keeps running/);
  assert.match(M.switchTitle(false, "beta", M.switchState({ token: true })), /Click to turn it on/);
});

test("the ⓘ record says what off does, that Loopster keeps recording, default on, and the alerts caution", () => {
  const all = M.TIP.lines.join(" ");
  assert.equal(M.TIP.id, "monitor");
  assert.match(all, /on by default/);
  assert.match(all, /keeps running the project's loop and recording/);
  assert.match(all, /browser alerts for this project stop/);
  assert.match(all, /logo and the totals/);
});

test("the off panel: title with the name, the § 6c.2 D text and the Turn monitoring on button", () => {
  const p = M.offPanel("beta");
  assert.equal(p.title, "Monitoring is off for beta");
  assert.equal(p.text, "Loopster keeps running this project's loop and recording its progress. This dashboard does not read it until you turn monitoring on.");
  assert.equal(p.button, "Turn monitoring on");
});

function fakeDoc() {
  function node(tag) {
    const n = { tagName: tag, attrs: {}, children: [], listeners: {}, hidden: false, disabled: false, className: "", title: "",
      setAttribute(k, v) { this.attrs[k] = String(v); }, appendChild(c) { this.children.push(c); return c; },
      addEventListener(k, f) { this.listeners[k] = f; } };
    return n;
  }
  return { createElement: node, createTextNode: (t) => ({ text: t }) };
}

test("makeSwitch: role switch, aria-checked, click asks for the other state, disabled does nothing", () => {
  const asked = [];
  const b = M.makeSwitch(fakeDoc(), { on: true, name: "alpha", state: M.switchState({ token: true }), onToggle: (v) => asked.push(v) });
  assert.equal(b.attrs.role, "switch"); assert.equal(b.attrs["aria-checked"], "true");
  assert.equal(b.attrs["aria-label"], "Monitor alpha");
  b.listeners.click({ stopPropagation() {} });
  assert.deepEqual(asked, [false]);
  const d = M.makeSwitch(fakeDoc(), { on: false, name: "beta", state: M.switchState({ token: false }), onToggle: (v) => asked.push(v) });
  assert.equal(d.attrs["aria-checked"], "false"); assert.equal(d.disabled, true);
  d.listeners.click({ stopPropagation() {} });
  assert.deepEqual(asked, [false]);
  const h = M.makeSwitch(fakeDoc(), { on: true, name: "x", state: M.switchState({ readOnly: true }) });
  assert.equal(h.hidden, true);
});

test("request posts {p, on} to /api/monitor with the token; errors name the permission", async () => {
  let seen = null;
  const fake = (url, init) => { seen = { url, init }; return Promise.resolve({ status: 200, ok: true, json: () => Promise.resolve({ ok: true, p: "b2", monitored: true }) }); };
  const r = await M.request(fake, "tok", "b2", true);
  assert.equal(seen.url, "/api/monitor"); assert.equal(seen.init.method, "POST");
  assert.deepEqual(JSON.parse(seen.init.body), { p: "b2", on: true });
  assert.equal(seen.init.headers["X-Loop-Token"], "tok");
  assert.equal(r.ok, true); assert.equal(r.data.monitored, true);
  assert.equal(M.errorText({ status: 403, data: { permission: "view.monitor" } }), "Needs permission view.monitor");
  const down = await M.request(() => Promise.reject(new Error("offline")), "", "b2", false);
  assert.equal(down.ok, false); assert.equal(down.status, 0);
});

test("the pages load monitor.js before the scripts that use it, and the server serves it", () => {
  const idx = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const hub = readFileSync(new URL("../overview.html", import.meta.url), "utf8");
  assert.ok(idx.indexOf('<script src="/monitor.js" defer>') >= 0 && idx.indexOf("/monitor.js") < idx.indexOf("/app.js"));
  assert.ok(hub.indexOf('<script src="/monitor.js" defer>') >= 0 && hub.indexOf("/monitor.js") < hub.indexOf("/hub.js"));
  const srv = readFileSync(new URL("../loop_web.py", import.meta.url), "utf8");
  assert.match(srv, /"\/monitor\.js": \("monitor\.js"/);
});
