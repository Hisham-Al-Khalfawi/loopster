/* Loopster web dashboard: the Warnings list (OWNER-UX § 6k.2, 4.5 S009l). One render function for the left
   panel's Warnings dialog, its pinned section and the hub page's list of every project. Records come from
   GET /api/warnings (already ordered by the server; the page re-orders with its selected project first) plus
   the page-built R4. "Seen" is per browser: localStorage loopster.warnings.seen = {id: sig}; a warning stays
   hidden until its id or sig changes (sig leaves out the live figures). Filters: project, kind, severity and
   Show seen (filters.js set "warnings": wproj, wkind, wsev, wseen). Text goes in through textContent only.
   Plain script, no library, no build step. Browser: window.LoopWarnings. Node tests: module.exports. */
(function (root, factory) {
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.LoopWarnings = api;
})(typeof window !== "undefined" ? window : null, function () {
  "use strict";

  var SEEN_KEY = "loopster.warnings.seen", MACHINE = "-";
  // ⓘ tip (tips.js, OWNER-UX § 6b) appended into `box`; nothing when the page has no LoopTips (Node tests).
  function tip(box, label, key) {
    var LT = typeof window !== "undefined" && window.LoopTips;
    if (LT && LT.attach) LT.attach(null, label, function () { return LT.lookup(key); }, { into: box, id: key });
  }
  var TIP = "Warnings: things to keep an eye on or act on before they stop Loopster: plan usage near its limit, " +
    "paused or unmonitored projects, long or costly steps, stale records. Problems lists what stops or blocks Loopster now.";
  var SEV_OPTIONS = [["warn", "warn: act or watch closely"], ["info", "info: keep an eye on it"]];
  var LINK_LABELS = { step: "Step details", brief: "Brief", owner_queue: "Owner queue", usage: "Usage",
    controls: "Controls", monitor: "Monitoring switch", hub: "Hub page", editor: "Program editor" };
  var has = function (o, k) { return Object.prototype.hasOwnProperty.call(o, k); };

  // ---------- the seen set ----------
  function parseSeen(s) {
    var v = null, o = {};
    try { v = typeof s === "string" ? JSON.parse(s) : s; } catch (e) { v = null; }
    if (!v || typeof v !== "object" || Array.isArray(v)) return o;
    Object.keys(v).forEach(function (k) { if (v[k] !== null && v[k] !== undefined && typeof v[k] !== "object") o[k] = String(v[k]); });
    return o;
  }
  function serializeSeen(seen) { return JSON.stringify(seen || {}); }
  function sigOf(w) { return w && w.sig !== null && w.sig !== undefined ? String(w.sig) : ""; }
  function isSeen(seen, w) { return !!(seen && w && has(seen, w.id) && seen[w.id] === sigOf(w)); }
  function markSeen(seen, w) { var o = Object.assign({}, seen || {}); if (w && w.id) o[w.id] = sigOf(w); return o; }
  function unsee(seen, id) { var o = Object.assign({}, seen || {}); delete o[id]; return o; }
  function pruneSeen(seen, list) { // ids that no longer exist go; a changed sig stays (it simply no longer matches)
    var ids = {}, o = {};
    (list || []).forEach(function (w) { if (w && w.id) ids[w.id] = 1; });
    Object.keys(seen || {}).forEach(function (k) { if (ids[k]) o[k] = seen[k]; });
    return o;
  }
  function unseen(list, seen) { return (list || []).filter(function (w) { return !isSeen(seen, w); }); }

  // per-browser memory (the hub page keeps no storage code of its own): get(key) → text | null, put(key, text)
  function mem() { try { return typeof window !== "undefined" && window.localStorage ? window.localStorage : null; } catch (e) { return null; } }
  function get(key) { var m = mem(); try { return m ? m.getItem(key) : null; } catch (e) { return null; } }
  function put(key, v) { var m = mem(); try { if (m) m.setItem(key, String(v)); } catch (e) { /* private mode */ } }
  function loadSeen() { return parseSeen(get(SEEN_KEY)); }
  function saveSeen(seen) { put(SEEN_KEY, serializeSeen(seen)); }

  // ---------- the left panel's badge: unseen count, amber when any is warn, muted when only info ----------
  function badge(list, seen) {
    var u = unseen(list, seen), n = u.length;
    return { n: n, tone: n ? (u.some(function (w) { return w.severity === "warn"; }) ? "warn" : "info") : null,
      text: n ? (n > 99 ? "99+" : String(n)) : "",
      label: n ? n + " unseen warning" + (n === 1 ? "" : "s") : "no unseen warnings" };
  }

  // ---------- order (as warns.py order): warn first; selected project, account and machine, others by name ----------
  function order(list, selected) {
    var key = function (w) {
      var p = w.project || null, g, name = "";
      if (p && selected && p.id === selected) g = 0; else if (!p) g = 1; else { g = 2; name = String(p.name || ""); }
      var s = typeof w.since === "number" && isFinite(w.since) ? w.since : null;
      return [w.severity === "warn" ? 0 : 1, g, name, s === null ? 1 : 0, s || 0, String(w.id)];
    };
    return (list || []).map(function (w) { return { w: w, k: key(w) }; }).sort(function (a, b) {
      for (var i = 0; i < a.k.length; i++) { if (a.k[i] < b.k[i]) return -1; if (a.k[i] > b.k[i]) return 1; }
      return 0;
    }).map(function (x) { return x.w; });
  }

  // ---------- filters ----------
  function projKey(w) { return w && w.project && w.project.id ? String(w.project.id) : MACHINE; }
  function match(w, f, seen) {
    f = f || {};
    if (f.wproj && projKey(w) !== f.wproj) return false;
    if (f.wkind && w.kind !== f.wkind) return false;
    if (f.wsev && w.severity !== f.wsev) return false;
    if (!f.wseen && isSeen(seen, w)) return false;
    return true;
  }
  function view(list, f, seen, selected) { // {shown: [{w, seen}], total, seenCount}
    var all = order(list, selected);
    return { total: all.length, seenCount: all.filter(function (w) { return isSeen(seen, w); }).length,
      shown: all.filter(function (w) { return match(w, f, seen); }).map(function (w) { return { w: w, seen: isSeen(seen, w) }; }) };
  }
  function projOptions(list) {
    var by = {}, machine = false;
    (list || []).forEach(function (w) { if (w.project && w.project.id) by[w.project.id] = String(w.project.name || w.project.id); else machine = true; });
    var out = Object.keys(by).map(function (id) { return [id, by[id]]; }).sort(function (a, b) { return a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0; });
    return (machine ? [[MACHINE, "Account and machine"]] : []).concat(out);
  }
  function kindOptions(list) {
    var by = {};
    (list || []).forEach(function (w) { if (w.kind && !by[w.kind]) by[w.kind] = w.kind + " " + String(w.label || ""); });
    return Object.keys(by).sort().map(function (k) { return [k, by[k].trim()]; });
  }

  // ---------- words ----------
  function relTime(since, now) {
    if (typeof since !== "number" || !isFinite(since) || typeof now !== "number") return "";
    var d = now - since, fut = d < 0, a = Math.abs(d), t;
    if (a < 60) return "just now";
    if (a < 3600) t = Math.floor(a / 60) + " min";
    else if (a < 86400) t = Math.floor(a / 3600) + " h";
    else t = Math.floor(a / 86400) + " d";
    return fut ? "in " + t : t + " ago";
  }
  function linkLabel(l) { return (l && l.label) || (l && LINK_LABELS[l.kind]) || "Open"; }
  function whereText(w) { return w && w.project ? String(w.project.name || w.project.id || "") : "Account and machine"; }
  function ageWords(age) {
    if (typeof age !== "number" || !isFinite(age)) return null;
    return age < 120 ? Math.round(age) + " s" : Math.floor(age / 60) + " min";
  }
  // R4 (page only): the kit the page loaded with differs from the server's now, or the stale-page watchdog
  // is lost or stale; o = {pageVersion, serverVersion, watchdog, age, since}
  function pageWarning(o) {
    o = o || {};
    var reason = null, sig = null;
    if (o.pageVersion && o.serverVersion && o.pageVersion !== o.serverVersion) {
      reason = "This page runs kit " + o.pageVersion + "; the server now runs " + o.serverVersion;
      sig = o.pageVersion + ">" + o.serverVersion;
    } else if (o.watchdog === "lost" || o.watchdog === "stale") {
      var a = ageWords(o.age);
      reason = a ? "Data not updated for " + a : "No data received from the server";
      sig = o.watchdog;
    }
    if (!reason) return null;
    return { id: "R4:-:-", kind: "R4", label: "Page older than the server", severity: "info", project: null, step: null,
      since: typeof o.since === "number" ? o.since : null, reason: reason, todo: "Reload the page", links: [],
      figures: {}, sig: sig };
  }

  // ---------- render (dialog, pin and hub alike) ----------
  // o = {list, seen, filters, selected, now (epoch s), fmtFull(ts) → text, idPrefix, error, loading,
  //      onFilter(f), onSeen(w), onUnsee(id), onLink(link, w, button), linkOk(link, w) → false hides it}
  function render(doc, root, o) {
    var mk = function (tag, cls, text) {
      var n = doc.createElement(tag); if (cls) n.className = cls;
      if (text !== undefined && text !== null) n.textContent = String(text);
      return n;
    };
    var pre = o.idPrefix || "wn", f = Object.assign({ wproj: "", wkind: "", wsev: "", wseen: "" }, o.filters || {});
    var act = doc.activeElement, focusId = act && root.contains && root.contains(act) ? act.id : null;
    while (root.firstChild) root.removeChild(root.firstChild);
    var list = o.list || [], v = view(list, f, o.seen, o.selected);
    var set = function (k, val) { var g = Object.assign({}, f); g[k] = val; if (o.onFilter) o.onFilter(g); };

    // filter bar: project, kind, severity, Show seen, clear
    var bar = mk("div", "filters flt-bar wn-bar");
    var sel = function (key, label, tip, opts) {
      var l = mk("label", "field"), c = mk("select"), o0 = mk("option", null, "all");
      o0.value = ""; c.appendChild(o0);
      var list2 = opts.slice();
      if (f[key] && !list2.some(function (x) { return x[0] === f[key]; })) list2.push([f[key], f[key]]); // a linked value stays visible
      list2.forEach(function (x) { var op = mk("option", null, x[1]); op.value = x[0]; c.appendChild(op); });
      c.value = f[key]; c.id = pre + "-flt-" + key; c.title = tip;
      c.addEventListener("change", function () { set(key, c.value); });
      l.appendChild(mk("span", "lbl", label + " ")); l.appendChild(c); bar.appendChild(l);
    };
    sel("wproj", "Project", "Shows only the warnings of this project, or those of the account and this machine", projOptions(list));
    sel("wkind", "Kind", "Shows only warnings of this kind", kindOptions(list));
    sel("wsev", "Severity", "warn: act or watch closely; info: keep an eye on it", SEV_OPTIONS);
    var cl = mk("label", "field flt-check"), cb = mk("input");
    cb.type = "checkbox"; cb.id = pre + "-flt-wseen"; cb.checked = !!f.wseen;
    cb.title = "Also lists the warnings you marked as seen (greyed, with Unsee)";
    cb.addEventListener("change", function () { set("wseen", cb.checked ? "1" : ""); });
    cl.appendChild(cb); cl.appendChild(mk("span", "lbl", " Show seen" + (v.seenCount ? " (" + v.seenCount + ")" : "")));
    bar.appendChild(cl);
    if (f.wproj || f.wkind || f.wsev || f.wseen) {
      var clr = mk("button", "linkish small", "Clear filters"); clr.type = "button"; clr.id = pre + "-flt-clear";
      clr.addEventListener("click", function () { if (o.onFilter) o.onFilter({ wproj: "", wkind: "", wsev: "", wseen: "" }); });
      bar.appendChild(clr);
    }
    tip(bar, "Warning filters", "panel:warn-filters");
    root.appendChild(bar);
    var count = mk("p", "muted small wn-count", "showing " + v.shown.length + " of " + v.total);
    count.id = pre + "-count"; count.setAttribute("aria-live", "polite"); root.appendChild(count);
    if (o.error) root.appendChild(mk("p", "st-warn wn-error", "Warnings could not be loaded (" + o.error + ")."));

    if (!v.shown.length) {
      var msg = o.loading && !list.length ? "Loading…" : !v.total ? "No warnings" :
        v.seenCount === v.total && !f.wseen ? "No warnings (" + v.seenCount + " seen: tick Show seen to list them)" : "No warning matches the filters";
      root.appendChild(mk("p", "muted wn-empty", msg));
    }
    var ul = mk("ul", "wn-list");
    v.shown.forEach(function (x) {
      var w = x.w, li = mk("li", "wn-card" + (x.seen ? " wn-seen" : ""));
      li.setAttribute("data-sev", w.severity === "warn" ? "warn" : "info"); li.setAttribute("data-kind", String(w.kind || ""));
      li.setAttribute("data-id", String(w.id || ""));
      var head = mk("div", "wn-head");
      var sev = mk("span", "wn-sev", w.severity === "warn" ? "⚠ warn" : "ⓘ info");
      sev.title = w.severity === "warn" ? "Act, or watch closely: it may stop Loopster soon" : "Keep an eye on it";
      head.appendChild(sev);
      head.appendChild(mk("strong", "wn-label", w.label || w.kind));
      head.appendChild(mk("span", "wn-where", whereText(w)));
      if (w.step) head.appendChild(mk("span", "wn-step", "Step " + w.step));
      var rel = relTime(w.since, o.now);
      if (rel) {
        var sn = mk("span", "wn-since muted small", "since " + rel);
        if (o.fmtFull) sn.title = "Since " + o.fmtFull(w.since);
        head.appendChild(sn);
      }
      li.appendChild(head);
      li.appendChild(mk("p", "wn-reason", w.reason || ""));
      if (w.todo) { var td = mk("p", "wn-todo"); td.appendChild(mk("span", "muted", "What to do: ")); td.appendChild(mk("span", null, w.todo)); li.appendChild(td); }
      var acts = mk("div", "wn-actions");
      (Array.isArray(w.links) ? w.links : []).forEach(function (l) {
        if (!l || (o.linkOk && o.linkOk(l, w) === false)) return;
        var b = mk("button", "linkish small wn-link", linkLabel(l) + (l.kind === "step" || l.kind === "brief" || l.kind === "usage" ? " ⤢" : ""));
        b.type = "button"; b.setAttribute("data-link", String(l.kind || ""));
        b.addEventListener("click", function () { if (o.onLink) o.onLink(l, w, b); });
        acts.appendChild(b);
      });
      var sb = mk("button", "small wn-seen-btn", x.seen ? "Unsee" : "Seen"); sb.type = "button";
      sb.id = pre + "-seen-" + String(w.id || "").replace(/[^A-Za-z0-9_-]/g, "_");
      sb.title = x.seen ? "Lists this warning again" : "Hides this warning in this browser until its reason changes";
      sb.addEventListener("click", function () { if (x.seen) { if (o.onUnsee) o.onUnsee(w.id); } else if (o.onSeen) o.onSeen(w); });
      acts.appendChild(sb);
      tip(acts, "Warning actions", "panel:warn-actions");
      li.appendChild(acts);
      ul.appendChild(li);
    });
    root.appendChild(ul);
    if (focusId) { var back = doc.getElementById(focusId); if (back && back.focus) back.focus(); }
    return v;
  }

  return { SEEN_KEY: SEEN_KEY, MACHINE: MACHINE, TIP: TIP, SEV_OPTIONS: SEV_OPTIONS, LINK_LABELS: LINK_LABELS,
    parseSeen: parseSeen, serializeSeen: serializeSeen, get: get, put: put, loadSeen: loadSeen, saveSeen: saveSeen, isSeen: isSeen, markSeen: markSeen, unsee: unsee,
    pruneSeen: pruneSeen, unseen: unseen, badge: badge, order: order, projKey: projKey, match: match, view: view,
    projOptions: projOptions, kindOptions: kindOptions, relTime: relTime, linkLabel: linkLabel, whereText: whereText,
    pageWarning: pageWarning, render: render };
});
