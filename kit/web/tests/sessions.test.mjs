// Pure-function tests for kit/web/sessions.js (4.1 S030, FEATURES §§ 12.1-12.4): plan usage, state, view-only,
// last event, platform ids and joining accounts with their session groups (local page and hub dump).
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const S = require("../sessions.js");

test("plan usage: 5-hour and weekly, or not available", () => {
  assert.equal(S.usageText(null), "Plan usage: not available");
  assert.equal(S.usageText({ updated: 5, age: 1 }), "Plan usage: not available");
  const rows = S.usageRows({ five_hour: { used_percentage: 42.4, resets_at: 1796500000 }, seven_day: { used_percentage: 130 } });
  assert.deepEqual(rows.map((r) => [r.name, r.pct, r.resets]), [["5-hour", 42.4, 1796500000], ["Weekly", 100, null]]);
  assert.match(S.usageText({ five_hour: { used_percentage: 42.4, resets_at: 1796500000 } }), /^Plan usage: 5-hour 42% \(resets \d\d-\d\d \d\d:\d\d\)$/);
  assert.deepEqual(S.usageRows({ five_hour: { used_percentage: "42" } }), []);
});

test("state text: background state, live status, loop worker", () => {
  assert.equal(S.stateText({ kind: "interactive", status: "busy" }), "busy");
  assert.equal(S.stateText({ kind: "background", state: "blocked" }), "blocked");
  assert.equal(S.stateText({ kind: "background", state: "working", status: "busy" }), "working · busy");
  assert.equal(S.stateText({ status: "busy", role: "loop-worker", step: "S030" }), "busy (step S030)");
  assert.equal(S.stateText({}), "–");
  assert.equal(S.stateText(null), "–");
});

test("view-only unless the engine allows a message", () => {
  assert.equal(S.viewOnly({ kind: "interactive", actions: [] }), true);
  assert.equal(S.viewOnly({ kind: "interactive" }), true);
  assert.equal(S.accessText({ kind: "interactive", actions: [] }), "view-only");
  assert.equal(S.accessText({ role: "loop-worker", actions: [] }), "view-only (Loopster runs it)");
  assert.equal(S.viewOnly({ kind: "background", actions: ["message"] }), false);
  assert.equal(S.accessText({ kind: "background", actions: ["message"] }), "can take a message");
});

test("last event and platform ids", () => {
  assert.equal(S.eventText(null), "–");
  assert.equal(S.eventText({ event: "PreToolUse", tool: "Bash", time: 1 }), "PreToolUse Bash");
  assert.equal(S.eventText({ event: "Stop" }), "Stop");
  assert.equal(S.platformId({ platform: "proj-a1b2c3" }), "proj-a1b2c3");
  assert.equal(S.platformId({ platform: "javascript:alert(1)" }), null);
  assert.equal(S.platformId({ platform: "../x/y" }), null);
  assert.equal(S.platformId({ platform: null }), null);
});

test("join: accounts with their session groups", () => {
  const accs = [{ label: "default", default: true, plan_usage: null, hooks: true }, { label: "work", note: "Team" }, "junk"];
  const groups = [{ label: "work", error: "timed out", age: 30, sessions: [{ kind: "interactive" }, 7] },
                  { label: "default", error: null, age: 0, sessions: [] }, { label: "ghost", sessions: [] }];
  const j = S.join(accs, groups);
  assert.deepEqual(j.map((e) => e.label), ["default", "work", "ghost"]);
  assert.equal(j[0].default, true);
  assert.equal(j[0].hooks, true);
  assert.equal(j[1].note, "Team");
  assert.equal(j[1].error, "timed out");
  assert.equal(j[1].age, 30);
  assert.equal(j[1].sessions.length, 1);
  // sessions not shared (null) or not loaded: every entry has sessions null
  assert.deepEqual(S.join(accs, null).map((e) => e.sessions), [null, null]);
  assert.deepEqual(S.join(null, undefined), []);
});

