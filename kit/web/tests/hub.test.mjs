// Pure-function tests for kit/web/hub.js (4.1 S023, FEATURES § 10.4): read-only wording, chart rows, hash, pace.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const H = require("../hub.js");

test("control level statement per host (S037, FEATURES § 10.4 / § 12.7)", () => {
  assert.equal(H.RO_ALL, "Hosts are read-only unless both this hub and the remote machine allow control; each card shows its level.");
  assert.equal(H.roText({ name: "b1", label: "Build box" }), "Read-only: nothing on this machine can be changed from here.");
  assert.equal(H.levelOf({ name: "b1" }), "off");
  assert.equal(H.levelOf({ name: "b1", level: "bogus" }), "off");
  assert.equal(H.levelOf({ name: "b1", level: "actions" }), "actions");
  assert.equal(H.levelOf({ name: "local", local: true, level: "full" }), null);
  assert.equal(H.roText({ name: "b1", level: "actions", control: "actions", remote_control: "full" }), "Runner controls: pause, resume, stop, kill and the schedule.");
  assert.match(H.roText({ name: "b1", level: "full", control: "full", remote_control: "full" }), /^Full control: settings, requests, the queue and the program editor too\. This can run code on that machine\./);
  // hosts.conf asks for more than the remote allows: say why
  assert.match(H.roText({ name: "b1", level: "off", control: "full", remote_control: null }), /^Read-only: .*hosts\.conf asks for control = full; the remote machine does not report remote control/);
  assert.match(H.roText({ name: "b1", level: "off", control: "actions", remote_control: "off" }), /the remote machine does not allow remote control: its remote_control setting is off\)\.$/);
  assert.match(H.roText({ name: "b1", level: "actions", control: "full", remote_control: "actions" }), /^Runner controls: .*the remote machine allows only actions/);
  assert.match(H.roText({ name: "local", local: true }), /^This machine:/);
  assert.equal(H.canControl({ level: "actions" }), true);
  assert.equal(H.canControl({ level: "off" }), false);
  assert.equal(H.canControl({ local: true, level: "full" }), false);
});

test("runner buttons from the remote controls view", () => {
  const view = { capabilities: { actions: ["stop", "resume", "pause", "release", "kill", "stop-after-program"] },
    state: { runner_active: true, hold: { until: null }, current: { step: "S004" }, stop_after_program: null } };
  const b = H.runnerButtons(view);
  assert.deepEqual(b.map((x) => x.id), ["stop", "resume", "sap", "pause", "release", "kill"]);
  assert.deepEqual(b.find((x) => x.id === "sap").args, { program: "current" });
  assert.equal(b.find((x) => x.id === "kill").step, "S004");
  assert.equal(b.find((x) => x.id === "kill").why, null);
  const idle = H.runnerButtons({ capabilities: { actions: ["stop", "resume", "kill", "stop-after-program"] }, state: { runner_active: false, stop_after_program: { program: "p" } } });
  assert.deepEqual(idle.map((x) => x.id), ["stop", "resume", "sap-cancel", "pause", "kill"]);
  assert.deepEqual(idle.find((x) => x.id === "sap-cancel").args, { cancel: true });
  assert.match(idle.find((x) => x.id === "pause").why, /remote kit/);
  assert.equal(idle.find((x) => x.id === "kill").why, "no step is running");
  assert.deepEqual(H.runnerButtons(null), []);
});

