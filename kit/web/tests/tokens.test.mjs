// Pure-function tests for kit/web/tokens.js (FEATURES § 13.9): the Tokens panel and the scoped unlock.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const T = require("../tokens.js");

const CAT = [
  { id: "view.work", group: "View", label: "See the Work view", allows: "see the Work view", risk: "view sensitive", scope: "platform", admin_only: false, implies: [] },
  { id: "runner.pause", group: "Runner", label: "Pause", allows: "pause the runner", risk: "change", scope: "platform", admin_only: false, implies: [] },
  { id: "settings.worker", group: "Settings", label: "Change the worker settings", allows: "change the worker settings", risk: "runs code", scope: "platform", admin_only: false, implies: [] },
  { id: "hub.full", group: "Hub", label: "Full", allows: "everything on a host", risk: "runs code", scope: "host", admin_only: false, implies: ["hub.actions"] },
  { id: "hub.actions", group: "Hub", label: "Actions", allows: "buttons on a host", risk: "change", scope: "host", admin_only: false, implies: ["hub.view"] },
  { id: "hub.view", group: "Hub", label: "View", allows: "see a host", risk: "view sensitive", scope: "host", admin_only: false, implies: [] },
  { id: "policy.priority", group: "Machine", label: "Priority", allows: "change priority", risk: "change", scope: "machine", admin_only: false, implies: [] },
  { id: "admin.tokens", group: "Admin", label: "Tokens", allows: "manage tokens", risk: "admin only", scope: "machine", admin_only: true, implies: [] },
];
const MAPS = { action: { pause: "runner.pause", kill: "runner.kill" }, control_op: { preset: "settings.presets" }, policy: { priority: "policy.priority" } };

test("groupCatalogue keeps catalogue order, groups by group and leaves out admin-only entries", () => {
  const g = T.groupCatalogue(CAT);
  assert.deepEqual(g.map((x) => x.group), ["View", "Runner", "Settings", "Hub", "Machine"]);
  assert.deepEqual(g[3].items.map((x) => x.id), ["hub.full", "hub.actions", "hub.view"]);
  assert.deepEqual(T.groupCatalogue(null), []);
});

test("riskBadge: runs code is red, the others plain", () => {
  assert.deepEqual(T.riskBadge("runs code"), { text: "runs code", cls: "risk-runs" });
  assert.deepEqual(T.riskBadge("change"), { text: "change", cls: "risk-change" });
  assert.deepEqual(T.riskBadge("view sensitive"), { text: "view sensitive", cls: "risk-view" });
  assert.deepEqual(T.riskBadge("weird"), { text: "weird", cls: "risk-other" });
});

test("settingsPerm slugs a controls group as permissions.py does", () => {
  assert.equal(T.settingsPerm("Time"), "settings.time");
  assert.equal(T.settingsPerm("Models & effort"), "settings.models-effort");
  assert.equal(T.settingsPerm(""), null);
});

test("holds: admin and unknown principal hold everything; scoped tokens their perms and what those imply", () => {
  assert.equal(T.holds({ admin: true }, "runner.kill"), true);
  const me = { admin: false, perms: ["hub.full", "runner.pause"], platforms: ["p1"], hosts: "*" };
  assert.equal(T.holds(me, "runner.pause"), true);
  assert.equal(T.holds(me, "runner.kill"), false);
  assert.equal(T.holds(me, "hub.view", CAT), true); // hub.full → hub.actions → hub.view
  assert.equal(T.holds(me, "hub.view"), true); // built-in implies without the catalogue
});

test("reason: null when allowed, needs permission or not in scope otherwise", () => {
  const me = { admin: false, perms: ["runner.pause", "policy.priority"], platforms: ["p1"], hosts: "*" };
  assert.equal(T.reason(null, "runner.kill", "p1"), null);
  assert.equal(T.reason({ admin: true }, "runner.kill", "p9"), null);
  assert.equal(T.reason(me, "runner.pause", "p1", CAT), null);
  assert.equal(T.reason(me, "runner.kill", "p1", CAT), "needs permission runner.kill");
  assert.equal(T.reason(me, "runner.pause", "p2", CAT), "token not valid for this project");
  assert.equal(T.reason(me, "policy.priority", "p2", CAT), null); // machine scope ignores the project
  assert.equal(T.reason(me, null, "p1", CAT), null); // no known permission: the server decides
  assert.equal(T.reason({ admin: false, perms: ["runner.pause"], platforms: "*" }, "runner.pause", "p7", CAT), null);
});