test("join: the provider and agent of each account (FEATURES § 20.3); sessions stay Claude-only", () => {
  const accs = [{ label: "default", default: true }, { label: "codex-team", agent: "codex", provider: "openai",
                 provider_name: "OpenAI", key_env: "", set_up: true },
                { label: "gem-key", agent: "gemini", provider: "google", key_env: "GEMINI_KEY_B", set_up: false }];
  const j = S.join(accs, [{ label: "default", sessions: [] }]);
  assert.deepEqual(j.map((e) => [e.agent, e.provider, e.claude]),
                   [["claude", "claude", true], ["codex", "openai", false], ["gemini", "google", false]]);
  assert.equal(j[0].provider_name, "Claude (Anthropic)");
  assert.equal(j[1].provider_name, "OpenAI");
  assert.equal(j[2].provider_name, "google");          // an older server without provider_name: the id
  assert.equal(j[2].key_env, "GEMINI_KEY_B");
  assert.equal(j[2].set_up, false);
  assert.deepEqual(j.map((e) => e.sessions), [[], null, null]);
});

test("hub wording", () => {
  assert.equal(S.NOT_REPORTED, "not reported (kit before 4.1 on that host)");
  assert.equal(S.VIEW_ONLY, "view-only");
  assert.equal(S.ago(90), "1 min ago");
  assert.equal(S.when(null), "–");
});

test("cloud links: only https://claude.ai/code/<checked id> (4.1 S031)", () => {
  assert.equal(S.cloudLink("session_01AbCdEfGh"), "https://claude.ai/code/session_01AbCdEfGh");
  assert.equal(S.cloudLink("cse_" + "a".repeat(64)), "https://claude.ai/code/cse_" + "a".repeat(64));
  for (const bad of ["", "session_short", "javascript:alert(1)", "session_01AbCd/../x", "https://evil.example/x", null, 5, "cse_" + "a".repeat(65)]) {
    assert.equal(S.cloudLink(bad), null, String(bad));
  }
  assert.equal(S.cloudResult({}), "never sent");
  assert.match(S.cloudResult({ last_sent: 1796500000, last_result: "sent" }), /^last send \d\d-\d\d \d\d:\d\d · sent$/);
  assert.equal(S.cloudResult({ last_result: "error: session archived" }), "no send yet · error: session archived");
});

// 4.12 S010g (HUB-REMOTE.md § 5.4): the /sessions page for another machine
const R = require("../remote.js");
const hosts = { hosts: [
  { name: "box", ok: true, control: "view", level: "view", remote_api: 2, updated: 100, platforms: [] },
  { name: "old", ok: true, level: "full", remote_api: 1, platforms: [] },
  { name: "low", ok: true, level: "off", remote_api: 2, platforms: [] }] };

test("machine address of the sessions page", () => {
  assert.equal(S.machineOf("#h=box"), "box");
  assert.equal(S.machineOf("#h=box&token=x"), "box");
  assert.equal(S.machineOf(""), "local");
  assert.equal(S.machineOf("#h=local"), "local");
  assert.equal(S.machineOf("#h=bad%20name"), "local");
  assert.equal(S.machineHash("#token=x", "box"), "#h=box&token=x");
  assert.equal(S.machineHash("#h=box", "local"), "");
});

test("a remote machine's accounts and sessions read through the hub; this machine's unchanged", () => {
  assert.equal(S.readUrl("/api/accounts", "local"), "/api/accounts");
  assert.equal(S.readUrl("/api/sessions?all=1", null), "/api/sessions?all=1");
  assert.equal(S.readUrl("/api/accounts", "box"), "/api/hub/get?h=box&path=" + encodeURIComponent("/api/accounts"));
  assert.equal(S.readUrl("/api/sessions?all=1", "box"), "/api/hub/get?h=box&path=" + encodeURIComponent("/api/sessions?all=1"));
  assert.equal(S.readUrl("/api/config", "box"), "/api/config"); // the page's own routes stay on this hub
});

test("a remote machine's sections and the lock line below view", () => {
  const rows = R.machineRows(hosts), row = (h) => rows.find((r) => r.h === h);
  const here = { remote: false, lock: null, accounts: true, sessions: true, cloud: true, cloudLock: null, cloudWrite: true };
  assert.deepEqual(S.remoteView(null), here);
  assert.deepEqual(S.remoteView(row("local")), here);
  assert.deepEqual(S.remoteView(row("box")), { remote: true, lock: null, accounts: true, sessions: true, cloud: true,
    cloudLock: "Needs 'Full control' on both sides. On box: `loopster policy set remote_control full`; on this hub: the machine's card.",
    cloudWrite: false });
  const low = S.remoteView(row("low"));
  assert.equal(low.accounts, false); assert.equal(low.sessions, false);
  assert.equal(low.lock, "Needs 'See only' on both sides. On low: `loopster policy set remote_control view`; on this hub: the machine's card.");
  assert.equal(S.remoteView(row("old")).lock, "Needs Loopster 4.12 on old: run `loopster update` there.");
  assert.equal(S.remoteView(row("old")).sessions, false);
  assert.match(S.remoteHeading(row("box")), /^Accounts and sessions on box$/);
  assert.equal(S.remoteHeading(row("local")), "Accounts and sessions");
});

