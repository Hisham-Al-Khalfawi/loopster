/* Loopster web dashboard: the left panel and pinned sections (OWNER-UX § 6k, 4.4 S011). Plain script, no library,
   no build step. A section registry (id, label, icon, tip, badge, spec) lists one button per section in a panel on
   the left edge: expanded (icon + label + live badge) or an icon rail with tooltips, its state remembered in this
   browser; at 768 px and narrower an off-canvas drawer opened from ☰ in the top bar (Escape closes it). A button
   opens the section's dialog (the shared dialog of cardlog.js). Every dialog's header has a 📌 pin: pinning closes
   the dialog and shows the same content, from the same render function, as a section below the Charts panel; its
   header has ⤢ (open as dialog) and 📌 unpin. Pins are kept in left-panel order, remembered in this browser and
   in the deep link (#pins=steps,logs; the link wins over the memory). The panel never covers the Controls drawer
   (--lp-w narrows the drawer's maximum width; opening the drawer closes the off-canvas panel).
   4.4 S012: setSections(list) sets the whole list at once (sections come and go with the data); a section with
   open(opener) is its own dialog and has no pin (the dependency map); Step pins are step:<program key>/<id> and
   step:current (follows the running step).
   Pure helpers (parsePins, withPins, restore, normPins, togglePin, mode, navNext, badgeText, parseStore,
   serializeStore, stepPinId, parseStepPin, stepPins) are exported for the node tests. CSP rules: textContent only, no HTML strings, no style attribute
   (widths through CSS classes and custom properties set by CSSOM). Browser: window.LoopPanel. Node: module.exports. */
