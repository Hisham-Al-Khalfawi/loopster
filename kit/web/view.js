"use strict";
/* View settings (OWNER-UX § 5): how this browser shows the dashboard. Saved per browser in localStorage under one
   key, `loopweb.view` (a JSON object {v: 1, theme, …}); nothing goes to the server, so the View menu needs no token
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
     CSSOM; view.logo.watch = the body/claws "Show on" switches that brand.js logoState reads),
   and fires `loopweb:view` on window after every change (detail: {view, theme}); charts.js and app.js redraw on it.
   Browser: window.LoopView {get(), set(patch), reset(part), theme(), clock(), fmtHM(h, m), fmtTime(epoch, zone)};
   Node tests: module.exports (pure parts only).
   Each setting is a row of SPEC (allowed values, default): a later setting adds a row; a bad stored value falls
   back to its default alone, never breaking the rest. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else { root.LoopView = api; api.boot(root); }
})(typeof window !== "undefined" ? window : this, function () {
  var KEY = "loopweb.view", VERSION = 1;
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
      hint: "Colour-blind safe uses colours that people with colour blindness can tell apart." }
  };
  // Status colours (OWNER-UX § 6l): one colour per step state, saved as #rrggbb under view.status.
  var STATUS = {
    done: { dflt: "#2da44e", label: "Finished" },
    run: { dflt: "#008b8b", label: "Running" },
    retry: { dflt: "#e3b300", label: "Retry" },
    halt: { dflt: "#c13067", label: "Halted" }
  };
  var STATUS_KEYS = ["done", "run", "retry", "halt"];
  function hexColor(v) { return typeof v === "string" && /^#[0-9a-fA-F]{6}$/.test(v) ? v.toLowerCase() : null; }
  function statusDefaults() { var o = {}; STATUS_KEYS.forEach(function (k) { o[k] = STATUS[k].dflt; }); return o; }
  // Logo appearance (OWNER-UX § 6c "User-adjustable"): per logo state (brand.js logoState) the claw colour, the glow
  // colour, whether it glows, and the fade-in / fade-out seconds (0.5–10, step 0.5), saved under view.logo; `same`
  // gives every state the running state's times. Defaults are the S005 look (the "none" state does not glow).
  // 4.4 (§ 6c.2 C): the colour paints the body and the claws; a paused row (grey, no glow); none.body = the body's
  // colour in state none ("" = the theme's teal); watch = per part (body, claws) and state the "Show on" switches.
  var LOGO_STATES = ["none", "running", "paused", "warn", "stopped"];
  var LOGO_WATCH = ["running", "paused", "warn", "stopped"];
  var LOGO = {
    none: { claw: "#9d52ec", glow: "#9d52ec", on: false, label: "No glow", what: "nothing is running and nothing needs you" },
    running: { claw: "#9d52ec", glow: "#9d52ec", on: true, label: "Running", what: "a loop is running" },
    paused: { claw: "#8b95a1", glow: "#9aa3ad", on: false, label: "Paused", what: "you stopped or paused a loop that still has steps left" },
    warn: { claw: "#e39a00", glow: "#f0a500", on: true, label: "Usage ≥ 90%", what: "a plan usage window is at 90% or more" },
    stopped: { claw: "#e0313c", glow: "#ff3b47", on: true, label: "Stopped", what: "a loop stopped with steps left, a limit was reached or the connection was lost" }
  };
  var FADE_MIN = 0.5, FADE_MAX = 10, FADE_DFLT = 2;
  function fadeSec(v) {
    if (typeof v !== "number" || !isFinite(v)) return null;
    return Math.round(Math.min(FADE_MAX, Math.max(FADE_MIN, v)) * 2) / 2;
  }
  function logoDefaults() {
    var o = { same: false };
    LOGO_STATES.forEach(function (s) {
      o[s] = { claw: LOGO[s].claw, glow: LOGO[s].glow, on: LOGO[s].on, fin: FADE_DFLT, fout: FADE_DFLT };
    });
    o.none.body = "";
    o.watch = { body: watchDefaults(), claws: watchDefaults() };
    return o;
  }
  function watchDefaults() { var o = {}; LOGO_WATCH.forEach(function (s) { o[s] = true; }); return o; }
  function sanitizeLogo(src) {
    var l = src && typeof src === "object" && !Array.isArray(src) ? src : {}, o = logoDefaults();
    if (typeof l.same === "boolean") o.same = l.same;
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
    ["body", "claws"].forEach(function (part) {
      var x = w[part] && typeof w[part] === "object" ? w[part] : {};
      LOGO_WATCH.forEach(function (s) { if (typeof x[s] === "boolean") o.watch[part][s] = x[s]; });
    });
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
    return { name: name, css: "@keyframes " + name + " { 0%, 100% { filter: drop-shadow(0 0 0 transparent) drop-shadow(0 0 0 transparent); } " + split + "% { filter: drop-shadow(0 0 3px var(--glow)) " +
      "drop-shadow(0 0 8px color-mix(in srgb, var(--glow) 60%, transparent)); } }" };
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
      LOGO_STATES.forEach(function (s) {
        var o = {}, a = view.logo[s] || {}, b = patch.logo[s] && typeof patch.logo[s] === "object" ? patch.logo[s] : {};
        for (k in a) o[k] = a[k];
        for (k in b) o[k] = b[k];
        lg[s] = o;
      });
      var wa = view.logo.watch || {}, wb = patch.logo.watch && typeof patch.logo.watch === "object" ? patch.logo.watch : {};
      lg.watch = {};
      ["body", "claws"].forEach(function (part) {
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
      "data-motion-pref": v.motion, "data-explain": v.explain, "data-palette": v.palette,
      "data-logo-glow-none": v.logo.none.on ? "on" : "off", "data-logo-glow-running": v.logo.running.on ? "on" : "off",
      "data-logo-glow-paused": v.logo.paused.on ? "on" : "off", "data-logo-glow-warn": v.logo.warn.on ? "on" : "off",
      "data-logo-glow-stopped": v.logo.stopped.on ? "on" : "off" };
  }
  // The CSS variables of the status colours (set on <html> with the CSSOM, allowed under the CSP).
  function cssVars(view) {
    var v = sanitize(view), o = {};
    STATUS_KEYS.forEach(function (k) { o["--st-" + k] = v.status[k]; });
    o["--body-none"] = v.logo.none.body; // "" removes the variable: the body keeps the theme's teal
    LOGO_STATES.forEach(function (s) { // the logo's per-state variables (app.css maps them through .logo-glow[data-state])
      var t = logoTimes(v.logo, s), kf = logoKeyframes(t.fin, t.fout);
      o["--claw-" + s] = v.logo[s].claw; o["--glow-" + s] = v.logo[s].glow;
      o["--fade-in-" + s] = t.fin + "s"; o["--fade-out-" + s] = t.fout + "s";
      o["--anim-" + s] = kf ? kf.name : "logo-glow";
    });
    return o;
  }
  function reset(view, part) { // part "status" / "logo" resets that group only; anything else resets everything
    if (part === "status") return merge(view, { status: statusDefaults() });
    if (part === "logo") { var r = merge(view, {}); r.logo = logoDefaults(); return r; }
    return defaults();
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

  var api = { KEY: KEY, SPEC: SPEC, STATUS: STATUS, defaults: defaults, sanitize: sanitize, parse: parse, merge: merge,
    resolveTheme: resolveTheme, attrs: attrs, cssVars: cssVars, resetView: reset, hexColor: hexColor,
    LOGO_STATES: LOGO_STATES, LOGO_WATCH: LOGO_WATCH, LOGO: LOGO, logoTimes: logoTimes, logoSplit: logoSplit, logoKeyframes: logoKeyframes,
    fmtHM: fmtHM, fmtTime: fmtTime };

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
        win.dispatchEvent(new win.CustomEvent("loopweb:view", { detail: { view: api.get(), theme: a["data-theme"] } }));
      }
    }
    api.get = function () { return merge(current, {}); };
    api.theme = function () { return html.getAttribute("data-theme") || "light"; };
    api.set = function (patch) { current = merge(current, patch); save(current); apply(true); syncMenu(); };
    api.reset = function (part) { current = reset(current, part); save(current); apply(true); syncMenu(); };
    api.clock = function () { return current.clock; };
    api.fmtHM = function (h, m, clock) { return fmtHM(h, m, clock || current.clock); };
    api.fmtTime = function (epoch, zone, clock, now) { return fmtTime(epoch, zone, clock || current.clock, now); };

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

    // ---------- the View menu (top bar button #view-open; popover built here, text only) ----------
    var btn = null, pop = null, radios = {}, colours = {}, logoIn = {};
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
      LOGO_STATES.forEach(function (s) {
        var c = logoIn[s], t = logoTimes(current.logo, s);
        if (!c) return;
        c.claw.value = current.logo[s].claw; c.glow.value = current.logo[s].glow; c.on.checked = current.logo[s].on;
        c.fin.value = String(t.fin); c.fout.value = String(t.fout);
        c.fin.disabled = c.fout.disabled = current.logo.same && s !== "running";
        if (c.body) c.body.value = current.logo.none.body || (api.theme() === "dark" ? "#0ae6d1" : "#08b3a3");
      });
      ["body", "claws"].forEach(function (pt) {
        var w = logoIn["watch-" + pt];
        if (w) LOGO_WATCH.forEach(function (s) { w[s].checked = current.logo.watch[pt][s] !== false; });
      });
    }
    // An ⓘ tip (OWNER-UX § 6b) after a control: a small button that shows or hides one line of help under it.
    var tipN = 0;
    function tipAfter(holder, label, text) {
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
      var fs = el("fieldset", "view-group view-logo"), tips = [];
      fs.appendChild(el("legend", null, "Logo"));
      fs.appendChild(el("p", "view-hint muted", "How the lobster looks in each state: the body shows the project on screen, " +
        "the claws your other projects. The tooltip always names the state in words."));
      var prev = el("div", "view-logo-preview");
      prev.setAttribute("aria-label", "Preview of the five logo states on the body and the claws"); prev.setAttribute("role", "img");
      LOGO_STATES.forEach(function (s) {
        var item = el("span", "view-logo-prev"), logo = el("span", "logo");
        var gb = el("span", "logo-glow logo-glow-body"), gc = el("span", "logo-glow logo-glow-claws");
        logo.setAttribute("data-state", s); logo.setAttribute("aria-hidden", "true");
        gb.setAttribute("data-state", s); gc.setAttribute("data-state", s);
        gb.appendChild(el("span", "logo-layer logo-body")); logo.appendChild(gb);
        gc.appendChild(el("span", "logo-layer logo-claws")); logo.appendChild(gc);
        item.appendChild(logo); item.appendChild(el("span", null, LOGO[s].label));
        prev.appendChild(item);
      });
      fs.appendChild(prev);
      function ctl(parent, label, input, tipText) {
        var lab = el("label", "view-ctl");
        lab.appendChild(input); lab.appendChild(doc.createTextNode(" " + label));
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
      fs.appendChild(top);
      LOGO_STATES.forEach(function (s) {
        var row = el("div", "view-logo-row"), c = {}, name = LOGO[s].label;
        row.id = "view-logo-" + s;
        row.appendChild(el("strong", null, name));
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
          colour("body", "Body", "The colour of the body while " + LOGO[s].what + ". \"Theme teal\" puts back the theme's teal.");
          var teal = el("button", "chip view-logo-teal", "Theme teal");
          teal.type = "button"; teal.id = "view-logo-none-teal";
          teal.addEventListener("click", function () { api.set({ logo: { none: { body: "" } } }); });
          row.appendChild(teal); c.teal = teal;
        } else {
          colour("claw", "Colour", "The colour of the body and the claws while " + LOGO[s].what + ".");
        }
        colour("glow", "Glow", "The colour of the glow around the lobster while " + LOGO[s].what + ". It may differ from its colour.");
        var on = el("input"); on.type = "checkbox"; on.id = "view-logo-" + s + "-on";
        on.addEventListener("change", function () { var p = {}; p[s] = { on: on.checked }; api.set({ logo: p }); });
        c.on = ctl(row, "Glows", on, "Off: the lobster keeps its colour while " + LOGO[s].what + ", without a glow.");
        seconds("fin", "Fade in (s)", "Seconds the glow takes to brighten, 0.5 to 10 in steps of 0.5 (default 2).");
        seconds("fout", "Fade out (s)", "Seconds the glow takes to dim again, 0.5 to 10 in steps of 0.5 (default 2).");
        flushTips(row);
        logoIn[s] = c;
        fs.appendChild(row);
      });
      [["body", "Show on the body", "the body (the project on screen)"], ["claws", "Show on the claws", "the claws (your other projects)"]].forEach(function (pt) {
        var row = el("div", "view-logo-row view-logo-watch");
        row.id = "view-logo-watch-" + pt[0];
        row.appendChild(el("strong", null, pt[1]));
        logoIn["watch-" + pt[0]] = {};
        LOGO_WATCH.forEach(function (s) {
          var i = el("input"); i.type = "checkbox"; i.id = "view-logo-watch-" + pt[0] + "-" + s;
          i.addEventListener("change", function () {
            var w = {}; w[pt[0]] = {}; w[pt[0]][s] = i.checked; api.set({ logo: { watch: w } });
          });
          logoIn["watch-" + pt[0]][s] = ctl(row, LOGO[s].label, i, "Off: " + pt[2] + " ignore the " + LOGO[s].label.toLowerCase() +
            " state and show the worst state left that is on, else no glow. On by default.");
        });
        flushTips(row);
        fs.appendChild(row);
      });
      var foot = el("div", "view-logo-foot"), lreset = el("button", "chip view-logo-reset", "Reset logo");
      lreset.type = "button";
      lreset.addEventListener("click", function () { api.reset("logo"); });
      foot.appendChild(lreset);
      foot.appendChild(tipAfter(foot, "Reset logo", "Puts the logo's colours, glows, times and Show on switches back to the defaults; the other view settings stay."));
      fs.appendChild(foot);
      return fs;
    }
    function isOpen() { return !!(pop && !pop.hidden); }
    function close(refocus) {
      if (!isOpen()) return;
      pop.hidden = true; btn.setAttribute("aria-expanded", "false");
      if (refocus) btn.focus();
    }
    function open() {
      pop.hidden = false; btn.setAttribute("aria-expanded", "true");
      var first = pop.querySelector("input:checked") || pop.querySelector("input,button");
      if (first) first.focus();
    }
    function build() {
      btn = doc.getElementById("view-open");
      if (!btn) return;
      pop = el("div", "view-pop");
      pop.id = "view-pop"; pop.hidden = true;
      pop.setAttribute("role", "dialog"); pop.setAttribute("aria-label", "View settings");
      pop.appendChild(el("h2", "view-h", "View"));
      pop.appendChild(el("p", "view-sub muted", "Saved in this browser only."));
      Object.keys(SPEC).forEach(function (k) {
        var s = SPEC[k], fs = el("fieldset", "view-group"), id = "view-" + k;
        fs.appendChild(el("legend", null, s.label));
        radios[k] = [];
        s.values.forEach(function (val) {
          var lab = el("label", "view-opt"), r = el("input");
          r.type = "radio"; r.name = id; r.value = val; r.id = id + "-" + val;
          r.addEventListener("change", function () { if (r.checked) { var p = {}; p[k] = val; api.set(p); } });
          lab.appendChild(r); lab.appendChild(doc.createTextNode(" " + s.options[val]));
          fs.appendChild(lab); radios[k].push(r);
        });
        if (s.hint) fs.appendChild(el("p", "view-hint muted", s.hint));
        pop.appendChild(fs);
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
      var sreset = el("button", "chip view-status-reset", "Reset");
      sreset.type = "button";
      sreset.addEventListener("click", function () { api.reset("status"); });
      sfs.appendChild(sreset);
      sfs.appendChild(el("p", "view-hint muted", "The colours of step states: finished, running, retrying and halted."));
      pop.appendChild(sfs);
      pop.appendChild(logoSection());
      var reset = el("button", "chip view-reset", "Reset view");
      reset.type = "button";
      reset.addEventListener("click", function () { api.reset(); var r = pop.querySelector("input:checked"); if (r) r.focus(); });
      pop.appendChild(reset);
      btn.parentNode.appendChild(pop);
      btn.setAttribute("aria-controls", pop.id);
      btn.addEventListener("click", function () { if (isOpen()) close(false); else open(); });
      pop.addEventListener("keydown", function (e) {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(true); }
      });
      doc.addEventListener("click", function (e) {
        if (isOpen() && !pop.contains(e.target) && e.target !== btn && !btn.contains(e.target)) close(false);
      });
      doc.addEventListener("focusin", function (e) {
        if (isOpen() && !pop.contains(e.target) && e.target !== btn) close(false);
      });
      syncMenu();
    }
    if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", build); else build();
  };

  return api;
});
