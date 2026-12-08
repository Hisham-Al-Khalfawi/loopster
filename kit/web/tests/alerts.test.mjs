// Pure-function tests for kit/web/alerts.js (4.1 S057): settings, quiet hours, switches, repeat, detection.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const A = require("../alerts.js");

test("types cover the notify.py events and mark the urgent ones", () => {
  const keys = A.TYPES.map((t) => t[0]);
  for (const k of ["step_done", "program_done", "all_done", "verify_failed", "merge_conflict", "limit_fallback",
    "owner_queue", "stuck", "usage_wait", "runner_stopped", "hold", "over_time", "env_fault", "owner_change"]) {
    assert.ok(keys.includes(k), k);
  }
  assert.deepEqual(keys.filter(A.isUrgent).sort(), ["blocked", "env_fault", "owner_action", "runner_stopped", "signin_expiring",
    "stuck", "verify_failed", "waiting_blocked"]);
  assert.equal(A.label("verify_failed"), "Verify failed");
  assert.equal(A.label("odd_thing"), "odd thing");
});

test("parseCfg: junk gives defaults, pop-up and sound off for every type", () => {
  for (const raw of [null, "", "{", "[]", "42", JSON.stringify({ types: 5 })]) {
    const c = A.parseCfg(raw);
    assert.equal(c.mute, false); assert.equal(c.desktop, false); assert.equal(c.volume, 0.5);
    assert.deepEqual(c.quiet, { on: false, from: "22:00", to: "07:00" });
    assert.deepEqual(c.repeat, { on: false, mins: 5 });
    for (const t of A.TYPES) {
      assert.equal(c.types[t[0]].popup, false); assert.equal(c.types[t[0]].sound, false);
      assert.equal(c.types[t[0]].list, t[3]);
    }
  }
});

test("parseCfg migrates the version-1 booleans and clamps values", () => {
  const c = A.parseCfg(JSON.stringify({ types: { stuck: false, hold: true }, mute: true, desktop: true, volume: 3,
    quiet: { on: true, from: "23:30", to: "25:00" }, repeat: { on: true, mins: 0 } }));
  assert.deepEqual(c.types.stuck, { list: false, popup: false, sound: false });
  assert.deepEqual(c.types.hold, { list: true, popup: true, sound: false });
  assert.equal(c.mute, true); assert.equal(c.desktop, true); assert.equal(c.volume, 1);
  assert.deepEqual(c.quiet, { on: true, from: "23:30", to: "07:00" });
  assert.equal(c.repeat.mins, 1);
  assert.equal(A.parseCfg({ repeat: { mins: 500 } }).repeat.mins, 120);
  const r = A.parseCfg(JSON.stringify(c));
  assert.deepEqual(r, c);
});

test("inQuiet: same-day window, across midnight, empty and off", () => {
  const day = { on: true, from: "09:00", to: "17:00" };
  assert.equal(A.inQuiet(day, 8 * 60 + 59), false);
  assert.equal(A.inQuiet(day, 9 * 60), true);
  assert.equal(A.inQuiet(day, 16 * 60 + 59), true);
  assert.equal(A.inQuiet(day, 17 * 60), false);
  const night = { on: true, from: "22:00", to: "07:00" };
  assert.equal(A.inQuiet(night, 21 * 60 + 59), false);
  assert.equal(A.inQuiet(night, 22 * 60), true);
  assert.equal(A.inQuiet(night, 23 * 60 + 59), true);
  assert.equal(A.inQuiet(night, 0), true);
  assert.equal(A.inQuiet(night, 6 * 60 + 59), true);
  assert.equal(A.inQuiet(night, 7 * 60), false);
  assert.equal(A.inQuiet({ on: false, from: "00:00", to: "23:59" }, 600), false);
  assert.equal(A.inQuiet({ on: true, from: "10:00", to: "10:00" }, 600), false);
  assert.equal(A.inQuiet({ on: true, from: "bad", to: "10:00" }, 600), false);
});

test("minuteOfDay follows the page offset, also before the epoch day boundary", () => {
  assert.equal(A.minuteOfDay(0, 0), 0);
  assert.equal(A.minuteOfDay(23 * 3600, 180), 2 * 60); // 23:00 UTC is 02:00 at GMT+3
  assert.equal(A.minuteOfDay(3600, -120), 23 * 60);    // 01:00 UTC is 23:00 at GMT-2
  assert.equal(A.minuteOfDay(86400 * 3 + 61, 0), 1);
});

