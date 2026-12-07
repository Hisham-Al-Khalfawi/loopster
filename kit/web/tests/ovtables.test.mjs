// Overview page, part 2 (4.8 S010, FEATURES § 19.1 items 4 and filters): the Models, Providers, Accounts and People
// tables (columns, "n/a", tooltips, sorting, sticky headers) and the filter bar kept in the URL.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const O = require("../overview.js");
const F = require("../filters.js");
const read = (f) => readFileSync(new URL("../" + f, import.meta.url), "utf8");
const sums = (o) => Object.assign({ attempts: 4, counted: 3, finished: 2, steps: 2, retried_steps: 1, secs: 5400,
  tokens: 2500000, tokens_missing: 0, cost_usd: 1.25, cost_priced: 4, cost_attempts: 4,
  rw: { attempts: 4, rw_attempts: 4, rw_timed: 4, rw_pending: 0, read_pct_time: 0.25, read_pct_tokens: 0.4 } }, o);
const cell = (cells, key) => cells.find((c) => c.key === key);

test("filters: the URL gives the six keys with their defaults; bad or repeated values are dropped", () => {
  assert.deepEqual(F.ovFilters(""), { range: "7d", from: "", to: "", server: "all", provider: "all", project: "all" });
  const f = F.ovFilters("?range=30d&server=local&provider=openai&project=p1&x=1");
  assert.equal(f.range, "30d"); assert.equal(f.server, "local"); assert.equal(f.provider, "openai"); assert.equal(f.project, "p1");
  assert.equal(F.ovFilters("?range=1y").range, "7d");
  assert.equal(F.ovFilters("?from=2026-12-01&to=yesterday").to, "");
  assert.equal(F.ovFilters("?from=2026-12-01&to=2026-12-07").range, "custom");
  assert.equal(F.ovFilters("?server=a&server=b").server, "a");
  assert.equal(F.ovFilters("?server=" + encodeURIComponent("bad value!")).server, "all");
});

test("filters: setting one keeps the others and the hash; a range clears from/to and a date clears the range", () => {
  assert.equal(F.ovSet("?server=local&range=30d", "provider", "openai"), "?server=local&range=30d&provider=openai");
  assert.equal(F.ovSet("?server=local", "server", "all"), "");
  assert.equal(F.ovSet("?from=2026-12-01&to=2026-12-07&server=a", "range", "24h"), "?server=a&range=24h");
  assert.equal(F.ovSet("?range=30d", "from", "2026-12-01"), "?from=2026-12-01");
  assert.equal(F.ovSet("?range=30d&p=1", "range", "7d"), "?p=1", "7d is the default and leaves the URL");
  assert.equal(F.ovActive(F.ovFilters("?range=30d&provider=openai")), 2);
  assert.equal(F.ovActive(F.ovFilters("")), 0);
});

test("filters: options come from the data and always keep the chosen value", () => {
  const d = { servers: [{ name: "local", local: true }, { name: "build-1", label: "Build 1" }],
    providers: [{ provider: "anthropic", name: "Anthropic" }],
    projects: [{ id: "p1", name: "web-shop", server: "local", providers: ["openai"] }, { id: "p2", name: "api", server: "build-1" }] };
  const o = F.ovOptions(d, F.ovFilters("?project=gone"));
  assert.deepEqual(o.server.map((x) => x.value), ["all", "local", "build-1"]);
  assert.equal(o.server[1].label, "This machine");
  assert.deepEqual(o.provider.map((x) => x.value), ["all", "anthropic", "openai"]);
  assert.deepEqual(o.project.map((x) => x.value), ["all", "p2", "p1", "gone"]);
  assert.equal(o.project[2].label, "web-shop");
  assert.equal(o.project[1].label, "api (build-1)");
  assert.deepEqual(F.ovOptions(null, F.ovFilters("")).server.map((x) => x.value), ["all"]);
  assert.equal(F.ovRangeText(F.ovFilters("")), "the last 7 days");
  assert.equal(F.ovRangeText(F.ovFilters("?range=all")), "all the history");
  assert.equal(F.ovRangeText(F.ovFilters("?from=2026-12-01&to=2026-12-07")), "2026-12-01 to 2026-12-07");
});

test("tables: the four kinds, every column with a tooltip; People adds Programs and Controls", () => {
  assert.deepEqual(Object.keys(O.TABLES), ["models", "providers", "accounts", "people"]);
  const shared = ["attempts", "steps", "success", "retry", "secs", "tokens", "cost", "rw"];
  Object.keys(O.TABLES).forEach((k) => {
    const cols = O.columns(k).map((c) => c.key);
    shared.forEach((s) => assert.ok(cols.includes(s), k + " has " + s));
    O.columns(k).forEach((c) => assert.ok(c.tip && c.tip.length > 15, k + "." + c.key + " has a tooltip"));
  });
  assert.ok(O.columns("people").some((c) => c.key === "programs"));
  assert.ok(O.columns("people").some((c) => c.key === "controls"));
  assert.ok(!O.columns("models").some((c) => c.key === "programs"));
  assert.match(O.columns("models").find((c) => c.key === "success").tip, /limit.*owner_kill|usage-limit/);
});

