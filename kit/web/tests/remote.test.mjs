// The page's bridge to other machines (4.12 S010a, HUB-REMOTE.md § 5.2): kit/web/remote.js maps each read and write
// the page makes for the selected project; a local project's calls come back unchanged.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const R = require("../remote.js");
const Hub = require("../hub.js");
const read = (f) => readFileSync(new URL("../" + f, import.meta.url), "utf8");
const M = { h: "build-1", p: "web-shop" };
const hubGet = (route) => "/api/hub/get?h=build-1&path=" + encodeURIComponent(route);

test("a local project's reads and writes come back unchanged", () => {
  for (const ctx of [null, undefined, {}, { h: "" }, { h: "local", p: "x" }]) {
    for (const path of ["/api/snapshot?p=x", "/api/step?p=x&step=S001", "/api/live-follow?p=x", "/api/whatever"]) {
      assert.deepEqual(R.read(path, ctx), { url: path, local: true });
    }
    const body = { p: "x", action: "pause", args: {} };
    const w = R.write("/api/action", body, ctx);
    assert.equal(w.url, "/api/action");
    assert.equal(w.local, true);
    assert.equal(w.body, body);
  }
  assert.equal(R.isRemote({ h: "local" }), false);
  assert.equal(R.isRemote(M), true);
});

test("reads from the read table go through /api/hub/get with the route and query encoded", () => {
  for (const route of ["/api/step", "/api/step-reports", "/api/timeline", "/api/controls", "/api/policy", "/api/live",
                       "/api/live-history", "/api/activity", "/api/diff", "/api/sessions/events", "/api/chat",
                       "/api/drafts", "/api/accounts", "/api/sessions", "/api/cloud"]) {
    const path = route + "?p=web-shop&a=1 2";
    assert.deepEqual(R.read(path, M), { url: hubGet(path) }, route);
  }
  assert.deepEqual(R.read("/api/controls", M), { url: hubGet("/api/controls") });
});

test("snapshot, tree and log come from the platform bundle; live-follow from its own hub route", () => {
  for (const [route, key] of [["/api/snapshot", "snapshot"], ["/api/tree", "tree"], ["/api/log", "log"]]) {
    assert.deepEqual(R.read(route + "?p=web-shop", M), { url: "/api/hub/platform?h=build-1&p=web-shop", pick: key });
  }
  assert.deepEqual(R.read("/api/live-follow?p=web-shop&pins=prog%2FS001", M),
                   { url: "/api/hub/live-follow?h=build-1&p=web-shop&pins=prog%2FS001" });
  assert.deepEqual(R.read("/api/live-follow", M), { url: "/api/hub/live-follow?h=build-1&p=web-shop" });
});

test("page-level routes stay local, unknown ones are not read from a machine", () => {
  for (const path of ["/api/config", "/api/permissions", "/api/token/me", "/api/platforms", "/api/health",
                      "/api/hub/hosts", "/api/overview?server=local"]) {
    assert.deepEqual(R.read(path, M), { url: path, local: true }, path);
  }
  for (const path of ["/api/tokens", "/api/channel/poll", "/events", "/api/nope?p=x"]) {
    const r = R.read(path, M);
    assert.equal(r.url, null, path);
    assert.match(r.error, /not available/);
  }
});

test("the read table matches the hub's REMOTE_READS and SESSION_READS", () => {
  const py = read("../engine/hub.py");
  const block = py.slice(py.indexOf("REMOTE_READS = dict("), py.indexOf("CHAT_SEND_VERB ="));
  const routes = [...block.matchAll(/"(\/api\/[a-z/-]+)"/g)].map((m) => m[1]).sort();
  const sess = py.match(/SESSION_READS = \{([^}]*)\}/)[1];
  routes.push(...[...sess.matchAll(/"(\/api\/[a-z/-]+)"/g)].map((m) => m[1]));
  assert.deepEqual(Object.keys(R.READS).sort(), routes.sort());
  assert.equal(R.READS["/api/live"].perm, "view.live");
  assert.equal(R.READS["/api/chat"].perm, "chat.view");
});

