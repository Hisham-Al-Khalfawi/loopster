"use strict";
/* View settings (OWNER-UX § 5): how this browser shows the dashboard. Saved per browser in localStorage under one
   key, `loopster.view` (a JSON object {v: 1, theme, …}); nothing goes to the server, so the View menu needs no token
   and works on a --read-only server.
   Loaded WITHOUT defer in <head>, before app.css, so the attributes are on <html> before the first paint (no flash);
   an external file because the CSP allows no inline script. It sets:
     data-theme       light | dark (System resolved with prefers-color-scheme, which it watches)
     data-theme-pref  system | light | dark (the stored choice)
     data-text s|m|l, data-density, data-clock 24|12, data-motion full|reduced (reduced also when the OS asks),
     data-motion-pref, data-explain off|short|full (read by the chart explanations), data-palette default|cb
     and the status colour variables --st-done/--st-run/--st-retry/--st-halt (inline style on <html>),
     the logo variables --claw-/--glow-/--fade-in-/--fade-out-/--anim-<state>, --body-none and data-logo-glow-<state>
     on|off (§ 6c "User-adjustable", § 6c.2 C; unequal fade times add a logo-glow-s<split> @keyframes rule through the
     CSSOM; view.logo.watch = the upper/lower claw "Show on" switches that brand.js logoState reads),
   and fires `loopster:view` on window after every change (detail: {view, theme}); charts.js and app.js redraw on it.
   Browser: window.LoopView {get(), set(patch), reset(part), theme(), clock(), fmtHM(h, m), fmtTime(epoch, zone),
     fmtFull(epoch, zone) and stepWhen(step, zone) (OWNER-UX § 2)};
   Node tests: module.exports (pure parts only).
   Each setting is a row of SPEC (allowed values, default): a later setting adds a row; a bad stored value falls
   back to its default alone, never breaking the rest. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else { root.LoopView = api; api.boot(root); }
})(typeof window !== "undefined" ? window : this, function () {
  var KEY = "loopster.view", VERSION = 1;
  var SPEC = {
    theme: { values: ["system", "light", "dark"], dflt: "system",
      label: "Theme", options: { system: "System", light: "Light", dark: "Dark" },
      hint: "System follows your computer's light or dark setting." },
    text: { values: ["s", "m", "l"], dflt: "m",
      label: "Text size", options: { s: "Small", m: "Medium", l: "Large" },
      hint: "How big the text on this page is." },
    density: { values: ["comfortable", "compact"], dflt: "comfortable",
      label: "Density", options: { comfortable: "Comfortable", compact: "Compact" },
      hint: "Compact puts less space between rows and cards, so more fits on the screen." },
    clock: { values: ["24", "12"], dflt: "24",
      label: "Clock", options: { "24": "24 h", "12": "12 h" },
      hint: "How every time on the page is written: 14:32 or 2:32 PM." },
    motion: { values: ["full", "reduced"], dflt: "full",
      label: "Motion", options: { full: "Full", reduced: "Reduced" },
      hint: "Reduced turns off moving effects. It is also on when your computer asks for reduced motion." },
    explain: { values: ["off", "short", "full"], dflt: "short",
      label: "Explanations", options: { off: "Off", short: "Short", full: "Full" },
      hint: "How much text explains each chart: none, a caption and what it shows right now, or everything." },
    palette: { values: ["default", "cb"], dflt: "default",
      label: "Chart colours", options: { "default": "Default", cb: "Colour-blind safe" },
      hint: "Colour-blind safe uses colours that people with colour blindness can tell apart." },
    live: { values: ["hidden", "button", "open"], dflt: "button", // 4.5 S009f (OWNER-UX § 6f.2)
      label: "Live screen", options: { hidden: "Hidden", button: "Button", open: "Open for the running step" },
      hint: "The Live screen shows the running step's session as in a terminal (when the project turns it on). Hidden: no button. Button: a Live item in the panel. Open: it also opens by itself when a step starts." },
    health: { values: ["on", "off"], dflt: "on", // health in the top bar (health.js)
      label: "Health in the top bar", options: { on: "Shown", off: "Hidden" },
      hint: "Small figures at the top show how busy this computer is and whether Loopster is working. Click them for 24-hour graphs. Hidden removes them." }
  };
  // Status colours (OWNER-UX § 6l): one colour per step state, saved as #rrggbb under view.status.
  var STATUS = {
    done: { dflt: "#2da44e", label: "Finished" },
    run: { dflt: "#008080", label: "Running" },
    retry: { dflt: "#e3b300", label: "Retry" },
    halt: { dflt: "#c13067", label: "Halted" }
  };
  var STATUS_KEYS = ["done", "run", "retry", "halt"];
  function hexColor(v) { return typeof v === "string" && /^#[0-9a-fA-F]{6}$/.test(v) ? v.toLowerCase() : null; }
  function statusDefaults() { var o = {}; STATUS_KEYS.forEach(function (k) { o[k] = STATUS[k].dflt; }); return o; }
  // Logo appearance (OWNER-UX § 6c "User-adjustable"): per logo state (brand.js logoState) the claw colour, the glow
  // colour, whether it glows, and the fade-in / fade-out seconds (0.5–10, step 0.5), saved under view.logo; `same`
  // gives every state the running state's times. Defaults are the S005 look (the "none" state does not glow).
  // 4.4 (§ 6c.2 C): a paused row (grey, no glow); none.body = the body's colour ("" = the theme's teal). Since
  // 2026-12-07 the body never changes with the state: the colour paints a claw, watch = per claw (upper: the project
  // on screen, lower: the other projects) and state the "Show on" switches; saved body/claws switches of 4.4 are read
  // as upper/lower.
  // Kit 4.5: a pink "stopping" row (running but set to stop); stored settings without it get
  // its defaults (sanitize starts from logoDefaults).
  var LOGO_STATES = ["none", "running", "paused", "stopping", "warn", "stopped"];
  var LOGO_WATCH = ["running", "paused", "stopping", "warn", "stopped"];
  // 4.11: the body's "Show on" switches, watch.health (never watch.body: 4.4 saved
  // the upper claw's switches there). Saved settings without them load with both on.
  var LOGO_HEALTH = ["warn", "stopped"];
  var HEALTH_HINT = "The body shows the health of this computer and of Loopster. Turn a colour off to keep the body teal " +
    "for it. Turning red off also stops the body from turning the upper claw red.";
  var HEALTH_SEARCH = "Which states the body shows: system health, computer very busy, disk space low, runner stopped " +
    "unexpectedly, environment fault";
  var LOGO = {
    none: { claw: "#9d52ec", glow: "#9d52ec", on: false, label: "No glow", what: "nothing is running and nothing needs you" },
    running: { claw: "#9d52ec", glow: "#9d52ec", on: true, label: "Running", what: "Loopster is running" },
    paused: { claw: "#8b95a1", glow: "#9aa3ad", on: false, label: "Paused", what: "you stopped or paused Loopster in a project that still has steps left" },
    stopping: { claw: "#e8489a", glow: "#ff5fb4", on: true, label: "Stopping", what: "Loopster is running but set to stop: stop flag, stop after its program, or a pending kit upgrade stop" },
    warn: { claw: "#e39a00", glow: "#f0a500", on: true, label: "Usage warning", what: "a plan usage window is at or above the usage warning level" },
    stopped: { claw: "#e0313c", glow: "#ff3b47", on: true, label: "Stopped", what: "Loopster stopped with steps left, a limit was reached or the connection was lost" }
  };
  // 4.5 S009t: the warn row's label names the machine's plan-usage warning level (policy warn_usage_pct, 50–99,
  // default from brand.js); the page passes it with LoopView.setWarnPct(n) once /api/config answers.
  var WARN_DFLT = 90;
  function warnLevel(v) {
    var n = typeof v === "string" && /^\s*\d+\s*$/.test(v) ? parseInt(v, 10) : v;
    return typeof n === "number" && isFinite(n) && Math.floor(n) === n && n >= 50 && n <= 99 ? n : WARN_DFLT;
  }
  function logoLabel(s, lvl) { return s === "warn" ? "Usage ≥ " + warnLevel(lvl) + "%" : LOGO[s].label; }
  var FADE_MIN = 0.5, FADE_MAX = 10, FADE_DFLT = 2;
  function fadeSec(v) {
    if (typeof v !== "number" || !isFinite(v)) return null;
    return Math.round(Math.min(FADE_MAX, Math.max(FADE_MIN, v)) * 2) / 2;
  }
  // Kit 4.5: three scales for every glowing part and every state, slider + number field,
  // step 0.25, default 1×; anything else stored (out of range, text) falls back to 1. css = the :root variable
  // app.css multiplies (--glow-width: the glow's spread, --glow-intensity: its strength, --logo-scale: the top-bar logo
  // and, through calc(), the bar's height and the credit line's offset).
  var LOGO_SCALES = {
    glowWidth: { min: 0.5, max: 3, step: 0.25, dflt: 1, css: "--glow-width", label: "Glow width", tip: "How far the logo's glow spreads; 1× is the default" },
    glowIntensity: { min: 0.25, max: 2, step: 0.25, dflt: 1, css: "--glow-intensity", label: "Glow intensity", tip: "How strong the logo's glow is; 1× is the default" },
    size: { min: 0.5, max: 1.5, step: 0.25, dflt: 1, css: "--logo-scale", label: "Logo size", tip: "How big the logo is in the top bar; 1× is the default" }
  };
  var SCALE_KEYS = ["glowWidth", "glowIntensity", "size"];
  function logoScale(k, v) {
    var sc = LOGO_SCALES[k];
    if (typeof v !== "number" || !isFinite(v) || v < sc.min || v > sc.max) return sc.dflt;
    return Math.min(sc.max, Math.max(sc.min, Math.round(v / sc.step) * sc.step));
  }
  function logoDefaults() {
    var o = { same: false };
    SCALE_KEYS.forEach(function (k) { o[k] = LOGO_SCALES[k].dflt; });
    LOGO_STATES.forEach(function (s) {
      o[s] = { claw: LOGO[s].claw, glow: LOGO[s].glow, on: LOGO[s].on, fin: FADE_DFLT, fout: FADE_DFLT };
    });
    o.none.body = "";
    o.watch = { upper: watchDefaults(), lower: watchDefaults(), health: { warn: true, stopped: true } };
    return o;
  }
  function watchDefaults() { var o = {}; LOGO_WATCH.forEach(function (s) { o[s] = true; }); return o; }
  function sanitizeLogo(src) {
    var l = src && typeof src === "object" && !Array.isArray(src) ? src : {}, o = logoDefaults();
    if (typeof l.same === "boolean") o.same = l.same;
    SCALE_KEYS.forEach(function (k) { o[k] = logoScale(k, l[k]); });
    LOGO_STATES.forEach(function (s) {
      var x = l[s] && typeof l[s] === "object" ? l[s] : {}, c;
      if ((c = hexColor(x.claw))) o[s].claw = c;
      if ((c = hexColor(x.glow))) o[s].glow = c;
      if (typeof x.on === "boolean") o[s].on = x.on;
      if ((c = fadeSec(x.fin)) !== null) o[s].fin = c;
      if ((c = fadeSec(x.fout)) !== null) o[s].fout = c;
    });
    var nb = l.none && typeof l.none === "object" ? hexColor(l.none.body) : null;
    if (nb) o.none.body = nb;
    var w = l.watch && typeof l.watch === "object" ? l.watch : {};
    [["upper", "body"], ["lower", "claws"]].forEach(function (pp) {
      var part = pp[0], x = w[part] && typeof w[part] === "object" ? w[part] : w[pp[1]] && typeof w[pp[1]] === "object" ? w[pp[1]] : {};
      LOGO_WATCH.forEach(function (s) { if (typeof x[s] === "boolean") o.watch[part][s] = x[s]; });
    });
    var hw = w.health && typeof w.health === "object" ? w.health : {};
    LOGO_HEALTH.forEach(function (s) { if (typeof hw[s] === "boolean") o.watch.health[s] = hw[s]; });
    return o;
  }
  function logoTimes(logo, state) { // the times a state uses: its own, or the running state's under "same timing"
    var t = logo.same ? logo.running : logo[state];
    return { fin: t.fin, fout: t.fout };
  }
  function logoSplit(fin, fout) { return Math.round(fin / (fin + fout) * 10000) / 100; } // % of the cycle spent fading in
  // The @keyframes for unequal times (a percentage cannot be a CSS variable); null when the stylesheet's 50% one fits.
  function logoKeyframes(fin, fout) {
    var split = logoSplit(fin, fout);
    if (split === 50) return null;
    var name = "logo-glow-s" + Math.round(split * 100);
    return { name: name, css: "@keyframes " + name + " { 0%, 100% { filter: drop-shadow(0 0 0 color-mix(in srgb, var(--glow) 0%, transparent)) drop-shadow(0 0 0 color-mix(in srgb, var(--glow) 0%, transparent)) drop-shadow(0 0 0 color-mix(in srgb, var(--glow) 0%, transparent)); } " + split + "% { filter: drop-shadow(0 0 calc(3px * var(--glow-width, 1)) color-mix(in srgb, var(--glow) min(100%, calc(100% * var(--glow-intensity, 1))), transparent)) " +
      "drop-shadow(0 0 calc(6px * var(--glow-width, 1)) color-mix(in srgb, var(--glow) min(100%, calc(100% * var(--glow-intensity, 1))), transparent)) drop-shadow(0 0 calc(16px * var(--glow-width, 1)) color-mix(in srgb, var(--glow) min(100%, calc(90% * var(--glow-intensity, 1))), transparent)); } }" };
  }

  function defaults() {
    var d = { v: VERSION };
    Object.keys(SPEC).forEach(function (k) { d[k] = SPEC[k].dflt; });
    d.status = statusDefaults();
    d.logo = logoDefaults();
    return d;
  }
  function sanitize(obj) {
    var src = obj && typeof obj === "object" && !Array.isArray(obj) ? obj : {}, out = defaults();
    Object.keys(SPEC).forEach(function (k) {
      if (SPEC[k].values.indexOf(src[k]) >= 0) out[k] = src[k];
    });
    var st = src.status && typeof src.status === "object" ? src.status : {};
    STATUS_KEYS.forEach(function (k) { var c = hexColor(st[k]); if (c) out.status[k] = c; });
    out.logo = sanitizeLogo(src.logo);
    return out;
  }
  function parse(text) {
    if (typeof text !== "string") return defaults();
    try { return sanitize(JSON.parse(text)); } catch (e) { return defaults(); }
  }
  function merge(view, patch) {
    var next = {}, k;
    for (k in view) if (Object.prototype.hasOwnProperty.call(view, k)) next[k] = view[k];
    for (k in patch || {}) if (Object.prototype.hasOwnProperty.call(patch, k)) next[k] = patch[k];
    if (patch && patch.status && typeof patch.status === "object" && view && view.status) { // a partial colour patch
      var st = {};
      for (k in view.status) st[k] = view.status[k];
      for (k in patch.status) st[k] = patch.status[k];
      next.status = st;
    }
    if (patch && patch.logo && typeof patch.logo === "object" && view && view.logo) { // a partial logo patch
      var lg = { same: "same" in patch.logo ? patch.logo.same : view.logo.same };
      SCALE_KEYS.forEach(function (k) { lg[k] = k in patch.logo ? patch.logo[k] : view.logo[k]; });
      LOGO_STATES.forEach(function (s) {
        var o = {}, a = view.logo[s] || {}, b = patch.logo[s] && typeof patch.logo[s] === "object" ? patch.logo[s] : {};
        for (k in a) o[k] = a[k];
        for (k in b) o[k] = b[k];
        lg[s] = o;
      });
      var wa = view.logo.watch || {}, wb = patch.logo.watch && typeof patch.logo.watch === "object" ? patch.logo.watch : {};
      lg.watch = {};
      ["upper", "lower", "health"].forEach(function (part) {
        var o = {}, a = wa[part] || {}, b = wb[part] && typeof wb[part] === "object" ? wb[part] : {};
        for (k in a) o[k] = a[k];
        for (k in b) o[k] = b[k];
        lg.watch[part] = o;
      });
      next.logo = lg;
    }
    return sanitize(next);
  }
  function resolveTheme(pref, osDark) {
    if (pref === "light" || pref === "dark") return pref;
    return osDark ? "dark" : "light";
  }
  // The <html> attributes for a settings object. osReduced: the OS asks for reduced motion.
  function attrs(view, osDark, osReduced) {
    var v = sanitize(view);
    return { "data-theme": resolveTheme(v.theme, osDark), "data-theme-pref": v.theme, "data-text": v.text,
      "data-density": v.density, "data-clock": v.clock, "data-motion": v.motion === "reduced" || osReduced ? "reduced" : "full",
      "data-motion-pref": v.motion, "data-explain": v.explain, "data-palette": v.palette, "data-health": v.health,
      "data-logo-glow-none": v.logo.none.on ? "on" : "off", "data-logo-glow-running": v.logo.running.on ? "on" : "off",
      "data-logo-glow-paused": v.logo.paused.on ? "on" : "off", "data-logo-glow-warn": v.logo.warn.on ? "on" : "off",
      "data-logo-glow-stopped": v.logo.stopped.on ? "on" : "off", "data-logo-glow-stopping": v.logo.stopping.on ? "on" : "off" };
  }
  // The CSS variables of the status colours (set on <html> with the CSSOM, allowed under the CSP).
  function cssVars(view) {
    var v = sanitize(view), o = {};
    STATUS_KEYS.forEach(function (k) { o["--st-" + k] = v.status[k]; });
    SCALE_KEYS.forEach(function (k) { o[LOGO_SCALES[k].css] = String(v.logo[k]); });
    o["--body-none"] = v.logo.none.body; // "" removes the variable: the body keeps the theme's teal
    LOGO_STATES.forEach(function (s) { // the logo's per-state variables (app.css maps them through .logo-glow[data-state])
      var t = logoTimes(v.logo, s), kf = logoKeyframes(t.fin, t.fout);
      o["--claw-" + s] = v.logo[s].claw; o["--glow-" + s] = v.logo[s].glow;
      o["--fade-in-" + s] = t.fin + "s"; o["--fade-out-" + s] = t.fout + "s";
      o["--anim-" + s] = kf ? kf.name : "logo-glow";
    });
    return o;
  }
  function reset(view, part) { // part "status" / "logo" / "display" / "time" resets that group only; else everything
    if (part === "status") return merge(view, { status: statusDefaults() });
    if (part === "logo") { var r = merge(view, {}); r.logo = logoDefaults(); return r; }
    if (part === "display") { // the Settings dialog's Display tab: every SPEC choice and the status colours, not the logo
      var dp = { status: statusDefaults() };
      Object.keys(SPEC).forEach(function (k) { dp[k] = SPEC[k].dflt; });
      return merge(view, dp);
    }
    if (part === "time") return merge(view, { clock: SPEC.clock.dflt });
    return defaults();
  }

  // ---------- the Settings dialog's pure parts (OWNER-UX § 6k.4, 4.5 S009v) ----------
  // Tabs in order; browser = stored in this browser only (the tabs /hub and /sessions show). BUILT_TABS: the tabs
  // whose settings are in the dialog already; a moved #controls=<panel> opens its tab only once that tab is built.
  var SETTINGS_TABS = [
    { slug: "display", label: "Display", browser: true }, { slug: "time", label: "Time", browser: true },
    { slug: "logo", label: "Logo", browser: true }, { slug: "notifications", label: "Notifications", browser: false },
    { slug: "warnings", label: "Warnings", browser: false }, { slug: "project", label: "This project", browser: false },
    { slug: "tiers", label: "Tiers and vendors", browser: false },
    { slug: "machine", label: "Machine", browser: false }, { slug: "access", label: "Access", browser: false }];
  var BUILT_TABS = ["display", "time", "logo", "notifications", "warnings", "project", "tiers", "machine", "access"];
  var MOVED_PANELS = { policy: "machine", token: "access", tokens: "access", alerts: "notifications", notify: "notifications",
    presets: "project", history: "project", all: "project", "warn-level": "warnings", "form-Warnings": "warnings" };
  function settingsTab(slug) {
    for (var i = 0; i < SETTINGS_TABS.length; i++) if (SETTINGS_TABS[i].slug === slug) return slug;
    return "display";
  }
  function movedPanelTab(panel) { // the Settings tab that holds a drawer panel that moved there (null = still in the drawer)
    panel = String(panel || "");
    if (Object.prototype.hasOwnProperty.call(MOVED_PANELS, panel)) return MOVED_PANELS[panel];
    if (panel === "form-Parallel") return null; // 4.13: the drawer's own form
    if (panel.indexOf("form-") === 0) return panel === "form-Notifications" ? "notifications" : "project";
    return null;
  }
  function hashParts(hash) { return String(hash || "").replace(/^#/, "").split("&").filter(function (x) { return x; }); }
  function dec(v) { try { return decodeURIComponent(v); } catch (e) { return null; } }
  // The address → {open, tab (null = the last tab used), q (search words), moved (the drawer panel redirected)}.
  function settingsHash(hash, built) {
    var b = Array.isArray(built) ? built : BUILT_TABS, r = { open: false, tab: null, q: "", moved: null }, q = "";
    hashParts(hash).forEach(function (it) {
      if (it === "settings") r.open = true;
      else if (it.indexOf("settings=") === 0) { r.open = true; r.tab = settingsTab(dec(it.slice(9))); }
      else if (it === "view") { r.open = true; r.tab = "display"; }
      else if (it.indexOf("q=") === 0) q = dec(it.slice(2)) || "";
      else if (it.indexOf("controls=") === 0) {
        var p = dec(it.slice(9)), t = movedPanelTab(p);
        if (t && b.indexOf(t) >= 0) { r.open = true; r.tab = t; r.moved = p; }
      }
    });
    if (r.open) r.q = q;
    return r;
  }
  function stripSettingsHash(hash) { // the hash without the dialog's items ("" when nothing is left)
    var items = hashParts(hash), has = items.some(function (it) { return it === "settings" || it.indexOf("settings=") === 0 || it === "view"; });
    var rest = items.filter(function (it) {
      return !(it === "settings" || it.indexOf("settings=") === 0 || it === "view" || (has && it.indexOf("q=") === 0));
    });
    return rest.length ? "#" + rest.join("&") : "";
  }
  // Search over every item ({tab, label, key, tip}): each word must be in the label, key or tip; blank = all.
  function searchSettings(items, q) {
    var words = String(q || "").toLowerCase().split(/\s+/).filter(function (w) { return w; }), counts = {};
    var matches = (Array.isArray(items) ? items : []).filter(function (it) {
      var hay = [it.label, it.key, it.tip].join(" ").toLowerCase();
      return words.every(function (w) { return hay.indexOf(w) >= 0; });
    });
    matches.forEach(function (it) { counts[it.tab] = (counts[it.tab] || 0) + 1; });
    return { matches: matches, counts: counts };
  }
  function noMatchText(q) { return "No setting matches '" + String(q || "").trim() + "'"; }
  // The where-stored line of an item: kind browser | project | machine | secret; applies = the catalogue's field.
  function whereStored(kind, applies) {
    if (kind === "project") { // the catalogue's applies: next (attempt) | wait | start
      return "This project · " + (applies === "start" || applies === "next start" ? "at the next runner start" :
        applies === "wait" ? "in its next wait" : "from the next step");
    }
    if (kind === "machine") return "This machine · every project, at its next attempt";
    if (kind === "secret") return "This machine, secret file · set in a terminal";
    if (kind === "tab") return "This browser tab · until it is closed";
    if (kind === "access") return "This machine's web server · at once";
    return "This browser · at once";
  }

  // ---------- times (clock setting; zone = minutes east of UTC, as the page's time zone selector) ----------
  var DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  function p2(n) { return (n < 10 ? "0" : "") + n; }
  function fmtHM(h, m, clock) { // 14, 5 → "14:05" (24) or "2:05 PM" (12)
    if (String(clock) === "12") return ((h % 12) || 12) + ":" + p2(m) + " " + (h < 12 ? "AM" : "PM");
    return p2(h) + ":" + p2(m);
  }
  // OWNER-UX § 2: today → "14:32", another day this year → "Mon 14:32", another year → "2026-11-30 14:32".
  function fmtTime(epoch, zone, clock, now) {
    if (typeof epoch !== "number" || !isFinite(epoch)) return "–";
    var off = (+zone || 0) * 60, d = new Date((epoch + off) * 1000);
    var n = new Date(((typeof now === "number" ? now : Date.now() / 1000) + off) * 1000);
    var hm = fmtHM(d.getUTCHours(), d.getUTCMinutes(), clock);
    if (d.getUTCFullYear() !== n.getUTCFullYear()) {
      return d.getUTCFullYear() + "-" + p2(d.getUTCMonth() + 1) + "-" + p2(d.getUTCDate()) + " " + hm;
    }
    if (d.getUTCMonth() === n.getUTCMonth() && d.getUTCDate() === n.getUTCDate()) return hm;
    return DAYS[d.getUTCDay()] + " " + hm;
  }

  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function zoneLabel(min) { // 180 → "GMT+3", -330 → "GMT−5:30" (the page's zone selector labels)
    var m = +min || 0, a = Math.abs(m);
    return "GMT" + (m < 0 ? "\u2212" : "+") + Math.floor(a / 60) + (a % 60 ? ":" + p2(a % 60) : "");
  }
  // tooltips: "Mon 30 Nov 2026 14:32 GMT+3"
  function fmtFull(epoch, zone, clock) {
    if (typeof epoch !== "number" || !isFinite(epoch)) return "–";
    var d = new Date((epoch + (+zone || 0) * 60) * 1000);
    return DAYS[d.getUTCDay()] + " " + d.getUTCDate() + " " + MONTHS[d.getUTCMonth()] + " " + d.getUTCFullYear() + " " +
      fmtHM(d.getUTCHours(), d.getUTCMinutes(), clock) + " " + zoneLabel(zone);
  }
  // OWNER-UX § 2: the time a step row shows. o = {state, started, finished} (tree fields, epoch s): a done step its
  // finish time, a running (or finishing) one its start time; no time without the field (never a guess) → null.
  function stepWhen(o, zone, clock, now) {
    if (!o) return null;
    var kind = o.state === "done" ? "finished" : o.state === "running" || o.state === "finishing" ? "started" : null;
    var t = kind ? o[kind] : null;
    if (typeof t !== "number" || !isFinite(t) || t <= 0) return null;
    return { kind: kind, t: t, text: fmtTime(t, zone, clock, now),
      title: (kind === "finished" ? "Finished " : "Started ") + fmtFull(t, zone, clock) };
  }

  // Sticky table headers (4.5 S009h): a table's rows scroll inside its scroller (.tablewrap on the page, .tscroll on
  // the hub and sessions pages) under a sticky header; a live re-render keeps each scroller's place, by position.
  var TABLE_SCROLLERS = ".tablewrap, .tscroll";
  function keepTableScroll(root) {
    var saved = [];
    if (root && root.querySelectorAll) Array.prototype.forEach.call(root.querySelectorAll(TABLE_SCROLLERS), function (w) { saved.push([w.scrollTop || 0, w.scrollLeft || 0]); });
    return function () {
      if (!saved.length || !root || !root.querySelectorAll) return;
      var now = root.querySelectorAll(TABLE_SCROLLERS);
      for (var i = 0; i < now.length && i < saved.length; i++) {
        if (saved[i][0]) now[i].scrollTop = saved[i][0];
        if (saved[i][1]) now[i].scrollLeft = saved[i][1];
      }
    };
  }

  var api = { KEY: KEY, SPEC: SPEC, STATUS: STATUS, defaults: defaults, sanitize: sanitize, parse: parse, merge: merge,
    resolveTheme: resolveTheme, attrs: attrs, cssVars: cssVars, resetView: reset, hexColor: hexColor,
    LOGO_STATES: LOGO_STATES, LOGO_WATCH: LOGO_WATCH, LOGO_HEALTH: LOGO_HEALTH, HEALTH_SEARCH: HEALTH_SEARCH, HEALTH_HINT: HEALTH_HINT, LOGO: LOGO, logoLabel: logoLabel, warnLevel: warnLevel, logoTimes: logoTimes, logoSplit: logoSplit, logoKeyframes: logoKeyframes,
    LOGO_SCALES: LOGO_SCALES, logoScale: logoScale,
    fmtHM: fmtHM, fmtTime: fmtTime, zoneLabel: zoneLabel, fmtFull: fmtFull, stepWhen: stepWhen,
    SETTINGS_TABS: SETTINGS_TABS, BUILT_TABS: BUILT_TABS, settingsTab: settingsTab, movedPanelTab: movedPanelTab,
    settingsHash: settingsHash, stripSettingsHash: stripSettingsHash, searchSettings: searchSettings, noMatchText: noMatchText,
    whereStored: whereStored, TABLE_SCROLLERS: TABLE_SCROLLERS, keepTableScroll: keepTableScroll };

  // ---------- browser part ----------
  api.boot = function (win) {
    var doc = win.document, html = doc.documentElement, mq = win.matchMedia ? win.matchMedia("(prefers-color-scheme: dark)") : null;
    var mqMotion = win.matchMedia ? win.matchMedia("(prefers-reduced-motion: reduce)") : null;
    var current = defaults();
    function osDark() { return !!(mq && mq.matches); }
    function osReduced() { return !!(mqMotion && mqMotion.matches); }
    function load() {
      try { return parse(win.localStorage.getItem(KEY)); } catch (e) { return defaults(); }
    }
    function save(v) {
      try { win.localStorage.setItem(KEY, JSON.stringify(v)); } catch (e) { /* private mode: this page only */ }
    }
    // Keyframes for unequal fade times: a constructable stylesheet (CSSOM, allowed under the CSP's style-src 'self');
    // one rule per split, added once and kept (a few at most).
    var kfSheet = null, kfDone = {};
    function ensureKeyframes() {
      LOGO_STATES.forEach(function (s) {
        var t = logoTimes(current.logo, s), kf = logoKeyframes(t.fin, t.fout);
        if (!kf || kfDone[kf.name]) return;
        try {
          if (!kfSheet && typeof win.CSSStyleSheet === "function" && "adoptedStyleSheets" in doc) {
            kfSheet = new win.CSSStyleSheet();
            doc.adoptedStyleSheets = Array.prototype.slice.call(doc.adoptedStyleSheets).concat([kfSheet]);
          }
          if (kfSheet) { kfSheet.insertRule(kf.css, kfSheet.cssRules.length); kfDone[kf.name] = true; }
        } catch (e) { /* an old browser: the 50% keyframes stay */ }
      });
    }
    function apply(fire) {
      ensureKeyframes();
      var a = attrs(current, osDark(), osReduced()), cv = cssVars(current);
      Object.keys(a).forEach(function (n) { html.setAttribute(n, a[n]); });
      Object.keys(cv).forEach(function (n) { if (html.style && html.style.setProperty) html.style.setProperty(n, cv[n]); });
      if (fire && typeof win.CustomEvent === "function") {
        win.dispatchEvent(new win.CustomEvent("loopster:view", { detail: { view: api.get(), theme: a["data-theme"] } }));
      }
    }
    api.get = function () { return merge(current, {}); };
    api.theme = function () { return html.getAttribute("data-theme") || "light"; };
    api.set = function (patch) { current = merge(current, patch); save(current); apply(true); syncMenu(); };
    api.reset = function (part) { current = reset(current, part); save(current); apply(true); syncMenu(); };
    api.clock = function () { return current.clock; };
    api.fmtHM = function (h, m, clock) { return fmtHM(h, m, clock || current.clock); };
    api.fmtTime = function (epoch, zone, clock, now) { return fmtTime(epoch, zone, clock || current.clock, now); };
    api.fmtFull = function (epoch, zone, clock) { return fmtFull(epoch, zone, clock || current.clock); };
    api.stepWhen = function (o, zone, clock, now) { return stepWhen(o, zone, clock || current.clock, now); };

    current = load();
    apply(false);
    if (mq) {
      var onOs = function () { if (current.theme === "system") apply(true); };
      if (mq.addEventListener) mq.addEventListener("change", onOs); else if (mq.addListener) mq.addListener(onOs);
    }
    if (mqMotion) {
      var onMotion = function () { apply(true); };
      if (mqMotion.addEventListener) mqMotion.addEventListener("change", onMotion); else if (mqMotion.addListener) mqMotion.addListener(onMotion);
    }
    win.addEventListener("storage", function (e) { // another tab changed the view
      if (e.key !== KEY) return;
      current = parse(e.newValue); apply(true); syncMenu();
    });

    // ---------- the Display, Time and Logo controls (text only; once the View menu, now in the Settings dialog) ----------
    var radios = {}, colours = {}, logoIn = {};
    // the warn row's labels follow the machine's usage warning level (4.5 S009t)
    var warnLvl = null, warnNodes = [], pctNodes = [];
    function warnNode(node, s, prefix) { if (s === "warn") warnNodes.push([node, prefix || ""]); return node; }
    api.setWarnPct = function (n) {
      var v = warnLevel(n);
      if (warnLvl !== null && v === warnLvl) return;
      warnLvl = v;
      warnNodes.forEach(function (w) { w[0].textContent = w[1] + logoLabel("warn", v); });
      pctNodes.forEach(function (n) { n.textContent = String(v); });
    };
    api.warnPct = function () { return warnLevel(warnLvl); };
    function el(tag, cls, text) {
      var e = doc.createElement(tag);
      if (cls) e.className = cls;
      if (text !== undefined) e.textContent = text;
      return e;
    }
    function syncMenu() {
      Object.keys(radios).forEach(function (k) {
        radios[k].forEach(function (r) { r.checked = current[k] === r.value; });
      });
      Object.keys(colours).forEach(function (k) { colours[k].value = current.status[k]; });
      if (logoIn.same) logoIn.same.checked = current.logo.same;
      SCALE_KEYS.forEach(function (k) {
        var c = logoIn["scale-" + k];
        if (!c) return;
        if (doc.activeElement !== c.range) c.range.value = String(current.logo[k]);
        if (doc.activeElement !== c.num) c.num.value = String(current.logo[k]);
      });
      LOGO_STATES.forEach(function (s) {
        var c = logoIn[s], t = logoTimes(current.logo, s);
        if (!c) return;
        c.claw.value = current.logo[s].claw; c.glow.value = current.logo[s].glow; c.on.checked = current.logo[s].on;
        c.fin.value = String(t.fin); c.fout.value = String(t.fout);
        c.fin.disabled = c.fout.disabled = current.logo.same && s !== "running";
        if (c.body) c.body.value = current.logo.none.body || (api.theme() === "dark" ? "#0ae6d1" : "#08b3a3");
      });
      ["upper", "lower"].forEach(function (pt) {
        var w = logoIn["watch-" + pt];
        if (w) LOGO_WATCH.forEach(function (s) { w[s].checked = current.logo.watch[pt][s] !== false; });
      });
      var wh = logoIn["watch-health"];
      if (wh) LOGO_HEALTH.forEach(function (s) { wh[s].checked = current.logo.watch.health[s] !== false; });
    }
    // An ⓘ tip (OWNER-UX § 6b) after a control: a small button that shows or hides one line of help under it.
    var tipN = 0;
    function tipAfter(holder, label, text) {
      var LT = win.LoopTips; // 4.6 S002: the shared ⓘ popover (tips.js); the old help line only without it
      if (LT && LT.attach(null, label, text, { into: holder })) return doc.createTextNode("");
      var b = el("button", "view-tip-btn", "i"), t = el("p", "view-tip muted", text);
      tipN += 1;
      b.type = "button"; t.id = "view-tip-" + tipN; t.hidden = true;
      b.setAttribute("aria-label", "About: " + label); b.setAttribute("aria-expanded", "false"); b.setAttribute("aria-controls", t.id);
      b.title = text;
      function show(on) { t.hidden = !on; b.setAttribute("aria-expanded", on ? "true" : "false"); }
      b.addEventListener("click", function () { show(t.hidden); });
      b.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && !t.hidden) { e.preventDefault(); e.stopPropagation(); show(false); }
      });
      holder.appendChild(b);
      return t; // the caller places the help line
    }
    function logoSection() {
      var fs = el("div", "view-logo"), tips = [];
      fs.appendChild(el("p", "view-hint muted", "How the lobster looks in each state: the upper claw (and the word's left o) shows " +
        "the project on screen, the lower claw (and the right o) your other projects; they glow in turn. The body shows the health of this " +
        "computer and of Loopster (amber: very busy or low on disk space; red: Loopster stopped unexpectedly or waits for " +
        "a problem to clear); the moustache keeps its colour. The tooltip always names the state in words."));
      var prev = el("div", "view-logo-preview");
      prev.setAttribute("aria-label", "Preview of the logo states on the claws, and on the body for amber and red, with the glow width and intensity"); prev.setAttribute("role", "img");
      LOGO_STATES.forEach(function (s) {
        var item = el("span", "view-logo-prev"), logo = el("span", "logo");
        var gu = el("span", "logo-glow logo-glow-upper"), gl = el("span", "logo-glow logo-glow-lower");
        logo.setAttribute("data-state", s); logo.setAttribute("aria-hidden", "true");
        gu.setAttribute("data-state", s); gl.setAttribute("data-state", s);
        var gb = el("span", "logo-glow logo-glow-body"), bs = s === "warn" || s === "stopped" ? s : "none";
        gb.setAttribute("data-state", bs);
        var lb = el("span", "logo-layer logo-body"); lb.setAttribute("data-state", bs);
        gb.appendChild(lb); logo.appendChild(gb);
        gu.appendChild(el("span", "logo-layer logo-claws logo-claw-upper")); logo.appendChild(gu);
        gl.appendChild(el("span", "logo-layer logo-claws logo-claw-lower")); logo.appendChild(gl);
        item.appendChild(logo); item.appendChild(warnNode(el("span", null, logoLabel(s, warnLvl)), s));
        prev.appendChild(item);
      });
      fs.appendChild(prev);
      // Glow width, Glow intensity, Logo size (4.5 S009y): one value each for every glowing part and every state;
      // the slider applies while dragging, the number field on change (clamped to the range).
      SCALE_KEYS.forEach(function (k) {
        var sc = LOGO_SCALES[k], row = el("div", "view-logo-row view-logo-scale"), c = {};
        row.id = "view-logo-" + k;
        var lab = el("label", "view-ctl"), range = el("input"), num = el("input");
        range.type = "range"; num.type = "number";
        [range, num].forEach(function (i) { i.min = String(sc.min); i.max = String(sc.max); i.step = String(sc.step); });
        range.id = "view-logo-" + k + "-range"; num.id = "view-logo-" + k + "-num";
        range.setAttribute("aria-label", sc.label); num.setAttribute("aria-label", sc.label + " (×)");
        range.title = num.title = sc.tip;
        function put(n) {
          if (!isFinite(n)) { syncMenu(); return; }
          var p = {}; p[k] = Math.min(sc.max, Math.max(sc.min, n)); api.set({ logo: p });
        }
        range.addEventListener("input", function () { num.value = range.value; put(parseFloat(range.value)); });
        num.addEventListener("change", function () { put(parseFloat(num.value)); });
        lab.appendChild(el("strong", null, sc.label));
        lab.appendChild(range); lab.appendChild(num); lab.appendChild(doc.createTextNode("×"));
        row.appendChild(lab);
        row.appendChild(tipAfter(row, sc.label, sc.tip + " (" + sc.min + "× to " + sc.max + "×, in steps of " + sc.step + ")."));
        markItem(row, "logo", sc.label, "loopster.view logo." + k, sc.tip + (k === "size" ? " top bar scale" : " glow logo claws o"));
        c.range = range; c.num = num; logoIn["scale-" + k] = c;
        fs.appendChild(row);
      });
      function ctl(parent, label, input, tipText) {
        var lab = el("label", "view-ctl");
        var tn = doc.createTextNode(" " + label);
        lab.appendChild(input); lab.appendChild(tn);
        if (label === logoLabel("warn", warnLvl)) warnNode(tn, "warn", " ");
        var wrap = el("span", "view-ctl"); wrap.appendChild(lab);
        var t = tipAfter(wrap, label, tipText);
        parent.appendChild(wrap); tips.push([parent, t]);
        return input;
      }
      function flushTips(parent) {
        tips.forEach(function (p) { if (p[0] === parent) parent.appendChild(p[1]); });
      }
      var top = el("div", "view-logo-same"), same = el("input");
      same.type = "checkbox"; same.id = "view-logo-same";
      same.addEventListener("change", function () { api.set({ logo: { same: same.checked } }); });
      logoIn.same = ctl(top, "Same timing for every state", same,
        "On: every state fades in and out with the Running state's times; the other states' times are greyed out.");
      flushTips(top);
      markItem(top, "logo", "Same timing for every state", "loopster.view logo.same", "Every state fades in and out with the Running state's times");
      fs.appendChild(top);
      LOGO_STATES.forEach(function (s) {
        var row = el("div", "view-logo-row"), c = {};
        row.id = "view-logo-" + s;
        row.appendChild(warnNode(el("strong", null, logoLabel(s, warnLvl)), s));
        if (s === "warn") { // the level itself is one machine value: changed in ⚙ Settings › Warnings
          var lk = el("a", "view-logo-level", "Change the level");
          lk.href = "#settings=warnings"; lk.id = "view-logo-warn-level";
          lk.title = "Settings › Warnings › Usage warning level (write token)";
          row.appendChild(lk);
        }
        function colour(field, label, tipText) {
          var i = el("input"); i.type = "color"; i.id = "view-logo-" + s + "-" + field;
          i.addEventListener("input", function () { var p = {}; p[s] = {}; p[s][field] = i.value; api.set({ logo: p }); });
          c[field] = ctl(row, label, i, tipText);
        }
        function seconds(field, label, tipText) {
          var i = el("input"); i.type = "number"; i.min = "0.5"; i.max = "10"; i.step = "0.5"; i.id = "view-logo-" + s + "-" + field;
          i.addEventListener("change", function () {
            var n = parseFloat(i.value), p = {}, k = current.logo.same ? "running" : s;
            if (!isFinite(n)) { syncMenu(); return; } // nothing usable typed: show the saved value again
            p[k] = {}; p[k][field] = n; api.set({ logo: p });
          });
          c[field] = ctl(row, label, i, tipText);
        }
        if (s === "none") {
          colour("claw", "Claws", "The colour of the claws while " + LOGO[s].what + ".");
          colour("body", "Body", "The colour of the body, in every state (the body never shows a state). \"Theme teal\" puts back the theme's teal.");
          var teal = el("button", "chip view-logo-teal", "Theme teal");
          teal.type = "button"; teal.id = "view-logo-none-teal";
          teal.addEventListener("click", function () { api.set({ logo: { none: { body: "" } } }); });
          row.appendChild(teal); c.teal = teal;
        } else {
          colour("claw", "Colour", "The colour of a claw while " + LOGO[s].what + ".");
        }
        colour("glow", "Glow", "The colour of the glow around a claw while " + LOGO[s].what + ". It may differ from its colour.");
        var on = el("input"); on.type = "checkbox"; on.id = "view-logo-" + s + "-on";
        on.addEventListener("change", function () { var p = {}; p[s] = { on: on.checked }; api.set({ logo: p }); });
        c.on = ctl(row, "Glows", on, "Off: a claw keeps its colour while " + LOGO[s].what + ", without a glow.");
        seconds("fin", "Fade in (s)", "Seconds the glow takes to brighten, 0.5 to 10 in steps of 0.5 (default 2).");
        seconds("fout", "Fade out (s)", "Seconds the glow takes to dim again, 0.5 to 10 in steps of 0.5 (default 2).");
        flushTips(row);
        markItem(row, "logo", LOGO[s].label + " state", "loopster.view logo." + s, "logo claw colour glow glows fade in fade out seconds while " + LOGO[s].what +
          (s === "warn" ? " usage warning level" : "") + (s === "none" ? " body theme teal" : ""));
        logoIn[s] = c;
        fs.appendChild(row);
      });
      [["upper", "Show on the upper claw", "the upper claw (the project on screen)"], ["lower", "Show on the lower claw", "the lower claw (your other projects)"]].forEach(function (pt) {
        var row = el("div", "view-logo-row view-logo-watch");
        row.id = "view-logo-watch-" + pt[0];
        row.appendChild(el("strong", null, pt[1]));
        logoIn["watch-" + pt[0]] = {};
        LOGO_WATCH.forEach(function (s) {
          var i = el("input"); i.type = "checkbox"; i.id = "view-logo-watch-" + pt[0] + "-" + s;
          i.addEventListener("change", function () {
            var w = {}; w[pt[0]] = {}; w[pt[0]][s] = i.checked; api.set({ logo: { watch: w } });
          });
          logoIn["watch-" + pt[0]][s] = ctl(row, logoLabel(s, warnLvl), i, "Off: " + pt[2] + " ignores the " + LOGO[s].label.toLowerCase() +
            " state and show the worst state left that is on, else no glow. On by default.");
        });
        flushTips(row);
        markItem(row, "logo", pt[1], "loopster.view logo.watch." + pt[0], "Which states " + pt[2] + " shows");
        fs.appendChild(row);
      });
      (function () { // 4.11: the body's health switches (LOGO-HEALTH.md § 5)
        var row = el("div", "view-logo-row view-logo-watch");
        row.id = "view-logo-watch-health";
        row.appendChild(el("strong", null, "Show on the body"));
        logoIn["watch-health"] = {};
        LOGO_HEALTH.forEach(function (s) {
          var i = el("input"); i.type = "checkbox"; i.id = "view-logo-watch-health-" + s;
          i.addEventListener("change", function () {
            var h = {}; h[s] = i.checked; api.set({ logo: { watch: { health: h } } });
          });
          logoIn["watch-health"][s] = ctl(row, s === "warn" ? "Amber" : "Red", i, s === "warn" ?
            "Off: the body stays teal when this computer is very busy or low on disk space. On by default." :
            "Off: the body stays teal when Loopster stopped unexpectedly or waits for a problem to clear, and does not turn the upper claw red. On by default.");
        });
        flushTips(row);
        row.appendChild(el("p", "view-hint muted", HEALTH_HINT));
        markItem(row, "logo", "Show on the body", "loopster.view logo.watch.health", HEALTH_SEARCH);
        fs.appendChild(row);
      })();
      var foot = el("div", "view-logo-foot"), lreset = el("button", "chip view-logo-reset", "Reset logo");
      lreset.type = "button";
      lreset.addEventListener("click", function () { api.reset("logo"); });
      foot.appendChild(lreset);
      foot.appendChild(tipAfter(foot, "Reset logo", "Puts the logo's colours, glows, times, glow width, glow intensity, size and Show on switches back to the defaults; the other view settings stay."));
      fs.appendChild(foot);
      return fs;
    }
    // ---------- the Settings dialog (OWNER-UX § 6k.4, 4.5 S009v; static <dialog id="settings-dlg"> in each page) ----------
    // Opened by ⚙ Settings #settings-open in the Page group or by #settings[=<tab>][&q=…] / #view; the Display tab holds
    // the old View menu, Time the zone selector #tz (same element, moved by the HTML) and the clock, Logo the logo group.
    // The other tabs app.js draws from the controls data (renderSettings). Native modal <dialog>: focus stays inside, Escape closes.
    var LS_TAB = "loopster.settingstab", dlg = null, tabsEl = null, bodyEl = null, qEl = null, tabs = [], cur = "display";
    var items = [], panels = {}, tabBtns = {}, lastFocus = null, sampleEl = null, sampleTimer = null, toastTimer = null;
    // a setting row: searchable, with its where-stored line (kind/applies: whereStored). dyn = drawn by app.js
    // into a tab's box (settingsPanel) and drawn again on every controls refetch: its old rows leave the search.
    function markItem(node, tab, label, key, tip, kind, applies, dyn) {
      node.classList.add("settings-item");
      node.setAttribute("data-tab", tab); node.setAttribute("data-key", key);
      items.push({ tab: tab, label: label, key: key, tip: tip || "", node: node, dyn: !!dyn });
      itemTip(node, label, tip, key);
      node.appendChild(el("p", "settings-where muted", whereStored(kind || "browser", applies)));
      return node;
    }
    // Every Settings item has an ⓘ tip (OWNER-UX § 6b, 4.6 S002): an item drawn without one gets its search text
    // as the tip, after its first label (or heading, or summary).
    function itemTip(node, label, tip, key) {
      var LT = win.LoopTips;
      if (!LT || !tip || node.querySelector(".tip-btn, .view-tip-btn")) return;
      var first = node.querySelector("label, summary, h3, h4, .lbl") || node.firstElementChild;
      if (!first) return;
      if (/^(INPUT|SELECT|TEXTAREA|BUTTON)$/.test(first.tagName)) LT.attach(first, label, tip, { docId: key });
      else LT.attach(null, label, tip, { into: first, docId: key });
    }
    // The tabs app.js fills from the controls data (4.5 S009w: Warnings, This project, Machine, Access): the box
    // of a built tab, emptied, its rows out of the search; null before the dialog is built or on /hub, /sessions.
    function settingsBox(slug) {
      var c = doc.getElementById("settings-c-" + slug);
      if (!c) return null;
      while (c.firstChild) c.removeChild(c.firstChild);
      items = items.filter(function (it) { return !(it.dyn && it.tab === slug); });
      return c;
    }
    api.settingsPanel = settingsBox;
    api.markSetting = function (node, tab, label, key, tip, kind, applies) {
      return node ? markItem(node, tab, String(label || ""), String(key || ""), String(tip || ""), kind, applies, true) : node;
    };
    api.settingsRefresh = function () { if (isOpen() && searching()) filter(); }; // new rows obey a running search
    api.settingsToast = function (text, undo) { if (doc.getElementById("settings-toast")) toast(String(text), undo); }; // "… reset", Undo 10 s
    function isOpen() { return !!(dlg && dlg.open); }
    function zoneNow() { // minutes east of UTC: the page's #tz when it has one, else this computer's zone
      var z = doc.getElementById("tz"), m = z ? parseInt(z.value, 10) : NaN;
      return isFinite(m) ? m : -new Date().getTimezoneOffset();
    }
    function sample() {
      if (!sampleEl) return;
      var z = zoneNow(), d = new Date(Date.now() + z * 60000);
      sampleEl.textContent = "Now: " + fmtHM(d.getUTCHours(), d.getUTCMinutes(), current.clock) + " " + zoneLabel(z);
      var b = doc.getElementById("settings-open");
      if (b) b.title = "Settings: display, time zone (" + zoneLabel(z) + "), logo, notifications, warnings, this project, this machine and access";
    }
    function setHash(fn) {
      var h = win.location.hash || "", next = fn(h);
      if (next !== h) { try { win.history.replaceState(null, "", win.location.pathname + win.location.search + next); } catch (e) { /* keep */ } }
    }
    function select(slug, focus) {
      cur = settingsTab(slug);
      if (!tabBtns[cur]) cur = tabs[0].slug;
      try { win.localStorage.setItem(LS_TAB, cur); } catch (e) { /* private mode */ }
      tabs.forEach(function (t) {
        var on = t.slug === cur, b = tabBtns[t.slug];
        b.setAttribute("aria-selected", on ? "true" : "false"); b.tabIndex = on ? 0 : -1;
        if (!searching()) panels[t.slug].hidden = !on;
      });
      if (focus) tabBtns[cur].focus();
      if (/(^#|&)settings=/.test(win.location.hash || "")) setHash(function (h) {
        return h.replace(/((?:^#|&)settings=)[^&]*/, "$1" + cur);
      });
    }
    function searching() { return !!(qEl && qEl.value.trim()); }
    function filter() {
      var q = qEl ? qEl.value : "", on = !!q.trim(), r = searchSettings(items, q), hit = [];
      r.matches.forEach(function (it) { hit.push(it.node); });
      dlg.classList.toggle("searching", on);
      items.forEach(function (it) { it.node.hidden = on && hit.indexOf(it.node) < 0; });
      if (on) hit.forEach(function (n) { // a match inside a closed section (This project's forms) is shown open
        for (var d = n.parentNode; d && d !== bodyEl; d = d.parentNode) if (d.tagName === "DETAILS") d.open = true;
      });
      tabs.forEach(function (t) {
        var c = tabBtns[t.slug].querySelector(".settings-count"), n = r.counts[t.slug] || 0;
        c.textContent = on ? String(n) : ""; c.hidden = !on;
        panels[t.slug].hidden = on ? !n : t.slug !== cur;
      });
      var none = doc.getElementById("settings-none");
      none.textContent = on && !r.matches.length ? noMatchText(q) : ""; none.hidden = !(on && !r.matches.length);
    }
    function toast(text, undo) {
      var t = doc.getElementById("settings-toast");
      while (t.firstChild) t.removeChild(t.firstChild);
      t.appendChild(doc.createTextNode(text + " "));
      var u = el("button", "chip", "Undo"); u.type = "button";
      u.addEventListener("click", function () { undo(); t.hidden = true; });
      t.appendChild(u); t.hidden = false;
      if (toastTimer) win.clearTimeout(toastTimer);
      toastTimer = win.setTimeout(function () { t.hidden = true; }, 10000);
    }
    function resetTab(slug) { // browser tabs reset at once, with Undo for 10 s
      var before = api.get(), z = doc.getElementById("tz"), zBefore = z ? z.value : null;
      current = reset(current, slug); save(current); apply(true); syncMenu();
      if (slug === "time" && typeof win.CustomEvent === "function") win.dispatchEvent(new win.CustomEvent("loopster:tzreset"));
      sample();
      toast(tabLabel(slug) + " reset to the defaults.", function () {
        current = sanitize(before); save(current); apply(true); syncMenu();
        if (z && zBefore !== null && z.value !== zBefore) { z.value = zBefore; z.dispatchEvent(new win.Event("change")); }
        sample();
      });
    }
    function tabLabel(slug) { for (var i = 0; i < SETTINGS_TABS.length; i++) if (SETTINGS_TABS[i].slug === slug) return SETTINGS_TABS[i].label; return slug; }
    function openDlg(tab, q) {
      if (!dlg) return;
      if (!isOpen()) {
        lastFocus = doc.activeElement;
        try { dlg.showModal(); } catch (e) { dlg.setAttribute("open", ""); }
        var b = doc.getElementById("settings-open"); if (b) b.setAttribute("aria-expanded", "true");
        sample(); sampleTimer = win.setInterval(sample, 30000);
        var pf = doc.getElementById("platform"), pl = doc.getElementById("settings-plat");
        var po = pf && pf.selectedIndex >= 0 ? pf.options[pf.selectedIndex] : null; // its words, without the state glyph
        if (pl) pl.textContent = po ? "· " + String(po.text).replace(/^[^\w]+/, "") : "";
      }
      var saved = null; try { saved = win.localStorage.getItem(LS_TAB); } catch (e) { /* none */ }
      if (typeof q === "string") { qEl.value = q; }
      select(tab || saved || "display", false);
      filter();
      if (q) qEl.focus(); else tabBtns[cur].focus();
    }
    function closeDlg() {
      if (!isOpen()) return;
      if (sampleTimer) { win.clearInterval(sampleTimer); sampleTimer = null; }
      try { dlg.close(); } catch (e) { dlg.removeAttribute("open"); }
      if (searching()) { qEl.value = ""; filter(); } // the next opening starts without the old search
      var b = doc.getElementById("settings-open"); if (b) b.setAttribute("aria-expanded", "false");
      setHash(stripSettingsHash);
      var lf = lastFocus; lastFocus = null;
      if (lf && lf !== doc.body && doc.contains(lf) && lf.focus) lf.focus(); else if (b) b.focus();
    }
    api.openSettings = openDlg; api.closeSettings = closeDlg;
    // The dialog's items of the address. Its search words leave the address at once: the step and log filters
    // read q= too, and this runs first (view.js loads before every other script, its listener is the first).
    function takeHash() {
      var hs = settingsHash(win.location.hash);
      if (hs.open && hs.q) setHash(function (h) {
        var rest = hashParts(h).filter(function (x) { return x.indexOf("q=") !== 0; });
        return rest.length ? "#" + rest.join("&") : "";
      });
      return hs;
    }
    function panel(slug) {
      var p = doc.getElementById("settings-p-" + slug);
      if (!p) { p = el("section", "settings-panel"); p.id = "settings-p-" + slug; bodyEl.appendChild(p); }
      p.classList.add("settings-panel");
      p.setAttribute("role", "tabpanel"); p.setAttribute("aria-labelledby", "settings-t-" + slug); p.tabIndex = -1;
      p.insertBefore(el("h3", "settings-ph", tabLabel(slug)), p.firstChild);
      panels[slug] = p;
      return p;
    }
    function resetRow(p, slug, what) {
      var f = el("div", "settings-foot"), r = el("button", "chip settings-reset", "Reset this tab");
      r.type = "button"; r.id = "settings-reset-" + slug;
      r.title = "Puts " + what + " back to the defaults (this browser only; Undo for 10 s)";
      r.addEventListener("click", function () { resetTab(slug); });
      f.appendChild(r); p.appendChild(f);
    }
    function radioGroup(k, prefix) {
      var s = SPEC[k], fs = el("fieldset", "view-group"), id = prefix + k;
      fs.appendChild(el("legend", null, s.label));
      radios[k] = radios[k] || [];
      s.values.forEach(function (val) {
        var lab = el("label", "view-opt"), r = el("input");
        r.type = "radio"; r.name = id; r.value = val; r.id = id + "-" + val;
        r.addEventListener("change", function () { if (r.checked) { var p = {}; p[k] = val; api.set(p); } });
        lab.appendChild(r); lab.appendChild(doc.createTextNode(" " + s.options[val]));
        fs.appendChild(lab); radios[k].push(r);
      });
      if (s.hint) fs.appendChild(el("p", "view-hint muted", s.hint));
      return fs;
    }
    function display(p) {
      Object.keys(SPEC).forEach(function (k) {
        var fs = radioGroup(k, "view-");
        p.appendChild(markItem(fs, "display", SPEC[k].label, "loopster.view " + k, SPEC[k].hint + " " + SPEC[k].values.map(function (v) { return SPEC[k].options[v]; }).join(" ")));
      });
      var sfs = el("fieldset", "view-group view-status");
      sfs.appendChild(el("legend", null, "Status colours"));
      STATUS_KEYS.forEach(function (k) {
        var lab = el("label", "view-opt view-colour"), c = el("input");
        c.type = "color"; c.id = "view-status-" + k; c.value = current.status[k];
        c.addEventListener("input", function () { var st = {}; st[k] = c.value; api.set({ status: st }); });
        lab.appendChild(c); lab.appendChild(doc.createTextNode(" " + STATUS[k].label));
        sfs.appendChild(lab); colours[k] = c;
      });
      var sreset = el("button", "chip view-status-reset", "Reset colours");
      sreset.type = "button";
      sreset.addEventListener("click", function () { api.reset("status"); });
      sfs.appendChild(sreset);
      sfs.appendChild(el("p", "view-hint muted", "The colours of step states: finished, running, retrying and halted."));
      p.appendChild(markItem(sfs, "display", "Status colours", "loopster.view status", "The colours of step states: finished running retry halted"));
      resetRow(p, "display", "theme, text size, density, clock, motion, explanations, chart colours and status colours");
    }
    function time(p) {
      var tzItem = p.querySelector(".settings-item"); // the static #tz row (the dashboard page only)
      if (tzItem) {
        tzItem.classList.remove("settings-item");
        markItem(tzItem, "time", "Time zone", "loopster.tz", "Chooses the time zone every time on this page is shown in. display zone GMT UTC offset");
        doc.getElementById("tz").addEventListener("change", sample);
        doc.getElementById("tz").addEventListener("loopster:tzshown", sample);
      }
      var fs = radioGroup("clock", "set-time-");
      p.appendChild(markItem(fs, "time", "Clock", "loopster.view clock", SPEC.clock.hint + " 24 h 12 h (the same value as in Display)"));
      sampleEl = el("p", "settings-sample"); sampleEl.id = "settings-now"; sampleEl.setAttribute("aria-live", "off");
      p.appendChild(sampleEl);
      resetRow(p, "time", "the clock" + (tzItem ? " and the time zone (to the machine's display zone)" : ""));
    }
    function logo(p) {
      var line = el("p", "settings-line muted"), lk = el("a", null, "Warnings tab"), n = el("span", null, String(warnLevel(warnLvl)));
      n.id = "settings-warn-pct"; pctNodes.push(n);
      line.appendChild(doc.createTextNode("The amber usage state starts at ")); line.appendChild(n);
      lk.href = "#settings=warnings"; line.appendChild(doc.createTextNode(" % (")); line.appendChild(lk); line.appendChild(doc.createTextNode(")."));
      p.appendChild(logoSection());
      p.appendChild(line);
      resetRow(p, "logo", "the logo's colours, glows, times and Show on switches");
    }
    function build() {
      dlg = doc.getElementById("settings-dlg");
      if (!dlg) return;
      tabsEl = doc.getElementById("settings-tabs"); bodyEl = doc.getElementById("settings-body"); qEl = doc.getElementById("settings-q");
      // the dashboard shows every tab; /hub and /sessions (no Controls drawer) only the browser tabs
      var full = !!doc.getElementById("ctl-drawer");
      tabs = SETTINGS_TABS.filter(function (t) { return full || t.browser; });
      tabs.forEach(function (t) {
        var b = el("button", "settings-tab"); b.type = "button"; b.id = "settings-t-" + t.slug;
        b.setAttribute("role", "tab"); b.setAttribute("aria-controls", "settings-p-" + t.slug); b.setAttribute("data-tab", t.slug);
        b.appendChild(el("span", "settings-tab-label", t.label));
        var c = el("span", "badge settings-count"); c.hidden = true; b.appendChild(c);
        b.addEventListener("click", function () { // a tab picked while searching ends the search and shows that tab
          if (searching()) { qEl.value = ""; select(t.slug, false); filter(); } else select(t.slug, false);
        });
        tabsEl.appendChild(b); tabBtns[t.slug] = b;
        var p = panel(t.slug);
        if (t.slug === "display") display(p);
        else if (t.slug === "time") time(p);
        else if (t.slug === "logo") logo(p);
        else if (BUILT_TABS.indexOf(t.slug) >= 0) { // app.js draws it (renderSettings) once the controls are loaded
          var bx = el("div", "settings-box"); bx.id = "settings-c-" + t.slug;
          bx.appendChild(el("p", "muted", "Loading…")); p.appendChild(bx);
        }
      });
      var none = el("p", "settings-none muted"); none.id = "settings-none"; none.hidden = true; bodyEl.appendChild(none);
      var tst = el("p", "settings-toast"); tst.id = "settings-toast"; tst.hidden = true; tst.setAttribute("role", "status");
      dlg.appendChild(tst);
      tabsEl.addEventListener("keydown", function (e) { // arrow keys, Home/End move between tabs (and select them)
        var i = -1; tabs.forEach(function (t, j) { if (tabBtns[t.slug] === doc.activeElement) i = j; });
        if (i < 0) return;
        var n = { ArrowDown: i + 1, ArrowRight: i + 1, ArrowUp: i - 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
        if (n === undefined) { if (e.key === "Enter") { e.preventDefault(); select(tabs[i].slug, false); var pp = panels[tabs[i].slug]; if (pp) pp.focus(); } return; }
        e.preventDefault(); select(tabs[(n + tabs.length) % tabs.length].slug, true);
      });
      qEl.addEventListener("input", filter);
      qEl.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && qEl.value) { e.preventDefault(); e.stopPropagation(); qEl.value = ""; filter(); }
      });
      doc.getElementById("settings-close").addEventListener("click", closeDlg);
      dlg.addEventListener("cancel", function (e) { e.preventDefault(); closeDlg(); });
      dlg.addEventListener("click", function (e) {
        if (e.target === dlg) { closeDlg(); return; } // a click on the backdrop
        var a = e.target.closest ? e.target.closest("a[href^='#']") : null;
        if (a && !/^#(settings|view)\b/.test(a.getAttribute("href"))) { // a link out of the dialog (the drawer, a card)
          lastFocus = null; closeDlg();
        }
      });
      var ob = doc.getElementById("settings-open");
      if (ob) ob.addEventListener("click", function () { if (isOpen()) closeDlg(); else openDlg(null); });
      win.addEventListener("loopster:view", sample);
      syncMenu(); sample();
      if (hs0.open) openDlg(hs0.tab, hs0.q || undefined);
    }
    var hs0 = takeHash();
    win.addEventListener("hashchange", function () {
      var hs = takeHash();
      if (dlg && hs.open) openDlg(hs.tab, hs.q || undefined);
    });
    if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", build); else build();
  };

  return api;
});
