// OWNER-UX § 6k.2 (4.5 S009l): the Warnings section's pure parts (warnlist.js): the per-browser seen set
// (by sig, not reason), the left-panel badge, the order, the filters and their deep link, the page-built R4.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const W = require("../warnlist.js");
const F = require("../filters.js");
const P = require("../panel.js");

const rec = (o) => Object.assign({ id: "S1:shop:S003", kind: "S1", label: "Step running long", severity: "warn",
  project: { id: "p1", name: "shop" }, step: "S003", since: 1000, reason: "S003 at 38 m of 25 m expected (152 %)",
  todo: "Look at its live work", links: [{ kind: "step", label: "Step details", step: "S003", tab: "work" }],
  figures: { pct: 152 }, sig: "S003:1:150" }, o);

test("seen compares the sig, not the reason: live figures keep it hidden, a new band brings it back", () => {
  let seen = W.markSeen({}, rec());
  assert.equal(W.isSeen(seen, rec({ reason: "S003 at 39 m of 25 m expected (155 %)" })), true);
  assert.equal(W.isSeen(seen, rec({ sig: "S003:1:200" })), false);
  assert.equal(W.isSeen(seen, rec({ id: "S1:shop:S004" })), false);
  assert.equal(W.isSeen({}, rec()), false);
  seen = W.unsee(seen, "S1:shop:S003");
  assert.deepEqual(seen, {});
});

test("seen set: parse is forgiving, serialise round-trips, prune drops ids that are gone", () => {
  assert.deepEqual(W.parseSeen("nonsense"), {});
  assert.deepEqual(W.parseSeen(null), {});
  assert.deepEqual(W.parseSeen('[1,2]'), {});
  assert.deepEqual(W.parseSeen('{"a":"x","b":3,"c":null}'), { a: "x", b: "3" });
  const s = { "S1:shop:S003": "S003:1:150", "P1:old:-": "flag:1" };
  assert.deepEqual(W.parseSeen(W.serializeSeen(s)), s);
  assert.deepEqual(W.pruneSeen(s, [rec()]), { "S1:shop:S003": "S003:1:150" });
  assert.equal(W.SEEN_KEY, "loopster.warnings.seen");
});

test("a null or missing sig is the empty sig", () => {
  const r = rec({ sig: null });
  assert.equal(W.isSeen(W.markSeen({}, r), rec({ sig: "" })), true);
});

test("badge: unseen count, amber when any unseen is warn, muted when only info, hidden at 0", () => {
  const a = rec(), b = rec({ id: "P2:-:x", kind: "P2", severity: "info", project: { id: "p2", name: "x" }, sig: "1" });
  assert.deepEqual(W.badge([a, b], {}), { n: 2, tone: "warn", text: "2", label: "2 unseen warnings" });
  assert.deepEqual(W.badge([a, b], W.markSeen({}, a)), { n: 1, tone: "info", text: "1", label: "1 unseen warning" });
  assert.deepEqual(W.badge([a], W.markSeen({}, a)), { n: 0, tone: null, text: "", label: "no unseen warnings" });
  assert.deepEqual(W.badge(null, {}), { n: 0, tone: null, text: "", label: "no unseen warnings" });
  const many = Array.from({ length: 120 }, (_, i) => rec({ id: "x" + i }));
  assert.equal(W.badge(many, {}).text, "99+");
});

