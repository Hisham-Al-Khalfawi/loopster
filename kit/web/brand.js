"use strict";
/* Brand (OWNER-UX § 6c): the Loopster name, the author credit and the About popover of the header lockup.
   The lockup itself is static HTML (CSS-masked layers: the body, the upper and the lower claw, each
   claw in a glow wrapper, the word; app.css), so it
   shows before any script runs. This file builds the About popover behind the lockup button #about-open:
   version (read from #brand-ver, filled by the page script from /api/config), author, licence and, once the
   repository is public, its link (REPO stays empty until then). Text only (textContent), no inline style (CSP).
   Browser: window.LoopBrand {NAME, AUTHOR, aboutRows(version), logoState(view), paintLogo(res), paintParts(el, upper,
   lower, word, body)}; Node tests: module.exports (pure parts). */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else { root.LoopBrand = api; api.boot(root); }
})(typeof window !== "undefined" ? window : this, function () {
  var NAME = "Loopster", AUTHOR = "Hisham Al-Khalfawi", LICENSE = "Personal, non-commercial use", REPO = "";

  // The About rows: [label, text, href?]. version: "4.3.0" or "v4.3.0" or empty (not known yet).
  function aboutRows(version) {
    var v = String(version || "").trim().replace(/^v/i, "");
    var rows = [["Version", v ? "v" + v : "unknown"], ["Author", AUTHOR], ["Licence", LICENSE]];
    if (REPO) rows.push(["Source", REPO, REPO]);
    return rows;
  }

  // ---- logo state (OWNER-UX § 6c; per project, with the paused state: § 6c.2 A–C, 4.4 S020; claws split 2026-12-07) ----
  // logoState(view) → {body, upper: {state, reason}, lower: {state, reason}, reason: "Body: …. Upper claw: …. Lower claw: …."}; state is
  // none|running|paused|stopping|warn|stopped. view = {platforms: [/api/platforms rows: id, name, monitored, runner_active, step,
  // steps_done, steps_total, stop_flag, hold, stop_after, stop_pending {kind: upgrade, at}, wait {kind}], plan: the plan-usage record {five_hour,
  // seven_day: {used_percentage, resets_at}}, conn: live|reconnecting|lost, now: epoch s, selected: the platform id the
  // page shows or null (hub, sessions), toggles: view.logo.watch {upper: {running, paused, warn, stopped}, lower: {…}, health: {warn, stopped}} (body: {state, reason},
  // none|warn|stopped, from runner_stopped / machine_health / env waits; a red body forces the upper claw red),
  // warnPct: the machine's plan-usage warning level (/api/config warn_usage_pct; missing → 90)}; the result also
  // carries warnPct (the level used, for the ⓘ tip).
  // The body keeps the brand colours (no state, no glow). The upper claw shows the selected project, the lower claw the
  // worst over the OTHER monitored projects (no other: the upper claw's facts with the lower claw's own switches);
  // without a selected project both claws show every monitored project. Account-wide conditions (plan usage, a lost
  // connection) count on both claws. Worst first: LOGO_ORDER, then none.
  var LOGO_WORDS = { none: "No glow", running: "Purple", paused: "Grey", stopping: "Pink", warn: "Amber", stopped: "Red" };
  var LOGO_ORDER = ["stopped", "warn", "stopping", "paused", "running"];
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
  function nameOf(p) { return String(p.name || p.id || "a project"); }
  // One project's state (§ 6c.2 B table, first match wins) → {state, why} (why names the project) or null (none).
  function projectState(p) {
    var name = nameOf(p), pend = pendingOf(p), alive = !!p.runner_active;
    var kind = alive && p.wait && typeof p.wait === "object" ? String(p.wait.kind || "") : "";
    if (alive && pend && RED_WAITS[kind]) return { state: "stopped", why: name + " stopped (" + RED_WAITS[kind] + ")" };
    if (alive && !pend && kind === "usage") return { state: "stopped", why: name + " stopped (" + RED_WAITS.usage + ")" };
    var held = !!(p.hold || kind === "hold");
    // Running but set to stop (kit 4.5, pink): the runner is alive, not held, and a stop flag (start.sh --stop,
    // kill --mode stop) or a stop after the program is set; it stops on its own once the step or program ends.
    // 4.5 S009z: a pending kit upgrade stop (/api/platforms stop_pending {kind: "upgrade", at: step|program}) too.
    var sp = p.stop_pending && typeof p.stop_pending === "object" && p.stop_pending.kind === "upgrade" ? p.stop_pending : null;
    if (alive && !held && (p.stop_flag || p.stop_after || sp)) {
      return { state: "stopping", why: name + " running but set to stop (" + (p.stop_flag
        ? "stop flag: stops after " + (p.step || "its step") : p.stop_after ? "stops after its program"
        : "kit upgrade after " + (sp.at === "program" ? "its program" : p.step || "its step")) + ")" };
    }
    var userStop = p.stop_flag ? "stop flag" : held ? "owner hold" : (!alive && p.stop_after) ? "stopped after its program" : "";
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
  // The plan-usage warning level (4.5 S009t): ONE machine value, the policy key warn_usage_pct (/api/config
  // warn_usage_pct), a whole number 50–99; anything else → the default.
  var WARN_PCT_DEFAULT = 90, WARN_PCT_MIN = 50, WARN_PCT_MAX = 99;
  function warnPct(v) {
    var n = typeof v === "string" && /^\s*\d+\s*$/.test(v) ? parseInt(v, 10) : v;
    return typeof n === "number" && isFinite(n) && Math.floor(n) === n && n >= WARN_PCT_MIN && n <= WARN_PCT_MAX
      ? n : WARN_PCT_DEFAULT;
  }
  function accountWide(view, now) { // machine facts, not read from any project's loop
    var out = [], lvl = warnPct(view.warnPct);
    if (view.conn === "lost") out.push({ state: "stopped", why: "connection to the server lost" });
    WINDOWS.forEach(function (w) {
      var p = pctOf(view.plan, w[0], now);
      if (p === null) return;
      if (p >= 100) out.push({ state: "stopped", why: "usage limit reached (" + w[1] + " at " + Math.round(p) + "%)" });
      else if (p >= lvl) out.push({ state: "warn", why: w[1] + " at " + Math.round(p) + "% (warning at " + lvl + "%)" });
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
  // The body's candidates (LOGO-HEALTH.md § 1): amber for a very busy computer or low disk space (machine-wide), red
  // for a counted project's unexpected stop (P9, only while its runner is not alive) or environment-fault wait.
  // Missing or null fields (an older server) add nothing.
  function healthCands(mon, counted) {
    var out = [], mh = mon.filter(function (p) { return p.machine_health && typeof p.machine_health === "object"; })[0];
    if (mh && mh.machine_health.busy) out.push({ state: "warn", why: "this computer is very busy" });
    if (mh && mh.machine_health.disk_low) out.push({ state: "warn", why: "disk space is low" });
    counted.forEach(function (p) {
      var alive = !!p.runner_active, rs = p.runner_stopped;
      if (!alive && rs && typeof rs === "object") {
        var t = String(rs.text || "").trim();
        out.push({ state: "stopped", why: nameOf(p) + " stopped unexpectedly" + (t ? " (" + t + ")" : "") });
      }
      if (alive && p.wait && typeof p.wait === "object" && p.wait.kind === "env") {
        out.push({ state: "stopped", why: nameOf(p) + " is waiting for a problem on this computer to clear" });
      }
    });
    return out;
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
    var upper, lower;
    if (!hasSel) { // hub and sessions pages: every monitored project of this machine on both claws
      var all = acct.concat(states(mon)), idle = "Loopster is not running and no steps are pending";
      upper = pickPart(all, tg.upper, "upper claw", idle);
      lower = pickPart(all, tg.lower, "lower claw", idle);
    } else {
      var selRow = rows.filter(function (p) { return p.id === view.selected; })[0];
      var selRows = selRow && selRow.monitored !== false ? [selRow] : [];
      var selIdle = !selRow ? "no project selected" : selRow.monitored === false ? nameOf(selRow) + " is not monitored"
        : nameOf(selRow) + " not running and no steps pending";
      var selCands = acct.concat(states(selRows));
      upper = pickPart(selCands, tg.upper, "upper claw", selIdle);
      var others = mon.filter(function (p) { return p.id !== view.selected; });
      if (others.length) {
        lower = pickPart(acct.concat(states(others)), tg.lower, "lower claw", "no other project running and no steps pending");
      } else { // no other monitored project: the upper claw's facts with the lower claw's own switches
        lower = pickPart(selCands, tg.lower, "lower claw", selIdle);
        lower.reason = lower.state === upper.state && lower.reason === upper.reason
          ? "same as the upper claw (no other monitored project)" : lower.reason + " (no other monitored project)";
      }
    }
    // The body shows system health (LOGO-HEALTH.md § 3): machine facts from the first monitored row that has them, and
    // the counted projects' P9 / env wait (the selected project, or every monitored one when none is selected).
    var counted = hasSel ? mon.filter(function (p) { return p.id === view.selected; }) : mon;
    var body = pickPart(healthCands(mon, counted), tg.health, "body", "no health problems");
    if (body.state === "stopped" && upper.state !== "stopped") upper = { state: "stopped", reason: body.reason };
    return { body: body, upper: upper, lower: lower,
      reason: "Body: " + body.reason + ". Upper claw: " + upper.reason + ". Lower claw: " + lower.reason + ".",
      warnPct: warnPct(view.warnPct) };
  }

  // ---- project status dots (OWNER-UX § 6k.3 5, 4.5 S009r) ----
  // projectDot(row, id?) → {state, colourVar, words} for one /api/platforms row: the real state from projectState (the
  // logo's per-state switches never apply), in the logo's state colours (app.css .pdot[data-state]). A project is never
  // warn (plan usage is account-wide, § 6c.2 B). Monitoring off → "off", a hollow grey ring; no row → none, "state not
  // known" (named after id when given).
  var DOT_VARS = { none: "--body-none", running: "--claw-running", paused: "--claw-paused", stopping: "--claw-stopping", stopped: "--claw-stopped", off: "--dot-off" };
  function projectDot(row, id) {
    if (!row || typeof row !== "object") {
      return { state: "none", colourVar: DOT_VARS.none, words: (id ? String(id) + " — " : "") + "state not known" };
    }
    var name = nameOf(row);
    if (row.monitored === false) return { state: "off", colourVar: DOT_VARS.off, words: name + " — monitoring off" };
    var ps = projectState(row);
    if (!ps || !DOT_VARS[ps.state]) return { state: "none", colourVar: DOT_VARS.none, words: name + " — not running, no steps pending" };
    var rest = ps.why.indexOf(name) === 0 ? ps.why.slice(name.length).trim() : ps.why;
    if (ps.state === "stopped") rest = rest.replace(/^stopped \((.*)\)$/, "stopped: $1");
    return { state: ps.state, colourVar: DOT_VARS[ps.state], words: name + " — " + rest };
  }
  // The picker's keyboard model (listbox, § 6k.3 5): key, the active index and the option count → {index, action};
  // action move (index changed or kept at an end), choose (Enter, Space), close (Escape, Tab) or none.
  function pickerKey(key, cur, n) {
    if (!(n > 0)) return { index: -1, action: "none" };
    var i = cur >= 0 && cur < n ? cur : -1, last = n - 1;
    switch (key) {
      case "ArrowDown": return { index: i < 0 ? 0 : Math.min(i + 1, last), action: "move" };
      case "ArrowUp": return { index: i < 0 ? last : Math.max(i - 1, 0), action: "move" };
      case "Home": case "PageUp": return { index: 0, action: "move" };
      case "End": case "PageDown": return { index: last, action: "move" };
      case "Enter": case " ": return { index: i, action: "choose" };
      case "Escape": case "Tab": return { index: i, action: "close" };
      default: return { index: i, action: "none" };
    }
  }
  // Type-ahead: the typed prefix buf (case-insensitive) → the index of the first name that starts with it, searched
  // from the active one (from the next one when buf is one letter, or the same letter repeated: it cycles); -1 = none.
  function typeAhead(buf, names, cur) {
    var b = String(buf || "").toLowerCase(), n = names.length;
    if (!b || !n) return -1;
    var same = b.split("").every(function (c) { return c === b[0]; });
    if (same) b = b[0];
    var start = (cur >= 0 ? cur : -1) + (same ? 1 : 0);
    for (var k = 0; k < n; k++) {
      var j = ((start + k) % n + n) % n;
      if (String(names[j] || "").toLowerCase().indexOf(b) === 0) return j;
    }
    return -1;
  }

  // The dashboard's logo rows (LOGO-HEALTH.md § 2): the /api/platforms rows with the selected project's live snapshot
  // (runner, stop flag, hold, stop after program, wait kind, live step counts) over its row. The row's health facts
  // (runner_stopped, machine_health: the Warnings worker's, re-read with the list every 20 s) stay as they are; a
  // snapshot that says the runner is alive again makes logoState ignore an old unexpected stop.
  function logoRows(platforms, pid, snap) {
    var c = (snap && snap.controls) || {}, n = function (v) { return typeof v === "number" && isFinite(v); };
    return (Array.isArray(platforms) ? platforms : []).map(function (p) {
      if (!snap || !p || p.id !== pid || p.monitored === false) return p;
      var alive = !!snap.runner_active, o = { runner_active: alive, stop_flag: !!snap.stop_flag, hold: !!c.hold,
        stop_after: !!c.stop_after_program,
        wait: alive && c.wait && c.wait.kind ? { kind: c.wait.kind } : (alive ? p.wait : null) };
      // the live step counts too: the row is up to 20 s old, so a loop that just finished its last step and
      // stopped would show red "crashed" until the next re-read (an archived snapshot counts the old program)
      if (!snap.archived && n(snap.steps_total) && n(snap.steps_done)) { o.steps_total = snap.steps_total; o.steps_done = snap.steps_done; }
      return Object.assign({}, p, o);
    });
  }

  var api = { NAME: NAME, AUTHOR: AUTHOR, LICENSE: LICENSE, REPO: REPO, aboutRows: aboutRows,
    projectDot: projectDot, DOT_VARS: DOT_VARS, pickerKey: pickerKey, typeAhead: typeAhead,
    LOGO_WORDS: LOGO_WORDS, LOGO_ORDER: LOGO_ORDER, logoState: logoState, logoRows: logoRows, projectState: projectState,
    WARN_PCT_DEFAULT: WARN_PCT_DEFAULT, warnPct: warnPct, tipLines: tipLines };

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
      pop.appendChild(el("p", "about-sub muted", "Runs long work for Claude Code in small steps, by " + AUTHOR + "."));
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

    // Logo state (§ 6c, § 6c.2): the page script calls paintLogo(logoState(view)) whenever its data changes. The upper
    // and lower claw wrappers glow through [data-state] (app.css); the reason goes to the logo tooltip, the lockup button's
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
    // paintLogo(res): data-state on the body (res.body, missing = none) and the upper and lower claw layers and their glow wrappers (app.css paints and glows them),
    // the reasons in words on the tooltip, the lockup button's aria-label and the ⓘ tip (§ 6c.2 "Words").
    api.paintLogo = function (res) {
      var logo = doc.getElementById("logo"), about = doc.getElementById("about-open");
      if (!logo || !res || !res.upper || !res.lower || !LOGO_WORDS[res.upper.state] || !LOGO_WORDS[res.lower.state]) return;
      var body = res.body && LOGO_WORDS[res.body.state] ? res.body : { state: "none", reason: "no health problems" };
      var key = body.state + "|" + body.reason + "|" + res.upper.state + "|" + res.lower.state + "|" + res.reason + "|" + warnPct(res.warnPct);
      if (key === last) return;
      last = key;
      paintParts(logo, res.upper.state, res.lower.state, doc.getElementById("logo-word"), body.state);
      logo.title = res.reason;
      if (about) about.setAttribute("aria-label", "About " + NAME + ". Logo: " + res.reason);
      if (!tipBtn) tipBuild(about || logo);
      while (tip.firstChild) tip.removeChild(tip.firstChild);
      tip.appendChild(el("strong", null, "Logo: body " + LOGO_WORDS[body.state].toLowerCase() + ", upper claw " +
        LOGO_WORDS[res.upper.state].toLowerCase() + ", lower claw " + LOGO_WORDS[res.lower.state].toLowerCase()));
      tip.appendChild(el("p", null, "Body: " + body.reason + "."));
      tip.appendChild(el("p", null, "Upper claw: " + res.upper.reason + "."));
      tip.appendChild(el("p", null, "Lower claw: " + res.lower.reason + "."));
      tipLines(res.warnPct).forEach(function (t) { tip.appendChild(el("p", "muted", t)); });
      tip.appendChild(el("p", "muted", "The upper claw and the left o show the project on screen; the lower claw and the right o show your other projects."));
      tip.appendChild(el("p", "muted", BODY_TIP));
    };
    // brandLogo(): the Overview's logo (4.8 S009, FEATURES § 19.1): the brand colours in every state (the "none"
    // colours, so the user's View › Logo Body and Claws colours still apply), never a state, never paintLogo(logoState(…)).
    api.brandLogo = function () {
      var logo = doc.getElementById("logo"), about = doc.getElementById("about-open");
      if (!logo) return;
      paintParts(logo, "none", "none", doc.getElementById("logo-word"), "none");
      logo.title = OVERVIEW_LOGO_TIP;
      if (about) about.setAttribute("aria-label", "About " + NAME + ". " + OVERVIEW_LOGO_TIP);
      if (!tipBtn) tipBuild(about || logo);
      while (tip.firstChild) tip.removeChild(tip.firstChild);
      tip.appendChild(el("p", null, OVERVIEW_LOGO_TIP));
      last = "brand";
    };
    // watchLogo(get): the logo of pages without a selected project (hub, sessions; § 6c.2 A): every 20 s
    // /api/platforms and /api/config (plan usage), both claws over every monitored project of this machine.
    // get(path) → a promise of the JSON (the page's own reader, with its token). A request that never reached the
    // server counts as a lost connection; an HTTP error (no token, …) only leaves the projects out.
    api.watchLogo = function (get, every) {
      var plats = null, plan = null, lvl = null, conn = "live";
      function toggles() {
        var V = win.LoopView, v = V && V.get ? V.get() : null;
        return v && v.logo ? v.logo.watch : null;
      }
      function paint() {
        if (plats === null) return;
        api.paintLogo(logoState({ platforms: plats, plan: plan, conn: conn, now: Date.now() / 1000, selected: null, toggles: toggles(),
          warnPct: lvl }));
      }
      function failed(e) { return !(e && (e.http || e.status)); }
      function load() {
        if (doc.visibilityState === "hidden") return;
        Promise.all([
          get("/api/platforms").then(function (l) { plats = Array.isArray(l) ? l : []; conn = "live"; },
            function (e) { if (failed(e)) conn = "lost"; if (plats === null) plats = []; }),
          get("/api/config").then(function (c) { plan = (c && c.plan) || null; lvl = c ? c.warn_usage_pct : null; }, function () {})
        ]).then(paint);
      }
      load();
      win.setInterval(load, every || 20000);
      win.addEventListener("loopster:view", paint); // the View menu's switches and colours
      doc.addEventListener("visibilitychange", function () { if (doc.visibilityState === "visible") load(); });
    };
  };
  // Sets data-state on a logo element's body and two claws (layers and glow wrappers; bodyState missing = none,
  // LOGO-HEALTH.md § 4) and, given the word element, on its two o's (left o = upper claw, right o = lower claw); #logo
  // keeps the upper claw's state. The View menu's preview uses it too.
  function paintParts(logo, upperState, lowerState, word, bodyState) {
    logo.setAttribute("data-state", upperState);
    var set = function (root, sel, s) {
      var list = root.querySelectorAll(sel);
      for (var i = 0; i < list.length; i++) list[i].setAttribute("data-state", s);
    };
    set(logo, ".logo-glow-body, .logo-body", bodyState || "none");
    set(logo, ".logo-glow-upper, .logo-claw-upper", upperState);
    set(logo, ".logo-glow-lower, .logo-claw-lower", lowerState);
    if (word) {
      set(word, ".logo-glow-o1, .logo-word-o1", upperState);
      set(word, ".logo-glow-o2, .logo-word-o2", lowerState);
    }
  }
  // The ⓘ tip's colour key; lvl = the machine's plan-usage warning level (warnPct).
  function tipLines(lvl) {
    return ["Red (stopped): Loopster stopped with steps left (crash, a fault, a limit, a gate), a usage limit reached or the connection lost.",
      "Amber: plan usage at " + warnPct(lvl) + "% or more.", "Grey (paused): you stopped or paused Loopster in a project that still has steps left.",
      "Pink (stopping): Loopster is running but set to stop (stop flag, stop after its program, or a pending kit upgrade).", "Purple glow: Loopster is running.", "No glow: nothing running and nothing pending."];
  }
  var TIP_LINES = tipLines(WARN_PCT_DEFAULT);
  var BODY_TIP = "The body shows the health of this computer and of Loopster: amber when the computer is very busy or low on disk space, red when Loopster stopped unexpectedly or waits for a problem to clear. Red also turns the upper claw red.";
  var OVERVIEW_LOGO_TIP = "On the Overview the logo shows no state; each project's card shows its own.";
  api.OVERVIEW_LOGO_TIP = OVERVIEW_LOGO_TIP;
  api.paintParts = paintParts;
  api.TIP_LINES = TIP_LINES;

  return api;
});
