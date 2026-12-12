// The top bar's health (health.js): chips per
// system, the worst state, the popover's rows, graphs and runners, and that a live update changes no node when the
// answer is the same (no flicker) and only the changed chip when one figure changes.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const H = require("../health.js");

const fig = (key, text, state, extra) => Object.assign({ key, text, state, label: key, level: 1.5, level_text: "warning at 1.5" }, extra);
const LINUX = {
  read_at: 1000, worst: "warn", web: { started: 0, up_secs: 3 * 3600 + 5 * 60 },
  figures: [fig("load", "load 0.7", "ok"), fig("cpu", "CPU 45 %", "warn", { level: 40 }), fig("mem", "mem 80 % free", "ok", { level: 10 }),
    fig("disk", "disk 37 GB", "ok", { level: 5 })],
  live: { state: "ok", text: "1 running", running: 1, down: 0 },
  runners: [{ id: "a", name: "alpha", state: "running" },
    { id: "b", name: "beta", state: "stopped_unexpectedly", cause_text: "the computer restarted", last_seen: 900 }]
};

test("chips: the figures this machine has, then the liveness chip", () => {
  const c = H.chips(LINUX);
  assert.deepEqual(c.map((x) => x.key), ["load", "cpu", "mem", "disk", "live"]);
  assert.deepEqual(c.map((x) => x.text), ["load 0.7", "CPU 45 %", "mem 80 % free", "disk 37 GB", "1 running"]);
  assert.equal(c[1].state, "warn");
  assert.match(c[1].tip, /CPU pressure/);
  assert.match(c[1].tip, /warning at 1\.5|warning at/);
  const win = H.chips({ figures: [fig("busy", "CPU 97 % busy", "warn"), fig("mem", "mem 6 % free", "warn")], live: { state: "idle", text: "idle" } });
  assert.deepEqual(win.map((x) => x.key), ["busy", "mem", "live"]);
  assert.deepEqual(H.chips(null), []);
  assert.deepEqual(H.chips({}), []);
});

test("worst: bad over warn over ok over idle", () => {
  assert.equal(H.worst([{ state: "ok" }, { state: "warn" }, { state: "idle" }]), "warn");
  assert.equal(H.worst([{ state: "ok" }, { state: "bad" }, { state: "warn" }]), "bad");
  assert.equal(H.worst([{ state: "idle" }, { state: "ok" }]), "ok");
  assert.equal(H.worst([]), "idle");
});

test("fmtSpan: plain durations", () => {
  assert.equal(H.fmtSpan(30), "under a minute");
  assert.equal(H.fmtSpan(12 * 60), "12 min");
  assert.equal(H.fmtSpan(5 * 3600 + 12 * 60), "5 h 12 min");
  assert.equal(H.fmtSpan(3 * 86400 + 4 * 3600), "3 d 4 h");
});

test("graphs: points, ranges, the path and the level line", () => {
  const hist = [{ t: 0, load: 0.5, mem: 80 }, { t: 50, load: 2, mem: 60 }, { t: 100, load: 1 }];
  assert.deepEqual(H.series(hist, "load"), [[0, 0.5], [50, 2], [100, 1]]);
  assert.deepEqual(H.series(hist, "mem"), [[0, 80], [50, 60]]);
  assert.deepEqual(H.yRange("mem", [], 10), [0, 100]);
  const r = H.yRange("load", H.series(hist, "load"), 1.5);
  assert.equal(r[0], 0);
  assert.ok(r[1] > 2);
  assert.equal(H.pathD([[0, 0]], 0, 1, 0, 1), "");
  assert.equal(H.pathD([[0, 0], [10, 1]], 0, 10, 0, 1, 100, 10), "M0.0 10.0 L100.0 0.0");
  assert.equal(H.levelY(50, 0, 100, 30), 15);
  assert.equal(H.levelY(150, 0, 100, 30), null);
  assert.equal(H.histKey(hist), "3:0:100");
  assert.equal(H.histKey(null), "");
});

test("popoverView: rows, runners in plain words, the span and the uptime", () => {
  const hist = [];
  for (let i = 0; i <= 288; i++) hist.push({ t: 1000 + i * 300, load: 0.5, cpu: 10, mem: 80, disk: 37, run: 1, down: 0 });
  const v = H.popoverView(Object.assign({}, LINUX, { history: hist }), 0, null);
  assert.deepEqual(v.rows.map((r) => r.key), ["load", "cpu", "mem", "disk"]);
  assert.ok(v.rows.every((r) => r.d.startsWith("M")));
  assert.equal(v.rows[0].levelText, "warning at 1.5");
  assert.equal(v.rows[0].text, "load 0.7"); // no short value: the chip text
  assert.equal(H.popoverView({ figures: [fig("mem", "mem 80 % free", "ok", { value_text: "80 %" })] }).rows[0].text, "80 %");
  assert.equal(v.runners[0].word, "running");
  assert.equal(v.runners[1].word, "stopped unexpectedly");
  assert.match(v.runners[1].detail, /^because the computer restarted, last seen /);
  assert.equal(v.span, "Graphs: the last 1 d 0 h");
  assert.equal(v.up, "The web dashboard has been up for 3 h 5 min.");
  const empty = H.popoverView(LINUX, 0, null);
  assert.equal(empty.span, "Graphs appear after a few minutes.");
  assert.ok(empty.rows.every((r) => r.d === ""));
});

