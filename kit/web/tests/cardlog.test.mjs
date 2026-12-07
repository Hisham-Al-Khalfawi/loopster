// Pure-function tests for kit/web/cardlog.js (OWNER-UX § 6e, 4.4 S006): which clicks and keys open a card's
// dialog, the focus trap's next index, the dialog title, the "as of" line, and the Runner and Current step
// dialog rows (everything the card summarises, plus what did not fit).
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const D = require("../cardlog.js");

const NOW = Date.parse("2026-12-06T12:00:00Z") / 1000;
const bad = /NaN|undefined|null|\[object/;
const fmt = {
  at: (t) => "@" + (t - NOW),
  span: (s) => Math.round(s / 60) + "m",
  clock: (s) => Math.round(s) + "s",
  tok: (n) => (n / 1e6).toFixed(1) + "M",
  rung: (r) => String(r || "–"),
  now: NOW,
};

// a tiny stand-in DOM node: tag, parent, attributes, class
function node(tag, parent, attrs, cls) {
  return { tagName: tag, parentNode: parent || null, className: cls || "",
    getAttribute: (k) => (attrs && k in attrs ? attrs[k] : null) };
}

test("a click on the card or its text opens the dialog", () => {
  const card = node("DIV", null, { role: "button", tabindex: "0" }, "card");
  const line = node("DIV", card, null, "card-line");
  assert.equal(D.opens({ type: "click", target: card, button: 0 }, card), true);
  assert.equal(D.opens({ type: "click", target: line, button: 0 }, card), true);
  assert.equal(D.opens({ type: "click", target: line, button: 2 }, card), false, "right button");
  assert.equal(D.opens({ type: "click", target: line, button: 0 }, card, "selected text"), false, "a text selection");
});

test("controls inside the card keep their own action", () => {
  const card = node("DIV", null, { role: "button", tabindex: "0" }, "card");
  const box = node("DIV", card, null, "card-line");
  for (const [what, t] of [
    ["link", node("A", box)], ["button", node("BUTTON", box)], ["ⓘ tip", node("SPAN", box, null, "tip")],
    ["info", node("SPAN", box, null, "info-tip")], ["role=button", node("SPAN", box, { role: "button" })],
    ["chart brush", node("g", node("svg", box, null, "lc-brush"))], ["select", node("SELECT", box)],
    ["data-no-card", node("SPAN", box, { "data-no-card": "" })], ["input", node("INPUT", box)],
    ["summary", node("SUMMARY", box)]]) {
    assert.equal(D.inner(t, card), true, what);
    assert.equal(D.opens({ type: "click", target: t, button: 0 }, card), false, what);
  }
  assert.equal(D.inner(box, card), false);
});

test("Enter and Space on the focused card open it; other keys and inner targets do not", () => {
  const card = node("DIV", null, { role: "button", tabindex: "0" }, "card");
  const b = node("BUTTON", card);
  assert.equal(D.opens({ type: "keydown", key: "Enter", target: card }, card), true);
  assert.equal(D.opens({ type: "keydown", key: " ", target: card }, card), true);
  assert.equal(D.opens({ type: "keydown", key: "Spacebar", target: card }, card), true);
  assert.equal(D.opens({ type: "keydown", key: "a", target: card }, card), false);
  assert.equal(D.opens({ type: "keydown", key: "Enter", target: b }, card), false);
  assert.equal(D.opens({ type: "keydown", key: "Enter", target: card, ctrlKey: true }, card), false);
  assert.equal(D.opens(null, card), false);
});

test("the focus trap wraps at both ends", () => {
  assert.equal(D.trapNext(3, 2, false), 0);
  assert.equal(D.trapNext(3, 0, true), 2);
  assert.equal(D.trapNext(3, 1, false), 2);
  assert.equal(D.trapNext(3, 1, true), 0);
  assert.equal(D.trapNext(3, -1, false), 0, "focus outside the list goes to the first");
  assert.equal(D.trapNext(3, -1, true), 2);
  assert.equal(D.trapNext(0, 0, false), -1, "nothing to focus");
});

test("title names the card, the project and the scope; as of uses the formatter", () => {
  assert.equal(D.title("Runner", { project: "acme-shop", scope: "4.4-layout" }), "Runner · acme-shop · 4.4-layout");
  assert.equal(D.title("Runner", {}), "Runner");
  assert.equal(D.title("Runner", { project: "acme-shop", scope: "" }), "Runner · acme-shop");
  assert.equal(D.asOf(NOW - 60, fmt.at), "as of @-60");
  assert.equal(D.asOf(null, fmt.at), "");
});

const SNAP = {
  runner_active: true, stop_flag: false, autostart: "enabled", deferred_count: 2, deferred_ids: ["S004", "S009"],
  interrupted: null, waiting_until: NOW + 600,
  controls: { wait: { kind: "usage_wait", until: NOW + 600, since: NOW - 300, reason: "five-hour limit" },
    hold: null, stop_after_program: "4.4-layout" },
  current: null, next_steps: [{ id: "S007", title: "Card dialog part 2", rung: "opus-medium", est_secs: 420 }],
};
const WAITS = [{ from: NOW - 7200, to: NOW - 6600, kind: "env_fault", text: "db down" },
  { from: NOW - 3600, to: NOW - 3000, kind: "usage_wait", text: "limit" },
  { from: NOW - 300, to: NOW, kind: "usage_wait", open: true, text: "limit" }];

test("Runner rows: state, since, wait with reason and end, recent waits, stop flag, autostart, next action", () => {
  const rows = D.runnerRows(SNAP, WAITS, fmt);
  const get = (k) => (rows.find((r) => r[0] === k) || [])[1];
  assert.match(get("State"), /waiting/);
  assert.equal(get("Since"), "@-300");
  assert.match(get("Current wait"), /usage wait/);
  assert.match(get("Current wait"), /five-hour limit/);
  assert.match(get("Current wait"), /until @600/);
  assert.match(get("Stop flag"), /none/);
  assert.match(get("Stop flag"), /stops after phase 4\.4-layout/);
  assert.equal(get("Autostart"), "enabled");
  assert.match(get("Deferred"), /2: S004, S009/);
  assert.match(get("Next action"), /resumes at @600/);
  assert.match(get("Next action"), /S007/);
  const recent = rows.filter((r) => r[0] === "Recent wait");
  assert.equal(recent.length, 3);
  assert.match(recent[0][1], /usage wait/, "newest first");
  assert.match(recent[0][1], /still waiting/);
  assert.match(recent[2][1], /env fault · @-7200 – @-6600 \(10m\) · db down/);
  rows.forEach((r) => assert.doesNotMatch(r.join(" "), bad, r[0]));
});

test("Runner rows for a stopped runner with a stop flag, and with no data at all", () => {
  const rows = D.runnerRows({ runner_active: false, stop_flag: true, autostart: "off" },
    [{ from: NOW - 100, to: NOW, kind: "stopped", open: true }], fmt);
  const get = (k) => (rows.find((r) => r[0] === k) || [])[1];
  assert.match(get("State"), /stopped/);
  assert.equal(get("Since"), "@-100");
  assert.match(get("Stop flag"), /stop requested/);
  assert.match(get("Next action"), /nothing runs/);
  const none = D.runnerRows({}, null, fmt);
  assert.ok(none.length >= 5);
  none.forEach((r) => assert.doesNotMatch(r.join(" "), bad, r[0]));
  const running = D.runnerRows({ runner_active: true, current: { id: "S006", started: NOW - 60 }, stop_flag: true }, [], fmt);
  const g2 = (k) => (running.find((r) => r[0] === k) || [])[1];
  assert.match(g2("State"), /running/);
  assert.equal(g2("Since"), "@-60");
  assert.match(g2("Next action"), /stops after S006/);
});

const CUR = { id: "S006", name: "Card details dialog, part 1", rung: "opus-high", attempt: 2, rungs_tried: ["opus-medium", "opus-high"],
  started: NOW - 600, prior_secs: 300, est_secs: 780, tokens_so_far: 1.2e6, est_tokens: 3.2e6, pct_expected_tokens: 0.375, worker: "w2" };

test("Current step rows: id, title, rung, attempt, started, elapsed against expected, tokens so far", () => {
  const rows = D.currentRows(CUR, fmt);
  const get = (k) => (rows.find((r) => r[0] === k) || [])[1];
  assert.equal(get("Step"), "S006");
  assert.equal(get("Title"), "Card details dialog, part 1");
  assert.equal(get("Model · effort"), "opus-high");
  assert.match(get("Attempt"), /2 · tried opus-medium, opus-high/);
  assert.equal(get("Started"), "@-600");
  assert.match(get("Elapsed"), /900s of 13m expected \(115 %\) · over expected/);
  assert.match(get("Tokens so far"), /1\.2M of 3\.2M expected \(38 %\)/);
  assert.equal(get("Worker"), "w2");
  assert.deepEqual(D.currentRows(null, fmt), []);
  D.currentRows({ id: "S001" }, fmt).forEach((r) => assert.doesNotMatch(r.join(" "), bad, r[0]));
});

test("a step's last log lines: its own events only, newest last, at most n", () => {
  const ev = [{ t: NOW - 50, type: "iteration_start", text: "start S006 on opus-high", step: "S006" },
    { t: NOW - 40, type: "step_done", text: "step done: S0061" },
    { t: NOW - 30, type: "escalation", text: "S006 escalated to opus-xhigh" },
    { t: NOW - 20, type: "usage_wait", text: "waiting for the limit" },
    { t: NOW - 10, type: "no_progress", text: "S006: no progress" }];
  const out = D.stepLog(ev, "S006", 2);
  assert.deepEqual(out.map((e) => e.t), [NOW - 30, NOW - 10]);
  assert.equal(D.stepLog(ev, "S006", 10).length, 3, "S0061 is not S006");
  assert.deepEqual(D.stepLog(null, "S006", 5), []);
  assert.deepEqual(D.stepLog(ev, "", 5), []);
});

test("the dialog CSS: about 720 px wide, up to 85 % of the viewport, full screen at 480 px and narrower", () => {
  const css = readFileSync(new URL("../app.css", import.meta.url), "utf8");
  assert.match(css, /\.card-dlg \{[^}]*width: min\(720px/);
  assert.match(css, /\.card-dlg \{[^}]*max-height: 85vh/);
  assert.match(css, /@media \(max-width: 480px\) \{[^}]*\.card-dlg \{[^}]*100vw/);
  assert.match(css, /\.card \.card-value,[^{]*\{[^}]*text-overflow: ellipsis/);
});

// 4.4 S007: the content of the other card dialogs (OWNER-UX § 6e content list)
const val = (rows, label) => (rows.find((r) => r[0] === label) || [])[1];

test("every status and Details card has a chart group, a tip and an explanation slot where it has a chart", () => {
  for (const k of ["runner", "phase", "current", "build", "avg", "tokens", "usage", "det-build", "det-done",
    "det-rungs", "det-avg", "det-donesteps", "det-current", "det-remaining", "det-remrungs", "det-tokens", "det-quality", "det-trial"]) {
    const c = D.cardInfo(k);
    assert.ok(c.tip && c.tip.length > 20, k + " tip");
    assert.ok(c.group, k + " group");
  }
  assert.equal(D.cardInfo("run-S004").group, D.cardInfo("current").group);
  assert.equal(D.cardInfo("det-tokens").slot, "det-tokens");
  assert.equal(D.cardInfo("nope").group, "");
});

test("Phase rows: program, topic, done and left, pace, projected finish, deferred and blocked steps", () => {
  const snap = { program: "loop-kit-4-4", steps_done: 6, steps_total: 14, progress_steps: 6 / 14, eta_wall: NOW + 3600,
    current: { id: "S007", topic: "T1 — Dashboard layout" }, deferred_ids: ["S003"], deferred_count: 1,
    blocked_ids: ["S009"], build: { programs_total: 3, programs_done: 1 } };
  const r = D.phaseRows(snap, { ratio: 1.25, n: 6 }, fmt);
  assert.equal(val(r, "Phase"), "loop-kit-4-4 (#2 of 3)");
  assert.equal(val(r, "Topic"), "T1 — Dashboard layout");
  assert.equal(val(r, "Steps done"), "6 / 14 (43 %)");
  assert.equal(val(r, "Steps left"), "8");
  assert.match(val(r, "Pace"), /1\.25×/);
  assert.equal(val(r, "Projected finish"), "@3600");
  assert.equal(val(r, "Deferred"), "1: S003");
  assert.equal(val(r, "Blocked or parked"), "S009");
  for (const x of r) assert.doesNotMatch(x[1], bad);
  const e = D.phaseRows({}, null, fmt);
  for (const x of e) assert.doesNotMatch(x[1], bad);
  assert.equal(val(e, "Projected finish"), "no projection yet");
});

test("Build, Tokens and Usage rows", () => {
  const b = D.buildRows({ build: { steps_done: 20, steps_total: 40, programs_total: 2, programs_done: 1, projected_finish: NOW + 60,
    expected_secs_left: 600, projected_secs_left: 1200, pace: 0.5 } }, fmt);
  assert.equal(val(b, "Steps done"), "20 / 40 (50 %)");
  assert.equal(val(b, "Projected finish"), "@60");
  assert.equal(val(b, "Finishes in"), "60s");
  assert.equal(val(b, "Time left"), "10m expected · 20m at pace");
  const t = D.tokensRows({ tokens_text: "1.1× expected", token_ratio: 1.1, current: { tokens_so_far: 1e6 },
    remaining_projected_tokens: 4e6, remaining_expected_tokens: 3e6, done_actual_secs: 7200 }, { done_tokens: 2e6, done_tokens_expected: 2.5e6, done_cost: 3.5 }, [["opus", 1.5e6], ["sonnet", 0.5e6]], fmt);
  assert.equal(val(t, "Spent"), "3.0M (done 2.0M + running step 1.0M)");
  assert.equal(val(t, "Expected (done steps)"), "2.5M");
  assert.equal(val(t, "Left"), "4.0M at pace · 3.0M expected");
  assert.equal(val(t, "Cost-equivalent"), "$3.50");
  assert.equal(val(t, "Tokens · opus"), "1.5M (75 %)");
  assert.equal(val(t, "vs expected"), "1.1× expected");
  assert.equal(val(t, "Burn rate"), "1.0M per working hour");
  const u = D.usageRows({ seven_day: { used_percentage: 80, resets_at: NOW + 100 }, five_hour: {}, updated: NOW - 5 },
    { weekly: 90, five_hour: 95 }, fmt);
  assert.equal(val(u, "This week"), "20 % left (80 % used) · resets @100");
  assert.match(val(u, "5-hour session"), /not available/);
  assert.equal(val(u, "Guard"), "pause at 90 % weekly · 95 % 5-hour");
  assert.equal(val(u, "Updated"), "@-5");
  assert.match(val(D.usageRows(null, null, fmt), "Guard"), /Controls/);
});

// 4.4 S008 (OWNER-UX § 6j): the Step, Finished steps and Logs dialogs — deep links, tab keys, the Logs badge,
// the step a log line names, and the back stack.
test("deep link: #dlg=… is read and written without touching the token, deps or controls items", () => {
  assert.deepEqual(D.dlgHash("#dlg=step&prog=p%2F1&step=S008&tab=commits"), { dlg: "step", prog: "p/1", step: "S008", tab: "commits" });
  assert.deepEqual(D.dlgHash("#controls&dlg=finished"), { dlg: "finished", prog: null, step: null, tab: null });
  assert.equal(D.dlgHash("#deps=x"), null);
  assert.equal(D.dlgHash(""), null);
  assert.equal(D.dlgHash("#dlg=nope"), null);
  assert.equal(D.dlgHash("#dlg=step"), null, "a step link needs the step id");
  assert.equal(D.withDlg("#deps=x&controls", { dlg: "logs" }), "#deps=x&controls&dlg=logs");
  assert.equal(D.withDlg("#dlg=logs&deps=x", { dlg: "step", prog: "a/b", step: "S1", tab: "log" }), "#deps=x&dlg=step&prog=a%2Fb&step=S1&tab=log");
  assert.equal(D.withDlg("#dlg=step&prog=a&step=S1&tab=log", null), "");
  assert.equal(D.withDlg("#dlg=step&step=S1&deps=k", null), "#deps=k");
  const back = D.dlgHash(D.withDlg("", { dlg: "step", prog: "k:1&2", step: "S9a" }));
  assert.equal(back.prog, "k:1&2"); assert.equal(back.step, "S9a"); assert.equal(back.tab, null);
});

test("tab keys: arrows wrap, Home and End jump, other keys do nothing", () => {
  assert.equal(D.tabNext(4, 0, "ArrowRight"), 1);
  assert.equal(D.tabNext(4, 3, "ArrowRight"), 0);
  assert.equal(D.tabNext(4, 0, "ArrowLeft"), 3);
  assert.equal(D.tabNext(4, 2, "Home"), 0);
  assert.equal(D.tabNext(4, 1, "End"), 3);
  assert.equal(D.tabNext(4, 1, "Enter"), -1);
  assert.equal(D.tabNext(0, 0, "ArrowRight"), -1);
});

test("the Logs badge counts problem events newer than the last time the dialog was opened", () => {
  const ev = [{ t: 10, type: "stuck" }, { t: 20, type: "step_done" }, { t: 30, type: "env_fault" }, { t: 40, type: "blocked" },
    { t: 50, type: "iteration_start" }, { t: 60, type: "deferred" }];
  assert.equal(D.newProblems(ev, 0), 4);
  assert.equal(D.newProblems(ev, 30), 2);
  assert.equal(D.newProblems(ev, 60), 0);
  assert.equal(D.newProblems(null, 0), 0);
  assert.ok(D.PROBLEM_KINDS.indexOf("stuck") >= 0 && D.PROBLEM_KINDS.indexOf("step_done") < 0);
});

test("a log line names a step: its step field, else the first step id in its text", () => {
  assert.equal(D.logStep({ step: "S012", text: "x" }), "S012");
  assert.equal(D.logStep({ text: "step done: S008b (3m)" }), "S008b");
  assert.equal(D.logStep({ text: "escalation S005dx → opus-high" }), "S005dx");
  assert.equal(D.logStep({ text: "runner started" }), null);
  assert.equal(D.logStep({ text: "XS008 is not a step id" }), null);
  assert.equal(D.logStep(null), null);
});

test("the back stack: a new dialog opened inside another keeps the old one, the same key replaces it", () => {
  const a = { key: "phase" }, b = { key: "finished" }, c = { key: "step:p/S1" };
  let st = [];
  assert.equal(D.navPush(st, null, a), false);
  assert.equal(D.navPush(st, a, b), true); assert.deepEqual(st, [a]);
  assert.equal(D.navPush(st, b, c), true); assert.deepEqual(st, [a, b]);
  assert.equal(D.navPush(st, c, { key: "step:p/S1" }), false, "reopening the same dialog does not stack");
  st = [];
  for (let i = 0; i < 30; i++) D.navPush(st, { key: "k" + i }, { key: "n" + i });
  assert.equal(st.length, 20, "the stack is capped");
  assert.equal(st[0].key, "k10");
});
