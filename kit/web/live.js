/* Loopster web dashboard: the Live screen (OWNER-UX § 6f.2, 4.5 S009f). Plain script, no library, no build step.
   A full-screen, terminal-style view of the running step session(s), watch-only: it only reads (GET /api/live,
   /api/live-follow; token with view.live) and has no input that reaches a step. Opened from the "Live" item of the
   left panel's Page group (the top bar holds only the brand, ☰ and the project selector, OWNER-UX § 6k.3) or with
   #live in the address; Esc or ✕ closes it.
   Follow mode: /api/live-follow says what runs; unpinned panes show the running steps the user ticked in the picker
   (default all) and move to the next step by themselves when one ends and the next starts, across programs too;
   between steps and during waits the screen says what the runner waits for. A pane pinned to a step stays on it
   (its final state once it ended) until unpinned. Layout: tabs, or a grid of 1, 2 or 4 panes. The picks, pins,
   layout and wrap are kept per browser (localStorage loopster.live).
   Shown only when the project's LOOPSTER_LIVE_VIEW is on (/api/platforms row `live_view`) and the View menu's
   "Live screen" is not "hidden"; "open" opens it by itself when a step starts running (once per step).
   A screen button on every step (S009g, stepButton/openStep, placed by app.js): a running step opens the screen
   pinned to it, live; a finished, failed, deferred or retried step opens history mode (GET /api/live-history):
   every attempt from its first line, a separator per attempt (rung, model, outcome, why), lazy pages as the user
   scrolls, a jump-to-attempt list, every output line as plain text (the browser's find sees it all); a step not
   started has the button disabled ("not started yet"); locked, the button says how to unlock.
   Pure helpers (lineOf, editDiff, fold, timerText, mergeLive, plan, visible, gridSize, waitText, statusText,
   parsePrefs, serializePrefs, togglePick, togglePin, hasLive, withLive, buttonShown, autoOpen, theme) are exported
   for the node tests. CSP rules: textContent only, no HTML strings, no style attribute.
   Browser: window.LoopLive. Node: module.exports. */
