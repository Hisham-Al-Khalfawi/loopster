// Pure-function tests for kit/web/brand.js (OWNER-UX § 6c, 4.3 S004): the name, the author credit and the
// About popover rows.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const B = require("../brand.js");

test("name and author credit", () => {
  assert.equal(B.NAME, "Loopster");
  assert.equal(B.AUTHOR, "Hisham Al-Khalfawi");
  assert.equal(B.LICENSE, "Personal, non-commercial use");
});

test("about rows: version with or without v, author, licence", () => {
  const rows = B.aboutRows("4.3.0");
  assert.deepEqual(rows.slice(0, 3), [["Version", "v4.3.0"], ["Author", "Hisham Al-Khalfawi"], ["Licence", "Personal, non-commercial use"]]);
  assert.equal(B.aboutRows("v4.3.0")[0][1], "v4.3.0");
  assert.equal(B.aboutRows(" ")[0][1], "unknown");
  assert.equal(B.aboutRows(undefined)[0][1], "unknown");
});

test("no source link while the repository is private", () => {
  assert.equal(B.REPO, "");
  assert.ok(!B.aboutRows("4.3.0").some((r) => r[0] === "Source"));
});

// ---- logo state (OWNER-UX § 6c, 4.3 S005; per project with the paused state, § 6c.2 A–C, 4.4 S020) ----
const NOW = 1_800_000_000;
const plat = (o) => Object.assign({ id: "p", name: "alpha", runner_active: false, steps_done: 3, steps_total: 3,
  stop_flag: false, hold: false, stop_after: false, wait: null }, o);
const st = (v) => B.logoState(Object.assign({ conn: "live", now: NOW, plan: null, platforms: [], selected: null }, v));
const both = (r) => [r.upper.state, r.lower.state];
// one project in a given state (alone: the lower claw copies the upper claw)
const one = (o) => st({ platforms: [plat(o)], selected: "p" }).upper;
const RUN = { runner_active: true, steps_done: 1, step: "S002" };

test("logo: the result names both parts and joins their reasons", () => {
  const r = st({ platforms: [plat()], selected: "p" });
  assert.deepEqual(Object.keys(r).sort(), ["body", "lower", "reason", "upper", "warnPct"]);
  assert.deepEqual(both(r), ["none", "none"]);
  assert.match(r.reason, /^Body: no health problems\. Upper claw: .+\. Lower claw: .+\.$/);
  assert.deepEqual(both(st({})), ["none", "none"]);
});

