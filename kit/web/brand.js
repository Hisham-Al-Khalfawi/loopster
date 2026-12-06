"use strict";
/* Brand (OWNER-UX § 6c): the Loopster name, the author credit and the About popover of the header lockup.
   The lockup itself is static HTML (three CSS-masked layers: body, claws in a glow wrapper, word; app.css), so it
   shows before any script runs. This file builds the About popover behind the lockup button #about-open:
   version (read from #brand-ver, filled by the page script from /api/config), author, licence and, once the
   repository is public, its link (REPO stays empty until then). Text only (textContent), no inline style (CSP).
   Browser: window.LoopBrand {NAME, AUTHOR, aboutRows(version)}; Node tests: module.exports (pure parts). */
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

  // ---- logo state (OWNER-UX § 6c "Logo state") ----
  // logoState(view) → {state: none|running|warn|stopped, reason}. view = {platforms: [/api/platforms rows:
  // name, runner_active, step, steps_done, steps_total, stop_flag, hold, wait {kind, reason}], plan: the plan-usage
  // record {five_hour, seven_day: {used_percentage, resets_at}}, conn: live|reconnecting|lost, now: epoch s}.
  // The worst state over every listed loop wins: red (stopped) > amber (warn) > purple (running) > none.
  var LOGO_WORDS = { none: "No glow", running: "Purple", warn: "Amber", stopped: "Red" };
  var RED_WAITS = { usage: "waiting out a usage limit", env: "environment fault back-off", budget: "budget reached",
    guard: "waiting at the plan-usage guard", blocked: "waiting on blocked steps", gate: "waiting for your answers at a stage gate",
    hold: "paused by the owner" };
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
  function logoState(view) {
    view = view || {};
    var plats = Array.isArray(view.platforms) ? view.platforms : [], now = Number(view.now) || 0;
    var red = [], amber = [], running = [];
    if (view.conn === "lost") red.push("connection to the server lost");
    WINDOWS.forEach(function (w) {
      var p = pctOf(view.plan, w[0], now);
      if (p === null) return;
      if (p >= 100) red.push("usage limit reached (" + w[1] + " at " + Math.round(p) + "%)");
      else if (p >= 90) amber.push(w[1] + " at " + Math.round(p) + "% of the plan");
    });
    plats.forEach(function (p) {
      if (!p || typeof p !== "object") return;
      var name = String(p.name || p.id || "a loop"), pend = pendingOf(p), alive = !!p.runner_active;
      var kind = alive && p.wait && typeof p.wait === "object" ? String(p.wait.kind || "") : "";
      var why = null;
      if (pend && p.stop_flag) why = "stopped by the user (stop flag)";
      else if (pend && kind && RED_WAITS[kind]) why = RED_WAITS[kind];
      else if (pend && p.hold) why = RED_WAITS.hold;
      else if (pend && !alive) why = "runner not running with " + pend + " step" + (pend === 1 ? "" : "s") + " pending (crashed or killed?)";
      else if (!pend && alive && kind === "usage") why = RED_WAITS.usage;
      if (why) red.push(name + " " + why);
      else if (alive) running.push(name + " running" + (p.step ? " " + p.step : ""));
    });
    var more = function (n) { return n ? "; " + n + " loop" + (n === 1 ? "" : "s") + " running" : ""; };
    if (red.length) return { state: "stopped", reason: "Red: " + listed(red) + more(running.length) };
    if (amber.length) return { state: "warn", reason: "Amber: " + listed(amber) + more(running.length) };
    if (running.length) return { state: "running", reason: "Purple: " + listed(running) };
    return { state: "none", reason: "No glow: no loop running and no steps pending" };
  }

  var api = { NAME: NAME, AUTHOR: AUTHOR, LICENSE: LICENSE, REPO: REPO, aboutRows: aboutRows,
    LOGO_WORDS: LOGO_WORDS, logoState: logoState };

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

    // Logo state (§ 6c): the page script calls paintLogo(logoState(view)) whenever its data changes. The claws
    // wrapper glows through [data-state] (app.css); the reason goes to the logo tooltip, the lockup button's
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
    api.paintLogo = function (res) {
      var logo = doc.getElementById("logo"), about = doc.getElementById("about-open");
      if (!logo || !res || !LOGO_WORDS[res.state]) return;
      var key = res.state + "|" + res.reason;
      if (key === last) return;
      last = key;
      logo.setAttribute("data-state", res.state);
      logo.title = res.reason;
      if (about) about.setAttribute("aria-label", "About " + NAME + ". Logo: " + res.reason);
      if (!tipBtn) tipBuild(about || logo);
      var head = res.reason.indexOf(": "), word = head > 0 ? res.reason.slice(0, head) : LOGO_WORDS[res.state];
      while (tip.firstChild) tip.removeChild(tip.firstChild);
      tip.appendChild(el("strong", null, "Logo: " + word));
      tip.appendChild(el("p", null, head > 0 ? res.reason.slice(head + 2) : res.reason));
      tip.appendChild(el("p", "muted", "Red: a loop stopped with steps left, a usage limit reached or the connection lost. " +
        "Amber: plan usage at 90% or more. Purple glow: a loop is running. No glow: nothing running or pending."));
    };
  };

  return api;
});