(function (root, factory) {
  var api = factory(root);
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.LoopLive = api;
})(typeof window !== "undefined" ? window : null, function (root) {
  "use strict";

  var FOLD = 20, LS_KEY = "loopster.live", POLL_MS = 1500, FOLLOW_MS = 2000, IDLE_FOLLOW_MS = 5000, MAX_GRID = 4;
  var EDIT_TOOLS = { Edit: 1, Write: 1, MultiEdit: 1, NotebookEdit: 1 };

  // ---------- pure helpers ----------
  function s(x) { return x === undefined || x === null ? "" : String(x); }
  function num(v) { return typeof v === "number" && isFinite(v); }
  function lines(t) { t = s(t); return t ? t.replace(/\n$/, "").split("\n") : []; }
  // text folded after N lines: {shown: [lines], hidden: count}
  function fold(text, n) {
    var ls = lines(text), k = num(n) || n === Infinity ? n : FOLD;
    return ls.length > k ? { shown: ls.slice(0, k), hidden: ls.length - k, all: ls } : { shown: ls, hidden: 0, all: ls };
  }
  // the coloured diff lines of an edit call (its `input` JSON; a cut input gives none): [{cls: add|del|meta, text}]
  function editDiff(e) {
    if (!e || !EDIT_TOOLS[e.tool] || e.cut) return [];
    var o = null; try { o = JSON.parse(s(e.input) || "null"); } catch (x) { o = null; }
    if (!o || typeof o !== "object") return [];
    var out = [], pair = function (a, b) {
      lines(a).forEach(function (l) { out.push({ cls: "del", text: "- " + l }); });
      lines(b).forEach(function (l) { out.push({ cls: "add", text: "+ " + l }); });
    };
    if (e.tool === "Edit") pair(o.old_string, o.new_string);
    else if (e.tool === "MultiEdit") (Array.isArray(o.edits) ? o.edits : []).forEach(function (x, i) {
      if (i) out.push({ cls: "meta", text: "…" });
      pair(x && x.old_string, x && x.new_string);
    });
    else if (e.tool === "Write") pair("", o.content);
    else if (e.tool === "NotebookEdit") pair("", o.new_source);
    return out;
  }
  // one screen block of a normalised event (engine/activity.py normalise):
  // {cls, text, body: [lines] (folded output), hidden, diff: [{cls, text}], todos: [{text, done, now}]}
  // opt.full (history mode): every output line, nothing folded, so the browser's find sees all of it
  function lineOf(e, opt) {
    e = e || {};
    var k = s(e.kind), sum = s(e.summary), st = s(e.status), out = { cls: "", text: sum || k, kind: k };
    if (k === "tool_call") {
      out.cls = "call"; out.text = "● " + s(e.tool) + "(" + s(e.target) + ")";
      out.diff = editDiff(e);
      if (e.running) out.cls += " running";
    } else if (k === "tool_result") {
      out.cls = st && st !== "ok" ? "bad" : "ok";
      var f = fold(e.text, opt && opt.full ? Infinity : FOLD);
      out.text = "└ " + (sum || s(e.tool) + " " + st);
      var one = f.all.length === 1 && out.text.slice(-f.all[0].length) === f.all[0]; // a one-line output already in the summary
      if (f.all.length && !one) { out.body = f.shown; out.hidden = f.hidden; out.all = f.all; }
      if (e.cut) out.cutNote = true;
    } else if (k === "message" || k === "partial") {
      out.cls = k === "partial" ? "msg partial" : "msg"; out.text = s(e.text) || sum;
    } else if (k === "thinking") { out.cls = "think"; out.text = "∴ " + (sum || "thinking"); }
    else if (k === "todo") {
      out.cls = "todo"; out.text = "☐ " + sum;
      out.todos = (Array.isArray(e.todos) ? e.todos : []).map(function (t) {
        var d = t && t.status === "completed", n = t && t.status === "in_progress";
        return { mark: d ? "☒" : n ? "▸" : "☐", text: s(t && t.content), done: d, now: n };
      });
    } else if (k === "error") { out.cls = "bad"; out.text = "✗ " + (sum || "error"); }
    else if (k === "end") { out.cls = st === "error" ? "bad" : "end"; out.text = "■ " + (sum || "session ended (" + (st || "ok") + ")"); }
    else if (k === "segment") { out.cls = "seg"; out.text = "── resumed ──"; }
    else if (k === "start" || k === "truncated") { out.cls = "seg"; out.text = sum || k; }
    return out;
  }
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  // elapsed seconds → "8s", "1m 05s", "1h 02m 03s"
  function timerText(secs) {
    if (!num(secs) || secs < 0) return "–";
    var t = Math.floor(secs), h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), x = t % 60;
    if (h) return h + "h " + pad(m) + "m " + pad(x) + "s";
    if (m) return m + "m " + pad(x) + "s";
    return x + "s";
  }
  // a poll answer merged into the shown events: the provisional partial event is dropped first (the answer's `next`
  // pointed at it, so the answer re-sends that index: the partial again, or the message that replaced it)
  function mergeLive(have, add) {
    var out = (have || []).filter(function (e) { return e && e.kind !== "partial"; });
    var top = out.length ? out[out.length - 1].i : -1;
    (add || []).forEach(function (e) { if (e && num(e.i) && e.i > top) { out.push(e); top = e.i; } });
    return out;
  }
  function keyOf(slug, step) { return s(slug) + "/" + s(step); }
  function splitKey(k) { k = s(k); var i = k.lastIndexOf("/"); return { slug: k.slice(0, i), step: k.slice(i + 1) }; }
  function uniq(a) {
    var seen = {}, out = [];
    (Array.isArray(a) ? a : []).forEach(function (x) { x = s(x); if (/^[^/]+\/[A-Za-z][A-Za-z0-9]{0,39}$/.test(x) && !seen[x]) { seen[x] = 1; out.push(x); } });
    return out;
  }
  // remembered choices: {off: [keys not watched], pins: [keys], layout: tabs|grid, wrap, sel: key of the open tab}
  function parsePrefs(str) {
    var o = null; try { o = JSON.parse(str || "null"); } catch (e) { o = null; }
    o = o && typeof o === "object" ? o : {};
    return { off: uniq(o.off).slice(-50), pins: uniq(o.pins).slice(0, MAX_GRID), layout: o.layout === "grid" ? "grid" : "tabs",
      wrap: o.wrap !== false, sel: typeof o.sel === "string" ? o.sel : "" };
  }
  function serializePrefs(p) { p = parsePrefs(JSON.stringify(p || {})); return JSON.stringify(p); }
  function togglePick(p, key) {
    p = parsePrefs(JSON.stringify(p || {}));
    var i = p.off.indexOf(key); if (i >= 0) p.off.splice(i, 1); else p.off.push(key);
    return p;
  }
  function togglePin(p, key) {
    p = parsePrefs(JSON.stringify(p || {}));
    var i = p.pins.indexOf(key); if (i >= 0) p.pins.splice(i, 1); else p.pins = p.pins.concat([key]).slice(-MAX_GRID);
    return p;
  }
  // what follow mode shows for a /api/live-follow answer and the remembered choices:
  // {panes: [{key, slug, step, attempt, rung, started, running, pinned}], picker: [{key, step, on}], idle: text | null}
  function plan(f, prefs, now, fmtTime) {
    f = f || {}; prefs = parsePrefs(JSON.stringify(prefs || {}));
    var run = (Array.isArray(f.running) ? f.running : []).map(function (r) {
      var st = Number(r && r.started);
      return { key: keyOf(r.program, r.step), slug: s(r.program), step: s(r.step), attempt: Number(r.attempt) || null,
        rung: s(r.rung), started: st > 0 ? st : null, running: true };
    });
    var byKey = {}; run.forEach(function (r) { byKey[r.key] = r; });
    var panes = [];
    prefs.pins.forEach(function (k) {
      var r = byKey[k], b = splitKey(k);
      panes.push(r ? Object.assign({}, r, { pinned: true }) :
        { key: k, slug: b.slug, step: b.step, attempt: null, rung: "", started: null, running: false, pinned: true });
    });
    run.forEach(function (r) {
      if (prefs.off.indexOf(r.key) < 0 && prefs.pins.indexOf(r.key) < 0) panes.push(Object.assign({}, r, { pinned: false }));
    });
    var picker = run.map(function (r) { return { key: r.key, step: r.step, slug: r.slug, on: prefs.off.indexOf(r.key) < 0 }; });
    var idle = null;
    if (!panes.some(function (p) { return p.running; })) {
      idle = run.length ? run.length + " step" + (run.length === 1 ? " runs" : "s run") + ", none ticked: tick one in “Steps” to watch it." : waitText(f, now, fmtTime);
    }
    return { panes: panes, picker: picker, idle: idle, state: s(f.state) };
  }
  function gridSize(n) { return n <= 1 ? 1 : n === 2 ? 2 : 4; }
  // the panes on screen: tabs → the selected one; grid → the first 4 in a grid of 1, 2 or 4
  function visible(panes, prefs) {
    panes = panes || []; prefs = prefs || {};
    if (!panes.length) return { mode: prefs.layout === "grid" ? "grid" : "tabs", keys: [], cells: 1 };
    if (prefs.layout === "grid") {
      var g = panes.slice(0, MAX_GRID).map(function (p) { return p.key; });
      return { mode: "grid", keys: g, cells: gridSize(g.length) };
    }
    var sel = panes.filter(function (p) { return p.key === prefs.sel; })[0] || panes[0];
    return { mode: "tabs", keys: [sel.key], cells: 1 };
  }
  var WAIT_WORDS = { usage: "the plan's usage limit", env: "an environment fault to clear", env_fault: "an environment fault to clear",
    blocked: "a blocked step", hold: "the owner's hold", window: "the run window", pause: "a pause", gate: "a gate" };
  function hm(t) { var d = new Date(t * 1000); return pad(d.getHours()) + ":" + pad(d.getMinutes()); }
  // what follow mode says between steps and during waits
  function waitText(f, now, fmtTime) {
    f = f || {};
    var st = s(f.state), w = f.wait || {}, at = typeof fmtTime === "function" ? fmtTime : hm;
    if (st === "running") return null;
    if (st === "waiting") {
      var what = WAIT_WORDS[s(w.kind)] || ("“" + s(w.kind || "something") + "”");
      var until = num(w.until) && w.until > 0 ? " until " + at(w.until) + (num(now) && w.until > now ? " (in " + timerText(w.until - now) + ")" : "") : "";
      return "Waiting for " + what + until + (w.reason ? ": " + s(w.reason) : "") + (f.next ? ". Next: " + s(f.next) + "." : ".");
    }
    if (st === "between") return "Between steps: " + s(f.next) + " starts next. The screen moves to it by itself.";
    if (st === "boundary") return "This program is finished: the next program (" + s(f.next_program) + ") starts next. The screen moves to it by itself.";
    if (st === "done") return "Every step is done: nothing is left to run.";
    if (st === "stopped") return "The runner is stopped: nothing runs. The screen follows the next step as soon as Loopster runs again" + (f.next ? " (next: " + s(f.next) + ")." : ".");
    return "Waiting for the runner…";
  }
  // the bottom status line: platform · step · rung · attempt · elapsed of expected · tokens · model
  function statusText(o, fmt) {
    o = o || {}; fmt = fmt || {};
    var sp = fmt.span || timerText, tk = fmt.tok || function (n) { return String(n); };
    var parts = [s(o.platform), s(o.step), s(o.rung), o.attempt ? "attempt " + o.attempt : ""];
    var el = num(o.elapsed) ? timerText(o.elapsed) : "";
    if (el) parts.push(el + (num(o.est) && o.est > 0 ? " of " + sp(o.est) + " expected" : ""));
    if (num(o.tokens) && o.tokens > 0) parts.push(tk(o.tokens) + " tokens" + (num(o.estTokens) && o.estTokens > 0 ? " of " + tk(o.estTokens) : ""));
    parts.push(s(o.model));
    if (o.ended) parts.push("ended");
    return parts.filter(function (x) { return x; }).join(" · ");
  }
  function hashItems(h) { return s(h).replace(/^#/, "").split("&").filter(function (x) { return x; }); }
  function hasLive(h) { return hashItems(h).indexOf("live") >= 0; }
  function withLive(h, on) {
    var rest = hashItems(h).filter(function (x) { return x !== "live"; });
    if (on) rest.push("live");
    return rest.length ? "#" + rest.join("&") : "";
  }
  // the panel item shows when the project's LOOPSTER_LIVE_VIEW is on and the View choice is not "hidden"
  function buttonShown(pref, liveView) { return liveView === true && pref !== "hidden"; }
  // "open for the running step": open by itself once per running step set (closing it keeps it closed for that set)
  function autoOpen(pref, f, closedFor) {
    if (pref !== "open" || !f || f.state !== "running") return null;
    var k = (f.running || []).map(function (r) { return keyOf(r.program, r.step); }).sort().join(",");
    return k && k !== closedFor ? k : null;
  }
  // dark by default; light only when the View theme is chosen light
  function theme(pref) { return pref === "light" ? "light" : "dark"; }

  // ---- a screen button on every step (S009g) ----
  var LIVE_STATES = { running: 1, finishing: 1 }, NOT_STARTED = "not started yet";
  var UNLOCK_WORDS = "Locked: to watch this step, unlock the page with the write token: open ☰ → Write token (🔒) and paste the token that `loopster web` printed.";
  // which button a step gets: {show, mode: live|history|none|locked, disabled, title}. o = {state, attempts}
  function stepButtonState(o, liveView, unlocked, pref) {
    o = o || {};
    if (!buttonShown(pref, liveView)) return { show: false, mode: "none", disabled: true, title: "" };
    var st = s(o.state), n = Number(o.attempts) || 0;
    var mode = LIVE_STATES[st] ? "live" : st === "pending" || st === "blocked" || st === "" ? (n > 0 ? "history" : "none") : "history";
    if (mode === "none") return { show: true, mode: mode, disabled: true, title: NOT_STARTED };
    if (!unlocked) return { show: true, mode: "locked", disabled: false, title: UNLOCK_WORDS };
    return { show: true, mode: mode, disabled: false, title: mode === "live" ? "Watch this step live on the Live screen" :
      "Open this step's whole session on the Live screen, from its first attempt to its last" };
  }
  // the separator line before an attempt in history mode: rung, model, outcome and why it ended
  function sepText(a) {
    a = a || {};
    var out = s(a.outcome) + (a.why ? ": " + s(a.why) : "");
    return "── " + ["Attempt " + (a.attempt || "?"), s(a.rung), s(a.model), out].filter(function (x) { return x; }).join(" · ") + " ──";
  }
  function removedText(a, fmtTime) {
    if (!a || !num(a.removed)) return "";
    var at = typeof fmtTime === "function" ? fmtTime : function (t) { return new Date(t * 1000).toISOString().slice(0, 10); };
    return "The session stream of this attempt was removed by retention on " + at(a.removed) + "; only its summary is kept.";
  }
  function summaryText(m, fmt) {
    if (!m || typeof m !== "object") return "";
    fmt = fmt || {};
    var sp = fmt.span || timerText, tk = fmt.tok || function (n) { return String(n); }, er = Number(m.errors) || 0;
    return "Summary: " + [num(m.events) ? m.events + " events" : "", er ? er + " error" + (er === 1 ? "" : "s") : "",
      num(m.secs) ? sp(m.secs) : "", num(m.tokens) && m.tokens > 0 ? tk(m.tokens) + " tokens" : "",
      m.outcome ? "outcome " + s(m.outcome) : "", s(m.final)].filter(function (x) { return x; }).join(" · ");
  }
  // history items in order for one loaded page: a separator before each attempt (removed attempts in their place),
  // then its lines. `emitted` = attempt rows already shown; `more` = later pages to come.
  function histItems(atts, evs, emitted, more) {
    atts = Array.isArray(atts) ? atts : []; var k = Number(emitted) || 0, items = [];
    (evs || []).forEach(function (e) {
      if (!e || e.kind === "partial") return;
      while (k < atts.length && Number(atts[k].first) <= Number(e.g)) items.push({ sep: atts[k++] });
      items.push({ ev: e });
    });
    if (!more) while (k < atts.length) items.push({ sep: atts[k++] });
    return { items: items, emitted: k };
  }
  // history pages merged by `g`; a provisional partial re-sent by the next page is replaced
  function histMerge(have, add) {
    var out = (have || []).filter(function (e) { return e && e.kind !== "partial"; });
    var top = out.length ? out[out.length - 1].g : -1;
    (add || []).forEach(function (e) { if (e && num(e.g) && e.g > top) { out.push(e); top = e.g; } });
    return out;
  }

  // 4.12 S010e (HUB-REMOTE.md § 2.3, § 5.3): the Live screen's reads; app.js tokenFetch sends a remote project's
  // through the hub (LoopRemote). A remote follow names the pins (slug/step) so the machine's stream carries them.
  function isRemoteH(h) { return !!(h && h !== "local"); }
  function followPath(pid, h, pins) {
    var u = "/api/live-follow?p=" + encodeURIComponent(s(pid)), ps = isRemoteH(h) ? uniq(pins) : [];
    return ps.length ? u + "&pins=" + encodeURIComponent(ps.join(",")) : u;
  }
  function livePath(pid, pkey, step, attempt, since) {
    return "/api/live?p=" + encodeURIComponent(s(pid)) + "&program=" + encodeURIComponent(s(pkey)) + "&step=" +
      encodeURIComponent(s(step)) + (attempt ? "&attempt=" + attempt : "") + "&since=" + (since || 0) + "&limit=2000";
  }
  function historyPath(pid, pkey, step, from, limit) {
    return "/api/live-history?p=" + encodeURIComponent(s(pid)) + "&program=" + encodeURIComponent(s(pkey)) + "&step=" +
      encodeURIComponent(s(step)) + "&from=" + from + "&limit=" + limit;
  }
  function screenKey(h, pid) { return (isRemoteH(h) ? s(h) : "local") + "/" + s(pid); }
  // a failed read in words: off, locked, else the route's own error (a hub's 409 refusal says what it needs)
  function errWord(r) { return r.status === 404 ? "off" : r.status === 403 || r.status === 401 ? "locked" : (r.data && r.data.error) || "HTTP " + r.status; }
  // the project's row: this machine's /api/platforms row, or the remote machine's row (REMOTE: its project rows)
  function rowOf(st, remote) {
    var rows = isRemoteH(st.h) ? remote : st.platforms;
    return (rows || []).filter(function (p) { return p && p.id === st.pid; })[0] || null;
  }

  var pure = { lineOf: lineOf, editDiff: editDiff, fold: fold, timerText: timerText, mergeLive: mergeLive, plan: plan,
    visible: visible, gridSize: gridSize, waitText: waitText, statusText: statusText, parsePrefs: parsePrefs,
    serializePrefs: serializePrefs, togglePick: togglePick, togglePin: togglePin, hasLive: hasLive, withLive: withLive,
    buttonShown: buttonShown, autoOpen: autoOpen, theme: theme, keyOf: keyOf, FOLD: FOLD,
    stepButtonState: stepButtonState, sepText: sepText, removedText: removedText, summaryText: summaryText,
    histItems: histItems, histMerge: histMerge, followPath: followPath, livePath: livePath, historyPath: historyPath,
    screenKey: screenKey, errWord: errWord, rowOf: rowOf };
  if (!root || !root.document) return pure;

  // ---------- the screen (browser only) ----------
  var doc = root.document, W = null;
  var L = { open: false, follow: null, followAt: 0, followErr: null, panes: {}, prefs: parsePrefs(null), box: null,
    pid: null, closedFor: "", timer: null, tick: null, pickerOpen: false, seq: 0, lastAuto: 0 };
  function store(v) { try { root.localStorage.setItem(LS_KEY, v); } catch (e) { /* private mode */ } }
  function load() { try { return root.localStorage.getItem(LS_KEY); } catch (e) { return null; } }
  function el(tag, cls, text) {
    var n = doc.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }
  function btn(cls, text, title, fn) {
    var b = el("button", "chip " + (cls || ""), text); b.type = "button";
    if (title) { b.title = title; b.setAttribute("aria-label", title); }
    b.addEventListener("click", fn); return b;
  }
  function viewPref() { var v = root.LoopView && root.LoopView.get ? root.LoopView.get() : {}; return v || {}; }
  function S() { return (W && W.state) || {}; }
  function platRow() { return rowOf(S(), W && W.machineProjects ? W.machineProjects() : null); }
  function liveOn() { var r = platRow(); return !!(r && r.live_view === true); }
  function nowS() { return W && W.now ? W.now() : Date.now() / 1000; }
  function locked() { return !(W && W.unlocked && W.unlocked()); }
  function savePrefs() { store(serializePrefs(L.prefs)); }
  function programKey(slug) { // the tree's key of a program slug: the active program first
    var t = S().tree, hit = null;
    ((t && t.programs) || []).forEach(function (p) { if (p.slug === slug && (!hit || p.state === "active")) hit = p; });
    return hit ? hit.key : "active:" + slug;
  }
  function specRow(slug, step) { // est_secs and est_tokens of the step's tree row
    var t = S().tree, out = null, f = (t && t.step_fields) || [];
    ((t && t.programs) || []).forEach(function (p) {
      if (p.slug !== slug) return;
      (p.phases || []).forEach(function (ph) {
        (ph.steps || []).forEach(function (r) { var o = {}; f.forEach(function (k, i) { o[k] = r[i]; }); if (o.id === step) out = o; });
      });
    });
    return out;
  }

  function buttonSync() {
    var li = doc.querySelector('[data-item="live"]'), b = doc.getElementById("live-open");
    var on = buttonShown(viewPref().live, liveOn());
    if (li) li.hidden = !on;
    if (b) b.setAttribute("aria-expanded", L.open ? "true" : "false");
    if (!on && L.open && !locked() && !liveOn()) render(); // turned off while open: the screen says so
  }
  function openScreen(fromHash) {
    if (!L.box) build();
    L.open = true; L.box.hidden = false; doc.documentElement.classList.add("live-open");
    // a modal dialog in the top layer: above a Step, Finished steps or Steps dialog that opened it (S009g)
    if (typeof L.box.showModal === "function" && !L.box.open) try { L.box.showModal(); } catch (e) { /* not supported */ }
    if (!fromHash && !hasLive(root.location.hash)) setHash(true);
    L.returnTo = doc.activeElement;
    applyTheme(); render(); poll(true);
    var c = L.box.querySelector(".live-close"); if (c) c.focus();
    buttonSync();
  }
  function closeScreen() {
    if (!L.open) return;
    L.open = false; L.box.hidden = true; doc.documentElement.classList.remove("live-open"); L.hist = null;
    if (L.box.open && typeof L.box.close === "function") try { L.box.close(); } catch (e) { /* closed */ }
    if (L.timer) { clearTimeout(L.timer); L.timer = null; }
    L.closedFor = (L.follow && autoOpen("open", L.follow, "")) || L.closedFor;
    if (hasLive(root.location.hash)) setHash(false);
    if (L.returnTo && L.returnTo.focus) try { L.returnTo.focus(); } catch (e) { /* gone */ }
    buttonSync();
  }
  function setHash(on) {
    var h = withLive(root.location.hash, on);
    try { root.history.replaceState(null, "", root.location.pathname + root.location.search + h); } catch (e) { root.location.hash = h; }
  }
  function applyTheme() { if (L.box) L.box.setAttribute("data-live-theme", theme(viewPref().theme)); }
  function build() {
    var b = el("dialog", "live"); b.id = "live-screen"; b.hidden = true;
    b.setAttribute("aria-label", "Live screen");
    b.addEventListener("keydown", function (e) { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeScreen(); } });
    b.addEventListener("cancel", function (e) { e.preventDefault(); closeScreen(); });
    doc.body.appendChild(b); L.box = b;
  }
  // ---- data ----
  function fetchJson(path) { return W.tokenFetch(path); }
  function poll(now) {
    if (L.timer) { clearTimeout(L.timer); L.timer = null; }
    if (!L.open) return;
    var seq = ++L.seq, st = S();
    var sk = screenKey(st.h, st.pid);
    if (L.pid !== sk) { L.pid = sk; L.panes = {}; L.follow = null; L.followErr = null; }
    if (locked()) { render(); return; }
    if (L.hist) { if (L.hist.sk !== sk) L.hist = null; else { if (!L.hist.started) histLoad(); else render(); return; } }
    if (!st.pid) { render(); schedule(); return; } // the page has not chosen its project yet
    var need = now || nowS() - L.followAt >= FOLLOW_MS / 1000;
    var p = need ? fetchJson(followPath(st.pid, st.h, L.prefs.pins)).then(function (r) {
      if (seq !== L.seq) return;
      L.followAt = nowS();
      if (r.ok) { L.follow = r.data; L.followErr = null; }
      else { L.follow = null; L.followErr = errWord(r); }
    }) : Promise.resolve();
    p.then(function () {
      if (seq !== L.seq || !L.open) return;
      if (L.followErr) { render(); schedule(); return; }
      var pl = plan(L.follow, L.prefs, nowS(), W && W.at), vis = visible(pl.panes, L.prefs);
      var keep = {}; pl.panes.forEach(function (x) { keep[x.key] = 1; });
      Object.keys(L.panes).forEach(function (k) { if (!keep[k]) delete L.panes[k]; });
      var jobs = pl.panes.filter(function (x) { return vis.keys.indexOf(x.key) >= 0; }).map(function (x) { return feed(x); });
      Promise.all(jobs).then(function () {
        if (seq !== L.seq || !L.open) return;
        var sig = sigOf(pl, vis);
        if (sig !== L.sig) render(); // nothing new: the DOM (scroll, focus, open folds) stays as it is
        schedule();
      });
    });
  }
  function sigOf(pl, vis) {
    return JSON.stringify([pl.idle, vis, L.prefs, L.pickerOpen, pl.picker, pl.panes.map(function (x) {
      var P = L.panes[x.key] || {}, a = P.ans || {};
      return [x.key, x.running, x.pinned, P.err, P.events ? P.events.length : -1, a.next, a.partial, a.running,
        a.running_call && a.running_call.i, a.job && [a.job.bytes, a.job.mtime], P.events && P.events.length && P.events[P.events.length - 1].text];
    })]);
  }
  function schedule() {
    if (L.timer) clearTimeout(L.timer);
    L.timer = setTimeout(function () { L.timer = null; poll(false); }, POLL_MS);
  }
  function feed(x) { // one pane's events: since= the last answer's next; a finished attempt is read to its end once
    var P = L.panes[x.key];
    if (!P || (x.attempt && P.attempt && P.attempt !== x.attempt)) { // a new attempt of the step: start over
      P = L.panes[x.key] = { key: x.key, events: [], ans: null, attempt: x.attempt || null, paused: false, wrap: null,
        expanded: {}, done: false, err: null };
    }
    if (P.done && !x.running) return Promise.resolve();
    return fetchJson(livePath(S().pid, programKey(x.slug), x.step, P.attempt, P.ans ? P.ans.next : 0)).then(function (r) {
      if (!r.ok) { P.err = errWord(r); return; }
      var a = r.data || {};
      P.err = null; if (!P.attempt && a.attempt) P.attempt = a.attempt;
      P.events = P.ans ? mergeLive(P.events, a.events) : (a.events || []);
      P.ans = a; P.dirty = true;
      if (!a.running && !a.more) P.done = true;
      if (a.more) return feed(x);
    });
  }
  // ---- render ----
  function render() {
    if (!L.box || !L.open) return;
    var b = L.box, keepScroll = {};
    b.querySelectorAll(".live-feed").forEach(function (f) { keepScroll[f.getAttribute("data-key")] = f.scrollTop; });
    while (b.firstChild) b.removeChild(b.firstChild);
    b.classList.toggle("live-nowrap", !L.prefs.wrap);
    if (L.hist) { renderHist(b, keepScroll); return; }
    var head = el("div", "live-head");
    head.appendChild(el("h2", "live-title", "Live"));
    var row = platRow(); head.appendChild(el("span", "live-plat", row ? row.name || row.id : ""));
    head.appendChild(el("span", "live-watch", "watch only"));
    var tools = el("span", "live-tools");
    var pl = L.follow ? plan(L.follow, L.prefs, nowS(), W && W.at) : { panes: [], picker: [], idle: null };
    L.sig = sigOf(pl, visible(pl.panes, L.prefs));
    if (!L.followErr && !locked() && pl.picker.length > 1) {
      var pk = btn("live-pick-btn", "Steps (" + pl.picker.filter(function (x) { return x.on; }).length + "/" + pl.picker.length + ")",
        "Choose which running steps to watch", function () { L.pickerOpen = !L.pickerOpen; render(); });
      pk.setAttribute("aria-expanded", L.pickerOpen ? "true" : "false"); tools.appendChild(pk);
    }
    if (!L.followErr && !locked()) {
      var lay = btn("live-layout", L.prefs.layout === "grid" ? "▦ Grid" : "▭ Tabs", "Show the watched steps as tabs or as a grid (1, 2 or 4 panes)", function () {
        L.prefs.layout = L.prefs.layout === "grid" ? "tabs" : "grid"; savePrefs(); poll(true);
      });
      tools.appendChild(lay);
      var wr = btn("live-wrap", L.prefs.wrap ? "Wrap: on" : "Wrap: off", "Wrap long lines, or scroll them sideways", function () {
        L.prefs.wrap = !L.prefs.wrap; savePrefs(); render();
      });
      wr.setAttribute("aria-pressed", L.prefs.wrap ? "true" : "false"); tools.appendChild(wr);
    }
    tools.appendChild(btn("live-close", "✕", "Close the Live screen (Esc)", closeScreen));
    head.appendChild(tools); b.appendChild(head);
    if (L.pickerOpen && pl.picker.length > 1) {
      var pick = el("div", "live-picker"); pick.setAttribute("role", "group"); pick.setAttribute("aria-label", "Running steps to watch");
      pl.picker.forEach(function (x) {
        var lab = el("label", "live-pick"), c = el("input"); c.type = "checkbox"; c.checked = x.on; c.value = x.key;
        c.addEventListener("change", function () { L.prefs = togglePick(L.prefs, x.key); savePrefs(); poll(false); render(); });
        lab.appendChild(c); lab.appendChild(doc.createTextNode(" " + x.step + (x.slug ? " · " + x.slug : ""))); pick.appendChild(lab);
      });
      b.appendChild(pick);
    }
    var body = el("div", "live-body"); b.appendChild(body);
    if (locked()) { msg(body, "Locked: the Live screen needs the write token. Open ☰ → Write token (🔒), paste the token that `loopster web` printed, and the session appears here. Nothing is shown or fetched without it."); return; }
    if (L.followErr === "off") { msg(body, "The Live screen is turned off for this project. Turn it on in Settings → This project → “Live screen” (LOOPSTER_LIVE_VIEW = on), with a token that may change settings."); return; }
    if (L.followErr === "locked") { msg(body, "This token may not watch the Live screen (permission view.live). Unlock with a token that holds it."); return; }
    if (L.followErr) { msg(body, "The Live screen is unavailable: " + L.followErr); return; }
    if (!L.follow) { msg(body, "Loading…"); return; }
    var vis = visible(pl.panes, L.prefs);
    if (vis.mode === "tabs" && pl.panes.length > 1) {
      var tabs = el("div", "live-tabs"); tabs.setAttribute("role", "tablist"); tabs.setAttribute("aria-label", "Watched steps");
      pl.panes.forEach(function (x) {
        var t = btn("live-tab" + (vis.keys[0] === x.key ? " on" : ""), (x.pinned ? "pinned " : "") + x.step + (x.running ? "" : " (ended)"), null, function () {
          L.prefs.sel = x.key; savePrefs(); poll(false); render();
        });
        t.setAttribute("role", "tab"); t.setAttribute("aria-selected", vis.keys[0] === x.key ? "true" : "false");
        tabs.appendChild(t);
      });
      body.appendChild(tabs);
    }
    if (pl.idle) body.appendChild(el("p", "live-idle", pl.idle));
    var grid = el("div", "live-grid live-cells-" + vis.cells); body.appendChild(grid);
    pl.panes.filter(function (x) { return vis.keys.indexOf(x.key) >= 0; }).forEach(function (x) { grid.appendChild(pane(x, keepScroll[x.key])); });
  }
  function msg(body, text) { body.appendChild(el("p", "live-msg", text)); }
  function pane(x, scroll) {
    var P = L.panes[x.key] || { events: [], ans: null, expanded: {} };
    var box = el("section", "live-pane" + (x.running ? " live-running" : " live-ended"));
    box.setAttribute("aria-label", "Session of " + x.step);
    var h = el("div", "live-pane-head");
    h.appendChild(el("span", "live-pane-step", x.step + (x.running ? "" : " — ended (final state)")));
    var LC = root && root.LoopCharts, sn = S().snap; // FEATURES § 23.4 (4.10 S023): the provider badge after the step id
    if (LC && LC.provShow && LC.provShow(sn)) {
      var pb = LC.provBadge(specRow(x.slug, x.step), (sn && sn.provider_names) || {}, x.running ? "running" : "done");
      if (pb) h.appendChild(pb);
    }
    var pin = btn("live-pin" + (x.pinned ? " on" : ""), x.pinned ? "Unpin" : "Pin",
      x.pinned ? "Unpin: this pane follows the running steps again" : "Pin: keep this step on screen after it ends", function () {
        L.prefs = togglePin(L.prefs, x.key); savePrefs(); poll(false); render();
      });
    pin.setAttribute("aria-pressed", x.pinned ? "true" : "false"); h.appendChild(pin);
    h.appendChild(btn("live-hist-open", "History", "This step's whole session, every attempt from its first line", function () {
      openStep({ slug: x.slug, pkey: programKey(x.slug), step: x.step, state: "done", attempts: 1 }, true);
    }));
    box.appendChild(h);
    var f = el("div", "live-feed"); f.setAttribute("role", "log"); f.setAttribute("aria-live", "off");
    f.setAttribute("data-key", x.key); f.tabIndex = 0;
    if (P.err) f.appendChild(el("div", "live-ln bad", P.err === "off" ? "The Live screen is off for this project." : P.err === "locked" ? "Locked." : "Unavailable: " + P.err));
    else if (!P.ans) f.appendChild(el("div", "live-ln seg", "Loading…"));
    else if (!P.events.length) f.appendChild(el("div", "live-ln seg", P.ans.summary ? "The session stream of this attempt was removed; only its summary is kept." : "No session lines yet."));
    P.events.forEach(function (e) { f.appendChild(block(e, P)); });
    box.appendChild(f);
    var jump = btn("live-jump", "⤓ Jump to live", "Scroll to the newest line and follow it again", function () {
      P.paused = false; f.scrollTop = f.scrollHeight; jump.hidden = true;
    });
    jump.hidden = !P.paused; box.appendChild(jump);
    f.addEventListener("scroll", function () {
      var bottom = f.scrollHeight - f.scrollTop - f.clientHeight < 8;
      if (!bottom && !P.paused) { P.paused = true; jump.hidden = false; }
      else if (bottom && P.paused) { P.paused = false; jump.hidden = true; }
    });
    var st = el("div", "live-status"); st.setAttribute("data-key", x.key); box.appendChild(st);
    statusFill(st, x, P);
    setTimeout(function () { if (P.paused && scroll !== undefined) f.scrollTop = scroll; else f.scrollTop = f.scrollHeight; }, 0);
    return box;
  }
  function statusFill(st, x, P) {
    var row = specRow(x.slug, x.step) || {}, evs = P.events || [], tk = 0, model = "";
    evs.forEach(function (e) { if (num(e.tokens)) tk = e.tokens; if (e.kind === "start" && e.model) model = e.model; });
    var started = x.started || (P.ans && P.ans.events && null);
    var elapsed = x.running && started ? nowS() - started : (P.ans && P.ans.summary && num(P.ans.summary.secs) ? P.ans.summary.secs : null);
    var pr = platRow();
    st.textContent = statusText({ platform: pr ? pr.name || pr.id : "", step: x.step, rung: x.rung || row.rung || "", attempt: P.attempt || x.attempt,
      elapsed: elapsed, est: row.est_secs, tokens: tk, estTokens: row.est_tokens, model: model || (x.rung ? s(x.rung).replace(/-[^-]*$/, "") : ""),
      ended: !x.running }, { span: W && W.span, tok: W && W.tok });
    st._x = x;
  }
  function block(e, P) {
    var l = lineOf(e, P.full ? { full: true } : null), d = el("div", "live-ln " + (l.cls || "other"));
    if (P.full && num(e.g)) { d.setAttribute("data-g", String(e.g)); d.setAttribute("data-a", s(e.a)); }
    if (num(e.t) && W && W.at) d.title = W.at(e.t, true);
    if (l.body) {
      d.appendChild(el("div", "live-sum", l.text));
      var open = !!P.expanded[e.i], shown = open ? l.all : l.body;
      var pre = el("pre", "live-out", shown.join("\n")); d.appendChild(pre);
      if (l.hidden) {
        var more = btn("live-more", open ? "▴ fold" : "… " + l.hidden + " more line" + (l.hidden === 1 ? "" : "s") + " (click to expand)", null, function () {
          P.expanded[e.i] = !open; render();
        });
        d.appendChild(more);
      }
      if (l.cutNote) d.appendChild(el("div", "live-ln seg", "… (cut)"));
      return d;
    }
    if (l.todos && l.todos.length) {
      d.appendChild(el("div", null, l.text));
      l.todos.forEach(function (t) {
        var r = el("div", "live-todo" + (t.done ? " done" : "") + (t.now ? " now" : ""));
        r.appendChild(el("span", "live-todo-mark", t.mark + " ")); r.appendChild(el("span", "live-todo-text", t.text)); d.appendChild(r);
      });
      return d;
    }
    d.appendChild(doc.createTextNode(l.text));
    var run = P.ans && P.ans.running && P.ans.running_call;
    if (run && e.kind === "tool_call" && e.i === run.i) { // the call still running: a live timer and its job's log tail
      d.classList.add("live-runcall");
      d.appendChild(el("span", "live-spin", " ⠿ "));
      var tm = el("span", "live-timer"); tm.setAttribute("data-started", s(run.started)); tm.textContent = timerText(nowS() - Number(run.started));
      d.appendChild(tm);
      if (P.ans.job) {
        var j = P.ans.job, jd = el("div", "live-job");
        jd.appendChild(el("div", "live-ln seg", "job " + s(j.name) + " — last lines of its log" + (j.cut ? " (cut)" : "")));
        jd.appendChild(el("pre", "live-job-text", s(j.text)));
        d.appendChild(jd);
      }
    }
    if (l.diff && l.diff.length) {
      var pre2 = el("pre", "live-diff");
      l.diff.slice(0, 400).forEach(function (x) { pre2.appendChild(el("span", "live-" + x.cls, x.text + "\n")); });
      d.appendChild(pre2);
    }
    return d;
  }
  function tickTimers() { // the live elapsed timers and status lines, once a second
    if (!L.open || !L.box) return;
    L.box.querySelectorAll(".live-timer").forEach(function (t) { var st = Number(t.getAttribute("data-started")); if (st > 0) t.textContent = timerText(nowS() - st); });
    L.box.querySelectorAll(".live-status").forEach(function (st) { if (st._x) statusFill(st, st._x, L.panes[st._x.key] || {}); });
  }
  function autoCheck() { // "open for the running step": a light follow poll while the screen is closed
    if (L.open || viewPref().live !== "open" || !liveOn() || locked()) return;
    if (nowS() - L.lastAuto < IDLE_FOLLOW_MS / 1000) return;
    L.lastAuto = nowS();
    fetchJson(followPath(S().pid, S().h, L.prefs.pins)).then(function (r) {
      if (!r.ok || L.open) return;
      var k = autoOpen("open", r.data, L.closedFor);
      if (k) { L.follow = r.data; L.closedFor = k; openScreen(false); }
    });
  }
  function mount(web) {
    W = web; L.prefs = parsePrefs(load());
    var b = doc.getElementById("live-open");
    if (b) b.addEventListener("click", function () { if (L.open) closeScreen(); else openScreen(false); });
    root.addEventListener("hashchange", function () {
      var h = hasLive(root.location.hash);
      if (h && !L.open) openScreen(true); else if (!h && L.open) closeScreen();
    });
    root.addEventListener("loopster:view", function () { applyTheme(); buttonSync(); });
    doc.addEventListener("loopster:token", function () { L.follow = null; L.panes = {}; if (L.open) poll(true); });
    setInterval(function () { tickTimers(); buttonSync(); stepBtnsSync(); autoCheck(); }, 1000);
    buttonSync();
    if (hasLive(root.location.hash)) openScreen(true);
  }
  // ---- a screen button on every step, and history mode (S009g) ----
  // stepButton(o): o = {slug, pkey (the tree's program key), step, state, attempts}; app.js puts it in every step
  // row (tree, Finished steps, Step details, Current step card, remaining steps); kept in step once a second.
  function stepButton(o) {
    var b = el("button", "linkish small live-step-btn"); b.type = "button"; b._live = o || {};
    b.setAttribute("data-step", s(b._live.step));
    b.addEventListener("click", function (ev) { ev.stopPropagation(); ev.preventDefault(); if (!b.disabled) openStep(b._live); });
    stepBtnSync(b);
    return b;
  }
  function stepBtnSync(b) {
    var st = stepButtonState(b._live, liveOn(), !locked(), viewPref().live), sig = [st.show, st.mode, st.disabled].join();
    if (b._sig === sig) return;
    b._sig = sig; b.hidden = !st.show; b.disabled = st.disabled; b.title = st.title;
    b.setAttribute("data-mode", st.mode);
    b.textContent = st.mode === "live" ? "▶ screen" : st.mode === "locked" ? "🔒 screen" : "▤ screen";
    b.setAttribute("aria-label", (st.mode === "live" ? "Watch " + s(b._live.step) + " live" : st.mode === "history" ?
      "Session history of " + s(b._live.step) : "Screen of " + s(b._live.step)) + (st.disabled || st.mode === "locked" ? ": " + st.title : ""));
  }
  function stepBtnsSync() { doc.querySelectorAll(".live-step-btn").forEach(stepBtnSync); }
  // running → the Live screen pinned to it, live; started before → history mode; locked → the screen's unlock words
  function openStep(o, force) {
    o = o || {};
    var st = force ? { mode: locked() ? "locked" : "history" } : stepButtonState(o, liveOn(), !locked(), viewPref().live);
    if (st.mode === "none" || (st.show === false)) return;
    L.hist = null;
    if (st.mode === "live") {
      var k = keyOf(o.slug, o.step);
      if (L.prefs.pins.indexOf(k) < 0) L.prefs = togglePin(L.prefs, k);
      L.prefs.sel = k; savePrefs();
    } else if (st.mode === "history") {
      L.hist = { key: keyOf(o.slug, o.step), slug: s(o.slug), pkey: s(o.pkey) || programKey(o.slug), step: s(o.step), pid: S().pid, sk: screenKey(S().h, S().pid),
        atts: [], events: [], next: 0, more: true, started: false, loading: null, emitted: 0, err: null, full: true, expanded: {}, ans: null };
    }
    if (L.open) { L.sig = null; render(); poll(true); } else openScreen(false);
  }
  var HIST_PAGE = 400;
  function histErr(r) { return errWord(r); }
  // the next page of the history (lazy: more pages as the user scrolls down); until = load through this index
  function histLoad(until) {
    var H = L.hist;
    if (!H) return Promise.resolve();
    if (H.loading) return H.loading.then(function () { return until !== undefined && H.more && H.next <= until ? histLoad(until) : null; });
    if (H.started && !H.more) return Promise.resolve();
    H.started = true;
    H.loading = fetchJson(historyPath(H.pid, H.pkey, H.step, H.next, HIST_PAGE)).then(function (r) {
      H.loading = null;
      if (L.hist !== H || !L.open) return;
      if (!r.ok) { H.err = histErr(r); render(); return; }
      var a = r.data || {}, add = (a.events || []).filter(function (e) { return e && e.kind !== "partial"; });
      var first = !H.loaded; H.loaded = true; H.err = null;
      H.atts = Array.isArray(a.attempts) ? a.attempts : H.atts; H.total = a.total;
      H.events = histMerge(H.events, add); H.more = !!a.more; H.next = num(a.next) ? a.next : H.next;
      if (first || !H.feed || !H.feed.isConnected) render();
      else { var it = histItems(H.atts, add, H.emitted, H.more); H.emitted = it.emitted; histAppend(H, it.items); }
      if (until !== undefined && H.more && H.next <= until) return histLoad(until);
    });
    return H.loading;
  }
  function histAppend(H, items) {
    var f = H.feed; if (!f) return;
    items.forEach(function (x) {
      if (x.sep) {
        var sp = el("div", "live-ln live-sep", sepText(x.sep)); sp.setAttribute("data-attempt", s(x.sep.attempt)); f.appendChild(sp);
        var rm = removedText(x.sep, W && W.at ? function (t) { return W.at(t, true); } : null);
        if (rm) f.appendChild(el("div", "live-ln seg", rm));
        else if (!x.sep.count && !x.sep.running) f.appendChild(el("div", "live-ln seg", "No session lines were kept for this attempt."));
        var sm = !x.sep.count ? summaryText(x.sep.summary, { span: W && W.span, tok: W && W.tok }) : "";
        if (sm) f.appendChild(el("div", "live-ln seg", sm));
      } else f.appendChild(block(x.ev, H));
    });
    var m = H.moreBtn;
    if (m) { m.hidden = !H.more; m.textContent = "Load more (" + H.events.length + " of " + (H.total || "?") + " lines shown)"; }
  }
  function jumpTo(a) { // jump-to-attempt: load through its first line, then scroll its separator to the top
    var H = L.hist; if (!H) return;
    histLoad(Number(a.first) || 0).then(function () {
      if (L.hist !== H || !H.feed) return;
      var n = H.feed.querySelector('.live-sep[data-attempt="' + s(a.attempt) + '"]');
      if (n) H.feed.scrollTop = n.offsetTop - H.feed.offsetTop;
    });
  }
  function renderHist(b, keepScroll) {
    var H = L.hist, head = el("div", "live-head");
    head.appendChild(el("h2", "live-title", "History"));
    head.appendChild(el("span", "live-plat", H.step + " · " + H.slug));
    head.appendChild(el("span", "live-watch", "watch only"));
    var tools = el("span", "live-tools");
    tools.appendChild(btn("live-back", "◀ Live", "Back to the running steps (follow mode)", function () { L.hist = null; L.sig = null; render(); poll(true); }));
    var wr = btn("live-wrap", L.prefs.wrap ? "Wrap: on" : "Wrap: off", "Wrap long lines, or scroll them sideways", function () {
      L.prefs.wrap = !L.prefs.wrap; savePrefs(); render();
    });
    wr.setAttribute("aria-pressed", L.prefs.wrap ? "true" : "false"); tools.appendChild(wr);
    tools.appendChild(btn("live-close", "✕", "Close the Live screen (Esc)", closeScreen));
    head.appendChild(tools); b.appendChild(head);
    var body = el("div", "live-body"); b.appendChild(body);
    if (H.err) { msg(body, H.err === "off" ? "The Live screen is turned off for this project. Turn it on in Settings → This project → “Live screen” (LOOPSTER_LIVE_VIEW = on)." :
      H.err === "locked" ? "This token may not watch the Live screen (permission view.live)." : "The history is unavailable: " + H.err); return; }
    if (!H.loaded) { msg(body, "Loading…"); return; }
    if (H.atts.length) {
      var j = el("div", "live-jumps"); j.setAttribute("role", "group"); j.setAttribute("aria-label", "Jump to attempt");
      j.appendChild(el("span", "live-jumps-lab", "Jump to:"));
      H.atts.forEach(function (a) {
        j.appendChild(btn("live-jump-att", "Attempt " + a.attempt, sepText(a), function () { jumpTo(a); }));
      });
      body.appendChild(j);
    } else msg(body, "This step has no session stream yet.");
    var box = el("section", "live-pane live-ended live-histpane"); box.setAttribute("aria-label", "Session history of " + H.step);
    var f = el("div", "live-feed live-hist"); f.setAttribute("role", "log"); f.setAttribute("aria-live", "off");
    f.setAttribute("data-key", "hist:" + H.key); f.tabIndex = 0; box.appendChild(f);
    var m = btn("live-hist-more", "", "Load the next lines of this history", function () { histLoad(); });
    H.feed = f; H.moreBtn = m; box.appendChild(m);
    f.addEventListener("scroll", function () { // lazy loading: the next page as the bottom comes near
      if (H.more && !H.loading && f.scrollHeight - f.scrollTop - f.clientHeight < 600) histLoad();
    });
    body.appendChild(box);
    var it = histItems(H.atts, H.events, 0, H.more); H.emitted = it.emitted; histAppend(H, it.items);
    var sc = keepScroll["hist:" + H.key];
    if (sc) setTimeout(function () { f.scrollTop = sc; }, 0);
  }
  pure.mount = mount; pure.isOpen = function () { return L.open; };
  pure.stepButton = stepButton; pure.openStep = openStep; pure.isHistory = function () { return !!L.hist; };
  return pure;
});
