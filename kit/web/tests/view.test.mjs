// Pure-function tests for kit/web/view.js (OWNER-UX § 5, 4.3 S002/S003): the `loopster.view` settings object
// (defaults, value-by-value fallback), theme resolution (System follows the OS), and the attributes it sets.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const V = require("../view.js");

test("defaults: theme system, version 1", () => {
  const d = V.defaults();
  assert.equal(d.v, 1);
  assert.equal(d.theme, "system");
  assert.equal(V.KEY, "loopster.view");
});

test("sanitize keeps valid values and replaces bad ones one by one", () => {
  assert.equal(V.sanitize({ theme: "dark" }).theme, "dark");
  assert.equal(V.sanitize({ theme: "light" }).theme, "light");
  assert.equal(V.sanitize({ theme: "purple" }).theme, "system");
  assert.equal(V.sanitize({ theme: 3 }).theme, "system");
  assert.equal(V.sanitize(null).theme, "system");
  assert.equal(V.sanitize("nonsense").theme, "system");
  assert.equal(V.sanitize([1, 2]).theme, "system");
});

test("parse never throws on broken storage", () => {
  assert.equal(V.parse(null).theme, "system");
  assert.equal(V.parse("{not json").theme, "system");
  assert.equal(V.parse('{"v":1,"theme":"dark"}').theme, "dark");
});

test("resolveTheme: System follows the OS, an explicit choice wins", () => {
  assert.equal(V.resolveTheme("system", true), "dark");
  assert.equal(V.resolveTheme("system", false), "light");
  assert.equal(V.resolveTheme("light", true), "light");
  assert.equal(V.resolveTheme("dark", false), "dark");
  assert.equal(V.resolveTheme("bogus", true), "dark");
});

test("attrs: the <html> attributes for a settings object", () => {
  assert.deepEqual(V.attrs({ theme: "system" }, true), { "data-theme": "dark", "data-theme-pref": "system",
    "data-text": "m", "data-density": "comfortable", "data-clock": "24", "data-motion": "full",
    "data-motion-pref": "full", "data-explain": "short", "data-palette": "default", "data-health": "on",
    "data-logo-glow-none": "off", "data-logo-glow-running": "on", "data-logo-glow-paused": "off", "data-logo-glow-warn": "on",
    "data-logo-glow-stopped": "on", "data-logo-glow-stopping": "on" });
  const a = V.attrs({ theme: "light", text: "l", density: "compact", clock: "12", motion: "reduced", explain: "off", palette: "cb" }, true);
  assert.equal(a["data-theme"], "light");
  assert.equal(a["data-text"], "l");
  assert.equal(a["data-density"], "compact");
  assert.equal(a["data-clock"], "12");
  assert.equal(a["data-motion"], "reduced");
  assert.equal(a["data-explain"], "off");
  assert.equal(a["data-palette"], "cb");
  assert.equal(a["data-health"], "on");
  // health in the top bar: on by default, "off" hides it, anything else is the default
  assert.equal(V.attrs({ health: "off" }, false)["data-health"], "off");
  assert.equal(V.attrs({ health: "maybe" }, false)["data-health"], "on");
});

test("motion: the OS reduced-motion setting turns Full into reduced", () => {
  assert.equal(V.attrs({ motion: "full" }, false, true)["data-motion"], "reduced");
  assert.equal(V.attrs({ motion: "full" }, false, true)["data-motion-pref"], "full");
  assert.equal(V.attrs({ motion: "full" }, false, false)["data-motion"], "full");
  assert.equal(V.attrs({ motion: "reduced" }, false, false)["data-motion"], "reduced");
});

test("defaults of every setting (OWNER-UX § 5, § 6l)", () => {
  const d = V.defaults();
  assert.deepEqual([d.text, d.density, d.clock, d.motion, d.explain, d.palette],
    ["m", "comfortable", "24", "full", "short", "default"]);
  assert.deepEqual(d.status, { done: "#2da44e", run: "#008080", retry: "#e3b300", halt: "#c13067" });
});