test("permFor maps actions, control ops, settings groups and policy keys", () => {
  assert.equal(T.permFor(MAPS, { action: "pause" }), "runner.pause");
  assert.equal(T.permFor(MAPS, { action: "nope" }), null);
  assert.equal(T.permFor(MAPS, { op: "preset" }), "settings.presets");
  assert.equal(T.permFor(MAPS, { group: "Time" }), "settings.time");
  assert.equal(T.permFor(MAPS, { policy: "priority" }), "policy.priority");
  assert.equal(T.permFor(null, { action: "pause" }), null);
});

test("anySettings: a scoped token with at least one settings permission", () => {
  assert.equal(T.anySettings({ admin: true }), true);
  assert.equal(T.anySettings(null), true);
  assert.equal(T.anySettings({ admin: false, perms: ["runner.pause"] }), false);
  assert.equal(T.anySettings({ admin: false, perms: ["settings.time"] }), true);
});

test("presetPerms gives a copy of a preset's list, [] for an unknown one", () => {
  const P = { operator: ["runner.pause", "runner.resume"] };
  const got = T.presetPerms(P, "operator");
  assert.deepEqual(got, ["runner.pause", "runner.resume"]);
  got.push("x");
  assert.equal(P.operator.length, 2);
  assert.deepEqual(T.presetPerms(P, "nope"), []);
});

test("scopeText names projects and hosts", () => {
  const names = { p1: "alpha", p2: "beta" };
  assert.equal(T.scopeText({ platforms: "*", hosts: "*" }, names), "all projects · all hosts");
  assert.equal(T.scopeText({ platforms: ["p1", "p3"], hosts: ["box"] }, names), "projects alpha, p3 · hosts box");
  assert.equal(T.scopeText({ platforms: [], hosts: [] }, names), "no project · no host");
});

test("stateOf trusts the server state, else works it out", () => {
  assert.equal(T.stateOf({ state: "revoked" }, 100), "revoked");
  assert.equal(T.stateOf({ revoked: 5 }, 100), "revoked");
  assert.equal(T.stateOf({ expires: 50 }, 100), "expired");
  assert.equal(T.stateOf({ expires: 500 }, 100), "active");
  assert.equal(T.stateOf({ expires: null }, 100), "active");
});

test("createBody checks the form and builds the POST body", () => {
  assert.deepEqual(T.createBody({ label: " ", perms: ["runner.pause"], expiry: "30" }), { error: "Give the token a label." });
  assert.deepEqual(T.createBody({ label: "ops", perms: [], expiry: "30" }), { error: "Pick at least one permission or a preset." });
  assert.deepEqual(T.createBody({ label: "ops", perms: ["runner.pause"], platforms: [], expiry: "30" }), { error: "Pick at least one project, or all projects." });
  assert.deepEqual(T.createBody({ label: "ops", perms: ["runner.pause"], expiry: "days", days: "0" }), { error: "Expiry: a whole number of days from 1 to 3650." });
  assert.deepEqual(T.createBody({ label: " ops ", perms: ["b", "a", "a"], expiry: "30" }),
    { body: { action: "create", label: "ops", perms: ["a", "b"], platforms: "*", hosts: "*", expires_days: 30 } });
  assert.deepEqual(T.createBody({ label: "ops", perms: ["a"], platforms: ["p1"], hosts: ["box"], expiry: "never" }),
    { body: { action: "create", label: "ops", perms: ["a"], platforms: ["p1"], hosts: ["box"], expires_days: null } });
  assert.equal(T.createBody({ label: "ops", perms: ["a"], expiry: "days", days: "7" }).body.expires_days, 7);
});

test("tokenLink puts the secret after #token=", () => {
  assert.equal(T.tokenLink("http://127.0.0.1:8799", "lt1.ab.c-d_e"), "http://127.0.0.1:8799/#token=lt1.ab.c-d_e");
  assert.equal(T.tokenLink("http://h/", "a b"), "http://h/#token=a%20b");
});

test("permError reads a 403 body", () => {
  assert.equal(T.permError({ error: "needs permission settings.time", permission: "settings.time" }), "needs permission settings.time");
  assert.equal(T.permError({ error: "token not valid for this project", permission: "runner.pause" }), "token not valid for this project");
  assert.equal(T.permError({ permission: "settings.time" }), "needs permission settings.time");
  assert.equal(T.permError({ error: "forbidden" }), null);
  assert.equal(T.permError(null), null);
});