test("writes become hub actions with the machine, project and verb", () => {
  const act = R.write("/api/action", { p: "web-shop", action: "pause", args: { why: "x" } }, M);
  assert.deepEqual(act, { url: "/api/hub/action", body: { h: "build-1", p: "web-shop", verb: "pause", args: { why: "x" } } });
  assert.deepEqual(R.write("/api/action", { p: "web-shop", action: "kill", confirm: "web-shop" }, M).body,
                   { h: "build-1", p: "web-shop", verb: "kill", args: {}, confirm: "web-shop" });
  assert.deepEqual(R.write("/api/control", { p: "web-shop", op: "set", key: "LOOPSTER_TESTS", value: "fast" }, M).body,
                   { h: "build-1", p: "web-shop", verb: "control", args: { op: "set", key: "LOOPSTER_TESTS", value: "fast" } });
  const chat = R.write("/api/chat", { p: "web-shop", target: "note:S001", text: "hi" }, M);
  assert.equal(chat.body.verb, "chat-send");
  assert.equal(R.CHAT_SEND_VERB, "chat-send");
  assert.match(read("../engine/hub.py"), /CHAT_SEND_VERB = "chat-send"/);
  assert.deepEqual(chat.body.args, { target: "note:S001", text: "hi" });
  assert.deepEqual(R.write("/api/cloud", { p: "web-shop", action: "send", id: "c1", text: "go" }, M).body,
                   { h: "build-1", p: "web-shop", verb: "cloud", args: { action: "send", id: "c1", text: "go" } });
  assert.deepEqual(R.write("/api/policy", { set: { LOOPSTER_X: "1" } }, M).body,
                   { h: "build-1", p: "web-shop", verb: "policy-set", args: { set: { LOOPSTER_X: "1" } } });
  const no = R.write("/api/tokens", { label: "x" }, M);
  assert.equal(no.url, null);
  assert.match(no.error, /not available/);
});

test("editor writes map as hub.js editorVerb does", () => {
  const cases = [["/api/draft/check", { p: "web-shop", text: "a" }], ["/api/draft/submit", { p: "web-shop", d: "d1" }],
                 ["/api/whatif", { p: "web-shop", text: "b" }], ["/api/draft", { p: "web-shop", op: "save", d: "d1", text: "c" }],
                 ["/api/draft", { p: "web-shop", op: "delete", d: "d1" }]];
  for (const [route, body] of cases) {
    const want = Hub.editorVerb("POST", route, body);
    const w = R.write(route, body, M);
    assert.deepEqual(w.body, { h: "build-1", p: "web-shop", verb: want.verb, args: want.args }, route);
  }
  assert.equal(R.write("/api/draft", { p: "web-shop", op: "rename" }, M).url, null);
});

test("the feature table names a level and the needed remote_api for each page part", () => {
  const L = R.LEVELS;
  for (const [part, f] of Object.entries(R.FEATURES)) {
    assert.ok(part in R.FEATURES && f.level in L, part);
    assert.ok(f.api === 1 || f.api === 2, part);
  }
  assert.equal(R.FEATURES.summary.level, "off");
  assert.equal(R.FEATURES.live.level, "view");
  assert.equal(R.FEATURES.runner.level, "actions");
  assert.equal(R.FEATURES.chatSend.level, "full");
  assert.equal(R.allowed("summary", "off", 1), null);
  assert.deepEqual(R.allowed("live", "off", 2), { needs: "view" });
  assert.deepEqual(R.allowed("live", "full", 1), { needs: "api" });
  assert.equal(R.allowed("live", "view", 2), null);
  assert.equal(R.allowed("runner", "actions", 1), null);
  assert.deepEqual(R.allowed("chatSend", "actions", 2), { needs: "full" });
  assert.deepEqual(R.allowed("nope", "full", 2), { needs: "unknown" });
  assert.deepEqual(R.allowed("live", "bogus", 2), { needs: "view" });
});