test("channels: per-type switches; mute and quiet silence pop-up and sound, never the list", () => {
  const c = A.parseCfg(null);
  c.types.step_done = { list: true, popup: true, sound: true };
  c.types.hold = { list: false, popup: false, sound: true };
  assert.deepEqual(A.channels(c, "step_done", false), { list: true, popup: false, sound: true }); // desktop off
  c.desktop = true;
  assert.deepEqual(A.channels(c, "step_done", false), { list: true, popup: true, sound: true });
  assert.deepEqual(A.channels(c, "step_done", true), { list: true, popup: false, sound: false });
  c.mute = true;
  assert.deepEqual(A.channels(c, "step_done", false), { list: true, popup: false, sound: false });
  c.mute = false;
  assert.deepEqual(A.channels(c, "hold", false), { list: false, popup: false, sound: true });
  assert.deepEqual(A.channels(c, "stuck", false), { list: true, popup: false, sound: false });
  assert.deepEqual(A.channels(c, "nope", false), { list: false, popup: false, sound: false });
  assert.equal(A.anySound(c), true);
  assert.equal(A.anySound(A.parseCfg(null)), false);
});

test("repeatDue: urgent, unacknowledged, every N minutes, off by default", () => {
  const c = A.parseCfg(null);
  const a = { type: "stuck", last: 1000, ack: false };
  assert.equal(A.repeatDue(a, 5000, c), false); // off by default
  c.repeat = { on: true, mins: 5 };
  assert.equal(A.repeatDue(a, 1000 + 299, c), false);
  assert.equal(A.repeatDue(a, 1000 + 300, c), true);
  assert.equal(A.repeatDue({ ...a, ack: true }, 9000, c), false);
  assert.equal(A.repeatDue({ ...a, type: "step_done" }, 9000, c), false);
  assert.equal(A.repeatDue({ type: "env_fault" }, 9000, c), false); // never fired
});

test("logAlert: owner action and sign-in expiry lines (OWNER-UX § 6d.3)", () => {
  const ev = (type, text, step) => ({ t: 1, type: type, step: step || null, program: "p", text: text });
  assert.deepEqual(A.logAlert(ev("blocked", "blocked: S007 — owner action: install bubblewrap; set aside at once (Kind: owner); parked", "S007")),
    { type: "owner_action", step: "S007", text: "blocked: S007 — owner action: install bubblewrap; set aside at once (Kind: owner); parked" });
  assert.equal(A.logAlert(ev("blocked", "blocked: S008 — probe: x; waited 5 min", "S008")).type, "blocked");
  assert.deepEqual(A.logAlert(ev("other", "sign-in expiring: Claude Code sign-in expires 2026-12-09 10:00 UTC (in 2 days); run claude setup-token")),
    { type: "signin_expiring", step: null, text: "sign-in expiring: Claude Code sign-in expires 2026-12-09 10:00 UTC (in 2 days); run claude setup-token" });
  assert.equal(A.label("owner_action"), "Owner action needed");
  assert.equal(A.label("signin_expiring"), "Claude Code sign-in expiring");
});

test("logAlert maps runner log lines to alert types", () => {
  const ev = (type, text, step, program) => ({ t: 1, type, text, step: step || null, program: program || "p" });
  assert.deepEqual(A.logAlert(ev("step_done", "step done: S004 [p]", "S004")), { type: "step_done", step: "S004", text: "step S004 finished" });
  assert.equal(A.logAlert(ev("program_archived", "archived program p", null, "p")).type, "program_done");
  assert.equal(A.logAlert(ev("deferred", "deferred: S002", "S002")).type, "stuck");
  assert.equal(A.logAlert(ev("env_fault", "environment probe passed (S002)", "S002")), null);
  assert.equal(A.logAlert(ev("env_fault", "environment fault (S002): db down", "S002")).type, "env_fault");
  assert.equal(A.logAlert(ev("stop", "No unchecked steps and no queued program. Stopping.")).type, "all_done");
  assert.equal(A.logAlert(ev("stop", "stop requested")).type, "runner_stopped");
  assert.deepEqual(A.logAlert(ev("other", "verify failed: S007 — exit 1; reopened")),
    { type: "verify_failed", step: "S007", text: "verify failed: S007 — exit 1; reopened" });
  assert.equal(A.logAlert(ev("other", "merge conflict: S008 — a.txt; re-queued to run alone")).step, "S008");
  assert.equal(A.logAlert(ev("other", "limit fallback: S009 on codex-high while Claude waits")).type, "limit_fallback");
  assert.equal(A.logAlert(ev("iteration_start", "--- iteration 3 [p]: step S010", "S010")), null);
  assert.equal(A.logAlert(null), null);
});