test("hub action body, results and token paste", () => {
  assert.deepEqual(H.actionBody("b1", "p-1", "kill", { step: "S004", mode: "retry" }, "S004"),
    { h: "b1", p: "p-1", verb: "kill", args: { step: "S004", mode: "retry" }, confirm: "S004" });
  assert.deepEqual(H.actionBody("b1", "p-1", "stop"), { h: "b1", p: "p-1", verb: "stop", args: {} });
  assert.deepEqual(H.actionResult("Stop", { status: 200, ok: true, data: { ok: true, status: 200, result: { ok: true, output: "stop flag set" } } }),
    { ok: true, text: "✓ Stop: stop flag set" });
  assert.deepEqual(H.actionResult("Pause", { status: 202, ok: true, data: { ok: true, status: 202, result: {} } }),
    { ok: true, text: "✓ Pause: accepted; the remote runner applies it between attempts" });
  assert.deepEqual(H.actionResult("Pause", { status: 403, ok: false, data: { ok: false, error: "pause needs full" } }),
    { ok: false, text: "✗ Pause refused: pause needs full" });
  assert.deepEqual(H.actionResult("Stop", { status: 0, ok: false, data: {} }), { ok: false, text: "✗ Stop refused: HTTP 0" });
  assert.equal(H.tokenFrom("  abc123  "), "abc123");
  assert.equal(H.tokenFrom("http://127.0.0.1:8799/#token=xyz&h=b"), "xyz");
  assert.equal(H.tokenFrom(""), "");
});

test("chart rows: host order kept, platforms by name, stale hosts marked", () => {
  const rows = H.chartRows([
    { name: "local", label: "this machine", ok: true, platforms: [{ id: "z-1", name: "zeta", done: 1, total: 4, runner: true }, { id: "a-1", name: "alpha", done: 0, total: 0 }] },
    { name: "b1", ok: false, platforms: [{ id: "q-1", name: "q", done: 9, total: 3 }] },
    { name: "b2", ok: true, platforms: null },
  ]);
  assert.deepEqual(rows.map((r) => [r.host, r.name, r.frac, r.stale]), [
    ["this machine", "alpha", 0, false], ["this machine", "zeta", 0.25, false], ["b1", "q", 1, true]]);
  assert.equal(rows[1].runner, true);
  assert.deepEqual(H.chartRows(null), []);
});

test("chart rows leave out unmonitored projects (OWNER-UX § 6c.2 D, 4.4 S022)", () => {
  const rows = H.chartRows([{ name: "local", ok: true, platforms: [{ id: "a-1", name: "alpha", done: 1, total: 2 },
    { id: "b-1", name: "beta", monitored: false }] }, { name: "r", ok: true, platforms: [{ id: "c-1", name: "c", monitored: false }] }]);
  assert.deepEqual(rows.map((r) => r.id), ["a-1"]);
});

test("hash round trip and junk", () => {
  assert.deepEqual(H.parseHash(H.makeHash("build box", "p-1&x")), { h: "build box", p: "p-1&x" });
  assert.equal(H.parseHash(""), null);
  assert.equal(H.parseHash("#h=a"), null);
  assert.equal(H.parseHash("#h=%E0%A4%A&p=x"), null);
});

test("pace and steps", () => {
  assert.equal(H.pace(1.25), "1.25× (25% faster)");
  assert.equal(H.pace(0.6), "0.60× (40% slower)");
  assert.equal(H.pace(null), "–");
  const rows = H.stepRows({ step_fields: ["id", "state"], programs: [{ key: "k", phases: [{ name: "T1", steps: [["S001", "done"], ["S002", "todo"]] }] }] });
  assert.deepEqual(rows.map((r) => [r.step.id, r.step.state, r.phase.name]), [["S001", "done", "T1"], ["S002", "todo", "T1"]]);
});

test("full verbs only on full hosts (S037b, FEATURES § 12.7)", () => {
  assert.deepEqual(H.FULL_VERBS.slice(0, 3), ["control", "save-defaults", "note"]);
  assert.equal(H.verbAllowed("off", "stop"), false);
  assert.equal(H.verbAllowed("actions", "stop"), true);
  assert.equal(H.verbAllowed("actions", "control"), false);
  assert.equal(H.verbAllowed("actions", "append-step"), false);
  assert.equal(H.verbAllowed("full", "append-step"), true);
  assert.equal(H.verbAllowed("full", "schedule-add"), true);
  assert.equal(H.verbAllowed("full", "rm -rf"), false);
  assert.equal(H.verbAllowed(null, "stop"), false);
});