test("served by the server and loaded by the main and sessions pages", () => {
  assert.match(read("server.py"), /"\/remote\.js": \("remote\.js", "text\/javascript; charset=utf-8"\)/);
  for (const page of ["index.html", "sessions.html"]) {
    assert.match(read(page), /<script src="\/remote\.js" defer><\/script>/, page);
  }
  assert.match(read("tests/tests.map"), /^kit\/web\/remote\.js\s+\S+/m);
});

// 4.12 S010b (HUB-REMOTE.md § 5.1): the Machine picker and the Project picker filtered to that machine.
const HOSTS = {
  read_only: true, error: null,
  hosts: [
    { name: "local", label: "this machine", local: true, ok: true, platforms: [{ id: "here", name: "Here" }] },
    { name: "build-1", local: false, ok: true, level: "full", remote_api: 2, host_label: "Build one",
      platforms: [{ id: "web-shop", name: "Web shop", runner_active: true }, { id: "api", name: "API" }] },
    { name: "old-box", local: false, ok: false, error: "ssh: timed out", level: "bogus", platforms: [] },
    { name: "new-box", local: false, ok: false, error: null, level: "view", platforms: [] }
  ]
};
const PLATFORMS = [{ id: "here", name: "Here", runner_active: false }, { id: "two", name: "Two" }];

test("the machine picker lists this machine first, then each machine with its dot and level", () => {
  const rows = R.machineRows(HOSTS);
  assert.deepEqual(rows.map((r) => r.h), ["local", "build-1", "old-box", "new-box"]);
  assert.equal(rows[0].name, "This machine");
  assert.equal(rows[0].level, null);
  assert.equal(rows[0].state, "ok");
  assert.equal(rows[1].name, "Build one");
  assert.equal(rows[1].level, "full");
  assert.equal(rows[1].levelWords, "Full control");
  assert.equal(rows[1].state, "ok");
  assert.equal(rows[2].level, "off"); // an unknown level is read-only
  assert.equal(rows[2].levelWords, "Read-only");
  assert.equal(rows[2].state, "error");
  assert.match(rows[2].title, /ssh: timed out/);
  assert.equal(rows[3].state, "wait");
  assert.equal(rows[3].levelWords, "See only");
  // no hub answer yet, or a broken one: this machine only
  assert.deepEqual(R.machineRows(null).map((r) => r.h), ["local"]);
  assert.deepEqual(R.machineRows({ hosts: "x" }).map((r) => r.h), ["local"]);
  // a machine whose name breaks the pattern is left out
  assert.deepEqual(R.machineRows({ hosts: [{ name: "a b", platforms: [] }] }).map((r) => r.h), ["local"]);
});

test("the project picker shows the projects of the chosen machine only", () => {
  assert.equal(R.projectRows("local", PLATFORMS, HOSTS), PLATFORMS); // this machine: /api/platforms as it is
  assert.equal(R.projectRows(null, PLATFORMS, HOSTS), PLATFORMS);
  const rows = R.projectRows("build-1", PLATFORMS, HOSTS);
  assert.deepEqual(rows.map((p) => p.id), ["web-shop", "api"]);
  assert.ok(rows.every((p) => p.h === "build-1"));
  assert.equal(rows[0].runner_active, true);
  assert.equal(HOSTS.hosts[1].platforms[0].h, undefined); // the answer itself is not changed
  assert.deepEqual(R.projectRows("old-box", PLATFORMS, HOSTS), []);
  assert.deepEqual(R.projectRows("gone", PLATFORMS, HOSTS), []);
  assert.deepEqual(R.projectRows("build-1", PLATFORMS, null), []);
});