// 4.12 S010h (HUB-REMOTE.md § 5.4): another machine's live events, cloud card and copyable commands
const hostsFull = { hosts: [{ name: "big", ok: true, level: "full", remote_api: 2, platforms: [] }] };

test("the cloud card of another machine: the list at view, changes only at full", () => {
  const big = S.remoteView(R.machineRows(hostsFull).find((r) => r.h === "big"));
  assert.equal(big.cloud, true); assert.equal(big.cloudWrite, true); assert.equal(big.cloudLock, null);
  const low = S.remoteView(R.machineRows(hosts).find((r) => r.h === "low"));
  assert.equal(low.cloud, false); assert.equal(low.cloudWrite, false);
  assert.equal(S.remoteView(R.machineRows(hosts).find((r) => r.h === "old")).cloud, false);
});

test("a cloud change goes to the machine as the cloud verb on one of its projects", () => {
  const projects = [{ id: "alpha" }, { id: "beta" }];
  assert.deepEqual(S.cloudCall({ action: "send", id: "session_01AbCdEfGh", message: "hi" }, "local", projects),
    { path: "/api/cloud", ctx: null });
  assert.deepEqual(S.cloudCall({ action: "new", task: "t", project: "beta" }, "big", projects),
    { path: "/api/cloud", ctx: { h: "big", p: "beta" } });
  assert.deepEqual(S.cloudCall({ action: "remove", id: "session_01AbCdEfGh" }, "big", projects),
    { path: "/api/cloud", ctx: { h: "big", p: "alpha" } });
  assert.equal(S.cloudCall({ action: "remove", id: "x" }, "big", []).error, "No project on big to send this through.");
  const w = R.write("/api/cloud", { action: "remove", id: "session_01AbCdEfGh" }, { h: "big", p: "alpha" });
  assert.deepEqual(w.body, { h: "big", p: "alpha", verb: "cloud", args: { action: "remove", id: "session_01AbCdEfGh" } });
  // the machine checks a create's confirm inside the cloud verb's args (server.py cloud_args)
  assert.equal(R.write("/api/cloud", { action: "new", task: "t", confirm: true }, { h: "big", p: "alpha" }).body.args.confirm, true);
});

test("the commands for an account on another machine, from this hub's own templates", () => {
  assert.deepEqual(S.accountCommands("work", false), [
    { what: "Turn on live events for this account", cmd: "loopster sessions hooks install --account work" },
    { what: "Remove this account from Loopster (its folder stays)", cmd: "loopster accounts remove work" }]);
  assert.deepEqual(S.accountCommands("work", true)[0],
    { what: "Turn off live events for this account", cmd: "loopster sessions hooks remove --account work" });
  assert.deepEqual(S.accountCommands("default", true), [
    { what: "Turn off live events for this account", cmd: "loopster sessions hooks remove --account default" }]);
  assert.equal(S.ADD_ACCOUNT.cmd, "loopster accounts add <name> <folder>");
  assert.match(S.hookText(true), /^Live events: on/);
  assert.match(S.hookText(false), /^Live events: off/);
});

test("no command for a label that fails the account label pattern", () => {
  for (const bad of ["Work", "a b", "x;rm -rf ~", "$(id)", "`id`", "-x", "", "a".repeat(33), "work\n", null, 5]) {
    assert.deepEqual(S.accountCommands(bad, false), [], String(bad));
  }
  assert.equal(S.accountCommands("a".repeat(32), false).length, 2);
});

test("a session's live events read through the hub, only for checked names", () => {
  const sid = "7c9e6679-7425-40de-944b-e07fc1f90ae7";
  assert.equal(S.eventsUrl("work", sid, "local"), "/api/sessions/events?account=work&session=" + sid);
  assert.equal(S.eventsUrl("work", sid, "big"),
    "/api/hub/get?h=big&path=" + encodeURIComponent("/api/sessions/events?account=work&session=" + sid));
  assert.equal(S.eventsUrl("Bad Label", sid, "big"), null);
  assert.equal(S.eventsUrl("work", "../x", "big"), null);
  assert.equal(S.eventLine({ time: 0, event: "PreToolUse", tool: "Bash" }).text, "PreToolUse Bash");
});
