// Watchdog tests for kit/web/stale.js (4.1 S058): a frozen stream turns the page "connection lost" with a banner,
// a ping resets the timer, the next snapshot clears the banner, a stuck server-side check turns the page amber.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const L = require("../stale.js");

function clock(start) { // a fake clock in ms: the watchdog takes `now` from its options
  const c = { t: start || 1_000_000_000_000 };
  c.now = () => c.t;
  c.add = (s) => { c.t += s * 1000; };
  return c;
}
function make(c, extra) {
  const lost = [];
  const w = L.create(Object.assign({ now: c.now, fmtTime: (t) => "T" + Math.round(t), onLost: () => lost.push(c.t) }, extra || {}));
  return { w, lost };
}

test("no event for 40 s: connection lost, banner with the age and the last update", () => {
  const c = clock(), { w, lost } = make(c);
  w.arm(); w.snapshot();
  const t0 = c.t / 1000;
  c.add(39); assert.equal(w.tick(), false); assert.equal(w.view().state, "live"); assert.equal(w.view().banner, null);
  c.add(1); assert.equal(w.tick(), true);
  assert.equal(lost.length, 1);
  const v = w.view();
  assert.equal(v.state, "lost");
  assert.equal(v.banner, "Data not updated for 40 s — last update T" + Math.round(t0) + ". Reconnecting…");
  c.add(25); w.tick(); // the age counts up every second
  assert.match(w.view().banner, /^Data not updated for 1 min 05 s — /);
  assert.equal(lost.length, 1); // one lost call per 40 s, not per tick
  c.add(15); w.tick();
  assert.equal(lost.length, 2); // still nothing 40 s later: reconnect again
});

test("a ping resets the timer; any other event too", () => {
  const c = clock(), { w, lost } = make(c);
  w.arm(); w.snapshot();
  for (let i = 0; i < 10; i++) { c.add(15); w.ping({ t: c.t / 1000, checked: c.t / 1000 - 1 }); assert.equal(w.tick(), false); }
  c.add(30); w.event(); c.add(30); assert.equal(w.tick(), false);
  assert.equal(lost.length, 0);
  assert.equal(w.view().state, "live");
});

test("the next snapshot clears the banner; a ping alone does not", () => {
  const c = clock(), { w } = make(c);
  w.arm(); w.snapshot();
  c.add(41); w.tick();
  assert.equal(w.view().state, "lost");
  w.ping({ t: c.t / 1000, checked: c.t / 1000 });
  assert.equal(w.view().state, "lost");
  assert.notEqual(w.view().banner, null);
  w.snapshot();
  assert.equal(w.view().state, "live");
  assert.equal(w.view().banner, null);
  assert.equal(w.view().age, 0);
});

test("alive() resets the timer without making the data fresher", () => {
  const c = clock(), { w, lost } = make(c);
  w.arm(); w.snapshot();
  for (let i = 0; i < 5; i++) { c.add(30); w.alive(); assert.equal(w.tick(), false); }
  assert.equal(lost.length, 0);
  assert.equal(w.view().state, "stale");
  assert.equal(Math.round(w.view().age), 150);
});

test("lose() shows the banner at once (the stream closed); before any data it says so", () => {
  const c = clock(), { w, lost } = make(c);
  w.lose();
  assert.equal(w.view().state, "lost");
  assert.equal(w.view().banner, "No data received yet. Reconnecting…");
  assert.equal(lost.length, 0); // the caller already reconnects
  assert.equal(w.view().age, null);
});

test("pings that report an old server-side check turn the page amber after 60 s", () => {
  const c = clock(), { w } = make(c);
  w.arm(); w.snapshot();
  const checked = c.t / 1000;
  for (let i = 0; i < 4; i++) { c.add(15); w.ping({ t: c.t / 1000, checked: checked }); w.tick(); }
  assert.equal(w.view().state, "live"); // 60 s: not yet older than 60 s
  c.add(1); w.tick();
  assert.equal(w.view().state, "stale");
  assert.equal(w.view().banner, null); // pings arrive: not lost
  assert.equal(Math.round(w.view().age), 61);
  c.add(14); w.ping({ t: c.t / 1000, checked: c.t / 1000 - 2 }); // the watcher caught up
  assert.equal(w.view().state, "live");
  assert.equal(Math.round(w.view().age), 2);
});

test("a server clock ahead or behind does not matter: only t − checked counts", () => {
  const c = clock(), { w } = make(c);
  w.arm(); w.snapshot();
  c.add(15); w.ping({ t: c.t / 1000 + 3600, checked: c.t / 1000 + 3600 - 5 });
  assert.equal(Math.round(w.view().age), 5);
  c.add(15); w.ping({ t: c.t / 1000 - 7200, checked: null }); // no check yet: only the event counts
  assert.equal(Math.round(w.view().age), 20);
  w.ping("junk"); w.ping(null);
  assert.equal(w.view().state, "live");
});

test("fmtAge: seconds, minutes, hours", () => {
  assert.equal(L.fmtAge(0), "0 s");
  assert.equal(L.fmtAge(59.6), "59 s");
  assert.equal(L.fmtAge(65), "1 min 05 s");
  assert.equal(L.fmtAge(3725), "1 h 02 min");
  assert.equal(L.fmtAge(null), "–");
});

test("updatedText: the header line next to the status dot", () => {
  assert.equal(L.updatedText(null), "not updated yet");
  assert.equal(L.updatedText(4.2), "updated 4 s ago");
  assert.equal(L.updatedText(130), "updated 2 min 10 s ago");
});