test("a remote project's address is /#h=<machine>&p=<id>, both ways", () => {
  assert.equal(R.addressHash("", "build-1", "web-shop"), "#h=build-1&p=web-shop");
  assert.deepEqual(R.parseAddress("#h=build-1&p=web-shop"), { h: "build-1", p: "web-shop" });
  // other parts of the address stay; an old h/p is replaced
  const h = R.addressHash("#tree=x&h=old&p=gone&dlg=warnings", "build-1", "api");
  assert.equal(h, "#h=build-1&p=api&tree=x&dlg=warnings");
  assert.deepEqual(R.parseAddress(h), { h: "build-1", p: "api" });
  // a local project has no machine in the address: h and p go, the rest stays
  assert.equal(R.addressHash("#h=build-1&p=api&tree=x", "local", "here"), "#tree=x");
  assert.equal(R.addressHash("#h=build-1&p=api", null, "here"), "");
  // round trip for every remote project
  for (const p of R.projectRows("build-1", PLATFORMS, HOSTS)) {
    assert.deepEqual(R.parseAddress(R.addressHash("#x=1", p.h, p.id)), { h: "build-1", p: p.id });
  }
  // not a remote address
  for (const bad of ["", "#", "#p=web-shop", "#h=build-1", "#h=local&p=x", "#h=a%20b&p=x", "#h=build-1&p=a/b", null]) {
    assert.equal(R.parseAddress(bad), null, String(bad));
  }
});

test("the main page has a Machine picker that only a hub shows", () => {
  const html = read("index.html");
  assert.match(html, /<span id="machine-field" class="field" hidden>/);
  assert.match(html, /<select id="machine" aria-label="Machine"/);
  const app = read("app.js");
  assert.match(app, /LoopRemote\.machineRows/);
  assert.match(app, /LoopRemote\.projectRows/);
  assert.match(app, /LoopRemote\.parseAddress/);
});

// ---------- 4.12 S010c: the page's reads and buttons for a remote project go to its machine ----------
function fakeFetch(answers) { // answers: url prefix → {status, body} | Error
  const calls = [];
  const fn = (url, init) => {
    calls.push({ url, init });
    const key = Object.keys(answers).find((k) => url.startsWith(k));
    const a = key ? answers[key] : { status: 404, body: { error: "no route" } };
    if (a instanceof Error) return Promise.reject(a);
    return Promise.resolve({ status: a.status, ok: a.status >= 200 && a.status < 300,
      json: () => (a.body === undefined ? Promise.reject(new Error("no json")) : Promise.resolve(a.body)) });
  };
  fn.calls = calls;
  return fn;
}
const HDR = { "Accept": "application/json", "X-Loop-Token": "t" };

test("a remote project's reads go to the hub with its machine and project", async () => {
  const f = fakeFetch({ "/api/hub/get": { status: 200, body: { steps: [1] } },
                        "/api/hub/platform": { status: 200, body: { host: "build-1", ok: true, snapshot: { pid: "web-shop" }, tree: null } } });
  let r = await R.request(f, "GET", "/api/step?p=web-shop&step=S001", null, M, HDR);
  assert.deepEqual(r, { status: 200, ok: true, data: { steps: [1] } });
  assert.equal(f.calls[0].url, hubGet("/api/step?p=web-shop&step=S001"));
  assert.equal(f.calls[0].init.method, "GET");
  assert.equal(f.calls[0].init.headers, HDR);
  assert.equal(f.calls[0].init.body, undefined);
  // the bundle: the project comes from the path's own p, the answer is the picked key
  r = await R.request(f, "GET", "/api/snapshot?p=api", null, M, HDR);
  assert.equal(f.calls[1].url, "/api/hub/platform?h=build-1&p=api");
  assert.deepEqual(r, { status: 200, ok: true, data: { pid: "web-shop" } });
  // the bundle without that part yet: a plain error, not an empty page
  r = await R.request(f, "GET", "/api/tree?p=web-shop", null, M, HDR);
  assert.equal(r.ok, false);
  assert.match(r.data.error, /build-1/);
});