test("bad values fall back one by one, the rest is kept", () => {
  const v = V.sanitize({ theme: "dark", text: "xl", clock: 12, palette: "cb", status: { done: "#ABCDEF", run: "red", retry: "#12345", halt: null } });
  assert.equal(v.theme, "dark");
  assert.equal(v.text, "m");
  assert.equal(v.clock, "24"); // a number is not a stored value
  assert.equal(v.palette, "cb");
  assert.deepEqual(v.status, { done: "#abcdef", run: "#008080", retry: "#e3b300", halt: "#c13067" });
  assert.equal(V.sanitize({ status: "x" }).status.done, "#2da44e");
});

test("status colours: partial patch, CSS variables, reset of the group only", () => {
  const m = V.merge(V.merge(V.defaults(), { clock: "12" }), { status: { run: "#112233" } });
  assert.equal(m.status.run, "#112233");
  assert.equal(m.status.done, "#2da44e");
  const st = Object.fromEntries(Object.entries(V.cssVars(m)).filter(([k]) => k.startsWith("--st-")));
  assert.deepEqual(st, { "--st-done": "#2da44e", "--st-run": "#112233", "--st-retry": "#e3b300", "--st-halt": "#c13067" });
  const r = V.resetView(m, "status");
  assert.equal(r.status.run, "#008080");
  assert.equal(r.clock, "12"); // the rest stays
  const all = V.resetView(m);
  assert.equal(all.clock, "24");
  assert.equal(all.status.run, "#008080");
});

test("status colours win on a badge that also has an .st-* class (app.css order, 4.3 S007)", async () => {
  const { readFileSync } = await import("node:fs");
  const css = readFileSync(new URL("../app.css", import.meta.url), "utf8");
  // same specificity, so the later rule wins: every .sx-<state> rule must come after every .st-* colour rule
  const lastSt = Math.max(...[".st-ok {", ".st-warn {", ".st-bad {", ".st-run {", ".st-muted {"].map((s) => css.indexOf(s)));
  for (const k of ["done", "run", "retry", "halt"]) {
    const i = css.indexOf(".sx-" + k + " { color: var(--st-" + k + "); }");
    assert.ok(i > lastSt, ".sx-" + k + " must follow the .st-* rules (at " + i + ", last .st-* at " + lastSt + ")");
  }
});

test("clock: 24 h and 12 h", () => {
  assert.equal(V.fmtHM(14, 5, "24"), "14:05");
  assert.equal(V.fmtHM(14, 5, "12"), "2:05 PM");
  assert.equal(V.fmtHM(0, 0, "12"), "12:00 AM");
  assert.equal(V.fmtHM(12, 30, "12"), "12:30 PM");
  assert.equal(V.fmtHM(9, 7), "09:07");
});

test("fmtTime: today, another day, another year, in the zone", () => {
  const now = Date.UTC(2026, 11, 6, 12, 0) / 1000; // Sun 6 Dec 2026 12:00 UTC
  const today = Date.UTC(2026, 11, 6, 8, 32) / 1000;
  assert.equal(V.fmtTime(today, 0, "24", now), "08:32");
  assert.equal(V.fmtTime(today, 180, "24", now), "11:32"); // GMT+3
  assert.equal(V.fmtTime(today, 0, "12", now), "8:32 AM");
  const mon = Date.UTC(2026, 10, 30, 14, 32) / 1000; // Mon 30 Nov 2026
  assert.equal(V.fmtTime(mon, 0, "24", now), "Mon 14:32");
  assert.equal(V.fmtTime(mon, 0, "12", now), "Mon 2:32 PM");
  const old = Date.UTC(2025, 10, 30, 14, 32) / 1000;
  assert.equal(V.fmtTime(old, 0, "24", now), "2025-11-30 14:32");
  // the zone moves the day boundary: 22:30 UTC on 5 Dec is 01:30 on 6 Dec in GMT+3
  assert.equal(V.fmtTime(Date.UTC(2026, 11, 5, 22, 30) / 1000, 180, "24", now), "01:30");
  assert.equal(V.fmtTime(null, 0, "24", now), "–");
});

test("merge applies a patch and sanitizes the result", () => {
  const m = V.merge(V.defaults(), { theme: "dark" });
  assert.equal(m.theme, "dark");
  assert.equal(V.merge(m, { theme: "neon" }).theme, "system");
  assert.equal(V.merge(m, { other: 1 }).other, undefined);
});