test("tables: cells give rates from the sums, n/a where data is missing, and the stars of § 17.4 / § 20.2", () => {
  const c = O.rowCells("models", Object.assign(sums(), { provider: "openai", model: "gpt-6.2-sol", effort: "high", model_ids: ["gpt-6.2-sol-2026-11"] }));
  assert.equal(cell(c, "name").text, "openai · gpt-6.2-sol · high");
  assert.match(cell(c, "name").title, /gpt-6\.2-sol-2026-11/);
  assert.equal(cell(c, "success").text, "67%");
  assert.equal(cell(c, "retry").text, "50%");
  assert.equal(cell(c, "secs").text, "1 h 30 min");
  assert.equal(cell(c, "tokens").text, "2.5M");
  assert.equal(cell(c, "cost").text, "$1.25");
  assert.equal(cell(c, "rw").text, "25 · 40");
  const e = O.rowCells("providers", sums({ provider: "qwen", name: "Qwen", counted: 0, finished: 0, steps: 0, retried_steps: 0,
    tokens_missing: 1, cost_usd: null, cost_priced: 0, rw: { attempts: 4, rw_attempts: 0, rw_timed: 0, read_pct_time: null, read_pct_tokens: null } }));
  assert.equal(cell(e, "success").text, "n/a");
  assert.equal(cell(e, "retry").text, "n/a");
  assert.equal(cell(e, "tokens").text, "2.5M *");
  assert.equal(cell(e, "cost").text, "n/a");
  assert.equal(cell(e, "rw").text, "n/a");
  const p = O.rowCells("providers", sums({ cost_usd: 0.5, cost_priced: 2 }));
  assert.equal(cell(p, "cost").text, "$0.50 *");
  assert.equal(cell(p, "cost").title, "2 of 4 attempts priced");
  const ppl = O.rowCells("people", sums({ actor: "web:t1:ops", name: "ops (web token)", programs: { count: 2, slugs: ["a", "b"] }, controls: { pause: 3, stop: 1 } }));
  assert.equal(cell(ppl, "name").text, "ops (web token)");
  assert.equal(cell(ppl, "programs").text, "2");
  assert.equal(cell(ppl, "programs").title, "a, b");
  assert.equal(cell(ppl, "controls").text, "4");
  assert.match(cell(ppl, "controls").title, /pause 3/);
  const acc = O.rowCells("accounts", sums({ label: "cx-team", server: "build-1", provider: "openai" }));
  assert.equal(cell(acc, "name").text, "cx-team@build-1");
  const bare = O.rowCells("accounts", { label: "x" });
  assert.equal(cell(bare, "tokens").text, "n/a");
  assert.equal(cell(bare, "secs").text, "n/a");
});

test("tables: sort by any column, tokens descending by default, missing values last both ways", () => {
  const rows = [sums({ provider: "a", tokens: 10, secs: 5 }), sums({ provider: "b", tokens: 30, secs: null }), sums({ provider: "c", tokens: 20, secs: 9 })];
  assert.deepEqual(O.DEFAULT_SORT, { key: "tokens", dir: -1 });
  const by = (key, dir) => O.sortRows("providers", rows, { key, dir }).map((r) => r.provider).join("");
  assert.equal(by("tokens", -1), "bca");
  assert.equal(by("tokens", 1), "acb");
  assert.equal(by("secs", 1), "acb");
  assert.equal(by("secs", -1), "cab");
  assert.equal(by("name", 1), "abc");
  assert.equal(O.nextSort({ key: "tokens", dir: -1 }, "tokens").dir, 1);
  assert.deepEqual(O.nextSort({ key: "tokens", dir: 1 }, "name"), { key: "name", dir: 1 });
  assert.deepEqual(O.nextSort({ key: "name", dir: 1 }, "secs"), { key: "secs", dir: -1 });
});

test("the empty state says what to do", () => {
  assert.equal(O.emptyText(F.ovFilters("")), "No steps ran in the last 7 days. Pick a longer range.");
  assert.equal(O.emptyText(F.ovFilters("?range=all")), "No steps ran in all the history.");
});

test("page: filter bar and table sections, sticky headers through the shared .tablewrap rule, scroll kept", () => {
  const html = read("overview.html"), js = read("overview.js"), css = read("app.css");
  assert.match(html, /id="ov-filters"/);
  ["range", "from", "to", "server", "provider", "project"].forEach((k) => assert.match(html, new RegExp('id="ovf-' + k + '"')));
  assert.match(html, /id="ov-tables"/);
  assert.ok(html.indexOf("/filters.js") < html.indexOf("/overview.js"), "filters.js loads first");
  assert.match(js, /keepTableScroll/);
  assert.match(js, /"tablewrap"/);
  assert.match(js, /aria-sort/);
  assert.match(js, /history\.replaceState/);
  assert.doesNotMatch(css, /\.ov-table[^{]*\{[^}]*position:\s*sticky/, "no second sticky rule");
  assert.match(css, /\.ov-filters\s*\{/);
});