test("snapAlerts: steps finished, phase changed, owner-queue lines between two snapshots", () => {
  const p = { program: "p", steps_done: 3, owner_queue_lines: 1, current: { id: "S004" } };
  assert.deepEqual(A.snapAlerts(null, p), []);
  assert.deepEqual(A.snapAlerts(p, { ...p }), []);
  assert.deepEqual(A.snapAlerts(p, { ...p, steps_done: 4, current: { id: "S005" } }),
    [{ type: "step_done", step: "S004", text: "step S004 finished" }]);
  const par = { program: "p", steps_done: 3, running: [{ id: "S004" }, { id: "S005" }, { id: "S006" }] };
  assert.deepEqual(A.snapAlerts(par, { ...par, steps_done: 5, running: [{ id: "S006" }] }).map((x) => x.step), ["S004", "S005"]);
  assert.deepEqual(A.snapAlerts(p, { ...p, steps_done: 4 }), [{ type: "step_done", step: null, text: "1 step(s) finished" }]);
  assert.deepEqual(A.snapAlerts(p, { ...p, program: "q", steps_done: 0, current: null }),
    [{ type: "program_done", step: "p", text: "phase p finished" }]);
  assert.deepEqual(A.snapAlerts(p, { ...p, owner_queue_lines: 3 }),
    [{ type: "owner_queue", step: "#3", text: "2 new owner-queue lines" }]);
  assert.deepEqual(A.snapAlerts(p, { ...p, owner_queue_lines: 0 }), []);
});

test("claim: one tab per alert key within the window; old keys pruned", () => {
  let r = A.claim(null, "k1", 1000, 600000);
  assert.equal(r.ok, true);
  r = A.claim(r.map, "k1", 2000, 600000);
  assert.equal(r.ok, false);
  r = A.claim({ k1: 1000, old: -200000 }, "k2", 500000, 600000);
  assert.equal(r.ok, true);
  assert.deepEqual(Object.keys(r.map).sort(), ["k1", "k2"]);
});

test("tone: a short tone, a different longer one for urgent events", () => {
  const a = A.tone(false), b = A.tone(true);
  assert.ok(a.length >= 1 && b.length > a.length);
  for (const s of a.concat(b)) assert.ok(s.f > 100 && s.f < 4000 && s.d > 0 && s.d <= 0.5);
  assert.notDeepEqual(a[0], b[0]);
});

test("4.2 problem types: blocked and waiting_blocked urgent and on, unblocked on, skip_ahead off (§ 14.10)", () => {
  const t = Object.fromEntries(A.TYPES.map((x) => [x[0], x]));
  assert.deepEqual(t.blocked.slice(1), ["Step blocked (set aside)", true, true]);
  assert.deepEqual(t.waiting_blocked.slice(1), ["Waiting on blocked steps", true, true]);
  assert.deepEqual(t.unblocked.slice(1), ["Blocked step back", false, true]);
  assert.deepEqual(t.skip_ahead.slice(1), ["Skipped ahead past a blocked step", false, false]);
  const c = A.parseCfg(null);
  assert.equal(c.types.blocked.list, true);
  assert.equal(c.types.skip_ahead.list, false);
});

test("logAlert: blocked, unblocked, skip ahead; waiting on blocked once per stretch", () => {
  const ev = (type, text, step) => ({ t: 1, type, text, step: step || null, program: "p" });
  const memo = {};
  const b = A.logAlert(ev("blocked", "blocked: S003 — env fault: db down; set aside", "S003"), memo);
  assert.equal(b.type, "blocked"); assert.equal(b.step, "S003");
  assert.equal(A.logAlert(ev("skip_ahead", "skip ahead: S005 (blocked: S003)", "S005"), memo).type, "skip_ahead");
  const w = ev("waiting_blocked", "waiting on blocked: S003 (held up: 4); next check in 5 min", "S003");
  assert.equal(A.logAlert(w, memo).type, "waiting_blocked");
  assert.equal(A.logAlert(w, memo), null);
  assert.equal(A.logAlert(ev("blocked_check", "blocked check: S003 — probe failed", "S003"), memo), null);
  assert.equal(A.logAlert(ev("unblocked", "unblocked: S003 — probe passed; runs next", "S003"), memo).type, "unblocked");
  assert.equal(A.logAlert(w, memo).type, "waiting_blocked");
  A.logAlert(ev("iteration_start", "--- iteration 4 [p]: step S006", "S006"), memo);
  assert.equal(A.logAlert(w, memo).type, "waiting_blocked");
  assert.equal(A.logAlert(w).type, "waiting_blocked"); // without a memo every line fires
  assert.equal(A.logAlert(ev("connection", "connection: down (api.anthropic.com https: timeout); Loopster waits, no step is blocked")), null);
});