test("logo: each project state — none, running, paused, stopped", () => {
  assert.equal(one({}).state, "none");
  assert.equal(one({ stop_flag: true }).state, "none"); // a stop flag with nothing pending
  let b = one(RUN);
  assert.equal(b.state, "running");
  assert.match(b.reason, /alpha running S002/);
  for (const kind of ["window", "slot"]) assert.equal(one({ ...RUN, wait: { kind } }).state, "running", kind);
  assert.equal(one({ ...RUN, stop_after: true }).state, "stopping"); // running, set to stop after its program (pink, 2026-12-07)
  b = one({ steps_done: 1, stop_flag: true });
  assert.equal(b.state, "paused");
  assert.match(b.reason, /alpha paused by the user \(stop flag\)/);
  assert.match(one({ ...RUN, stop_flag: true }).reason, /set to stop \(stop flag: stops after S002\)/); // still finishing its step
  assert.equal(one({ ...RUN, stop_flag: true }).state, "stopping");
  assert.equal(one({ ...RUN, stop_flag: true, hold: true }).state, "paused"); // held: not running
  assert.match(one({ steps_done: 1, hold: true }).reason, /alpha paused by the user \(owner hold\)/);
  assert.equal(one({ ...RUN, wait: { kind: "hold" } }).state, "paused");
  b = one({ steps_done: 1, stop_after: true });
  assert.equal(b.state, "paused");
  assert.match(b.reason, /stopped after its program/);
  b = one({ steps_done: 1 });
  assert.equal(b.state, "stopped");
  assert.match(b.reason, /alpha stopped \(runner not running with 2 steps pending/);
});

test("logo: red wait kinds while the runner is alive; a dead runner's wait file is ignored", () => {
  const cases = { usage: /waiting out a usage limit/, env: /environment fault/, budget: /budget reached/,
    guard: /plan-usage guard/, blocked: /waiting on blocked steps/, gate: /stage gate/ };
  for (const [kind, re] of Object.entries(cases)) {
    const b = one({ ...RUN, wait: { kind, reason: "x" } });
    assert.equal(b.state, "stopped", kind);
    assert.match(b.reason, re, kind);
  }
  assert.equal(one({ runner_active: true, wait: { kind: "usage" } }).state, "stopped"); // nothing pending, usage wait
  assert.match(one({ steps_done: 1, wait: { kind: "usage" } }).reason, /runner not running/);
});

test("logo: paused never hides an error — stop flag with an env wait is red until the runner exits", () => {
  assert.equal(one({ ...RUN, stop_flag: true, wait: { kind: "env" } }).state, "stopped");
  assert.equal(one({ steps_done: 1, stop_flag: true, wait: { kind: "env" } }).state, "paused");
});

test("logo: selected stopped + other running → red upper claw, purple lower claw", () => {
  const r = st({ selected: "a", platforms: [plat({ id: "a", name: "alpha", steps_done: 1 }),
    plat({ id: "b", name: "beta", ...RUN, step: "S013" })] });
  assert.deepEqual(both(r), ["stopped", "running"]);
  assert.match(r.reason, /^Body: no health problems\. Upper claw: alpha stopped .*\. Lower claw: beta running S013\.$/);
});

test("logo: selected running + other paused → purple upper claw, grey lower claw; the lower claw never shows the selected project", () => {
  const r = st({ selected: "a", platforms: [plat({ id: "a", name: "alpha", ...RUN }),
    plat({ id: "b", name: "beta", steps_done: 1, stop_flag: true })] });
  assert.deepEqual(both(r), ["running", "paused"]);
  assert.doesNotMatch(r.lower.reason, /alpha/);
  assert.doesNotMatch(r.upper.reason, /beta/);
});

test("logo: no other project → lower claw equals the upper claw; a lower-claw switch changes only the lower claw", () => {
  let r = st({ selected: "p", platforms: [plat(RUN)] });
  assert.deepEqual(both(r), ["running", "running"]);
  assert.equal(r.lower.reason, "same as the upper claw (no other monitored project)");
  r = st({ selected: "p", platforms: [plat(RUN)], toggles: { lower: { running: false } } });
  assert.deepEqual(both(r), ["running", "none"]);
  assert.match(r.lower.reason, /nothing shown \(running is switched off for the lower claw\)/);
});

test("logo: every switch off per part → that part shows the worst remaining state, else none", () => {
  const ps = [plat({ id: "a", name: "alpha", ...RUN }), plat({ id: "b", name: "beta", steps_done: 1 }),
    plat({ id: "c", name: "gamma", steps_done: 1, hold: true }), plat({ id: "d", name: "delta", ...RUN })];
  const plan = { five_hour: { used_percentage: 95 } };
  const off = { running: false, paused: false, warn: false, stopped: false };
  // hub-like view: both parts see everything
  assert.deepEqual(both(st({ platforms: ps, plan })), ["stopped", "stopped"]);
  let r = st({ platforms: ps, plan, toggles: { upper: { stopped: false } } });
  assert.deepEqual(both(r), ["warn", "stopped"]);
  r = st({ platforms: ps, plan, toggles: { upper: { stopped: false, warn: false } } });
  assert.deepEqual(both(r), ["paused", "stopped"]);
  r = st({ platforms: ps, plan, toggles: { upper: { stopped: false, warn: false, paused: false } } });
  assert.deepEqual(both(r), ["running", "stopped"]);
  r = st({ platforms: ps, plan, toggles: { upper: off, lower: off } });
  assert.deepEqual(both(r), ["none", "none"]);
  assert.match(r.upper.reason, /^nothing shown \(stopped, warn, paused and running are switched off for the upper claw\)$/);
});

test("logo: precedence stopped > warn > paused > running > none", () => {
  const run = plat({ id: "a", name: "alpha", ...RUN });
  const pause = plat({ id: "b", name: "beta", steps_done: 1, stop_flag: true });
  const crash = plat({ id: "c", name: "gamma", steps_done: 1 });
  const amber = { five_hour: { used_percentage: 95 } };
  assert.equal(st({ platforms: [run] }).upper.state, "running");
  assert.equal(st({ platforms: [run, pause] }).upper.state, "paused");
  assert.equal(st({ platforms: [run, pause], plan: amber }).upper.state, "warn");
  const r = st({ platforms: [run, pause, crash], plan: amber });
  assert.equal(r.upper.state, "stopped");
  assert.match(r.upper.reason, /^gamma stopped/);
});

test("logo: account-wide conditions count on both parts", () => {
  const ps = [plat({ id: "a", name: "alpha", ...RUN }), plat({ id: "b", name: "beta", ...RUN })];
  let r = st({ selected: "a", platforms: ps, plan: { seven_day: { used_percentage: 100 } } });
  assert.deepEqual(both(r), ["stopped", "stopped"]);
  assert.match(r.upper.reason, /usage limit reached \(weekly at 100%\)/);
  r = st({ selected: "a", platforms: ps, plan: { five_hour: { used_percentage: 92 } } });
  assert.deepEqual(both(r), ["warn", "warn"]);
  assert.match(r.lower.reason, /5-hour session at 92%/);
  assert.equal(st({ plan: { seven_day: { used_percentage: 89.9 } } }).upper.state, "none");
  assert.equal(st({ plan: { five_hour: { used_percentage: 95, resets_at: NOW - 10 } } }).upper.state, "none");
  r = st({ selected: "a", conn: "lost", platforms: ps });
  assert.deepEqual(both(r), ["stopped", "stopped"]);
  assert.match(r.reason, /connection to the server lost/);
  assert.equal(st({ conn: "reconnecting" }).upper.state, "none");
});

test("logo: unmonitored rows are ignored; an unmonitored selected project keeps only the account-wide conditions", () => {
  const ps = [plat({ id: "a", name: "alpha", steps_done: 1 }), { id: "b", name: "beta", monitored: false }];
  let r = st({ selected: "a", platforms: ps });
  assert.deepEqual(both(r), ["stopped", "stopped"]);
  assert.equal(r.lower.reason, "same as the upper claw (no other monitored project)");
  r = st({ selected: "b", platforms: [plat({ id: "a", name: "alpha", ...RUN }), { id: "b", name: "beta", monitored: false }] });
  assert.deepEqual(both(r), ["none", "running"]);
  assert.equal(r.upper.reason, "beta is not monitored");
  r = st({ selected: "b", platforms: [{ id: "b", name: "beta", monitored: false }], plan: { five_hour: { used_percentage: 93 } } });
  assert.deepEqual(both(r), ["warn", "warn"]);
});

test("logo: no selected project (hub, sessions) → both parts show every monitored project", () => {
  const r = st({ platforms: [plat({ id: "a", name: "alpha", ...RUN }), plat({ id: "b", name: "beta", steps_done: 1, stop_flag: true })] });
  assert.deepEqual(both(r), ["paused", "paused"]);
  assert.equal(r.upper.reason, r.lower.reason);
  assert.doesNotMatch(r.reason, /same as the upper claw/);
});

test("logo: a part's reason names at most three projects, then 'and n more'", () => {
  const ps = ["a", "b", "c", "d", "e"].map((n) => plat({ id: n, name: n, stop_flag: true, steps_done: 1 }));
  const r = st({ platforms: ps });
  assert.match(r.upper.reason, /^a paused .*; b paused .*; c paused .*; and 2 more$/);
});

test("logo: state words for every state", () => {
  assert.deepEqual(Object.keys(B.LOGO_WORDS).sort(), ["none", "paused", "running", "stopped", "stopping", "warn"]);
  assert.deepEqual(B.LOGO_ORDER, ["stopped", "warn", "stopping", "paused", "running"]);
});

// Kit 4.5: the plan-usage warning level is one machine value (policy warn_usage_pct, default
// 90, 50–99) that the page passes in the view as warnPct; amber at or above it, red at 100 % stays.
test("logo: amber at the set usage warning level and not below it; red at 100 % stays", () => {
  const plan = (p) => ({ five_hour: { used_percentage: p } });
  assert.equal(B.WARN_PCT_DEFAULT, 90);
  assert.equal(st({ plan: plan(90) }).upper.state, "warn");
  assert.equal(st({ plan: plan(89.9) }).upper.state, "none");
  assert.equal(st({ plan: plan(75), warnPct: 75 }).upper.state, "warn");
  assert.equal(st({ plan: plan(74.9), warnPct: 75 }).upper.state, "none");
  assert.equal(st({ plan: plan(95), warnPct: 97 }).upper.state, "none");
  assert.equal(st({ plan: plan(100), warnPct: 60 }).upper.state, "stopped");
  let r = st({ plan: { seven_day: { used_percentage: 92 } } });
  assert.match(r.upper.reason, /weekly at 92% \(warning at 90%\)/);
  r = st({ plan: { seven_day: { used_percentage: 80 } }, warnPct: 80 });
  assert.match(r.upper.reason, /weekly at 80% \(warning at 80%\)/);
  assert.equal(r.warnPct, 80);
  // a value that is not a whole number in 50–99 → the default
  for (const bad of [null, undefined, "x", 49, 100, 120, NaN]) {
    assert.equal(B.warnPct(bad), 90, String(bad));
    assert.equal(st({ plan: plan(89), warnPct: bad }).upper.state, "none", String(bad));
  }
  assert.equal(B.warnPct("70"), 70);
  assert.equal(B.warnPct(50), 50);
  assert.equal(B.warnPct(99), 99);
});

test("logo: tip lines name the set warning level", () => {
  assert.ok(B.tipLines(90).some((l) => l === "Amber: plan usage at 90% or more."));
  assert.ok(B.tipLines(75).some((l) => l === "Amber: plan usage at 75% or more."));
  assert.ok(B.tipLines(null).some((l) => l === "Amber: plan usage at 90% or more."));
  assert.deepEqual(B.TIP_LINES, B.tipLines(90));
});

// ---- Kit 4.5: stopping — running but set to stop ----
test("logo stopping: stop flag, stop after program, pending kit upgrade; held, red waits and a dead runner win", () => {
  let b = one({ ...RUN, stop_flag: true });
  assert.equal(b.state, "stopping");
  assert.match(b.reason, /alpha running but set to stop \(stop flag: stops after S002\)/);
  b = one({ ...RUN, stop_after: true });
  assert.equal(b.state, "stopping");
  assert.match(b.reason, /stops after its program/);
  b = one({ ...RUN, stop_pending: { kind: "upgrade", at: "step" } });
  assert.equal(b.state, "stopping");
  assert.match(b.reason, /set to stop \(kit upgrade after S002\)/);
  b = one({ ...RUN, stop_pending: { kind: "upgrade", at: "program" } });
  assert.match(b.reason, /set to stop \(kit upgrade after its program\)/);
  assert.equal(one({ ...RUN, stop_flag: true, hold: true }).state, "paused"); // held + stop flag
  assert.equal(one({ ...RUN, stop_pending: { kind: "upgrade", at: "step" }, hold: true }).state, "paused");
  assert.equal(one({ ...RUN, stop_flag: true, wait: { kind: "usage" } }).state, "stopped"); // a red wait + stop flag
  assert.equal(one({ steps_done: 1, stop_flag: true }).state, "paused"); // not alive + stop flag
  assert.equal(one({ steps_done: 1, stop_pending: { kind: "upgrade", at: "step" } }).state, "stopped"); // dead runner
  assert.equal(one({ ...RUN, stop_pending: "junk" }).state, "running");
  assert.equal(one({ ...RUN, stop_pending: { kind: "other" } }).state, "running");
});

test("logo stopping: precedence warn > stopping > paused, and its own switch", () => {
  const run = plat({ id: "a", name: "alpha", ...RUN, stop_flag: true }), pause = plat({ id: "b", name: "beta", steps_done: 1, hold: true });
  assert.equal(st({ platforms: [pause, run] }).upper.state, "stopping");
  const plan = { five_hour: { used_percentage: 95 } };
  assert.equal(st({ platforms: [run], plan }).upper.state, "warn");
  const r = st({ platforms: [run, pause], toggles: { upper: { stopping: false }, lower: { stopping: false } } });
  assert.equal(r.upper.state, "paused");
});

// ---- the body shows system health (LOGO-HEALTH.md § 3, 4.11 S003) ----
const MH = (busy, disk_low) => ({ machine_health: { busy, disk_low } });
const P9 = { runner_stopped: { cause: "killed", text: "the computer restarted", since: NOW - 60 } };
const ENVW = { runner_active: true, steps_done: 1, step: "S004", wait: { kind: "env" } };

test("body: none without health facts, also for rows of an older server", () => {
  let r = st({ platforms: [plat()], selected: "p" });
  assert.deepEqual(r.body, { state: "none", reason: "no health problems" });
  r = st({ platforms: [plat({ runner_stopped: null, machine_health: null })], selected: "p" });
  assert.equal(r.body.state, "none");
  r = st({ platforms: [plat(MH(false, false))], selected: "p" });
  assert.equal(r.body.state, "none");
  assert.deepEqual(st({}).body, { state: "none", reason: "no health problems" });
});

test("body: each source alone", () => {
  let r = st({ platforms: [plat(MH(true, false))], selected: "p" });
  assert.deepEqual(r.body, { state: "warn", reason: "this computer is very busy" });
  assert.equal(r.upper.state, "none"); // amber never touches the claws
  r = st({ platforms: [plat(MH(false, true))], selected: "p" });
  assert.deepEqual(r.body, { state: "warn", reason: "disk space is low" });
  r = st({ platforms: [plat(P9)], selected: "p" });
  assert.deepEqual(r.body, { state: "stopped", reason: "alpha stopped unexpectedly (the computer restarted)" });
  r = st({ platforms: [plat({ runner_stopped: { cause: "x", text: "", since: 1 } })], selected: "p" });
  assert.equal(r.body.reason, "alpha stopped unexpectedly");
  r = st({ platforms: [plat(ENVW)], selected: "p" });
  assert.deepEqual(r.body, { state: "stopped", reason: "alpha is waiting for a problem on this computer to clear" });
  assert.match(r.reason, /^Body: alpha is waiting for a problem on this computer to clear\. Upper claw: /);
});

test("body: several at once — red wins, reasons listed", () => {
  let r = st({ platforms: [plat(MH(true, true))], selected: "p" });
  assert.deepEqual(r.body, { state: "warn", reason: "this computer is very busy; disk space is low" });
  r = st({ platforms: [plat({ ...MH(true, true), ...P9 })], selected: "p" });
  assert.equal(r.body.state, "stopped");
  assert.equal(r.body.reason, "alpha stopped unexpectedly (the computer restarted)");
});

test("body: switches off give the switched-off reason; red off also drops the forced red", () => {
  let r = st({ platforms: [plat(MH(true, false))], selected: "p", toggles: { health: { warn: false } } });
  assert.deepEqual(r.body, { state: "none", reason: "nothing shown (warn is switched off for the body)" });
  r = st({ platforms: [plat({ ...MH(true, false), ...P9 })], selected: "p", toggles: { health: { stopped: false } } });
  assert.equal(r.body.state, "warn");
  assert.equal(r.upper.state, "none");
  r = st({ platforms: [plat({ ...MH(true, false), ...P9 })], selected: "p", toggles: { health: { stopped: false, warn: false } } });
  assert.deepEqual(r.body, { state: "none", reason: "nothing shown (stopped and warn are switched off for the body)" });
});

test("body: P9 forces the upper claw red, even with no steps pending and the upper red switch off", () => {
  let r = st({ platforms: [plat(P9)], selected: "p" });
  assert.deepEqual(r.upper, { state: "stopped", reason: "alpha stopped unexpectedly (the computer restarted)" });
  r = st({ platforms: [plat(P9)], selected: "p", toggles: { upper: { stopped: false } } });
  assert.equal(r.upper.state, "stopped");
  // an already red upper claw keeps its own reason
  r = st({ platforms: [plat({ ...P9, steps_done: 1 })], selected: "p" });
  assert.equal(r.upper.state, "stopped");
  assert.match(r.upper.reason, /runner not running with 2 steps pending/);
  r = st({ platforms: [plat(ENVW)], selected: "p" });
  assert.match(r.upper.reason, /environment fault back-off/);
});

test("body: P9 ignored while the runner is alive; another project's P9 does not count when one is selected", () => {
  let r = st({ platforms: [plat({ ...P9, runner_active: true })], selected: "p" });
  assert.equal(r.body.state, "none");
  r = st({ selected: "a", platforms: [plat({ id: "a" }), plat({ id: "b", name: "beta", ...P9 })] });
  assert.equal(r.body.state, "none");
  assert.equal(r.upper.state, "none");
  // an unmonitored project never counts
  r = st({ platforms: [plat({ ...P9, monitored: false })] });
  assert.equal(r.body.state, "none");
});

test("body: no selected project — every monitored project counts, the lower claw keeps its own rules", () => {
  const r = st({ platforms: [plat({ id: "a" }), plat({ id: "b", name: "beta", ...P9 }), plat({ id: "c", name: "gamma", ...RUN })] });
  assert.equal(r.body.state, "stopped");
  assert.equal(r.body.reason, "beta stopped unexpectedly (the computer restarted)");
  assert.equal(r.upper.state, "stopped");
  assert.equal(r.lower.state, "running");
  // machine facts come from the first monitored row that carries them
  const m = st({ platforms: [plat({ id: "a", monitored: false, ...MH(true, true) }), plat({ id: "b" }), plat({ id: "c", ...MH(false, true) })] });
  assert.deepEqual(m.body, { state: "warn", reason: "disk space is low" });
});

test("body: project dots never show health", () => {
  assert.equal(B.projectState(plat({ ...P9, ...MH(true, true) })), null);
});

// ---- paint (LOGO-HEALTH.md § 4, § 6): a stand-in DOM, just enough for paintParts, paintLogo and brandLogo ----
function standIn() {
  const ids = {};
  function mk(tag, cls) {
    const e = { tagName: tag, className: cls || "", attrs: {}, children: [], parentNode: null, hidden: false, textContent: "",
      setAttribute(k, v) { this.attrs[k] = String(v); }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
      addEventListener() {}, focus() {}, contains() { return false; },
      appendChild(c) { c.parentNode = this; this.children.push(c); return c; },
      removeChild(c) { this.children.splice(this.children.indexOf(c), 1); c.parentNode = null; return c; },
      insertBefore(c, ref) { c.parentNode = this; const i = ref ? this.children.indexOf(ref) : -1;
        if (i < 0) this.children.push(c); else this.children.splice(i, 0, c); return c; },
      get firstChild() { return this.children[0] || null; },
      get nextSibling() { const p = this.parentNode; return p ? p.children[p.children.indexOf(this) + 1] || null : null; },
      querySelectorAll(sel) {
        const want = sel.split(",").map((s) => s.trim().replace(/^\./, "")), out = [];
        const walk = (n) => n.children.forEach((c) => { if (want.some((w) => c.className.split(/\s+/).includes(w))) out.push(c); walk(c); });
        walk(this);
        return out;
      } };
    return e;
  }
  const page = mk("div"), logo = mk("span", "logo"), word = mk("span");
  page.appendChild(logo);
  const bodyGlow = logo.appendChild(mk("span", "logo-glow logo-glow-body"));
  const body = bodyGlow.appendChild(mk("span", "logo-layer logo-body"));
  const upper = logo.appendChild(mk("span", "logo-glow logo-glow-upper")).appendChild(mk("span", "logo-layer logo-claw-upper"));
  const lower = logo.appendChild(mk("span", "logo-glow logo-glow-lower")).appendChild(mk("span", "logo-layer logo-claw-lower"));
  const about = page.appendChild(mk("button"));
  ids.logo = logo; ids["logo-word"] = word; ids["about-open"] = about;
  const doc = { readyState: "complete", addEventListener() {}, getElementById: (id) => ids[id] || null, createElement: (t) => mk(t) };
  const text = (n) => n.textContent + n.children.map(text).join("|");
  return { win: { document: doc }, logo, bodyGlow, body, upper, lower, about, text };
}

test("paintParts: the body's wrapper and layer take the fifth argument, none when it is missing", () => {
  const s = standIn();
  B.paintParts(s.logo, "running", "paused", null, "warn");
  assert.equal(s.bodyGlow.getAttribute("data-state"), "warn");
  assert.equal(s.body.getAttribute("data-state"), "warn");
  assert.equal(s.logo.getAttribute("data-state"), "running"); // #logo keeps the upper claw's state
  assert.equal(s.upper.getAttribute("data-state"), "running");
  assert.equal(s.lower.getAttribute("data-state"), "paused");
  B.paintParts(s.logo, "running", "paused", null);
  assert.equal(s.bodyGlow.getAttribute("data-state"), "none");
  assert.equal(s.body.getAttribute("data-state"), "none");
});

test("paintLogo: paints the body, repaints when only the body changes, body line in tooltip, aria-label and tip", () => {
  const s = standIn();
  B.boot(s.win);
  const res = (bs, br) => ({ body: { state: bs, reason: br }, upper: { state: "running", reason: "x is running" },
    lower: { state: "none", reason: "idle" }, reason: "Body: " + br + ". Upper claw: x is running. Lower claw: idle.", warnPct: 90 });
  B.paintLogo(res("warn", "this computer is very busy"));
  assert.equal(s.body.getAttribute("data-state"), "warn");
  assert.equal(s.bodyGlow.getAttribute("data-state"), "warn");
  assert.match(s.logo.title, /^Body: this computer is very busy\./);
  assert.match(s.about.getAttribute("aria-label"), /Logo: Body: this computer is very busy\./);
  const tip = s.text(s.about.nextSibling.nextSibling);
  assert.match(tip, /Logo: body amber, upper claw purple, lower claw no glow/);
  assert.match(tip, /Body: this computer is very busy\./);
  assert.match(tip, /The body shows the health of this computer and of Loopster/);
  // only the body's state changes (same reason text): still a repaint
  const r2 = res("warn", "this computer is very busy"); r2.body.state = "stopped";
  B.paintLogo(r2);
  assert.equal(s.body.getAttribute("data-state"), "stopped");
  // an older result without body: body none
  const r3 = res("none", "x"); delete r3.body;
  B.paintLogo(r3);
  assert.equal(s.body.getAttribute("data-state"), "none");
});

test("brandLogo: the body stays none", () => {
  const s = standIn();
  B.boot(s.win);
  B.paintParts(s.logo, "stopped", "stopped", null, "stopped");
  B.brandLogo();
  assert.equal(s.body.getAttribute("data-state"), "none");
  assert.equal(s.bodyGlow.getAttribute("data-state"), "none");
});

test("app.css: the body takes the state colour, glows on the upper claw's clock, never glows healthy", async () => {
  const { readFileSync } = await import("node:fs");
  const css = readFileSync(new URL("../app.css", import.meta.url), "utf8");
  assert.match(css, /\.logo-glow-body:not\(\[data-state="none"\]\)\s*>\s*\.logo-body\s*\{[^}]*background:\s*var\(--claw\)/);
  assert.match(css, /\.logo-glow-body\[data-state="none"\][^{]*\{[^}]*animation:\s*none !important;[^}]*filter:\s*none !important/);
  assert.doesNotMatch(css, /\.logo-glow-body[^{]*\{[^}]*--phase:/); // no rule sets --phase on the body
  // the "none" glow switch (and its reduced-motion steady glow, whose selector outranks the body's no-glow rule)
  // never reaches the healthy body
  assert.doesNotMatch(css, /\[data-logo-glow-none="on"\] \.logo-glow\[data-state="none"\]/);
  assert.equal((css.match(/\[data-logo-glow-none="on"\] \.logo-glow:not\(\.logo-glow-body\)\[data-state="none"\]/g) || []).length, 2);
  for (const f of ["index.html", "sessions.html", "overview.html"]) {
    const html = readFileSync(new URL("../" + f, import.meta.url), "utf8");
    assert.match(html, /<span class="logo-glow logo-glow-body" data-state="none"><span class="logo-layer logo-body"[^>]*><\/span><\/span>/, f);
  }
});

// ---- the pages' logo path (LOGO-HEALTH.md § 2, S006): /api/platforms rows carry the health facts to the body ----
const ROWS = () => [
  { id: "p", name: "alpha", monitored: true, runner_active: false, steps_total: 4, steps_done: 1, wait: null,
    runner_stopped: { cause: "killed", text: "the computer restarted", since: NOW - 60 }, machine_health: { busy: true, disk_low: false } },
  { id: "q", name: "beta", monitored: true, runner_active: true, steps_total: 4, steps_done: 1, wait: null,
    runner_stopped: null, machine_health: { busy: true, disk_low: false } },
  { id: "r", name: "gamma", monitored: false },
];

test("logoRows: the selected project's snapshot goes over its row, the health facts stay", () => {
  const rows = ROWS();
  // a live snapshot says the runner is not alive: the row's unexpected stop still reaches the body
  let out = B.logoRows(rows, "p", { runner_active: false, stop_flag: false, controls: {}, steps_total: 4, steps_done: 2 });
  assert.deepEqual(out[0].runner_stopped, rows[0].runner_stopped);
  assert.deepEqual(out[0].machine_health, rows[0].machine_health);
  assert.equal(out[0].steps_done, 2);
  assert.equal(out[1], rows[1]); // other rows untouched
  assert.equal(out[2], rows[2]);
  let r = B.logoState({ platforms: out, selected: "p", now: NOW });
  assert.equal(r.body.state, "stopped");
  assert.match(r.body.reason, /alpha stopped unexpectedly \(the computer restarted\)/);
  assert.equal(r.upper.state, "stopped");
  // the snapshot says the runner is alive again: the old stop no longer counts, the busy computer does
  out = B.logoRows(rows, "p", { runner_active: true, controls: {} });
  r = B.logoState({ platforms: out, selected: "p", now: NOW });
  assert.equal(r.body.state, "warn");
  assert.match(r.body.reason, /this computer is very busy/);
  // a live environment-fault wait from the snapshot's controls turns the body red
  out = B.logoRows(rows.map((p) => Object.assign({}, p, { runner_stopped: null, machine_health: null })), "p",
    { runner_active: true, controls: { wait: { kind: "env" } } });
  r = B.logoState({ platforms: out, selected: "p", now: NOW });
  assert.equal(r.body.state, "stopped");
  assert.match(r.body.reason, /waiting for a problem on this computer/);
  // no snapshot, or an older server's rows without the fields: body none
  assert.equal(B.logoRows(rows, "p", null)[0], rows[0]);
  const old = rows.map((p) => { const o = Object.assign({}, p); delete o.runner_stopped; delete o.machine_health; return o; });
  r = B.logoState({ platforms: B.logoRows(old, "p", { runner_active: false, controls: {} }), selected: "p", now: NOW });
  assert.equal(r.body.state, "none");
  assert.deepEqual(B.logoRows(null, "p", null), []);
});

test("app.js logoView builds its rows with logoRows", async () => {
  const { readFileSync } = await import("node:fs");
  const app = readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const fn = app.slice(app.indexOf("function logoView()"), app.indexOf("function setWarnPct("));
  assert.match(fn, /B\.logoRows\(S\.platforms/);
});

function watchStandIn(answers) {
  const s = standIn(), timers = [], calls = [];
  s.win.document.visibilityState = "visible";
  s.win.setInterval = (fn, ms) => { timers.push([fn, ms]); };
  s.win.addEventListener = () => {};
  const get = (path) => { calls.push(path); const a = answers[path]; return a instanceof Error ? Promise.reject(a) : Promise.resolve(a); };
  return { s, timers, calls, get };
}
const settle = () => new Promise((r) => setTimeout(r, 0));

test("watchLogo: the body follows /api/platforms health facts on every re-read", async () => {
  const answers = { "/api/platforms": ROWS(), "/api/config": { plan: null, warn_usage_pct: 90 } };
  const w = watchStandIn(answers);
  B.boot(w.s.win);
  B.watchLogo(w.get, 20000);
  await settle(); await settle();
  assert.deepEqual(w.calls.sort(), ["/api/config", "/api/platforms"]);
  assert.equal(w.timers[0][1], 20000);
  // no selected project: every monitored project's unexpected stop counts
  assert.equal(w.s.body.getAttribute("data-state"), "stopped");
  assert.equal(w.s.upper.getAttribute("data-state"), "stopped");
  assert.match(w.s.logo.title, /^Body: .*alpha stopped unexpectedly/);
  // next re-read: the stop cleared, the computer is still busy → amber
  answers["/api/platforms"] = ROWS().map((p) => Object.assign({}, p, { runner_stopped: null }));
  w.timers[0][0]();
  await settle(); await settle();
  assert.equal(w.s.body.getAttribute("data-state"), "warn");
  // then low disk only
  answers["/api/platforms"] = ROWS().map((p) => Object.assign({}, p, { runner_stopped: null, machine_health: p.machine_health ? { busy: false, disk_low: true } : undefined }));
  w.timers[0][0]();
  await settle(); await settle();
  assert.equal(w.s.body.getAttribute("data-state"), "warn");
  assert.match(w.s.logo.title, /disk space is low/);
  // an older server: no fields → body none
  answers["/api/platforms"] = ROWS().map((p) => { const o = Object.assign({}, p); delete o.runner_stopped; delete o.machine_health; return o; });
  w.timers[0][0]();
  await settle(); await settle();
  assert.equal(w.s.body.getAttribute("data-state"), "none");
});
