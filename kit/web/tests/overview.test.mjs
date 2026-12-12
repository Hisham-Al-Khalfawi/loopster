// Overview page, part 1 (4.8 S009, FEATURES § 19.1): cards from /api/overview, project states from brand.js,
// the brand-only logo, the header link on every page and the old hub parts moved into the page.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const O = require("../overview.js");
const B = require("../brand.js");
const read = (f) => readFileSync(new URL("../" + f, import.meta.url), "utf8");
const card = (o) => Object.assign({ id: "p1", name: "web-shop", server: "local", steps_done: 2, steps_total: 5,
  current: { id: "S003", text: "x".repeat(120) }, pace: 1.12, finish: null, tokens: 1500000,
  cost: { usd: 1.5, priced: 3, attempts: 3, local: false }, providers: ["anthropic", "openai"],
  facts: { runner_active: true, step: "S003", steps_done: 2, steps_total: 5 } }, o);

test("project card state comes from brand.js projectDot (running purple, paused grey, stopped red, idle none)", () => {
  assert.equal(O.cardView(card(), B).state, "running");
  assert.equal(O.cardView(card({ facts: { runner_active: false, stop_flag: true, steps_done: 2, steps_total: 5 } }), B).state, "paused");
  assert.equal(O.cardView(card({ facts: { runner_active: false, steps_done: 2, steps_total: 5 } }), B).state, "stopped");
  assert.equal(O.cardView(card({ facts: { runner_active: true, stop_flag: true, steps_done: 2, steps_total: 5 } }), B).state, "stopping");
  assert.equal(O.cardView(card({ facts: { runner_active: false, steps_done: 5, steps_total: 5 } }), B).state, "none");
  const v = O.cardView(card(), B);
  assert.equal(v.words, B.projectDot({ name: "web-shop", id: "p1", runner_active: true, step: "S003", steps_done: 2, steps_total: 5 }).words);
});

test("a project card is never amber, even with plan usage high", () => {
  const v = O.cardView(card({ facts: { runner_active: true, steps_done: 1, steps_total: 5, wait: { kind: "guard" } } }), B);
  assert.notEqual(v.state, "warn");
  const fake = { projectDot: () => ({ state: "warn", words: "x" }) };
  assert.equal(O.cardView(card(), fake).state, "none");
});

test("card text: progress, current step cut at 80 characters, pace, tokens, cost, providers", () => {
  const v = O.cardView(card(), B, (t) => "T" + t);
  assert.equal(v.progress, "2 / 5 · 40%");
  assert.equal(v.frac, 0.4);
  assert.equal(v.current, "S003 " + "x".repeat(80));
  assert.equal(v.pace, "12 % faster");
  assert.equal(v.tokens, "1.5M");
  assert.equal(v.cost, "$1.50");
  assert.deepEqual(v.providers, ["anthropic", "openai"]);
  assert.equal(O.cardView(card({ current: null }), B).current, "idle");
  assert.equal(O.cardView(card({ finish: 100 }), B, (t) => "T" + t).finish, "T100");
});

test("local card opens its project page; a remote card opens the project in the main tab", () => {
  const l = O.cardView(card({ id: "a b" }), B);
  assert.equal(l.href, "/?p=a%20b"); assert.equal(l.hash, null); assert.equal(l.server, "This machine");
  const r = O.cardView(card({ server: "web1", tokens: null }), B);
  assert.equal(r.href, "/#h=web1&p=p1"); assert.equal(r.hash, null); // HUB-REMOTE § 5.1: the same tab
  assert.equal(O.cardView(card({ server: "a b", id: "x&y" }), B).href, "/#h=a%20b&p=x%26y");
  assert.equal(r.tokens, "n/a"); assert.equal(r.cost, "n/a"); // a remote kit older than 4.8
});

test("cost and pace words", () => {
  assert.equal(O.costText({ usd: 2, priced: 1, attempts: 2 }), "$2.00 *");
  assert.equal(O.costText({ usd: null, priced: 0, attempts: 2, local: true }), "local");
  assert.equal(O.costText({ usd: null, priced: 0, attempts: 2 }), "n/a");
  assert.equal(O.paceText(0.9), "10 % slower");
  assert.equal(O.paceText(1), "on pace");
  assert.equal(O.paceText(null), "n/a");
});

test("cards sort local first, then by server and name", () => {
  const s = O.sortCards([card({ name: "b", server: "z" }), card({ name: "c" }), card({ name: "a", server: "y" }), card({ name: "a" })]);
  assert.deepEqual(s.map((c) => c.server + "/" + c.name), ["local/a", "local/c", "y/a", "z/b"]);
});

test("server and account cards", () => {
  const l = O.serverView({ name: "local", label: "This machine", local: true, reachable: true, version: "4.8.0",
    loops: { running: 1, paused: 0, stopped: 2, idle: 3 }, age: 0 });
  assert.equal(l.filter, "local"); assert.equal(l.loops, "1 running · 0 paused · 2 stopped · 3 idle");
  const r = O.serverView({ name: "web1", reachable: false, error: "ssh: timeout", version: "4.7.0", statistics: false, age: 120 });
  assert.equal(r.ok, false); assert.equal(r.status, "unreachable: ssh: timeout");
  assert.equal(r.stats, ""); assert.equal(r.age, "polled 2 min ago");  // unreachable: no update hint (S016)
  const o = O.serverView({ name: "web2", reachable: true, version: "4.7.0", statistics: false, age: 60 });
  assert.equal(o.stats, "kit 4.7.0: no statistics; update it to 4.8");
  const a = O.accountView({ label: "work", provider: "anthropic", agent: "claude", server: "web1", attempts: 4, tokens: 2000,
    cost_usd: 1, cost_priced: 4, cost_attempts: 4, projects: ["x"],
    plan: { five_hour: { used_percentage: 95, resets_at: 2000 }, seven_day: { used_percentage: 100 } } }, 90, 1000);
  assert.equal(a.label, "work@web1");
  assert.deepEqual(a.usage.map((u) => u.level), ["warn", "full"]);
  assert.equal(a.line, "4 attempts · 2.0k tokens · $1.00");
  assert.deepEqual(O.accountView({ label: "x", plan: null }, 90, 0).usage, []);
  assert.equal(O.unmonitoredText(2), "2 projects are not monitored");
  assert.equal(O.unmonitoredText(0), "");
});