(function (root, factory) {
  var api = factory(root);
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.LoopPanel = api;
})(typeof window !== "undefined" ? window : null, function (root) {
  "use strict";

  var NARROW = 768, LS_KEY = "loopweb.panel", WIDTH = { expanded: 220, rail: 52, drawer: 0 };

  // ---------- pure helpers ----------
  function hashItems(h) { return String(h || "").replace(/^#/, "").split("&").filter(function (x) { return x; }); }
  function dec(v) { try { return decodeURIComponent(v); } catch (e) { return v; } }
  function uniq(list) {
    var seen = {}, out = [];
    (Array.isArray(list) ? list : []).forEach(function (x) {
      x = x === null || x === undefined ? "" : String(x).trim();
      if (x && !seen[x]) { seen[x] = 1; out.push(x); }
    });
    return out;
  }
  // #pins=a,b → ["a", "b"]; null when the address has no pins item (an empty "pins=" means: nothing pinned)
  function parsePins(h) {
    var out = null;
    hashItems(h).forEach(function (x) {
      var i = x.indexOf("="); if (i < 0 || x.slice(0, i) !== "pins") return;
      out = uniq(x.slice(i + 1).split(",").map(dec));
    });
    return out;
  }
  // the address with the pins item set (other items kept as they are); no pins → the item is left out
  function withPins(h, pins) {
    var rest = hashItems(h).filter(function (x) { var i = x.indexOf("="); return (i < 0 ? x : x.slice(0, i)) !== "pins"; });
    var p = uniq(pins);
    if (p.length) rest.push("pins=" + p.map(function (x) { return encodeURIComponent(x).replace(/%3A/gi, ":").replace(/%2F/gi, "/"); }).join(","));
    return rest.length ? "#" + rest.join("&") : "";
  }
  // remembered state: {state: "expanded" | "rail", pins: [ids]}
  function parseStore(s) {
    var o = null; try { o = JSON.parse(s || "null"); } catch (e) { o = null; }
    o = o && typeof o === "object" ? o : {};
    return { state: o.state === "rail" ? "rail" : "expanded", pins: uniq(o.pins) };
  }
  function serializeStore(st) { var s = parseStore(JSON.stringify(st || {})); return JSON.stringify(s); }
  // which pins to show: the link's when it has a pins item, else the remembered ones
  function restore(h, stored) { var p = parsePins(h); return p !== null ? p : uniq(stored); }
  // pins in left-panel order (order = the registry's ids); ids the panel does not list keep their order after them
  function normPins(pins, order) {
    var p = uniq(pins), ord = Array.isArray(order) ? order : [];
    var idx = function (x) { var i = ord.indexOf(x); return i < 0 ? ord.length : i; };
    return p.map(function (x, i) { return [idx(x), i, x]; })
      .sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; })
      .map(function (a) { return a[2]; });
  }
  function togglePin(pins, id, on) {
    var p = uniq(pins).filter(function (x) { return x !== id; });
    if (on && id) p.push(String(id));
    return p;
  }
  // panel mode for a viewport width: "drawer" (off-canvas, ☰) at 768 px and narrower, else the remembered state
  function mode(state, width) {
    if (typeof width === "number" && width <= NARROW) return "drawer";
    return state === "rail" ? "rail" : "expanded";
  }
  // index an arrow key (or Home/End) moves to among n panel buttons; -1 = not a navigation key
  function navNext(n, cur, k) {
    if (!(n > 0)) return -1;
    if (k === "ArrowDown") return cur < 0 ? 0 : (cur + 1) % n;
    if (k === "ArrowUp") return cur < 0 ? n - 1 : (cur - 1 + n) % n;
    if (k === "Home") return 0;
    if (k === "End") return n - 1;
    return -1;
  }
  // a small live badge: nothing for 0 or no value, "99+" above 99, text as it is
  function badgeText(v) {
    if (v === null || v === undefined || v === false || v === "") return "";
    if (typeof v === "number") return isFinite(v) && v > 0 ? (v > 99 ? "99+" : String(Math.round(v))) : "";
    return String(v);
  }

  // ---------- registry ----------
  // sec = {id, label, icon, tip, badge() → number | text, badgeLabel(n) → words, spec() → the dialog object of
  // cardlog.js open() ({key, title, stamp, render(body), dlg}) — the same render serves dialog and pinned section}
  // Step pins (4.4 S012): step:<program key>/<step id> follows that step, step:current the running one
  var CURRENT_STEP = "step:current";
  function stepPinId(programKey, step) { return "step:" + programKey + "/" + step; }
  function parseStepPin(id) {
    id = id === null || id === undefined ? "" : String(id);
    if (id === CURRENT_STEP) return { program_key: null, step: null, current: true };
    if (id.indexOf("step:") !== 0) return null;
    var rest = id.slice(5), i = rest.lastIndexOf("/");
    if (i <= 0 || i === rest.length - 1) return null;
    return { program_key: rest.slice(0, i), step: rest.slice(i + 1), current: false };
  }
  function stepPins(pins) { return uniq(pins).filter(function (x) { return parseStepPin(x) !== null; }); }

  var REG = [];
  function register(sec) {
    if (!sec || !sec.id) return;
    var i = -1; REG.forEach(function (s, j) { if (s.id === sec.id) i = j; });
    if (i >= 0) REG[i] = sec; else REG.push(sec);
    if (P.ready) { renderButtons(); renderPins(); }
  }
  // the page's whole section list at once, in left-panel order (sections come and go with the data); true = ids changed
  function setSections(list) {
    var seen = {}, next = [];
    (Array.isArray(list) ? list : []).forEach(function (s) { if (s && s.id && !seen[s.id]) { seen[s.id] = 1; next.push(s); } });
    var changed = next.map(function (s) { return s.id; }).join("\n") !== REG.map(function (s) { return s.id; }).join("\n");
    REG = next;
    if (P.ready) { renderButtons(); if (changed) renderPins(); }
    return changed;
  }
  function sections() { return REG.slice(); }
  function get(id) { return REG.filter(function (s) { return s.id === id; })[0] || null; }

  // ---------- the DOM ----------
  var P = { ready: false, state: "expanded", pins: [], open: false, mode: "expanded", resolve: null, onChange: null,
    nav: null, list: null, toggle: null, burger: null, backdrop: null, host: null, bodies: {}, refocus: null };
  function doc() { return root.document; }
  function mk(tag, c, text) {
    var e = doc().createElement(tag);
    if (c) e.className = c;
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }
  function btn(c, text, label, tip) {
    var b = mk("button", c, text); b.type = "button";
    if (label) b.setAttribute("aria-label", label);
    if (tip) b.title = tip;
    return b;
  }
  function save() { try { root.localStorage.setItem(LS_KEY, serializeStore({ state: P.state, pins: P.pins })); } catch (e) { /* private mode */ } }
  function loadStore() { try { return parseStore(root.localStorage.getItem(LS_KEY)); } catch (e) { return parseStore(null); } }
  function syncHash() {
    var h = withPins(root.location.hash, P.pins);
    if (h === (root.location.hash || "")) return;
    try { root.history.replaceState(null, "", root.location.pathname + root.location.search + h); } catch (e) { /* still works */ }
  }
  function spec(id) {
    var s = get(id);
    if (s && typeof s.spec === "function") return s.spec();
    return P.resolve ? P.resolve(id) : null;
  }
  function titleOf(o, id) {
    if (!o) { var s = get(id); return s ? s.label : id; }
    return typeof o.title === "function" ? o.title() : String(o.title || id);
  }

  // opts = {resolve(id) → dialog object for a pin the registry does not list (a card, a step), onChange()}
  function mount(opts) {
    if (P.ready || !root || !root.document) return;
    opts = opts || {};
    P.resolve = opts.resolve || null; P.onChange = opts.onChange || null;
    var d = doc(), st = loadStore();
    P.state = st.state;
    P.pins = restore(root.location.hash, st.pins);
    var nav = d.getElementById("left-panel");
    if (!nav) { nav = mk("nav"); nav.id = "left-panel"; d.body.insertBefore(nav, d.body.firstChild); }
    nav.className = "lp"; nav.setAttribute("aria-label", "Sections");
    while (nav.firstChild) nav.removeChild(nav.firstChild);
    var head = mk("div", "lp-head");
    var tg = btn("chip lp-toggle", "«", null, null);
    tg.setAttribute("aria-controls", "lp-list");
    tg.addEventListener("click", function () {
      if (P.mode === "drawer") { closeDrawer(); return; }
      P.state = P.state === "rail" ? "expanded" : "rail"; save(); apply();
    });
    var h = mk("h2", "lp-title", "Sections");
    var tip = btn("view-tip-btn lp-tip", "i", "About the Sections panel",
      "Each button opens a section in a dialog. 📌 in a dialog's header pins it to the home page below the Charts panel; 📌 on a pinned section turns it back into a button. « folds the panel to icons. Remembered in this browser.");
    var tipText = mk("p", "view-tip muted lp-tip-text", tip.title); tipText.id = "lp-tip-text"; tipText.hidden = true;
    tip.setAttribute("aria-expanded", "false"); tip.setAttribute("aria-controls", tipText.id);
    tip.addEventListener("click", function () { tipText.hidden = !tipText.hidden; tip.setAttribute("aria-expanded", tipText.hidden ? "false" : "true"); });
    head.appendChild(tg); head.appendChild(h); head.appendChild(tip);
    var list = mk("ul", "lp-list"); list.id = "lp-list";
    list.addEventListener("keydown", function (e) {
      var bs = Array.prototype.slice.call(list.querySelectorAll("button.lp-btn"));
      var j = navNext(bs.length, bs.indexOf(d.activeElement), e.key); if (j < 0) return;
      e.preventDefault(); bs[j].focus();
    });
    nav.appendChild(head); nav.appendChild(tipText); nav.appendChild(list);
    nav.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && P.mode === "drawer" && P.open) { e.preventDefault(); closeDrawer(); }
    });
    var bd = d.getElementById("lp-backdrop");
    if (!bd) { bd = mk("div", "lp-backdrop"); bd.id = "lp-backdrop"; d.body.appendChild(bd); }
    bd.hidden = true; bd.addEventListener("click", closeDrawer);
    var bg = d.getElementById("lp-open");
    if (bg) bg.addEventListener("click", function () { if (P.open) closeDrawer(); else openDrawer(); });
    var host = d.getElementById("pins");
    if (!host) {
      host = mk("div"); host.id = "pins";
      var ch = d.getElementById("charts");
      if (ch && ch.parentNode) ch.parentNode.insertBefore(host, ch.nextSibling); else d.body.appendChild(host);
    }
    host.className = "pins"; host.setAttribute("aria-label", "Pinned sections");
    P.nav = nav; P.list = list; P.toggle = tg; P.burger = bg; P.backdrop = bd; P.host = host; P.ready = true;
    root.addEventListener("resize", apply);
    root.addEventListener("hashchange", function () {
      var p = parsePins(root.location.hash); if (p === null) { syncHash(); return; }
      if (p.join(",") !== P.pins.join(",")) { P.pins = p; save(); renderAll(); if (P.onChange) P.onChange(); }
    });
    apply(); renderAll(); syncHash();
  }
  function apply() {
    if (!P.ready) return;
    var b = doc().body, de = doc().documentElement, m = mode(P.state, root.innerWidth);
    if (m !== "drawer") P.open = false;
    P.mode = m;
    b.classList.toggle("lp-expanded", m === "expanded");
    b.classList.toggle("lp-rail", m === "rail");
    b.classList.toggle("lp-drawer", m === "drawer");
    b.classList.toggle("lp-drawer-open", m === "drawer" && P.open);
    P.nav.setAttribute("data-mode", m);
    de.style.setProperty("--lp-w", WIDTH[m] + "px");
    var exp = m === "drawer" ? P.open : m === "expanded";
    P.toggle.textContent = m === "drawer" ? "✕" : (m === "rail" ? "»" : "«");
    P.toggle.setAttribute("aria-expanded", exp ? "true" : "false");
    P.toggle.setAttribute("aria-label", m === "drawer" ? "Close the Sections panel" : (m === "rail" ? "Expand the Sections panel" : "Fold the Sections panel to icons"));
    P.toggle.title = m === "drawer" ? "Close the Sections panel (Escape)" : (m === "rail" ? "Show labels (remembered in this browser)" : "Fold to an icon rail (remembered in this browser)");
    if (P.burger) { P.burger.setAttribute("aria-expanded", m === "drawer" && P.open ? "true" : "false"); }
    P.backdrop.hidden = !(m === "drawer" && P.open);
    var off = m === "drawer" && !P.open;
    P.nav.inert = off; if (off) P.nav.setAttribute("inert", ""); else P.nav.removeAttribute("inert");
    if (off) P.nav.setAttribute("aria-hidden", "true"); else P.nav.removeAttribute("aria-hidden");
  }
  function openDrawer() {
    if (!P.ready || P.mode !== "drawer") return;
    P.open = true; apply();
    var f = P.list.querySelector("button.lp-btn") || P.toggle; if (f) f.focus();
  }
  function closeDrawer() {
    if (!P.ready || !P.open) return;
    P.open = false; apply();
    if (P.burger && P.burger.focus) P.burger.focus();
  }
  function renderButtons() {
    if (!P.ready) return;
    var a = doc().activeElement, fid = a && a.getAttribute && P.list.contains(a) ? a.getAttribute("data-sec") : null;
    while (P.list.firstChild) P.list.removeChild(P.list.firstChild);
    REG.forEach(function (s) {
      var li = mk("li", "lp-item"), pinned = P.pins.indexOf(s.id) >= 0;
      var n = typeof s.badge === "function" ? s.badge() : null, bt = badgeText(n);
      var words = s.label + (pinned ? " (pinned below the charts)" : "") + (bt && s.badgeLabel ? " — " + s.badgeLabel(n) : (bt ? " — " + bt : ""));
      var b = btn("lp-btn" + (pinned ? " pinned" : ""), null, words, (s.tip || s.label) + (pinned ? " — pinned: goes to its section" : " — opens a dialog"));
      b.setAttribute("data-sec", s.id);
      if (!pinned) b.setAttribute("aria-haspopup", "dialog");
      b.appendChild(mk("span", "lp-icon", s.icon || "•")).setAttribute("aria-hidden", "true");
      b.appendChild(mk("span", "lp-label", s.label)).setAttribute("aria-hidden", "true");
      if (pinned) b.appendChild(mk("span", "lp-pinmark", "📌")).setAttribute("aria-hidden", "true");
      var bg = mk("span", "lp-badge", bt); bg.hidden = !bt; bg.setAttribute("aria-hidden", "true"); b.appendChild(bg);
      b.addEventListener("click", function () { activate(s.id, b); });
      li.appendChild(b); P.list.appendChild(li);
    });
    if (fid) { var x = P.list.querySelector('button[data-sec="' + fid + '"]'); if (x) x.focus(); }
  }
  // a left-panel button: open the dialog, or (pinned) go to the section
  function activate(id, opener) {
    if (P.mode === "drawer") { P.open = false; apply(); }
    var s = get(id);
    if (s && typeof s.open === "function") { s.open(opener); return; } // a section that is its own dialog (no pin)
    if (P.pins.indexOf(id) >= 0) {
      var sec = P.host.querySelector('[data-pin="' + cssq(id) + '"]');
      if (sec) { sec.scrollIntoView({ block: "start" }); var h = sec.querySelector(".pin-title"); if (h) h.focus({ preventScroll: true }); }
      return;
    }
    openDialog(id, function () { return P.list.querySelector('button[data-sec="' + cssq(id) + '"]') || opener; });
  }
  function cssq(s) { return root.CSS && root.CSS.escape ? root.CSS.escape(s) : String(s).replace(/["\\]/g, "\\$&"); }
  function openDialog(id, refocus) {
    var D = root.LoopCardDialog, o = spec(id); if (!D || !o) return;
    if (refocus) o.refocus = refocus;
    D.open(o);
  }
  // 📌 in a dialog header (cardlog.js onPin): pin the dialog on screen and close it
  function pin(o) {
    if (!P.ready || !o || !o.key) return;
    P.pins = normPins(togglePin(P.pins, o.key, true), REG.map(function (s) { return s.id; }));
    save(); syncHash();
    var D = root.LoopCardDialog; P.refocus = null;
    if (D && D.isOpen()) D.close();
    renderAll();
    var sec = P.host.querySelector('[data-pin="' + cssq(o.key) + '"]');
    if (sec) { sec.scrollIntoView({ block: "start" }); var h = sec.querySelector(".pin-title"); if (h) h.focus({ preventScroll: true }); }
    if (P.onChange) P.onChange();
  }
  function unpin(id) {
    P.pins = togglePin(P.pins, id, false); save(); syncHash(); renderAll();
    var b = P.list.querySelector('button[data-sec="' + cssq(id) + '"]');
    if (b && P.mode !== "drawer") b.focus(); else if (P.host.querySelector(".pin-title")) P.host.querySelector(".pin-title").focus();
    if (P.onChange) P.onChange();
  }
  function isPinned(id) { return P.pins.indexOf(id) >= 0; }
  function pins() { return P.pins.slice(); }
  function renderAll() { renderButtons(); renderPins(); }
  function renderPins() {
    if (!P.ready) return;
    var order = REG.map(function (s) { return s.id; }), ids = normPins(P.pins, order), keep = {};
    ids.forEach(function (id) { keep[id] = 1; });
    Array.prototype.slice.call(P.host.children).forEach(function (n) { if (!keep[n.getAttribute("data-pin")]) { P.host.removeChild(n); delete P.bodies[n.getAttribute("data-pin")]; } });
    ids.forEach(function (id) {
      var sec = P.host.querySelector('[data-pin="' + cssq(id) + '"]');
      if (!sec) sec = buildSection(id);
      P.host.appendChild(sec); // keeps left-panel order
      fillSection(id, false);
    });
    P.host.hidden = !ids.length;
  }
  function buildSection(id) {
    var sec = mk("section", "panel pin-sec"); sec.setAttribute("data-pin", id);
    var head = mk("header", "pin-head"), h = mk("h2", "pin-title"); h.tabIndex = -1;
    var ex = btn("chip pin-expand", "⤢", null, "Open this section as a dialog");
    ex.addEventListener("click", function () { openDialog(id, function () { var s = P.host.querySelector('[data-pin="' + cssq(id) + '"] .pin-expand'); return s; }); fillSection(id, false); });
    var up = btn("chip pin-unpin", "📌", null, "Unpin: remove this section from the home page (its button stays in the Sections panel)");
    up.setAttribute("aria-pressed", "true");
    up.addEventListener("click", function () { unpin(id); });
    head.appendChild(h); head.appendChild(ex); head.appendChild(up);
    var body = mk("div", "pin-body");
    sec.appendChild(head); sec.appendChild(body);
    P.bodies[id] = body;
    return sec;
  }
  // render (or re-render, keeping the section's scroll) one pinned section with its dialog's render function
  function fillSection(id, keep) {
    var sec = P.host && P.host.querySelector('[data-pin="' + cssq(id) + '"]'); if (!sec) return;
    var body = sec.querySelector(".pin-body"), h = sec.querySelector(".pin-title");
    var ex = sec.querySelector(".pin-expand"), up = sec.querySelector(".pin-unpin");
    var o = spec(id), t = titleOf(o, id), D = root.LoopCardDialog;
    h.textContent = t;
    ex.setAttribute("aria-label", "Open " + t + " as a dialog");
    up.setAttribute("aria-label", "Unpin " + t);
    var top = body.scrollTop, y = root.scrollY;
    while (body.firstChild) body.removeChild(body.firstChild);
    if (D && D.key() === id) { body.appendChild(mk("p", "muted", "Shown in the dialog.")); return; } // one copy on screen
    if (!o) { body.appendChild(mk("p", "muted", "Not available in this project yet.")); return; }
    try { o.render(body); } catch (e) { body.appendChild(mk("p", "st-bad", "Could not show this section: " + e.message)); }
    if (keep) { body.scrollTop = top; if (root.scrollY !== y) root.scrollTo(root.scrollX, y); }
  }
  // live updates: re-render one pinned section (or every one) in place
  function refresh(id) {
    if (!P.ready) return;
    if (id) { if (isPinned(id)) fillSection(id, true); return; }
    P.pins.forEach(function (x) { fillSection(x, true); });
  }
  // the dialog closed or changed: a pinned section it showed comes back
  function dialogChanged() { if (P.ready) P.pins.forEach(function (x) { fillSection(x, true); }); }

  return { NARROW: NARROW, LS_KEY: LS_KEY, parsePins: parsePins, withPins: withPins, restore: restore, normPins: normPins,
    togglePin: togglePin, mode: mode, navNext: navNext, badgeText: badgeText, parseStore: parseStore, serializeStore: serializeStore,
    CURRENT_STEP: CURRENT_STEP, stepPinId: stepPinId, parseStepPin: parseStepPin, stepPins: stepPins, setSections: setSections,
    register: register, sections: sections, get: get, mount: mount, apply: apply, openDrawer: openDrawer, closeDrawer: closeDrawer,
    renderButtons: renderButtons, pin: pin, unpin: unpin, isPinned: isPinned, pins: pins, refresh: refresh,
    dialogChanged: dialogChanged, activate: activate };
});
