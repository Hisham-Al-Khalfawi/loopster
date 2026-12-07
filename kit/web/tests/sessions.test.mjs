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
  assert.equal(S.stateText({ status: "busy", role: "loop-worker", step: "S030" }), "busy (loop step S030)");
  assert.equal(S.stateText({}), "–");
  assert.equal(S.stateText(null), "–");
});

test("view-only unless the engine allows a message", () => {
  assert.equal(S.viewOnly({ kind: "interactive", actions: [] }), true);
  assert.equal(S.viewOnly({ kind: "interactive" }), true);
  assert.equal(S.accessText({ kind: "interactive", actions: [] }), "view-only");
  assert.equal(S.accessText({ role: "loop-worker", actions: [] }), "view-only (the loop runs it)");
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
