// Pure-function tests for the provider badges (FEATURES § 23, 4.10 S023): the JS twin of attempts.provider_slot,
// the badge text with "+n", the tooltip lines, the aria-label, the Timeline legend rows, and the Finished steps
// filter keys prov / provany with their deep-link round trip.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const C = require("../charts.js");
const F = require("../filters.js");

const NAMES = {
  claude: { short: "Claude", name: "Claude (Anthropic)", slot: 0 },
  openai: { short: "OpenAI", name: "OpenAI", slot: 6 },
  deepseek: { short: "DeepSeek", name: "DeepSeek", slot: 5 },
};
const FALLBACK = { id: "S002", provider: "openai", providers: [
  { n: 1, provider: "claude", agent: "claude", model: "opus", effort: "high", account: "default", outcome: "limit" },
  { n: 2, provider: "openai", agent: "codex", model: "gpt-6.2-sol", effort: null, account: "work", outcome: "done" },
] };
const PLAIN = { id: "S001", provider: "claude", providers: [{ n: 1, provider: "claude", agent: "claude", model: "opus", effort: "high", account: "default", outcome: "done" }] };

test("provider slot: fixed for the seven ids, FNV-1a mod 8 for the others (the Python table)", () => {
  assert.deepEqual(["claude", "openrouter", "qwen", "google", "deepseek", "openai", "local"].map(C.provSlot), [0, 1, 2, 4, 5, 6, 7]);
  assert.equal(C.fnv1a(""), 0x811c9dc5);
  assert.equal(C.fnv1a("a"), 0xe40c292c); // the published FNV-1a 32-bit vector
  // attempts.provider_slot of the same ids (kit/web/tests/test_provider_badges.py; UTF-8 bytes for the last)
  assert.deepEqual({ mistral: C.provSlot("mistral"), custom: C.provSlot("custom"), x: C.provSlot("x"), zhipu: C.provSlot("zhipu"), "ünï": C.provSlot("ünï") },
    { mistral: 7, custom: 6, x: 7, zhipu: 1, "ünï": 6 });
});

test("badge text, +n, aria-label and info from the snapshot names", () => {
  assert.equal(C.provText(PLAIN, NAMES), "Claude");
  assert.equal(C.provText(FALLBACK, NAMES), "OpenAI +1");
  assert.equal(C.provText({ id: "S003", provider: null, providers: [] }, NAMES), "");
  assert.equal(C.provText({ provider: "mistral", providers: [] }, NAMES), "mistral");
  assert.equal(C.provAria(FALLBACK, NAMES), "Provider: OpenAI, and 1 other provider");
  assert.equal(C.provAria(PLAIN, NAMES), "Provider: Claude (Anthropic)");
  assert.deepEqual(C.provInfo("mistral", NAMES), { id: "mistral", short: "mistral", name: "mistral", slot: 7 });
  const three = { provider: "openai", providers: [{ provider: "claude" }, { provider: "claude" }, { provider: "deepseek" }, { provider: "openai" }] };
  assert.equal(C.provText(three, NAMES), "OpenAI +2");
  assert.equal(C.provShow({ show_provider_badges: true }), true);
  assert.equal(C.provShow({ show_provider_badges: false, multi_provider: true }), false);
  assert.equal(C.provShow(null), false);
});

test("tooltip lines: head by state, one line per attempt, null effort left out", () => {
  assert.deepEqual(C.provTip(FALLBACK, NAMES, "done"), [
    "Finished by OpenAI",
    "#1 claude · opus · high · default — usage limit",
    "#2 codex · gpt-6.2-sol · work — done",
  ]);
  assert.equal(C.provTip(PLAIN, NAMES, "running")[0], "Running on Claude (Anthropic)");
  assert.equal(C.provTip(PLAIN, NAMES, "failed")[0], "Last attempt on Claude (Anthropic)");
  assert.deepEqual(C.provTip({ provider: null }, NAMES, "done"), []);
  assert.equal(C.provOutcome("no_progress"), "no progress");
});