test("a remote read's refusal keeps its status and plain text; a route never read from a machine sends nothing", async () => {
  const f = fakeFetch({ "/api/hub/get": { status: 409, body: { error: "Needs 'See only' on both sides.", needs: "view" } } });
  let r = await R.request(f, "GET", "/api/controls?p=web-shop", null, M, HDR);
  assert.deepEqual(r, { status: 409, ok: false, data: { error: "Needs 'See only' on both sides.", needs: "view" } });
  r = await R.request(f, "GET", "/api/monitor-nope?p=web-shop", null, M, HDR);
  assert.equal(r.ok, false);
  assert.equal(r.status, 0);
  assert.match(r.data.error, /not available on another machine/);
  assert.equal(f.calls.length, 1);
  const g = fakeFetch({ "/api/hub/get": new Error("offline") });
  r = await R.request(g, "GET", "/api/step?p=web-shop", null, M, HDR);
  assert.deepEqual(r, { status: 0, ok: false, data: { ok: false, error: "offline" } });
});

test("a remote project's buttons become one hub action with machine, project and verb", async () => {
  const f = fakeFetch({ "/api/hub/action": { status: 200, body: { ok: true, host: "build-1", status: 200, result: { ok: true, message: "paused" } } } });
  const hdr = { "Content-Type": "application/json", "Accept": "application/json", "X-Loop-Token": "t" };
  let r = await R.request(f, "POST", "/api/action", { p: "web-shop", action: "pause", args: {} }, M, hdr);
  assert.equal(f.calls[0].url, "/api/hub/action");
  assert.equal(f.calls[0].init.method, "POST");
  assert.equal(f.calls[0].init.headers, hdr);
  assert.deepEqual(JSON.parse(f.calls[0].init.body), { h: "build-1", p: "web-shop", verb: "pause", args: {} });
  assert.deepEqual(r, { status: 200, ok: true, data: { ok: true, message: "paused" } });
  // the body's own project wins over the selected one; confirm rides along
  await R.request(f, "POST", "/api/control", { p: "api", op: "set", key: "LOOPSTER_TESTS", value: "fast", confirm: "api" }, M, hdr);
  assert.deepEqual(JSON.parse(f.calls[1].init.body),
    { h: "build-1", p: "api", verb: "control", args: { op: "set", key: "LOOPSTER_TESTS", value: "fast" }, confirm: "api" });
  await R.request(f, "POST", "/api/chat", { p: "web-shop", target: "runner", text: "hi" }, M, hdr);
  assert.equal(JSON.parse(f.calls[2].init.body).verb, "chat-send");
  // the machine said no: not ok, its words kept
  const g = fakeFetch({ "/api/hub/action": { status: 403, body: { ok: false, error: "pause needs runner buttons on both sides" } } });
  r = await R.request(g, "POST", "/api/action", { p: "web-shop", action: "pause" }, M, hdr);
  assert.deepEqual(r, { status: 403, ok: false, data: { ok: false, error: "pause needs runner buttons on both sides" } });
  // a write never sent to a machine: nothing fetched
  r = await R.request(g, "POST", "/api/tokens", { p: "web-shop", label: "x" }, M, hdr);
  assert.equal(r.ok, false);
  assert.equal(g.calls.length, 1);
  // the monitoring switch stays on the hub (S010j): its own route, with the machine
  const k = fakeFetch({ "/api/monitor": { status: 200, body: { ok: true, h: "build-1", p: "web-shop", monitored: false } } });
  r = await R.request(k, "POST", "/api/monitor", { p: "web-shop", on: false }, M, hdr);
  assert.equal(k.calls[0].url, "/api/monitor");
  assert.deepEqual(JSON.parse(k.calls[0].init.body), { h: "build-1", p: "web-shop", on: false });
  assert.equal(r.ok, true);
});

test("a local project's request is the same call as before", async () => {
  for (const ctx of [null, { h: "local", p: "x" }]) {
    const f = fakeFetch({ "/api/": { status: 200, body: { ok: true } } });
    await R.request(f, "GET", "/api/snapshot?p=x", null, ctx, HDR);
    assert.equal(f.calls[0].url, "/api/snapshot?p=x");
    await R.request(f, "POST", "/api/action", { p: "x", action: "pause" }, ctx, HDR);
    assert.equal(f.calls[1].url, "/api/action");
    assert.deepEqual(JSON.parse(f.calls[1].init.body), { p: "x", action: "pause" });
  }
});

