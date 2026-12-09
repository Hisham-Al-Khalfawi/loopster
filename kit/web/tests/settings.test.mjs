// OWNER-UX § 6k.4 (4.5 S009v): the Settings dialog's pure parts in kit/web/view.js — the tabs and their order,
// routing from the address (#settings, #settings=<tab>, unknown slug, #view, moved #controls=<panel> names,
// #token=…&settings=…, &q=), the hash left after closing, the search filter (label, key, tip words; counts per
// tab), the where-stored line per item kind and the Display tab's reset (keeps the logo).
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const V = require("../view.js");
const SLUGS = ["display", "time", "logo", "notifications", "warnings", "project", "tiers", "machine", "access"];

test("eight tabs in the spec's order, each with a label; browser tabs marked", () => {
  assert.deepEqual(V.SETTINGS_TABS.map((t) => t.slug), SLUGS);
  assert.deepEqual(V.SETTINGS_TABS.map((t) => t.label),
    ["Display", "Time", "Logo", "Notifications", "Warnings", "This project", "Tiers and vendors", "Machine", "Access"]);
  assert.deepEqual(V.SETTINGS_TABS.filter((t) => t.browser).map((t) => t.slug), ["display", "time", "logo"]);
  assert.equal(V.settingsTab("logo"), "logo");
  assert.equal(V.settingsTab("nope"), "display");
  assert.equal(V.settingsTab(undefined), "display");
});

test("#settings opens on the last tab (tab null); #settings=<tab> opens that tab; unknown slug → Display", () => {
  assert.deepEqual(V.settingsHash("#settings"), { open: true, tab: null, q: "", moved: null });
  assert.deepEqual(V.settingsHash("#settings=time"), { open: true, tab: "time", q: "", moved: null });
  for (const s of SLUGS) assert.equal(V.settingsHash("#settings=" + s).tab, s);
  assert.equal(V.settingsHash("#settings=bogus").tab, "display");
  assert.equal(V.settingsHash("#settings=%E0%A4%A").tab, "display"); // bad escape
  assert.deepEqual(V.settingsHash(""), { open: false, tab: null, q: "", moved: null });
  assert.deepEqual(V.settingsHash("#controls"), { open: false, tab: null, q: "", moved: null });
  assert.equal(V.settingsHash("#dlg=logs&q=abc").open, false, "a filter's q alone opens nothing");
});

test("&q=<words> fills the search box; #view opens Display; #token=…&settings=… works in any order", () => {
  assert.deepEqual(V.settingsHash("#settings=logo&q=fade%20in"), { open: true, tab: "logo", q: "fade in", moved: null });
  assert.deepEqual(V.settingsHash("#q=clock&settings"), { open: true, tab: null, q: "clock", moved: null });
  assert.deepEqual(V.settingsHash("#view"), { open: true, tab: "display", q: "", moved: null });
  assert.equal(V.settingsHash("#token=abc&settings=project").tab, "project");
  assert.equal(V.settingsHash("#settings=project&token=abc").tab, "project");
});

test("a moved #controls=<panel> opens its Settings tab once that tab is built, else stays with the drawer", () => {
  const all = SLUGS;
  const map = { policy: "machine", token: "access", tokens: "access", alerts: "notifications", notify: "notifications",
    presets: "project", history: "project", all: "project", "form-Notifications": "notifications", "form-Time": "project",
    "form-Models": "project" };
  for (const [p, tab] of Object.entries(map)) {
    assert.equal(V.movedPanelTab(p), tab, p);
    assert.deepEqual(V.settingsHash("#controls=" + p, all), { open: true, tab, q: "", moved: p }, p);
  }
  for (const p of ["runner", "schedule", "tasks", "requests", "overrides"]) {
    assert.equal(V.movedPanelTab(p), null, p);
    assert.equal(V.settingsHash("#controls=" + p, all).open, false, p);
  }
  // a tab not built yet keeps its panels in the drawer
  assert.equal(V.settingsHash("#controls=policy", ["display", "time", "logo"]).open, false);
  // every tab is built: Warnings, This project, Machine, Access and Notifications too
  assert.deepEqual(V.BUILT_TABS, ["display", "time", "logo", "notifications", "warnings", "project", "tiers", "machine", "access"]);
  for (const [p, tab] of [["policy", "machine"], ["token", "access"], ["tokens", "access"], ["presets", "project"],
    ["history", "project"], ["all", "project"], ["form-Time", "project"], ["form-Worker", "project"],
    ["form-Warnings", "warnings"], ["warn-level", "warnings"], ["alerts", "notifications"], ["notify", "notifications"],
    ["form-Notifications", "notifications"]]) {
    assert.deepEqual(V.settingsHash("#controls=" + p), { open: true, tab, q: "", moved: p }, p);
    assert.deepEqual(V.settingsHash("#token=abc&controls=" + p), { open: true, tab, q: "", moved: p }, p);
  }
  for (const p of ["runner", "schedule", "tasks", "requests", "overrides"]) assert.equal(V.settingsHash("#controls=" + p).open, false, p);
});