// ---------- Logo appearance (OWNER-UX § 6c "User-adjustable", 4.3 S006) ----------
test("logo defaults: S005 colours, glow on except 'none', 2 s + 2 s, separate timing", () => {
  const l = V.defaults().logo;
  assert.deepEqual(V.LOGO_STATES, ["none", "running", "paused", "stopping", "warn", "stopped"]);
  assert.equal(l.same, false);
  assert.deepEqual(l.none, { claw: "#9d52ec", glow: "#9d52ec", on: false, fin: 2, fout: 2, body: "" });
  assert.deepEqual(l.paused, { claw: "#8b95a1", glow: "#9aa3ad", on: false, fin: 2, fout: 2 });
  assert.deepEqual(l.running, { claw: "#9d52ec", glow: "#9d52ec", on: true, fin: 2, fout: 2 });
  assert.deepEqual(l.warn, { claw: "#e39a00", glow: "#f0a500", on: true, fin: 2, fout: 2 });
  assert.deepEqual(l.stopped, { claw: "#e0313c", glow: "#ff3b47", on: true, fin: 2, fout: 2 });
});

test("logo validation: hex colours only, booleans only, seconds clamped to 0.5–10 in 0.5 steps", () => {
  const l = V.sanitize({ logo: { same: "yes", stopped: { claw: "#FF0000", glow: "red", on: "no", fin: 1, fout: 30 },
    warn: { claw: "#12345", glow: "#0000ff", on: false, fin: 0.1, fout: 2.7 }, running: { fin: "x", fout: null }, none: 7 } }).logo;
  assert.equal(l.same, false);
  assert.deepEqual(l.stopped, { claw: "#ff0000", glow: "#ff3b47", on: true, fin: 1, fout: 10 });
  assert.deepEqual(l.warn, { claw: "#e39a00", glow: "#0000ff", on: false, fin: 0.5, fout: 2.5 });
  assert.equal(l.running.fin, 2); assert.equal(l.running.fout, 2);
  assert.deepEqual(l.none, V.defaults().logo.none);
  assert.deepEqual(V.sanitize({ logo: "junk" }).logo, V.defaults().logo);
});

test("logo partial patches merge per state and field; reset('logo') touches only the logo", () => {
  let v = V.merge(V.defaults(), { theme: "dark", logo: { stopped: { claw: "#ff0000" } } });
  v = V.merge(v, { logo: { stopped: { glow: "#0000ff", fin: 1, fout: 3 } } });
  assert.deepEqual(v.logo.stopped, { claw: "#ff0000", glow: "#0000ff", on: true, fin: 1, fout: 3 });
  assert.deepEqual(v.logo.warn, V.defaults().logo.warn);
  const r = V.resetView(v, "logo");
  assert.deepEqual(r.logo, V.defaults().logo);
  assert.equal(r.theme, "dark");
  assert.deepEqual(V.resetView(v, "status").logo, v.logo);
});