test("URL filters pass to /api/overview, one value each, bad values dropped", () => {
  assert.equal(O.apiQuery("?server=web1&range=30d&x=1&server=b"), "server=web1&range=30d");
  assert.equal(O.apiQuery("?range=1y&from=2026-01-01&to=bad"), "from=2026-01-01");
  assert.equal(O.withFilter("?range=7d&server=a", "server", "local"), "?range=7d&server=local");
  assert.equal(O.withFilter("?server=a", "server", "all"), "");
});

test("the page: hub parts moved in, brand-only logo, no inline code, plain text only", () => {
  const html = read("overview.html"), js = read("overview.js");
  for (const id of ["ov-projects-list", "ov-servers-list", "ov-accounts-list", "ov-unmonitored", "hub-chart", "hub-hosts",
    "hub-warnings", "hub-detail"]) assert.match(html, new RegExp('id="' + id + '"'), id);
  assert.match(html, /<script src="\/brand\.js" defer><\/script>[\s\S]*<script src="\/hub\.js" defer><\/script>\s*<script src="\/overview\.js" defer><\/script>/);
  assert.doesNotMatch(html, /<script(?![^>]*\ssrc=)/);
  assert.doesNotMatch(html, /style=/);
  for (const bad of ["innerHTML", "outerHTML", "insertAdjacentHTML", "eval(", ".style.", "paintLogo", "logoState", "watchLogo"]) {
    assert.ok(!js.includes(bad), bad);
  }
  assert.match(js, /LoopBrand\.brandLogo\(\)/);
  assert.match(read("hub.js"), /!onOverview\(\) && win\.LoopBrand && win\.LoopBrand\.watchLogo/);
  assert.equal(B.OVERVIEW_LOGO_TIP, "On the Overview the logo shows no state; each project's card shows its own.");
});

test("every page's top bar links the Overview", () => {
  for (const f of ["index.html", "sessions.html"]) {
    const top = read(f).match(/<header class="top">[\s\S]*?<\/header>/)[0];
    assert.match(top, /<a id="overview-link" class="chip top-link" href="\/overview"/, f);
  }
  const top = read("index.html").match(/<header class="top">[\s\S]*?<\/header>/)[0];
  assert.ok(top.indexOf("overview-link") < top.indexOf("platform-btn"), "before the project picker");
});

test("project cards glow like the logo, never amber", () => {
  const css = read("app.css");
  for (const s of ["running", "paused", "stopping", "stopped"]) assert.match(css, new RegExp('\\.ov-proj\\[data-state="' + s + '"\\] \\{ border-left-color: var\\(--claw-' + s + '\\)'));
  assert.doesNotMatch(css, /\.ov-proj\[data-state="warn"\]/);
  assert.match(css, /:root\[data-logo-glow-paused="on"\] \.ov-proj\[data-state="paused"\]/); // paused: no glow by default
  assert.match(css, /:root\[data-motion="reduced"\] \.ov-proj\[data-state\] \{ animation: none !important; \}/);
});

test("Machine line on the This machine card: only the figures this system has (4.11 S015)", () => {
  assert.equal(O.machineText({ load_per_cpu: 0.64, mem_free_pct: 42.4, cpu_pressure: 3.2, disk_free_mb: 120 * 1024 }),
    "Machine: load 0.6 per processor · 42 % of memory free · CPU pressure 3 % · 120 GB free");
  assert.equal(O.machineText({ cpu_busy: 97, mem_free_pct: 6 }), "Machine: processors 97 % busy · 6 % of memory free");
  assert.equal(O.machineText({}), "");
  assert.equal(O.machineText(null), "");
  assert.equal(O.serverView({ name: "local", local: true, machine: { load_per_cpu: 1 } }).machine, "Machine: load 1 per processor");
  assert.equal(O.serverView({ name: "web1", machine: { load_per_cpu: 1 } }).machine, "");  // remote servers: none
});

test("the Machine line wraps: its rule out-ranks the one-line card rule (4.11 S026)", () => {
  const css = read("app.css");
  // `.cards .card .card-sub` (three classes) keeps card lines to one line with an ellipsis; the Machine line needs
  // a rule at least as specific, later in the file, or it is cut off ("Machine: load 2.7 per processor · proces…")
  const one = css.indexOf(".cards .card .card-sub");
  const m = css.match(/\.cards \.card\.ov-srv \.ov-machine \{[^}]*white-space: normal;[^}]*\}/);
  assert.ok(m, "a .cards .card.ov-srv .ov-machine rule with white-space: normal");
  assert.ok(css.indexOf(m[0]) > one, "after the one-line card rule");
  assert.match(m[0], /overflow: visible;/);
});