test("settings rows of one group, with sources (S037b)", () => {
  const view = {
    catalogue: [{ key: "SOFT_LIMIT", group: "Time", type: "duration", default: "15m", applies: "attempt start" },
                { key: "MAX_ITERATIONS", group: "Time", type: "int", default: "0" },
                { key: "LOOPSTER_SANDBOX", group: "Safety", type: "enum", choices: ["off", "on"], default: "off" },
                { key: "STALL_LIMIT", group: "Retries", type: "int", default: "3" }, null],
    values: { SOFT_LIMIT: { value: "20m", source: "overlay" } }
  };
  const fk = (cat, g) => cat.filter((k) => k && k.group === g && k.key !== "MAX_ITERATIONS");
  assert.deepEqual(H.settingGroups(view), ["Time", "Safety", "Retries"]);
  assert.deepEqual(H.settingRows(view, "Time", fk), [{ key: "SOFT_LIMIT", value: "20m", source: "overlay", def: "15m",
    type: "duration", choices: [], applies: "attempt start", changed: true }]);
  const r = H.settingRows(view, "Safety", fk)[0];
  assert.equal(r.value, "off"); assert.equal(r.source, "default"); assert.equal(r.changed, false);
  assert.deepEqual(r.choices, ["off", "on"]);
  assert.deepEqual(H.settingRows({}, "Time", fk), []);
  assert.deepEqual(H.settingGroups(null), []);
});

test("queue, request and override rows (S037b)", () => {
  const q = H.queueRows({ queue: { queued: ["01-alpha.md", "02-beta.md"], held: ["03-gamma.md"], removed: ["04-old.md"] } });
  assert.deepEqual(q.map((x) => [x.entry, x.slug, x.state]), [["01-alpha.md", "alpha", "queued"], ["02-beta.md", "beta", "queued"],
    ["03-gamma.md", "gamma", "held"], ["04-old.md", "old", "removed"]]);
  assert.deepEqual(q[0].order_down, ["02-beta.md", "01-alpha.md"]);
  assert.equal(q[0].order_up, null);
  assert.deepEqual(q[1].order_up, ["02-beta.md", "01-alpha.md"]);
  assert.equal(q[1].order_down, null);
  assert.deepEqual(q.map((x) => x.acts), [["queue-hold", "queue-remove"], ["queue-hold", "queue-remove"],
    ["queue-release", "queue-remove"], ["queue-restore"]]);
  assert.deepEqual(H.queueRows({}), []);
  const rq = H.requestRows({ requests: { pending: [{ id: "r1", action: "note", args: { step: "S002", text: "hello" }, waiting: "runner active" }, "junk"],
    failed: [{ action: "defer", args: { step: "S003" }, reason: "unknown step" }] } });
  assert.deepEqual(rq.pending, [{ id: "r1", action: "note", text: "step=S002 “hello”", waiting: "runner active" }]);
  assert.deepEqual(rq.failed, [{ action: "defer", text: "step=S003", reason: "unknown step" }]);
  assert.deepEqual(H.overrideRows({ overrides: { prog: { S002: "opus-high", T2: "sonnet-high" } } }),
    [{ program: "prog", target: "S002", rung: "opus-high" }, { program: "prog", target: "T2", rung: "sonnet-high" }]);
  assert.deepEqual(H.overrideRows({ overrides: null }), []);
});