test("order: warn before info; selected project, then account and machine, then others by name; oldest first; id", () => {
  const list = [
    rec({ id: "i1", severity: "info", project: { id: "p1", name: "shop" }, since: 1 }),
    rec({ id: "w-zoo", project: { id: "p3", name: "zoo" }, since: 5 }),
    rec({ id: "w-acc", project: null, since: 9 }),
    rec({ id: "w-sel-new", project: { id: "p1", name: "shop" }, since: 50 }),
    rec({ id: "w-sel-old", project: { id: "p1", name: "shop" }, since: 10 }),
    rec({ id: "w-sel-none", project: { id: "p1", name: "shop" }, since: null }),
    rec({ id: "w-app", project: { id: "p2", name: "app" }, since: 7 }),
    rec({ id: "w-app-b", project: { id: "p2", name: "app" }, since: 7 }),
  ];
  assert.deepEqual(W.order(list, "p1").map((r) => r.id),
    ["w-sel-old", "w-sel-new", "w-sel-none", "w-acc", "w-app", "w-app-b", "w-zoo", "i1"]);
  assert.deepEqual(W.order(list, null).slice(0, 4).map((r) => r.id), ["w-acc", "w-app", "w-app-b", "w-sel-old"]);
});

test("filters: project (all, account and machine, one), kind, severity; seen hidden unless Show seen", () => {
  const a = rec(), b = rec({ id: "A1:-:five_hour", kind: "A1", project: null, sig: "five_hour:90" }),
    c = rec({ id: "P2:-:x", kind: "P2", severity: "info", project: { id: "p2", name: "x" } });
  const list = [a, b, c], seen = W.markSeen({}, c);
  const ids = (f) => W.view(list, f, seen, "p1").shown.map((x) => x.w.id);
  assert.deepEqual(ids({}), ["S1:shop:S003", "A1:-:five_hour"]);
  assert.deepEqual(ids({ wseen: "1" }), ["S1:shop:S003", "A1:-:five_hour", "P2:-:x"]);
  assert.deepEqual(ids({ wproj: "-" }), ["A1:-:five_hour"]);
  assert.deepEqual(ids({ wproj: "p1" }), ["S1:shop:S003"]);
  assert.deepEqual(ids({ wkind: "A1" }), ["A1:-:five_hour"]);
  assert.deepEqual(ids({ wsev: "info", wseen: "1" }), ["P2:-:x"]);
  const v = W.view(list, { wseen: "1" }, seen, "p1");
  assert.equal(v.total, 3);
  assert.equal(v.seenCount, 1);
  assert.deepEqual(v.shown.map((x) => x.seen), [false, false, true]);
});

test("filter options: projects by name with Account and machine first; kinds with their labels", () => {
  const list = [rec({ project: { id: "p9", name: "zoo" } }), rec({ id: "A1:-:x", kind: "A1", label: "Plan usage approaching its limit", project: null }),
    rec({ id: "x2", project: { id: "p2", name: "app" } }), rec({ id: "x3", project: { id: "p2", name: "app" } })];
  assert.deepEqual(W.projOptions(list), [["-", "Account and machine"], ["p2", "app"], ["p9", "zoo"]]);
  assert.deepEqual(W.kindOptions(list), [["A1", "A1 Plan usage approaching its limit"], ["S1", "S1 Step running long"]]);
  assert.deepEqual(W.SEV_OPTIONS, [["warn", "warn: act or watch closely"], ["info", "info: keep an eye on it"]]);
});

test("filters are a LoopFilters set: remembered per browser and deep-linked as wproj, wkind, wsev, wseen", () => {
  assert.deepEqual(F.SETS.warnings.keys, ["wproj", "wkind", "wsev", "wseen"]);
  assert.equal(F.SETS.warnings.store, "loopster.filter.warnings");
  assert.deepEqual(F.restore("warnings", '{"wsev":"warn"}', "#dlg=warnings&wproj=p1&wseen=1"),
    { wproj: "p1", wkind: "", wsev: "", wseen: "1" });
  assert.deepEqual(F.restore("warnings", '{"wsev":"warn"}', ""), { wproj: "", wkind: "", wsev: "warn", wseen: "" });
  assert.equal(F.withHash("#pins=a", "warnings", { wkind: "S1" }), "#pins=a&wkind=S1");
  const C = require("../cardlog.js");
  assert.deepEqual(C.dlgHash("#dlg=warnings&wkind=S1"), Object.assign(C.dlgHash("#dlg=warnings"), { wkind: "S1" }));
  assert.equal(C.dlgHash("#dlg=warnings").dlg, "warnings");
});