test("app.js sends a remote project's api(), tokenFetch() and post() through the bridge, a local one as before", () => {
  const app = read("app.js");
  const fn = (name) => { const i = app.indexOf("  function " + name + "("); return app.slice(i, app.indexOf("\n  }\n", i)); };
  assert.match(fn("api"), /if \(remoteH\(\)\) return remoteCall\("GET", path\)/);
  assert.match(fn("tokenFetch"), /if \(remoteH\(\)\) return remoteCall\("GET", path\)/);
  assert.match(fn("post"), /if \(remoteH\(\)\) return remoteCall\("POST", path, body\)/);
  assert.match(fn("remoteCall"), /LoopRemote\.request\(/);
  // the local lines, byte for byte
  assert.ok(fn("api").includes('return fetch(path, { headers: { "Accept": "application/json" } }).then(function (r) {'));
  assert.ok(fn("tokenFetch").includes('return fetch(path, { headers: h, credentials: "same-origin" }).then(function (r) {'));
  assert.ok(fn("post").includes('return fetch(path, { method: "POST", headers: h, body: JSON.stringify(body || {}), credentials: "same-origin" }).then(function (r) {'));
});

// ---------- where a remote project runs and what the user may do there (4.12 S010d, HUB-REMOTE.md § 5.3, § 5.6) ----------
test("the line under the header names the project, its machine, the level and the age of the reading", () => {
  const row = { h: "build-1", name: "Build one", level: "actions", levelWords: "Runner controls", updated: 1000 };
  assert.equal(R.whereLine("Web shop", row, 1042), "Web shop on Build one · Runner controls · updated 42 s ago");
  assert.equal(R.whereLine("Web shop", { ...row, updated: null }, 1042), "Web shop on Build one · Runner controls · not read yet");
  assert.equal(R.whereLine("Web shop", { ...row, updated: 1100 }, 1042), "Web shop on Build one · Runner controls · updated 0 s ago");
  assert.equal(R.whereLine("Web shop", { h: "local", name: "This machine" }, 1042), "");
  assert.equal(R.whereLine("Web shop", null, 1042), "");
});

test("a part the level does not allow shows one lock line with the commands on both sides", () => {
  assert.equal(R.lockText("settings", "full", 2, "Build one"), null);
  assert.equal(R.lockText("settings", "actions", 2, "Build one"),
    "Needs 'Full control' on both sides. On Build one: `loopster policy set remote_control full`; on this hub: the machine's card.");
  assert.equal(R.lockText("runner", "view", 2, "Build one"),
    "Needs 'Runner controls' on both sides. On Build one: `loopster policy set remote_control actions`; on this hub: the machine's card.");
  assert.equal(R.lockText("controlsView", "off", 2, "Build one"),
    "Needs 'See only' on both sides. On Build one: `loopster policy set remote_control view`; on this hub: the machine's card.");
  assert.equal(R.lockText("nope", "full", 2, "Build one"), null); // an unknown part has no line
});

test("an older machine says to update Loopster there instead of missing buttons", () => {
  const old = "Needs Loopster 4.12 on Build one: run `loopster update` there.";
  assert.equal(R.lockText("problems", "full", 1, "Build one"), old);
  assert.equal(R.lockText("chatSend", "full", undefined, "Build one"), old);
  assert.equal(R.lockText("settings", "full", 1, "Build one"), null); // a 4.11 machine already has it
  assert.equal(R.lockText("problems", "view", 1, "Build one").startsWith("Needs 'Full control'"), true); // the level first
});

test("the machine-only policy keys stay read-only on a remote project", () => {
  assert.deepEqual(R.MACHINE_ONLY, ["remote_control", "channel"]);
  assert.equal(R.machineOnlyText("Build one"), "Only someone on Build one can change this.");
  assert.equal(R.machineOnlyText("Build one", "max_active_workers"), null);
  assert.equal(R.machineOnlyText("Build one", "channel"), "Only someone on Build one can change this.");
});

test("machine rows carry when the hub last read the machine", () => {
  const rows = R.machineRows({ hosts: [{ name: "b", ok: true, level: "full", updated: 1234.5, platforms: [] }, { name: "c", platforms: [] }] });
  assert.equal(rows[1].updated, 1234.5);
  assert.equal(rows[2].updated, null);
});

test("app.js shows the where line, the lock lines and the machine-only keys for a remote project", () => {
  const app = read("app.js");
  assert.match(app, /LoopRemote\.whereLine\(/);
  assert.match(app, /LoopRemote\.lockText\(/);
  assert.match(app, /LoopRemote\.machineOnlyText\(/);
  assert.match(read("app.css"), /\.remote-where\b/);
  assert.match(read("app.css"), /\.remote-lock\b/);
});

test("a remote project's monitoring switch and seen mark stay on the hub (S010j)", () => {
  const M = { h: "build-1", p: "web-shop" };
  assert.deepEqual(R.write("/api/monitor", { p: "web-shop", on: false }, M),
    { url: "/api/monitor", body: { h: "build-1", p: "web-shop", on: false }, local: true });
  assert.deepEqual(R.write("/api/owner-queue/seen", { p: "web-shop" }, M),
    { url: "/api/owner-queue/seen", body: { h: "build-1", p: "web-shop" }, local: true });
  // a body that names its machine keeps it ("local" = this hub's own project)
  assert.deepEqual(R.write("/api/owner-queue/seen", { h: "local", p: "mine" }, M).body, { h: "local", p: "mine" });
  assert.equal(R.write("/api/monitor", { p: "x", on: true }, { h: "local", p: "x" }).body.h, undefined);
});

// 4.12 S011 (review): defects found in the one-tab page
test("a read the page fetches itself carries the token for a remote project only", () => {
  assert.deepEqual(R.readHeaders({ Accept: "application/json" }, "tok", M),
    { Accept: "application/json", "X-Loop-Token": "tok" });
  const base = { Accept: "application/json" };
  assert.equal(R.readHeaders(base, "tok", { h: "local", p: "x" }), base); // this machine: the same object, unchanged
  assert.equal(R.readHeaders(base, "tok", null), base);
  assert.deepEqual(R.readHeaders(base, "", M), base); // no token: nothing added
  assert.deepEqual(base, { Accept: "application/json" }); // never changed in place
  const app = read("app.js");
  const raw = app.split("\n").filter((l) => /fetch\(remoteUrl\(/.test(l));
  assert.ok(raw.length >= 2);
  raw.forEach((l) => assert.match(l, /remoteHeaders\(/, "a /api/hub/get read needs the token: " + l.trim()));
});

test("marking an owner-queue warning seen reloads the warnings after the answer", () => {
  const app = read("app.js");
  assert.match(app, /post\("\/api\/owner-queue\/seen", \{[^}]*\}\)\s*\.then\(function \(\) \{ wnFetch\(\); \}\);/);
});

test("a remote project's picker and connection line follow that machine, not this one (S014)", () => {
  const app = read("app.js");
  // renderLogo repaints the picker on every connection change: with this machine's rows the remote project
  // read "<id> — state not known"
  assert.doesNotMatch(app, /renderPicker\(v\.platforms\)/);
  assert.match(app, /renderPicker\(remoteH\(\) \? machineProjects\(\) : v\.platforms\)/);
  // a remote project has no stream but is read every 15 s: not "monitoring off"
  assert.match(app, /remote: \["dot-green", "read every 15 s"\]/);
  assert.match(app, /if \(remoteH\(\)\) \{ closeStream\(\); setConn\("remote"\); remoteRefresh\(\); return; \}/);
});