test("timeline: attempt provider and legend rows in the § 23.2 order with step counts", () => {
  assert.equal(C.provOfAttempt(FALLBACK, 1), "claude");
  assert.equal(C.provOfAttempt(FALLBACK, 2), "openai");
  assert.equal(C.provOfAttempt(FALLBACK, 9), "openai");
  // a usage-limit fallback keeps the attempt number: both records say attempt 1, the bar's rung names the agent
  assert.equal(C.provOfAttempt(FALLBACK, 1, "codex:gpt-6.2-sol"), "openai");
  assert.equal(C.provOfAttempt(FALLBACK, 1, "opus-high"), "claude");
  assert.equal(C.provOfAttempt(FALLBACK, 2, "gemini:pro"), "openai");   // no record of that agent: attempt N's
  assert.deepEqual(C.provLegend(["deepseek", "claude", "claude", "", "mistral"], NAMES).map((r) => [r.id, r.short, r.slot, r.n]),
    [["claude", "Claude", 0, 2], ["deepseek", "DeepSeek", 5, 1], ["mistral", "mistral", 7, 1]]);
});

test("finished filter: prov keeps the finishing provider, provany widens to any attempt; deep link round trip", () => {
  const rows = [PLAIN, FALLBACK, { id: "S004", provider: "deepseek", providers: [{ provider: "deepseek" }] }];
  const pick = (f) => rows.filter((o) => F.finMatch(o, Object.assign(F.empty("finished"), f), 0)).map((o) => o.id);
  assert.deepEqual(pick({ prov: "deepseek" }), ["S004"]);
  assert.deepEqual(pick({ prov: "claude" }), ["S001"]);
  assert.deepEqual(pick({ prov: "claude", provany: "1" }), ["S001", "S002"]);
  assert.deepEqual(pick({ prov: "openai,deepseek" }), ["S002", "S004"]);
  assert.deepEqual(pick({}), ["S001", "S002", "S004"]);
  assert.equal(F.active("finished", { prov: "openai", provany: "1" }), 2);
  const h = F.withHash("#dlg=finished", "finished", { prov: "openai,deepseek", provany: "1" });
  assert.equal(h, "#dlg=finished&prov=openai%2Cdeepseek&provany=1");
  assert.deepEqual(F.items("finished", F.fromHash(h, "finished")), { prov: "openai,deepseek", provany: "1" });
  assert.deepEqual(F.fromHash("#dlg=finished&prov=openai,deepseek&provany=1", "finished").prov, "openai,deepseek");
  assert.deepEqual(F.provOptions(rows, NAMES), [["claude", "Claude", "prov-opt prov-s0"], ["openai", "OpenAI", "prov-opt prov-s6"], ["deepseek", "DeepSeek", "prov-opt prov-s5"]]);
});

test("4.11: a step finished through OpenRouter shows its maker; the slot stays OpenRouter's", () => {
  const names = { openrouter: { short: "OpenRouter", name: "OpenRouter", slot: 1 } };
  const st = { provider: "openrouter", maker: "Anthropic", providers: [
    { n: 1, provider: "openrouter", maker: "Anthropic", agent: "or", model: "anthropic/claude-sonnet-4.5", effort: null, account: "default", outcome: "done" }] };
  assert.equal(C.provText(st, names), "OpenRouter · Anthropic");
  assert.equal(C.provAria(st, names), "Provider: OpenRouter · Anthropic");
  assert.equal(C.provTip(st, names, "done")[0], "Finished by OpenRouter · Anthropic");
  assert.deepEqual(C.provInfo("openrouter", names, "Anthropic"), { id: "openrouter", short: "OpenRouter · Anthropic", name: "OpenRouter · Anthropic", slot: 1 });
  assert.equal(C.provText({ provider: "openrouter", providers: [] }, names), "OpenRouter");
});
