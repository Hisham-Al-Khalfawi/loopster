/* Chat box (4.1 S040, FEATURES § 12.8): a panel for the selected project on the local page. A target picker
   (a note under a pending loop step, exited background sessions, this project's cloud sessions, and terminal
   sessions through the preview channel only while it is on), the sent messages and the sessions' replies.
   Reads GET /api/chat?p= (token-only: the log holds message text) and sends POST /api/chat through app.js's
   post() (token header, 401 forgets the token). app.js forwards the `/events` `chat` event (no text) as the
   document event "loopster:chat" and a token change as "loopster:token"; the panel then reads /api/chat again.
   Message text, labels and replies are untrusted: textContent only; the one link is a checked claude.ai/code one.
   Plain script, no library, no build step. Browser: window.LoopChat; Node tests: module.exports.
   Tests: tests/chat.test.mjs, tests/test_chat_web.py. */
(function (root, factory) {
  var api = factory(root && root.document ? root : null);
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root && root.document) root.LoopChat = api;
})(typeof window !== "undefined" ? window : this, function (win) {
  "use strict";
  var ORDER = ["note", "bg", "cloud", "channel"];
  var GROUP = { note: "Step notes", bg: "Background sessions", cloud: "Cloud sessions",
    channel: "Terminal sessions (preview)" };
  var NOTE_MAX = 1000, MSG_MAX = 4000;
  var CONTROL = /[\x00-\x08\x0b-\x1f\x7f]/;
  var STARTS = { bg: "/!-", channel: "/!-", cloud: "/!" };
  var LINK_RE = /^https:\/\/claude\.ai\/code\/[A-Za-z0-9_-]{1,200}$/;

  // ---------- pure helpers (Node tests) ----------
  function str(v) { return typeof v === "string" ? v : v === null || v === undefined ? "" : String(v); }
  function num(v) { return typeof v === "number" && isFinite(v); }
  function kindOf(target) {
    var k = str(target).split(":")[0];
    return ORDER.indexOf(k) >= 0 ? k : "";
  }
  function valid(t) { return !!t && typeof t.target === "string" && ORDER.indexOf(t.kind) >= 0; }
  function groups(targets) { // [{kind, label, items}] in a fixed order, empty groups left out
    var list = Array.isArray(targets) ? targets.filter(valid) : [];
    return ORDER.map(function (k) {
      return { kind: k, label: GROUP[k], items: list.filter(function (t) { return t.kind === k; }) };
    }).filter(function (g) { return g.items.length; });
  }
  function pick(targets, current) { // a choice still offered, else the default, else the first
    var list = Array.isArray(targets) ? targets.filter(valid) : [];
    if (current && list.some(function (t) { return t.target === current; })) return current;
    var d = list.filter(function (t) { return t.default; })[0] || list[0];
    return d ? d.target : "";
  }
  function checkText(text, kind) { // the server's own limits (engine/chat.py check_text), null = fine
    text = str(text);
    if (!text.trim()) return "the message is empty";
    var limit = kind === "note" ? NOTE_MAX : MSG_MAX;
    if (text.length > limit) return "the message is longer than " + limit + " characters";
    if (CONTROL.test(text)) return "the message holds a control character (only newline and tab are allowed)";
    if (kind === "note" && (text.trim().indexOf("\n") >= 0 || text.indexOf("\r") >= 0)) return "a step note is one line";
    var s = STARTS[kind] || "", first = text.replace(/^\s+/, "").charAt(0);
    if (s && first && s.indexOf(first) >= 0) {
      return "the message may not start with " + s.split("").map(function (c) { return "'" + c + "'"; }).join(" or ");
    }
    return null;
  }
  function hint(kind, data, running, machine) { // what the user should know about the picked target
    data = data || {};
    var h = "";
    if (kind === "note") h = running ? str(data.note_running) : "The note reaches the step's next attempt.";
    else if (kind === "bg") h = str(data.cmdline);
    else if (kind === "cloud") h = "Sent to the cloud session on claude.ai; its answer shows there, not here.";
    else if (kind === "channel") h = "Preview: the terminal session gets the message at its next poll and may reply here.";
    return h && machine ? "On " + machine + ": " + h : h; // another machine's notes are that machine's (4.12 S010f)
  }
  function rows(log, targets) { // the log as display rows, oldest first; junk entries dropped
    var names = {};
    (Array.isArray(targets) ? targets : []).forEach(function (t) { if (valid(t)) names[t.target] = str(t.label); });
    return (Array.isArray(log) ? log : []).filter(function (e) {
      return e && typeof e.target === "string" && typeof e.text === "string";
    }).map(function (e) {
      var session = e.from === "session", result = str(e.result);
      return { from: session ? "session" : "user", time: num(e.time) ? e.time : null,
        who: session ? (names[e.target] || "terminal session") : str(e.actor) || "you",
        to: names[e.target] || e.target, text: e.text, result: result, failed: /^failed\b/.test(result) };
    });
  }
  function path(pid) { return "/api/chat?p=" + encodeURIComponent(str(pid)); }
  // 4.12 S010f (HUB-REMOTE.md § 5.3): a project on another machine. `m` is the machine's picker row
  // ({h, name, level, remoteApi}) or null for this machine; LR is LoopRemote.
  var REFRESH_MS = 10000; // no event stream from another machine: the log is read again every 10 s while shown
  function remoteRow(m) { return !!(m && m.h && m.h !== "local"); }
  function readUrl(pid, m, LR) {
    if (!remoteRow(m) || !LR) return path(pid);
    return LR.read(path(pid), { h: m.h, p: pid }).url || path(pid);
  }
  function sendBody(pid, target, text) { return { p: pid, target: target, text: text }; }
  function locks(m, LR) { // the lock line for reading and for sending, null = allowed
    if (!remoteRow(m) || !LR) return { view: null, send: null };
    var name = str(m.name || m.h);
    return { view: LR.lockText("chatView", m.level, m.remoteApi, name), send: LR.lockText("chatSend", m.level, m.remoteApi, name) };
  }
  function errText(r) {
    var d = (r && r.data) || {};
    if (!r || !r.status) return d.error || "network error";
    if (d.error) return str(d.error) + " (HTTP " + r.status + ")";
    return str(d.result) || "HTTP " + r.status;
  }
  function p2(n) { return (n < 10 ? "0" : "") + n; }
  function when(ts) { // the viewer's own zone
    if (!num(ts)) return "–";
    var d = new Date(ts * 1000);
    return p2(d.getMonth() + 1) + "-" + p2(d.getDate()) + " " + p2(d.getHours()) + ":" + p2(d.getMinutes());
  }

  var api = { groups: groups, pick: pick, kindOf: kindOf, checkText: checkText, hint: hint, rows: rows, path: path,
    errText: errText, when: when, GROUP: GROUP, REFRESH_MS: REFRESH_MS, readUrl: readUrl, sendBody: sendBody, locks: locks };
  if (!win) return api;

  // ---------- the panel ----------
  var doc = win.document;
  var P = { ctx: null, pid: null, data: null, error: null, target: "", text: "", msg: null, busy: false,
    loading: false, again: false, timer: null };
  function $(id) { return doc.getElementById(id); }
  function el(tag, cls, text) {
    var n = doc.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }
  function ctx(name) { var c = P.ctx || {}; return typeof c[name] === "function" ? c[name] : null; }
  function token() { var f = ctx("token"); return f ? f() || "" : ""; }
  function readOnly() { var f = ctx("readOnly"); return f ? !!f() : false; }
  function running() { var f = ctx("running"); return f ? !!f() : false; }
  function fmt(ts) { var f = ctx("when"); return f ? f(ts) : when(ts); }
  function machine() { var f = ctx("remote"); var m = f ? f() : null; return remoteRow(m) ? m : null; }
  function lockOf() { return locks(machine(), win.LoopRemote || null); }
  function shown() { var box = $("chat"); return !!(box && box.getClientRects().length) && doc.visibilityState !== "hidden"; }
  function tick() { if (P.pid && machine() && shown()) load(); }

  function load() {
    var pid = P.pid, t = token();
    if (!pid || !t) { P.data = null; P.error = null; render(); return; }
    if (P.loading) { P.again = true; return; }
    P.loading = true; P.again = false;
    var get = ctx("get"), m = machine(), req;
    if (m && lockOf().view) { P.loading = false; render(); return; }
    if (m && get) { // another machine: app.js tokenFetch sends it through the hub (/api/hub/get)
      req = get(path(pid)).then(function (r) {
        if (!r.ok) throw new Error(errText(r));
        return r.data || {};
      });
    } else req = win.fetch(path(pid), { headers: { "Accept": "application/json", "X-Loop-Token": t }, credentials: "same-origin" })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (d) {
          if (!r.ok) throw new Error(errText({ status: r.status, data: d }));
          return d;
        });
      });
    req
      .then(function (d) { if (pid === P.pid) { P.data = d; P.error = null; P.target = pick(d.targets, P.target); } },
        function (e) { if (pid === P.pid) { P.data = null; P.error = e.message || "unavailable"; } })
      .then(function () { P.loading = false; render(); if (P.again) load(); });
  }
  function schedule() { win.clearTimeout(P.timer); P.timer = win.setTimeout(load, 300); }

  function send() {
    var post = ctx("post"), kind = kindOf(P.target), why = checkText(P.text, kind);
    if (P.busy || !post) return;
    if (!P.target) { P.msg = { ok: false, text: "✗ Pick a target first" }; render(); return; }
    if (why) { P.msg = { ok: false, text: "✗ " + why }; render(); return; }
    var lk = lockOf().send;
    if (lk) { P.msg = { ok: false, text: "✗ " + lk }; render(); return; }
    var pid = P.pid, target = P.target, text = P.text;
    P.busy = true; P.msg = { ok: true, text: "Sending…" }; render();
    post("/api/chat", sendBody(pid, target, text)).then(function (r) {
      if (pid !== P.pid) return;
      P.busy = false;
      if (r.ok) {
        var d = r.data || {};
        P.text = "";
        P.msg = { ok: true, text: "✓ " + (str(d.result) || "sent") + (d.copy ? " · Claude Code started a copy: " + str(d.copy) : "") };
      } else P.msg = { ok: false, text: "✗ Not sent: " + errText(r) };
      render(); load();
    });
  }

  function renderPicker(box, d) {
    var lb = el("label", "chat-lbl"), sel = el("select", "chat-target");
    sel.id = "chat-target";
    lb.appendChild(el("span", "lbl", "To ")); lb.appendChild(sel);
    groups(d.targets).forEach(function (g) {
      var og = el("optgroup"); og.label = g.label;
      g.items.forEach(function (t) {
        var o = el("option", null, str(t.label) || t.target); o.value = t.target;
        if (t.target === P.target) o.selected = true;
        og.appendChild(o);
      });
      sel.appendChild(og);
    });
    sel.disabled = P.busy;
    sel.addEventListener("change", function () { P.target = sel.value; P.msg = null; render(); });
    box.appendChild(lb);
    var cur = (d.targets || []).filter(function (t) { return t && t.target === P.target; })[0];
    if (cur && typeof cur.link === "string" && LINK_RE.test(cur.link)) {
      var a = el("a", "chip chat-link", "Open on claude.ai"); a.href = cur.link; a.target = "_blank"; a.rel = "noopener noreferrer";
      box.appendChild(a);
    }
    var mc = machine(), h = hint(kindOf(P.target), d, running() && !!(cur && cur.default), mc ? str(mc.name || mc.h) : ""); // the default note = the next or running step
    if (h) box.appendChild(el("p", "muted small chat-hint", h));
    if (!d.channel) box.appendChild(el("p", "muted small chat-hint", mc
      ? "Terminal sessions are not offered: the preview channel is off on " + str(mc.name || mc.h) + ". Only someone on that machine can turn it on."
      : "Terminal sessions are not offered: the preview channel is off (⚙ Settings › Machine)."));
  }
  function renderForm(box) {
    var f = el("form", "chat-form"), ta = el("textarea", "chat-text"), kind = kindOf(P.target);
    ta.id = "chat-text"; ta.rows = 3; ta.value = P.text;
    ta.maxLength = kind === "note" ? NOTE_MAX : MSG_MAX;
    ta.setAttribute("aria-label", "Message");
    ta.placeholder = kind === "note" ? "One line, up to 1000 characters" : "Up to 4000 characters";
    var count = el("span", "muted small chat-count", P.text.length + " / " + ta.maxLength);
    ta.addEventListener("input", function () { P.text = ta.value; count.textContent = P.text.length + " / " + ta.maxLength; });
    ta.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); send(); }
    });
    var b = el("button", "chip on", P.busy ? "Sending…" : "Send"); b.type = "submit"; b.id = "chat-send";
    b.disabled = P.busy || !P.target;
    ta.disabled = P.busy;
    f.addEventListener("submit", function (ev) { ev.preventDefault(); send(); });
    f.appendChild(ta);
    var row = el("div", "ctl-btns"); row.appendChild(b); row.appendChild(count); f.appendChild(row);
    box.appendChild(f);
    if (P.msg) {
      var m = el("p", "ctl-res chat-res " + (P.msg.ok ? "st-ok" : "st-bad"), P.msg.text);
      m.setAttribute("role", "status"); box.appendChild(m);
    }
  }
  function renderLog(box, d) {
    var list = rows(d.log, d.targets);
    if (!list.length) { box.appendChild(el("p", "muted chat-empty", "No messages yet.")); return; }
    var ol = el("ol", "chat-log");
    ol.id = "chat-log";
    list.forEach(function (r) {
      var li = el("li", "chat-row chat-" + r.from + (r.failed ? " chat-failed" : ""));
      var head = el("div", "chat-head muted small");
      head.appendChild(el("span", "chat-time", fmt(r.time)));
      head.appendChild(el("span", "chat-who", " " + r.who + (r.from === "user" ? " → " + r.to : "")));
      li.appendChild(head);
      li.appendChild(el("div", "chat-msg", r.text));
      if (r.result) li.appendChild(el("div", "chat-result small " + (r.failed ? "st-bad" : "muted"), r.result));
      ol.appendChild(li);
    });
    box.appendChild(ol);
  }
  function render() {
    var box = $("chat"); if (!box) return;
    var ae = doc.activeElement, keep = ae && box.contains(ae) ? ae.id : null, caret = null;
    try { caret = keep === "chat-text" ? [ae.selectionStart, ae.selectionEnd] : null; } catch (e) { caret = null; }
    var logBox = $("chat-log"), stick = !logBox || logBox.scrollTop + logBox.clientHeight >= logBox.scrollHeight - 4;
    while (box.firstChild) box.removeChild(box.firstChild);
    box.appendChild(el("h2", "card-title", "Chat"));
    if (!P.pid) { box.appendChild(el("p", "muted", "Pick a project.")); return; }
    if (!token()) {
      box.appendChild(el("p", "muted", "Unlock with the write token to read and send chat messages (the chat log holds message text)."));
      return;
    }
    var lk = lockOf();
    if (lk.view) { box.appendChild(el("p", "card-sub remote-lock", "🔒 Chat: " + lk.view)); return; }
    if (P.error) { box.appendChild(el("p", "ctl-err", "⚠ Chat unavailable: " + P.error)); return; }
    var d = P.data;
    if (!d) { box.appendChild(el("p", "muted", "Loading chat…")); return; }
    if (readOnly()) box.appendChild(el("p", "muted", "Server is read-only: messages can be read, not sent."));
    else if (lk.send) box.appendChild(el("p", "card-sub remote-lock", "🔒 Sending messages: " + lk.send));
    else if (!(d.targets || []).length) box.appendChild(el("p", "muted", "Nothing can take a message now: no pending step, exited background session, cloud session or terminal session."));
    else { renderPicker(box, d); renderForm(box); }
    renderLog(box, d);
    var nl = $("chat-log"); if (nl && stick) nl.scrollTop = nl.scrollHeight;
    if (keep && $(keep)) {
      var n = $(keep); n.focus();
      if (caret) { try { n.setSelectionRange(caret[0], caret[1]); } catch (e) { /* not a text field */ } }
    }
  }

  api.attach = function (c) { // app.js: {pid, token, post, readOnly, running, when, remote, get}
    P.ctx = c || {};
    win.setInterval(tick, REFRESH_MS); // 4.12 S010f: another machine's project sends no `chat` event
    doc.addEventListener("loopster:chat", schedule);
    doc.addEventListener("loopster:token", function () { P.msg = null; schedule(); render(); });
    api.project(ctx("pid") ? ctx("pid")() : null);
  };
  api.project = function (pid) { // a project switch: nothing typed or picked for the old project survives
    P.pid = pid || null; P.data = null; P.error = null; P.target = ""; P.text = ""; P.msg = null; P.busy = false;
    render(); load();
  };
  api.refresh = schedule;
  return api;
});