// OWNER-UX § 6k.4 5 (4.5 S009x): the Notifications tab's status line and the outside channels' setup lines.
test("notifyStatus: browser alerts and outside messages in one line", () => {
  const cfg = A.parseCfg({ desktop: true, types: { step_done: { popup: true }, stuck: { popup: true, sound: true }, env_fault: { popup: true } } });
  assert.equal(A.notifyStatus(cfg, { on: false, channels: {} }), "Browser alerts: on, 3 events with pop-ups, 1 with sound · Outside messages: off");
  assert.equal(A.notifyStatus(A.parseCfg({}), { on: true, channels: { ntfy: "configured", email: "missing" } }),
    "Browser alerts: on, list only · Outside messages: on, 1 channel configured");
  assert.equal(A.notifyStatus(A.parseCfg({}), { on: true, channels: { ntfy: "configured", telegram: "configured" } }),
    "Browser alerts: on, list only · Outside messages: on, 2 channels configured");
  assert.equal(A.notifyStatus(A.parseCfg({}), { on: true, channels: {} }), "Browser alerts: on, list only · Outside messages: on, no channel configured");
  // pop-ups chosen but this browser's desktop pop-ups are off: said so
  const nd = A.parseCfg({ types: { stuck: { popup: true } } });
  assert.equal(A.notifyStatus(nd, null), "Browser alerts: on, 1 event with pop-ups (desktop pop-ups off) · Outside messages: not known yet");
  assert.equal(A.notifyStatus(A.parseCfg({ mute: true }), { error: "x" }), "Browser alerts: muted (the list still fills) · Outside messages: not available");
  assert.equal(A.notifyStatus(null, undefined), "Browser alerts: on, list only · Outside messages: not known yet");
});

test("setupInfo: the terminal command and what it asks for, per channel, as notify.py SETUP_FIELDS", async () => {
  const { readFileSync } = await import("node:fs");
  const py = readFileSync(new URL("../../engine/notify.py", import.meta.url), "utf8");
  const block = py.slice(py.indexOf("SETUP_FIELDS = {"), py.indexOf("\n}\n", py.indexOf("SETUP_FIELDS = {")));
  assert.deepEqual(A.NOTIFY_CHANNELS.map((c) => c[0]), ["ntfy", "telegram", "email", "desktop", "webhook"]);
  for (const [ch] of A.NOTIFY_CHANNELS) {
    const m = new RegExp('"' + ch + '": \\[([^\\]]*)\\]').exec(block);
    assert.ok(m, ch);
    const prompts = [...m[1].matchAll(/\("NOTIFY_\w+", "([^"]+)", (True|False)\)/g)].map((x) => x[1]);
    const info = A.setupInfo(ch);
    assert.equal(info.command, "loopster notify setup " + ch);
    assert.deepEqual(info.asks, prompts, ch);
  }
  assert.match(A.setupInfo("desktop").text, /^Asks nothing/);
  assert.match(A.setupInfo("telegram").text, /^Asks for: bot token \(typed hidden\), chat id\.$/);
  assert.equal(A.setupInfo("pigeon"), null);
});

test("logAlert: loop guard and learned pitfall lines (FEATURES § 18.3, 4.7 S018)", () => {
  const ev = (type, text, step) => ({ t: 1, type: type, step: step || null, program: "p", text: text });
  const t = (k) => A.TYPES.find((x) => x[0] === k);
  assert.deepEqual(t("looping").slice(1), ["Step repeating (repeat guard)", false, true]);
  assert.deepEqual(t("pitfall_learned").slice(1), ["Pitfall learned", false, false]);
  assert.equal(t("pitfall_dropped"), undefined); // a notify event only
  assert.deepEqual(A.logAlert(ev("looping", "loop guard: S010 looping (repeat: pytest, 4 times; 1 redirect)", "S010")),
    { type: "looping", step: "S010", text: "step S010 repeating (repeat guard): repeat: pytest, 4 times; 1 redirect" });
  assert.deepEqual(A.logAlert(ev("looping", "loop guard: S010 ending the attempt (flip)", "S010")),
    { type: "looping", step: "S010", text: "step S010 repeating (repeat guard): flip; the attempt ends" });
  assert.deepEqual(A.logAlert(ev("pitfall_learned", "pitfall learned: k-pit-0a1b2c3d — `pytest` not found → `python3 -m pytest` (3 confirmations: p S001/1, p S002/1, p S003/1)")),
    { type: "pitfall_learned", step: null, text: "pitfall learned: `pytest` not found → `python3 -m pytest`" });
  assert.equal(A.logAlert(ev("pitfall_dropped", "pitfall dropped: k-pit-0a1b2c3d — x (contradicted)")), null);
  assert.equal(A.parseCfg(null).types.looping.list, true);
  assert.equal(A.parseCfg(null).types.pitfall_learned.list, false);
});
