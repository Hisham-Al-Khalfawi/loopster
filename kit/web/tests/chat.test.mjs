// Pure-function tests for kit/web/chat.js (4.1 S040, FEATURES § 12.8): target groups and the default pick, the
// text limits the server also checks, hints per target kind, log rows (user and session) and error text.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const C = require("../chat.js");

const T = [
  { target: "note:S002", kind: "note", label: "note under S002", default: true },
  { target: "note:S003", kind: "note", label: "note under S003" },
  { target: "channel:0123456789abcdef", kind: "channel", label: "terminal session in proj (process 9)" },
  { target: "cloud:session_01AB", kind: "cloud", label: "cloud session Fix", link: "https://claude.ai/code/session_01AB" },
  { target: "bg:11111111-2222-3333-4444-555555555555", kind: "bg", label: "background session nightly" },
];

test("groups: fixed order, empty groups skipped, unknown kinds dropped", () => {
  const g = C.groups(T.concat([{ target: "x:1", kind: "mail", label: "x" }, null]));
  assert.deepEqual(g.map((x) => [x.kind, x.label, x.items.length]), [
    ["note", "Step notes", 2], ["bg", "Background sessions", 1], ["cloud", "Cloud sessions", 1],
    ["channel", "Terminal sessions (preview)", 1]]);
  assert.deepEqual(C.groups([]), []);
  assert.deepEqual(C.groups(null), []);
});

test("pick: keeps a still-offered choice, else the default, else the first", () => {
  assert.equal(C.pick(T, "cloud:session_01AB"), "cloud:session_01AB");
  assert.equal(C.pick(T, "bg:gone"), "note:S002");
  assert.equal(C.pick(T.slice(2), ""), "channel:0123456789abcdef");
  assert.equal(C.pick([], "note:S002"), "");
});

test("kindOf", () => {
  assert.equal(C.kindOf("note:S1"), "note");
  assert.equal(C.kindOf("note"), "note");
  assert.equal(C.kindOf("channel:ab"), "channel");
  assert.equal(C.kindOf(""), "");
  assert.equal(C.kindOf("mail:x"), "");
});

test("checkText mirrors the server limits", () => {
  assert.equal(C.checkText("hello", "note"), null);
  assert.match(C.checkText("   ", "note"), /empty/);
  assert.match(C.checkText("x".repeat(1001), "note"), /1000/);
  assert.equal(C.checkText("x".repeat(1001), "bg"), null);
  assert.match(C.checkText("x".repeat(4001), "cloud"), /4000/);
  assert.match(C.checkText("a\nb", "note"), /one line/);
  assert.equal(C.checkText("a\nb\tc", "channel"), null);
  assert.match(C.checkText("a\u0007b", "cloud"), /control character/);
  assert.match(C.checkText("/clear", "bg"), /may not start with '\/' or '!' or '-'/);
  assert.match(C.checkText("  -x", "channel"), /may not start/);
  assert.equal(C.checkText("-x", "cloud"), null);
  assert.match(C.checkText("!ls", "cloud"), /may not start with '\/' or '!'$/);
  assert.equal(C.checkText("/x", "note"), null);
});

test("hint per kind", () => {
  const d = { note_running: "A note under the running step reaches only its next attempt.", cmdline: "A background-session message travels on the command line." };
  assert.equal(C.hint("note", d, true), d.note_running);
  assert.equal(C.hint("note", d, false), "The note reaches the step's next attempt.");
  assert.equal(C.hint("bg", d), d.cmdline);
  assert.match(C.hint("channel", d), /preview/i);
  assert.match(C.hint("cloud", d), /cloud session/);
  assert.equal(C.hint("", d), "");
});

