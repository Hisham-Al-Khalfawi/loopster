"use strict";
/* Brand (OWNER-UX § 6c): the Loopster name, the author credit and the About popover of the header lockup.
   The lockup itself is static HTML (three CSS-masked layers: body, claws in a glow wrapper, word; app.css), so it
   shows before any script runs. This file builds the About popover behind the lockup button #about-open:
   version (read from #brand-ver, filled by the page script from /api/config), author, licence and, once the
   repository is public, its link (REPO stays empty until then). Text only (textContent), no inline style (CSP).
   Browser: window.LoopBrand {NAME, AUTHOR, aboutRows(version), logoState(view), paintLogo(res), paintParts(el, body,
   claws)}; Node tests: module.exports (pure parts). */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else { root.LoopBrand = api; api.boot(root); }
})(typeof window !== "undefined" ? window : this, function () {
  var NAME = "Loopster", AUTHOR = "Hisham Al-Khalfawi", LICENSE = "MIT", REPO = "";

  // The About rows: [label, text, href?]. version: "4.3.0" or "v4.3.0" or empty (not known yet).
  function aboutRows(version) {
    var v = String(version || "").trim().replace(/^v/i, "");
    var rows = [["Version", v ? "v" + v : "unknown"], ["Author", AUTHOR], ["Licence", LICENSE]];
    if (REPO) rows.push(["Source", REPO, REPO]);
    return rows;
  }

  // ---- logo state (OWNER-UX § 6c; per project, with the paused state: § 6c.2 A–C, 4.4 S020) ----
  // logoState(view) → {body: {state, reason}, claws: {state, reason}, reason: "Body: …. Claws: …."}; state is
  // none|running|paused|warn|stopped. view = {platforms: [/api/platforms rows: id, name, monitored, runner_active, step,
  // steps_done, steps_total, stop_flag, hold, stop_after, wait {kind}], plan: the plan-usage record {five_hour,
  // seven_day: {used_percentage, resets_at}}, conn: live|reconnecting|lost, now: epoch s, selected: the platform id the
  // page shows or null (hub, sessions), toggles: view.logo.watch {body: {running, paused, warn, stopped}, claws: {…}}}.
  // The body shows the selected project, the claws the worst over the OTHER monitored projects (no other: the body's
  // facts with the claws' own switches); without a selected project both show every monitored project. Account-wide
  // conditions (plan usage, a lost connection) count on both parts. Worst first: LOGO_ORDER, then none.
  var LOGO_WORDS = { none: "No glow", running: "Purple", paused: "Grey", warn: "Amber", stopped: "Red" };
  var LOGO_ORDER = ["stopped", "warn", "paused", "running"];
  var RED_WAITS = { usage: "waiting out a usage limit", env: "environment fault back-off", budget: "budget reached",
    guard: "waiting at the plan-usage guard", blocked: "waiting on blocked steps", gate: "waiting for your answers at a stage gate" };
  var WINDOWS = [["five_hour", "5-hour session"], ["seven_day", "weekly"]];
  function pctOf(plan, key, now) {
    var w = plan && plan[key];
    if (!w || typeof w !== "object") return null;
    var p = Number(w.used_percentage), r = Number(w.resets_at);
    if (!isFinite(p)) return null;
    if (isFinite(r) && r > 0 && now && r <= now) return null; // the window has reset since the record was written
    return p;
  }
  function pendingOf(p) {
    var n = Number(p.steps_total) - Number(p.steps_done);
    return isFinite(n) && n > 0 ? n : 0;
  }
  function listed(items) { // at most three, then "and <n> more"
    var out = items.slice(0, 3);
    if (items.length > 3) out.push("and " + (items.length - 3) + " more");
    return out.join("; ");
  }
  function nameOf(p) { return String(p.name || p.id || "a loop"); }
  // One project's state (§ 6c.2 B table, first match wins) → {state, why} (why names the project) or null (none).
  function projectState(p) {
    var name = nameOf(p), pend = pendingOf(p), alive = !!p.runner_active;
    var kind = alive && p.wait && typeof p.wait === "object" ? String(p.wait.kind || "") : "";
    if (alive && pend && RED_WAITS[kind]) return { state: "stopped", why: name + " stopped (" + RED_WAITS[kind] + ")" };
    if (alive && !pend && kind === "usage") return { state: "stopped", why: name + " stopped (" + RED_WAITS.usage + ")" };
    var userStop = p.stop_flag ? "stop flag" : (p.hold || kind === "hold") ? "owner hold" : (!alive && p.stop_after) ? "stopped after its program" : "";
    if (pend && !alive && !userStop) {
      return { state: "stopped", why: name + " stopped (runner not running with " + pend + " step" + (pend === 1 ? "" : "s") +
        " pending: crashed or killed?)" };
    }
    if (pend && userStop) {
      return { state: "paused", why: name + " paused by the user (" + userStop + ")" +
        (alive && p.stop_flag ? ", stopping after " + (p.step || "its step") : "") };
    }
    if (alive) return { state: "running", why: name + " running" + (p.step ? " " + p.step : "") };
    return null;
  }
  function accountWide(view, now) { // machine facts, not read from any project's loop
    var out = [];
    if (view.conn === "lost") out.push({ state: "stopped", why: "connection to the server lost" });
    WINDOWS.forEach(function (w) {
      var p = pctOf(view.plan, w[0], now);
      if (p === null) return;
      if (p >= 100) out.push({ state: "stopped", why: "usage limit reached (" + w[1] + " at " + Math.round(p) + "%)" });
      else if (p >= 90) out.push({ state: "warn", why: w[1] + " at " + Math.round(p) + "% of the plan" });
    });
    return out;
  }
  // The state of one part from its candidates and its switches (missing switch = on); idle: the none reason.
  function pickPart(cands, sw, partName, idle) {
    sw = sw && typeof sw === "object" ? sw : {};
    var off = [];
    for (var i = 0; i < LOGO_ORDER.length; i++) {
      var s = LOGO_ORDER[i], hits = cands.filter(function (c) { return c.state === s; });
      if (!hits.length) continue;
      if (sw[s] === false) { off.push(s); continue; }
      return { state: s, reason: listed(hits.map(function (c) { return c.why; })) };
    }
    if (off.length) {
      var words = off.length === 1 ? off[0] : off.slice(0, -1).join(", ") + " and " + off[off.length - 1];
      return { state: "none", reason: "nothing shown (" + words + (off.length === 1 ? " is" : " are") + " switched off for the " + partName + ")" };
    }
    return { state: "none", reason: idle };
  }
  function logoState(view) {
    view = view || {};
    var now = Number(view.now) || 0, tg = view.toggles && typeof view.toggles === "object" ? view.toggles : {};
    var rows = (Array.isArray(view.platforms) ? view.platforms : []).filter(function (p) { return p && typeof p === "object"; });
    var mon = rows.filter(function (p) { return p.monitored !== false; });
    var acct = accountWide(view, now), hasSel = view.selected !== null && view.selected !== undefined && view.selected !== "";
    var states = function (list) {
      return list.map(projectState).filter(function (x) { return x; });
    };
    var body, claws;
    if (!hasSel) { // hub and sessions pages: every monitored project of this machine on both parts
      var all = acct.concat(states(mon)), idle = "no loop running and no steps pending";
      body = pickPart(all, tg.body, "body", idle);
      claws = pickPart(all, tg.claws, "claws", idle);
    } else {
      var selRow = rows.filter(function (p) { return p.id === view.selected; })[0];
      var bodyRows = selRow && selRow.monitored !== false ? [selRow] : [];
      var bodyIdle = !selRow ? "no project selected" : selRow.monitored === false ? nameOf(selRow) + " is not monitored"
        : nameOf(selRow) + " not running and no steps pending";
      var bodyCands = acct.concat(states(bodyRows));
      body = pickPart(bodyCands, tg.body, "body", bodyIdle);
      var others = mon.filter(function (p) { return p.id !== view.selected; });
      if (others.length) {
        claws = pickPart(acct.concat(states(others)), tg.claws, "claws", "no other project running and no steps pending");
      } else { // no other monitored project: the body's facts with the claws' own switches
        claws = pickPart(bodyCands, tg.claws, "claws", bodyIdle);
        claws.reason = claws.state === body.state && claws.reason === body.reason
          ? "same as the body (no other monitored project)" : claws.reason + " (no other monitored project)";
      }
    }
    return { body: body, claws: claws, reason: "Body: " + body.reason + ". Claws: " + claws.reason + "." };
  }

  var api = { NAME: NAME, AUTHOR: AUTHOR, LICENSE: LICENSE, REPO: REPO, aboutRows: aboutRows,
    LOGO_WORDS: LOGO_WORDS, LOGO_ORDER: LOGO_ORDER, logoState: logoState, projectState: projectState };

  api.boot = function (win) {
    var doc = win.document, btn = null, pop = null, list = null;
    function el(tag, cls, text) {
      var e = doc.createElement(tag);
      if (cls) e.className = cls;
      if (text !== undefined) e.textContent = text;
      return e;
    }
    function isOpen() { return !!(pop && !pop.hidden); }
    function close(refocus) {
      if (!isOpen()) return;
      pop.hidden = true; btn.setAttribute("aria-expanded", "false");
      if (refocus) btn.focus();
    }
    function fill() {
      var ver = doc.getElementById("brand-ver");
      while (list.firstChild) list.removeChild(list.firstChild);
      aboutRows(ver ? ver.textContent : "").forEach(function (r) {
        list.appendChild(el("dt", null, r[0]));
        var dd = el("dd");
        if (r[2]) { var a = el("a", null, r[1]); a.href = r[2]; a.rel = "noopener noreferrer"; dd.appendChild(a); }
        else dd.textContent = r[1];
        list.appendChild(dd);
      });
    }
    function open() {
      fill();
      pop.hidden = false; btn.setAttribute("aria-expanded", "true");
      pop.focus();
    }
    function build() {
      btn = doc.getElementById("about-open");
      if (!btn) return;
      pop = el("div", "about-pop");
      pop.id = "about-pop"; pop.hidden = true; pop.tabIndex = -1;
      pop.setAttribute("role", "dialog"); pop.setAttribute("aria-label", "About " + NAME);
      pop.appendChild(el("h2", "about-h", NAME));
      pop.appendChild(el("p", "about-sub muted", "The autonomous loop for Claude Code, by " + AUTHOR + "."));
      list = el("dl", "about-list");
      pop.appendChild(list);
      btn.parentNode.appendChild(pop);
      btn.setAttribute("aria-controls", pop.id);
      btn.addEventListener("click", function () { if (isOpen()) close(false); else open(); });
      pop.addEventListener("keydown", function (e) {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(true); }
      });
      doc.addEventListener("click", function (e) {
        if (isOpen() && !pop.contains(e.target) && !btn.contains(e.target)) close(false);
      });
      doc.addEventListener("focusin", function (e) {
        if (isOpen() && !pop.contains(e.target) && !btn.contains(e.target)) close(false);
      });
    }
    if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", build); else build();

    // Logo state (§ 6c, § 6c.2): the page script calls paintLogo(logoState(view)) whenever its data changes. The body
    // and claws wrappers glow through [data-state] (app.css); the reason goes to the logo tooltip, the lockup button's
    // aria-label and an ⓘ tip button beside the lockup (made on the first call, so pages without loop data
    // keep a plain logo).
    var tipBtn = null, tip = null, last = "";
    function tipClose(refocus) {
      if (!tip || tip.hidden) return;
      tip.hidden = true; tipBtn.setAttribute("aria-expanded", "false");
      if (refocus) tipBtn.focus();
    }
    function tipBuild(after) {
      tipBtn = el("button", "logo-tip-btn", "i"); // drawn as ⓘ by app.css (no font needs the ⓘ glyph)
      tipBtn.type = "button"; tipBtn.id = "logo-tip-btn";
      tipBtn.setAttribute("aria-label", "Why the logo has this colour"); tipBtn.setAttribute("aria-expanded", "false");
      tip = el("div", "logo-tip");
      tip.id = "logo-tip"; tip.hidden = true; tip.tabIndex = -1; tip.setAttribute("role", "note");
      tipBtn.setAttribute("aria-controls", tip.id);
      after.parentNode.insertBefore(tipBtn, after.nextSibling);
      tipBtn.parentNode.insertBefore(tip, tipBtn.nextSibling);
      tipBtn.addEventListener("click", function () {
        if (!tip.hidden) return tipClose(false);
        tip.hidden = false; tipBtn.setAttribute("aria-expanded", "true");
      });
      tipBtn.addEventListener("keydown", function (e) { if (e.key === "Escape" && !tip.hidden) { e.preventDefault(); tipClose(true); } });
      tip.addEventListener("keydown", function (e) { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); tipClose(true); } });
      doc.addEventListener("click", function (e) {
        if (!tip.hidden && !tip.contains(e.target) && !tipBtn.contains(e.target)) tipClose(false);
      });
    }
    // paintLogo(res): data-state on the body and claws layers and their glow wrappers (app.css paints and glows them),
    // the reasons in words on the tooltip, the lockup button's aria-label and the ⓘ tip (§ 6c.2 "Words").
    api.paintLogo = function (res) {
      var logo = doc.getElementById("logo"), about = doc.getElementById("about-open");
      if (!logo || !res || !res.body || !res.claws || !LOGO_WORDS[res.body.state] || !LOGO_WORDS[res.claws.state]) return;
      var key = res.body.state + "|" + res.claws.state + "|" + res.reason;
      if (key === last) return;
      last = key;
      paintParts(logo, res.body.state, res.claws.state);
      logo.title = res.reason;
      if (about) about.setAttribute("aria-label", "About " + NAME + ". Logo: " + res.reason);
      if (!tipBtn) tipBuild(about || logo);
      while (tip.firstChild) tip.removeChild(tip.firstChild);
      tip.appendChild(el("strong", null, "Logo: body " + LOGO_WORDS[res.body.state].toLowerCase() + ", claws " +
        LOGO_WORDS[res.claws.state].toLowerCase()));
      tip.appendChild(el("p", null, "Body: " + res.body.reason + "."));
      tip.appendChild(el("p", null, "Claws: " + res.claws.reason + "."));
      TIP_LINES.forEach(function (t) { tip.appendChild(el("p", "muted", t)); });
      tip.appendChild(el("p", "muted", "The body shows the project on screen; the claws show your other projects."));
    };
    // watchLogo(get): the logo of pages without a selected project (hub, sessions; § 6c.2 A): every 20 s
    // /api/platforms and /api/config (plan usage), both parts over every monitored project of this machine.
    // get(path) → a promise of the JSON (the page's own reader, with its token). A request that never reached the
    // server counts as a lost connection; an HTTP error (no token, …) only leaves the projects out.
    api.watchLogo = function (get, every) {
      var plats = null, plan = null, conn = "live";
      function toggles() {
        var V = win.LoopView, v = V && V.get ? V.get() : null;
        return v && v.logo ? v.logo.watch : null;
      }
      function paint() {
        if (plats === null) return;
        api.paintLogo(logoState({ platforms: plats, plan: plan, conn: conn, now: Date.now() / 1000, selected: null, toggles: toggles() }));
      }
      function failed(e) { return !(e && (e.http || e.status)); }
      function load() {
        if (doc.visibilityState === "hidden") return;
        Promise.all([
          get("/api/platforms").then(function (l) { plats = Array.isArray(l) ? l : []; conn = "live"; },
            function (e) { if (failed(e)) conn = "lost"; if (plats === null) plats = []; }),
          get("/api/config").then(function (c) { plan = (c && c.plan) || null; }, function () {})
        ]).then(paint);
      }
      load();
      win.setInterval(load, every || 20000);
      win.addEventListener("loopweb:view", paint); // the View menu's switches and colours
      doc.addEventListener("visibilitychange", function () { if (doc.visibilityState === "visible") load(); });
    };
  };
  // Sets data-state on a logo element's two parts (layers and glow wrappers); the View menu's preview uses it too.
  function paintParts(logo, bodyState, clawsState) {
    logo.setAttribute("data-state", bodyState);
    var set = function (sel, s) {
      var list = logo.querySelectorAll(sel);
      for (var i = 0; i < list.length; i++) list[i].setAttribute("data-state", s);
    };
    set(".logo-glow-body, .logo-body", bodyState);
    set(".logo-glow-claws, .logo-claws", clawsState);
  }
  var TIP_LINES = ["Red (stopped): a loop stopped with steps left (crash, a fault, a limit, a gate), a usage limit reached or the connection lost.",
    "Amber: plan usage at 90% or more.", "Grey (paused): you stopped or paused a loop that still has steps left.",
    "Purple glow: a loop is running.", "No glow: nothing running and nothing pending."];
  api.paintParts = paintParts;
  api.TIP_LINES = TIP_LINES;

  return api;
});