// ---- a small DOM stand-in, enough for mount(): elements, text, attributes, children, events ----
function fakeDoc() {
  const listeners = {};
  function node(tag) {
    const n = {
      tagName: tag, children: [], attrs: {}, parentNode: null, hidden: false, writes: 0, className: "", id: "",
      _text: "",
      get textContent() { return this._text; },
      set textContent(t) { this._text = String(t); this.writes++; this.children = []; },
      get firstChild() { return this.children[0] || null; },
      setAttribute(a, v) { this.attrs[a] = String(v); this.writes++; },
      getAttribute(a) { return a in this.attrs ? this.attrs[a] : null; },
      appendChild(c) { return this.insertBefore(c, null); },
      insertBefore(c, ref) {
        if (c.parentNode) c.parentNode.removeChild(c);
        const i = ref ? this.children.indexOf(ref) : -1;
        if (i < 0) this.children.push(c); else this.children.splice(i, 0, c);
        c.parentNode = this; this.writes++; return c;
      },
      removeChild(c) { this.children.splice(this.children.indexOf(c), 1); c.parentNode = null; this.writes++; return c; },
      contains(x) { for (let p = x; p; p = p.parentNode) if (p === this) return true; return false; },
      addEventListener() {}, focus() {}
    };
    return n;
  }
  const host = node("span");
  const doc = {
    visibilityState: "visible",
    documentElement: node("html"),
    createElement: node, createElementNS: (_ns, tag) => node(tag),
    getElementById: (id) => (id === "health-nav" ? host : null),
    addEventListener: (e, f) => { (listeners[e] = listeners[e] || []).push(f); }
  };
  const win = { addEventListener() {}, setInterval() {} }; // no fetch: mount() reads nothing on its own here
  return { doc, win, host };
}
function countWrites(n) { return n.writes + n.children.reduce((s, c) => s + countWrites(c), 0); }

test("mount: chips built once; the same answer changes nothing; one changed figure changes only its chip", () => {
  const { doc, win, host } = fakeDoc();
  const m = H.mount(doc, win);
  assert.ok(m);
  assert.equal(H.mount(doc, win), null, "a second mount does nothing");
  m.paint(LINUX);
  const btn = host.children[0], chips = btn.children[1];
  assert.deepEqual(chips.children.map((c) => c.textContent), ["load 0.7", "CPU 45 %", "mem 80 % free", "disk 37 GB", "1 running"]);
  assert.equal(btn.children[0].getAttribute("data-state"), "warn"); // the folded dot: the worst state
  const nodes = chips.children.slice(), before = countWrites(host);
  m.paint(JSON.parse(JSON.stringify(LINUX)));
  assert.equal(countWrites(host), before, "an unchanged answer writes nothing");
  const next = JSON.parse(JSON.stringify(LINUX));
  next.figures[0].text = "load 0.8";
  const loadBefore = nodes[0].writes, cpuBefore = nodes[1].writes;
  m.paint(next);
  assert.deepEqual(chips.children, nodes, "the same nodes, none replaced");
  assert.ok(nodes[0].writes > loadBefore);
  assert.equal(nodes[1].writes, cpuBefore);
  assert.equal(nodes[0].textContent, "load 0.8");
  // a figure this machine no longer reports goes away; the rest stay
  const fewer = JSON.parse(JSON.stringify(next));
  fewer.figures.splice(1, 1);
  m.paint(fewer);
  assert.deepEqual(chips.children.map((c) => c.getAttribute("data-key")), ["load", "mem", "disk", "live"]);
  assert.equal(chips.children[0], nodes[0]);
});

test("mount: the popover opens with its rows and closes; graphs redraw only when the samples change", () => {
  const { doc, win, host } = fakeDoc();
  const m = H.mount(doc, win);
  const hist = [{ t: 0, load: 0.5, cpu: 10, mem: 80, disk: 37, run: 1, down: 0 }, { t: 300, load: 0.6, cpu: 12, mem: 79, disk: 37, run: 1, down: 0 }];
  m.paint(Object.assign({}, LINUX, { history: hist }));
  const pop = host.children[1];
  assert.equal(pop.hidden, true);
  m.open(true);
  assert.equal(pop.hidden, false);
  assert.equal(host.children[0].getAttribute("aria-expanded"), "true");
  const rows = pop.children[1].children;
  assert.deepEqual(rows.map((r) => r.getAttribute("data-state")), ["ok", "warn", "ok", "ok"]);
  const path = rows[0].children[2].children[1];
  assert.match(path.getAttribute("d"), /^M/);
  const w = path.writes;
  m.paint(Object.assign({}, LINUX, { history: hist.slice() }));
  assert.equal(path.writes, w, "same samples: no redraw");
  m.paint(Object.assign({}, LINUX, { history: hist.concat([{ t: 600, load: 2, cpu: 50, mem: 70, disk: 36, run: 1, down: 0 }]) }));
  assert.ok(path.writes > w, "new samples: redrawn");
  const runners = pop.children[5].children;
  assert.equal(runners.length, 2);
  assert.equal(runners[1].children[2].textContent, "stopped unexpectedly");
  m.open(false);
  assert.equal(pop.hidden, true);
});

// 4.12 S014a: on a hub the chips spilled over the Overview link and the Machine picker, which was cut to "me…".
test("layout: the chips wrap inside the top bar and the Machine picker keeps its full width", () => {
  const css = readFileSync(new URL("../app.css", import.meta.url), "utf8");
  assert.match(css, /\.hn-chips \{[^}]*flex-wrap: wrap;/);
  assert.match(css, /@media \(min-width: 1025px\) \{ \.top-end \.health-nav \{ min-width: 15em; \} \}/);
  assert.match(css, /@media \(min-width: 1280px\) \{ \.top-end #machine-field \{ flex-wrap: wrap;[^}]*min-width: 26em; \} \.top-end #machine \{ flex: none; max-width: 18rem; \} \}/);
});