test("since: relative words, full date for the tooltip comes from the caller", () => {
  assert.equal(W.relTime(1000, 1030), "just now");
  assert.equal(W.relTime(1000, 1000 + 5 * 60), "5 min ago");
  assert.equal(W.relTime(1000, 1000 + 3 * 3600 + 10), "3 h ago");
  assert.equal(W.relTime(1000, 1000 + 2 * 86400 + 10), "2 d ago");
  assert.equal(W.relTime(1000 + 600, 1000), "in 10 min");
  assert.equal(W.relTime(null, 1000), "");
});

test("links: default labels per kind; the card names the project or the machine", () => {
  assert.equal(W.linkLabel({ kind: "owner_queue" }), "Owner queue");
  assert.equal(W.linkLabel({ kind: "usage" }), "Usage");
  assert.equal(W.linkLabel({ kind: "controls", label: "Controls → Tokens" }), "Controls → Tokens");
  assert.equal(W.linkLabel({ kind: "monitor" }), "Monitoring switch");
  assert.equal(W.linkLabel({ kind: "weird" }), "Open");
  assert.equal(W.whereText(rec()), "shop");
  assert.equal(W.whereText(rec({ project: null })), "Account and machine");
});

test("R4 is built in the page: version change or a lost/stale watchdog, else nothing", () => {
  assert.equal(W.pageWarning({ pageVersion: "4.5.0", serverVersion: "4.5.0", watchdog: "live" }), null);
  assert.equal(W.pageWarning({ pageVersion: null, serverVersion: "4.5.0", watchdog: "live" }), null);
  const v = W.pageWarning({ pageVersion: "4.4.0", serverVersion: "4.5.0", watchdog: "live", since: 77 });
  assert.equal(v.id, "R4:-:-");
  assert.equal(v.kind, "R4");
  assert.equal(v.severity, "info");
  assert.equal(v.project, null);
  assert.equal(v.reason, "This page runs kit 4.4.0; the server now runs 4.5.0");
  assert.equal(v.todo, "Reload the page");
  assert.equal(v.sig, "4.4.0>4.5.0");
  assert.equal(v.since, 77);
  const s = W.pageWarning({ pageVersion: "4.5.0", serverVersion: "4.5.0", watchdog: "stale", age: 125 });
  assert.equal(s.reason, "Data not updated for 2 min");
  assert.equal(s.sig, "stale");
  assert.equal(W.pageWarning({ watchdog: "lost", age: null }).reason, "No data received from the server");
});

test("the left panel lists Warnings between Logs and Problems; its badge can carry a tone", () => {
  const app = readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const iL = app.indexOf('add("logs"'), iW = app.indexOf('add("warnings"'), iP = app.indexOf('add("problems"');
  assert.ok(iL > 0 && iW > iL && iP > iW, "order Logs, Warnings, Problems");
  const panel = readFileSync(new URL("../panel.js", import.meta.url), "utf8");
  assert.match(panel, /badgeTone/);
  assert.equal(P.badgeText(3), "3");
  assert.match(W.TIP, /^Warnings: things to keep an eye on or act on before they stop Loopster/);
  assert.match(W.TIP, /Problems lists what stops or blocks Loopster now\.$/);
});

test("pages load warnlist.js and the server serves it; no inline script", () => {
  for (const page of ["index.html", "overview.html"]) {
    const html = readFileSync(new URL("../" + page, import.meta.url), "utf8");
    assert.match(html, /<script src="\/warnlist\.js" defer><\/script>/, page);
  }
  const srv = readFileSync(new URL("../server.py", import.meta.url), "utf8");
  assert.match(srv, /"\/warnlist\.js": \("warnlist\.js"/);
  const src = readFileSync(new URL("../warnlist.js", import.meta.url), "utf8");
  assert.doesNotMatch(src, /innerHTML|insertAdjacentHTML|document\.write/);
});