test("append-step line from the form (S037b)", () => {
  assert.deepEqual(H.appendLine({ rung: "sonnet-high", est: "12", tok: "1.5M", text: " Fix  the thing ", verify: "make test" }),
    { line: "{rung:sonnet-high est:12m tok:1.5M} Fix the thing. Verify: make test" });
  assert.deepEqual(H.appendLine({ rung: "sonnet-high", est: "12m", tok: "1M", text: "Done.", verify: "true" }),
    { line: "{rung:sonnet-high est:12m tok:1M} Done. Verify: true" });
  assert.match(H.appendLine({ rung: "sonnet-high", est: "", tok: "1M", text: "x", verify: "y" }).error, /fill in/);
  assert.match(H.appendLine({ rung: "sonnet-high", est: "ten", tok: "1M", text: "x", verify: "y" }).error, /whole minutes/);
  assert.match(H.appendLine({ rung: "", est: "5", tok: "1M", text: "x", verify: "y" }).error, /rung/);
});

test("program editor routes become hub verbs (S037c)", () => {
  assert.deepEqual(H.editorVerb("GET", "/api/templates"), { verb: "templates", args: {} });
  assert.deepEqual(H.editorVerb("GET", "/api/drafts?p=x"), { verb: "drafts", args: {} });
  assert.deepEqual(H.editorVerb("GET", "/api/draft?p=x&d=ab12"), { verb: "draft-get", args: { d: "ab12" } });
  assert.deepEqual(H.editorVerb("GET", "/api/draft/base?p=x&base=queued%3A01-a.md"), { verb: "draft-base", args: { base: "queued:01-a.md" } });
  assert.deepEqual(H.editorVerb("GET", "/api/template?name=feature"), { verb: "template", args: { name: "feature" } });
  assert.equal(H.editorVerb("GET", "/api/controls?p=x"), null); // never the hub machine's own routes
  const d = { id: "", sections: [] };
  assert.deepEqual(H.editorVerb("POST", "/api/draft/check", { p: "x", draft: d }), { verb: "draft-check", args: { draft: d } });
  assert.deepEqual(H.editorVerb("POST", "/api/draft", { p: "x", op: "save", draft: d, rev: 2 }), { verb: "draft-save", args: { draft: d, rev: 2 } });
  assert.deepEqual(H.editorVerb("POST", "/api/draft", { p: "x", op: "delete", d: "ab", rev: 3 }), { verb: "draft-delete", args: { d: "ab", rev: 3 } });
  assert.equal(H.editorVerb("POST", "/api/draft", { p: "x", op: "other" }), null);
  assert.deepEqual(H.editorVerb("POST", "/api/draft/submit", { p: "x", d: "ab", rev: 1, target: "queue" }),
    { verb: "draft-submit", args: { d: "ab", rev: 1, target: "queue" } });
  assert.deepEqual(H.editorVerb("POST", "/api/whatif", { p: "x", values: {} }), { verb: "whatif", args: { values: {} } });
  ["drafts", "draft-get", "draft-base", "templates", "template", "draft-save", "draft-check", "draft-delete", "draft-submit", "undo-plan", "whatif"]
    .forEach((v) => { assert.ok(H.verbAllowed("full", v), v); assert.ok(!H.verbAllowed("actions", v), v); });
});

test("hub answers look like the local routes to the editor (S037c)", () => {
  assert.deepEqual(H.editorAnswer({ status: 200, ok: true, data: { ok: true, host: "g", status: 201, result: { id: "ab", rev: 1 } } }),
    { status: 201, ok: true, data: { id: "ab", rev: 1 } });
  assert.deepEqual(H.editorAnswer({ status: 409, ok: false, data: { ok: false, error: "rev" } }),
    { status: 409, ok: false, data: { ok: false, error: "rev" } });
  const cut = H.editorAnswer({ status: 200, ok: true, data: { ok: true, status: 200, result: { ok: true, result: "done", cut: true } } });
  assert.equal(cut.ok, false);
  assert.match(cut.data.error, /too large/);
});