test("rows: who, failed sends, session replies, junk dropped", () => {
  const log = [
    { time: 100, actor: "web:abc123", target: "note:S002", text: "use the new API", result: "applied", from: "user" },
    { time: 101, actor: "web:abc123", target: "bg:1111", text: "go", result: "failed: exit 1", from: "user" },
    { time: 102, actor: "session", target: "channel:0123456789abcdef", text: "done <b>x</b>", result: "", from: "session" },
    { time: "x", target: 5 }, null,
  ];
  const r = C.rows(log, T);
  assert.equal(r.length, 3);
  assert.deepEqual(r.map((x) => [x.from, x.who, x.failed]), [["user", "web:abc123", false], ["user", "web:abc123", true], ["session", "terminal session in proj (process 9)", false]]);
  assert.equal(r[0].to, "note under S002");
  assert.equal(r[1].to, "bg:1111");
  assert.equal(r[2].text, "done <b>x</b>");
  assert.equal(r[0].time, 100);
});

test("path and error text", () => {
  assert.equal(C.path("a b"), "/api/chat?p=a%20b");
  assert.equal(C.errText({ status: 403, data: { error: "forbidden" } }), "forbidden (HTTP 403)");
  assert.equal(C.errText({ status: 0, data: {} }), "network error");
  assert.equal(C.errText({ status: 200, data: { ok: false, result: "exit 1" } }), "exit 1");
});

// 4.12 S010f (HUB-REMOTE.md § 5.3): the chat box of a project on another machine, through the bridge.
const R = require("../remote.js");
const M = { h: "build1", name: "build1", level: "full", remoteApi: 2 };

test("remote: the log and targets are read through the hub; a local project's path is unchanged", () => {
  assert.equal(C.readUrl("proj", null, R), "/api/chat?p=proj");
  assert.equal(C.readUrl("proj", { h: "local" }, R), "/api/chat?p=proj");
  assert.equal(C.readUrl("proj", M, R), "/api/hub/get?h=build1&path=" + encodeURIComponent("/api/chat?p=proj"));
});

test("remote: a message is sent as the machine's chat-send with target and text only", () => {
  const b = C.sendBody("proj", "note:S002", "use the new API");
  assert.deepEqual(b, { p: "proj", target: "note:S002", text: "use the new API" });
  const w = R.write("/api/chat", b, { h: "build1", p: "proj" });
  assert.equal(w.url, "/api/hub/action");
  assert.deepEqual(w.body, { h: "build1", p: "proj", verb: "chat-send", args: { target: "note:S002", text: "use the new API" } });
  assert.equal(R.write("/api/chat", b, { h: "local" }).url, "/api/chat");
});

test("remote: reading needs 'See only', sending 'Full control', both Loopster 4.12", () => {
  assert.deepEqual(C.locks(null, R), { view: null, send: null });
  assert.deepEqual(C.locks(M, R), { view: null, send: null });
  const v = C.locks(Object.assign({}, M, { level: "view" }), R);
  assert.equal(v.view, null);
  assert.match(v.send, /^Needs 'Full control' on both sides\. On build1: `loopster policy set remote_control full`/);
  const off = C.locks(Object.assign({}, M, { level: "off" }), R);
  assert.match(off.view, /Needs 'See only' on both sides/);
  const old = C.locks(Object.assign({}, M, { remoteApi: 1 }), R);
  assert.match(old.view, /Needs Loopster 4\.12 on build1/);
  assert.deepEqual(C.locks(M, null), { view: null, send: null });
});

test("remote: the machine's own notes are shown, said to be that machine's", () => {
  const d = { note_running: "A note under the running step reaches only its next attempt.",
    cmdline: "A background-session message travels on the command line: your own processes can see it while claude runs." };
  assert.equal(C.hint("bg", d, false, "build1"), "On build1: " + d.cmdline);
  assert.equal(C.hint("note", d, true, "build1"), "On build1: " + d.note_running);
  assert.equal(C.hint("bg", d, false), d.cmdline);
  assert.equal(C.hint("", d, false, "build1"), "");
  assert.equal(C.REFRESH_MS, 10000);
});