test("keyframe split follows fade-in ÷ (fade-in + fade-out)", () => {
  assert.equal(V.logoSplit(2, 2), 50);
  assert.equal(V.logoSplit(1, 3), 25);
  assert.equal(V.logoSplit(3, 1), 75);
  assert.equal(V.logoSplit(0.5, 10), 4.76);
  assert.equal(V.logoKeyframes(2, 2), null); // equal times use the stylesheet's logo-glow
  const k = V.logoKeyframes(1, 3);
  assert.equal(k.name, "logo-glow-s2500");
  assert.match(k.css, /^@keyframes logo-glow-s2500 \{/);
  assert.match(k.css, /0%, 100% \{ filter: drop-shadow\(0 0 0 color-mix\(in srgb, var\(--glow\) 0%, transparent\)\)/);
  assert.match(k.css, / 25% \{ filter: drop-shadow\(0 0 calc\(3px \* var\(--glow-width, 1\)\) color-mix\(in srgb, var\(--glow\) min\(100%, calc\(100% \* var\(--glow-intensity, 1\)\)\), transparent\)\)/);
});

test("logo CSS variables and attributes: colours, times, animation name, glow on/off, same timing", () => {
  let v = V.merge(V.defaults(), { logo: { stopped: { claw: "#ff0000", glow: "#0000ff", fin: 1, fout: 3 }, warn: { on: false } } });
  let cv = V.cssVars(v);
  assert.equal(cv["--claw-stopped"], "#ff0000");
  assert.equal(cv["--glow-stopped"], "#0000ff");
  assert.equal(cv["--fade-in-stopped"], "1s");
  assert.equal(cv["--fade-out-stopped"], "3s");
  assert.equal(cv["--anim-stopped"], "logo-glow-s2500");
  assert.equal(cv["--anim-running"], "logo-glow");
  assert.equal(cv["--claw-none"], "#9d52ec");
  let a = V.attrs(v, false, false);
  assert.equal(a["data-logo-glow-warn"], "off");
  assert.equal(a["data-logo-glow-stopped"], "on");
  assert.equal(a["data-logo-glow-none"], "off");
  // same timing: every state takes the running state's times
  v = V.merge(v, { logo: { same: true, running: { fin: 3, fout: 1 } } });
  cv = V.cssVars(v);
  for (const s of V.LOGO_STATES) {
    assert.equal(cv["--fade-in-" + s], "3s"); assert.equal(cv["--fade-out-" + s], "1s");
    assert.equal(cv["--anim-" + s], "logo-glow-s7500");
  }
  assert.deepEqual(V.logoTimes(v.logo, "stopped"), { fin: 3, fout: 1 });
});

// ---- 4.4 S020 (OWNER-UX § 6c.2 C): paused row, the none row's body colour, the body/claws switches ----
test("logo watch switches: all on by default, booleans only, per part and state", () => {
  const all = { running: true, paused: true, stopping: true, warn: true, stopped: true };
  assert.deepEqual(V.defaults().logo.watch, { upper: all, lower: all, health: { warn: true, stopped: true } });
  assert.deepEqual(V.LOGO_WATCH, ["running", "paused", "stopping", "warn", "stopped"]);
  const w = V.sanitize({ logo: { watch: { upper: { running: false, paused: "no", none: false }, lower: 7 } } }).logo.watch;
  assert.deepEqual(w.upper, { running: false, paused: true, stopping: true, warn: true, stopped: true });
  assert.deepEqual(w.lower, all);
  assert.deepEqual(V.sanitize({ logo: { watch: "junk" } }).logo.watch, { upper: all, lower: all, health: { warn: true, stopped: true } });
});

test("logo: 4.3 settings load unchanged with the new defaults added", () => {
  const old = { v: 1, theme: "dark", logo: { same: false, none: { claw: "#112233", glow: "#9d52ec", on: true, fin: 2, fout: 2 },
    running: { claw: "#9d52ec", glow: "#9d52ec", on: true, fin: 2, fout: 2 },
    warn: { claw: "#e39a00", glow: "#f0a500", on: true, fin: 2, fout: 2 },
    stopped: { claw: "#e0313c", glow: "#ff3b47", on: false, fin: 1, fout: 3 } } };
  const l = V.parse(JSON.stringify(old)).logo;
  assert.equal(l.none.claw, "#112233"); assert.equal(l.none.on, true); assert.equal(l.none.body, "");
  assert.deepEqual(l.stopped, { claw: "#e0313c", glow: "#ff3b47", on: false, fin: 1, fout: 3 });
  assert.deepEqual(l.paused, V.defaults().logo.paused);
  assert.deepEqual(l.watch, V.defaults().logo.watch);
});

test("logo none.body: a hex colour or empty (the theme's teal); --body-none empty clears the variable", () => {
  assert.equal(V.sanitize({ logo: { none: { body: "#ABCDEF" } } }).logo.none.body, "#abcdef");
  assert.equal(V.sanitize({ logo: { none: { body: "teal" } } }).logo.none.body, "");
  let v = V.merge(V.defaults(), { logo: { none: { body: "#123456" } } });
  assert.equal(V.cssVars(v)["--body-none"], "#123456");
  v = V.merge(v, { logo: { none: { body: "" } } });
  assert.equal(v.logo.none.body, "");
  assert.equal(V.cssVars(v)["--body-none"], "");
  assert.equal(V.cssVars(v)["--claw-paused"], "#8b95a1");
});

test("logo watch patches merge per part and state; paused glow attribute; reset restores the switches", () => {
  let v = V.merge(V.defaults(), { logo: { watch: { lower: { running: false } } } });
  v = V.merge(v, { logo: { watch: { upper: { stopped: false } } } });
  assert.equal(v.logo.watch.lower.running, false);
  assert.equal(v.logo.watch.upper.stopped, false);
  assert.equal(v.logo.watch.upper.running, true);
  v = V.merge(v, { logo: { paused: { on: true } } });
  assert.equal(V.attrs(v, false, false)["data-logo-glow-paused"], "on");
  const r = V.resetView(v, "logo");
  assert.deepEqual(r.logo.watch, V.defaults().logo.watch);
  assert.equal(r.logo.paused.on, false);
});

// OWNER-UX § 2 (4.5 S003): each step's finish time (done) or start time (running) in the tree, full date in tooltips
test("fmtFull: full date with the zone label, both clocks", () => {
  const t = Date.UTC(2026, 10, 30, 14, 32) / 1000; // Mon 30 Nov 2026 14:32 UTC
  assert.equal(V.fmtFull(t, 0, "24"), "Mon 30 Nov 2026 14:32 GMT+0");
  assert.equal(V.fmtFull(t, 180, "24"), "Mon 30 Nov 2026 17:32 GMT+3");
  assert.equal(V.fmtFull(t, -330, "12"), "Mon 30 Nov 2026 9:02 AM GMT−5:30");
  assert.equal(V.fmtFull(t, 600, "24"), "Tue 1 Dec 2026 00:32 GMT+10"); // the zone moves the date
  assert.equal(V.fmtFull(undefined, 0, "24"), "–");
  assert.equal(V.zoneLabel(0), "GMT+0");
  assert.equal(V.zoneLabel(345), "GMT+5:45");
});

test("stepWhen: done → finish time, running → start time, never a guess", () => {
  const now = Date.UTC(2026, 11, 6, 12, 0) / 1000;
  const today = Date.UTC(2026, 11, 6, 8, 32) / 1000, mon = Date.UTC(2026, 10, 30, 14, 32) / 1000;
  const old = Date.UTC(2025, 10, 30, 14, 32) / 1000;
  assert.deepEqual(V.stepWhen({ state: "done", started: mon, finished: today }, 0, "24", now),
    { kind: "finished", t: today, text: "08:32", title: "Finished Sun 6 Dec 2026 08:32 GMT+0" });
  assert.equal(V.stepWhen({ state: "done", finished: mon }, 0, "24", now).text, "Mon 14:32");
  assert.equal(V.stepWhen({ state: "done", finished: old }, 0, "24", now).text, "2025-11-30 14:32");
  assert.equal(V.stepWhen({ state: "done", finished: today }, 0, "12", now).text, "8:32 AM");
  const run = V.stepWhen({ state: "running", started: mon }, 180, "12", now);
  assert.deepEqual(run, { kind: "started", t: mon, text: "Mon 5:32 PM", title: "Started Mon 30 Nov 2026 5:32 PM GMT+3" });
  assert.equal(V.stepWhen({ state: "finishing", started: today, finished: null }, 0, "24", now).kind, "started");
  assert.equal(V.stepWhen({ state: "done", started: mon, finished: null }, 0, "24", now), null); // no step done line
  assert.equal(V.stepWhen({ state: "pending", started: mon }, 0, "24", now), null);
  assert.equal(V.stepWhen({ state: "running" }, 0, "24", now), null);
  assert.equal(V.stepWhen(null, 0, "24", now), null);
});

test("logo watch: 4.4 body/claws switches are read as upper/lower claw (2026-12-07)", () => {
  const w = V.sanitize({ logo: { watch: { body: { stopped: false }, claws: { running: false } } } }).logo.watch;
  assert.equal(w.upper.stopped, false); assert.equal(w.upper.running, true);
  assert.equal(w.lower.running, false); assert.equal(w.lower.stopped, true);
  assert.equal("body" in w, false); assert.equal("claws" in w, false);
  const n = V.sanitize({ logo: { watch: { upper: { warn: false }, body: { warn: true } } } }).logo.watch;
  assert.equal(n.upper.warn, false); // the new key wins over the old one
});

// Kit 4.5: Glow width, Glow intensity and Logo size in ⚙ Settings › Logo, per browser.
test("logo scales: defaults 1×, ranges, step 0.25, bad values fall back to 1", () => {
  const l = V.defaults().logo;
  assert.equal(l.glowWidth, 1); assert.equal(l.glowIntensity, 1); assert.equal(l.size, 1);
  assert.deepEqual(V.LOGO_SCALES.glowWidth, { min: 0.5, max: 3, step: 0.25, dflt: 1, css: "--glow-width",
    label: "Glow width", tip: "How far the logo's glow spreads; 1× is the default" });
  assert.deepEqual([V.LOGO_SCALES.glowIntensity.min, V.LOGO_SCALES.glowIntensity.max], [0.25, 2]);
  assert.deepEqual([V.LOGO_SCALES.size.min, V.LOGO_SCALES.size.max], [0.5, 1.5]);
  const ok = V.sanitize({ logo: { glowWidth: 3, glowIntensity: 0.25, size: 1.5 } }).logo;
  assert.deepEqual([ok.glowWidth, ok.glowIntensity, ok.size], [3, 0.25, 1.5]);
  const low = V.sanitize({ logo: { glowWidth: 0.25, glowIntensity: 0, size: 0.4 } }).logo;
  assert.deepEqual([low.glowWidth, low.glowIntensity, low.size], [1, 1, 1]);
  const high = V.sanitize({ logo: { glowWidth: 3.25, glowIntensity: 2.5, size: 2 } }).logo;
  assert.deepEqual([high.glowWidth, high.glowIntensity, high.size], [1, 1, 1]);
  const text = V.sanitize({ logo: { glowWidth: "2", glowIntensity: "wide", size: null } }).logo;
  assert.deepEqual([text.glowWidth, text.glowIntensity, text.size], [1, 1, 1]);
  assert.equal(V.sanitize({ logo: { glowWidth: 1.6 } }).logo.glowWidth, 1.5); // snapped to the 0.25 step
  let v = V.merge(V.defaults(), { logo: { glowWidth: 2 } });
  v = V.merge(v, { logo: { size: 0.75 } });
  assert.deepEqual([v.logo.glowWidth, v.logo.glowIntensity, v.logo.size], [2, 1, 0.75]);
  assert.equal(V.resetView(v, "logo").logo.glowWidth, 1);
});

test("logo scales become --glow-width / --glow-intensity / --logo-scale", () => {
  const cv = V.cssVars(V.merge(V.defaults(), { logo: { glowWidth: 0.5, glowIntensity: 2, size: 1.25 } }));
  assert.equal(cv["--glow-width"], "0.5"); assert.equal(cv["--glow-intensity"], "2"); assert.equal(cv["--logo-scale"], "1.25");
  const d = V.cssVars(V.defaults());
  assert.equal(d["--glow-width"], "1"); assert.equal(d["--glow-intensity"], "1"); assert.equal(d["--logo-scale"], "1");
});

test("boot sets the scale variables on <html> on load and again on change", () => {
  const props = {}, store = { "loopster.view": JSON.stringify({ v: 1, logo: { glowWidth: 3, size: 0.5 } }) };
  const html = { setAttribute() {}, getAttribute() { return null; }, style: { setProperty(n, val) { props[n] = val; } } };
  const doc = { documentElement: html, readyState: "loading", addEventListener() {}, getElementById() { return null; } };
  const win = { document: doc, location: { hash: "", pathname: "/" }, history: {}, addEventListener() {}, dispatchEvent() {}, CustomEvent: function () {},
    localStorage: { getItem: (k) => store[k] || null, setItem: (k, val) => { store[k] = val; } } };
  const api = require("../view.js");
  const saved = { get: api.get, set: api.set, reset: api.reset };
  api.boot(win);
  assert.equal(props["--glow-width"], "3"); assert.equal(props["--logo-scale"], "0.5"); assert.equal(props["--glow-intensity"], "1");
  api.set({ logo: { glowIntensity: 1.75 } });
  assert.equal(props["--glow-intensity"], "1.75");
  assert.equal(JSON.parse(store["loopster.view"]).logo.glowIntensity, 1.75);
  Object.assign(api, saved);
});

// ---- Kit 4.5: the pink "stopping" row ----
test("logo stopping row: pink defaults, glow on, label and what; old stored settings gain it", () => {
  const l = V.defaults().logo;
  assert.deepEqual(l.stopping, { claw: "#e8489a", glow: "#ff5fb4", on: true, fin: 2, fout: 2 });
  assert.equal(V.LOGO.stopping.label, "Stopping");
  assert.match(V.LOGO.stopping.what, /set to stop: stop flag, stop after its program, or a pending kit upgrade stop/);
  assert.equal(V.logoLabel("stopping"), "Stopping");
  const old = { v: 1, logo: { running: { claw: "#112233" }, paused: { on: true },
    watch: { upper: { running: false, paused: true, warn: true, stopped: true }, lower: { paused: false } } } };
  const p = V.parse(JSON.stringify(old)).logo;
  assert.deepEqual(p.stopping, l.stopping);
  assert.equal(p.running.claw, "#112233");
  assert.equal(p.watch.upper.stopping, true); assert.equal(p.watch.upper.running, false);
  assert.equal(p.watch.lower.stopping, true); assert.equal(p.watch.lower.paused, false);
  const s = V.sanitize({ logo: { stopping: { claw: "#AA0011", on: false, fin: 4 }, watch: { lower: { stopping: false } } } }).logo;
  assert.deepEqual(s.stopping, { claw: "#aa0011", glow: "#ff5fb4", on: false, fin: 4, fout: 2 });
  assert.equal(s.watch.lower.stopping, false);
  const css = V.cssVars(V.defaults());
  assert.equal(css["--claw-stopping"], "#e8489a"); assert.equal(css["--glow-stopping"], "#ff5fb4");
  assert.equal(V.attrs({ logo: { stopping: { on: false } } })["data-logo-glow-stopping"], "off");
});

// 4.11 logo body health: the body's switches are watch.health, never watch.body
test("logo watch.health: warn and stopped default on, read, merged and saved; older settings load unchanged", () => {
  assert.deepEqual(V.LOGO_HEALTH, ["warn", "stopped"]);
  assert.deepEqual(V.defaults().logo.watch.health, { warn: true, stopped: true });
  const h = V.sanitize({ logo: { watch: { health: { warn: false, stopped: "no", running: false } } } }).logo.watch.health;
  assert.deepEqual(h, { warn: false, stopped: true });
  let v = V.merge(V.defaults(), { logo: { watch: { health: { stopped: false } } } });
  v = V.merge(v, { logo: { watch: { upper: { warn: false } } } });
  assert.deepEqual(v.logo.watch.health, { warn: true, stopped: false });
  assert.equal(v.logo.watch.upper.warn, false);
  const back = V.parse(JSON.stringify(v)).logo.watch;
  assert.deepEqual(back.health, { warn: true, stopped: false });
  const old = V.sanitize({ logo: { watch: { upper: { warn: false }, lower: { running: false } } } }).logo.watch;
  assert.deepEqual(old.health, { warn: true, stopped: true });
  assert.equal(old.upper.warn, false); assert.equal(old.lower.running, false);
  assert.deepEqual(V.resetView(v, "logo").logo.watch.health, { warn: true, stopped: true });
});

test("logo watch.health: a 4.4 watch.body still maps to the upper claw, never to the body's health switches", () => {
  const w = V.sanitize({ logo: { watch: { body: { warn: false, stopped: false } } } }).logo.watch;
  assert.equal(w.upper.warn, false); assert.equal(w.upper.stopped, false);
  assert.deepEqual(w.health, { warn: true, stopped: true });
});

test("logo watch.health reaches logoState through the toggles the pages pass (view.logo.watch)", () => {
  const B = require("../brand.js");
  const row = { id: "p", name: "p", monitored: true, runner_stopped: { cause: "killed", text: "the computer restarted", since: 1 } };
  const on = B.logoState({ platforms: [row], selected: "p", now: 100, toggles: V.defaults().logo.watch });
  assert.equal(on.body.state, "stopped");
  const off = V.merge(V.defaults(), { logo: { watch: { health: { stopped: false } } } });
  assert.equal(B.logoState({ platforms: [row], selected: "p", now: 100, toggles: off.logo.watch }).body.state, "none");
});