test("closing removes settings, view and the search item; everything else stays", () => {
  assert.equal(V.stripSettingsHash("#settings"), "");
  assert.equal(V.stripSettingsHash("#settings=time&q=zone"), "");
  assert.equal(V.stripSettingsHash("#view"), "");
  assert.equal(V.stripSettingsHash("#dlg=logs&settings=logo"), "#dlg=logs");
  assert.equal(V.stripSettingsHash("#dlg=logs&q=abc"), "#dlg=logs&q=abc", "a filter's q stays without settings");
  assert.equal(V.stripSettingsHash("#controls=runner"), "#controls=runner");
  assert.equal(V.stripSettingsHash(""), "");
});

test("search: every word must appear in the label, key or tip (any case); counts per tab", () => {
  const items = [
    { tab: "display", label: "Theme", key: "theme", tip: "System follows your computer's light or dark setting." },
    { tab: "display", label: "Clock", key: "clock", tip: "How every time on the page is written" },
    { tab: "time", label: "Clock", key: "clock", tip: "How every time on the page is written" },
    { tab: "time", label: "Time zone", key: "loopster.tz", tip: "Chooses the time zone" },
    { tab: "logo", label: "Fade in (s)", key: "logo.running.fin", tip: "Seconds the glow takes to brighten" }];
  const r = V.searchSettings(items, "CLOCK");
  assert.deepEqual(r.matches.map((x) => x.tab), ["display", "time"]);
  assert.deepEqual(r.counts, { display: 1, time: 1 });
  assert.deepEqual(V.searchSettings(items, "loopster.tz").matches.map((x) => x.label), ["Time zone"]);
  assert.deepEqual(V.searchSettings(items, "glow brighten").matches.map((x) => x.label), ["Fade in (s)"]);
  assert.equal(V.searchSettings(items, "glow nothing").matches.length, 0);
  assert.equal(V.searchSettings(items, "   ").matches.length, 5, "blank = everything");
  assert.deepEqual(V.searchSettings(items, "").counts, { display: 2, time: 2, logo: 1 });
  assert.equal(V.searchSettings(null, "x").matches.length, 0);
  assert.equal(V.noMatchText("zz top"), "No setting matches 'zz top'");
});

test("where-stored line per item kind", () => {
  assert.equal(V.whereStored("browser"), "This browser · at once");
  assert.equal(V.whereStored("project", "next step"), "This project · from the next step");
  assert.equal(V.whereStored("project", "next start"), "This project · at the next runner start");
  assert.equal(V.whereStored("project"), "This project · from the next step");
  assert.equal(V.whereStored("machine"), "This machine · every project, at its next attempt");
  assert.equal(V.whereStored("secret"), "This machine, secret file · set in a terminal");
  assert.equal(V.whereStored("nope"), "This browser · at once");
  // 4.5 S009w: the Access tab's items (the token of this tab; the web server's token list)
  assert.equal(V.whereStored("tab"), "This browser tab · until it is closed");
  assert.equal(V.whereStored("access"), "This machine's web server · at once");
});

test("Reset this tab on Display puts back the display choices and status colours, never the logo", () => {
  let v = V.merge(V.defaults(), { theme: "dark", text: "l", status: { done: "#123456" }, logo: { running: { claw: "#000000" } } });
  const r = V.resetView(v, "display");
  assert.equal(r.theme, "system"); assert.equal(r.text, "m");
  assert.equal(r.status.done, V.STATUS.done.dflt);
  assert.equal(r.logo.running.claw, "#000000");
  const t = V.resetView(V.merge(V.defaults(), { clock: "12", theme: "dark" }), "time");
  assert.equal(t.clock, "24"); assert.equal(t.theme, "dark", "Time resets only the clock");
});

// 4.11 logo body health: Settings › Logo has a "Show on the body" row with Amber
// and Red, its hint, a body in the live preview, and the Settings search finds it by "body" and "health".
test("Settings › Logo: the Show on the body row, its hint, the body preview and its search words", () => {
  const src = readFileSync(new URL("../view.js", import.meta.url), "utf8");
  assert.match(src, /"Show on the body"/);
  assert.match(src, /view-logo-watch-health/);
  assert.equal(V.HEALTH_HINT, "The body shows the health of this computer and of Loopster. Turn a colour off to keep the body teal " +
    "for it. Turning red off also stops the body from turning the upper claw red.", "hint words of spec § 5");
  assert.match(src, /"view-hint muted", HEALTH_HINT\)/);
  assert.match(src, /"loopster\.view logo\.watch\.health"/);
  assert.match(src, /logo-glow logo-glow-body/, "the preview body sits in the glow wrapper");
  const items = [{ tab: "logo", label: "Show on the body", key: "loopster.view logo.watch.health",
    tip: V.HEALTH_SEARCH }, { tab: "logo", label: "Show on the upper claw", key: "loopster.view logo.watch.upper", tip: "Which states" }];
  assert.equal(typeof V.HEALTH_SEARCH, "string");
  for (const q of ["body", "health", "show on the body"]) {
    assert.deepEqual(V.searchSettings(items, q).matches.map((x) => x.label), ["Show on the body"], q);
  }
});