test("editor bases of a host's project (S037c)", () => {
  const view = { queue: { queued: ["01-a.md", "02-b.md"], held: ["03-c.md"], removed: ["04-d.md"] } };
  assert.deepEqual(H.editorBases(view).map((b) => b.base), ["new", "running", "queued:01-a.md", "queued:02-b.md", "queued:03-c.md"]);
  assert.deepEqual(H.editorBases({}).map((b) => b.base), ["new", "running"]);
});

test("problem badges on host cards and the drill-down problems, read only (FEATURES § 14.10, S020)", () => {
  assert.equal(H.problemBadge({ id: "a" }), null); // a 4.1 remote sends no count: nothing, not 0
  assert.equal(H.problemBadge({ problems: 0, problems_red: 0 }), null);
  assert.deepEqual(H.problemBadge({ problems: 3, problems_red: 1 }), { text: "3 problems", cls: "pb-badge pb-red" });
  assert.deepEqual(H.problemBadge({ problems: 1, problems_red: 0 }), { text: "1 problem", cls: "pb-badge pb-amber" });
  assert.equal(H.hostProblems([{ id: "a" }, { id: "b" }]), null);
  assert.deepEqual(H.hostProblems([{ problems: 2, problems_red: 0 }, { id: "old" }, { problems: 1, problems_red: 1 }]), { problems: 3, problems_red: 1 });
  assert.deepEqual(H.problemRows(null), { rows: [], note: "" });
  assert.deepEqual(H.problemRows({ problems: { unsupported: "kit older than 4.2", items: [] } }), { rows: [], note: "problems need kit 4.2" });
  const snap = { problems: { counts: { red: 1, amber: 1, info: 0 }, items: [
    { id: "blocked:S003", kind: "blocked", label: "Blocked", severity: "red", step: "S003", since: 100, reason: "<img src=x onerror=alert(1)>",
      now: "runs S005 meanwhile", next_check: 400, held_up: ["S004", "S006"], actions: ["retry-now", "resolve", "skip"] },
    { id: "deferred:S007", kind: "deferred", label: "Deferred", severity: "amber", step: "S007", since: 50, reason: "stuck", now: "", next_check: null, held_up: ["S008"], actions: [] }] } };
  const r = H.problemRows(snap);
  assert.equal(r.rows.length, 2);
  assert.equal(r.rows[0].reason, "<img src=x onerror=alert(1)>"); // text, rendered with textContent
  assert.equal(r.rows[0].cls, "pb-badge pb-red");
  assert.deepEqual(r.rows[0].held_up, ["S004", "S006"]);
  assert.ok(!("actions" in r.rows[0])); // no hub verbs for the problem actions in 4.2
  assert.deepEqual(H.problemLabels(snap), { S003: ["blocked"], S004: ["held up by S003"], S006: ["held up by S003"], S007: ["deferred"], S008: ["held up by S007"] });
  // 4.7 S005 (OWNER-UX § 6d.1): a step set aside until the owner acts carries "owner action" in the hub tree too
  const oa = { problems: { items: [{ id: "blocked:S010", kind: "blocked", label: "Blocked", severity: "red", step: "S010", since: 1,
    reason: "owner:install bwrap", reason_source: "owner action", now: "", next_check: null, held_up: ["S011"], actions: [] }] } };
  assert.deepEqual(H.problemLabels(oa), { S010: ["blocked", "owner action"], S011: ["held up by S010"] });
  // 4.7 S006 (OWNER-UX § 6d.2): unmet `needs:` prerequisites carry "needs"
  const nd = { problems: { items: [{ id: "blocked:S012", kind: "blocked", label: "Blocked", severity: "red", step: "S012", since: 1,
    reason: "needs:bwrap: bwrap not found on PATH", reason_source: "needs", now: "", next_check: 5, held_up: [], actions: [] }] } };
  assert.deepEqual(H.problemLabels(nd), { S012: ["blocked", "needs"] });
  assert.ok(!H.FULL_VERBS.includes("retry-now") && !H.FULL_VERBS.includes("resolve") && !H.FULL_VERBS.includes("skip"));
});
