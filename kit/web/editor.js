/* Loopster web dashboard: program editor (4.1 S021, FEATURES § 9): write, reorder and re-tag the steps of a new or
   queued phase, with the plan checker and the estimate updating as you type, then hand it to Loopster.
   The running phase is shown read-only with "Add note" and "Append step" only (§ 9.1).
   Plain script, no library, no build step, textContent only (CSP unchanged). Browser: window.LoopEditor.
   Node tests: module.exports (pure helpers only). Tests: tests/editor.test.mjs. */
(function (root, factory) {
  var api = factory(root && root.document ? root : null);
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root && root.document) root.LoopEditor = api;
})(typeof window !== "undefined" ? window : this, function (win) {
  "use strict";
  var ID_RE = /^S([0-9]+)([a-z0-9]*)$/, SLUG_RE = /^[a-z0-9][a-z0-9-]{0,63}$/;
  var TAG_FIELDS = { rung: 1, est: 1, tok: 1, tests: 1, par: 1, after: 1 };
  // OWNER-UX § 6n.1 (4.7 S008c): the step's {tests:…} level ("" = none: the platform's LOOPSTER_TESTS decides)
  var TESTS_LEVELS = ["full", "smart", "changed", "fast", "off"];

  // ---------- pure helpers (tested under node --test) ----------
  function newStep(id) {
    return { id: id, mark: " ", text: "", rung: "", est: "", tok: "", tests: "", est_auto: false, tok_auto: false, par: false,
      after: [], files: "", verify: "", tag_raw: "", notes: [] };
  }
  function blankDraft() {
    return { id: "", rev: 0, title: "", slug: "", base: "new", base_sha256: "", header: "",
      sections: [{ title: "Context loading", context: "- `cat loopster/RULES.md` (project rules).", blank_before: true, steps: [] }, // new_program needs it
        { title: "T1 — First topic", context: "", blank_before: true, steps: [newStep("S001")] }] };
  }
  function clone(o) { return JSON.parse(JSON.stringify(o)); }
  function steps(d) { // [{si, ti, st}] in file order
    var out = [];
    (d.sections || []).forEach(function (sec, si) { (sec.steps || []).forEach(function (st, ti) { out.push({ si: si, ti: ti, st: st }); }); });
    return out;
  }
  function pad3(n) { return n < 10 ? "00" + n : n < 100 ? "0" + n : String(n); }
  function nextId(d) {
    var max = 0;
    steps(d).forEach(function (x) { var m = ID_RE.exec(x.st.id || ""); if (m) max = Math.max(max, parseInt(m[1], 10)); });
    return "S" + pad3(max + 1);
  }
  function slugify(s) {
    return String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 64).replace(/-+$/, "");
  }
  function validSlug(s) { return SLUG_RE.test(String(s || "")); }
  // The same text as engine/common.py draft_step_line / draft_render (the server renders what is submitted).
  function tagWords(st) {
    var w = [];
    ["rung", "est", "tok", "tests"].forEach(function (k) { if (st[k]) w.push(k + ":" + st[k]); });
    if (st.after && st.after.length) w.push("after:" + st.after.join(","));
    if (st.par) w.push("par");
    return w;
  }
  function stepLine(st) {
    var w = tagWords(st), tag = st.tag_raw || (w.length ? "{" + w.join(" ") + "}" : "");
    var body = st.text || "";
    if (st.files) body += " Files: " + st.files;
    if (st.verify) body += " Verify: " + st.verify;
    var line = "- [" + (st.mark || " ") + "] **" + st.id + "**";
    if (tag) line += " " + tag;
    if (body) line += body.charAt(0) === " " && !tag ? body : " " + body;
    return line;
  }
  function render(d) {
    var out = [];
    if (d.slug) out.push("<!-- program: " + d.slug + " -->");
    if (d.header) out = out.concat(d.header.split("\n"));
    else if (d.title) out.push("# Loopster tasks — " + d.title, "");
    (d.sections || []).forEach(function (sec) {
      if (out.length && out[out.length - 1].trim() && sec.blank_before !== false) out.push("");
      out.push(("## " + (sec.title || "")).replace(/\s+$/, ""));
      if (sec.context || (sec.steps && sec.steps.length)) out = out.concat(String(sec.context || "").split("\n"));
      (sec.steps || []).forEach(function (st) { out.push(stepLine(st)); out = out.concat(st.notes || []); });
    });
    return out.join("\n").replace(/\n+$/, "") + "\n";
  }
  // Edit one field of a step: tag fields clear tag_raw (the fields say the tag now); a typed est/tok is an override.
  function setField(st, key, value) {
    st[key] = value;
    if (TAG_FIELDS[key]) st.tag_raw = "";
    if (key === "est") st.est_auto = false;
    if (key === "tok") st.tok_auto = false;
    return st;
  }
  // Move a step one place (dir -1 up, +1 down), across the section boundary at either end. → new {si, ti} or null.
  function moveStep(d, si, ti, dir) {
    var secs = d.sections, sec = secs[si];
    if (!sec || !sec.steps[ti]) return null;
    var j = ti + dir;
    if (j >= 0 && j < sec.steps.length) {
      var t = sec.steps[ti]; sec.steps[ti] = sec.steps[j]; sec.steps[j] = t;
      return { si: si, ti: j };
    }
    var k = si + dir;
    if (k < 0 || k >= secs.length) return null;
    var st = sec.steps.splice(ti, 1)[0];
    if (dir < 0) { secs[k].steps.push(st); return { si: k, ti: secs[k].steps.length - 1 }; }
    secs[k].steps.unshift(st); return { si: k, ti: 0 };
  }
  function moveSection(d, si, dir) {
    var j = si + dir;
    if (si < 0 || si >= d.sections.length || j < 0 || j >= d.sections.length) return null;
    var t = d.sections[si]; d.sections[si] = d.sections[j]; d.sections[j] = t;
    return j;
  }
  // Drag and drop: put the step at `from` before the step at `to` (to.ti may equal the section's length = at its end).
  function moveTo(d, from, to) {
    var src = d.sections[from.si], dst = d.sections[to.si];
    if (!src || !dst || !src.steps[from.ti]) return null;
    var ti = to.ti;
    if (from.si === to.si && from.ti < ti) ti -= 1;
    var st = src.steps.splice(from.ti, 1)[0];
    ti = Math.max(0, Math.min(ti, dst.steps.length));
    dst.steps.splice(ti, 0, st);
    return { si: to.si, ti: ti };
  }
  // New phase: ids S001… in file order, after: references follow (unknown ones dropped). → {old: new}.
  function renumber(d) {
    var map = {}, n = 0;
    steps(d).forEach(function (x) { n += 1; if (!(x.st.id in map)) map[x.st.id] = "S" + pad3(n); x.st.id = "S" + pad3(n); });
    steps(d).forEach(function (x) {
      var a = (x.st.after || []).map(function (id) { return map[id]; }).filter(Boolean);
      if (a.join(",") !== (x.st.after || []).join(",")) { x.st.after = a; x.st.tag_raw = ""; }
    });
    return map;
  }
  function afterChoices(d, si, ti) { // earlier steps only (§ 9.4)
    var out = [];
    steps(d).some(function (x) { if (x.si === si && x.ti === ti) return true; out.push(x.st.id); return false; });
    return out;
  }
  function issuesByStep(res) { // plan checker answer → {step id | "_": [{kind, id, line, msg}]}
    var by = {};
    [["error", (res && res.errors) || []], ["warning", (res && res.warnings) || []]].forEach(function (p) {
      p[1].forEach(function (it) { var k = it.step || "_"; (by[k] = by[k] || []).push({ kind: p[0], id: it.id, line: it.line, msg: it.msg }); });
    });
    return by;
  }
  function estTotals(est) { // /api/draft/check estimate → totals and rows per rung, the largest first
    est = est || {};
    var t = est.total || {}, rows = [];
    Object.keys(est.per_rung || {}).forEach(function (r) { var v = est.per_rung[r]; rows.push({ rung: r, steps: v.steps || 0, minutes: v.minutes || 0, tokens: v.tokens || 0 }); });
    rows.sort(function (a, b) { return b.minutes - a.minutes || (a.rung < b.rung ? -1 : 1); });
    var auto = (est.steps || []).filter(function (s) { return s.est_auto || s.tok_auto; }).length;
    return { steps: t.steps || 0, minutes: t.minutes || 0, tokens: t.tokens || 0, rows: rows, auto: auto };
  }
  function estFor(est, id) { return ((est && est.steps) || []).filter(function (s) { return s.id === id; })[0] || null; }
  function fmtMin(m) {
    m = Math.round(m || 0);
    if (m < 60) return m + "m";
    var h = Math.floor(m / 60), r = m % 60;
    return h + "h " + (r < 10 ? "0" : "") + r + "m";
  }
  function fmtTok(n) {
    n = n || 0;
    if (n >= 1e6) return (n / 1e6).toFixed(1) + "M";
    if (n >= 1e3) return Math.round(n / 1e3) + "k";
    return String(n);
  }
  function noteLine(text, date) { return "  - Note from owner (" + date + "): " + String(text || "").replace(/\s+/g, " ").trim(); }
  function keyMove(ev) { // Alt+↑/↓ moves a step, Alt+Shift+↑/↓ its section (§ 9.4)
    if (!ev || !ev.altKey || ev.ctrlKey || ev.metaKey) return null;
    var dir = ev.key === "ArrowUp" ? -1 : ev.key === "ArrowDown" ? 1 : 0;
    return dir ? { kind: ev.shiftKey ? "section" : "step", dir: dir } : null;
  }
  // OWNER-UX § 6h (4.5 S005): the nesting of the draft's steps, display only (nothing in the draft changes).
  // N = LoopNest (nest.js); without it → {}. {id: {parent, depth, path, kids, desc, away}}: `away` = the topic ("T1")
  // of a sub-step's top-most ancestor when that is not the step's own section (the tree shows it there).
  function topicName(title) { var m = /^(T\d{1,3}[a-z]?)\b/.exec(String(title || "")); return m ? m[1] : String(title || "another topic"); }
  function nestInfo(d, N) {
    var out = {}; if (!N || !N.parents) return out;
    var all = steps(d), par = N.parents(all.map(function (x) { return x.st.id; })), kids = N.children(par), sec = {};
    all.forEach(function (x) { sec[x.st.id] = x.si; });
    all.forEach(function (x) {
      var id = x.st.id, pth = N.path(id, par), top = pth[0];
      out[id] = { parent: par[id] || null, depth: pth.length - 1, path: pth.join(N.SEP), kids: kids[id] || [],
        desc: N.descendants(id, kids).length,
        away: par[id] && sec[top] !== x.si ? topicName(((d.sections || [])[sec[top]] || {}).title) : null };
    });
    return out;
  }
  function nestText(n) { // the read-only line on a step card
    if (!n) return "";
    var w = [];
    if (n.parent) w.push("sub-step of " + n.path + (n.away ? " · its parent is in " + n.away : ""));
    if (n.desc) w.push(n.desc + (n.desc === 1 ? " sub-step" : " sub-steps"));
    return w.join(" · ");
  }
  function target(d) { return d.base === "new" ? "queue" : d.base; }
  function baseText(base) {
    return base === "new" ? "new phase" : base === "running" ? "running phase (notes and appended steps only)" : "queued " + String(base).slice(7);
  }

  var api = { newStep: newStep, blankDraft: blankDraft, steps: steps, nextId: nextId, slugify: slugify, validSlug: validSlug,
    tagWords: tagWords, stepLine: stepLine, render: render, setField: setField, moveStep: moveStep, moveSection: moveSection,
    moveTo: moveTo, renumber: renumber, afterChoices: afterChoices, issuesByStep: issuesByStep, estTotals: estTotals,
    estFor: estFor, fmtMin: fmtMin, fmtTok: fmtTok, noteLine: noteLine, keyMove: keyMove, target: target, baseText: baseText,
    nestInfo: nestInfo, nestText: nestText };
  if (!win) return api;

  // ---------- the page (browser only) ----------
  var doc = win.document;
  // E.ctx (from app.js): {pid, name, post(path, body) → Promise {status, ok, data}, reason(action) → text|null,
  // ladder: [rungs], onChange()}. The hub page (hub.js, S037c) also gives get(path) → the same Promise, for every read,
  // and confirmSubmit(draft, go): ask before submitting, then call go().
  var E = { ctx: null, d: null, fixed: 0, dirty: false, lint: null, est: null, timer: null, seq: 0, msg: null, busy: false,
    templates: null, drafts: null, cards: [], drag: null, focus: null };

  function el(tag, cls, text) {
    var e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }
  function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); }
  function getJSON(path) {
    return fetch(path, { headers: { Accept: "application/json" }, credentials: "same-origin" }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) { return { status: r.status, ok: r.ok, data: d || {} }; });
    }, function (e) { return { status: 0, ok: false, data: { error: e.message || "network error" } }; });
  }
  function get(path) { return E.ctx && E.ctx.get ? E.ctx.get(path) : getJSON(path); }
  function q(path, params) {
    return path + "?" + Object.keys(params).map(function (k) { return k + "=" + encodeURIComponent(params[k]); }).join("&");
  }
  function errOf(r) { var d = r.data || {}; return String(d.error || d.reason || (r.status ? "HTTP " + r.status : "no answer")); }
  function running() { return E.d && E.d.base === "running"; }
  function editable(si, ti) { // running phase: only the steps appended in this editor
    if (!running()) return true;
    var n = 0;
    for (var i = 0; i < si; i++) n += E.d.sections[i].steps.length;
    return n + ti >= E.fixed;
  }
  function writeWhy() { return E.ctx.reason(E.d && E.d.base === "new" ? "queue-program" : running() ? "append-step" : "queue-program"); }
  function setMsg(text, ok) { E.msg = { text: text, ok: ok }; var m = doc.getElementById("ed-msg"); if (m) paintMsg(m); }
  function paintMsg(m) { m.textContent = E.msg ? E.msg.text : ""; m.className = "ed-msg " + (E.msg && !E.msg.ok ? "ctl-err" : "muted"); }

  function open(ctx, what) {
    E.ctx = ctx; E.msg = null; E.lint = null; E.est = null; E.dirty = false; E.fixed = 0;
    var box = doc.getElementById("editor");
    if (!box) {
      box = el("div", "ed-overlay"); box.id = "editor";
      box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true"); box.setAttribute("aria-labelledby", "ed-title");
      box.addEventListener("keydown", function (ev) { if (ev.key === "Escape") { ev.preventDefault(); close(); } });
      doc.body.appendChild(box);
    }
    box.hidden = false;
    loadLists();
    if (what && what.draft) return loadDraft(what.draft);
    if (what && what.base && what.base !== "new") return loadBase(what.base);
    E.d = blankDraft(); draw(); schedule(0);
  }
  function close() {
    if (E.dirty && !win.confirm("Close the editor? Changes not saved as a draft are lost.")) return;
    var box = doc.getElementById("editor"); if (box) { box.hidden = true; clear(box); }
    clearTimeout(E.timer); E.d = null;
    if (E.ctx && E.ctx.onChange) E.ctx.onChange();
  }
  function loadLists() {
    get("/api/templates").then(function (r) { E.templates = r.ok ? r.data.templates || [] : []; if (E.d) drawBar(); });
    get(q("/api/drafts", { p: E.ctx.pid })).then(function (r) { E.drafts = r.ok ? r.data.drafts || [] : []; if (E.d) drawBar(); });
  }
  function loadBase(base) {
    E.d = null; drawWait("Loading " + baseText(base) + "…");
    get(q("/api/draft/base", { p: E.ctx.pid, base: base })).then(function (r) {
      if (!r.ok) { drawWait("✗ " + errOf(r)); return; }
      E.d = r.data.draft; E.d.id = ""; E.d.rev = 0;
      E.fixed = steps(E.d).length;
      draw(); schedule(0);
    });
  }
  function loadDraft(id) {
    E.d = null; drawWait("Loading draft…");
    get(q("/api/draft", { p: E.ctx.pid, d: id })).then(function (r) {
      if (!r.ok) { drawWait("✗ " + errOf(r)); return; }
      E.d = r.data;
      if (running()) { // the running phase's own steps stay fixed: count them again from the current file
        get(q("/api/draft/base", { p: E.ctx.pid, base: "running" })).then(function (b) {
          E.fixed = b.ok ? steps(b.data.draft).length : steps(E.d).length; draw(); schedule(0);
        });
        return;
      }
      draw(); schedule(0);
    });
  }
  function drawWait(text) {
    var box = doc.getElementById("editor"); clear(box);
    var head = el("div", "ed-head"), h = el("h2", null, "Program editor"); h.id = "ed-title"; head.appendChild(h);
    var x = el("button", "chip", "✕ Close"); x.type = "button"; x.addEventListener("click", close); head.appendChild(x);
    box.appendChild(head); box.appendChild(el("p", "muted", text));
  }

  // live lint and estimate, 400 ms after the last edit (§ 9.4)
  function changed() { E.dirty = true; schedule(400); }
  function schedule(ms) { clearTimeout(E.timer); E.timer = setTimeout(check, ms); }
  function check() {
    if (!E.d) return;
    var seq = ++E.seq;
    E.ctx.post("/api/draft/check", { p: E.ctx.pid, draft: E.d }).then(function (r) {
      if (seq !== E.seq || !E.d) return;
      if (!r.ok) { E.lint = { errors: [{ id: "draft", step: null, msg: errOf(r) }], warnings: [] }; E.est = null; }
      else { E.lint = { errors: r.data.errors || [], warnings: r.data.warnings || [] }; E.est = r.data.estimate || null; E.text = r.data.text || ""; }
      paintChecks();
    });
  }
  function paintChecks() {
    var by = issuesByStep(E.lint);
    E.cards.forEach(function (c) {
      var list = by[c.st.id] || [];
      c.card.classList.toggle("ed-has-err", list.some(function (i) { return i.kind === "error"; }));
      clear(c.iss);
      list.forEach(function (i) { c.iss.appendChild(el("li", i.kind === "error" ? "st-bad" : "st-warn", (i.kind === "error" ? "✗ " : "⚠ ") + i.id + ": " + i.msg)); });
      var e = estFor(E.est, c.st.id);
      if (c.estIn) c.estIn.placeholder = e && e.est_auto ? "auto " + fmtMin(e.minutes) : "e.g. 14m";
      if (c.tokIn) c.tokIn.placeholder = e && e.tok_auto ? "auto " + fmtTok(e.tokens) : "e.g. 3.0M";
      c.estOut.textContent = e ? fmtMin(e.minutes) + (e.est_auto ? " (auto)" : "") + " · " + fmtTok(e.tokens) + (e.tok_auto ? " tok (auto)" : " tok") : "";
    });
    var side = doc.getElementById("ed-side"); if (!side) return;
    clear(side);
    var nErr = (E.lint && E.lint.errors.length) || 0, nWarn = (E.lint && E.lint.warnings.length) || 0;
    side.appendChild(el("h3", "det-sub", "Plan check"));
    side.appendChild(el("p", nErr ? "st-bad" : nWarn ? "st-warn" : "st-ok", !E.lint ? "checking…" : nErr + " error(s), " + nWarn + " warning(s)" + (nErr ? " — errors block Submit" : "")));
    var gen = by._ || [];
    if (gen.length) {
      var ul = el("ul", "ed-iss"); gen.forEach(function (i) { ul.appendChild(el("li", i.kind === "error" ? "st-bad" : "st-warn", i.id + (i.line ? " (line " + i.line + ")" : "") + ": " + i.msg)); });
      side.appendChild(ul);
    }
    side.appendChild(el("h3", "det-sub", "Estimate"));
    if (!E.est) side.appendChild(el("p", "muted", "–"));
    else {
      var t = estTotals(E.est);
      side.appendChild(el("p", null, t.steps + " pending step(s) · " + fmtMin(t.minutes) + " · " + fmtTok(t.tokens) + " tokens" + (t.auto ? " · " + t.auto + " from calibration (auto)" : "")));
      var tb = el("table", "fin ed-est"), hr = el("tr");
      ["Rung", "Steps", "Time", "Tokens"].forEach(function (h) { hr.appendChild(el("th", null, h)); });
      tb.appendChild(hr);
      t.rows.forEach(function (r) {
        var tr = el("tr");
        [r.rung, r.steps, fmtMin(r.minutes), fmtTok(r.tokens)].forEach(function (v, i) { tr.appendChild(el("td", i ? "num" : null, v)); });
        tb.appendChild(tr);
      });
      side.appendChild(tb);
    }
    var sb = doc.getElementById("ed-submit");
    if (sb) { var why = submitWhy(); sb.disabled = !!why; sb.title = why || "Hand the phase to Loopster"; }
    var pv = doc.getElementById("ed-preview"); if (pv) pv.textContent = E.text || render(E.d);
  }
  function submitWhy() {
    var w = writeWhy(); if (w) return w;
    if (E.busy) return "Busy";
    if (!E.lint) return "Checking the plan";
    if (E.lint.errors.length) return "Fix the plan checker's errors first";
    if (E.d.base === "new" && !validSlug(E.d.slug)) return "Give a slug (a-z, 0-9, -)";
    return null;
  }

  // ---------- drawing ----------
  function btn(parent, label, fn, aria, disabled) {
    var b = el("button", "chip", label); b.type = "button";
    if (aria) b.setAttribute("aria-label", aria);
    if (disabled) { b.disabled = true; if (typeof disabled === "string") b.title = disabled; }
    b.addEventListener("click", fn); parent.appendChild(b); return b;
  }
  // ⓘ tips on the editor's fields (OWNER-UX § 6b, 4.6 S002): the page records of tips.js, keyed by field
  var FIELD_TIPS = { "Title": "field:title", "Slug": "field:slug", "Section": "field:section", "Context": "field:context",
    "Step": "field:step", "est": "field:est", "tok": "field:tok", "Files": "field:files", "Verify": "field:verify",
    "Add note": "field:note", "Rung": "field:rung", "tests": "field:tests", "after:": "field:after", "par": "field:par" };
  function fieldTip(after, label, into) {
    var LT = window.LoopTips, key = FIELD_TIPS[label];
    if (LT && key) LT.attach(after, label.replace(/:$/, ""), function () { return LT.lookup(key); }, into ? { into: into, id: key } : { id: key });
  }
  function input(parent, label, value, set, opts) {
    opts = opts || {};
    var lb = el("label", "ed-field" + (opts.cls ? " " + opts.cls : "")), fl = el("span", "field-label", label); lb.appendChild(fl);
    fieldTip(fl, label);
    var i = el(opts.area ? "textarea" : "input");
    if (!opts.area) i.type = "text";
    else i.rows = opts.rows || 2;
    i.value = value || "";
    if (opts.max) i.maxLength = opts.max;
    if (opts.ro) i.readOnly = true;
    if (opts.ph) i.placeholder = opts.ph;
    i.addEventListener("input", function () { set(i.value); changed(); });
    lb.appendChild(i); parent.appendChild(lb); return i;
  }
  function draw() {
    var box = doc.getElementById("editor"); if (!box || !E.d) return;
    var top = (doc.getElementById("ed-main") || {}).scrollTop || 0;
    clear(box); E.cards = [];
    E.nest = nestInfo(E.d, win.LoopNest); // § 6h: read-only nesting, recomputed on every draw
    var head = el("div", "ed-head");
    var h = el("h2", null, "Program editor"); h.id = "ed-title"; head.appendChild(h);
    head.appendChild(el("span", "badge", baseText(E.d.base)));
    head.appendChild(el("span", "muted", E.ctx.name || E.ctx.pid));
    var x = btn(head, "✕ Close", close, "Close the editor"); x.classList.add("ed-close");
    box.appendChild(head);
    var bar = el("div", "ed-bar"); bar.id = "ed-bar"; box.appendChild(bar); drawBar();
    var meta = el("div", "ed-meta"), ro = E.d.base !== "new";
    input(meta, "Title", E.d.title, function (v) {
      var auto = !E.d.slug || E.d.slug === slugify(E.d.title);
      E.d.title = v; if (E.d.base === "new" && auto) { E.d.slug = slugify(v); var s = doc.getElementById("ed-slug"); if (s) s.value = E.d.slug; }
    }, { max: 200, ro: ro });
    var si = input(meta, "Slug", E.d.slug, function (v) { E.d.slug = v.trim(); }, { max: 64, ro: ro, ph: "my-phase", cls: "ed-num" }); si.id = "ed-slug";
    box.appendChild(meta);
    var wrap = el("div", "ed-wrap"), main = el("div", "ed-main"); main.id = "ed-main";
    E.d.sections.forEach(function (sec, i) { drawSection(main, sec, i); });
    if (!running()) btn(main, "+ Section", function () { E.d.sections.push({ title: "T" + (E.d.sections.length + 1) + " — New topic", context: "", blank_before: true, steps: [newStep(nextId(E.d))] }); changed(); draw(); });
    else btn(main, "+ Append step", function () { var s = E.d.sections[E.d.sections.length - 1]; s.steps.push(newStep(nextId(E.d))); changed(); draw(); }, "Append a step at the end of the running phase", writeWhy());
    wrap.appendChild(main);
    var side = el("aside", "ed-side"); side.id = "ed-side"; side.setAttribute("aria-live", "polite"); wrap.appendChild(side);
    box.appendChild(wrap);
    var det = el("details", "ed-prev"); det.appendChild(el("summary", null, "Steps file preview"));
    var pre = el("pre", "ed-pre"); pre.id = "ed-preview"; det.appendChild(pre); box.appendChild(det);
    var foot = el("div", "ctl-btns ed-foot");
    var why = writeWhy();
    btn(foot, "Save draft", save, null, why || false);
    var sb = btn(foot, running() ? "Submit notes and steps" : E.d.base === "new" ? "Submit to the queue" : "Replace the queued phase", submit);
    sb.id = "ed-submit"; sb.classList.add("on");
    if (E.d.id) btn(foot, "Delete draft", delDraft, null, why || false);
    var m = el("span", "ed-msg"); m.id = "ed-msg"; m.setAttribute("role", "status"); paintMsg(m); foot.appendChild(m);
    if (why) foot.appendChild(el("span", "card-sub ctl-why-off", "Saving and submitting: " + why));
    box.appendChild(foot);
    main.scrollTop = top;
    paintChecks();
    if (E.focus) { var f = doc.getElementById(E.focus); if (f) f.focus(); E.focus = null; }
  }
  function drawBar() {
    var bar = doc.getElementById("ed-bar"); if (!bar) return;
    clear(bar);
    if (E.d && E.d.base === "new") {
      var ts = el("select"); ts.setAttribute("aria-label", "Template");
      var o0 = el("option", null, E.templates === null ? "loading templates…" : "Template…"); o0.value = ""; ts.appendChild(o0);
      (E.templates || []).forEach(function (t) { var o = el("option", null, t.name + (t.title ? " — " + t.title : "")); o.value = t.name; ts.appendChild(o); });
      bar.appendChild(ts);
      btn(bar, "Use template", function () { if (ts.value) useTemplate(ts.value); });
      var fi = el("input"); fi.type = "file"; fi.accept = ".md,.txt,text/markdown,text/plain"; fi.className = "ed-file"; fi.setAttribute("aria-label", "Import a steps file");
      fi.addEventListener("change", function () {
        var f = fi.files && fi.files[0]; if (!f) return;
        if (f.size > 256 * 1024) { setMsg("✗ Import: the file is larger than 256 KB", false); return; }
        var rd = new win.FileReader(); rd.onload = function () { importText(String(rd.result || ""), f.name); }; rd.readAsText(f);
      });
      var fl = el("label", "chip ed-filelab", "Import steps file…"); fl.appendChild(fi); bar.appendChild(fl);
    }
    var ds = el("select"); ds.setAttribute("aria-label", "Open a draft");
    var d0 = el("option", null, E.drafts === null ? "loading drafts…" : (E.drafts.length ? "Open draft (" + E.drafts.length + ")…" : "No saved drafts")); d0.value = ""; ds.appendChild(d0);
    (E.drafts || []).forEach(function (r) {
      var o = el("option", null, (r.title || r.id) + " · " + baseText(r.base) + " · " + r.steps + " step(s)" + (r.lint && r.lint.errors ? " · " + r.lint.errors + " error(s)" : ""));
      o.value = r.id; ds.appendChild(o);
    });
    ds.addEventListener("change", function () { if (ds.value && (!E.dirty || win.confirm("Open the draft? Unsaved changes are lost."))) loadDraft(ds.value); });
    bar.appendChild(ds);
  }
  function drawSection(main, sec, si) {
    var box = el("section", "ed-sec"); box.setAttribute("aria-label", "Section " + (si + 1));
    var hd = el("div", "ed-sec-head"), ro = running();
    var ti = input(hd, "Section", sec.title, function (v) { sec.title = v; }, { max: 200, ro: ro, cls: "ed-wide" }); ti.id = "ed-sec-" + si;
    ti.addEventListener("keydown", function (ev) { var k = keyMove(ev); if (k && k.kind === "section") { ev.preventDefault(); secMove(si, k.dir); } });
    if (!ro) {
      btn(hd, "↑", function () { secMove(si, -1); }, "Move section " + (si + 1) + " up", si === 0);
      btn(hd, "↓", function () { secMove(si, 1); }, "Move section " + (si + 1) + " down", si === E.d.sections.length - 1);
      btn(hd, "+ Step", function () { sec.steps.push(newStep(nextId(E.d))); E.focus = null; changed(); draw(); }, "Add a step to section " + (si + 1));
      btn(hd, "Delete section", function () {
        if (sec.steps.length && !win.confirm("Delete the section and its " + sec.steps.length + " step(s)?")) return;
        E.d.sections.splice(si, 1); changed(); draw();
      }, null, E.d.sections.length === 1 ? "the phase needs a section" : false);
    }
    box.appendChild(hd);
    input(box, "Context", sec.context, function (v) { sec.context = v; }, { area: true, rows: 1, ro: ro, cls: "ed-wide" });
    var list = el("ol", "ed-steps");
    sec.steps.forEach(function (st, i) { list.appendChild(drawStep(st, si, i)); });
    var end = el("li", "ed-drop-end muted small", ro ? "" : "drop here to move a step to the end of this section");
    dropZone(end, function () { return { si: si, ti: sec.steps.length }; });
    list.appendChild(end);
    box.appendChild(list); main.appendChild(box);
  }
  function dropZone(node, where) {
    node.addEventListener("dragover", function (ev) { if (E.drag) { ev.preventDefault(); node.classList.add("ed-over"); } });
    node.addEventListener("dragleave", function () { node.classList.remove("ed-over"); });
    node.addEventListener("drop", function (ev) {
      ev.preventDefault(); node.classList.remove("ed-over");
      if (!E.drag) return;
      var pos = moveTo(E.d, E.drag, where()); E.drag = null;
      if (pos) { E.focus = "ed-st-" + pos.si + "-" + pos.ti; changed(); draw(); }
    });
  }
  function drawStep(st, si, ti) {
    var li = el("li", "ed-step"), can = editable(si, ti), ro = !can;
    li.id = "ed-st-" + si + "-" + ti; li.tabIndex = 0;
    li.setAttribute("aria-label", "Step " + st.id + (ro ? " (read-only)" : ". Alt+Up or Alt+Down moves it; Alt+Shift moves its section."));
    if (st.mark !== " ") li.classList.add("ed-ticked");
    if (!running() && !ro) {
      li.draggable = true;
      li.addEventListener("dragstart", function (ev) { E.drag = { si: si, ti: ti }; try { ev.dataTransfer.setData("text/plain", st.id); ev.dataTransfer.effectAllowed = "move"; } catch (e) { /* old browser */ } });
      li.addEventListener("dragend", function () { E.drag = null; });
      dropZone(li, function () { return { si: si, ti: ti }; });
      li.addEventListener("keydown", function (ev) {
        var k = keyMove(ev); if (!k) return;
        ev.preventDefault();
        if (k.kind === "section") return secMove(si, k.dir);
        var pos = moveStep(E.d, si, ti, k.dir);
        if (pos) { E.focus = "ed-st-" + pos.si + "-" + pos.ti; changed(); draw(); }
      });
    }
    var hd = el("div", "ed-step-head");
    if (!running() && !ro) hd.appendChild(el("span", "ed-grip", "⠿"));
    hd.appendChild(el("strong", "ed-id", st.id));
    if (st.mark === "x") hd.appendChild(el("span", "badge", "done"));
    if (st.mark === "~") hd.appendChild(el("span", "badge", "deferred"));
    var estOut = el("span", "muted small ed-estout"); hd.appendChild(estOut);
    if (!running() && !ro) {
      btn(hd, "↑", function () { var p = moveStep(E.d, si, ti, -1); if (p) { E.focus = "ed-st-" + p.si + "-" + p.ti; changed(); draw(); } }, "Move " + st.id + " up");
      btn(hd, "↓", function () { var p = moveStep(E.d, si, ti, 1); if (p) { E.focus = "ed-st-" + p.si + "-" + p.ti; changed(); draw(); } }, "Move " + st.id + " down");
    }
    if (can) btn(hd, "Delete", function () {
      E.d.sections[si].steps.splice(ti, 1);
      steps(E.d).forEach(function (x) { x.st.after = (x.st.after || []).filter(function (a) { return a !== st.id; }); });
      changed(); draw();
    }, "Delete " + st.id);
    li.appendChild(hd);
    var nst = (E.nest || {})[st.id], ntx = nestText(nst);
    if (nst && nst.depth) { li.classList.add("ed-sub", "ed-d" + Math.min(nst.depth, 4)); li.setAttribute("data-depth", String(nst.depth)); }
    if (ntx) li.appendChild(el("p", "muted small ed-nest", (nst.depth ? "↳ " : "") + ntx));
    if (st.tag_raw && can) li.appendChild(el("p", "muted small", "Tag kept as written: " + st.tag_raw + " (editing a tag field replaces it)."));
    if (ro) {
      li.appendChild(el("p", "ed-ro-line", stepLine(st)));
      (st.notes || []).forEach(function (n) { if (n.trim()) li.appendChild(el("p", "muted small ed-ro-note", n)); });
    } else {
      input(li, "Step", st.text, function (v) { st.text = v; }, { area: true, rows: 2, max: 4000, cls: "ed-wide" });
      var row = el("div", "ed-row");
      var rl = el("label", "ed-field"), rlab = el("span", "field-label", "Rung"); rl.appendChild(rlab); fieldTip(rlab, "Rung");
      var rs = el("select"), rungs = (E.ctx.ladder || []).slice();
      if (st.rung && rungs.indexOf(st.rung) < 0) rungs.push(st.rung);
      var r0 = el("option", null, "(none)"); r0.value = ""; rs.appendChild(r0);
      rungs.forEach(function (r) { var o = el("option", null, r); o.value = r; rs.appendChild(o); });
      rs.value = st.rung || "";
      rs.addEventListener("change", function () { setField(st, "rung", rs.value); changed(); });
      rl.appendChild(rs); row.appendChild(rl);
      var c = { st: st, card: li, estOut: estOut };
      c.estIn = input(row, "est", st.est, function (v) { setField(st, "est", v.trim()); }, { max: 20, cls: "ed-num", ph: "auto" });
      c.tokIn = input(row, "tok", st.tok, function (v) { setField(st, "tok", v.trim()); }, { max: 20, cls: "ed-num", ph: "auto" });
      var tl = el("label", "ed-field"), tlab = el("span", "field-label", "tests"); tl.appendChild(tlab); fieldTip(tlab, "tests");
      var ts = el("select"), tlv = TESTS_LEVELS.slice();
      if (st.tests && tlv.indexOf(st.tests) < 0) tlv.push(st.tests);
      var t0 = el("option", null, "(platform setting)"); t0.value = ""; ts.appendChild(t0);
      tlv.forEach(function (v) { var o = el("option", null, v); o.value = v; ts.appendChild(o); });
      ts.value = st.tests || ""; ts.className = "ed-tests";
      ts.addEventListener("change", function () { setField(st, "tests", ts.value); changed(); });
      tl.appendChild(ts); row.appendChild(tl);
      var pl = el("label", "ed-check"), pc = el("input"); pc.type = "checkbox"; pc.checked = !!st.par;
      pc.addEventListener("change", function () { setField(st, "par", pc.checked); changed(); });
      pl.appendChild(pc); pl.appendChild(doc.createTextNode(" par")); row.appendChild(pl); fieldTip(null, "par", pl);
      var choices = afterChoices(E.d, si, ti);
      if (choices.length) {
        var al = el("label", "ed-field"), alab = el("span", "field-label", "after:"); al.appendChild(alab); fieldTip(alab, "after:");
        var as = el("select"); as.multiple = true; as.size = Math.min(4, choices.length);
        choices.forEach(function (id) { var o = el("option", null, id); o.value = id; o.selected = (st.after || []).indexOf(id) >= 0; as.appendChild(o); });
        as.addEventListener("change", function () {
          setField(st, "after", Array.prototype.filter.call(as.options, function (o) { return o.selected; }).map(function (o) { return o.value; }));
          changed();
        });
        al.appendChild(as); row.appendChild(al);
      }
      li.appendChild(row);
      input(li, "Files", st.files, function (v) { st.files = v; }, { max: 2000, cls: "ed-wide" });
      input(li, "Verify", st.verify, function (v) { st.verify = v; }, { max: 2000, cls: "ed-wide" });
      E.cards.push(c);
    }
    if (ro && running() && st.mark === " ") { // § 9.1: notes under pending steps of the running phase
      var nf = el("div", "ed-row");
      var ni = input(nf, "Add note", "", function () { /* sent by the button */ }, { max: 1000, cls: "ed-wide" });
      btn(nf, "Add note", function () {
        var t = ni.value.replace(/\s+/g, " ").trim(); if (!t) { ni.focus(); return; }
        st.notes = (st.notes || []).concat([noteLine(t, new Date().toISOString().slice(0, 10))]); changed(); draw();
      }, "Add a note under " + st.id, writeWhy());
      li.appendChild(nf);
    }
    if (ro) E.cards.push({ st: st, card: li, estOut: estOut });
    var iss = el("ul", "ed-iss"); li.appendChild(iss); E.cards[E.cards.length - 1].iss = iss;
    return li;
  }
  function secMove(si, dir) {
    if (running()) return;
    var j = moveSection(E.d, si, dir);
    if (j !== null) { E.focus = "ed-sec-" + j; changed(); draw(); }
  }

  // ---------- templates, import, save, submit ----------
  function replaceWith(d, what) {
    if (E.dirty && !win.confirm("Replace the phase in the editor with " + what + "?")) return;
    d.id = E.d.id; d.rev = E.d.rev; d.base = "new"; d.base_sha256 = "";
    if (!d.slug) d.slug = slugify(d.title);
    E.d = d; changed(); draw();
  }
  function importText(text, what) {
    E.ctx.post("/api/draft/check", { p: E.ctx.pid, text: text }).then(function (r) {
      if (!r.ok || !r.data.draft) { setMsg("✗ Import " + what + ": " + errOf(r), false); return; }
      replaceWith(r.data.draft, what); setMsg("✓ Imported " + what + ": fill in its placeholders", true);
    });
  }
  function useTemplate(name) {
    get(q("/api/template", { name: name })).then(function (r) {
      if (!r.ok) { setMsg("✗ Template " + name + ": " + errOf(r), false); return; }
      importText(r.data.text || "", "template " + name);
    });
  }
  function save(then) {
    if (E.busy) return;
    E.busy = true; setMsg("Saving…", true);
    var body = { p: E.ctx.pid, op: "save", draft: E.d };
    if (E.d.id) body.rev = E.d.rev;
    E.ctx.post("/api/draft", body).then(function (r) {
      E.busy = false;
      if (!r.ok) { setMsg("✗ Save refused: " + errOf(r), false); return; }
      E.d.id = r.data.id || E.d.id; E.d.rev = r.data.rev; E.d.updated = r.data.updated; E.dirty = false;
      loadLists();
      if (typeof then === "function") then(); else { setMsg("✓ Draft saved", true); draw(); }
    });
  }
  function submit() {
    var why = submitWhy(); if (why) { setMsg("✗ " + why, false); return; }
    if (E.d.base === "new") { // ids are renumbered for a new phase, kept for a queued one (§ 9.4)
      var map = renumber(E.d), moved = Object.keys(map).filter(function (k) { return map[k] !== k; });
      if (moved.length) { E.dirty = true; draw(); }
    }
    var go = function () {
      E.busy = true; setMsg("Submitting…", true);
      E.ctx.post("/api/draft/submit", { p: E.ctx.pid, d: E.d.id, rev: E.d.rev, target: target(E.d) }).then(function (r) {
        E.busy = false;
        if (!r.ok) {
          var errs = r.data && r.data.errors;
          if (errs) { E.lint = { errors: errs, warnings: [] }; paintChecks(); }
          setMsg("✗ Submit refused: " + errOf(r), false); return;
        }
        E.dirty = false; setMsg("✓ Handed to Loopster" + (running() ? " (" + ((r.data.results || []).length) + " request(s))" : ""), true);
        if (E.ctx.onChange) E.ctx.onChange();
        if (running()) loadBase("running");
      });
    };
    var run = function () { if (E.dirty || !E.d.id) save(go); else go(); };
    if (E.ctx.confirmSubmit) E.ctx.confirmSubmit(E.d, run); else run();
  }
  function delDraft() {
    if (!E.d.id || !win.confirm("Delete this draft?")) return;
    E.ctx.post("/api/draft", { p: E.ctx.pid, op: "delete", d: E.d.id, rev: E.d.rev }).then(function (r) {
      if (!r.ok) { setMsg("✗ Delete refused: " + errOf(r), false); return; }
      E.dirty = false; loadLists(); E.d = blankDraft(); draw(); schedule(0); setMsg("✓ Draft deleted", true);
    });
  }

  api.open = open; api.close = close;
  return api;
});
