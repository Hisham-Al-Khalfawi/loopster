"use strict";
// Loopster web dashboard page (PLAN § 8). Read-only: the only setting is the display
// time zone, kept in localStorage. All text goes in through textContent; no inline code or style.
(function () {
  var LS_TZ = "loopster.tz", LS_PLATFORM = "loopster.platform";
  // Until /api/config answers: the browser's own offset (minutes east of UTC). The machine's LOOPSTER_TZ then
  // replaces it (GENERALIZE § 2.5); a zone saved in this browser always wins.
  var DEFAULT_TZ = -new Date().getTimezoneOffset();

  var S = {
    platforms: [], pid: null, snap: null, snapAt: 0, skew: 0,
    tree: null, treeEtag: null, treeFetching: false,
    es: null, esRetry: 0, esTimer: null, tz: DEFAULT_TZ,
  };

  // ---------- small helpers ----------
  // a catalogue help record (§ 6b: {what, when, effect, …}) or an older plain string, as one line
  function helpLine(h) { return !h ? "" : typeof h === "string" ? h : [h.what, h.effect].filter(Boolean).join(" "); }
  // ⓘ tips (OWNER-UX § 6b, 4.6 S002; tips.js): tipId(id) reads a page or action record when the popover opens
  var LTP = window.LoopTips || null;
  function tipId(id) { return function () { return LTP ? LTP.lookup(id) : null; }; }
  function tipAdd(target, label, rec, opts) { return LTP ? LTP.attach(target, label, rec, opts) : null; }
  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }
  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }
  function store(key, val) { try { localStorage.setItem(key, String(val)); } catch (e) { /* private mode */ } }
  function load(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }
  function now() { return Date.now() / 1000 + S.skew; } // server clock, seconds
  function num(v) { return typeof v === "number" && isFinite(v); }
  function pad(n) { return (n < 10 ? "0" : "") + n; }

  function clock(secs) { // h:mm:ss
    if (!num(secs)) return "–";
    var neg = secs < 0; secs = Math.abs(Math.round(secs));
    var h = Math.floor(secs / 3600), m = Math.floor(secs % 3600 / 60), s = secs % 60;
    return (neg ? "−" : "") + h + ":" + pad(m) + ":" + pad(s);
  }
  function mss(secs) { // m:ss, h:mm:ss from one hour
    if (!num(secs)) return "–";
    secs = Math.max(0, Math.round(secs));
    return secs >= 3600 ? clock(secs) : Math.floor(secs / 60) + ":" + pad(secs % 60);
  }
  function span(secs) { // 3d 4h, 2h 05m, 12m, 40s
    if (!num(secs)) return "–";
    var neg = secs < 0; secs = Math.abs(Math.round(secs));
    var d = Math.floor(secs / 86400), h = Math.floor(secs % 86400 / 3600), m = Math.floor(secs % 3600 / 60);
    var out = d ? d + "d " + h + "h" : h ? h + "h " + pad(m) + "m" : m ? m + "m" : secs + "s";
    return (neg ? "−" : "") + out;
  }
  function tok(n) {
    if (!num(n)) return "–";
    var a = Math.abs(n);
    if (a >= 1e9) return (n / 1e9).toFixed(2) + "B";
    if (a >= 1e6) return (n / 1e6).toFixed(1) + "M";
    if (a >= 1e3) return (n / 1e3).toFixed(0) + "k";
    return String(Math.round(n));
  }
  function pct(f, digits) { return num(f) ? (100 * f).toFixed(digits === undefined ? 1 : digits) + "%" : "–"; }
  function tzLabel(min) {
    var sign = min < 0 ? "−" : "+", a = Math.abs(min);
    return "GMT" + sign + Math.floor(a / 60) + (a % 60 ? ":" + pad(a % 60) : "");
  }
  function at(ts, withDate) { // epoch seconds → "Mon 30 Nov 14:05" in the chosen zone
    if (!num(ts)) return "–";
    var d = new Date((ts + S.tz * 60) * 1000);
    var hm = window.LoopView && window.LoopView.fmtHM ? window.LoopView.fmtHM(d.getUTCHours(), d.getUTCMinutes())
      : pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes()); // clock setting (View menu, OWNER-UX § 5)
    if (withDate === false) return hm;
    var days = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
    var months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    return days[d.getUTCDay()] + " " + d.getUTCDate() + " " + months[d.getUTCMonth()] + " " + hm;
  }
  function paceWord(ratio) { // ratio = expected / actual
    if (!num(ratio) || ratio <= 0) return "";
    var p = (ratio - 1) * 100;
    if (Math.abs(p) < 2) return "on expected pace";
    return p > 0 ? Math.round(p) + "% faster" : Math.round((1 / ratio - 1) * 100) + "% slower";
  }
  function rungText(r) { // an agent rung keeps its prefix (FEATURES § 6.7): charts.js rungName
    if (!r) return "–";
    var L = window.LoopCharts;
    return L && L.rungName ? L.rungName(r) : String(r).replace("-", " · ");
  }
  function tierRungText(tier, r) { // FEATURES § 21.6: "t4 · opus · medium" for a tier-tagged step (charts.js tierRungName)
    return /^t[1-6]$/.test(String(tier || "")) ? tier + " · " + rungText(r) : rungText(r);
  }

  // ---------- time zone ----------
  function initHubLink() { // FEATURES § 10.4: a hub server links its Hosts page (hub.js) from the left panel (Page group)
    api("/api/config").then(function (cfg) {
      var a = $("hub-link"); if (a && cfg && cfg.hub === true) a.hidden = false;
      if (cfg && cfg.hub === true) initMachines(); // 4.12 S010b: the Machine picker
      var v = $("brand-ver"); if (v && cfg && cfg.version) v.textContent = "v" + cfg.version; // next to the title
      S.cfgPlan = (cfg && cfg.plan) || null; // the logo's plan usage while no snapshot carries it
      setWarnPct(cfg && cfg.warn_usage_pct); // the machine's plan-usage warning level (4.5 S009t); repaints the logo
      if (LTP && cfg && (cfg.action_help || cfg.setting_help)) { // the drawer's ⓘ tips (§ 6b): actions, and the
        LTP.setActionHelp(cfg.action_help, cfg.setting_help); // settings of a platform whose kit predates its records
        renderControls();
      }
      S.cfgReadOnly = !!(cfg && cfg.read_only === true); renderMonitor(); // § 6c.2 D: read-only hides the switch
    }).catch(function () {});
  }
  function initTz() {
    var sel = $("tz"), extra = [-570, -210, 210, 270, 330, 345, 390, 525, 570, 630, 765, 825];
    var list = [];
    for (var h = -12; h <= 14; h++) list.push(h * 60);
    list = list.concat(extra).sort(function (a, b) { return a - b; });
    list.forEach(function (m) {
      var o = el("option", null, tzLabel(m)); o.value = String(m); sel.appendChild(o);
    });
    function savedTz() { var v = parseInt(load(LS_TZ), 10); return isFinite(v) && Math.abs(v) <= 14 * 60 ? v : null; }
    var saved = savedTz(), hasSaved = saved !== null;
    S.tz = hasSaved ? saved : DEFAULT_TZ;
    tzOption(S.tz);
    sel.value = String(S.tz);
    sel.addEventListener("change", function () {
      S.tz = parseInt(sel.value, 10) || 0; store(LS_TZ, S.tz); rerenderTz();
    });
    // Settings › Time › Reset this tab (4.5 S009v): forget the choice, back to the machine's display zone
    window.addEventListener("loopster:tzreset", function () {
      try { localStorage.removeItem(LS_TZ); } catch (e) { /* private mode */ }
      S.tz = DEFAULT_TZ; tzOption(S.tz); sel.value = String(S.tz); rerenderTz(); configTz();
    });
    if (hasSaved) return;
    configTz();
    function configTz() {
      api("/api/config").then(function (cfg) {
        var d = cfg && cfg.display_tz;
        if (!d || savedTz() !== null) return; // a choice made meanwhile wins
        var m = d.mode === "local" ? -new Date().getTimezoneOffset() : parseInt(d.offset_min, 10);
        if (!isFinite(m) || m === S.tz) return;
        S.tz = m; tzOption(m); sel.value = String(m); rerenderTz();
        sel.dispatchEvent(new Event("loopster:tzshown")); // the Settings dialog's "Now:" sample
      }).catch(function () {});
    }
  }
  // the configured or browser offset may be missing from the list (e.g. GMT+5:45 is there, GMT−2:30 is not)
  function tzOption(m) {
    var sel = $("tz");
    for (var i = 0; i < sel.options.length; i++) if (parseInt(sel.options[i].value, 10) === m) return;
    var o = el("option", null, tzLabel(m)); o.value = String(m);
    for (var j = 0; j < sel.options.length; j++) {
      if (parseInt(sel.options[j].value, 10) > m) { sel.insertBefore(o, sel.options[j]); return; }
    }
    sel.appendChild(o);
  }
  function rerenderTz() { renderCards(); renderTree(); renderFinished(); renderDetails(); renderCharts(); renderTimeline(); renderActivity(); renderLogList(); renderStep(); renderControls(); }

  // ---------- data ----------
  function api(path) {
    if (remoteH()) return remoteCall("GET", path).then(function (r) { // 4.12 S010c: another machine's project
      if (!r.ok) throw new Error((r.data && r.data.error) || path + ": HTTP " + r.status);
      return r.data;
    });
    var LM = window.LoopMonitor;
    // § 6c.2 D: the page sends no request naming an unmonitored project (the promise never settles: nothing to show)
    if (LM && LM.blocked(path, S.platforms)) return new Promise(function () {});
    return fetch(path, { headers: { "Accept": "application/json" } }).then(function (r) {
      if (r.status === 409 && LM) { // another viewer turned monitoring off: show the panel
        return r.json().catch(function () { return {}; }).then(function (d) {
          if (LM.offAnswer(409, d)) monitorGone(LM.pidOf(path));
          throw new Error(path + ": monitoring off");
        });
      }
      if (!r.ok) throw new Error(path + ": HTTP " + r.status);
      return r.json();
    });
  }
  function notice(text) {
    var n = $("notice");
    n.hidden = !text; n.textContent = text || "";
  }
  function setPlatforms(list) {
    S.platforms = Array.isArray(list) ? list : []; S.platformsSeen = true;
    if (remoteH()) { renderProjects(); renderLogo(); wnCheck(); renderRunnerDot(); return; } // another machine's are shown
    fillProjects(S.platforms);
    renderProjects(); renderLogo(); wnCheck();
    if (!S.platforms.length) { notice("No project with Loopster was found."); return; }
    var want = S.pid || queryPlatform() || load(LS_PLATFORM);
    var ids = S.platforms.map(function (p) { return p.id; });
    var pid = ids.indexOf(want) >= 0 ? want : ids[0];
    $("platform").value = pid;
    renderRunnerDot();
    // a switch here or in another viewer turned the selected project off (panel) or on again (load it fresh)
    if (pid !== S.pid || monOff(pid) !== !!S.monOff) selectPlatform(pid);
    else renderMonitor();
  }
  function fillProjects(rows) { // the hidden native #platform select the picker drives
    var sel = $("platform"); clear(sel);
    rows.forEach(function (p) {
      var LM = window.LoopMonitor, off = p.monitored === false;
      var o = el("option", off ? "mon-off-opt" : null, LM ? LM.label(p) : (p.runner_active ? "● " : "○ ") + p.name + (p.program ? " — " + p.program : ""));
      o.value = p.id; sel.appendChild(o);
    });
  }
  // ---------- Machine picker (4.12 S010b, HUB-REMOTE.md § 5.1; remote.js machineRows, projectRows, parseAddress) ----------
  // Only a hub shows it: "This machine", then each machine the hub reads. The Project picker then lists that machine's
  // projects; a remote project's address is /#h=<machine>&p=<id>. Without a hub nothing here runs.
  var MC = { on: false, hosts: null, addr: null };
  function remoteH() { return !!(S.h && window.LoopRemote && window.LoopRemote.isRemote({ h: S.h })); }
  // a read the page fetches itself (series, undo dry run): through /api/hub/get for a remote project, else as it is
  function remoteUrl(path) { return remoteH() ? (window.LoopRemote.read(path, { h: S.h, p: S.pid }).url || path) : path; }
  function remoteHeaders(headers) { return remoteH() ? window.LoopRemote.readHeaders(headers, tokenGet(), { h: S.h, p: S.pid }) : headers; }
  function machineProjects() { return window.LoopRemote.projectRows(S.h, S.platforms || [], MC.hosts); }
  function initMachines() {
    var LR = window.LoopRemote, field = $("machine-field");
    if (MC.on || !LR || !field) return;
    MC.on = true; field.hidden = false;
    MC.addr = window.LoopRemote.parseAddress(location.hash); // /#h=<machine>&p=<id>: opened once the machine list is in
    $("machine").addEventListener("change", function () { chooseMachine($("machine").value, null); });
    window.addEventListener("hashchange", function () {
      var a = LR.parseAddress(location.hash);
      if (a && (a.h !== S.h || a.p !== S.pid)) { MC.addr = a; if (MC.hosts) chooseMachine(a.h, a.p); }
    });
    loadMachines();
    setInterval(loadMachines, 20000);
    setInterval(renderWhere, 5000); // the "updated <n> s ago" of the line under the header
  }
  function hubHosts() { // this hub's own machine list, with the token (a token with hub.machines adds `found`)
    var t = tokenGet(), hd = { "Accept": "application/json" };
    if (t) hd["X-Loop-Token"] = t;
    return fetch("/api/hub/hosts", { headers: hd, credentials: "same-origin" }).then(function (r) {
      if (!r.ok) throw new Error("/api/hub/hosts: HTTP " + r.status);
      return r.json();
    });
  }
  function loadMachines() {
    if (document.visibilityState === "hidden" && MC.hosts) return;
    hubHosts().then(function (body) {
      var first = !MC.hosts;
      MC.hosts = body && typeof body === "object" ? body : {};
      renderMachines(); renderFoundBadge();
      if (first && MC.addr) { var a = MC.addr; MC.addr = null; chooseMachine(a.h, a.p); return; }
      if (remoteH()) { // that machine's projects may have changed: keep the choice when it is still there
        var rows = machineProjects(), ids = rows.map(function (p) { return p.id; });
        var have = Array.prototype.map.call($("platform").options, function (o) { return o.value; });
        if (ids.join(",") !== have.join(",")) { fillProjects(rows); if (ids.indexOf(S.pid) >= 0) $("platform").value = S.pid; }
        renderRunnerDot();
      }
    }).catch(function () { /* the picker keeps the last list */ });
  }
  function renderMachines() {
    var sel = $("machine"), rows = window.LoopRemote.machineRows(MC.hosts), h = S.h || "local";
    if (!rows.some(function (r) { return r.h === h; })) rows.push({ h: h, name: h, state: "wait", level: "off",
      levelWords: window.LoopRemote.LEVEL_WORDS.off, title: h + ": not in this hub's list" });
    clear(sel);
    rows.forEach(function (r) {
      var mark = r.state === "ok" ? "● " : r.state === "error" ? "✕ " : "○ ";
      var o = el("option", null, mark + r.name + (r.levelWords ? " · " + r.levelWords : ""));
      o.value = r.h; o.title = r.title; sel.appendChild(o);
    });
    sel.value = h; renderWhere();
    var cur = rows.filter(function (r) { return r.h === h; })[0], dot = $("machine-dot"), lv = $("machine-level");
    dot.setAttribute("data-state", cur.state); dot.title = cur.title;
    sel.title = cur.title + " — choose another machine";
    lv.hidden = !cur.levelWords; lv.textContent = cur.levelWords || "";
    lv.setAttribute("data-level", cur.level || ""); lv.title = cur.levelWords ? "What this hub may do on " + cur.name : "";
  }
  // HUB-REMOTE § 5.5: "2 new machines found" beside the Machine picker; it opens the Overview's found-machine cards
  function renderFoundBadge() {
    var F = MC.hosts && MC.hosts.found, n = F && Array.isArray(F.found) ? F.found.length : 0;
    var text = n ? n + (n === 1 ? " new machine found" : " new machines found") : "", b = $("hub-found-badge");
    if (!b && text) {
      var lv = $("machine-level"); if (!lv || !lv.parentNode) return;
      b = el("a", "lp-badge hub-found-badge"); b.id = "hub-found-badge"; b.href = "/overview#hub-found";
      b.title = "Shows the new machines this hub found from your SSH sessions, on the Overview page";
      lv.parentNode.insertBefore(b, lv.nextSibling);
    }
    if (b) { b.hidden = !text; b.textContent = text; }
  }
  // ---------- where a remote project runs and what may be done there (4.12 S010d, HUB-REMOTE.md § 5.3, § 5.6) ----------
  function curMachine() { // the chosen machine's picker row, or null for this machine
    if (!remoteH()) return null;
    return window.LoopRemote.machineRows(MC.hosts).filter(function (r) { return r.h === S.h; })[0] ||
      { h: S.h, name: S.h, level: "off", levelWords: window.LoopRemote.LEVEL_WORDS.off, remoteApi: 1, updated: null };
  }
  function renderWhere() { // the line under the header: "<project> on <machine> · <level> · updated <n> s ago"
    var m = curMachine(), n = $("remote-where");
    if (!n) {
      if (!m) return;
      var top = document.querySelector("header.top"); if (!top || !top.parentNode) return;
      n = el("p", "remote-where"); n.id = "remote-where"; n.setAttribute("aria-live", "off");
      top.parentNode.insertBefore(n, top.nextSibling);
    }
    var row = m && machineProjects().filter(function (p) { return p.id === S.pid; })[0];
    var text = m && S.pid ? window.LoopRemote.whereLine((row && row.name) || S.pid, m, Date.now() / 1000) : "";
    n.hidden = !text; n.textContent = text;
  }
  // the parts of the drawer the level (or the machine's Loopster) does not allow: one lock line each
  var REMOTE_PARTS = [["runner", "Runner buttons"], ["schedule", "Schedule"], ["requests", "Requests and tasks"],
    ["problems", "Problem fixes"], ["settings", "Settings"], ["policy", "Machine policy"]];
  function remoteLocks(root) {
    var m = curMachine(); if (!m) return;
    REMOTE_PARTS.forEach(function (pt) {
      var t = window.LoopRemote.lockText(pt[0], m.level, m.remoteApi, m.name);
      if (t) root.appendChild(el("p", "card-sub remote-lock", "🔒 " + pt[1] + ": " + t));
    });
  }
  // show machine h's projects and open project want (or the first one)
  function chooseMachine(h, want) {
    var LR = window.LoopRemote;
    h = LR.isRemote({ h: h }) ? h : "local";
    var was = S.h || "local";
    S.h = h; renderMachines();
    if (h === "local") {
      if (was !== "local") { S.pid = null; setPlatforms(S.platforms || []); }
      return;
    }
    var rows = machineProjects(), ids = rows.map(function (p) { return p.id; });
    fillProjects(rows);
    if (!ids.length) {
      S.pid = null; renderRunnerDot(); writeAddress();
      notice("No project with Loopster was found on " + h + " yet.");
      return;
    }
    notice("");
    var pid = ids.indexOf(want) >= 0 ? want : ids[0];
    $("platform").value = pid;
    if (pid !== S.pid || was !== h) selectPlatform(pid); else writeAddress();
  }
  function writeAddress() { // a hub keeps the chosen machine and project in the address
    if (!MC.on) return;
    var hh = window.LoopRemote.addressHash(location.hash, S.h || "local", S.pid || "");
    if (hh === (location.hash || "")) return;
    try { history.replaceState(null, "", location.pathname + location.search + hh); } catch (e) { /* not kept */ }
  }
  function queryPlatform() { // "/?p=<id>" (the accounts and sessions page links a project this way), read once
    // 4.8 S013: the § 19.3 filters (range, from, to, provider) stay in the query; everything else is dropped
    var LF = window.LoopFilters, keep = LF && LF.pgKeep ? LF.pgKeep(location.search) : [];
    var m = /^\?(?:.*&)?p=([A-Za-z0-9._-]{1,200})(?:&|$)/.exec(location.search || "");
    var q = keep.length ? "?" + keep.join("&") : "";
    if (location.search !== q) { try { history.replaceState(null, "", location.pathname + q + location.hash); } catch (e) { /* keep it */ } }
    return m ? m[1] : null;
  }
  function renderRunnerDot() { renderPicker(remoteH() ? machineProjects() : logoView().platforms); }
  // ---------- project picker (OWNER-UX § 6k.3 5, 4.5 S009r; brand.js projectDot, pickerKey, typeAhead) ----------
  // A listbox picker over the hidden native #platform select: the button shows the selected project's dot (#runner-dot),
  // name and state words; the list every project with its dot, name, program and state words. Choosing sets
  // #platform's value and fires its change event, so the rest of this file keeps using #platform. rows: the
  // /api/platforms rows with the selected loop's live snapshot over its row (logoView), so the dots follow every
  // platforms refresh and the selected one every snapshot.
  var PK = { open: false, active: -1, buf: "", bufAt: 0, rows: [], bound: false };
  function pickPhrase(words) { var i = words.indexOf(" — "); return i >= 0 ? words.slice(i + 3) : words; }
  function pickDot(d) {
    var dot = el("span", "dot pdot"); dot.setAttribute("data-state", d.state); dot.setAttribute("aria-hidden", "true");
    return dot;
  }
  function renderPicker(rows) {
    var B = window.LoopBrand, btn = $("platform-btn");
    if (!B || !B.projectDot || !btn) return;
    initPicker();
    PK.rows = Array.isArray(rows) ? rows : [];
    var pid = S.pid || $("platform").value || "";
    var row = PK.rows.filter(function (p) { return p.id === pid; })[0];
    var d = row ? B.projectDot(row) : B.projectDot(null, pid || null);
    if (!row && !pid) d.words = S.platformsSeen ? "no project" : "loading projects…";
    var dot = $("runner-dot");
    dot.setAttribute("data-state", d.state); dot.title = d.words;
    $("platform-name").textContent = d.words;
    btn.title = d.words + (row && row.program ? " (program " + row.program + ")" : "") + " — choose another project";
    btn.setAttribute("aria-label", "Project: " + d.words);
    if (PK.open) buildPickList();
  }
  function buildPickList() {
    var B = window.LoopBrand, list = $("platform-list"), pid = S.pid || $("platform").value;
    clear(list);
    PK.rows.forEach(function (p, i) {
      var d = B.projectDot(p), o = el("span", "pf-opt" + (p.monitored === false ? " pf-off" : "") + (i === PK.active ? " pf-active" : ""));
      o.id = "pf-opt-" + i; o.setAttribute("role", "option"); o.setAttribute("aria-selected", p.id === pid ? "true" : "false");
      o.setAttribute("aria-label", d.words + (p.program ? ", program " + p.program : ""));
      o.title = d.words + (p.program ? " (program " + p.program + ")" : "");
      o.appendChild(pickDot(d));
      o.appendChild(el("span", "pf-opt-name", p.name || p.id));
      o.appendChild(el("span", "pf-opt-meta", (p.program ? p.program + " · " : "") + pickPhrase(d.words)));
      o.addEventListener("mousedown", function (ev) { ev.preventDefault(); }); // keep the focus on the list
      o.addEventListener("click", function () { pickChoose(i); });
      list.appendChild(o);
    });
    if (PK.active >= 0 && PK.active < PK.rows.length) list.setAttribute("aria-activedescendant", "pf-opt-" + PK.active);
    else list.removeAttribute("aria-activedescendant");
  }
  function pickActive(i) {
    PK.active = i;
    var list = $("platform-list");
    Array.prototype.forEach.call(list.children, function (o, j) { o.classList.toggle("pf-active", j === i); });
    var o = $("pf-opt-" + i);
    if (o) { list.setAttribute("aria-activedescendant", o.id); if (o.scrollIntoView) o.scrollIntoView({ block: "nearest" }); }
  }
  function pickOpen() {
    if (!PK.rows.length) return;
    var pid = S.pid || $("platform").value;
    PK.open = true; PK.buf = "";
    PK.active = Math.max(0, PK.rows.map(function (p) { return p.id; }).indexOf(pid));
    var list = $("platform-list");
    buildPickList(); list.hidden = false; $("platform-btn").setAttribute("aria-expanded", "true");
    list.focus(); pickActive(PK.active);
  }
  function pickClose(refocus) {
    if (!PK.open) return;
    PK.open = false; $("platform-list").hidden = true; $("platform-btn").setAttribute("aria-expanded", "false");
    if (refocus) $("platform-btn").focus();
  }
  function pickChoose(i) {
    var p = PK.rows[i], sel = $("platform");
    pickClose(true);
    if (!p || p.id === sel.value) return;
    sel.value = p.id;
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  }
  function initPicker() {
    if (PK.bound) return;
    PK.bound = true;
    var btn = $("platform-btn"), list = $("platform-list");
    btn.addEventListener("click", function () { if (PK.open) pickClose(true); else pickOpen(); });
    btn.addEventListener("keydown", function (ev) {
      if (ev.key === "ArrowDown" || ev.key === "ArrowUp") { ev.preventDefault(); pickOpen(); }
    });
    list.addEventListener("keydown", function (ev) {
      var B = window.LoopBrand, n = PK.rows.length;
      if (ev.altKey || ev.ctrlKey || ev.metaKey) return;
      var typing = ev.key.length === 1 && (ev.key !== " " || (PK.buf && Date.now() - PK.bufAt < 600));
      if (typing) {
        PK.buf = (Date.now() - PK.bufAt < 600 ? PK.buf : "") + ev.key; PK.bufAt = Date.now();
        var j = B.typeAhead(PK.buf, PK.rows.map(function (p) { return p.name || p.id; }), PK.active);
        if (j >= 0) pickActive(j);
        ev.preventDefault(); return;
      }
      var r = B.pickerKey(ev.key, PK.active, n);
      if (r.action === "none") return;
      if (r.action !== "close" || ev.key !== "Tab") ev.preventDefault();
      if (r.action === "move") pickActive(r.index);
      else if (r.action === "choose") pickChoose(r.index);
      else if (r.action === "close") pickClose(ev.key === "Escape");
    });
    document.addEventListener("mousedown", function (ev) {
      if (PK.open && !list.contains(ev.target) && !btn.contains(ev.target)) pickClose(false);
    });
    list.addEventListener("focusout", function (ev) {
      if (PK.open && ev.relatedTarget && !list.contains(ev.relatedTarget) && ev.relatedTarget !== btn) pickClose(false);
    });
  }
  function selectPlatform(pid) {
    S.pid = pid; if (!remoteH()) store(LS_PLATFORM, pid);
    writeAddress(); renderWhere();
    S.snap = null; S.tree = null; S.treeEtag = null;
    S.monOff = monOff(pid); S.monMsg = null;
    pbReset();
    T.open = {}; T.opened = false; T.sel = null; T.limit = 400; FIN.limit = 200;
    if (S.monOff) { // § 6c.2 D: no snapshot, tree, log, controls or stream for it; the panel instead of the view
      closeStream(); resetControlsView(); C.data = null; C.error = "monitoring is off for this project";
      if (window.LoopChat) window.LoopChat.project(null);
      renderRunnerDot(); renderProjects(); renderMonitor(); renderLogo(); renderControls();
      dlgFromHash(); // a #dlg=warnings link still opens (4.5 S009n)
      return;
    }
    renderRunnerDot(); renderCards(); renderProjects(); renderTree(); renderMonitor();
    resetLogs(); loadLog();
    resetControlsView();
    C.data = null; C.error = null; R.msg = null; renderControls(); fetchControls();
    if (window.LoopChat) window.LoopChat.project(pid); // another machine's chat goes through the hub (4.12 S010f)
    api("/api/snapshot?p=" + encodeURIComponent(pid)).then(function (d) { if (pid === S.pid) onSnapshot(d); })
      .catch(function (e) { notice(e.message); });
    fetchTree();
    connect();
  }
  // Platform switch (DRAWER § 2.10): no value, message, form edit or open dialog of the old platform survives.
  // The drawer keeps its open state and width (per viewer, not per platform).
  function resetControlsView() {
    var dl = $("ctl-dialog"); if (dl && dl.open) { try { dl.close(); } catch (e) { dl.removeAttribute("open"); } }
    if (window.LoopDepMap && window.LoopDepMap.isOpen()) window.LoopDepMap.close();
    DM.back = null;
    Q.msg = {}; Q.busy = false; Object.keys(Q.v).forEach(function (k) { Q.v[k] = ""; });
    H.msg = null; H.busy = false;
    F.pid = null; formState();
    R.busy = false; R.wait = null;
    DW.openAfterUnlock = false;
  }
  // ---------- project monitoring (OWNER-UX § 6c.2 D; monitor.js) ----------
  function monOff(pid) { var LM = window.LoopMonitor; return !!(LM && pid && LM.isOff(S.platforms, pid)); }
  function closeStream() { // an unmonitored project has no stream; the watchdog must not call it lost
    if (S.es) { S.es.close(); S.es = null; }
    if (S.esTimer) { clearTimeout(S.esTimer); S.esTimer = null; }
    if (SW) SW.snapshot();
    setConn("off");
  }
  // A remote project's page is read again every 15 s while it stays selected (the hub caches the machine's answers).
  function remoteRefresh() {
    var pid = S.pid, h = S.h;
    S.esTimer = setTimeout(function () {
      S.esTimer = null;
      if (!remoteH() || pid !== S.pid || h !== S.h) return;
      api("/api/snapshot?p=" + encodeURIComponent(pid)).then(function (d) { if (pid === S.pid && h === S.h) onSnapshot(d); })
        .catch(function (e) { if (pid === S.pid) notice(e.message); });
      fetchTree();
      remoteRefresh();
    }, 15000);
  }
  function monitorGone(pid) { // a 409 or the stream's `monitor` event: another viewer turned monitoring off
    if (!pid || monOff(pid) || !(S.platforms || []).some(function (p) { return p.id === pid; })) return;
    setPlatforms(S.platforms.map(function (p) { return p.id === pid ? { id: p.id, name: p.name, monitored: false } : p; }));
  }
  function monState(pid) {
    var LM = window.LoopMonitor, why = null;
    if (LT && scoped()) why = LT.reason(TK.me, LM.PERM, pid, TK.pm && TK.pm.catalogue);
    return LM.switchState({ readOnly: readOnly() || S.cfgReadOnly === true, token: unlocked(), why: why });
  }
  function monSwitch(p) {
    var LM = window.LoopMonitor, on = p.monitored !== false;
    return LM.makeSwitch(document, { on: on, name: p.name || p.id, state: monState(p.id),
      onToggle: function (want) { monToggle(p.id, want); } });
  }
  function monToggle(pid, on) {
    var LM = window.LoopMonitor;
    if (!LM || S.monBusy) return;
    S.monBusy = true; S.monMsg = null;
    var h = remoteH() ? S.h : null; // 4.12 S010j: another machine's project — the hub keeps the switch, nothing goes there
    LM.request(h ? withMachine(fetch.bind(window), h) : fetch.bind(window), tokenGet(), pid, on).then(function (res) {
      S.monBusy = false;
      if (res.status === 401 && tokenGet()) { tokenSet(""); renderLock(); renderControls(); }
      if (!res.ok) { S.monMsg = LM.errorText(res); if (!S.monOff) notice(S.monMsg); renderMonitor(); return; }
      if (h) { hubHosts().then(function (b) { MC.hosts = b; renderMachines(); renderRunnerDot(); renderMonitor(); }); return; }
      if (!on) monitorGone(pid); // at once; the fresh list follows
      api("/api/platforms").then(setPlatforms).catch(function (e) { notice(e.message); });
    });
  }
  // a fetch that adds the machine `h` to a JSON body (POST /api/monitor of another machine's project)
  function withMachine(fetchFn, h) {
    return function (url, o) {
      var b = JSON.parse(o.body); b.h = h;
      var c = {}; Object.keys(o).forEach(function (k) { c[k] = o[k]; }); c.body = JSON.stringify(b);
      return fetchFn(url, c);
    };
  }
  // The picker's switch (the selected project) and, when the selected project is not monitored, the panel in
  // place of the project view: body.mon-off hides everything else in <main> (app.css).
  function renderMonitor() {
    var LM = window.LoopMonitor; if (!LM) return;
    var slot = $("mon-slot");
    if (!slot) {
      var dot = $("runner-dot"); if (!dot) return;
      slot = el("span", "mon-slot"); slot.id = "mon-slot"; dot.parentNode.insertBefore(slot, dot.nextSibling);
    }
    clear(slot);
    var row = LM.rowOf(remoteH() ? machineProjects() : S.platforms, S.pid);
    if (row) slot.appendChild(monSwitch(row));
    var off = !!(row && row.monitored === false);
    document.body.classList.toggle("mon-off", off);
    var box = $("mon-off");
    if (!off) { if (box) box.hidden = true; return; }
    if (!box) {
      box = el("section", "panel mon-off-panel"); box.id = "mon-off"; box.setAttribute("aria-live", "polite");
      var main = document.querySelector("main"); main.insertBefore(box, main.firstChild);
    }
    box.hidden = false; clear(box);
    var t = LM.offPanel(row.name || row.id), st = monState(row.id);
    box.appendChild(el("h2", "panel-title", t.title));
    box.appendChild(el("p", null, t.text));
    var b = el("button", "chip mon-on", t.button); b.type = "button";
    b.disabled = st.disabled || !!S.monBusy; b.hidden = st.hidden;
    b.title = st.disabled ? "Disabled: " + st.why : LM.TIP.lines.join(" ");
    b.addEventListener("click", function () { monToggle(row.id, true); });
    box.appendChild(b);
    if (S.monMsg) box.appendChild(el("p", "st-warn", S.monMsg));
  }
  function onSnapshot(snap) {
    if (!snap || typeof snap !== "object") return;
    S.snap = snap; S.snapAt = Date.now() / 1000;
    if (SW) SW.snapshot(); // fresh data: clears the stale-page banner
    if (num(snap.generated)) S.skew = snap.generated - Date.now() / 1000;
    // The controls panel shows runner state too; no `controls` event fires when the runner
    // starts, stops or moves to another step, so refetch on those snapshot changes.
    var rk = [S.pid, !!snap.runner_active, snapRunning().map(function (c) { return c.id; }).join(",") || "", !!snap.stop_flag].join("|");
    if (S.runKey !== undefined && rk !== S.runKey) scheduleControls();
    S.runKey = rk;
    notice("");
    if (snap.tree_version && snap.tree_version !== S.treeEtag) fetchTree();
    var pvk = S.pid + "|" + provOn(); // § 23.1: badges appear or go (first snapshot, the setting changed): redraw the step lists
    if (pvk !== S.provKey && S.tree) { renderTree(); renderFinished(); renderTimeline(); }
    S.provKey = pvk;
    alertsFromSnap(S.pid, snap);
    pbOnSnapshot(); wnCheck();
    renderCards(); tickUpdated(); renderDetails(); renderLogo();
  }
  function fetchTree() { // one fetch per platform at a time; a request during it fetches again afterwards
    if (!S.pid || monOff(S.pid)) return;
    if (S.treeFetching === S.pid) { S.treeAgain = true; return; }
    var pid = S.pid, headers = { "Accept": "application/json" };
    if (S.treeEtag) headers["If-None-Match"] = '"' + S.treeEtag + '"';
    S.treeFetching = pid; S.treeAgain = false;
    function done() {
      if (S.treeFetching !== pid) return; // a newer platform's fetch owns the flag
      S.treeFetching = null;
      if (S.treeAgain && pid === S.pid) { S.treeAgain = false; fetchTree(); }
    }
    (remoteH() ? api("/api/tree?p=" + encodeURIComponent(pid)).then(function (t) { return { t: t, etag: null }; }) :
    fetch("/api/tree?p=" + encodeURIComponent(pid), { headers: headers }).then(function (r) {
      if (r.status === 304) return null;
      if (!r.ok) throw new Error("tree: HTTP " + r.status);
      var etag = (r.headers.get("ETag") || "").replace(/^W\//, "").replace(/"/g, "");
      return r.json().then(function (t) { return { t: t, etag: etag }; });
    })).then(function (res) {
      if (res && pid === S.pid) {
        S.tree = res.t; S.treeEtag = res.etag || res.t.version || null;
        renderCards();
        document.dispatchEvent(new CustomEvent("loopster:tree", { detail: S.tree }));
      }
      done();
    }).catch(function (e) { if (pid === S.pid) notice(e.message); done(); });
  }

  // ---------- live connection (SSE, auto-reconnect) ----------
  // Stale-page watchdog (4.1 S058, stale.js): a half-open stream never errors, so the page counts the time since
  // the last event (the server pings every 15 s): 40 s of silence → "connection lost", a banner with the age of
  // the data and a reconnect; pings that report an old server-side check → amber "status not updating".
  var SW = window.LoopStale ? window.LoopStale.create({
    fmtTime: function (t) { return at(t) + " " + tzLabel(S.tz); }, onLost: function () { lostReconnect(); } }) : null;
  function setConn(state) { S.conn = state; renderConn(); }
  function renderConn() {
    var dot = $("conn-dot"), txt = $("conn-text"), v = SW ? SW.view() : { state: "live", banner: null };
    var map = { live: ["dot-green", "live"], reconnecting: ["dot-amber", "reconnecting"], lost: ["dot-red", "connection lost"],
      off: ["dot-grey", "monitoring off"], remote: ["dot-green", "read every 15 s"] }; // remote: no stream (S014)
    var m = map[S.conn] || map.reconnecting;
    if (v.state === "lost" && S.conn !== "off" && S.conn !== "remote") m = map.lost;
    else if (S.conn === "live" && v.state === "stale") m = ["dot-amber", "status not updating"];
    dot.className = "dot " + m[0]; txt.textContent = m[1];
    var b = $("stale-banner");
    if (b) { b.hidden = !v.banner; $("stale-text").textContent = v.banner || ""; }
    renderLogo();
  }
  // ---------- header logo state (OWNER-UX § 6c, § 6c.2; brand.js logoState) ----------
  // The upper claw shows the selected project, the lower claw the other monitored projects, the body health: the
  // /api/platforms rows (brand.js logoRows), with the selected loop's live snapshot (runner, stop flag, hold, stop after program, wait kind) over its row; plan usage
  // from the snapshot, else /api/config; "lost" when the stream or the watchdog says so; the View menu's switches.
  function logoView() {
    var snap = S.snap, B = window.LoopBrand;
    // the rows keep the Warnings worker's health facts (runner_stopped, machine_health) for the body (LOGO-HEALTH.md § 2)
    var plats = B && B.logoRows ? B.logoRows(S.platforms, S.pid, snap) : (S.platforms || []);
    var lost = S.conn === "lost" || (S.conn !== "off" && S.conn !== "remote" && SW && SW.view().state === "lost");
    var LV = window.LoopView, vw = LV && LV.get ? LV.get() : null;
    return { platforms: plats, plan: snap && snap.plan ? snap.plan : (S.cfgPlan || null), conn: lost ? "lost" : (S.conn && S.conn !== "off" ? S.conn : "live"),
      now: now(), selected: S.pid || null, toggles: vw && vw.logo ? vw.logo.watch : null, warnPct: S.warnPct };
  }
  // 4.5 S009t: the plan-usage warning level, one machine value (policy warn_usage_pct, /api/config, default 90):
  // the logo's amber, the View menu's Logo row label and the Usage rows' marks follow it.
  function setWarnPct(v) {
    var B = window.LoopBrand, LV = window.LoopView;
    S.warnPct = B && B.warnPct ? B.warnPct(v) : v;
    if (LV && LV.setWarnPct) LV.setWarnPct(S.warnPct);
    renderLogo();
  }
  function renderLogo() {
    var B = window.LoopBrand;
    var v = logoView();
    if (B && B.paintLogo) B.paintLogo(B.logoState(v));
    renderPicker(remoteH() ? machineProjects() : v.platforms); // the selector's dots follow the same rows (§ 6k.3 5)
  }
  function refreshPlatformsQuiet() { // other loops change without an event: re-read the cheap list now and then
    if (document.visibilityState === "hidden") return;
    api("/api/platforms").then(function (list) {
      if (!Array.isArray(list)) return;
      var ids = function (l) { return l.map(function (p) { return p.id + (p.monitored === false ? "-" : ""); }).join(","); };
      if (ids(list) !== ids(S.platforms || [])) return setPlatforms(list);
      S.platforms = list; renderRunnerDot(); renderLogo(); wnCheck();
    }).catch(function () {});
  }
  function lostReconnect() { // the watchdog heard nothing for 40 s: drop the (maybe half-open) stream, retry with back-off
    if (monOff(S.pid)) { closeStream(); return; } // an unmonitored project has no stream to lose
    if (S.es) { S.es.close(); S.es = null; }
    setConn("lost");
    if (S.esTimer) return; // a retry is already waiting
    var wait = Math.min(30000, 2000 * Math.pow(2, S.esRetry++));
    S.esTimer = setTimeout(function () {
      S.esTimer = null;
      api("/api/platforms").then(setPlatforms).catch(function () {});
      connect();
    }, wait);
  }
  function reconnectNow() { // tab visible again or network back: do not wait for the watchdog
    if (!S.pid) return;
    S.esRetry = 0;
    connect();
  }
  function connect() {
    if (S.es) { S.es.close(); S.es = null; }
    if (S.esTimer) { clearTimeout(S.esTimer); S.esTimer = null; }
    if (remoteH()) { closeStream(); setConn("remote"); remoteRefresh(); return; } // 4.12 S010c: no stream from another machine here
    if (monOff(S.pid)) { closeStream(); return; } // § 6c.2 D: no event stream for an unmonitored project
    if (!S.pid || typeof EventSource === "undefined") { setConn("lost"); return; }
    setConn("reconnecting");
    var es = new EventSource("/events?p=" + encodeURIComponent(S.pid));
    S.es = es;
    if (SW) SW.arm();
    es.onopen = function () { S.esRetry = 0; setConn("live"); loadLog(); }; // refetch: fills a reconnect gap
    es.onerror = function () {
      if (es !== S.es) return;
      if (es.readyState === EventSource.CLOSED) { // the browser gave up: retry ourselves with back-off
        if (SW) SW.lose();
        setConn("lost");
        var wait = Math.min(30000, 2000 * Math.pow(2, S.esRetry++));
        S.esTimer = setTimeout(function () {
          S.esTimer = null;
          api("/api/platforms").then(setPlatforms).catch(function () {}).then(connect);
        }, wait);
      } else {
        setConn("reconnecting");
      }
    };
    function parse(ev) { try { return JSON.parse(ev.data); } catch (e) { return null; } }
    function seen() { if (SW && es === S.es) SW.event(); } // any event: the stream is alive
    es.addEventListener("ping", function (ev) { if (SW && es === S.es) { SW.ping(parse(ev)); renderConn(); } });
    es.addEventListener("snapshot", function (ev) { var d = parse(ev); if (d) { setConn("live"); onSnapshot(d); } });
    es.addEventListener("tree", function (ev) {
      seen(); var d = parse(ev); if (d && d.version !== S.treeEtag) fetchTree();
    });
    es.addEventListener("monitor", function (ev) { // turned off by another viewer: the server closes the stream
      var d = parse(ev); if (d && d.monitored === false && es === S.es) { es.close(); S.es = null; monitorGone(S.pid); }
    });
    es.addEventListener("platforms", function (ev) { seen(); var d = parse(ev); if (d) { setPlatforms(d); schedulePolicy(); } });
    es.addEventListener("controls", function (ev) {
      seen(); var d = parse(ev); if (d) {
        scheduleControls();
        if (Array.isArray(d.changed) && d.changed.indexOf("policy") >= 0) schedulePolicy();
        document.dispatchEvent(new CustomEvent("loopster:controls", { detail: d })); }
    });
    es.addEventListener("chat", function () { seen(); document.dispatchEvent(new CustomEvent("loopster:chat")); }); // no text: chat.js reads /api/chat
    es.addEventListener("log", function (ev) {
      seen(); var d = parse(ev); if (d) document.dispatchEvent(new CustomEvent("loopster:log", { detail: d }));
    });
  }

  // ---------- live cards ----------
  function card(title, key) {
    var c = el("div", "card"); c.appendChild(el("h2", "card-title", title));
    if (key) cdlCard(c, key, title);
    return c;
  }
  function line(parent, cls, text) { var e = el("div", cls, text); parent.appendChild(e); return e; }
  function bar(parent, frac, cls) {
    var b = el("div", "bar"), f = el("span", "bar-fill" + (cls ? " " + cls : ""));
    f.style.width = Math.max(0, Math.min(1, num(frac) ? frac : 0)) * 100 + "%"; // CSSOM, allowed by CSP
    b.setAttribute("role", "img");
    b.setAttribute("aria-label", pct(frac));
    b.appendChild(f); parent.appendChild(b); return b;
  }
  var live = {}; // nodes ticked every second
  var TK = { trees: [], det: null, bul: null }; // the same, for the tree and details (re-registered on their re-render)

  function runningProgram() {
    var t = S.tree, snap = S.snap;
    if (!t || !Array.isArray(t.programs) || !snap) return null;
    return t.programs.filter(function (p) { return p.state === "active"; })[0] ||
      t.programs.filter(function (p) { return p.slug === snap.program; }).pop() || null;
  }
  function programClock(prog) { // first step start and working seconds, from the tree's step rows
    var f = (S.tree && S.tree.step_fields) || [];
    var iS = f.indexOf("secs"), iE = f.indexOf("ended"), start = null, work = 0;
    (prog.phases || []).forEach(function (ph) {
      (ph.steps || []).forEach(function (r) {
        var secs = r[iS], ended = r[iE];
        if (num(secs)) work += secs;
        if (num(ended) && num(secs) && (start === null || ended - secs < start)) start = ended - secs;
      });
    });
    return { start: start, work: work };
  }

  function renderCards() {
    var root = $("cards"), fk = cdlFocusKey(root); clear(root); live = {};
    var s = S.snap;
    if (!s) { var w0 = el("div", "card"); line(w0, "card-sub", S.pid ? "Loading…" : "Choose a project."); root.appendChild(w0); return; }
    var cur = s.current || null, b = s.build || {};

    // Runner state, stop flag, waits, deferred, interrupted.
    var c = card("Runner", "runner");
    var waiting = s.waiting_until && s.waiting_until > now();
    var stateTxt = s.runner_active ? (waiting ? "◐ waiting" : cur ? "● running" : "● between steps") : "○ stopped";
    line(c, "card-value " + (s.runner_active ? (waiting ? "st-warn" : "st-ok") : "st-muted"), stateTxt);
    (Array.isArray(s.capacity_lines) ? s.capacity_lines : []).forEach(function (text) { // 4.13: how many steps fit now, and why
      var heavy = /^Heavy jobs/.test(text), id = heavy ? "cap:heavy" : "cap:steps";
      tipAdd(null, heavy ? "Heavy jobs" : "Steps at once", tipId(id), { into: line(c, "card-line card-wrap", text + " "), id: id });
    });
    line(c, "card-line " + (s.stop_flag ? "st-warn" : ""), s.stop_flag ? "⚑ stop requested (ends after this step)" : "no stop flag");
    if (waiting) {
      var w = line(c, "card-line st-warn", "");
      live.wait = { node: w, until: s.waiting_until, what: s.wait || "wait" };
    } else {
      line(c, "card-sub", "no wait");
    }
    line(c, "card-line " + (s.deferred_count ? "st-warn" : ""),
      (s.deferred_count ? "⚠ " : "") + (s.deferred_count || 0) + " deferred" +
      (s.deferred_ids && s.deferred_ids.length ? ": " + s.deferred_ids.join(", ") : ""));
    if (s.interrupted && !(cur && cur.id === s.interrupted && s.runner_active))
      line(c, "card-line st-warn", "↺ interrupted step " + s.interrupted);
    if (s.autostart) line(c, "card-sub", "autostart " + s.autostart);
    root.appendChild(c);

    // Questions: open stage gates (OWNER-UX § 6.5), only while one is open.
    var gps = pbSnapItems().filter(function (p) { return p && p.kind === "gate"; });
    if (gps.length) {
      c = card("Questions");
      gps.forEach(function (p) {
        var gl = line(c, "card-line st-warn", "? stage gate " + p.step + " · " + (p.reason || "questions"));
        gl.setAttribute("data-gate", p.step);
        line(c, "card-sub", num(p.next_check) ? "default at " + at(p.next_check) + " (in " + clock(p.next_check - now()) + ")" : (p.now || ""));
      });
      var ab = el("button", "chip small", "Answer…"); ab.type = "button";
      ab.addEventListener("click", function () { openDrawer("questions"); });
      c.appendChild(ab);
      root.appendChild(c);
    }

    // Program #n of total, wall clock and working time.
    c = card("Phase", "phase");
    var total = b.programs_total || 1;
    var n = Math.min(total, (b.programs_done || 0) + (s.archived ? 0 : 1)) || 1;
    line(c, "card-line", "#" + n + " of " + total);
    line(c, "card-value", s.program || "–");
    var prog = runningProgram();
    var pc = prog ? programClock(prog) : null;
    var started = pc && pc.start !== null ? pc.start : (cur && cur.started) || null;
    if (started) {
      live.progWall = { node: line(c, "card-line clock", ""), start: started };
      live.progWork = { node: line(c, "card-sub", "") }; // OWNER-UX § 6i: wtTick, the tree's phase number
    } else {
      line(c, "card-sub", "no step metrics yet");
    }
    line(c, "card-sub", (s.steps_done || 0) + " / " + (s.steps_total || 0) + " steps · " + pct(s.progress_steps));
    bar(c, s.progress_steps, "ok");
    root.appendChild(c);

    // Current step; parallel mode: one card per running step, each with its worker and live counter.
    var runs = snapRunning();
    live.steps = [];
    if (runs.length > 1) {
      runs.forEach(function (r) {
        var rc = card("Running · " + (r.worker || "?"), "run-" + r.id), rfin = curFinishing(r);
        var rv = line(rc, "card-value st-run", (rfin ? "◐ " : "▶ ") + r.id + (rfin ? " finishing" : ""));
        runScreenBtn(rv, r.id);
        line(rc, "card-line", r.name || r.title || "");
        line(rc, "card-sub", rungText(r.rung) + " · attempt " + (r.attempt || "1"));
        var rclk = line(rc, "card-line clock", ""), rbar = bar(rc, 0, "run");
        live.steps.push({ node: rclk, bar: rbar.firstChild, label: rbar, started: r.started, prior: r.prior_secs || 0, est: r.est_secs || 0 });
        line(rc, "card-sub", "tokens " + tok(r.tokens_so_far) + " of " + tok(r.est_tokens) + " expected (" + pct(r.pct_expected_tokens, 0) + ")");
        root.appendChild(rc);
      });
      c = null;
    } else c = card("Current step", "current");
    if (!c) { /* the running-step cards above */ } else if (cur) {
      var fin = curFinishing(cur);
      var cv = line(c, "card-value st-run", (fin ? "◐ " : "▶ ") + cur.id + (fin ? " finishing" : ""));
      runScreenBtn(cv, cur.id);
      line(c, "card-line", cur.name || cur.title || "");
      if (fin) line(c, "card-sub", "ticked in TASKS.md; the worker is still verifying, recording and committing — done when it exits");
      line(c, "card-sub", rungText(cur.rung) + " · attempt " + (cur.attempt || "1") +
        (cur.rungs_tried && cur.rungs_tried.length > 1 ? " · tried " + cur.rungs_tried.join(", ") : ""));
      var clk = line(c, "card-line clock", "");
      var stepBar = bar(c, 0, "run");
      live.steps.push({ node: clk, bar: stepBar.firstChild, label: stepBar, started: cur.started, prior: cur.prior_secs || 0, est: cur.est_secs || 0 });
      line(c, "card-sub", "tokens " + tok(cur.tokens_so_far) + " of " + tok(cur.est_tokens) + " expected (" + pct(cur.pct_expected_tokens, 0) + ")");
    } else {
      line(c, "card-value st-muted", "between steps");
      var nx = (s.next_steps || [])[0];
      if (nx) line(c, "card-line", "next " + nx.id + " · " + (nx.title || "") + " · " + rungText(nx.rung) + " · " + span(nx.est_secs));
    }
    if (c) root.appendChild(c);

    // Build completion and projected finish.
    c = card(b.programs_total > 1 ? "Build" : "Completion", "build");
    var bDone = b.steps_done, bTot = b.steps_total;
    if (!num(bTot)) { bDone = s.steps_done; bTot = s.steps_total; }
    var frac = bTot ? bDone / bTot : 0;
    line(c, "card-value", pct(frac));
    line(c, "card-line", (bDone || 0) + " / " + (bTot || 0) + " steps" + (b.programs_total > 1 ? " · " + b.programs_total + " phases" : ""));
    bar(c, frac, "ok");
    if (S.tree && window.LoopWorkTime) { live.buildWork = { node: line(c, "card-sub clock", "") }; wtTick(now()); } // OWNER-UX § 6i: the tree's build number
    var fin = b.projected_finish || s.eta_wall;
    if (fin) {
      line(c, "card-line", "finish ≈ " + at(fin));
      live.countdown = { node: line(c, "card-sub clock", ""), at: fin };
    } else {
      line(c, "card-sub", "no projection yet");
    }
    if (num(b.expected_secs_left)) line(c, "card-sub", "expected left " + span(b.expected_secs_left) +
      (num(b.projected_secs_left) ? " · at pace " + span(b.projected_secs_left) : ""));
    root.appendChild(c);

    // Average step time of the running program (PLAN § 9 overall row).
    c = card("Average step time", "avg");
    var avg = s.avg || (S.tree && S.tree.aggregates && S.tree.aggregates.running && S.tree.aggregates.running.overall) || null;
    if (avg && avg.n) {
      line(c, "card-value", "mean " + span(avg.mean_secs) + " · median " + span(avg.median_secs));
      line(c, "card-line", "expected mean " + span(avg.mean_est_secs) + " · median " + span(avg.median_est_secs));
      var pw = paceWord(avg.ratio);
      line(c, "card-sub " + (avg.ratio >= 1 ? "st-ok" : "st-warn"), (avg.ratio >= 1 ? "▲ " : "▼ ") + (num(avg.ratio) ? avg.ratio.toFixed(2) + "× " : "") + pw);
      line(c, "card-sub", avg.n + " steps" + (avg.untracked ? " · " + avg.untracked + " without metrics" : ""));
    } else {
      line(c, "card-sub", S.tree ? "no finished step with metrics yet" : "loading…");
    }
    root.appendChild(c);

    // Tokens spent vs expected.
    c = card("Tokens", "tokens");
    var st = (S.tree && S.tree.status) || {};
    if (num(st.done_tokens)) {
      line(c, "card-value", tok(st.done_tokens + ((cur && cur.tokens_so_far) || 0)));
      line(c, "card-line", "done steps " + tok(st.done_tokens) + " of " + tok(st.done_tokens_expected) + " expected");
    }
    line(c, "card-line " + (num(s.token_ratio) ? (s.token_ratio <= 1 ? "st-ok" : "st-warn") : ""), s.tokens_text || "no token data yet");
    if (num(s.remaining_projected_tokens)) line(c, "card-sub", "left: " + tok(s.remaining_projected_tokens) + " at pace · " + tok(s.remaining_expected_tokens) + " expected");
    if (num(st.done_cost)) line(c, "card-sub", "cost-eq. $" + st.done_cost.toFixed(2));
    root.appendChild(c);

    // Usage (OWNER-UX § 1, 4.5 S002): the plan's usage windows, then Loopster's own figures below a divider.
    c = card("Usage", "usage");
    usageBlock(c, usageNow());
    root.appendChild(c);

    tick();
    cdlRefresh(); cdlRefocus(fk);
  }

  // ---------- Usage block (OWNER-UX § 1, 4.5 S002): status card, its dialog and the Tokens detail ----------
  function usageFmt() {
    return { now: now(), tok: tok, warnPct: S.warnPct, at: function (t) { return at(t, true); }, hm: function (t) { return at(t, false); },
      wday: function (t) { return ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][new Date((t + S.tz * 60) * 1000).getUTCDay()]; } };
  }
  function usageNow() { // the view of the selected project's snapshot (usage, week spend, projection) and the guard
    var s = S.snap || {}, D = window.LoopCardDialog;
    return D.usageView(s.usage, s.tokens, P.data && P.data.plan_guard, usageFmt());
  }
  function usageBlock(parent, v) { // heading, one row per window (label, % used, bar, resets), last updated, extras
    var box = el("div", "usage");
    box.appendChild(el("div", "usage-head", v.title));
    if (!v.available) box.appendChild(el("div", "card-sub usage-na", v.hint));
    v.rows.forEach(function (r) {
      var row = el("div", "usage-row"), top = el("div", "usage-top"), name = el("span", "usage-label", r.label);
      if (r.sub) { name.appendChild(document.createTextNode(" ")); name.appendChild(el("span", "usage-sub", r.sub)); }
      name.title = r.label + (r.sub ? " " + r.sub : ""); top.appendChild(name);
      if (r.used) top.appendChild(el("span", "usage-used " + r.cls, r.used));
      row.appendChild(top);
      if (r.expired) row.appendChild(el("div", "card-sub usage-expired", r.expired));
      else {
        if (r.frac !== null) bar(row, r.frac, r.cls ? "over" : "");
        if (r.resets) row.appendChild(el("div", "card-sub usage-resets", r.resets));
      }
      box.appendChild(row);
    });
    if (v.updated) box.appendChild(el("div", "card-sub usage-updated", v.updated));
    if (v.stale) box.appendChild(el("div", "card-sub usage-stale st-warn", v.stale));
    if (v.extras.length) {
      box.appendChild(el("hr", "usage-divider"));
      v.extras.forEach(function (e) { box.appendChild(el("div", "card-sub usage-extra", e[0] + ": " + e[1])); });
    }
    Array.prototype.forEach.call(box.querySelectorAll(".card-sub"), function (n) { n.title = n.textContent; }); // a card cuts long lines
    parent.appendChild(box); return box;
  }

  // ---------- card details dialog (OWNER-UX § 6e, 4.4 S006; the shared component is cardlog.js) ----------
  // Every status card (and every Details panel, through its "Details ⤢" button) opens one modal dialog with all
  // it summarises. CDL.renderers[key](body) fills it (Runner and Current step so far); any other card shows its
  // own lines unabridged. CDL.live = rows the 1 s ticker rewrites while the dialog is open.
  var CDL = { names: {}, live: [], renderers: {}, tipSeq: 0 };
  function cdlCard(c, key, name) {
    c.classList.add("card-open");
    c.setAttribute("role", "button"); c.tabIndex = 0;
    c.setAttribute("aria-haspopup", "dialog"); c.setAttribute("data-card", key);
    c.setAttribute("aria-label", name + " — open details");
    CDL.names[key] = name;
    var h = el("span", "card-hint", "Details ⤢"); h.setAttribute("aria-hidden", "true"); c.appendChild(h);
    function go(e) {
      var D = window.LoopCardDialog, sel = window.getSelection ? String(window.getSelection() || "") : "";
      if (!D || !D.opens(e, c, sel)) return;
      e.preventDefault(); cdlOpen(key);
    }
    c.addEventListener("click", go); c.addEventListener("keydown", go);
  }
  function cdlFind(key) {
    var q = '[data-card="' + (window.CSS && CSS.escape ? CSS.escape(key) : key) + '"]';
    return document.querySelector("#cards " + q) || document.querySelector("#details " + q);
  }
  function cdlFmt() {
    return { at: function (t) { return at(t, true); }, span: span, clock: mss, tok: tok, rung: rungText, now: now(), path: curPath };
  }
  function curPath(id) { // § 6h: the running step's path in the active program
    var p = ((S.tree && S.tree.programs) || []).filter(function (x) { return x.state === "active" && (!S.snap || !S.snap.program || x.slug === S.snap.program); })[0];
    return p ? stepPath(p, id) : id;
  }
  function cdlStamp() {
    return window.LoopCardDialog.asOf(S.snap && num(S.snap.generated) ? S.snap.generated : now(), function (t) { return at(t, true); });
  }
  function cdlOpen(key) { var o = cdlSpec(key); if (o) window.LoopCardDialog.open(o); }
  function cdlSpec(key) { // the card's dialog object; the same render serves a pinned section (OWNER-UX § 6k)
    var D = window.LoopCardDialog; if (!D) return null;
    return { key: key,
      title: function () {
        return D.title(CDL.names[key] || key);
      },
      stamp: cdlStamp,
      render: function (body) {
        cdlLiveReset(); CDL.linked = false;
        (CDL.renderers[key.indexOf("run-") === 0 ? "run" : key] || cdlClone)(body, key);
        cdlExtras(body, key);
      },
      refocus: function () { return cdlFind(key); } };
  }
  // a live re-render rebuilds the cards: keep keyboard focus on the card with the same key (4.4 S007)
  function cdlFocusKey(root) {
    var a = document.activeElement;
    return a && root && root.contains(a) && a.getAttribute("data-card") ? a.getAttribute("data-card") : null;
  }
  function cdlRefocus(k) {
    if (!k || (window.LoopCardDialog && window.LoopCardDialog.isOpen())) return;
    var n = cdlFind(k); if (n && n !== document.activeElement && n.focus) n.focus({ preventScroll: true });
  }
  function cdlRefresh() {
    var D = window.LoopCardDialog; if (D && D.isOpen()) D.refresh();
    var LP = window.LoopPanel; // pinned cards follow the same live updates (OWNER-UX § 6k)
    if (LP) LP.pins().forEach(function (id) { if (cdlIsCard(id)) LP.refresh(id); });
  }
  function cdlIsCard(id) { return !!(CDL.names[id] || /^(det-|run-)/.test(String(id))); }
  function cdlRows(body, rows) { // [label, value, class] → a two-column table; returns {label: value cell}
    var t = el("table", "fin det-table card-dlg-kv"), tb = el("tbody"), cells = {};
    rows.forEach(function (r) {
      var tr = el("tr"), th = el("th", null, r[0]); th.scope = "row";
      var td = el("td", r[2] || "", r[1]); cells[r[0]] = td;
      tr.appendChild(th); tr.appendChild(td); tb.appendChild(tr);
    });
    t.appendChild(tb); var w = el("div", "tablewrap"); w.appendChild(t); body.appendChild(w); return cells;
  }
  function cdlLive(cells, label, rowsOf) { // keep one row's value ticking every second
    var td = cells[label]; if (!td) return;
    var f = function () {
      if (!td.isConnected) return;
      var r = rowsOf().filter(function (x) { return x[0] === label; })[0];
      if (r) { td.textContent = r[1]; td.className = r[2] || ""; }
    };
    f.td = td; CDL.live.push(f);
  }
  // a dialog and pinned sections can tick at once: a render drops only the rows no longer on the page (4.4 S011)
  function cdlLiveReset() { CDL.live = CDL.live.filter(function (f) { return f.td && f.td.isConnected; }); }
  function cdlTick() { CDL.live.forEach(function (f) { f(); }); }
  function cdlLinks(body, list) { // [[label, action]] buttons under the dialog's content
    var row = el("p", "card-dlg-links");
    list.forEach(function (x) {
      var b = el("button", "chip", x[0]); b.type = "button";
      b.addEventListener("click", function () { if (!x[2] && window.LoopCardDialog) window.LoopCardDialog.close(); x[1](); });
      row.appendChild(b);
    });
    body.appendChild(row);
  }
  function cdlClone(body, key) { // a card without its own dialog content yet: its lines unabridged
    var src = cdlFind(key); if (!src) { body.appendChild(el("p", "muted", "This card is not on the page any more.")); return; }
    var box = el("div", "card-dlg-clone"), from = src.querySelector(".det-body") || src;
    Array.prototype.forEach.call(from ? from.children : [], function (n) {
      if (n.matches("summary, .card-title, .card-hint")) return;
      var k = n.cloneNode(true);
      Array.prototype.forEach.call(k.querySelectorAll("button"), function (b) { b.remove(); });
      box.appendChild(k);
    });
    body.appendChild(box);
  }
  CDL.renderers.runner = function (body) {
    var D = window.LoopCardDialog;
    function rows() { return D.runnerRows(S.snap, G.data && G.data.waits, cdlFmt()); }
    var cells = cdlRows(body, rows());
    cdlLive(cells, "Current wait", rows);
    cdlLinks(body, [["🎛 Open Controls", function () { openDrawer(); }]]); CDL.linked = true;
  };
  function cdlStepLog(body, id) {
    var ev = window.LoopCardDialog.stepLog(LOG.events, id, 10);
    body.appendChild(el("h3", null, "Last log lines"));
    if (!ev.length) { body.appendChild(el("p", "muted", "No log line names " + id + " yet.")); return; }
    var ul = el("ul", "card-dlg-log");
    ev.forEach(function (e) {
      var li = el("li", EVENT_CLS[e.type] || "");
      li.textContent = at(e.t, true) + " · " + typeWord(e.type || "") + " · " + String(e.text || "");
      ul.appendChild(li);
    });
    body.appendChild(ul);
  }
  CDL.renderers.current = CDL.renderers.run = function (body, key) {
    var D = window.LoopCardDialog;
    function cur() {
      if (key === "current") return (S.snap && S.snap.current) || null;
      return snapRunning().filter(function (r) { return "run-" + r.id === key; })[0] || null;
    }
    var c = cur();
    if (!c) {
      body.appendChild(el("p", "muted", "No step is running now."));
      var nx = ((S.snap && S.snap.next_steps) || [])[0];
      if (nx) cdlRows(body, [["Next step", nx.id + " · " + (nx.title || "") + " · " + rungText(nx.rung) + " · " + span(nx.est_secs) + " expected"]]);
      return;
    }
    if (curFinishing(c)) body.appendChild(el("p", "muted", "Ticked in TASKS.md; the worker is still verifying, recording and committing — done when it exits."));
    function rows() { var x = cur(); return x ? D.currentRows(x, cdlFmt()) : []; }
    var cells = cdlRows(body, rows());
    cdlLive(cells, "Elapsed", rows);
    cdlStepLog(body, c.id);
    var prog = runningProgram();
    cdlLinks(body, [["Step details", function () {
      if (prog) pickStep({ key: prog.key + "/" + c.id, program: prog.slug, program_key: prog.key, step: c.id, state: "running" });
    }, true], ["Work ▸", function () { // § 6f: the running step's live feed
      if (prog) pickStep({ key: prog.key + "/" + c.id, program: prog.slug, program_key: prog.key, step: c.id, state: "running" }, null, "work");
    }, true], ["🎛 Open Controls", function () { openDrawer(); }]]); CDL.linked = true;
  };

  // 4.4 S007 (OWNER-UX § 6e content): the other status cards, and for every dialog its ⓘ tip, its chart's
  // explanation (§ 4, as the Charts panel shows it for the current view) and links to its chart group, Step
  // details and the Controls drawer. Details panels (det-*) show their full tables (cdlClone).
  function cdlPanel(body, id, title) { // the full tables of a Details panel, under a heading
    var b = document.querySelector('#details [data-card="det-' + id + '"]'), det = b && b.querySelector(".det-body");
    if (!det) return;
    var tabs = det.querySelectorAll(".tablewrap, .det-sub, p.muted");
    if (!tabs.length) return;
    body.appendChild(el("h3", null, title));
    var box = el("div", "card-dlg-clone");
    Array.prototype.forEach.call(tabs, function (n) {
      if (n.closest(".lc-card")) return; // charts and their explanations stay in the Charts panel
      var k = n.cloneNode(true); Array.prototype.forEach.call(k.querySelectorAll("button"), function (x) { x.remove(); });
      box.appendChild(k);
    });
    body.appendChild(box);
  }
  function cdlPhaseLive() { // wall clock and working time of the running phase (the Phase card's live lines)
    var prog = runningProgram(), pc = prog ? programClock(prog) : null, t = now(), cur = S.snap && S.snap.current;
    var started = pc && pc.start !== null ? pc.start : (cur && cur.started) || null, w = prog ? wtCompute(t)["p:" + prog.key] : null;
    var wt = w && window.LoopWorkTime ? window.LoopWorkTime.wallText(w.secs, w.wall, clock) : "";
    return started ? [["Wall clock", clock(t - started) + " since " + at(started, true)],
      ["Working on steps", clock(w ? w.secs : 0) + (wt ? " (" + wt + ": parallel steps)" : "")]] : []; // § 6i: the tree's phase number
  }
  CDL.renderers.phase = function (body) {
    var D = window.LoopCardDialog, run = S.tree && S.tree.aggregates && S.tree.aggregates.running;
    var avg = S.snap.avg || (run && run.overall) || null;
    function rows() { return D.phaseRows(merged(), avg, cdlFmt()).concat(cdlPhaseLive()); }
    var cells = cdlRows(body, rows());
    cdlLive(cells, "Wall clock", rows); cdlLive(cells, "Working on steps", rows);
    if (run && Array.isArray(run.per_phase) && run.per_phase.length) {
      body.appendChild(el("h3", null, "Per topic"));
      grid(body, AVG_HEADS, avgRows(run.per_phase, function (a) { return a.name || a.key; }), AVG_CLS);
    }
    cdlPanel(body, "remaining", "Remaining steps");
  };
  CDL.renderers.build = function (body) {
    var D = window.LoopCardDialog;
    function rows() { return D.buildRows(merged(), cdlFmt()); }
    var cells = cdlRows(body, rows());
    cdlLive(cells, "Finishes in", rows);
    cdlPanel(body, "build", "Every phase");
  };
  CDL.renderers.avg = function (body) {
    var run = S.tree && S.tree.aggregates && S.tree.aggregates.running;
    if (!run) { body.appendChild(el("p", "muted", "No phase with finished steps yet.")); return; }
    grid(body, AVG_HEADS, avgRows([run.overall], function () { return "Overall"; }), AVG_CLS);
    body.appendChild(el("h3", null, "Per topic"));
    grid(body, AVG_HEADS, avgRows(run.per_phase, function (a) { return a.name || a.key; }), AVG_CLS);
    body.appendChild(el("h3", null, "Per model · effort"));
    grid(body, AVG_HEADS, avgRows(run.per_rung, function (a) { return rungText(a.rung); }), AVG_CLS);
    note(body, "Pace = Σ expected ÷ Σ actual over steps with metrics.");
  };
  CDL.renderers.tokens = function (body) {
    var D = window.LoopCardDialog, d = merged();
    cdlRows(body, D.tokensRows(d, (S.tree && S.tree.status) || {}, d.tokens && d.tokens.models, cdlFmt()));
    cdlPanel(body, "tokens", "All token figures");
    cdlPanel(body, "rungs", "Per model · effort");
  };
  CDL.renderers.usage = function (body) {
    usageBlock(body, usageNow());
  };
  function cdlTip(body, name, text) { // the card's ⓘ tip (§ 6b): a small button that shows or hides one help line
    var row = el("p", "card-dlg-about muted");
    var LD = window.LoopDocs, more = LD && LD.learnLink ? LD.learnLink("web-dashboard#cards") : null; // § 6g: Learn more → the docs
    if (LTP) { row.appendChild(el("span", null, "About this card ")); tipAdd(null, name, text, { into: row, doc: "web-dashboard#cards" }); if (more) { row.appendChild(document.createTextNode(" ")); row.appendChild(more); } body.insertBefore(row, body.firstChild); return; }
    var b = el("button", "view-tip-btn", "i"), t = el("p", "view-tip muted", text);
    b.type = "button"; t.hidden = true; b.title = text;
    t.id = body.closest && body.closest("#card-dlg") ? "card-dlg-tip" : "pin-tip-" + (++CDL.tipSeq); // a pinned card's own id (4.4 S012)
    b.setAttribute("aria-label", "About: " + name); b.setAttribute("aria-expanded", "false"); b.setAttribute("aria-controls", t.id);
    b.addEventListener("click", function () { t.hidden = !t.hidden; b.setAttribute("aria-expanded", t.hidden ? "false" : "true"); });
    row.appendChild(el("span", null, "About this card ")); row.appendChild(b);
    if (more) { row.appendChild(document.createTextNode(" ")); row.appendChild(more); }
    body.insertBefore(t, body.firstChild); body.insertBefore(row, t);
  }
  function cdlExplain(body, slot) { // the chart's explanation as the Charts panel shows it now (same view)
    if (!slot) return;
    var LC = window.LoopCharts, LE = window.LoopExplain, src = document.querySelector('#charts [data-slot="' + slot + '"] .lc-explain');
    if (!src && LC && LC.CHART_GROUPS) LC.CHART_GROUPS.forEach(function (g) { if (g.id === slot && !src) { var b = $(LC.chartGroupDom(g)); src = b && b.querySelector(".lc-explain"); } });
    var box = el("div", "card-dlg-explain");
    if (src && src.childNodes.length) box.appendChild(src.cloneNode(true));
    else {
      var lv = document.documentElement.getAttribute("data-explain"), t = LE && LE.CHART_TEXT[slot];
      if (!t || lv === "off") return;
      box.appendChild(el("p", "lc-capline", t.caption));
      if (lv !== "short") { var ul = el("ul"); t.howToRead.forEach(function (x) { ul.appendChild(el("li", null, x)); }); box.appendChild(ul); }
    }
    body.appendChild(el("h3", null, "What the chart shows"));
    body.appendChild(box);
  }
  function cdlGoGroup(gid) {
    var LC = window.LoopCharts, g = LC && (LC.CHART_GROUPS || []).filter(function (x) { return x.id === gid; })[0], t = g && $(LC.chartGroupDom(g));
    if (!t) return;
    if (t.scrollIntoView) t.scrollIntoView({ block: "start" });
    if (!t.hasAttribute("tabindex")) t.tabIndex = -1;
    if (t.focus) t.focus({ preventScroll: true });
  }
  function cdlExtras(body, key) {
    var D = window.LoopCardDialog, info = D.cardInfo(key), LC = window.LoopCharts;
    if (info.tip) cdlTip(body, CDL.names[key] || key, info.tip);
    cdlExplain(body, info.slot);
    var links = [], g = info.group && LC && (LC.CHART_GROUPS || []).filter(function (x) { return x.id === info.group; })[0];
    if (g) links.push(["See " + g.title + " charts ↑", function () { cdlGoGroup(g.id); }]);
    if (key === "phase" || key === "build" || key === "det-done" || key === "det-donesteps") links.push(["Finished steps", openFinished, true]); // § 6j
    if (!CDL.linked) {
      var cur = S.snap && S.snap.current, prog = runningProgram();
      if (info.step && cur && prog) links.push(["Step details · " + cur.id, function () {
        pickStep({ key: prog.key + "/" + cur.id, program: prog.slug, program_key: prog.key, step: cur.id, state: "running" });
      }, true], ["Work ▸", function () { // § 6f
        pickStep({ key: prog.key + "/" + cur.id, program: prog.slug, program_key: prog.key, step: cur.id, state: "running" }, null, "work");
      }, true]);
      if (info.controls) links.push(["🎛 Open Controls", function () { openDrawer(); }]);
    }
    if (links.length) cdlLinks(body, links);
  }

  // ---------- 1 s ticker ----------
  function tick() {
    var t = now();
    if (live.wait) live.wait.node.textContent = "◐ " + live.wait.what + " until " + at(live.wait.until) + " (in " + clock(live.wait.until - t) + ")";
    if (live.progWall) live.progWall.node.textContent = "wall clock " + clock(t - live.progWall.start) + " · since " + at(live.progWall.start);
    (live.steps || []).forEach(function (L) { // one live counter per running step (FEATURES § 5.7)
      if (!L.started) return;
      var secs = L.prior + Math.max(0, t - L.started), est = L.est;
      var over = est && secs > est;
      L.node.textContent = "actual " + mss(secs) + " of " + (est ? span(est) : "–") + " expected" + (over ? " · over expected" : "");
      L.node.className = "card-line clock" + (over ? " st-warn" : "");
      var f = est ? Math.min(1, secs / est) : 0;
      L.bar.style.width = f * 100 + "%";
      L.bar.className = "bar-fill " + (over ? "over" : "run");
      L.label.setAttribute("aria-label", pct(est ? secs / est : 0, 0) + " of expected time");
    });
    if (live.countdown) live.countdown.node.textContent = "in " + clock(live.countdown.at - t);
    wtTick(t); // OWNER-UX § 6i: running steps and every ancestor, same frame
    var sc0 = S.snap && S.snap.current;
    if (TK.pct && sc0 && sc0.started && sc0.id === TK.pct.cur.id) { // "%" cells that hold the running step: its time so far counts
      var L = TK.pct, ra = (sc0.prior_secs || 0) + Math.max(0, t - sc0.started), rw = W.workOf("running", L.est, ra);
      if (!(rw.w > 0)) rw = { w: L.fill || 0, d: 0 };
      L.cells.forEach(function (c) {
        if (c.node.isConnected) c.node.textContent = pctFloor(W.workFrac({ w: c.w + rw.w, d: c.d + rw.d }));
      });
    }
    if (TK.det && TK.det.node.isConnected) {
      var de = (TK.det.prior || 0) + Math.max(0, t - TK.det.started); // prior attempts count
      TK.det.node.textContent = mss(de);
      if (TK.det.pct) TK.det.pct.textContent = pct(TK.det.est ? de / TK.det.est : null, 0);
    }
    if (TK.bul && TK.bul.chart) { try { TK.bul.chart.update(curItems(TK.bul.c, t)); } catch (e) { TK.bul = null; } }
    tickControls(t);
    tickAlerts(t);
    tickUpdated();
    cdlTick();
    cdlFit();
  }
  function cdlFit() { // a status card line that does not fit ends with an ellipsis (app.css) and carries its full text in title
    Array.prototype.forEach.call(document.querySelectorAll("#cards .card-title, #cards .card-value, #cards .card-line, #cards .card-sub"), function (n) {
      if (n.scrollWidth > n.clientWidth + 1) { if (n.title !== n.textContent) n.title = n.textContent; }
      else if (n.hasAttribute("title")) n.removeAttribute("title");
    });
  }
  function tickUpdated() {
    var u = $("updated");
    if (SW) { SW.tick(); u.textContent = window.LoopStale.updatedText(SW.view().age); renderConn(); return; }
    if (!S.snapAt) { u.textContent = "not updated yet"; return; }
    var ago = Math.max(0, Math.round(Date.now() / 1000 - S.snapAt));
    u.textContent = "updated " + (ago < 60 ? ago + " s" : span(ago)) + " ago";
  }

  // ---------- toggle chips (PLAN § 8.3) ----------
  // Each chip sets body class "hide-<name>" when off; anything tagged ".g-<name>" follows it.
  // Phases and Steps also change the tree's levels; Time, Tokens and Models switch its column groups.
  var LS_CHIPS = "loopster.chips", LS_FINSORT = "loopster.finsort";
  var CHIPS = ["programs", "phases", "steps", "time", "tokens", "models", "reading", "quality", "trial", "charts", "timeline", "activity"]; // 4.4 S008: no Logs chip (Logs is a dialog)
  // The keys keep the code names (stored view state survives); labels use the owner's words (CHARTS § 2).
  var CHIP_LABELS = { programs: "Phases (programs)", phases: "Topics", reading: "Reading & working" };
  function chipLabel(k) { return CHIP_LABELS[k] || k.charAt(0).toUpperCase() + k.slice(1); }
  var chipOn = {};
  function loadChips() {
    var saved = null;
    try { saved = JSON.parse(load(LS_CHIPS) || "null"); } catch (e) { saved = null; }
    CHIPS.forEach(function (k) {
      chipOn[k] = !(saved && typeof saved === "object" && saved[k] === false);
    });
  }
  function applyChips() {
    var cls = document.body.classList;
    CHIPS.forEach(function (k) { cls.toggle("hide-" + k, !chipOn[k]); });
    if (window.LoopExplain) window.LoopExplain.refreshAll(); // "tokens hidden — turn on the Tokens view …"
  }
  function renderChips() {
    var root = $("chips"); clear(root);
    root.setAttribute("role", "group");
    CHIPS.forEach(function (k) {
      var b = el("button", "chip" + (chipOn[k] ? " on" : ""), (chipOn[k] ? "✓ " : "") + chipLabel(k));
      b.type = "button"; b.setAttribute("aria-pressed", chipOn[k] ? "true" : "false");
      b.addEventListener("click", function () {
        chipOn[k] = !chipOn[k]; store(LS_CHIPS, JSON.stringify(chipOn));
        applyChips(); renderChips();
        if (k === "phases" || k === "steps") renderTree();
        document.dispatchEvent(new CustomEvent("loopster:chips", { detail: chipOn }));
      });
      root.appendChild(b);
    });
    tipAdd(null, "Views", tipId("chips"), { into: root, id: "chips" });
  }

  // ---------- extra sections built here (index.html stays fixed) ----------
  function section(id, label, before) {
    var s = $(id);
    if (s) return s;
    s = el("section", "panel"); s.id = id; s.setAttribute("aria-label", label);
    before.parentNode.insertBefore(s, before);
    return s;
  }

  // ---------- sections shown only in their dialog or pinned section (OWNER-UX § 6k, 4.4 S012) ----------
  // The tree, Problems, Projects and Chat keep one live element each: unpinned it waits hidden in #parked; the
  // section's dialog or pinned section moves it into its body, so it keeps its filters, folds and scroll.
  var HOST = {};
  function hostEl(id, label) {
    var n = HOST[id] || $(id);
    if (!n) { n = el("section", "panel"); n.id = id; if (label) n.setAttribute("aria-label", label); }
    HOST[id] = n;
    var pk = $("parked"), dl = n.closest ? n.closest("dialog") : null;
    if (pk && (!n.isConnected || (dl && !dl.open))) pk.appendChild(n); // not shown anywhere: back to the parking place
    return n;
  }
  function hostPark() { Object.keys(HOST).forEach(function (id) { hostEl(id); }); }
  function hostSpec(key, id, label, extra) { // the dialog object of a hosted section; the same render fills its pin
    var D = window.LoopCardDialog; if (!D) return null;
    return { key: key, title: function () { return D.title(label); }, stamp: cdlStamp,
      render: function (body) { var n = hostEl(id, label); body.appendChild(n); if (extra) extra(body, n); } };
  }
  function secRefresh(key) { // a section's dialog and its pinned section follow a live change
    var D = window.LoopCardDialog, LP = window.LoopPanel;
    if (D && D.key() === key) D.refresh();
    if (LP) LP.refresh(key);
  }

  // ---------- projects list ----------
  function renderProjects() {
    var root = hostEl("projects", "Projects"); clear(root);
    if (!S.platforms.length) return;
    root.appendChild(el("h2", "panel-title", "Projects"));
    var list = el("ul", "projects");
    S.platforms.forEach(function (p) {
      var off = p.monitored === false;
      var li = el("li", "project" + (p.id === S.pid ? " sel" : "") + (off ? " mon-off-row" : ""));
      var b = el("button", "linkish", p.name || p.id); b.type = "button";
      b.title = p.root || "";
      b.addEventListener("click", function () { $("platform").value = p.id; if (p.id !== S.pid) selectPlatform(p.id); });
      if (off) { // § 6c.2 D: listed, greyed, nothing read from its loop
        li.appendChild(el("span", "st-muted", "○ monitoring off")); li.appendChild(b);
        if (window.LoopMonitor) li.appendChild(monSwitch(p));
        list.appendChild(li); return;
      }
      li.appendChild(el("span", p.runner_active ? "st-ok" : "st-muted", p.runner_active ? "● running" : "○ stopped"));
      li.appendChild(b);
      li.appendChild(el("span", "muted", p.program ? p.program + (p.step ? " · step " + p.step : "") +
        " · " + (p.steps_done || 0) + "/" + (p.steps_total || 0) : "no phase"));
      if (p.kit_version) li.appendChild(el("span", "muted small", "kit " + p.kit_version));
      var pc = projProblems(p);
      if (pc) { // FEATURES § 14.8: a red or amber dot with the problem count
        var pd = el("span", "pb-dot pb-" + (pc.red ? "red" : "amber"), String(pc.n));
        pd.title = pc.n + (pc.n === 1 ? " problem" : " problems") + (pc.red ? " (" + pc.red + " red)" : "");
        pd.setAttribute("aria-label", pd.title); li.appendChild(pd);
      }
      if (window.LoopMonitor) li.appendChild(monSwitch(p));
      list.appendChild(li);
    });
    root.appendChild(list);
  }

  // ---------- tree: build → program → phase → step (PLAN § 8.4) ----------
  // Only expanded nodes are rendered. Step rows are arrays keyed by tree.step_fields.
  var T = { open: {}, opened: false, f: null, sel: null, limit: 400, marks: {} }; // f: the tree filter (fltGet("tree"))
  // Columns of the tree after Name (FEATURES § 17.5): [key, header, class, header tooltip]; the Columns picker
  // keeps the hidden ones in localStorage loopster.treecols (all shown by default).
  var LS_TREECOLS = "loopster.treecols";
  var TREE_COLS = [["state", "State", "", ""], ["pct", "%", "num", ""], ["expected", "Expected", "g-time", ""],
    ["actual", "Actual", "g-time", ""], ["pace", "Pace", "g-time", ""], ["exptok", "Exp. tokens", "g-tokens", ""],
    ["tokens", "Tokens", "g-tokens", ""], ["ratio", "Ratio", "g-tokens", ""], ["rung", "Model · effort", "g-models", ""],
    ["final", "Final", "g-models", ""], ["tries", "Tries", "g-models", ""],
    ["reading", "Reading", "g-rw", "Time of the turns that only read: file reads, searches, read-only shell commands."],
    ["working", "Working", "g-rw", "Time of every other turn: edits, tests, builds, commits, the final report."],
    ["readpct", "Read %", "g-rw", "The reading share: reading ÷ (reading + working), by time · by tokens."],
    ["readtok", "Read tokens", "g-rw", "Tokens of the reading turns."],
    ["worktok", "Work tokens", "g-rw", "Tokens of the working turns."]];
  var TCOLS = window.LoopCharts.colsParse(load(LS_TREECOLS), TREE_COLS.map(function (c) { return c[0]; }));
  function colOn(k) { return TCOLS[k] !== false; }
  function stepRw(o) { // a step row's § 17.4 level (its attempts' sums), as the server sent it
    return { read_secs: o.read_secs, work_secs: o.work_secs, read_tokens: o.read_tokens, work_tokens: o.work_tokens,
      orient_secs: o.orient_secs, orient_tokens: o.orient_tokens, read_turns: o.read_turns, work_turns: o.work_turns,
      attempts: o.rw_n || 0, rw_attempts: o.rw_attempts || 0, rw_timed: o.rw_timed || 0, rw_pending: o.rw_pending || 0 };
  }
  function colsMenu(head) { // the Columns picker (button + checkbox list + Reset)
    var box = el("span", "tree-cols"), b = el("button", "linkish small", "Columns"); b.type = "button";
    b.setAttribute("aria-haspopup", "true"); b.setAttribute("aria-expanded", T.colsOpen ? "true" : "false");
    b.title = "Choose the columns of this table";
    b.addEventListener("click", function () { T.colsOpen = !T.colsOpen; renderTree(); });
    box.appendChild(b);
    if (T.colsOpen) {
      var m = el("div", "tree-cols-menu"); m.setAttribute("role", "group"); m.setAttribute("aria-label", "Columns");
      m.appendChild(el("div", "muted small", "Name is always shown"));
      TREE_COLS.forEach(function (c) {
        var l = el("label"), cb = el("input"); cb.type = "checkbox"; cb.checked = colOn(c[0]);
        cb.addEventListener("change", function () {
          TCOLS[c[0]] = cb.checked; var off = {};
          Object.keys(TCOLS).forEach(function (k) { if (!TCOLS[k]) off[k] = false; });
          store(LS_TREECOLS, JSON.stringify(off)); renderTree();
        });
        l.appendChild(cb); l.appendChild(document.createTextNode(" " + c[1])); m.appendChild(l);
      });
      var r = el("button", "linkish small", "Reset"); r.type = "button";
      r.addEventListener("click", function () {
        Object.keys(TCOLS).forEach(function (k) { TCOLS[k] = true; });
        try { localStorage.removeItem(LS_TREECOLS); } catch (e) { /* private mode */ }
        renderTree();
      });
      m.appendChild(r); box.appendChild(m);
    }
    head.appendChild(box);
  }
  var STATE_MARK = { done: "✓ done", running: "▶ running", finishing: "◐ finishing", pending: "○ pending", deferred: "⚠ deferred" };
  var STATE_CLS = { done: "st-ok sx-done", running: "st-run sx-run", finishing: "st-run sx-run", pending: "st-muted", deferred: "st-warn sx-halt" };
  // § 6l: a Status word takes the colour of its row's dot (a step) or triangle (a phase, topic, the
  // build), always steady; the dot and the triangle blink, the word never does. FALLBACK: when stepstate.js is missing.
  var KEY_CLS = { done: "sx-done", run: "sx-run", retry: "sx-retry", halt: "sx-halt", todo: "st-muted" };
  function keyCls(key, fallback) { return KEY_CLS[key] || fallback || ""; }
  function fi(name) { return ((S.tree && S.tree.step_fields) || []).indexOf(name); }
  // Parallel mode (FEATURES § 5.7): the snapshot's `running` lists every running attempt (one per worker,
  // oldest first; `current` = the oldest). Serial and older servers: [current].
  function snapRunning() {
    var s = S.snap;
    if (!s) return [];
    return Array.isArray(s.running) && s.running.length ? s.running : s.current ? [s.current] : [];
  }
  function runningEntry(id) { return snapRunning().filter(function (c) { return c && c.id === id; })[0] || null; }
  function stepWhen(o) { // OWNER-UX § 2 (view.js stepWhen): {kind, text, title} of a tree row, in the chosen zone and clock
    var LV = window.LoopView;
    return LV && LV.stepWhen ? LV.stepWhen(o, S.tz, undefined, now()) : null;
  }
  function whenFull(t) { // Step details "Started" / "Finished": the full date with the zone label
    var LV = window.LoopView;
    return !num(t) ? "–" : LV && LV.fmtFull ? LV.fmtFull(t, S.tz) : at(t) + " " + tzLabel(S.tz);
  }
  // FEATURES § 23 (4.10 S023): the provider badge of a listed step, only when the snapshot says badges show
  function provOn() { return !!(window.LoopCharts && window.LoopCharts.provShow && window.LoopCharts.provShow(S.snap)); }
  function provNames() { return (S.snap && S.snap.provider_names) || {}; }
  function provBadgeEl(o, state) { return o && provOn() ? window.LoopCharts.provBadge(o, provNames(), state || o.state) : null; }
  function rowObj(r) {
    var o = {}; (S.tree.step_fields || []).forEach(function (f, i) { o[f] = r[i]; }); return o;
  }
  function curFinishing(cur) { // the current step is ticked in the tree's copy of its program
    var t = S.tree, hit = false;
    if (!cur || !t || !Array.isArray(t.programs)) return false;
    t.programs.forEach(function (p) {
      if (p.state !== "active" || (S.snap.program && S.snap.program !== p.slug)) return;
      (p.phases || []).forEach(function (ph) { (ph.steps || []).forEach(function (r) { var o = stepObj(p, r); if (o.state === "finishing" && o.id === cur.id) hit = true; }); });
    });
    return hit;
  }
  function stepObj(p, r) { // rowObj + "finishing": ticked, but its worker is still the current step (LoopCharts.stepFinishing)
    var o = rowObj(r);
    if (window.LoopCharts.stepFinishing(o.state, o.id, p.slug, p.state, runningEntry(o.id), S.snap && S.snap.program)) o.state = "finishing";
    return o;
  }
  // ---------- nested steps (OWNER-UX § 6h, 4.5 S004): nest.js puts sub-steps under their parents ----------
  // A parent step's collapsed state is remembered per browser (localStorage loopster.treenest: {key: 1} = collapsed;
  // open by default); a running or waiting sub-step keeps its parent open.
  var LS_NEST = "loopster.treenest", NESTSHUT = null;
  function nestShut(key) {
    if (!NESTSHUT) { try { NESTSHUT = JSON.parse(load(LS_NEST) || "{}") || {}; } catch (e) { NESTSHUT = {}; } }
    return !!NESTSHUT[key];
  }
  function nestSave(key, shut) {
    nestShut(key);
    if (shut) NESTSHUT[key] = 1; else delete NESTSHUT[key];
    store(LS_NEST, JSON.stringify(NESTSHUT));
  }
  function nestPhases(p, fon) { // each topic's display rows: [{ph, all, rows}] (rows = after the tree filters)
    var N = window.LoopNest, objs = {}, items = [];
    (p.phases || []).forEach(function (ph, i) {
      (ph.steps || []).forEach(function (r) {
        var o = stepObj(p, r);
        if (objs[o.id]) return;
        o.key = p.key + "/" + o.id; o.ph = ph; objs[o.id] = o; items.push({ id: o.id, topic: i });
      });
    });
    var par = N.parents(items.map(function (x) { return x.id; })), kids = N.children(par), L = N.layout(items);
    function deco(r) {
      var o = {}, src = objs[r.id];
      Object.keys(src).forEach(function (k) { o[k] = src[k]; });
      o.nest = r.depth; o.home = r.home; o.kids = r.hasKids; o.parentId = r.parent;
      o.runsIn = r.home !== null ? N.runsIn(((p.phases || [])[r.home] || {}).name) : "";
      o.desc = N.descendants(r.id, kids).map(function (id) { return objs[id]; });
      return o;
    }
    return (p.phases || []).map(function (ph, i) {
      var lay = L[i] || [], all = lay.map(deco);
      var rows = fon ? N.prune(lay, function (id) { return stepMatches(objs[id], objs[id].ph, p); }, par).map(deco) : all;
      return { ph: ph, all: all, rows: rows, moved: (ph.steps || []).length > 0 && !lay.length };
    });
  }
  function nestOpen(o, p) { // a parent step's toggle: open, forced, roll-up text and colour
    var marks = p.state === "active" ? T.marks || {} : {};
    var r = window.LoopNest.rollup((o.desc || []).map(function (x) { return { state: x.state, marks: marks[x.id] || [] }; }));
    var forced = r.running + r.waiting > 0;
    return { open: forced || filtersOn() || !nestShut(o.key), forced: forced, text: r.text,
      cls: r.running ? "st-run" : r.waiting ? "st-warn" : r.n && r.done === r.n ? "st-ok" : "muted",
      toggle: function (v) { nestSave(o.key, !v); } };
  }
  // ---------- step state dots and parent triangles (OWNER-UX § 6l, 4.5 S007): stepstate.js ----------
  function heldNow() { // {id, text}: the step the runner is held on (usage limit, fault, gate, pause, stop flag), else null
    var s = S.snap, t = S.tree;
    if (!s || !t || !Array.isArray(t.programs)) return null;
    var text = "";
    if (s.stop_flag && !s.runner_active) text = "stopped by the stop flag";
    else if (s.runner_active) { var w = waitInfo(s); if (w) text = WAIT_KIND[w.kind] || w.kind || "waiting"; }
    if (!text) return null;
    var id = s.current && s.current.id;
    if (!id) t.programs.forEach(function (p) {
      if (id || p.state !== "active") return;
      (p.phases || []).forEach(function (ph) { (ph.steps || []).forEach(function (r) { var o = rowObj(r); if (!id && o.state === "pending") id = o.id; }); });
    });
    return id ? { id: id, text: text } : null;
  }
  function treeWaits() { // {step id: [ids of the blocked or deferred steps that hold it up]}
    var m = {};
    pbItems().forEach(function (p) {
      if (!p || !p.step || (p.kind !== "blocked" && p.kind !== "deferred")) return;
      (Array.isArray(p.held_up) ? p.held_up : []).forEach(function (h) { if (!m[h]) m[h] = []; if (m[h].indexOf(p.step) < 0) m[h].push(p.step); });
    });
    return m;
  }
  function dotState(p, o) { // {key, text} of one step of program p (tree row object o)
    var SS = window.LoopStepState; if (!SS || !o) return null;
    var act = p && p.state === "active", cur = act ? runningEntry(o.id) : null;
    var marks = act ? ((T.marks || {})[o.id] || []).slice() : [], waits = act ? (T.waits || {})[o.id] || [] : [];
    if (waits.length && marks.indexOf("waiting") < 0) marks.push("waiting");
    return SS.stepState({ state: o.state, attempt: cur && cur.attempt, attempts: o.attempts, marks: marks, waits_for: waits,
      held: act && o.state !== "done" && T.held && T.held.id === o.id ? T.held.text : "" });
  }
  function rollKey(states) { // a parent's triangle colour from its descendants' {key}
    var SS = window.LoopStepState;
    return SS ? SS.rollup(states.filter(Boolean).map(function (d) { return d.key; })) : "";
  }
  function stateDot(d, name, onClick) { // the bullet beside a step name: tooltip and aria-label say the state in words
    var b = el("button", "sdot sd-" + d.key); b.type = "button";
    b.setAttribute("data-state", d.key); b.setAttribute("aria-haspopup", "dialog");
    b.title = name + ": " + d.text; b.setAttribute("aria-label", "Step " + name + ", " + d.text + ": open details");
    if (onClick) b.addEventListener("click", function () { onClick(b); });
    return b;
  }
  // The shared blink clock: every sblink animation starts at the document timeline's origin, so all marks pulse together.
  document.addEventListener("animationstart", function (e) {
    if (e.animationName !== "sblink" || !e.target || !e.target.getAnimations) return;
    e.target.getAnimations().forEach(function (a) { if (a.animationName === "sblink" && a.startTime !== 0) a.startTime = 0; });
  });
  function progParents(p) { // {id: parent id or null} from the tree's parent field (§ 6h)
    var par = {}, iP = fi("parent"), iId = fi("id");
    (p && p.phases || []).forEach(function (ph) { (ph.steps || []).forEach(function (r) { par[r[iId]] = iP >= 0 ? r[iP] || null : null; }); });
    return par;
  }
  function stepPath(p, id, par) { // "S013 › S013y › S013y1", else the id
    if (!p || !id || !window.LoopNest) return id || "";
    return window.LoopNest.pathText(id, par || progParents(p));
  }
  function filtersOn() { return !!(window.LoopFilters && window.LoopFilters.active("tree", fltGet("tree"))); }
  function stepMatches(o, ph, prog) { // OWNER-UX § 6j: the tree's filter bar (filters.js treeMatch)
    return window.LoopFilters.treeMatch(o, fltGet("tree"), { topic: ph.name || "", prog: prog.slug || "",
      marks: prog.state === "active" ? T.marks[o.id] || [] : [] });
  }
  function treeMarks() { // problem kinds per step of the running program, for the state and attention filters
    var m = {};
    pbItems().forEach(function (p) {
      if (!p || !p.step) return;
      var k = p.kind === "waiting_blocked" ? "waiting" : p.kind;
      (m[p.step] = m[p.step] || []).push(k);
      if (p.parked || (Array.isArray(p.parked_files) && p.parked_files.length)) m[p.step].push("parked");
    });
    return m;
  }

  // ---------- filters (OWNER-UX § 6j, 4.4 S009): pure helpers in filters.js ----------
  // Each set (finished, logs, step, tree) is remembered per browser and reflected in the address: the dialog
  // sets through the dialog's deep link (dlgSync), the tree's own items next to it.
  var FLT = {};
  function fltGet(name) {
    var LF = window.LoopFilters;
    if (!FLT[name]) FLT[name] = LF ? LF.restore(name, load(LF.SETS[name].store), location.hash) : {};
    return FLT[name];
  }
  function fltSave(name) {
    var LF = window.LoopFilters;
    store(LF.SETS[name].store, JSON.stringify(LF.items(name, FLT[name])));
    if (name !== "tree") { dlgSync(); return; }
    var h = LF.withHash(location.hash, "tree", FLT.tree);
    if (h === (location.hash || "")) return;
    try { history.replaceState(null, "", location.pathname + location.search + h); } catch (e) { /* the filter still works */ }
  }
  function fltDlg(name, st) { // the dialog's deep link with its filter items
    var it = window.LoopFilters ? window.LoopFilters.items(name, fltGet(name)) : {};
    for (var k in it) st[k] = it[k];
    return st;
  }
  function fltLink(name, h) { // a deep link carries this set: it replaces the remembered one
    var x = window.LoopFilters && window.LoopFilters.fromHash(h, name);
    if (x) { FLT[name] = x; store(window.LoopFilters.SETS[name].store, JSON.stringify(window.LoopFilters.items(name, x))); }
  }
  // the filter bar: fields [key, label, tip, kind ("select" | "text" | "date" | "check"), options [[value, text]] or
  // placeholder]; rerender() redraws what the filter narrows; returns the "showing N of M" line
  function fltBar(root, name, fields, rerender) {
    var f = fltGet(name), bar = el("div", "filters flt-bar"), help = el("p", "view-tip muted small flt-help");
    help.hidden = true; help.id = "flt-help-" + name; help.setAttribute("aria-live", "polite");
    var timer = null;
    function changed(id) {
      fltSave(name); rerender();
      var n = id && $(id);
      if (n && document.activeElement !== n) { n.focus(); try { n.setSelectionRange(n.value.length, n.value.length); } catch (e) { /* not text */ } }
    }
    fields.forEach(function (x) {
      var key = x[0], kind = x[3], id = "flt-" + name + "-" + key, l = el("label", "field" + (kind === "check" ? " flt-check" : "")), c;
      if (kind === "select") {
        c = el("select"); var o0 = el("option", null, "all"); o0.value = ""; c.appendChild(o0);
        var opts = (x[4] || []).slice();
        if (f[key] && !opts.some(function (o) { return o[0] === f[key]; })) opts.push([f[key], f[key]]); // a linked value stays visible
        opts.forEach(function (o) { var op = el("option", null, o[1]); op.value = o[0]; c.appendChild(op); });
        c.value = f[key] || "";
        c.addEventListener("change", function () { fltGet(name)[key] = c.value; changed(id); });
      } else if (kind === "multi") { // § 23.4: several values, kept comma-separated; none chosen = any
        c = el("select"); c.multiple = true;
        var want = String(f[key] || "").split(",").filter(function (v) { return v; }), mo = (x[4] || []).slice();
        want.forEach(function (v) { if (!mo.some(function (o) { return o[0] === v; })) mo.push([v, v]); }); // a linked value stays visible
        c.size = Math.min(4, Math.max(2, mo.length));
        mo.forEach(function (o) { var op = el("option", o[2] || null, o[1]); op.value = o[0]; op.selected = want.indexOf(o[0]) >= 0; c.appendChild(op); });
        c.addEventListener("change", function () {
          fltGet(name)[key] = Array.prototype.filter.call(c.options, function (op) { return op.selected; }).map(function (op) { return op.value; }).join(",");
          changed(id);
        });
      } else if (kind === "check") {
        c = el("input"); c.type = "checkbox"; c.checked = !!f[key];
        c.addEventListener("change", function () { fltGet(name)[key] = c.checked ? "1" : ""; changed(id); });
      } else {
        c = el("input"); c.type = kind === "date" ? "datetime-local" : "search"; c.value = f[key] || "";
        if (x[4]) c.placeholder = x[4];
        c.addEventListener(kind === "date" ? "change" : "input", function () {
          clearTimeout(timer);
          timer = setTimeout(function () { fltGet(name)[key] = c.value.trim(); changed(id); }, kind === "date" ? 0 : 300);
        });
      }
      c.id = id; c.setAttribute("aria-label", x[1] + " filter");
      if (kind === "check") { l.appendChild(c); l.appendChild(el("span", "field-label", " " + x[1])); }
      else { l.appendChild(el("span", "field-label", x[1])); l.appendChild(c); }
      var tb = el("button", "view-tip-btn flt-tip", "i"); tb.type = "button"; tb.title = x[2];
      tb.setAttribute("aria-label", "About the " + x[1] + " filter"); tb.setAttribute("aria-controls", help.id);
      tb.addEventListener("click", function (ev) {
        ev.preventDefault();
        var same = !help.hidden && help.textContent === x[1] + ": " + x[2];
        help.textContent = x[1] + ": " + x[2]; help.hidden = same;
      });
      var w = el("span", "flt-field"); w.appendChild(l); w.appendChild(tb); bar.appendChild(w);
    });
    var cb = el("button", "chip flt-clear", "clear filters"); cb.type = "button";
    cb.disabled = !window.LoopFilters.active(name, f);
    cb.title = "Clear every filter of this list";
    cb.addEventListener("click", function () { FLT[name] = window.LoopFilters.empty(name); fltSave(name); rerender(); });
    bar.appendChild(cb);
    root.appendChild(bar); root.appendChild(help);
    var count = el("p", "muted small flt-count"); count.id = "flt-count-" + name; count.setAttribute("aria-live", "polite");
    root.appendChild(count);
    return count;
  }
  function sumSteps(rows) { // figures of a phase, from its step rows
    var g = { total: 0, done: 0, es: 0, as: 0, et: 0, at: 0, pe: 0 };
    rows.forEach(function (o) {
      g.total++; if (o.state === "done") g.done++;
      g.es += o.est_secs || 0; g.et += o.est_tokens || 0;
      if (num(o.secs)) { g.as += o.secs; g.pe += o.est_secs || 0; }
      if (num(o.tokens)) g.at += o.tokens;
    });
    return g;
  }
  // "%" column: completion by time, LoopCharts.workOf/workSum. A step weighs
  // max(expected, actual); parents sum every step below them, so they move when a child finishes or runs.
  var W = window.LoopCharts;
  function pctFloor(f) { return !num(f) ? "–" : f >= 1 ? "100%" : Math.floor(100 * f) + "%"; }
  function liveStep(p, o) { // the snapshot's running step, when it is this row
    var cur = runningEntry(o.id);
    return (o.state === "running" || o.state === "finishing") && cur && cur.started && (!S.snap.program || S.snap.program === p.slug) ? cur : null;
  }
  function progWork(p) { // per step: its work item; per phase: the list; whole program: the sum; plus the live step
    var all = [], phs = [], live = null, t = now();
    (p.phases || []).forEach(function (ph) {
      var list = [];
      (ph.steps || []).forEach(function (r) {
        var o = stepObj(p, r), cur = liveStep(p, o);
        var actual = cur ? (cur.prior_secs || 0) + Math.max(0, t - cur.started) : o.secs;
        var it = W.workOf(o.state === "finishing" ? "running" : o.state, o.est_secs, actual);
        it.id = o.id; list.push(it); all.push(it);
        if (cur) live = { item: it, cur: cur, est: o.est_secs };
      });
      phs.push(list);
    });
    W.workFill(all);
    if (live) live.fill = live.item.filled ? live.item.w : 0;
    var byId = {};
    all.forEach(function (it) { byId[it.id] = it; });
    return { phases: phs.map(W.workSum), sum: W.workSum(all), byId: byId, live: live };
  }
  // ---------- work time (OWNER-UX § 6i, 4.5 S006): worktime.js, the twin of engine/worktime.py ----------
  // {key: {secs, wall, live}} for every step ("s:<prog key>/<id>": own + sub-steps), topic ("t:<topic key>"),
  // phase ("p:<prog key>") and the build ("b") at time t. Finished totals come from the tree; a running attempt
  // adds t − its start (the snapshot's, else the tree's run_started). One rule, so every parent equals the sum
  // of what is shown under it, to the second; rounding is for display only.
  function wtCompute(t) {
    var WT = window.LoopWorkTime, N = window.LoopNest, out = {}, bsecs = [], bspans = [], blive = false, tr = S.tree;
    if (!WT || !N || !tr || !Array.isArray(tr.programs)) return out;
    tr.programs.forEach(function (p) {
      var items = [], spans = {}, run = {};
      (p.phases || []).forEach(function (ph, i) {
        (ph.steps || []).forEach(function (r) {
          var o = stepObj(p, r), cur = liveStep(p, o);
          var rs = cur ? cur.started : o.state === "running" && num(o.run_started) ? o.run_started : null;
          if (rs) run[o.id] = true;
          items.push({ id: o.id, topic: i, secs: o.secs, run_started: rs });
          spans[o.id] = (Array.isArray(o.spans) ? o.spans.filter(function (x) { return x && num(x[1]); }) : []).concat(rs ? [[rs, null]] : []);
        });
      });
      var r = WT.program(items, t), par = N.parents(items.map(function (x) { return x.id; })), kids = N.children(par);
      var memo = {}, lv = {};
      function sp(id) { // spans of a step and every sub-step
        if (memo[id]) return memo[id];
        var a = (spans[id] || []).slice();
        (kids[id] || []).forEach(function (k) { if (k !== id) a = a.concat(sp(k)); });
        return (memo[id] = a);
      }
      Object.keys(run).forEach(function (id) { N.path(id, par).forEach(function (a) { lv[a] = true; }); });
      var tsp = [], tlive = [], pall = [];
      items.forEach(function (x) {
        if (Object.prototype.hasOwnProperty.call(out, "s:" + p.key + "/" + x.id)) return;
        out["s:" + p.key + "/" + x.id] = { secs: r.steps[x.id], wall: WT.wall(sp(x.id), t), live: !!lv[x.id] };
        if (par[x.id]) return;
        (tsp[x.topic] = tsp[x.topic] || []).push.apply(tsp[x.topic], sp(x.id));
        if (lv[x.id]) tlive[x.topic] = true;
        pall.push.apply(pall, sp(x.id));
      });
      (p.phases || []).forEach(function (ph, i) { out["t:" + ph.key] = { secs: r.topics[i] || 0, wall: WT.wall(tsp[i] || [], t), live: !!tlive[i] }; });
      var plive = Object.keys(run).length > 0;
      out["p:" + p.key] = { secs: r.program, wall: WT.wall(pall, t), live: plive };
      bsecs.push(r.program); bspans.push.apply(bspans, pall); blive = blive || plive;
    });
    out.b = { secs: WT.build(bsecs), wall: WT.wall(bspans, t), live: blive };
    return out;
  }
  function wtFill(td, w) { // the "Actual" cell of a tree row: work time, plus the wall-clock span when parallel attempts overlapped
    var WT = window.LoopWorkTime, fmt = w.live ? mss : span, wt = WT ? WT.wallText(w.secs, w.wall, fmt) : "";
    td.setAttribute("data-work", String(w.secs));
    clear(td);
    td.appendChild(el("span", "wt-work", fmt(w.secs)));
    if (wt) td.appendChild(el("span", "muted small wt-wall", wt));
    td.title = "work time" + (w.live ? " (live)" : "") + ": every attempt of this and everything below it, retries included; waits are not work time" +
      (wt ? " · wall clock " + span(w.wall) + ": parallel steps overlapped, so the work time is longer than the clock" : "");
    td.classList.toggle("clock", !!w.live);
  }
  function wtTick(t) { // the 1 s ticker: every live counter (running steps, their parents, topic, phase, build) in one frame
    if (!(TK.wt && TK.wt.length) && !live.progWork && !live.buildWork) return;
    var v = wtCompute(t);
    (TK.wt || []).forEach(function (c) {
      var w = v[c.key];
      if (!w || !c.node.isConnected) return;
      if (c.last !== w.secs + "/" + w.wall) { c.last = w.secs + "/" + w.wall; wtFill(c.node, w); }
    });
    var prog = runningProgram(), pw = prog && v["p:" + prog.key];
    if (live.progWork && pw) live.progWork.node.textContent = "working on steps " + clock(pw.secs) + (window.LoopWorkTime.wallText(pw.secs, pw.wall, clock) ? " · " + window.LoopWorkTime.wallText(pw.secs, pw.wall, clock) : "");
    if (live.buildWork && v.b) live.buildWork.node.textContent = "work time " + clock(v.b.secs) + (window.LoopWorkTime.wallText(v.b.secs, v.b.wall, clock) ? " · " + window.LoopWorkTime.wallText(v.b.secs, v.b.wall, clock) : "");
  }
  function groupState(rows) { // a topic's state from its steps
    var n = rows.length, done = 0, run = false, def = false;
    rows.forEach(function (o) { if (o.state === "done") done++; else if (o.state === "running" || o.state === "finishing") run = true; else if (o.state === "deferred") def = true; });
    if (n && done === n) return ["✓ done", "st-ok sx-done"];
    if (run) return ["▶ running", "st-run sx-run"];
    if (def) return ["⚠ deferred", "st-warn sx-halt"];
    return done ? ["◐ started", ""] : ["○ pending", "st-muted"];
  }
  function pctCell(g, live, key) { // value for treeRow; registers the cell for the 1 s tick when it holds the running step
    var v = { pc: W.workFrac(g) };
    if (live) v.pcLive = { w: g.w - live.item.w, d: g.d - live.item.d, key: key };
    return v;
  }
  function ratioCls(r, higherIsGood) {
    if (!num(r)) return "";
    var good = higherIsGood ? r >= 1 : r <= 1;
    return good ? "st-ok" : "st-warn";
  }
  function cell(tr, cls, text, title) {
    var td = el("td", cls, text); if (title) td.title = title; tr.appendChild(td); return td;
  }
  // One row: name cell (with toggle), state, Time (expected, actual, pace), Tokens (expected, actual, ratio), Models (rung, final, tries)
  function treeRow(tbody, level, key, label, sub, kids, v) {
    var tr = el("tr", "lvl" + level + (v.cls ? " " + v.cls : "") + (v.nest ? " nested" : ""));
    if (v.nest) tr.style.setProperty("--nest", String(v.nest)); // OWNER-UX § 6h: a sub-step's depth under its parent
    var td = el("td", "name");
    var ind = el("span", "ind ind" + level); td.appendChild(ind);
    if (kids) {
      var open = v.open !== undefined ? !!v.open : !!T.open[key] || (filtersOn() && level < 3);
      var b = el("button", "tog" + (v.roll ? " sd-" + v.roll : ""), open ? "▾" : "▸"); b.type = "button";
      b.setAttribute("aria-expanded", open ? "true" : "false");
      var rt = v.roll && window.LoopStepState ? " (" + window.LoopStepState.rollupText(v.roll) + ")" : ""; // § 6l roll-up
      if (v.roll) b.setAttribute("data-state", v.roll);
      b.setAttribute("aria-label", (open ? "Collapse " : "Expand ") + label + rt);
      b.title = (v.forced ? "Kept open: a sub-step runs or waits" : (open ? "Collapse" : "Expand")) + rt;
      b.addEventListener("click", function () { if (v.onToggle) v.onToggle(!open); else T.open[key] = !open; renderTree(); });
      td.appendChild(b);
    }
    if (v.step && v.dot) td.appendChild(stateDot(v.dot, label, function (n) { pickStep(v.step, n, "work"); })); // § 6l; § 6f: the Work tab
    else if (v.step && !kids) {
      var sb = el("button", "tog step-pick", "·"); sb.type = "button";
      sb.setAttribute("aria-label", "Show details of " + label);
      sb.addEventListener("click", function () { pickStep(v.step, sb); });
      td.appendChild(sb);
    }
    if (v.step) { // 4.4 S008: the step id, its row label and its state badge open the Step dialog
      var lb = el("button", "linkish lbl step-open", label); lb.type = "button";
      lb.setAttribute("data-step-key", v.step.key); lb.setAttribute("aria-haspopup", "dialog");
      lb.setAttribute("aria-label", "Open step " + label + (sub ? " — " + sub : ""));
      lb.addEventListener("click", function () { pickStep(v.step, lb); });
      td.appendChild(lb);
    } else td.appendChild(el("span", "lbl", label));
    if (v.prov) td.appendChild(v.prov); // § 23.4: after the step's title, before its time
    if (v.when) { // OWNER-UX § 2: a done step's finish time, a running step's start time; full date in the tooltip
      var wh = el("span", "muted small step-when " + v.when.kind, v.when.text); wh.title = v.when.title;
      td.appendChild(wh);
    }
    if (v.runsIn) { // OWNER-UX § 6h: a sub-step whose line sits in another topic of the file
      var ri = el("span", "chip small runs-in", v.runsIn); ri.title = "This sub-step is listed under another topic in the task file; it is shown under its parent";
      td.appendChild(ri);
    }
    if (sub) td.appendChild(el("span", "muted small sub", sub));
    if (v.rollup) td.appendChild(el("span", "small sub rollup" + (v.rollupCls ? " " + v.rollupCls : ""), v.rollup));
    tr.appendChild(td);
    function col(k, cls, text, title) { return colOn(k) ? cell(tr, cls + " c-" + k, text, title) : null; }
    var stc = col("state", "state " + (v.stateCls || ""), v.state || "");
    if (stc && v.step && v.state) {
      clear(stc);
      var sbg = el("button", "linkish state-open " + (v.stateCls || ""), v.state); sbg.type = "button";
      sbg.setAttribute("aria-haspopup", "dialog"); sbg.setAttribute("aria-label", "Open step " + label + " (" + v.state + ")");
      sbg.addEventListener("click", function () { pickStep(v.step, sbg, "work"); }); // § 6f: the state badge opens the Work tab
      stc.appendChild(sbg);
    }
    var pcc = col("pct", "num pct", v.pc === undefined ? "" : pctFloor(v.pc),
      "completion by time: finished work ÷ the time of every step below, each step counted at max(expected, actual)");
    if (pcc && v.pcLive && TK.pct) TK.pct.cells.push({ node: pcc, w: v.pcLive.w, d: v.pcLive.d });
    col("expected", "num g-time", v.es === undefined ? "" : span(v.es), "expected time");
    var acc = col("actual", "num g-time", v.as === undefined ? "" : span(v.as), "actual time");
    if (acc && v.wt) { wtFill(acc, v.wt); if (v.wt.live) TK.wt.push({ node: acc, key: v.wtKey }); } // OWNER-UX § 6i
    col("pace", "num g-time " + ratioCls(v.pace, true), num(v.pace) ? v.pace.toFixed(2) + "×" : "", "pace = expected ÷ actual");
    col("exptok", "num g-tokens", v.et === undefined ? "" : tok(v.et), "expected tokens");
    col("tokens", "num g-tokens", v.at === undefined ? "" : tok(v.at), "actual tokens");
    col("ratio", "num g-tokens " + ratioCls(v.tr, false), num(v.tr) ? v.tr.toFixed(2) + "×" : "", "actual ÷ expected tokens");
    col("rung", "g-models", v.rung ? rungText(v.rung) : "");
    col("final", "g-models", v.final ? rungText(v.final) : "");
    var tc = col("tries", "num g-models", (v.tries || "") + (v.verify ? " " + v.verify : ""));
    if (tc && v.verify) tc.title = "runner verification per attempt: \u2713 pass, ? unchecked, \u2717 fail, ! error";
    [["reading", "read_secs", "time", span], ["working", "work_secs", "time", span], ["readpct", null, "pct", null],
     ["readtok", "read_tokens", "tokens", tok], ["worktok", "work_tokens", "tokens", tok]].forEach(function (c) {
      var x = W.rwCell(v.rw, c[1], c[2], c[3]);
      col(c[0], "num g-rw", x.text, x.title);
    });
    tbody.appendChild(tr);
    return tr;
  }
  function pickStep(sp, opener, tab) { // opens the Step dialog (OWNER-UX § 6j) at TAB; inside another dialog it stacks (← Back)
    T.sel = sp.key; STEP.opener = opener || null; STEP.openTab = tab || null;
    document.dispatchEvent(new CustomEvent("loopster:step", { detail: sp }));
    renderTree();
  }
  function buildFilters(root) { // OWNER-UX § 6j: text, state, model · effort, topic, only my attention
    var t = S.tree, rungs = {}, phases = {};
    t.programs.forEach(function (p) {
      (p.phases || []).forEach(function (ph) {
        if (ph.name) phases[ph.name] = 1;
        (ph.steps || []).forEach(function (r) {
          var o = rowObj(r); if (o.rung) rungs[o.rung] = 1; if (o.final_rung) rungs[o.final_rung] = 1;
        });
      });
    });
    var LF = window.LoopFilters, pair = function (v) { return [v, v]; };
    return fltBar(root, "tree", [
      ["tq", "Search", "Shows steps whose id or title (or phase or topic name) contains this text; their phase and topic stay visible", "text", "step id, name, phase"],
      ["tstate", "State", "Shows only steps in this state; running includes a step that is finishing, blocked and parked come from the problems list", "select", LF.TREE_STATES.map(pair)],
      ["trung", "Model · effort", "Shows only steps tagged with, or finished on, this model and effort", "select", Object.keys(rungs).sort().map(function (r) { return [r, rungText(r)]; })],
      ["ttopic", "Topic", "Shows only the steps of this topic", "select", Object.keys(phases).sort().map(pair)],
      ["tattn", "only my attention", "Shows only steps that need you: waiting, blocked, parked, deferred, stuck, at a gate or with an environment fault", "check"]
    ], function () { T.limit = 400; renderTree(); });
  }
  function keepTableScroll(root) { return window.LoopView && window.LoopView.keepTableScroll ? window.LoopView.keepTableScroll(root) : function () {}; }
  function renderTree() { // a live re-render keeps the table's scroll under its sticky header (4.5 S009h)
    var back = keepTableScroll(hostEl("tree"));
    try { renderTreeNow(); } finally { back(); }
  }
  function renderTreeNow() {
    var ae = document.activeElement, fx = ae && /^flt-tree-/.test(ae.id || "") ? { id: ae.id, at: ae.selectionStart } : null; // a live re-render keeps the filter's focus
    var root = hostEl("tree"); clear(root); TK.trees = []; TK.pct = null; TK.wt = [];
    root.classList.add("g-programs");
    var t = S.tree;
    depsTop();
    if (!t || !Array.isArray(t.programs)) return;
    if (!T.opened) { // first tree of this platform: open the running program
      T.opened = true;
      t.programs.forEach(function (p) { if (p.state === "active") T.open[p.key] = true; });
      T.open.build = true;
    }
    var head = el("div", "panel-head");
    head.appendChild(el("h2", "panel-title", "Phases, topics and steps"));
    var all = el("div", "tree-acts");
    [["expand phases", true], ["collapse all", false]].forEach(function (a) {
      var b = el("button", "linkish small", a[0]); b.type = "button";
      b.addEventListener("click", function () {
        T.open = { build: true };
        if (a[1]) t.programs.forEach(function (p) { T.open[p.key] = true; });
        renderTree();
      });
      all.appendChild(b);
    });
    colsMenu(all);
    var fb = el("button", "chip fin-open g-steps", "Finished steps (" + finishedCount(t) + ")"); fb.type = "button";
    fb.id = "fin-open"; fb.setAttribute("aria-haspopup", "dialog");
    fb.title = "Every finished step of every phase, sortable (opens a dialog)";
    fb.addEventListener("click", function () { openFinished(); });
    all.appendChild(fb);
    head.appendChild(all); root.appendChild(head);
    T.marks = treeMarks(); T.waits = treeWaits(); T.held = heldNow(); // § 6l: dots and triangles
    var fcount = buildFilters(root), nAll = 0, nShown = 0;
    if (fx && $(fx.id)) { var fn = $(fx.id); fn.focus(); try { if (fx.at !== null && fx.at !== undefined) fn.setSelectionRange(fx.at, fx.at); } catch (e) { /* not text */ } }

    var wrap = el("div", "tablewrap"), table = el("table", "tree"), thead = el("thead"), hr = el("tr");
    var nth = el("th", "", "Name"); nth.scope = "col"; hr.appendChild(nth);
    TREE_COLS.forEach(function (h) {
      if (!colOn(h[0])) return;
      var th = el("th", h[2] + " c-" + h[0], h[1]); th.scope = "col"; if (h[3]) th.title = h[3]; hr.appendChild(th);
    });
    thead.appendChild(hr); table.appendChild(thead);
    var tbody = el("tbody"); table.appendChild(tbody);
    var rendered = 0, cut = 0, fon = filtersOn();
    var showPh = chipOn.phases, showSt = chipOn.steps;

    // build row: all programs
    var bf = { total: 0, done: 0, es: 0, as: 0, et: 0, at: 0 };
    t.programs.forEach(function (p) {
      var f = p.figures || {};
      bf.total += f.steps_total || 0; bf.done += f.steps_done || 0;
      bf.es += f.expected_secs || 0; bf.as += f.actual_secs || 0;
      bf.et += f.expected_tokens || 0; bf.at += f.actual_tokens || 0;
    });
    var bOpen = !!T.open.build || fon, WTV = wtCompute(now()); // OWNER-UX § 6i: one set of work times for every row
    var works = t.programs.map(progWork), bw = W.workSum(works.map(function (x) { return x.sum; }));
    var blive = null;
    works.forEach(function (x) { if (x.live) blive = x.live; });
    if (blive) TK.pct = { cur: blive.cur, est: blive.est, fill: blive.fill, cells: [] };
    var bAct = t.programs.some(function (p) { return p.state === "active"; }), bQd = t.programs.some(function (p) { return p.state === "queued"; });
    var bv = pctCell(bw, blive, "build");
    bv.roll = rollKey([].concat.apply([], t.programs.map(function (p) { // § 6l: the build's triangle over every step
      var d = [];
      (p.phases || []).forEach(function (ph) { (ph.steps || []).forEach(function (r) { d.push(dotState(p, stepObj(p, r))); }); });
      return d;
    })));
    bv.state = bAct ? "▶ active" : bQd ? "○ queued" : "✓ done"; bv.stateCls = keyCls(bv.roll, bAct ? "st-run" : bQd ? "st-muted" : "st-ok");
    bv.es = bf.es; bv.as = bf.as; bv.et = bf.et; bv.at = bf.at; bv.wt = WTV.b; bv.wtKey = "b";
    bv.rw = W.rwMerge(t.programs.map(function (p) { return (p.figures || {}).rw; }));
    treeRow(tbody, 0, "build", "Build" + (t.prefix ? " " + t.prefix : ""), t.programs.length + " phases · " + bf.done + "/" + bf.total + " steps",
      t.programs.length > 0, bv);
    if (bOpen) t.programs.forEach(function (p, pi) {
      var f = p.figures || {};
      // collect matching steps per phase only when filtering (cheap otherwise)
      var phs = nestPhases(p, fon);
      phs.forEach(function (x) { nAll += x.all.length; nShown += x.rows.length; });
      if (fon && !phs.some(function (x) { return x.rows.length; })) return;
      var pOpen = !!T.open[p.key] || fon;
      var st = p.state === "active" ? "▶ active" : p.state === "queued" ? "○ queued" : "✓ archived";
      var pw = works[pi], pv = pctCell(pw.sum, pw.live, p.key), pdots = {};
      phs.forEach(function (x) { x.all.forEach(function (o) { pdots[o.id] = dotState(p, o); }); });
      pv.roll = rollKey(Object.keys(pdots).map(function (k) { return pdots[k]; }));
      pv.state = st; pv.stateCls = keyCls(pv.roll, p.state === "active" ? "st-run" : p.state === "queued" ? "st-muted" : "st-ok");
      pv.es = f.expected_secs; pv.as = f.actual_secs; pv.pace = f.pace; pv.et = f.expected_tokens; pv.at = f.actual_tokens;
      pv.tr = f.token_ratio; pv.cls = "prog"; pv.rw = f.rw; pv.wt = WTV["p:" + p.key]; pv.wtKey = "p:" + p.key;
      var ptr = treeRow(tbody, 1, p.key, "#" + (pi + 1) + " " + (p.slug || p.key), (p.title && p.title !== p.slug ? p.title + " · " : "") +
        (f.steps_done || 0) + "/" + (f.steps_total || 0) + " steps", phs.length > 0, pv);
      depsButton(ptr, p);
      briefButton(ptr, p);
      rendered++;
      if (!pOpen) return;
      phs.forEach(function (x, xi) {
        var ph = x.ph, rows = x.rows;
        if ((fon && !rows.length) || x.moved) return; // x.moved: every step of the topic is shown under a parent elsewhere
        var phOpen = !showPh || !!T.open[ph.key] || fon;
        if (showPh) {
          var g = sumSteps(rows), gs = groupState(x.all); // § 6h: each step counted once, in the topic it is shown in
          var tw = W.workSum(x.all.map(function (o) { return pw.byId[o.id]; }).filter(Boolean)), tl = pw.live && tw.w && x.all.some(function (o) { return pw.byId[o.id] === pw.live.item; }) ? pw.live : null;
          var tv = pctCell(tw, tl, ph.key);
          tv.state = gs[0]; tv.stateCls = gs[1]; tv.es = g.es; tv.as = g.as; tv.pace = g.as ? g.pe / g.as : null;
          tv.et = g.et; tv.at = g.at; tv.tr = g.et && g.at ? g.at / g.et : null; tv.cls = "phase"; tv.wt = WTV["t:" + ph.key]; tv.wtKey = "t:" + ph.key;
          tv.rw = W.rwMerge(rows.map(stepRw));
          tv.roll = rollKey(x.all.map(function (o) { return pdots[o.id]; }));
          tv.stateCls = keyCls(tv.roll, gs[1]); // § 6l: the topic's word in its triangle's colour
          var phr = treeRow(tbody, 2, ph.key, ph.name || "(no topic)", g.done + "/" + g.total + " steps" + (ph.context ? " · " + ph.context : ""),
            showSt && rows.length > 0, tv);
          if (p.state === "active" && phaseId(ph) && (ph.steps || []).some(function (r) { return rowObj(r).state === "pending"; })) {
            rungButton(phr, p.slug, phaseId(ph), phaseId(ph));
          }
          rendered++;
        }
        if (!showSt || !phOpen) return;
        var pbb = p.state === "active" ? pbBadges() : {}, shutAt = -1;
        rows.forEach(function (o) {
          if (shutAt >= 0 && o.nest > shutAt) return; // under a collapsed parent step
          shutAt = -1;
          if (rendered >= T.limit) { cut++; return; }
          rendered++;
          var sp = { key: o.key, program: p.slug, program_key: p.key, step: o.id, state: o.state };
          var cur = runningEntry(o.id);
          var sw = pw.byId[o.id] || W.workOf(o.state, o.est_secs, o.secs), sl = pw.live && pw.live.item === sw ? pw.live : null;
          var nk = o.kids ? nestOpen(o, p) : null;
          if (nk && !nk.open) shutAt = o.nest;
          var sroll = o.kids ? rollKey((o.desc || []).map(function (d) { return d && pdots[d.id]; })) : "";
          var trow = treeRow(tbody, showPh ? 3 : 2, o.key, o.id, o.name, !!o.kids, {
            nest: o.nest, open: nk ? nk.open : undefined, forced: nk && nk.forced, onToggle: nk ? nk.toggle : null,
            dot: pdots[o.id], roll: sroll,
            rollup: nk ? nk.text : "", rollupCls: nk ? keyCls(sroll, nk.cls) : "", runsIn: o.home !== null && o.home !== undefined ? o.runsIn : "",
            step: sp, state: STATE_MARK[o.state] || o.state, stateCls: pdots[o.id] ? keyCls(pdots[o.id].key) : STATE_CLS[o.state] || "",
            pc: W.workFrac(sw), pcLive: sl ? { w: 0, d: 0 } : null,
            es: o.est_secs, as: num(o.secs) ? o.secs : null, pace: num(o.secs) && o.secs > 0 && o.est_secs ? o.est_secs / o.secs : null,
            et: o.est_tokens, at: num(o.tokens) ? o.tokens : null, tr: num(o.tokens) && o.est_tokens ? o.tokens / o.est_tokens : null,
            rung: o.rung, final: o.final_rung, tries: o.attempts, verify: o.verify || "", rw: W.rwMerge([stepRw(o)]),
            when: stepWhen(o.state === "running" && cur && num(cur.started) && !num(o.started) ? { state: o.state, started: cur.started } : o),
            wt: WTV["s:" + p.key + "/" + o.id], wtKey: "s:" + p.key + "/" + o.id,
            prov: o.kids ? null : provBadgeEl(o, o.state),
            cls: "step" + (T.sel === o.key ? " sel" : "") });
          addBadges(trow.firstChild, pbb[o.id]);
          testsBadgeEl(trow.firstChild, o); // OWNER-UX § 6n.1 (4.7 S008c)
          screenBtn(trow.firstChild, sp, o); // § 6f.2 (S009g)
          if (p.state === "active" && o.state === "pending") rungButton(trow, p.slug, o.id, o.id);
          if (p.state === "active" && (o.state === "pending" || o.state === "deferred")) taskButtons(trow, p.slug, o);
        });
      });
    });
    wrap.appendChild(table); root.appendChild(wrap);
    if (!fon) { nAll = 0; t.programs.forEach(function (p) { (p.phases || []).forEach(function (ph) { nAll += (ph.steps || []).length; }); }); nShown = nAll; }
    fcount.textContent = window.LoopFilters.countText(nShown, nAll) + " steps";
    if (fon && !nShown) root.insertBefore(el("p", "muted", "No step matches the filters."), wrap);
    if (cut) {
      var more = el("button", "linkish", cut + " more rows not shown: show " + Math.min(cut, 400) + " more"); more.type = "button";
      more.addEventListener("click", function () { T.limit += 400; renderTree(); });
      root.appendChild(more);
    }
  }

  // ---------- finished steps across all programs (PLAN § 8.5) ----------
  var FIN = { sort: "ended", dir: -1, limit: 200 };
  (function () {
    try { var v = JSON.parse(load(LS_FINSORT) || "null"); if (v && v.sort) { FIN.sort = v.sort; FIN.dir = v.dir === 1 ? 1 : -1; } } catch (e) { /* ignore */ }
  })();
  function finishedCount(t) {
    var iSt = fi("state"), n = 0;
    ((t && t.programs) || []).forEach(function (p) {
      (p.phases || []).forEach(function (ph) { (ph.steps || []).forEach(function (r) { if (r[iSt] === "done" && stepObj(p, r).state !== "finishing") n++; }); });
    });
    return n;
  }
  function openFinished() { // the Finished steps dialog (OWNER-UX § 6j): from the tree header and the Phase/Build dialogs
    var o = finishedSpec(); if (o) window.LoopCardDialog.open(o);
  }
  function finishedSpec() {
    var D = window.LoopCardDialog; if (!D) return null;
    return { key: "finished", dlg: function () { return fltDlg("finished", { dlg: "finished" }); },
      title: function () { return D.title("Finished steps"); },
      stamp: cdlStamp,
      render: function (body) { cdlLiveReset(); renderFinished(body); },
      refocus: function () { return $("fin-open"); } };
  }
  function renderFinished(root) {
    if (!root) {
      if (window.LoopCardDialog && window.LoopCardDialog.key() === "finished") window.LoopCardDialog.refresh();
      if (window.LoopPanel) window.LoopPanel.refresh("finished");
      return;
    }
    var t = S.tree;
    if (!t || !Array.isArray(t.programs)) { note(root, "Loading…"); return; }
    var iSt = fi("state"), rows = [];
    t.programs.forEach(function (p) {
      var par = progParents(p);
      (p.phases || []).forEach(function (ph) {
        (ph.steps || []).forEach(function (r) {
          if (r[iSt] !== "done" || stepObj(p, r).state === "finishing") return; // finished once its worker exits
          var o = rowObj(r); o.prog = p.slug || p.key; o.pkey = p.key; o.phase = ph.name; o.path = stepPath(p, o.id, par);
          o.pace = num(o.secs) && o.secs > 0 && o.est_secs ? o.est_secs / o.secs : null;
          o.how = HOW.data ? HOW.data[o.pkey + "/" + o.id] || null : null; // § 6f.1 (S009c)
          rows.push(o);
        });
      });
    });
    if (!rows.length) { root.appendChild(el("p", "muted", "No finished step yet.")); return; }
    howLoad();
    // OWNER-UX § 6j filters (filters.js finMatch): phase, topic, model · effort, outcome, ended, duration, pace, tokens, text
    var pvOn = provOn();
    var LF = window.LoopFilters, ff = fltGet("finished"), opt = function (k, txt) {
      var m = {}; rows.forEach(function (o) { var v = k(o); if (v) m[v] = 1; });
      return Object.keys(m).sort().map(function (v) { return [v, txt ? txt(v) : v]; });
    };
    var zone = " (times in the zone chosen in the left panel)";
    var fcount = fltBar(root, "finished", [
      ["q", "Search", "Shows steps whose id or title contains this text", "text", "step id or title"],
      ["phase", "Phase", "Shows only the steps of this phase (program)", "select", opt(function (o) { return o.prog; })],
      ["topic", "Topic", "Shows only the steps of this topic", "select", opt(function (o) { return o.phase; })],
      ["rung", "Model · effort", "Shows only steps tagged with, or finished on, this model and effort", "select", opt(function (o) { return o.final_rung || o.rung; }, rungText)],
      ["outcome", "Outcome", "Done first try, retried (more than one attempt) or escalated (finished on a stronger model or effort than tagged)", "select", LF.OUTCOMES],
      ["from", "Ended from", "Shows steps that ended at or after this time" + zone, "date"],
      ["to", "Ended to", "Shows steps that ended at or before this time" + zone, "date"],
      ["dmin", "Min minutes", "Shows steps that took at least this many minutes", "text", "e.g. 5"],
      ["dmax", "Max minutes", "Shows steps that took at most this many minutes", "text", "e.g. 30"],
      ["pace", "Pace", "Faster: took no longer than expected; slower: took longer than expected", "select", [["faster", "faster than expected"], ["slower", "slower than expected"]]],
      ["tmin", "Min tokens", "Shows steps that used at least this many tokens (250k, 1.5M)", "text", "e.g. 250k"],
      ["tmax", "Max tokens", "Shows steps that used at most this many tokens (250k, 1.5M)", "text", "e.g. 3M"],
      ["hlate", "Late", "Shows only steps that took more than 25 % longer than expected (How it went)", "check"],
      ["hretry", "Retried", "Shows only steps that needed more than one attempt (How it went)", "check"],
      ["hup", "Upgraded", "Shows only steps that moved to another model or more effort on a later attempt (How it went)", "check"]
    ].concat(pvOn ? [ // § 23.4: only when badges show
      ["prov", "Provider", "Shows only steps finished by one of the chosen providers (none chosen: any); Ctrl or Shift picks several", "multi", LF.provOptions(rows, provNames())],
      ["provany", "Any attempt", "With a provider chosen: also shows steps with any attempt on it, not only the finishing one", "check"]
    ] : []), function () { FIN.limit = 200; renderFinished(); });
    var all = rows.length;
    var ffx = pvOn ? ff : Object.assign({}, ff, { prov: "", provany: "" }); // hidden badges: prov kept in the link, not applied
    rows = rows.filter(function (o) { return LF.finMatch(o, ffx, S.tz); });
    var WTm = window.LoopWorkTime, fsum = WTm ? rows.reduce(function (a, o) { return a + WTm.stepSecs(o.secs); }, 0) : null; // § 6i: same rule
    fcount.textContent = LF.countText(rows.length, all) + " finished steps, all phases" + (num(fsum) && rows.length ? " · work time " + span(fsum) : "");
    if (num(fsum)) fcount.setAttribute("data-work", String(fsum));
    if (!rows.length) { root.appendChild(el("p", "muted", "No finished step matches the filters.")); return; }
    if (!pvOn && FIN.sort === "provider") FIN.sort = "ended";
    var key = { ended: "ended", duration: "secs", pace: "pace", tokens: "tokens", provider: "provsort" }[FIN.sort] || "ended";
    if (key === "provsort") rows.forEach(function (o) { o.provsort = o.provider ? window.LoopCharts.provInfo(o.provider, provNames()).short.toLowerCase() : null; });
    rows.sort(function (a, b) {
      var x = a[key], y = b[key];
      if (key === "provsort") { if (x === y) return 0; if (x === null) return 1; if (y === null) return -1; return (x < y ? -1 : 1) * FIN.dir; }
      if (!num(x) && !num(y)) return 0;
      if (!num(x)) return 1; if (!num(y)) return -1; // missing values last either way
      return (x - y) * FIN.dir;
    });
    var wrap = el("div", "tablewrap"), table = el("table", "fin"), tr = el("tr");
    function th(label, sortKey, cls) {
      var h = el("th", cls || ""); h.scope = "col";
      if (!sortKey) { h.textContent = label; tr.appendChild(h); return; }
      var b = el("button", "linkish sort", label + (FIN.sort === sortKey ? (FIN.dir < 0 ? " ▼" : " ▲") : "")); b.type = "button";
      h.setAttribute("aria-sort", FIN.sort === sortKey ? (FIN.dir < 0 ? "descending" : "ascending") : "none");
      b.addEventListener("click", function () {
        if (FIN.sort === sortKey) FIN.dir = -FIN.dir; else { FIN.sort = sortKey; FIN.dir = -1; }
        store(LS_FINSORT, JSON.stringify({ sort: FIN.sort, dir: FIN.dir })); renderFinished();
      });
      h.appendChild(b); tr.appendChild(h);
    }
    th("Step"); th("How it went", null, "how-col"); th("Phase"); th("Ended", "ended", "num"); th("Duration", "duration", "num g-time");
    th("Expected", null, "num g-time"); th("Pace", "pace", "num g-time"); th("Tokens", "tokens", "num g-tokens");
    th("Model · effort", null, "g-models");
    if (pvOn) th("Provider", "provider", "prov-col");
    var thead = el("thead"); thead.appendChild(tr); table.appendChild(thead);
    var tbody = el("tbody");
    rows.slice(0, FIN.limit).forEach(function (o) {
      var r = el("tr", T.sel === o.pkey + "/" + o.id ? "sel" : "");
      var td = el("td", "name"), b = el("button", "linkish step-path", o.path || o.id); b.type = "button"; // § 6h: the path of a sub-step
      b.title = o.name || "";
      b.setAttribute("aria-haspopup", "dialog");
      var fsp = { key: o.pkey + "/" + o.id, program: o.prog, program_key: o.pkey, step: o.id, state: "done" };
      b.addEventListener("click", function () { pickStep(fsp); });
      if (window.LoopStepState) td.appendChild(stateDot(window.LoopStepState.stepState({ state: "done" }), o.id, function (n) { pickStep(fsp, n, "work"); })); // § 6l, § 6f
      td.appendChild(b); screenBtn(td, fsp, o); td.appendChild(el("span", "muted small sub", o.name || "")); r.appendChild(td);
      r.appendChild(howTd(o.how, fsp)); // § 6f.1 (S009c), next to the step so it shows without scrolling
      cell(r, "", o.prog, o.phase || "");
      cell(r, "num", num(o.ended) ? at(o.ended) : "–");
      cell(r, "num g-time", num(o.secs) ? span(o.secs) : "–");
      cell(r, "num g-time", span(o.est_secs));
      cell(r, "num g-time " + ratioCls(o.pace, true), num(o.pace) ? o.pace.toFixed(2) + "× " + (o.pace >= 1 ? "▲" : "▼") : "–");
      cell(r, "num g-tokens", tok(o.tokens));
      cell(r, "g-models", tierRungText(o.tier, o.final_rung || o.rung));
      if (pvOn) { var pc = el("td", "prov-col"), pb = provBadgeEl(o, "done"); if (pb) pc.appendChild(pb); else pc.textContent = "–"; r.appendChild(pc); }
      tbody.appendChild(r);
    });
    table.appendChild(tbody); wrap.appendChild(table); root.appendChild(wrap);
    if (rows.length > FIN.limit) {
      var more = el("button", "linkish", "show " + Math.min(200, rows.length - FIN.limit) + " more of " + (rows.length - FIN.limit)); more.type = "button";
      more.addEventListener("click", function () { FIN.limit += 200; renderFinished(); });
      root.appendChild(more);
    }
  }
  document.addEventListener("loopster:tree", function () { renderTree(); });

  // ---------- "How it went" (OWNER-UX § 6f.1, 4.5 S009c): the Finished steps cell and the Step dialog tab ----------
  // /api/step-reports answers without a token (verdict, reasons, marks: never a command); it is fetched again when
  // the tree's version changes. The tab's /api/step-report carries the command lists only for a view.work token.
  var HOW = { pid: null, ver: null, data: null, busy: false };
  function howLoad() {
    var pid = S.pid, ver = S.tree && S.tree.version;
    if (!pid || HOW.busy || (HOW.pid === pid && HOW.ver === ver)) return;
    HOW.busy = true;
    api("/api/step-reports?p=" + encodeURIComponent(pid)).then(function (d) {
      HOW.busy = false;
      if (S.pid !== pid) return;
      HOW.pid = pid; HOW.ver = ver; HOW.data = (d && d.reports) || {};
      renderFinished();
    }, function () { HOW.busy = false; HOW.pid = pid; HOW.ver = ver; HOW.data = HOW.data || {}; });
  }
  function howChip(c) {
    var w = el("span", "how-chip " + c.cls, c.chip);
    return w;
  }
  function howMarks(parent, c) {
    c.marks.forEach(function (m) { var x = el("span", "how-mark how-m-" + m.key, m.sym); x.title = m.label; x.setAttribute("aria-label", m.label); parent.appendChild(x); });
  }
  function howTd(s, fsp) { // the table cell: chip, marks, the top reason in one line; the full text in the tooltip
    var LD = window.LoopCardDialog, c = LD.howCell(s), td = el("td", "how-col");
    if (!s) { td.appendChild(el("span", "muted", HOW.data ? "–" : "…")); return td; }
    var b = el("button", "linkish how-open"); b.type = "button"; b.title = c.tip;
    b.setAttribute("aria-haspopup", "dialog"); b.setAttribute("aria-label", "How " + fsp.step + " went: " + c.tip.replace(/\n- /g, "; "));
    b.appendChild(howChip(c)); howMarks(b, c);
    if (c.top) b.appendChild(el("span", "how-top small", c.top));
    b.addEventListener("click", function () { pickStep(fsp, b, "how"); });
    td.appendChild(b); return td;
  }
  var HW = { key: null, data: null, err: null, seq: 0 };
  function hwReset() { HW = { key: null, data: null, err: null, seq: HW.seq + 1 }; }
  document.addEventListener("loopster:token", function () { hwReset(); }); // locked or unlocked: ask again
  function stepHowTab(pane, pk, redo) {
    var LD = window.LoopCardDialog, key = stepKey(pk) + (wkOpen() ? "#u" : "#l");
    if (HW.key !== key) {
      hwReset(); HW.key = key; var seq = HW.seq;
      var q = "/api/step-report?" + wkQuery(pk);
      (wkOpen() ? tokenFetch(q) : api(q).then(function (d) { return { ok: true, data: d }; }, function (e) { return { ok: false, data: { error: e.message } }; }))
        .then(function (r) {
          if (seq !== HW.seq) return;
          if (r.ok) HW.data = r.data; else HW.err = (r.data && r.data.error) || "HTTP " + r.status;
          redo();
        });
    }
    if (HW.err) { pane.appendChild(el("p", "st-bad", "Report unavailable: " + HW.err)); return; }
    var r = HW.data;
    if (!r) { note(pane, "Loading…"); return; }
    var v = r.verdict || {}, c = LD.howCell({ verdict: v.kind, text: v.text, top: r.top, reasons: [],
      retried: (r.attempts || []).length > 1, upgraded: (r.attempts || []).some(function (a) { return /→/.test(a.changed || ""); }),
      waited: !!(r.waits || []).length, fault: (r.reasons || []).some(function (x) { return x.cause === "env_fault"; }) });
    var head = el("p", "how-verdict"); head.appendChild(howChip(c)); howMarks(head, c);
    head.appendChild(el("span", "muted", " " + (num(v.actual_secs) ? span(v.actual_secs) + " of work" : "") +
      (num(v.expected_secs) ? " · " + span(v.expected_secs) + " expected" : "") +
      (num(v.tokens) ? " · " + tok(v.tokens) + " tokens" + (num(v.expected_tokens) ? " of " + tok(v.expected_tokens) + " expected" : "") : "")));
    pane.appendChild(head);
    pane.appendChild(el("h3", "det-sub", "Where the time went"));
    var segs = LD.howBar(r.time, r.not_counted_secs);
    if (segs.length) {
      var bar = el("div", "how-bar"); bar.setAttribute("role", "img");
      bar.setAttribute("aria-label", segs.map(function (x) { return x.label + " " + span(x.secs); }).join(", "));
      var leg = el("ul", "how-legend");
      segs.forEach(function (x) {
        var seg = el("span", "how-seg how-k-" + x.key); seg.style.width = x.pct.toFixed(2) + "%"; seg.title = x.label + ": " + span(x.secs); bar.appendChild(seg);
        var li = el("li"); li.appendChild(el("span", "how-sw how-k-" + x.key)); li.appendChild(document.createTextNode(x.label + " " + span(x.secs))); leg.appendChild(li);
      });
      pane.appendChild(bar); pane.appendChild(leg);
    }
    if (!r.time) note(pane, "No activity stream was kept for this step, so the split by kind is not known.");
    pane.appendChild(el("h3", "det-sub", "Why"));
    if ((r.reasons || []).length) {
      var ul = el("ul", "queue-lines how-reasons");
      r.reasons.forEach(function (x) { ul.appendChild(el("li", null, String(x.text || ""))); });
      pane.appendChild(ul);
    } else note(pane, v.kind === "late" ? "No single cause shows." : "Nothing held it up.");
    var atts = LD.howAttempts(r, span);
    if (atts.length) { pane.appendChild(el("h3", "det-sub", "Attempts")); grid(pane, ["#", "Model · effort", "Outcome", "Time", "Why", "What changed"], atts, ["num", "g-models", "", "num g-time", "", ""]); }
    if ((r.waits || []).length) {
      pane.appendChild(el("h3", "det-sub", "Not counted as work"));
      var wl = el("ul", "queue-lines how-waits");
      r.waits.forEach(function (w) { wl.appendChild(el("li", null, span(w.secs) + " waiting (" + String(w.kind || "").replace(/_/g, " ") + (w.launches ? ", " + w.launches + " failed launches" : "") + ")")); });
      pane.appendChild(wl);
    }
    var wk = r.worker || {};
    [["delays", "Delays (the worker's words)"], ["issues", "Issues (the worker's words)"]].forEach(function (x) {
      if (!(wk[x[0]] || []).length) return;
      pane.appendChild(el("h3", "det-sub", x[1]));
      var l = el("ul", "queue-lines how-" + x[0]);
      wk[x[0]].forEach(function (t) { l.appendChild(el("li", null, String(t))); });
      pane.appendChild(l);
    });
    if ((r.good_to_know || []).length) {
      pane.appendChild(el("h3", "det-sub", "Good to know"));
      var gl = el("ul", "queue-lines how-good");
      r.good_to_know.forEach(function (g) { gl.appendChild(el("li", null, String(g.kind || "").replace(/_/g, " ") + ": " + String(g.text || ""))); });
      pane.appendChild(gl);
    }
    var lists = LD.howLists(r, span);
    if (lists.locked) pane.appendChild(el("p", "work-unlock how-unlock", "Unlock with the write token to see the commands (the longest calls and the repeated commands)" + (readOnly() ? " (this server is read-only)" : "") + "."));
    [["repeats", "Repeated commands"], ["longest", "Longest calls"]].forEach(function (x) {
      if (!lists[x[0]].length) return;
      pane.appendChild(el("h3", "det-sub", x[1]));
      var l = el("ul", "queue-lines how-" + x[0]);
      lists[x[0]].forEach(function (t) { l.appendChild(el("li", "mono", t)); });
      pane.appendChild(l);
    });
    (r.notes || []).forEach(function (n) { note(pane, n); });
  }

  // ---------- details panels: every status.py figure + dashboard tokens panel (PLAN § 8) ----------
  var DET = { allDone: true }; // the dialog shows every done step (the tile's body is hidden on the page)
  function money(c) { return num(c) ? "$" + c.toFixed(2) : "n/a"; }
  function ratioX(r) { return num(r) ? r.toFixed(2) + "×" : "–"; }
  function rungsText(list) { return Array.isArray(list) && list.length ? list.map(rungText).join(" → ") : "–"; }
  function merged() { // tree.status (slow keys) + snapshot (live keys); the build's program rows come from the tree
    var t = (S.tree && S.tree.status) || {}, s = S.snap || {}, d = {}, k;
    for (k in t) d[k] = t[k];
    for (k in s) d[k] = s[k];
    if (t.build && s.build) { d.build = {}; for (k in t.build) d.build[k] = t.build[k]; for (k in s.build) d.build[k] = s.build[k]; }
    return d;
  }
  // 4.4 S008 (OWNER-UX § 6j): each Details panel is a compact summary tile that opens its card dialog; the full
  // tables are built into the tile's hidden body, which the dialog shows (cdlClone / cdlPanel).
  function panel(root, id, title, cls) {
    var tiles = root.querySelector(".det-tiles");
    if (!tiles) { tiles = el("div", "det-tiles"); root.appendChild(tiles); }
    var tile = el("div", "card det-tile " + (cls || ""));
    tile.appendChild(el("div", "card-title", title));
    tile.appendChild(el("div", "card-line det-tile-sum", ""));
    var body = el("div", "det-body"); body.hidden = true; tile.appendChild(body);
    cdlCard(tile, "det-" + id, title);
    tiles.appendChild(tile); return body;
  }
  function detSummaries(root) { // the tile's one line: the first figure of its first table, else its first note
    Array.prototype.forEach.call(root.querySelectorAll(".det-tile"), function (t) {
      var sum = t.querySelector(".det-tile-sum"), b = t.querySelector(".det-body"), txt = "";
      var r = b && b.querySelector("tbody tr");
      if (r) {
        var c = Array.prototype.map.call(r.children, function (x) { return (x.textContent || "").trim(); }).filter(Boolean);
        txt = b.querySelector("thead th") && b.querySelector("thead th").textContent === "Figure" ? c.join(": ") : c.join(" · ");
      } else { var n = b && b.querySelector("p"); txt = n ? (n.textContent || "").trim() : ""; }
      sum.textContent = txt || "–"; sum.title = txt;
    });
  }
  function grid(parent, heads, rows, colCls) { // heads: labels; rows: arrays of text; colCls: per-column class
    var wrap = el("div", "tablewrap"), table = el("table", "fin det-table"), thead = el("thead"), tr = el("tr");
    heads.forEach(function (h, i) { var th = el("th", (colCls && colCls[i]) || "", h); th.scope = "col"; tr.appendChild(th); });
    thead.appendChild(tr); table.appendChild(thead);
    var tbody = el("tbody");
    rows.forEach(function (r) {
      var row = el("tr");
      r.forEach(function (v, i) { row.appendChild(el("td", (colCls && colCls[i]) || "", v === null || v === undefined ? "–" : String(v))); });
      tbody.appendChild(row);
    });
    table.appendChild(tbody); wrap.appendChild(table); parent.appendChild(wrap);
  }
  function kv(parent, rows) { grid(parent, ["Figure", "Value"], rows.filter(Boolean), ["", "num"]); }
  function note(parent, text) { parent.appendChild(el("p", "muted small", text)); }
  function avgRows(list, label) {
    return (list || []).map(function (a) {
      return [label(a), a.n, span(a.mean_secs), span(a.mean_est_secs), span(a.median_secs), span(a.median_est_secs),
        ratioX(a.ratio) + (paceWord(a.ratio) ? " (" + paceWord(a.ratio) + ")" : ""), a.untracked || 0];
    });
  }
  var AVG_HEADS = ["", "Steps", "Mean actual", "Mean expected", "Median actual", "Median expected", "Pace", "No metrics"];
  var AVG_CLS = ["", "num", "num g-time", "num g-time", "num g-time", "num g-time", "num g-time", "num"];

  // ---------- per-panel charts (S016; CHARTS § 3 charts 12–17 and 24, § 8.3) ----------
  // Each panel: one chartCard first, the panel's tables and notes behind its "numbers" toggle
  // (loopster.numbers.<panel id>). Charts are destroyed before every details re-render.
  var DETC = { charts: [], cards: [] };
  function detDestroy() {
    DETC.charts.forEach(function (h) { try { h.destroy(); } catch (e) { /* already gone */ } });
    DETC.cards.forEach(function (c) { try { c.destroy(); } catch (e) { /* already gone */ } });
    DETC.charts = []; DETC.cards = []; TK.bul = null;
  }
  function detBox(card, title) { // one chart of a panel's card body, with its own small heading
    var box = el("div", "det-chart");
    if (title) box.appendChild(el("p", "det-chart-title", title));
    card.body.appendChild(box); return box;
  }
  // 4.4 S001 (OWNER-UX § 3): a panel's chart is drawn in its group of the Charts panel (slot "det-<id>");
  // the panel keeps its text and tables and links to the chart ("See chart ↑").
  function detCard(p, id, title, sub, make, ex) { // make(card, LC) → chart handle(s), or a string = empty reason
    var LC = window.LoopCharts, cg = cgMount(), slot = cg && cg.slots["det-" + id];
    if (!LC || !slot) return;
    var card = LC.chartCard(slot, { id: id, title: title, subtitle: sub, name: title });
    DETC.cards.push(card);
    if (ex) exAttach(card, "det-" + id, ex.data, ex.view);
    card.el.classList.add("det-card");
    card.body.classList.add("det-charts");
    seeChart(p, card.el, title, LC.chartSlotChip("det-" + id));
    try {
      var r = make(card, LC);
      if (typeof r === "string") card.empty(r);
      else (Array.isArray(r) ? r : [r]).forEach(function (h) { if (h) DETC.charts.push(h); });
    } catch (e) { card.error(e.message); }
  }
  // 4.4 S003 (OWNER-UX § 4): each chart's caption, "How to read" and "Right now" (explain.js, keyed by its slot).
  // ex = {data() → what the chart shows, view: {scope, zoom, ...} or a function returning it}; the rest of the view
  // (project, zone, clock, chips that are off, now) is read here at render time, the level from the View menu.
  function exView(o) {
    var p = (S.platforms || []).filter(function (x) { return x.id === S.pid; })[0], LV = window.LoopView;
    var v = { project: p ? p.name : S.pid || "", scope: { level: "build" }, zoom: null, series: null, tz: S.tz,
      clock: LV && LV.clock ? LV.clock() : "24", hidden: CHIPS.filter(function (k) { return !chipOn[k]; }), now: now() };
    Object.keys(o || {}).forEach(function (k) { v[k] = o[k]; });
    return v;
  }
  function exAttach(card, slot, data, view) {
    var LE = window.LoopExplain;
    if (!LE || !card || !data) return null;
    return LE.attach(card, slot, function () { return { view: exView(typeof view === "function" ? view() : view), data: data() }; });
  }
  function exPhase() { // the scope of the charts about the running phase
    var run = S.tree && S.tree.aggregates && S.tree.aggregates.running;
    return run && run.slug ? { scope: { level: "phase", name: run.slug } } : null;
  }
  function seeChart(p, target, title, chip) { // the link from a Details panel to its chart in the Charts panel
    var b = el("button", "linkish see-chart" + (chip ? " g-" + chip : ""), "See chart ↑"); b.type = "button";
    b.setAttribute("aria-label", "See the " + title + " chart in the Charts panel");
    b.addEventListener("click", function () {
      if (target.scrollIntoView) target.scrollIntoView({ block: "start" });
      if (!target.hasAttribute("tabindex")) target.tabIndex = -1;
      if (target.focus) target.focus({ preventScroll: true });
    });
    p.insertBefore(b, p.children[1] || null); // right after the summary
    return b;
  }
  function detSer() { return (S.tree && S.tree.aggregates && S.tree.aggregates.series) || {}; }
  function detPickKey(key) { // step_scatter key "<program key>/<step id>" → the step's details
    var i = String(key || "").lastIndexOf("/"); if (i < 0) return;
    var pk = key.slice(0, i), prog = ((S.tree && S.tree.programs) || []).filter(function (x) { return x.key === pk; })[0];
    pickStep({ key: key, program: prog ? prog.slug : pk, program_key: pk, step: key.slice(i + 1), state: "done" });
  }
  function chartsDone(p) { // charts 12 + 13: actual vs expected per step (log-log) and the duration histogram per rung
    detCard(p, "done", "Done steps: time", "Actual vs expected per step and the spread of step durations, build-wide", function (card, LC) {
      var ser = detSer(), pts = (ser.step_scatter || []).filter(function (x) { return x.secs > 0 && x.est_secs > 0; });
      var hist = ser.duration_hist || {}, hr = hist.rungs || {}, ladder = Object.keys(hr);
      if (!pts.length && !ladder.length) return "No finished steps with metrics yet.";
      card.ready();
      var over = pts.filter(function (x) { return x.secs > x.est_secs; }).length, out = [];
      if (pts.length) out.push(LC.scatter(detBox(card, "Actual vs expected per step"), pts.map(function (x) {
        return { x: x.est_secs, y: x.secs, rung: x.rung, label: x.id, key: x.key };
      }), { log: true, diagonal: true, fmtX: span, fmtY: span, xTitle: "Expected time", yTitle: "Actual time",
        label: "Actual versus expected time of " + pts.length + " done steps; " + over + " took longer than expected",
        onClick: function (d) { if (d && d.point && d.point.src) detPickKey(d.point.src.key); } }));
      if (ladder.length && (hist.edges || []).length) {
        ladder.sort(function (a, b) { return LC.rungSlot(a) - LC.rungSlot(b) || (a < b ? -1 : 1); });
        out.push(LC.histogram(detBox(card, "Step durations per model · effort"), {
          edges: hist.edges, groups: ladder.map(function (k) { return { key: k, name: rungText(k), slot: LC.rungSlot(k), counts: hr[k] }; })
        }, { xTitle: "Minutes", yTitle: "Steps", label: "Histogram of done step durations in minutes, " + ladder.length + " rungs" }));
      }
      return out;
    }, { data: function () { return { points: detSer().step_scatter || [] }; } });
  }
  function chartsRungs(p, rungs) { // chart 14: time, tokens and cost per rung, each on its own small axis
    detCard(p, "rungs", "Done by model · effort", "Time, tokens and cost-equivalent per rung", function (card, LC) {
      var keys = Object.keys(rungs).filter(function (k) { var g = rungs[k]; return g.attempts || g.secs || g.tokens; });
      if (!keys.length) return "No attempts with metrics yet.";
      card.ready();
      return [["Time", "secs", span], ["Tokens", "tokens", tok], ["Cost-equivalent", "cost", money]].map(function (m, i) {
        return LC.bar(detBox(card, m[0]), keys.map(function (k) { return { key: k, label: rungText(k), values: [rungs[k][m[1]] || 0] }; }), {
          horizontal: true, series: [{ key: m[1], name: m[0], slot: i + 1 }], fmt: m[2], fmtTick: m[2],
          label: m[0] + " per model · effort, " + keys.length + " rungs" });
      });
    }, { data: function () { return { rows: Object.keys(rungs || {}).map(function (k) { var g = rungs[k] || {}; return { rung: k, attempts: g.attempts, secs: g.secs, tokens: g.tokens, cost: g.cost }; }) }; } });
  }
  // ---------- Providers, Models and People panels (FEATURES § 19.3, 4.8 S013) ----------
  // Each panel: the Overview's table for this project (overview.js LoopOverview: same columns, tooltips, sorting;
  // sticky headers from .tablewrap) and a chart in the Models group: tokens and cost over time stacked by the
  // panel's key, and attempts by outcome per row. Rows: the snapshot's all-history rows under the default filters,
  // else /api/overview?project=<id>&server=local (one aggregate with the Overview page), which also gives the series.
  var COST_TIP = "list-price equivalent: what these tokens cost at the provider's public prices; a subscription is not billed this way";
  var PG_KINDS = [["providers", "Providers", "provider", "🏢"], ["models", "Models", "model", "🤖"], ["people", "People", "person", "👤"]];
  var PG = { sort: {}, ov: null, key: null, want: null, err: null };
  function pgF() { var LF = window.LoopFilters; return LF && LF.pgFilters ? LF.pgFilters(location.search) : { range: "all", provider: "all" }; }
  function pgFetch(f) { // the ranged answer for the current project and filters; re-asked when the tree changes
    var LF = window.LoopFilters; if (!LF || !LF.pgQuery || !S.pid) return;
    var url = LF.pgQuery(S.pid, f), key = url + "#" + ((S.snap && S.snap.tree_version) || "");
    if (key === PG.key || key === PG.want) return;
    PG.want = key;
    api(url).then(function (d) {
      if (PG.want !== key) return;
      PG.ov = d; PG.key = key; PG.want = null; PG.err = null; renderDetails();
    }).catch(function (e) { if (PG.want === key) { PG.want = null; PG.key = key; PG.err = e.message; renderDetails(); } });
  }
  function pgData(f) { // {rows by kind, series} for the filters, or null while the ranged answer is on its way
    var LF = window.LoopFilters, ok = PG.ov && PG.key && PG.key.indexOf(LF.pgQuery(S.pid, f) + "#") === 0;
    if (LF.pgDefault(f)) return { rows: S.snap || {}, ov: ok ? PG.ov : null };
    return ok ? { rows: PG.ov, ov: PG.ov } : null;
  }
  function pgSetFilter(key, value) {
    var LF = window.LoopFilters;
    try { history.replaceState(null, "", location.pathname + LF.pgSet(location.search, key, value) + location.hash); } catch (e) { /* not kept */ }
    renderDetails();
  }
  function pgFilterBar(p, f) {
    var LF = window.LoopFilters, bar = el("div", "ov-filters pg-filters");
    var add = function (label, key, opts, value) {
      var lab = el("label", "ovf"); lab.appendChild(el("span", "muted small", label + " "));
      var sel = el("select"); sel.setAttribute("aria-label", label);
      opts.forEach(function (o) { var op = el("option", null, o.label); op.value = o.value; sel.appendChild(op); });
      sel.value = value; sel.addEventListener("change", function () { pgSetFilter(key, sel.value); });
      lab.appendChild(sel); bar.appendChild(lab);
    };
    var ranges = LF.OV_RANGES.slice();
    if (f.range === "custom") ranges.push({ value: "custom", label: LF.ovRangeText(f) });
    add("Range", "range", ranges, f.range);
    var provs = [{ value: "all", label: "all providers" }];
    ((S.snap && S.snap.providers) || []).forEach(function (r) { if (r && r.provider) provs.push({ value: r.provider, label: r.name || r.provider }); });
    if (f.provider !== "all" && !provs.some(function (o) { return o.value === f.provider; })) provs.push({ value: f.provider, label: f.provider });
    add("Provider", "provider", provs, f.provider);
    p.appendChild(bar);
  }
  function pgTable(p, kind, rows) {
    var LO = window.LoopOverview, sort = PG.sort[kind] || LO.DEFAULT_SORT, cols = LO.columns(kind);
    var wrap = el("div", "tablewrap"), table = el("table", "fin det-table ov-table"), tr = el("tr");
    table.setAttribute("aria-label", LO.TABLES[kind].title);
    cols.forEach(function (c) {
      var h = el("th", c.num ? "num" : ""); h.scope = "col"; h.title = c.key === "cost" ? c.tip + " (" + COST_TIP + ")" : c.tip;
      h.setAttribute("aria-sort", sort.key === c.key ? (sort.dir < 0 ? "descending" : "ascending") : "none");
      var b = el("button", "linkish sort", c.label + (sort.key === c.key ? (sort.dir < 0 ? " ▼" : " ▲") : "")); b.type = "button";
      b.setAttribute("aria-label", c.label + ": sort by this column. " + c.tip);
      b.addEventListener("click", function () { PG.sort[kind] = LO.nextSort(sort, c.key); renderDetails(); });
      h.appendChild(b); tr.appendChild(h);
    });
    var thead = el("thead"); thead.appendChild(tr); table.appendChild(thead);
    var tbody = el("tbody");
    LO.sortRows(kind, rows, sort).forEach(function (r) {
      var row = el("tr");
      LO.rowCells(kind, r).forEach(function (x, i) {
        var td = el("td", (cols[i] && cols[i].num ? "num" : "") + (x.text === "n/a" ? " muted" : ""), x.text);
        if (x.title) td.title = x.title;
        row.appendChild(td);
      });
      tbody.appendChild(row);
    });
    table.appendChild(tbody); wrap.appendChild(table); p.appendChild(wrap);
  }
  function pgOutcomes(kind, rows) { // attempts by outcome per row: finished, failed (counted, not finished), not counted
    var LO = window.LoopOverview;
    return (rows || []).filter(function (r) { return r && num(r.attempts) && r.attempts > 0; }).slice(0, 12).map(function (r) {
      var fin = r.finished || 0, cnt = r.counted || 0;
      return { key: LO.rowCells(kind, r)[0].text, label: LO.rowCells(kind, r)[0].text,
        values: [fin, Math.max(0, cnt - fin), Math.max(0, r.attempts - cnt)] };
    });
  }
  function pgBody(p, kind) { // the filter bar and the table (Details tile, its dialog and a pinned section)
    var LO = window.LoopOverview, LF = window.LoopFilters, f = pgF(), dat = pgData(f);
    pgFetch(f);
    pgFilterBar(p, f);
    var rows = dat && Array.isArray(dat.rows[kind]) ? dat.rows[kind] : null;
    if (!dat) note(p, PG.err ? "Data for the filters: " + PG.err : "Loading…");
    else if (!rows || !rows.length) note(p, LF.pgDefault(f) ? "No attempts with metrics yet." : LO.emptyText(f));
    else pgTable(p, kind, rows);
    return { f: f, dat: dat, rows: rows };
  }
  // The dialog draws the panel live: a copy of the tile would lose the filters' values and handlers and the
  // sort buttons (4.8 S015).
  PG_KINDS.forEach(function (k) {
    CDL.renderers["det-" + k[0]] = function (body) {
      if (!window.LoopOverview || !window.LoopFilters || !window.LoopFilters.pgFilters) { cdlClone(body, "det-" + k[0]); return; }
      pgBody(body, k[0]);
    };
  });
  function pgPanel(p, k) {
    var id = k[0], kind = k[0], by = k[2], LO = window.LoopOverview, LF = window.LoopFilters;
    if (!LO || !LO.rowCells || !LF || !LF.pgFilters) { note(p, "The table helpers are not loaded."); return; }
    var pb = pgBody(p, kind), dat = pb.dat, rows = pb.rows;
    var ov = dat && dat.ov, ser = ov && ov.series && typeof ov.series === "object" ? ov.series : null;
    var unit = ov && ov.range && ov.range.bucket === "hour" ? "hour" : "day";
    var tz = ser ? LO.bucketZone(ser, unit, ov.zone && num(ov.zone.offset_min) ? ov.zone.offset_min : 0) : 0;
    var clock = (function () { try { return String(window.LoopView.get().clock || "24"); } catch (e) { return "24"; } })();
    var title = k[1] + (kind === "models" ? " (provider · model · effort)" : "");
    detCard(p, id, title, "Tokens and cost " + (unit === "hour" ? "per hour" : "per day") + " by " + (kind === "models" ? "model" : by) + ", and attempts by outcome", function (card, LC) {
      if (!rows || !rows.length) return dat ? "No attempts in the range yet." : "Loading…";
      card.ready();
      var out = [], slots = ser ? LO.slotMap(ser, by) : {};
      if (ser) ["tokens", "cost"].forEach(function (field) {
        var sd = LO.stackData(ser, by, field);
        if (!sd.series.length) return;
        out.push(LC.bar(detBox(card, field === "tokens" ? "Tokens over time" : "Cost over time"), LO.barRows(sd, unit, tz, clock), {
          stacked: true, labels: false, height: 200, catTick: function (r) { return LO.tickLabel(r.t, unit, tz, clock); },
          series: sd.series.map(function (s) { return { key: s.name, name: s.name, slot: slots[s.name] || "other" }; }),
          fmt: field === "cost" ? LC.fmtCost : LC.fmtTokens, yTitle: field === "cost" ? "Cost (USD)" : "Tokens",
          label: (field === "cost" ? "Cost" : "Tokens") + " " + (unit === "hour" ? "per hour" : "per day") + " by " + by + ", " + sd.series.length + " series" }));
      });
      var oc = pgOutcomes(kind, rows);
      out.push(LC.bar(detBox(card, "Attempts by outcome"), oc, { horizontal: true, stacked: true, fmt: LC.fmtCount,
        series: [{ key: "finished", name: "finished", slot: 1 }, { key: "failed", name: "failed", slot: 2 }, { key: "other", name: "not counted", slot: "other" }],
        label: "Attempts by outcome per " + (kind === "models" ? "model" : by) + ", " + oc.length + " rows" }));
      return out;
    }, { data: function () {
      var sd = ser ? LO.stackData(ser, by, "tokens") : { buckets: [], series: [] };
      return { by: by, unit: unit, tz: tz, buckets: sd.buckets, series: sd.series,
        rows: (rows || []).map(function (r) { return { name: LO.rowCells(kind, r)[0].text, attempts: r.attempts, finished: r.finished, counted: r.counted }; }) };
    } });
  }
  function curSecs(c, t) { return (c.prior_secs || 0) + Math.max(0, t - c.started); } // prior attempts count
  function curItems(c, t) { // chart 15: elapsed vs expected time, tokens so far vs expected; ranges 100 % and 150 %
    var e = c.est_secs, k = c.est_tokens;
    return [
      { label: "Actual time", value: num(c.started) ? curSecs(c, t) : c.elapsed, expected: num(e) && e > 0 ? e : null,
        ranges: num(e) && e > 0 ? [e, 1.5 * e] : [], fmt: mss, note: "so far" + (c.prior_secs ? ", incl. earlier attempts" : "") },
      { label: "Tokens", value: num(c.tokens_so_far) ? c.tokens_so_far : 0, expected: num(k) && k > 0 ? k : null,
        ranges: num(k) && k > 0 ? [k, 1.5 * k] : [], fmt: tok, note: "so far" }
    ];
  }
  function chartsCurrent(p, c, d) {
    detCard(p, "current", "Current step", c ? c.id + " — actual time and tokens so far against expected" : "", function (card, LC) {
      if (!c) return "No step is running" + (d.wait ? " (waiting: " + d.wait + ")" : "") + ".";
      card.ready();
      var h = LC.bullet(card.body, curItems(c, now()), { label: "Current step " + c.id + ": actual time and tokens so far against expected" });
      if (num(c.started)) TK.bul = { chart: h, c: c };
      return h;
    }, { data: function () {
      return c ? { id: c.id, secs: num(c.started) ? curSecs(c, now()) : c.elapsed, est_secs: c.est_secs, tokens: c.tokens_so_far, est_tokens: c.est_tokens } : { wait: d.wait };
    } });
  }
  function chartsRemaining(p, d, r) { // charts 16 + 17: remaining work per rung, projected-finish timeline
    detCard(p, "remaining", "Remaining work", "Expected work left per rung, and when each phase finishes at the build's pace", function (card, LC) {
      var br = r.by_rung || {}, b = d.build || {}, out = [];
      var keys = Object.keys(br).filter(function (k) { return br[k].steps || br[k].expected_secs || br[k].expected_tokens; });
      if (!r.steps && !keys.length) return "Nothing left: every step is done.";
      card.ready();
      if (keys.length) out.push(LC.bar(detBox(card, "Remaining work per model · effort"), [
        { key: "time", label: "Expected time", values: keys.map(function (k) { return br[k].expected_secs || 0; }) },
        { key: "tokens", label: "Expected tokens", values: keys.map(function (k) { return br[k].expected_tokens || 0; }) }
      ], { stacked: true, normalize: true, horizontal: true, label: "Remaining expected time and tokens by rung, " + keys.length + " rungs",
        series: keys.map(function (k) { return { key: k, name: rungText(k), slot: LC.rungSlot(k) }; }) }));
      var tl = finishTimeline(d, r, b);
      if (tl) out.push(LC.gantt(detBox(card, "Projected finish per phase"), tl, { tz: S.tz, laneWidth: 150,
        label: "Projected finish of " + tl.lanes.length + " phases laid end to end from now at pace " + ratioX(tl.pace) }));
      return out.length ? out : "No remaining work with expected times.";
    }, { data: function () {
      var b = d.build || {};
      return { steps: r.steps || 0, expected_secs: r.expected_secs, expected_tokens: r.expected_tokens,
        pace: num(b.pace) && b.pace > 0 ? b.pace : d.pace, finish: d.archived ? null : num(d.eta_wall) ? d.eta_wall : d.eta_busy };
    } });
  }
  function finishTimeline(d, r, b) { // phases left, end to end from now: expected time left ÷ build pace
    var t = now(), pace = num(b.pace) && b.pace > 0 ? b.pace : num(d.pace) && d.pace > 0 ? d.pace : 1, MAX = 16;
    var rows = (b.programs || []).filter(function (x) { return x.steps_left > 0 && num(x.expected_secs_left); })
      .map(function (x) { return { name: x.slug, secs: x.expected_secs_left }; });
    if (!rows.length && r.steps && num(r.expected_secs)) rows = [{ name: d.program, secs: r.expected_secs }];
    if (!rows.length) return null;
    if (rows.length > MAX) {
      var rest = rows.slice(MAX - 1);
      rows = rows.slice(0, MAX - 1).concat([{ name: "others (" + rest.length + ")", secs: rest.reduce(function (a, x) { return a + x.secs; }, 0) }]);
    }
    var at0 = t, lanes = [], atts = [];
    rows.forEach(function (x, i) {
      var end = at0 + Math.max(60, x.secs / pace);
      lanes.push({ key: x.name, name: x.name });
      atts.push([i, at0, end, "at pace " + ratioX(pace), "projected", 1, "finish " + at(end)]);
      at0 = end;
    });
    var waits = num(d.eta_wall) && num(d.eta_busy) && d.eta_wall - d.eta_busy >= 60 ?
      [{ from: d.eta_busy, to: d.eta_wall, kind: "usage_wait", text: "projected usage-limit waits until " + at(d.eta_wall) }] : [];
    return { lanes: lanes, attempts: atts, waits: waits, now: t, pace: pace };
  }
  function buildBars(p, programs) { // chart 24: thin done / deferred bars inside the build table's rows (no toggle)
    var tables = p.querySelectorAll("table"), tb = tables.length && tables[tables.length - 1].tBodies[0];
    if (!tb) return;
    programs.forEach(function (x, i) {
      var row = tb.rows[i], cell = row && row.cells[2], tot = x.steps_total || 0;
      if (!cell || !tot) return;
      var b = el("div", "bar det-pbar"), f1 = el("span", "bar-fill ok"), f2 = el("span", "bar-fill dfr");
      f1.style.width = 100 * (x.steps_done || 0) / tot + "%"; // CSSOM, allowed by CSP
      f2.style.width = 100 * (x.steps_deferred || 0) / tot + "%";
      b.appendChild(f1); b.appendChild(f2);
      b.setAttribute("role", "img");
      b.setAttribute("aria-label", x.slug + ": " + pct((x.steps_done || 0) / tot, 0) + " done" + (x.steps_deferred ? ", " + x.steps_deferred + " deferred" : ""));
      cell.appendChild(b);
    });
  }

  // ---------- per-panel charts, part 2 (S017; CHARTS § 3 charts 18–23) ----------
  function detNote(box, text) { box.appendChild(el("p", "det-chart-note", text)); }
  function chartsAvg(p, run) { // chart 20: mean and median per topic and per rung, expected tick on each bar
    detCard(p, "avg", "Average step time", run ? "Mean and median actual time per topic and per model · effort; the dark tick is the expected time" : "", function (card, LC) {
      if (!run) return "No phase with finished steps yet.";
      var groups = [["Per topic", run.per_phase, function (a) { return a.name || a.key; }], ["Per model · effort", run.per_rung, function (a) { return rungText(a.rung); }]];
      var out = [];
      groups.forEach(function (g) {
        var list = (g[1] || []).filter(function (a) { return num(a.mean_secs) || num(a.median_secs); });
        if (!list.length) return;
        if (!out.length) card.ready();
        var over = list.filter(function (a) { return num(a.mean_est_secs) && a.mean_secs > a.mean_est_secs; }).length;
        out.push(LC.bar(detBox(card, g[0]), list.map(function (a, i) {
          return { key: String(a.key || a.rung || i), label: g[2](a), values: [a.mean_secs, a.median_secs], marks: [a.mean_est_secs, a.median_est_secs] };
        }), { horizontal: true, series: [{ key: "mean", name: "Mean", slot: 1 }, { key: "median", name: "Median", slot: 2 }], fmt: span, fmtTick: span,
          markName: "expected", label: "Mean and median actual step time " + g[0].toLowerCase() + ", " + list.length + " rows; " + over + " with a mean over expected" }));
      });
      return out.length ? out : "No timed steps yet.";
    }, { view: exPhase(), data: function () {
      return { phase: run && run.slug, rows: ((run && run.per_phase) || []).map(function (a) { return { name: a.name || a.key, mean_secs: a.mean_secs, mean_est_secs: a.mean_est_secs }; }) };
    } });
  }
  function chartsQuality(p, q) { // chart 18: retry rate and defects per 10 done steps, per rung
    detCard(p, "quality", "Quality per model · effort", "Retry rate and review defects per 10 done steps, by rung", function (card, LC) {
      var rows = (q.rows || []).filter(function (x) { return x.done; });
      if (!rows.length) return "No finished steps yet.";
      card.ready();
      var f1 = function (v) { return num(v) ? v.toFixed(1) : "–"; };
      return [
        LC.bar(detBox(card, "Retry rate"), rows.map(function (x) { return { key: x.rung, label: rungText(x.rung), values: [x.retry_rate], cls: x.retry_rate > 0 ? "warn" : "" }; }), {
          horizontal: true, series: [{ key: "retry", name: "Retry rate", slot: 1 }], fmt: function (v) { return num(v) ? v.toFixed(1) + "%" : "–"; },
          fmtTick: function (v) { return v + "%"; }, label: "Retry rate per model · effort, " + rows.length + " rungs" }),
        LC.bar(detBox(card, "Defects per 10 done steps"), rows.map(function (x) { return { key: x.rung, label: rungText(x.rung), values: [x.critical_per_10, x.important_per_10] }; }), {
          horizontal: true, series: [{ key: "critical", name: "Critical /10", slot: 4 }, { key: "important", name: "Important /10", slot: 3 }], fmt: f1, fmtTick: f1,
          label: "Critical and important defects per 10 done steps, per model · effort, " + rows.length + " rungs" })
      ];
    }, { data: function () { return { rows: (q && q.rows) || [] }; } });
  }
  function chartsVerify(p, ds) { // new (OWNER-UX § 3): runner verification per rung; drawn only when marks exist
    var LC = window.LoopCharts, rows = LC ? LC.verifyByRung(ds) : [];
    if (!rows.length) return;
    detCard(p, "verify", "Verify results", "Runner verification of each attempt per model · effort: passed, reopened (failed or error), unchecked", function (card, LC) {
      card.ready();
      return LC.bar(detBox(card, null), rows.map(function (x) { return { key: x.rung, label: rungText(x.rung), values: [x.passed, x.reopened, x.unchecked] }; }), {
        horizontal: true, stacked: true, fmt: function (v) { return num(v) ? String(v) : "–"; },
        series: [{ key: "passed", name: "passed", slot: 1 }, { key: "reopened", name: "reopened", slot: 4 }, { key: "unchecked", name: "unchecked", slot: 6 }],
        label: "Runner verification results per model · effort: " + rows.map(function (x) {
          return rungText(x.rung) + " " + x.passed + " passed, " + x.reopened + " reopened, " + x.unchecked + " unchecked"; }).join("; ") });
    }, { data: function () { return { rows: rows }; } });
  }
  function chartsTrial(p, tr) { // chart 19: one small bar chart per metric, one bar per arm
    detCard(p, "trial", "Trial arms", "Each metric compared across the trial arms; lower is better for all four", function (card, LC) {
      var rows = (tr.rows || []).filter(function (x) { return x.done; });
      if (!rows.length) return "No finished steps yet.";
      card.ready();
      return [["Retry rate", "retry_rate", function (v) { return num(v) ? v.toFixed(1) + "%" : "–"; }],
        ["Critical + important /10", "defects_per_10", function (v) { return num(v) ? v.toFixed(1) : "–"; }],
        ["Median tokens / step", "median_tokens", tok], ["Median cost-eq. / step", "median_cost", money]].map(function (m, i) {
        return LC.bar(detBox(card, m[0]), rows.map(function (x) { return { key: String(x.arm), label: String(x.arm), values: [x[m[1]]] }; }), {
          horizontal: true, series: [{ key: m[1], name: m[0], slot: i + 1 }], fmt: m[2], fmtTick: m[2], label: m[0] + " per trial arm, " + rows.length + " arms" });
      });
    }, { data: function () { return { rows: (tr && tr.rows) || [] }; } });
  }
  function chartsTokens(p, d, t) { // charts 21–23: the Usage block (4.5 S002), cumulative tokens vs expected, burn rate
    detCard(p, "tokens", "Tokens", "Usage, tokens against their tags, and the burn rate", function (card, LC) {
      var ser = detSer(), out = [], c = d.current;
      var uv = window.LoopCardDialog.usageView(d.usage, d.tokens, P.data && P.data.plan_guard, usageFmt());
      var cum = (ser.tokens_cumulative || []).filter(function (r) { return num(r[0]); });
      var tph = (ser.tokens_per_hour || []).slice(-6), live = c ? Math.max(num(t && t.live) ? t.live : 0, num(c.tokens_so_far) ? c.tokens_so_far : 0) : 0;
      var tphSum = tph.reduce(function (a, r) { return a + (r[1] || 0); }, 0) + live;
      if (!uv.available && !cum.length && !tphSum) return t ? "No plan figures and no tokens yet." : "No token figures.";
      card.ready();
      usageBlock(detBox(card, "Usage"), uv);
      if (cum.length) {
        var lastC = cum[cum.length - 1];
        out.push(LC.line(detBox(card, "Cumulative tokens vs expected"), [
          { key: "actual", name: "actual", slot: 1, points: cum.map(function (r) { return [r[0], r[1]]; }) },
          { key: "expected", name: "expected (tags)", slot: 2, dash: "6 4", points: cum.map(function (r) { return [r[0], r[2]]; }) }
        ], { tz: S.tz, yMin: 0, fmtY: tok, yTitle: "Tokens", markers: cum.length <= 30,
          label: "Cumulative tokens of " + cum.length + " timed done steps: " + tok(lastC[1]) + " actual against " + tok(lastC[2]) + " expected" }));
      }
      if (tphSum) {
        var rows = tph.map(function (r, i) {
          return { key: String(r[0]), label: at(r[0], false), values: [r[1] || 0, i === tph.length - 1 ? live : 0] };
        }), tb = detBox(card, "Burn rate (last 6 hours)");
        out.push(LC.bar(tb, rows, { stacked: true, series: [{ key: "done", name: "finished attempts", slot: 1 }, { key: "live", name: "running step (so far)", slot: 3 }],
          fmt: tok, xTitle: "Hour (" + tzLabel(S.tz) + ")", yTitle: "Tokens", label: "Tokens per hour over the last 6 hours: " + tok(tphSum) + " in total" }));
        if (t) detNote(tb, tok(t.last_hour) + "/h last hour · " + tok(t.day_rate) + "/h 24-hour average" + (c ? " · running step " + tok(live) + " so far" : ""));
      }
      return out;
    }, { data: function () { return { plan: d.plan || {}, cum: detSer().tokens_cumulative || [], last_hour: t && t.last_hour, day_rate: t && t.day_rate }; } });
  }

  function renderDetails() {
    var root = hostEl("details"); // stays parked: each Details card is its own section (4.4 S012)
    var fk = cdlFocusKey(root);
    try { renderDetailsBody(root); } finally { cdlRefocus(fk); syncSections(); }
  }
  function renderDetailsBody(root) {
    var d = merged();
    detDestroy(); clear(root); TK.det = null;
    if (!S.snap || !d.program) return;
    root.appendChild(el("h2", "panel-title", "Details · " + d.program + (d.archived ? " (archived)" : "")));
    var b = d.build || {}, p;

    // Build
    if (b.programs_total) {
      p = panel(root, "build", "Build (" + b.programs_total + " phases)");
      kv(p, [
        ["Phases: done · active · queued · total", [b.programs_done, b.programs_active, b.programs_queued, b.programs_total].join(" · ")],
        ["Steps done", b.steps_done + " / " + b.steps_total + " (" + pct(b.steps_total ? b.steps_done / b.steps_total : null) + ")"],
        ["Steps left · deferred", b.steps_left + " · " + b.steps_deferred],
        ["Expected time left", span(b.expected_secs_left)],
        ["Projected time left at the build's pace", span(b.projected_secs_left)],
        ["Build pace (expected ÷ actual)", ratioX(b.pace) + (paceWord(b.pace) ? " (" + paceWord(b.pace) + ")" : "")],
        ["Build tokens vs expected", num(b.token_ratio) ? pct(b.token_ratio, 0) + " of expected" : "n/a"],
        ["Expected tokens left", tok(b.expected_tokens_left)],
        ["Projected tokens left", tok(b.projected_tokens_left)],
        ["Projected finish", !b.steps_left ? "done" : (num(b.projected_finish) ? at(b.projected_finish) : "n/a") + (d.runner_active ? "" : " (runner not running)")],
      ]);
      if (Array.isArray(b.programs)) {
        grid(p, ["Phase", "State", "Steps done", "Left", "Deferred", "Expected time left", "Expected tokens left"],
          b.programs.map(function (x) { return [x.slug, x.state, x.steps_done + " / " + x.steps_total, x.steps_left, x.steps_deferred, span(x.expected_secs_left), tok(x.expected_tokens_left)]; }),
          ["", "", "num", "num", "num", "num g-time", "num g-tokens"]);
        buildBars(p, b.programs);
      }
      note(p, "Build = " + (b.prefix ? "archived phases starting with " + b.prefix + ", " : "") + "the active phase and every queued phase. " + (b.note || ""));
    }

    // Done
    p = panel(root, "done", "Done");
    kv(p, [
      ["Steps done", d.steps_done + " / " + d.steps_total + " (" + pct(d.progress_steps) + ")"],
      ["Progress by expected time", pct(d.progress_time) + " (done steps counted at their expected time)"],
      ["Done steps: actual time", span(d.done_actual_secs)],
      ["Done steps: expected time", span(d.done_expected_secs)],
      ["Done steps: expected time (all, incl. without metrics)", span(d.done_expected_secs_all)],
      ["Pace (expected ÷ actual)", d.pace_text || "n/a"],
      ["Done steps: tokens", tok(d.done_tokens) + " (cost-eq. " + money(d.done_cost) + ")"],
      ["Done steps: expected tokens", tok(d.done_tokens_expected)],
      ["Tokens vs expected", d.tokens_text || "n/a"],
      ["Retries · escalations · Fable fallbacks", (d.retries || 0) + " · " + (d.escalations || 0) + " · " + (d.fable_fallbacks || 0) + (d.continues ? ", " + d.continues + " continues" : "")],
      ["Usage-limit waits", (d.limit_waits || 0) + " (" + span(d.limit_wait_secs || 0) + ")"],
      ["Environment-fault waits", String(d.env_faults || 0)],
      ["Stop flag", d.stop_flag ? "set" : "not set"],
      ["Autostart", d.autostart || "unknown"],
      ["Deferred steps", (d.deferred_count || 0) + (d.deferred_ids && d.deferred_ids.length ? " (" + d.deferred_ids.join(" ") + ")" : "")],
      d.wait ? ["Waiting", d.wait] : null,
      ["Owner queue", (d.owner_queue_lines || 0) + " line(s)"],
      d.interrupted ? ["Interrupted", d.interrupted + " (resumes on the next start)"] : null,
      d.untracked_done ? ["Done steps without metrics", d.untracked_done + " (counted in steps, not in time/token ratios)"] : null,
      ["All attempts: tokens · cost-eq.", tok(d.tokens_all) + " · " + money(d.cost_all)],
    ]);
    chartsDone(p);

    // Done by model · effort
    p = panel(root, "rungs", "Done by model · effort", "g-models");
    var rungs = d.rungs || {}, ladder = Object.keys(rungs);
    grid(p, ["Model · effort", "Attempts", "Steps done", "Time", "Tokens", "% tokens", "Cost-eq.", "% cost", "Base ctx"],
      ladder.map(function (k) { var g = rungs[k]; return [rungText(k), g.attempts, g.done, span(g.secs), tok(g.tokens), pct(g.pct_tokens), g.cost === null && g.attempts ? "—" : money(g.cost), pct(g.pct_cost), num(g.base_context_median) ? tok(g.base_context_median) : "–"]; }),
      ["", "num", "num", "num g-time", "num g-tokens", "num g-tokens", "num", "num", "num"]);
    if (Array.isArray(d.ladder)) note(p, "Ladder: " + d.ladder.map(rungText).join(" → "));
    chartsRungs(p, rungs);

    // Providers, Models (provider · model · effort) and People (FEATURES § 19.3, 4.8 S013)
    PG_KINDS.forEach(function (k) { pgPanel(panel(root, k[0], k[1], "g-models"), k); });

    // Average step time of the running program (S005): overall, per phase, per model · effort
    var run = S.tree && S.tree.aggregates && S.tree.aggregates.running;
    p = panel(root, "avg", "Average step time", "g-time");
    if (!run) note(p, "No phase with finished steps yet.");
    else {
      grid(p, AVG_HEADS, avgRows([run.overall], function () { return "Overall"; }), AVG_CLS);
      p.appendChild(el("h3", "det-sub", "Per topic"));
      grid(p, AVG_HEADS, avgRows(run.per_phase, function (a) { return a.name || a.key; }), AVG_CLS);
      p.appendChild(el("h3", "det-sub", "Per model · effort"));
      grid(p, AVG_HEADS, avgRows(run.per_rung, function (a) { return rungText(a.rung); }), AVG_CLS);
      note(p, "Pace = Σ expected ÷ Σ actual over steps with metrics.");
    }
    chartsAvg(p, run);

    // Done steps
    var ds = d.done_steps || [];
    p = panel(root, "donesteps", "Done steps (" + ds.length + ")", "g-steps");
    if (!ds.length) note(p, "No finished step yet.");
    else {
      var shown = DET.allDone ? ds : ds.slice(-20);
      grid(p, ["Step", "Topic", "Title", "Model · effort", "Rungs tried", "Attempts", "Time", "Expected", "Pace", "Tokens", "Expected tokens", "% of expected", "Cost-eq.", "Base ctx", "Outcome"],
        shown.map(function (x) { return [x.id, x.topic || "—", x.name || "—", tierRungText(x.tier, x.rung), rungsText(x.rungs_tried), x.attempts, span(x.secs), span(x.est_secs), ratioX(x.pace), tok(x.tokens), tok(x.est_tokens), pct(x.token_ratio, 0), money(x.cost), num(x.base_context_median) ? tok(x.base_context_median) : "–", x.outcome + (x.verify ? " " + x.verify : "")]; }),
        ["", "", "name", "g-models", "g-models", "num", "num g-time", "num g-time", "num g-time", "num g-tokens", "num g-tokens", "num g-tokens", "num", "num", ""]);
      if (shown.length < ds.length) {
        var more = el("button", "linkish", "show all " + ds.length + " rows"); more.type = "button";
        more.addEventListener("click", function () { DET.allDone = true; renderDetails(); });
        p.appendChild(more);
      }
    }

    // Current step (both status.py tables)
    var c = d.current;
    p = panel(root, "current", "Current step" + (c ? " · " + c.id : ""));
    if (!c) note(p, "No step is running" + (d.wait ? " (waiting: " + d.wait + ")" : "") + ".");
    else {
      var rl = tierRungText(c.tier, c.rung) + (c.rung !== c.base_rung ? " (planned " + rungText(c.base_rung) + ")" : "") +
        ", attempt " + c.attempt + (c.resumed ? ", resumed" : "") + (c.continues ? ", continue " + c.continues + "/" + c.max_continues : "");
      var el_ = num(c.started) ? curSecs(c, now()) : c.elapsed;
      grid(p, ["Step", "Topic", "Title", "Model · effort", "Started", "Actual time (so far)", "Expected time", "% of expected", "Expected tokens"],
        [[c.id, c.topic || "—", c.name || "—", rl, at(c.started), span(el_), span(c.est_secs), pct(c.est_secs ? el_ / c.est_secs : null, 0), tok(c.est_tokens)]],
        ["", "", "name", "g-models", "num", "num g-time", "num g-time", "num g-time", "num g-tokens"]);
      var dr = p.querySelector("tbody tr");
      if (dr && num(c.started)) TK.det = { node: dr.children[5], pct: dr.children[7], started: c.started, prior: c.prior_secs || 0, est: c.est_secs };
      if (TK.det) TK.det.node.textContent = mss(el_);
      grid(p, ["Tokens so far", "% of expected tokens", "Rungs tried", "Models so far", "Projected time", "Projected tokens", "Projected time left", "Projected end"],
        [[tok(c.tokens_so_far), pct(c.pct_expected_tokens), rungsText(c.rungs_tried), (c.models_so_far || []).join(", ") || "—", span(c.projected_secs), tok(c.projected_tokens), span(c.projected_rest_secs), num(c.projected_end) ? at(c.projected_end) : "n/a"]],
        ["num g-tokens", "num g-tokens", "g-models", "g-models", "num g-time", "num g-tokens", "num g-time", "num"]);
      if (c.prior_secs) note(p, "Earlier attempts at this step: " + span(c.prior_secs) + ", " + tok(c.prior_tokens) + " tokens.");
      if (c.est_src) note(p, "Estimate source: " + c.est_src);
    }
    chartsCurrent(p, c, d);

    // Remaining
    var r = d.remaining || {};
    p = panel(root, "remaining", "Remaining (" + (r.steps || 0) + " steps)");
    var fin = !r.steps ? "done" : d.archived ? "not scheduled (archived)" :
      (num(d.eta_wall) && num(d.eta_busy) && d.eta_wall - d.eta_busy >= 60 ? at(d.eta_busy) + " without waits; " + at(d.eta_wall) + " with usage-limit waits" :
        at(d.eta_busy) + (d.runner_active ? "" : " (runner not running)"));
    grid(p, ["Steps left", "% of steps", "Expected time", "% of expected time", "Projected time at current pace", "Expected tokens", "% of expected tokens", "Projected tokens", "Projected finish"],
      [[r.steps, pct(r.pct_steps), span(r.expected_secs), pct(r.pct_expected_secs), span(r.projected_secs), tok(r.expected_tokens), pct(r.pct_expected_tokens), tok(r.projected_tokens), fin]],
      ["num", "num", "num g-time", "num g-time", "num g-time", "num g-tokens", "num g-tokens", "num g-tokens", "num"]);
    note(p, "Wait ratio (usage-limit waits ÷ busy time): " + pct(d.wait_ratio));
    var rl2 = d.remaining_list || d.next_steps || [];
    if (rl2.length) {
      grid(p, ["Step", "Topic", "Name", "Model · effort", "Expected time", "Expected tokens"],
        rl2.map(function (x) { return [x.id, x.section || "", x.name || x.title || "", rungText(x.rung), span(x.est_secs), tok(x.est_tokens)]; }),
        ["", "", "name", "g-models", "num g-time", "num g-tokens"]);
      var rprog = runningProgram(), rtrs = p.lastChild && p.lastChild.querySelectorAll ? p.lastChild.querySelectorAll("tbody tr") : [];
      if (rprog) Array.prototype.forEach.call(rtrs, function (tr, i) { // § 6f.2 (S009g)
        var x = rl2[i]; if (x && tr.firstChild) screenBtn(tr.firstChild, { program: rprog.slug, program_key: rprog.key, step: x.id, state: "pending" });
      });
    }
    chartsRemaining(p, d, r);

    // Remaining by model · effort
    p = panel(root, "remrungs", "Remaining by model · effort", "g-models");
    var br = r.by_rung || {};
    grid(p, ["Model · effort", "Steps left", "Expected time", "Expected tokens", "% of remaining tokens"],
      Object.keys(br).map(function (k) { var g = br[k]; return [rungText(k), g.steps, span(g.expected_secs), tok(g.expected_tokens), pct(g.pct_tokens)]; }),
      ["", "num", "num g-time", "num g-tokens", "num g-tokens"]);
    var lr = d.remaining_by_rung || {};
    note(p, "Unchecked steps per planned rung: " + (Object.keys(lr).map(function (k) { return rungText(k) + " " + lr[k]; }).join(", ") || "none") +
      (c ? ". Per model · effort counts the current step in full; the Remaining totals count only its rest." : ""));

    // Tokens (kit/dashboard.py TOKENS panel)
    var t = d.tokens;
    p = panel(root, "tokens", "Tokens", "g-tokens");
    if (!t) note(p, "No token figures.");
    else {
      var plan = d.plan || {}, wk = plan.seven_day || {}, mixTot = 0, mt = 0, mk;
      for (mk in t.mix || {}) mixTot += t.mix[mk] || 0;
      (t.models || []).forEach(function (m) { mt += m[1] || 0; });
      function lim(key) {
        var l = plan[key] || {};
        if (!num(l.used_percentage)) return "not available yet (needs the status-line hook)";
        return Math.max(0, 100 - l.used_percentage).toFixed(0) + "% left · " + l.used_percentage.toFixed(0) + "% used" + (num(l.resets_at) ? " · resets " + at(l.resets_at) : "");
      }
      var eff = t.efficiency;
      kv(p, [
        ["Spent in total (build)", tok(t.spent) + " · cost-eq. " + money(t.cost) + " · " + t.sessions + " sessions"],
        ["Spent this week", tok(t.week_tokens) + " · cost-eq. " + money(t.week_cost) + " · " + (t.week_known ? "plan week since " + at(t.week_start) : "last 7 days (plan week start unknown)")],
        ["Left this week (plan limit)", lim("seven_day")],
        ["Left this session (5-hour limit)", lim("five_hour")],
        num(plan.updated) ? ["Plan figures seen", span(now() - plan.updated) + " ago"] : null,
        ["Expected tokens (build)", tok(t.expected_build) + " · left " + tok(t.expected_left) + (num(t.projected_left) ? " · at measured ratio " + tok(t.projected_left) : "")],
        ["Efficiency (spent ÷ expected)", num(eff) ? eff.toFixed(2) + " · " + Math.abs((eff - 1) * 100).toFixed(0) + "% " + (eff > 1 ? "over" : "under") + " expected on " + t.finished + " finished steps" : "no finished steps yet"],
        ["Burn rate", tok(t.last_hour) + "/h last hour · " + tok(t.day_rate) + "/h 24-hour average · " + tok(t.median_step) + " median per step"],
        t.week_tokens && num(wk.used_percentage) && wk.used_percentage > 0 ? ["Weekly limit, estimated", "≈ " + tok(t.week_tokens / (wk.used_percentage / 100)) + " (Loopster spend ÷ % used; other Claude use counts too)"] : null,
        ["Token mix", mixTot ? "cache reads " + pct(t.mix.cache_read / mixTot, 0) + " · cache writes " + pct(t.mix.cache_write / mixTot) + " · input " + pct(t.mix.input / mixTot, 2) + " · output " + pct(t.mix.output / mixTot, 2) : "–"],
        ["By model", mt ? t.models.map(function (m) { return m[0] + " " + pct(m[1] / mt, 0); }).join(" · ") : "–"],
        c ? ["Current step tokens", tok(t.live) + (c.est_tokens ? " of " + tok(c.est_tokens) + " expected (" + pct(t.live / c.est_tokens, 0) + ")" : "")] : null,
      ]);
      note(p, "Tokens = input + output + cache writes + cache reads; cost-eq. = list price, a common unit across models.");
    }
    chartsTokens(p, d, t);

    // Quality
    var q = d.quality || {};
    p = panel(root, "quality", "Quality", "g-quality");
    if (q.rows && q.rows.length) {
      grid(p, ["Rung", "Done", "Retry rate", "Critical /10", "Important /10"],
        q.rows.map(function (x) { return [rungText(x.rung), x.done, num(x.retry_rate) ? x.retry_rate.toFixed(1) + "%" : "–", num(x.critical_per_10) ? x.critical_per_10.toFixed(1) : "–", num(x.important_per_10) ? x.important_per_10.toFixed(1) : "–"]; }),
        ["", "num", "num", "num", "num"]);
    } else note(p, "No finished steps yet.");
    note(p, "Defects not attributed: " + (q.defects_unattributed || 0) + " (unknown or unfinished steps) · follow-ups inserted by reviews: " + (q.followups_by_reviews || 0));
    chartsQuality(p, q);
    chartsVerify(p, d.done_steps);

    // Trial
    var tr = d.trial || {};
    p = panel(root, "trial", "Trial", "g-trial");
    if (tr.rows && tr.rows.length) {
      grid(p, ["Arm", "Done", "Retry rate", "Crit+Imp /10", "Median tokens / step", "Median cost-eq. / step"],
        tr.rows.map(function (x) { return [x.arm, x.done, num(x.retry_rate) ? x.retry_rate.toFixed(1) + "%" : "–", num(x.defects_per_10) ? x.defects_per_10.toFixed(1) : "–", tok(x.median_tokens), money(x.median_cost)]; }),
        ["", "num", "num", "num", "num", "num"]);
    } else note(p, "No finished steps yet.");
    chartsTrial(p, tr);

    note(root, "Expected values from: " + ((d.estimate_sources || []).join(", ") || "n/a") + ". Times in " + tzLabel(S.tz) + ". Figures as of " + at(d.generated) + ".");
    detSummaries(root);
    cdlRefresh();
  }
  document.addEventListener("loopster:tree", function () { renderDetails(); });

  // ---------- chart overview grid (S015; CHARTS § 1.2, § 3 charts 2–11, § 8.2) ----------
  // Every chart is a charts.js chart inside a chartCard (tooltip, export, numbers toggle, dark mode, hidden
  // table). The five 3.6 charts keep their title, data and form; five new ones sit beside them.
  var OV = { items: [], burn: null };
  function ovDestroy() {
    OV.items.forEach(function (it) { try { if (it.chart) it.chart.destroy(); } catch (e) { /* already gone */ } it.card.destroy(); });
    OV.items = [];
  }
  function ovNote(card, text) { if (text) card.body.appendChild(el("p", "ov-note", text)); }
  function ovCard(grid, id, title, sub, make, ex) { // make(card, LC) → chart handle, or a string = empty reason; ex: see exAttach
    var LC = window.LoopCharts, card = LC.chartCard(grid, { id: "ov-" + id, title: title, subtitle: sub, name: title }), it = { card: card, chart: null };
    OV.items.push(it);
    if (ex) exAttach(card, "ov-" + id, ex.data, ex.view);
    try {
      var r = make(card, LC);
      if (typeof r === "string") card.empty(r); else it.chart = r || null;
    } catch (e) { card.error(e.message); }
    return it;
  }
  function ovTimeTitle() { return "Time (" + tzLabel(S.tz) + ")"; }
  function ovSlot(i) { return i % 8 + 1; }

  function chartBurndown(grid, ser) { // 3.6 chart 2: steps left, dashed projection to 0 at the projected finish
    return ovCard(grid, "burndown", "Steps burn-down", "Steps left in the build over time; dashed = projection to the projected finish", function (card, LC) {
      var done = ser.steps_done || [], proj = ser.projection || [];
      if (!done.length && !proj.length) return "No finished steps yet.";
      var total = proj.length ? proj[1][1] : done[done.length - 1][1];
      var pts = done.map(function (p) { return [p[0], total - p[1]]; });
      if (pts.length) pts.unshift([pts[0][0], total]);
      var s = { key: "left", name: "steps left", slot: 1, points: pts.length ? pts : [[proj[0][0], total - proj[0][1]]],
        projection: proj.length ? { from: [proj[0][0], total - proj[0][1]], to: [proj[1][0], 0], band: null } : null };
      card.ready();
      var h = LC.line(card.body, [s], { label: "Steps burn-down: " + (done.length ? done[done.length - 1][1] : 0) + " of " + total + " steps done" +
        (proj.length ? ", projected finish " + at(proj[1][0]) : ""), tz: S.tz, yMin: 0, fmtY: function (v) { return num(v) ? String(Math.round(v)) : "–"; },
        yTitle: "Steps left", xTitle: ovTimeTitle(), markers: done.length <= 120, now: now() });
      ovNote(card, "done so far (" + (done.length ? done[done.length - 1][1] : 0) + " of " + total + ") · " +
        (proj.length ? "dashed: projection, finish " + at(proj[1][0]) : "no steps left"));
      return h;
    }, { data: function () {
      var done = ser.steps_done || [], proj = ser.projection || [], last = done.length ? done[done.length - 1][1] : 0;
      return { total: proj.length ? proj[1][1] : last, done: last, finish: proj.length ? proj[1][0] : null };
    } });
  }

  function chartBurnup(grid) { // chart 7: steps done and expected time done, % of the build's scope as of now
    return ovCard(grid, "burnup", "Burn-up", "Steps done and expected time done, as % of the build written so far; dashed = projection", function (card, LC) {
      var b = OV.burn;
      if (!b || b.pid !== S.pid) { card.loading(); ovBurnLoad(); return null; }
      if (b.error) { card.error(b.error); return null; }
      var list = [];
      [["steps", "steps done", 1], ["time", "expected time done", 2]].forEach(function (u) {
        var s = (b[u[0]] && b[u[0]].series || [])[0];
        if (s && (s.points.length || s.projection)) list.push({ key: u[0], name: u[1], slot: u[2],
          dash: u[0] === "time" ? "6 3" : null, total: s.total, points: s.points.map(function (p) { return [p[0], p[1]]; }), projection: s.projection });
      });
      if (!list.length) return "No finished steps yet.";
      card.ready();
      var h = LC.line(card.body, list, { label: "Burn-up of the build (" + list[0].total + " steps written so far): " + list.map(function (s) {
          var l = s.points[s.points.length - 1]; return s.name + " " + (l ? l[1].toFixed(1) + " %" : "0 %"); }).join("; "),
        tz: S.tz, yMin: 0, yMax: 100, fmtY: function (v) { return num(v) ? v.toFixed(Math.abs(v) >= 10 ? 0 : 1) + " %" : "–"; },
        yTitle: "% of the build", xTitle: ovTimeTitle(), waits: b.steps && b.steps.waits, now: b.steps && b.steps.now });
      ovNote(card, "scope: " + list[0].total + " steps written so far (100 %) · dashed ends: projections");
      return h;
    }, { data: function () {
      var b = OV.burn, o = {};
      if (!b || b.pid !== S.pid || b.error) return o;
      ["steps", "time"].forEach(function (u) {
        var s = (b[u] && b[u].series || [])[0], p = s && s.points || [];
        if (p.length) o[u] = p[p.length - 1][1];
        if (s && u === "steps") o.total = s.total;
      });
      return o;
    } });
  }
  function ovBurnLoad() { // two /api/series answers (units steps and time); refetched once per tree version
    var pid = S.pid, ver = S.treeEtag;
    if (!pid || (OV.burnBusy === pid + ver)) return;
    OV.burnBusy = pid + ver;
    var q = "/api/series?p=" + encodeURIComponent(pid) + "&level=step&key=build&points=600&unit=";
    Promise.all([api(q + "steps"), api(q + "time")]).then(function (r) {
      OV.burn = { pid: pid, ver: ver, steps: r[0], time: r[1] };
    }).catch(function (e) { OV.burn = { pid: pid, ver: ver, error: e.message }; }).then(function () {
      OV.burnBusy = null;
      if (pid === S.pid) ovRedraw("burnup");
    });
  }
  function ovRedraw(id) { // rebuild one card in place
    if (!S.tree || !S.tree.aggregates) return; // platform switch cleared the tree: the next tree render rebuilds the overview
    var i = -1;
    OV.items.forEach(function (it, k) { if (it.id === id) i = k; });
    if (i < 0) return;
    var old = OV.items[i], next = old.card.el.nextSibling, grid = old.card.el.parentNode;
    if (old.chart) old.chart.destroy();
    old.card.destroy();
    OV.items.splice(i, 1);
    var it = OV_CHARTS.filter(function (c) { return c[0] === id; })[0][1](grid, S.tree.aggregates.series);
    it.id = id;
    grid.insertBefore(it.card.el, next);
    OV.items.splice(OV.items.indexOf(it), 1); OV.items.splice(i, 0, it);
  }

  function chartCompletion(grid, ser) { // chart 8: done / left / deferred per build phase, active first
    return ovCard(grid, "completion", "Phase completion", "Steps done, left and deferred in each phase of the build; active first", function (card, LC) {
      var rows = ser.phase_completion || [], MAX = 24;
      if (!rows.length) return "No phases in the build.";
      var shown = rows.slice(0, MAX).map(function (p) {
        return { key: p.key, label: p.slug + (p.state === "active" ? " ▶" : ""), values: [p.done, p.left, p.deferred] };
      });
      if (rows.length > MAX) {
        var rest = rows.slice(MAX), sum = function (k) { return rest.reduce(function (a, p) { return a + (p[k] || 0); }, 0); };
        shown.push({ key: "others", label: "others (" + rest.length + ")", values: [sum("done"), sum("left"), sum("deferred")] });
      }
      card.ready();
      return LC.bar(card.body, shown, { horizontal: true, stacked: true, labels: false, fmt: function (v) { return num(v) ? String(Math.round(v)) : "–"; },
        series: [{ key: "done", name: "done", slot: 1 }, { key: "left", name: "left", slot: 2 }, { key: "deferred", name: "deferred", slot: "other" }],
        xTitle: "Steps", label: "Phase completion: " + rows.length + " phases; " + rows.filter(function (p) { return !p.left && !p.deferred; }).length + " complete" });
    }, { data: function () { return { rows: ser.phase_completion || [] }; } });
  }

  function chartTokensHour(grid, ser) { // 3.6 chart 3: 48 hourly bars
    return ovCard(grid, "tokens-hour", "Tokens per hour (48 h)", "Tokens of finished attempts, by the hour they ended", function (card, LC) {
      var rows = ser.tokens_per_hour || [], sum = rows.reduce(function (a, r) { return a + (r[1] || 0); }, 0);
      if (!rows.length || !sum) return "No tokens in the last 48 hours.";
      var max = Math.max.apply(null, rows.map(function (r) { return r[1] || 0; }));
      card.ready();
      var h = LC.bar(card.body, rows.map(function (r) {
        return { key: String(r[0]), label: at(r[0], false), values: [r[1] || 0] };
      }), { series: [{ key: "tokens", name: "Tokens", slot: 1 }], labels: false, fmt: tok, yTitle: "Tokens", xTitle: "Hour (" + tzLabel(S.tz) + ")",
        label: "Tokens per hour: " + tok(sum) + " tokens in 48 h, peak " + tok(max) + " per hour" });
      ovNote(card, tok(sum) + " tokens in 48 h, peak " + tok(max) + " per hour");
      return h;
    }, { data: function () { return { rows: ser.tokens_per_hour || [] }; } });
  }

  function chartPaceTime(grid, ser) { // chart 9: rolling pace with the 1× reference
    return ovCard(grid, "pace-time", "Pace over time", "Expected ÷ actual time over the last 10 timed steps; above 1× = faster than expected", function (card, LC) {
      var pts = (ser.pace_rolling || []).filter(function (p) { return num(p[1]); });
      if (!pts.length) return "Fewer than 3 timed steps yet.";
      card.ready();
      var t0 = pts[0][0], t1 = Math.max(pts[pts.length - 1][0], t0 + 3600), last = pts[pts.length - 1][1];
      return LC.line(card.body, [
        { key: "pace", name: "rolling pace (last 10 steps)", slot: 1, points: pts },
        { key: "ref", name: "1× expected", slot: "other", dash: "4 3", points: [[t0, 1], [t1, 1]] }
      ], { label: "Pace over time: now " + last.toFixed(2) + "× — " + paceWord(last), tz: S.tz, yMin: 0, fmtY: function (v) { return num(v) ? v.toFixed(2) + "×" : "–"; },
        yTitle: "Pace", xTitle: ovTimeTitle(), markers: pts.length <= 120 });
    }, { data: function () { return { points: ser.pace_rolling || [] }; } });
  }

  function chartPace(grid, ser) { // 3.6 chart 4: bars per program in build order, capped at 4×, 1× reference
    return ovCard(grid, "pace", "Pace per phase", "Expected ÷ actual time; above 1× = faster than expected", function (card, LC) {
      var rows = (ser.pace_per_program || []).filter(function (p) { return num(p.pace) && p.pace > 0; });
      if (!rows.length) return "No phase with timed steps yet.";
      var fast = rows.filter(function (p) { return p.pace >= 1; }).length;
      card.ready();
      var h = LC.bar(card.body, rows.map(function (p) {
        return { key: p.key, label: p.slug, values: [p.pace], cls: p.pace >= 1 ? "ok" : "warn" };
      }), { series: [{ key: "pace", name: "Pace", slot: 1 }], cap: 4, labels: false, refs: [{ value: 1, label: "1× expected" }],
        fmt: function (v) { return num(v) ? v.toFixed(2) + "× — " + paceWord(v) : "–"; }, fmtTick: function (v) { return v + "×"; },
        yTitle: "Pace", xTitle: "Phases in build order (" + rows.length + ")",
        label: "Pace per phase: " + fast + " faster or on pace, " + (rows.length - fast) + " slower" });
      ovNote(card, "green: faster or on pace (" + fast + ") · amber: slower (" + (rows.length - fast) + ")");
      return h;
    }, { data: function () { return { rows: ser.pace_per_program || [] }; } });
  }

  function chartMix(grid, ser) { // 3.6 chart 5: two 100 % stacked lanes (Steps, Tokens), one segment per rung
    return ovCard(grid, "mix", "Model · effort mix", "Share of done steps and of their tokens, by the rung that finished them", function (card, LC) {
      // § 19.3 (4.8 S013): stacked by provider (the rung's agent), then model · effort
      var agentOf = function (r) { var x = String(r.rung || ""); return x.indexOf(":") > 0 ? x.slice(0, x.indexOf(":")) : "claude"; };
      var rows = (ser.model_mix || []).map(function (r, i) { return { r: r, i: i }; }).sort(function (a, b) {
        return agentOf(a.r).localeCompare(agentOf(b.r)) || a.i - b.i;
      }).map(function (x) { return x.r; });
      if (!rows.length) return "No finished steps with metrics yet.";
      card.ready();
      return LC.bar(card.body, [
        { key: "steps", label: "Steps", values: rows.map(function (r) { return r.steps || 0; }) },
        { key: "tokens", label: "Tokens", values: rows.map(function (r) { return r.tokens || 0; }) }
      ], { stacked: true, normalize: true, horizontal: true, label: "Model and effort mix of " + rows.length + " rungs",
        series: rows.map(function (r, i) { return { key: r.rung, name: rungText(r.rung), slot: ovSlot(i) }; }) });
    }, { data: function () { return { rows: ser.model_mix || [] }; } });
  }

  function chartMixTime(grid, ser) { // chart 10: tokens per hour stacked by rung, 48 h
    return ovCard(grid, "mix-time", "Model · effort mix over time", "Tokens per hour by the rung of each attempt, stacked (48 h)", function (card, LC) {
      var m = ser.mix_hourly || {}, hours = m.hours || [], rungs = Object.keys(m.rungs || {}), sum = 0;
      rungs.forEach(function (r) { (m.rungs[r] || []).forEach(function (v) { sum += v || 0; }); });
      if (!hours.length || !sum) return "No tokens in the last 48 hours.";
      card.ready();
      return LC.area(card.body, rungs.map(function (r) {
        return { key: r, name: rungText(r), slot: LC.rungSlot(r), points: hours.map(function (t, i) { return [t, m.rungs[r][i] || 0]; }) };
      }), { stacked: true, label: "Tokens per hour by model · effort: " + tok(sum) + " tokens in 48 h over " + rungs.length + " rungs",
        tz: S.tz, yMin: 0, fmtY: tok, yTitle: "Tokens per hour", xTitle: ovTimeTitle() });
    }, { data: function () { var m = ser.mix_hourly || {}; return { hours: m.hours || [], rungs: m.rungs || {} }; } });
  }

  function chartCost(grid, ser) { // chart 11: cost-equivalent by rung, donut
    return ovCard(grid, "cost", "Cost by model · effort", "Cost-equivalent of the build's attempts, by rung", function (card, LC) {
      var rows = (ser.cost_by_rung || []).filter(function (r) { return num(r.cost) && r.cost > 0; });
      var total = rows.reduce(function (a, r) { return a + r.cost; }, 0);
      if (!rows.length) return "No cost recorded yet.";
      card.ready();
      return LC.donut(card.body, rows.map(function (r) {
        return { key: r.rung, name: rungText(r.rung) + " (" + r.steps + " steps)", value: r.cost, slot: LC.rungSlot(r.rung) };
      }), { fmt: LC.fmtCost, centerLabel: "cost-eq.", label: "Cost by model · effort: " + LC.fmtCost(total) + " over " + rows.length + " rungs" });
    }, { data: function () { return { rows: ser.cost_by_rung || [] }; } });
  }

  function chartPhases(grid, ser) { // 3.6 chart 6: grouped expected / actual minutes per ## section of the running program
    var run = S.tree && S.tree.aggregates && S.tree.aggregates.running;
    return ovCard(grid, "phases", "Expected vs actual per topic", "Done steps of the running phase" + (run && run.slug ? " (" + run.slug + ")" : ""), function (card, LC) {
      var rows = (ser.phase_expected_actual || []).filter(function (p) { return p.n > 0; });
      if (!rows.length) return "No topic of the running phase has timed steps yet.";
      card.ready();
      var fm = function (v) { return num(v) ? (v < 10 ? v.toFixed(1) : String(Math.round(v))) + "m" : "–"; };
      return LC.bar(card.body, rows.map(function (p) {
        var label = (p.name || p.key || "").split(/\s+/)[0];
        return { key: p.key, label: label.length > 10 ? label.slice(0, 9) + "…" : label, values: [(p.expected_secs || 0) / 60, (p.actual_secs || 0) / 60] };
      }), { series: [{ key: "expected", name: "expected", slot: 1 }, { key: "actual", name: "actual", slot: 2 }], labels: false, fmt: fm,
        yTitle: "Minutes", xTitle: "Topic", label: "Expected versus actual time per topic: " + rows.map(function (p) {
          return (p.name || p.key) + " expected " + span(p.expected_secs) + ", actual " + span(p.actual_secs) + " over " + p.n + " steps"; }).join("; ") });
    }, { view: exPhase(), data: function () { return { rows: ser.phase_expected_actual || [], phase: run && run.slug }; } });
  }

  // § 8.2 grid order: 2 · 7 · 8 · 3 · 9 · 4 · 5 · 10 · 11 · 6
  var OV_CHARTS = [["burndown", chartBurndown], ["burnup", chartBurnup], ["completion", chartCompletion], ["tokens-hour", chartTokensHour],
    ["pace-time", chartPaceTime], ["pace", chartPace], ["mix", chartMix], ["mix-time", chartMixTime], ["cost", chartCost], ["phases", chartPhases]];

  // ---------- progress line graph (CHARTS § 4; S014) ----------
  // Lives in its own host at the top of #charts: renderCharts() rebuilds the grid below it but never this
  // graph, so the zoom survives tree updates. Live: SSE `tree` → fetch only the new points (from = last
  // point) and append them; a changed total (steps inserted) or a new series → one full refetch.
  var LS_PG = "loopster.progress";
  var PG_LEVELS = [["project", "Projects"], ["phase", "Phases"], ["topic", "Topics"], ["step", "Steps"]];
  var PG_UNITS = [["steps", "% steps"], ["time", "% expected time"], ["count", "count"]];
  var PG_RANGES = [["6h", "6 h", 6 * 3600], ["24h", "24 h", 86400], ["7d", "7 d", 7 * 86400], ["all", "all", 0]];
  var PG_N = 6, PG_TOPICS = 12, PG_WAIT_TYPES = { usage_wait: 1, env_fault: 1, stop: 1, other: 1, loop_start: 1, loop_end: 1 };
  var G = { level: "phase", unit: "steps", range: "all", pid: null, key: null, keyName: null, chosen: {}, q: "", folded: false,
    host: null, card: null, chart: null, data: null, etag: null, seq: 0, fetchedAt: 0, busy: false, again: false,
    zoom: null, base: null, tz: null, sig: null, pickOpen: false, liveTimer: null };
  (function () { // view state: level, unit, range, the program chosen and the series chosen per (project, level, key)
    var v = null;
    try { v = JSON.parse(load(LS_PG) || "null"); } catch (e) { v = null; }
    if (!v || typeof v !== "object") return;
    if (PG_LEVELS.some(function (l) { return l[0] === v.level; })) G.level = v.level;
    if (PG_UNITS.some(function (u) { return u[0] === v.unit; })) G.unit = v.unit;
    if (PG_RANGES.some(function (r) { return r[0] === v.range; })) G.range = v.range;
    if (typeof v.pid === "string") G.pid = v.pid;
    if (typeof v.key === "string") { G.key = v.key; G.keyName = typeof v.keyName === "string" ? v.keyName : null; }
    if (v.chosen && typeof v.chosen === "object") G.chosen = v.chosen;
  })();
  function pgSave() {
    var ks = Object.keys(G.chosen);
    if (ks.length > 60) ks.slice(0, ks.length - 60).forEach(function (k) { delete G.chosen[k]; });
    store(LS_PG, JSON.stringify({ level: G.level, unit: G.unit, range: G.range, pid: G.pid, key: G.key, keyName: G.keyName, chosen: G.chosen }));
  }
  function pgCtx() { return (G.level === "project" ? "*" : S.pid) + "|" + G.level + "|" + (G.key || ""); }
  function pgSeries() { return (G.data && G.data.series) || []; }
  function pgLast(s) { var p = s.points || []; return p.length ? p[p.length - 1][0] : 0; }
  function pgOrder(list) { // § 4.7: active first, then latest ended first, then queued in queue order, then the rest
    function rank(s) { return s.state === "active" ? 0 : pgLast(s) ? 1 : s.state === "queued" ? 2 : 3; }
    return list.map(function (s, i) { return { s: s, i: i }; }).sort(function (a, b) {
      var ra = rank(a.s), rb = rank(b.s);
      if (ra !== rb) return ra - rb;
      if (ra === 1) return pgLast(b.s) - pgLast(a.s);
      return a.i - b.i;
    }).map(function (x) { return x.s; });
  }
  function pgAll() { // every series of the answer, the flat ones (no timed point) included, in picker order
    var flat = ((G.data && G.data.flat) || []).map(function (f) {
      return { key: f.key, name: f.name, state: f.state, total: f.total, done: f.done, baseline: f.baseline, points: [], flat: true };
    });
    return pgOrder(pgSeries().concat(flat));
  }
  function pgChosen() { // keys drawn as their own line; the rest fold into "others" (phase and topic levels)
    var all = pgAll(), saved = G.chosen[pgCtx()];
    if (Array.isArray(saved)) {
      var have = {}; all.forEach(function (s) { have[s.key] = true; });
      var keep = saved.filter(function (k) { return have[k]; });
      if (keep.length || !all.length) return keep;
    }
    if (G.level === "phase") {
      var act = all.filter(function (s) { return s.state === "active"; }), rest = all.filter(function (s) { return s.state !== "active" && pgLast(s); });
      return act.concat(rest.slice(0, PG_N)).map(function (s) { return s.key; });
    }
    if (G.level === "topic") return all.slice(0, PG_TOPICS).map(function (s) { return s.key; });
    return all.map(function (s) { return s.key; });
  }
  function pgOthers(folded, unit) { // Σ done ÷ Σ total of the folded series (count: Σ done), as a step function
    if (!folded.length) return null;
    var LC = window.LoopCharts, ts = {}, wsum = 0;
    folded.forEach(function (s) { (s.points || []).forEach(function (p) { ts[p[0]] = true; }); wsum += s.total || 0; });
    var xs = Object.keys(ts).map(Number).sort(function (a, b) { return a - b; });
    function at(t) {
      var acc = 0;
      folded.forEach(function (s) {
        var v = (s.points || []).length && t >= s.points[0][0] ? LC.valueAt(s.points, t) : s.baseline;
        v = num(v) ? v : 0;
        acc += unit === "count" ? v : v * (s.total || 0);
      });
      return unit === "count" ? acc : wsum ? acc / wsum : 0;
    }
    var pts = xs.map(function (t) { return [t, at(t)]; });
    if (pts.length > 1500) pts = LC.lttb(pts, 1500);
    var done = 0; folded.forEach(function (s) { done += s.done || 0; });
    return { key: "__others", name: "others (" + folded.length + ")", slot: "other", dash: true, points: pts, others: folded.map(function (s) { return s.key; }),
      total: wsum, done: done, projection: null, expected: [] };
  }
  function pgFmt(v) {
    if (!num(v)) return "–";
    return G.unit === "count" ? String(Math.round(v)) : (Math.abs(v) >= 10 ? v.toFixed(0) : v.toFixed(1)) + "%";
  }
  function pgDomain() { // range preset → x domain; "all" lets the chart fit every point and projection
    var r = PG_RANGES.filter(function (x) { return x[0] === G.range; })[0], t = now();
    if (!r || !r[2]) return null;
    var fin = t;
    pgSeries().forEach(function (s) { if (s.projection && s.projection.to) fin = Math.max(fin, s.projection.to[0]); });
    return [t - r[2], t + Math.min(r[2], Math.max(0, fin - t))];
  }
  function pgUrl(lo, hi) {
    var w = G.card ? Math.floor(G.card.body.clientWidth || 0) : 0, q = [];
    q.push("unit=" + G.unit, "points=" + Math.max(50, Math.min(4000, w || 1000)));
    if (num(lo)) q.push("from=" + Math.max(0, Math.floor(lo)));
    if (num(hi)) q.push("to=" + Math.floor(hi));
    if (G.level === "project") return "/api/series/projects?" + q.join("&");
    q.unshift("p=" + encodeURIComponent(S.pid), "level=" + G.level);
    if (G.level !== "phase") q.push("key=" + encodeURIComponent(G.key || "build"));
    return "/api/series?" + q.join("&");
  }
  function pgDefaultKey(level) { // the program a Topics or Steps view opens on without a drill-down
    var progs = (S.tree && S.tree.programs) || [];
    var p = progs.filter(function (x) { return x.state === "active"; })[0] || progs.filter(function (x) { return x.state !== "queued"; }).pop() || progs[0];
    if (level === "step" && !p) return ["build", "build"];
    return p ? [p.key, p.slug || p.key] : [null, null];
  }
  function pgSet(level, key, keyName) { // change the view (selector, drill-down, breadcrumb)
    G.level = level;
    if (level === "topic" || level === "step") {
      if (key === undefined) {
        if (!G.key || (level === "topic" && G.key === "build")) { var d = pgDefaultKey(level); key = d[0]; keyName = d[1]; }
        else { key = G.key; keyName = G.keyName; }
      }
      G.key = key; G.keyName = keyName || key;
    }
    G.pid = S.pid; G.q = ""; G.folded = false; G.pickOpen = false;
    pgSave(); pgLoad(true);
  }
  function pgFindStep(id) { // tree row of a step id under the graph's program (or the build), for the details panel
    var progs = ((S.tree && S.tree.programs) || []).filter(function (p) { return G.key === "build" ? true : p.key === G.key; });
    for (var i = progs.length - 1; i >= 0; i--) {
      var p = progs[i], hit = null;
      (p.phases || []).forEach(function (ph) { (ph.steps || []).forEach(function (r) { var o = rowObj(r); if (o.id === id && o.state === "done") hit = o; }); });
      if (hit) return { key: p.key + "/" + id, program: p.slug, program_key: p.key, step: id, state: "done" };
    }
    return null;
  }
  function pgClick(d) { // drill-down: project → its phases → that phase's topics → that phase's steps
    var s = d && d.series;
    if (!s) return;
    if (s.key === "__others") { G.pickOpen = true; G.folded = true; G.q = ""; pgControls(); var b = G.host && G.host.querySelector(".pg-pick input[type=search]"); if (b) b.focus(); return; }
    if (G.level === "project") {
      if (s.key !== S.pid) { $("platform").value = s.key; G.level = "phase"; G.key = null; G.pid = null; pgSave(); selectPlatform(s.key); return; }
      pgSet("phase");
    } else if (G.level === "phase") pgSet("topic", s.key, s.name);
    else if (G.level === "topic") pgSet("step", G.key, G.keyName);
    else if (d.step && d.step[0]) { var sp = pgFindStep(d.step[0]); if (sp) pickStep(sp); }
  }
  function pgList() { // the series the chart draws: chosen ones, then "others"
    var all = pgAll(), chosen = pgChosen(), on = {}, t = now(), lo = G.data && num(G.data.from) ? G.data.from : null;
    chosen.forEach(function (k) { on[k] = true; });
    var list = all.filter(function (s) { return on[s.key]; }).map(function (s) {
      if (G.level === "topic" && s.projection && s.state !== "active") { // S007: archived/queued topics never project
        var c = {}; Object.keys(s).forEach(function (k) { c[k] = s[k]; }); c.projection = null; return c;
      }
      if (!s.flat) return s;
      var a = num(lo) ? lo : t - 86400; // flat series: a level line at its baseline over the visible range
      return { key: s.key, name: s.name, state: s.state, total: s.total, done: s.done, points: [[a, s.baseline], [t, s.baseline]], projection: null, expected: [] };
    });
    if (G.level === "phase" || G.level === "topic") {
      var o = pgOthers(all.filter(function (s) { return !on[s.key]; }), G.unit);
      if (o) list.push(o);
    }
    return list.concat(pgWhatif(all));
  }
  // S020: the open what-if preview (CONTROLS § 10.5) as two projections of the active phase (program), from
  // its current value to its end: dashed "now" (before) and dotted "with change" (after), finish in the legend.
  // what-if projects the active program's remaining steps, so it is drawn at the phase level only.
  function pgWhatif(all) {
    var w = G.whatif;
    if (!w || w.pid !== S.pid || G.level !== "phase") return [];
    var a = all.filter(function (s) { return s.state === "active"; })[0];
    if (!a) return [];
    var t = now(), p = a.points || [], last = p.length ? p[p.length - 1] : null;
    var v0 = a.projection && a.projection.from ? a.projection.from[1] : last ? last[1] : num(a.baseline) ? a.baseline : 0;
    var end = a.projection && a.projection.to ? a.projection.to[1] : G.unit === "count" ? a.total : 100;
    if (!num(v0) || !num(end)) return [];
    function one(side, key, label, style) {
      var f = side && num(side.finish) ? Math.max(side.finish, t) : null;
      return { key: key, name: label + ": " + (f ? "finish " + at(f, true) + " " + tzLabel(S.tz) : "no end (held)"), state: "whatif",
        points: [], slotKey: a.key, projStyle: style, expected: [],
        projection: f ? { from: [t, v0], to: [f, end], band: null } : null };
    }
    return [one(w.before, "__whatif_now", "Now", "dashed"), one(w.after, "__whatif_after", "With change", "dotted")];
  }
  function pgWhatifSet(w) { // w = {pid, before, after} while a preview is open, null when it closes
    G.whatif = w;
    if (G.chart || w) pgDraw(false);
  }
  function pgLabel(list) {
    var lv = PG_LEVELS.filter(function (l) { return l[0] === G.level; })[0][1], u = PG_UNITS.filter(function (x) { return x[0] === G.unit; })[0][1];
    var named = list.filter(function (s) { return s.key !== "__others"; }).map(function (s) {
      var p = s.points || [], v = p.length ? p[p.length - 1][1] : null;
      return s.name + " " + pgFmt(v) + (s.projection && s.projection.to ? ", projected finish " + at(s.projection.to[0], true) : "");
    });
    return "Progress line graph, " + lv + " level, " + u + ". " + (named.length ? named.slice(0, 8).join("; ") + (named.length > 8 ? "; and " + (named.length - 8) + " more" : "") : "No series.");
  }
  function pgDraw(rebuild) { pgDraw0(rebuild); if (G.ex) G.ex.update(); } // the explanation follows every redraw
  function pgExData() { // explain.js "pg": the series on screen, their last value and projected finish
    var list = G.data ? pgList() : [];
    return { fmt: pgFmt, series: list.filter(function (s) { return s.key !== "__others"; }).map(function (s) {
      var p = s.points || [];
      return { name: s.name, last: p.length ? p[p.length - 1][1] : null, finish: s.projection && s.projection.to ? s.projection.to[0] : null };
    }) };
  }
  function pgExView() { // Projects = all projects; Phases = the build; Topics of a phase; Steps of a topic
    if (G.level === "project") return { project: "", scope: { level: "project" }, zoom: G.zoom };
    var named = G.key && G.key !== "build" && (G.level === "topic" || G.level === "step");
    return { scope: named ? { level: G.level === "topic" ? "phase" : "topic", name: G.keyName || G.key } : { level: "build" }, zoom: G.zoom };
  }
  function pgDraw0(rebuild) { // rebuild: new chart (view changed); else update in place, keeping the zoom
    var LC = window.LoopCharts;
    if (!G.card || !LC) return;
    var d = G.data, list = d ? pgList() : [], sig = [S.pid, G.level, G.key, G.unit, G.range, S.tz].join("|");
    if (sig !== G.sig) rebuild = true;
    if (!d) return;
    if (!list.length || !list.some(function (s) { return (s.points || []).length || s.projection; })) {
      if (G.chart) { G.chart.destroy(); G.chart = null; }
      G.card.empty(G.level === "project" ? "No project has timed steps yet." : "No timed steps in this view yet.");
      return;
    }
    G.card.ready();
    // a zoomed (exact) answer holds only the window: keep the unzoomed domain as the chart's base
    var o = { waits: d.waits || [], steps: d.steps || null, now: num(d.now) ? Math.max(d.now, now()) : now(),
      xDomain: pgDomain() || (G.zoom && G.base ? G.base : null) };
    if (G.chart && !rebuild) {
      G.chart.update(list, o); G.chart.setLabel(pgLabel(list));
      if (!G.zoom) G.base = G.chart.domain();
      return;
    }
    if (G.chart) { G.chart.destroy(); G.chart = null; }
    G.sig = sig; G.zoom = null;
    var phone = window.matchMedia && window.matchMedia("(max-width: 480px)").matches;
    G.chart = LC.line(G.card.body, list, {
      label: pgLabel(list), tz: S.tz, fmtY: pgFmt, brush: true, height: phone ? 240 : 320,
      yTitle: G.unit === "count" ? "steps done" : G.unit === "time" ? "% of expected time" : "% of steps",
      yMin: 0, yMax: G.unit === "count" ? undefined : 100, empty: "No timed steps in this range.",
      waits: o.waits, steps: o.steps, now: o.now, xDomain: o.xDomain,
      onClick: pgClick,
      onZoom: function (z) {
        G.zoom = z.zoomed ? [z.from, z.to] : null;
        if (G.ex) G.ex.update();
        if (z.exact || !z.zoomed) pgLoad(false, z.zoomed ? z.from : null, z.zoomed ? z.to : null);
      },
    });
    G.base = G.chart.domain();
  }
  function pgMerge(d) { // live append: the new points after the last one held; false = needs a full refetch
    var old = G.data, by = {};
    if (!old || old.level !== d.level || old.unit !== d.unit) return false;
    pgSeries().forEach(function (s) { by[s.key] = s; });
    var ok = (d.series || []).every(function (s) { var o = by[s.key]; return o && o.total === s.total; });
    if (!ok) return false;
    (d.series || []).forEach(function (s) {
      var o = by[s.key], last = pgLast(o);
      (s.points || []).forEach(function (p) { if (p[0] > last) o.points.push(p); });
      ["projection", "done", "deferred", "state", "untimed_done", "baseline"].forEach(function (k) { if (k in s) o[k] = s[k]; });
      if ((s.expected || []).length >= (o.expected || []).length) o.expected = s.expected;
    });
    var seen = {}, waits = [];
    (old.waits || []).concat(d.waits || []).forEach(function (w) { // later answers carry the closed end of an open wait
      var k = w.from + "|" + w.kind;
      if (seen[k] !== undefined) waits[seen[k]] = w; else { seen[k] = waits.length; waits.push(w); }
    });
    old.waits = waits;
    ["now", "running", "version", "steps", "flat", "errors"].forEach(function (k) { if (k in d) old[k] = d[k]; });
    return true;
  }
  function pgLoad(rebuild, lo, hi, live) { // one fetch at a time; a request during it fetches again afterwards
    if (!G.card || (G.level !== "project" && !S.pid)) return;
    if (G.busy) { // the answer in flight is for the old view: drop it, then fetch again once it lands
      if (rebuild) G.seq++;
      G.again = { rebuild: rebuild || !!(G.again && G.again.rebuild), lo: lo, hi: hi, live: live && !(G.again && !G.again.live) };
      return;
    }
    var seq = ++G.seq, url, headers = { "Accept": "application/json" }, isLive = false;
    if (rebuild) { G.data = null; G.etag = null; G.card.loading(); }
    if (!num(lo) && !num(hi)) {
      var dom = pgDomain(), last = 0;
      pgSeries().forEach(function (s) { last = Math.max(last, pgLast(s)); });
      if (live && G.data && !G.zoom && last && last < now() - 2) { isLive = true; lo = last; }
      else if (dom) lo = dom[0];
    }
    url = pgUrl(lo, hi);
    if (!isLive && !num(hi) && G.etag && G.etag.url === url) headers["If-None-Match"] = G.etag.tag;
    G.busy = true;
    function done() {
      G.busy = false;
      var a = G.again; G.again = false;
      if (a) pgLoad(a.rebuild, a.lo, a.hi, a.live);
    }
    fetch(remoteUrl(url), { headers: remoteHeaders(headers) }).then(function (r) {
      if (r.status === 304) return null;
      if (!r.ok) return r.json().catch(function () { return {}; }).then(function (b) { throw new Error((b && b.error) || "series: HTTP " + r.status); });
      var tag = r.headers.get("ETag");
      return r.json().then(function (j) { return { d: j, tag: tag }; });
    }).then(function (res) {
      if (seq !== G.seq) return done();
      G.fetchedAt = Date.now();
      if (res) {
        var zoomedAnswer = num(hi);
        if (isLive && pgMerge(res.d)) { /* appended */ }
        else if (isLive) { G.busy = false; G.again = false; return pgLoad(false); }
        else {
          G.data = res.d;
          G.etag = !zoomedAnswer && res.tag ? { url: url, tag: res.tag } : null; // a zoomed answer is not the base one
        }
        pgDraw(rebuild);
        pgControls();
      } else if (G.data) pgDraw(false);
      done();
    }).catch(function (e) {
      if (seq === G.seq) {
        if (G.chart) { G.chart.destroy(); G.chart = null; G.sig = null; }
        G.card.error(e.message);
      }
      done();
    });
  }
  function pgLive() { // debounced: a burst of SSE events makes one fetch
    clearTimeout(G.liveTimer);
    G.liveTimer = setTimeout(function () {
      if (G.data) pgLoad(false, G.zoom ? G.zoom[0] : null, G.zoom ? G.zoom[1] : null, !G.zoom);
    }, 400);
  }
  function seg(parent, label, items, cur, fn) { // one-of-n buttons with aria-pressed
    var g = el("div", "pg-seg"); g.setAttribute("role", "group"); g.setAttribute("aria-label", label);
    items.forEach(function (it) {
      var b = el("button", "lc-btn", it[1]); b.type = "button";
      b.setAttribute("aria-pressed", it[0] === cur ? "true" : "false");
      b.addEventListener("click", function () { if (it[0] !== cur) fn(it[0]); });
      g.appendChild(b);
    });
    parent.appendChild(g);
  }
  function pgCrumbs(parent) { // All projects › project › phase › Steps
    var nav = el("nav", "pg-crumbs"); nav.setAttribute("aria-label", "Progress graph level");
    var plat = S.platforms.filter(function (p) { return p.id === S.pid; })[0], items = [["All projects", function () { pgSet("project"); }]];
    if (G.level !== "project") items.push([(plat && plat.name) || S.pid || "project", function () { pgSet("phase"); }]);
    if (G.level === "topic" || G.level === "step") items.push([G.key === "build" ? "build" : G.keyName || G.key, G.key === "build" ? null : function () { pgSet("topic", G.key, G.keyName); }]);
    if (G.level === "step") items.push(["Steps", null]);
    items.forEach(function (it, i) {
      if (i) nav.appendChild(el("span", "pg-sep muted", " › "));
      var last = i === items.length - 1;
      if (last || !it[1]) { var c = el("span", last ? "pg-here" : "", it[0]); if (last) c.setAttribute("aria-current", "page"); nav.appendChild(c); return; }
      var b = el("button", "linkish", it[0]); b.type = "button"; b.addEventListener("click", it[1]); nav.appendChild(b);
    });
    parent.appendChild(nav);
  }
  function pgPicker(parent) { // searchable series picker: checkboxes, active and most recent first
    if (G.level !== "phase" && G.level !== "topic") return;
    var all = pgAll(), chosen = pgChosen(), on = {};
    chosen.forEach(function (k) { on[k] = true; });
    var det = el("details", "pg-pick"); det.open = G.pickOpen;
    det.addEventListener("toggle", function () { G.pickOpen = det.open; });
    det.appendChild(el("summary", "lc-btn", "Series: " + chosen.length + " of " + all.length + (all.length > chosen.length ? " (rest in others)" : "")));
    var box = el("div", "pg-pick-box");
    var q = el("input"); q.type = "search"; q.placeholder = "search names"; q.value = G.q; q.setAttribute("aria-label", "Search series");
    var fl = el("label", "pg-fold"), fcb = el("input"); fcb.type = "checkbox"; fcb.checked = G.folded;
    fl.appendChild(fcb); fl.appendChild(document.createTextNode(" only those in others"));
    var acts = el("div", "pg-pick-acts");
    var ul = el("ul", "pg-pick-list");
    function save(keys) { G.chosen[pgCtx()] = keys; pgSave(); pgDraw(false); pgControls(); }
    function fill() {
      clear(ul);
      var t = G.q.toLowerCase(), shown = all.filter(function (s) {
        return (!G.folded || !on[s.key]) && (!t || (s.name + " " + s.key).toLowerCase().indexOf(t) >= 0);
      });
      shown.slice(0, 300).forEach(function (s) {
        var li = el("li"), lb = el("label"), cb = el("input"); cb.type = "checkbox"; cb.checked = !!on[s.key];
        cb.addEventListener("change", function () {
          var keys = chosen.filter(function (k) { return k !== s.key; });
          if (cb.checked) keys.push(s.key);
          save(keys);
        });
        lb.appendChild(cb);
        lb.appendChild(document.createTextNode(" " + s.name + (s.state === "active" ? " (active)" : s.state === "queued" ? " (queued)" : "") +
          " · " + (s.done || 0) + "/" + (s.total || 0)));
        li.appendChild(lb); ul.appendChild(li);
      });
      if (shown.length > 300) ul.appendChild(el("li", "muted", shown.length - 300 + " more: refine the search"));
      if (!shown.length) ul.appendChild(el("li", "muted", "No series match."));
    }
    var qt = null;
    q.addEventListener("input", function () { clearTimeout(qt); qt = setTimeout(function () { G.q = q.value; fill(); }, 150); });
    fcb.addEventListener("change", function () { G.folded = fcb.checked; fill(); });
    [["Default", function () { delete G.chosen[pgCtx()]; pgSave(); pgDraw(false); pgControls(); }],
     ["None", function () { save([]); }]].forEach(function (a) {
      var b = el("button", "linkish", a[0]); b.type = "button"; b.addEventListener("click", a[1]); acts.appendChild(b);
    });
    box.appendChild(q); box.appendChild(fl); box.appendChild(acts); box.appendChild(ul);
    det.appendChild(box); parent.appendChild(det);
    fill();
  }
  function pgControls() { // one row above the graph: level, unit, range, series picker; then the breadcrumb
    if (!G.ctl) return;
    var focus = document.activeElement && G.ctl.contains(document.activeElement) && document.activeElement.type === "search";
    clear(G.ctl);
    var row = el("div", "pg-row");
    seg(row, "Level", PG_LEVELS, G.level, function (v) { pgSet(v); });
    seg(row, "Unit", PG_UNITS, G.unit, function (v) { G.unit = v; pgSave(); pgLoad(true); });
    seg(row, "Range", PG_RANGES, G.range, function (v) { G.range = v; pgSave(); pgLoad(true); });
    pgPicker(row);
    G.ctl.appendChild(row);
    pgCrumbs(G.ctl);
    var d = G.data;
    if (d) {
      var info = [];
      if (d.series && d.series.length === 1 && d.series[0].untimed_done) info.push(d.series[0].untimed_done + " steps done before metrics began are the baseline");
      var defd = 0; pgSeries().forEach(function (s) { defd += s.deferred || 0; });
      if (defd) info.push(defd + " deferred");
      if ((d.errors || []).length) info.push(d.errors.length + " project(s) failed to load: " + d.errors.map(function (e) { return e.p; }).join(", "));
      if (info.length) G.ctl.appendChild(el("p", "muted small pg-info", info.join(" · ")));
    }
    if (focus) { var s = G.ctl.querySelector("input[type=search]"); if (s) { s.focus(); s.setSelectionRange(s.value.length, s.value.length); } }
  }
  function pgMount(root) { // the persistent host in the Progress group's "pg" slot; built once, kept across renderCharts()
    if (G.host && G.host.parentNode === root) return G.host;
    var LC = window.LoopCharts;
    G.host = el("div", "pg"); G.ctl = el("div", "pg-ctl");
    root.appendChild(G.host);
    if (!LC) { G.host.appendChild(el("p", "chart-empty", "Chart module missing.")); return G.host; }
    G.card = LC.chartCard(G.host, { id: "progress", title: "Progress", subtitle: "done over time, with projections", name: "progress" });
    G.card.el.classList.add("pg-card");
    G.ex = exAttach(G.card, "pg", pgExData, pgExView);
    G.card.el.insertBefore(G.ctl, G.card.el.querySelector(".lc-state"));
    if (G.pid && G.pid !== S.pid && G.level !== "project") { G.level = "phase"; G.key = null; }
    G.pid = S.pid;
    pgControls();
    pgLoad(true);
    return G.host;
  }
  document.addEventListener("loopster:tree", function () {
    if (!G.host) return;
    if (G.level !== "project" && G.pid !== S.pid) { // platform switched: start on its phases
      G.pid = S.pid; if (G.level !== "phase") { G.level = "phase"; G.key = null; } pgSave(); pgControls(); pgLoad(true); return;
    }
    if (G.data) pgLive(); else pgLoad(true);
  });
  document.addEventListener("loopster:log", function (ev) { // a wait starts or ends: refetch the bands
    var es = (ev.detail && ev.detail.events) || [], open = ((G.data && G.data.waits) || []).some(function (w) { return !num(w.to) || w.open; });
    if (G.data && es.some(function (e) { return e && (PG_WAIT_TYPES[e.type] || open); })) pgLive();
  });
  setInterval(function () { // the "now" end of projections moves; answers with projections live 60 s on the server
    if (!G.data || document.hidden || !G.card) return;
    if (Date.now() - G.fetchedAt > 60000) pgLoad(false, G.zoom ? G.zoom[0] : null, G.zoom ? G.zoom[1] : null);
  }, 15000);

  // ---------- Charts panel: every chart in its group (OWNER-UX § 3, 4.4 S001) ----------
  // Built once: title, group nav, one box per group (LoopCharts.CHART_GROUPS) with one slot per chart. Each
  // renderer clears and fills only its own slots: renderCharts the "ov-*" slots, renderDetails the "det-*"
  // slots, the progress graph keeps its "pg" slot (zoom and live state), Timeline and Activity their boxes.
  var CGS = { root: null, nav: null, slots: {} };
  function cgTitle(text) { return el("h3", "cg-title", text); }
  function cgMount() {
    var root = $("charts"), LC = window.LoopCharts;
    if (!root || !LC || !LC.CHART_GROUPS) return null;
    if (CGS.root === root && CGS.nav && CGS.nav.parentNode === root) return CGS;
    var keep = {}; // the Timeline and Activity boxes keep their element (lazy observer, Gantt zoom)
    LC.CHART_GROUPS.forEach(function (g) { if (g.dom && $(g.dom)) keep[g.dom] = $(g.dom); });
    clear(root); CGS = { root: root, nav: null, slots: {} };
    root.appendChild(el("h2", "panel-title", "Charts"));
    var nav = el("nav", "cg-nav"); nav.setAttribute("aria-label", "Chart groups");
    root.appendChild(nav); CGS.nav = nav;
    LC.CHART_GROUPS.forEach(function (g) {
      var id = LC.chartGroupDom(g), box = keep[id] || el("div");
      box.id = id; box.className = "cg cg-" + g.id + (g.chip ? " g-" + g.chip : "");
      box.setAttribute("role", "region"); box.setAttribute("aria-label", g.title + " charts");
      root.appendChild(box); // Timeline and Activity: their boxes are filled by renderTimeline / renderActivity
      if (g.slots.length) {
        box.appendChild(cgTitle(g.title));
        var body = box.appendChild(el("div", "cg-body"));
        g.slots.forEach(function (k) {
          var sc = LC.chartSlotChip(k), slot = el("div", "cg-slot cg-slot-" + k + (sc && sc !== g.chip ? " g-" + sc : ""));
          slot.setAttribute("data-slot", k); body.appendChild(slot); CGS.slots[k] = slot;
        });
      }
      var b = el("button", "chip cg-link" + (g.chip ? " g-" + g.chip : ""), g.title); b.type = "button";
      b.setAttribute("aria-label", "Go to the " + g.title + " charts");
      b.addEventListener("click", function () {
        var t = $(id); if (!t) return;
        if (t.scrollIntoView) t.scrollIntoView({ block: "start" });
        if (!t.hasAttribute("tabindex")) t.tabIndex = -1;
        if (t.focus) t.focus({ preventScroll: true });
      });
      nav.appendChild(b);
    });
    return CGS;
  }
  function renderCharts() {
    var root = $("charts"); if (!root) return;
    var cg = cgMount();
    if (!cg) { clear(root); root.appendChild(el("h2", "panel-title", "Charts")); root.appendChild(el("p", "chart-empty", "Chart module missing.")); return; }
    pgMount(cg.slots.pg);
    ovDestroy();
    Object.keys(cg.slots).forEach(function (k) { if (k.indexOf("ov-") === 0) clear(cg.slots[k]); });
    if (G.tz !== null && G.tz !== S.tz) pgDraw(true);
    G.tz = S.tz;
    var ser = S.tree && S.tree.aggregates && S.tree.aggregates.series;
    if (!ser) { cg.slots["ov-burndown"].appendChild(el("p", "chart-empty", !S.tree ? "Loading…" : "No chart data for this project.")); return; }
    if (OV.burn && (OV.burn.pid !== S.pid || OV.burn.ver !== S.treeEtag)) ovBurnLoad(); // keep the old lines until the new answer lands
    OV_CHARTS.forEach(function (c) { c[1](cg.slots["ov-" + c[0]], ser).id = c[0]; });
  }
  document.addEventListener("loopster:tree", function () { renderCharts(); }); // charts.js frames redraw themselves on resize

  // ---------- Timeline and Activity sections (S018; CHARTS § 3 charts 25–26, § 8.1, § 8.4) ----------
  // Timeline: Gantt of step attempts (/api/timeline), lanes = phases of the build or topics of one phase,
  // wait bands, zoom kept across live updates, click → the step's details. Activity: steps done by hour × day
  // (tree aggregates.series.activity, UTC cells shifted to the chosen zone). A hidden section is not rendered.
  var LS_TL = "loopster.timeline";
  var TL = { chart: null, card: null, key: null, data: null, ver: null, seq: 0, zoom: null, pid: null, ex: null };
  var ACT = { chart: null, card: null };
  // Lazy sections (S021): Timeline and Activity sit below the fold. They draw (and Timeline fetches) only when
  // their section is within 400 px of the viewport; an update that arrives while one is off screen waits for it.
  var LAZY = { io: null, seen: {}, pend: {} };
  function lazyWait(root, title, fn) { // true = deferred until root comes into view
    if (!window.IntersectionObserver || !root.id) return false;
    if (!root.firstChild) { // an empty panel is display:none and would never intersect
      root.appendChild(cgTitle(title)); root.appendChild(el("p", "chart-empty", "Loading…"));
    }
    if (!LAZY.io) LAZY.io = new IntersectionObserver(function (es) {
      es.forEach(function (e) {
        var id = e.target.id, f = LAZY.pend[id];
        LAZY.seen[id] = e.isIntersecting;
        if (e.isIntersecting && f) { LAZY.pend[id] = null; f(); }
      });
    }, { rootMargin: "400px 0px" });
    if (!(root.id in LAZY.seen)) { LAZY.seen[root.id] = false; LAZY.io.observe(root); } // first callback says
    if (LAZY.seen[root.id]) return false;
    LAZY.pend[root.id] = fn;
    return true;
  }
  function tlSection() { cgMount(); var s = section("timeline", "Timeline", $("parked")); s.classList.add("g-timeline"); return s; } // a group box of #charts
  function actSection() { cgMount(); var s = section("activity", "Activity", $("parked")); s.classList.add("g-activity"); return s; }
  function tlKeyDefault() { var p = ((S.tree && S.tree.programs) || []).filter(function (x) { return x.state === "active"; })[0]; return p ? p.key : "build"; }
  function tlKeyValid(k) {
    return k === "build" || ((S.tree && S.tree.programs) || []).some(function (p) { return p.key === k; });
  }
  // § 23.4 (4.10 S023): Timeline "Colour by: state | provider", per browser and in the deep link as tcolor=provider
  var LS_TLC = "loopster.timeline.color";
  function tlColor() {
    if (!provOn()) return "state";
    var m = /(?:^#|&)tcolor=([^&]*)/.exec(location.hash || "");
    return (m ? m[1] : load(LS_TLC)) === "provider" ? "provider" : "state";
  }
  function tlColorSet(v) {
    store(LS_TLC, v);
    var it = String(location.hash || "").replace(/^#/, "").split("&").filter(function (x) { return x && !/^tcolor=/.test(x); });
    if (v === "provider") it.push("tcolor=provider");
    try { history.replaceState(null, "", location.pathname + location.search + (it.length ? "#" + it.join("&") : "")); } catch (e) { /* kept per browser */ }
  }
  function tlProv() { // the gantt's provider colouring: attempt N of a step → its provider (the step's rows of the tree)
    if (tlColor() !== "provider") return null;
    var LC = window.LoopCharts, by = {};
    ((S.tree && S.tree.programs) || []).forEach(function (p) {
      (p.phases || []).forEach(function (ph) { (ph.steps || []).forEach(function (r) { var o = rowObj(r); by[p.key + "/" + o.id] = o; }); });
    });
    function stepOf(a, lane) { return by[String((lane && lane.key) || "").split("#")[0] + "/" + a[6]] || null; }
    return { names: provNames(),
      bar: function (a, lane) { return LC.provOfAttempt(stepOf(a, lane), a[5] || 1, a[3]); },
      step: function (a, lane) { var o = stepOf(a, lane); return (o && o.provider) || LC.provOfAttempt(o, a[5] || 1); } };
  }
  function tlDestroy() {
    if (TL.chart) { try { TL.chart.destroy(); } catch (e) { /* gone */ } TL.chart = null; }
    if (TL.card) { TL.card.destroy(); TL.card = null; }
    TL.ex = null;
  }
  function tlFindStep(lane, id) { // tree row of an attempt's step: lane = program (build) or topic (one phase)
    var progs = (S.tree && S.tree.programs) || [], pk = TL.key === "build" ? (TL.data.lanes[lane] || {}).key : TL.key;
    var p = progs.filter(function (x) { return x.key === pk; })[0], hit = null;
    if (!p) return null;
    (p.phases || []).forEach(function (ph) { (ph.steps || []).forEach(function (r) { var o = rowObj(r); if (o.id === id) hit = o; }); });
    return hit ? { key: p.key + "/" + id, program: p.slug, program_key: p.key, step: id, state: hit.state } : null;
  }
  function tlClick(d) {
    var a = d && d.attempt;
    if (!a || !TL.data) return;
    var sp = tlFindStep(a[0], a[6]);
    if (!sp) return;
    pickStep(sp, null, "work"); // the Step dialog (OWNER-UX § 6j) at its Work tab (§ 6f)
  }
  function tlLabel(d) {
    var n = (d.attempts || []).length, w = (d.waits || []).length;
    return "Timeline of " + n + " step attempt" + (n === 1 ? "" : "s") + " in " + d.lanes.length +
      (TL.key === "build" ? " phases" : " topics") + (w ? ", " + w + " wait band" + (w === 1 ? "" : "s") : "") +
      (d.capped ? " (newest 4,000 attempts)" : "") + "; times in " + tzLabel(S.tz);
  }
  function tlClip(d) { // waits only where attempts ran (loopster.log holds every wait since Loopster began), clipped to that span
    var lo = Infinity, hi = -Infinity, t = num(d.now) ? d.now : now();
    d.attempts.forEach(function (a) { if (num(a[1])) { lo = Math.min(lo, a[1]); hi = Math.max(hi, num(a[2]) ? a[2] : t); } });
    if (!(hi > lo)) return d;
    var c = {}; Object.keys(d).forEach(function (k) { c[k] = d[k]; });
    c.waits = (d.waits || []).filter(function (w) { return num(w.from) && w.from < hi && (num(w.to) ? w.to : t) > lo; }).map(function (w) {
      var x = {}; Object.keys(w).forEach(function (k) { x[k] = w[k]; });
      x.from = Math.max(w.from, lo); if (num(w.to)) x.to = Math.min(w.to, hi); else if (hi < t) x.to = hi;
      return x;
    });
    return c;
  }
  function tlDraw() {
    var LC = window.LoopCharts, d = TL.data;
    if (!TL.card || !LC) return;
    if (!d || !d.lanes || !d.lanes.length || !(d.attempts || []).length) {
      if (TL.chart) { try { TL.chart.destroy(); } catch (e) { /* gone */ } TL.chart = null; }
      TL.card.empty(!d ? "Loading…" : "No step attempts recorded for " + (TL.key === "build" ? "this build" : "this phase") + " yet.");
      return;
    }
    TL.card.ready();
    d = tlClip(d);
    var pv = tlProv();
    if (TL.chart) { TL.chart.setProv && TL.chart.setProv(pv); TL.chart.setLabel && TL.chart.setLabel(tlLabel(d)); TL.chart.update(d); return; } // keeps the zoom
    TL.chart = LC.gantt(TL.card.body, d, { tz: S.tz, laneWidth: 160, label: tlLabel(d), onClick: tlClick, stepLabel: tlStepLabel, prov: pv,
      onZoom: function (z) { TL.zoom = z && z.zoomed ? [z.from, z.to] : null; if (TL.ex) TL.ex.update(); } });
    if (TL.zoom) TL.chart.zoom(TL.zoom);
    if (TL.ex) TL.ex.update();
  }
  function tlStepLabel(id, lane) { // § 6h: a sub-step's bar names its path; the lane key is "<program key>#<topic>"
    var pk = String((lane && lane.key) || "").split("#")[0];
    var p = ((S.tree && S.tree.programs) || []).filter(function (x) { return x.key === pk; })[0];
    return p ? stepPath(p, id) : id;
  }
  function tlExData() { // what the Timeline explanation reads (4.4 S005): the drawn data, waits clipped like the chart
    var d = TL.data && TL.data.attempts ? tlClip(TL.data) : {}, c = {};
    Object.keys(d).forEach(function (k) { c[k] = d[k]; });
    c.key = TL.key;
    return c;
  }
  function tlExView() {
    var p = ((S.tree && S.tree.programs) || []).filter(function (x) { return x.key === TL.key; })[0];
    return { scope: TL.key === "build" || !p ? { level: "build" } : { level: "phase", name: p.slug }, zoom: TL.zoom };
  }
  function tlLoad() {
    if (!S.pid || !TL.key) return;
    var seq = ++TL.seq, ver = S.pid + "|" + TL.key + "|" + (S.treeEtag || "");
    api("/api/timeline?p=" + encodeURIComponent(S.pid) + "&key=" + encodeURIComponent(TL.key)).then(function (d) {
      if (seq !== TL.seq) return;
      TL.data = d; TL.ver = ver; tlDraw();
    }).catch(function (e) {
      if (seq !== TL.seq) return;
      if (TL.card) TL.card.error(e.message);
    });
  }
  function renderTimeline() {
    var root = tlSection();
    if (!chipOn.timeline) { tlDestroy(); clear(root); TL.ver = null; return; }
    if (lazyWait(root, "Timeline", renderTimeline)) return;
    if (!S.tree || !window.LoopCharts) { tlDestroy(); clear(root); root.appendChild(cgTitle("Timeline")); root.appendChild(el("p", "chart-empty", !S.tree ? "Loading…" : "Chart module missing.")); return; }
    var saved = null;
    try { saved = JSON.parse(load(LS_TL) || "null"); } catch (e) { saved = null; }
    var want = saved && saved[S.pid] && tlKeyValid(saved[S.pid]) ? saved[S.pid] : tlKeyDefault();
    if (TL.pid !== S.pid || TL.key !== want) { TL.pid = S.pid; TL.key = want; TL.data = null; TL.zoom = null; TL.ver = null; tlDestroy(); }
    if (TL.pvOn !== provOn()) { TL.pvOn = provOn(); tlDestroy(); } // the toggle appears or goes with the badges
    if (!TL.card) {
      clear(root);
      root.appendChild(cgTitle("Timeline"));
      var bar = el("div", "tl-bar"), lab = el("label", null, "Lanes "), sel = el("select");
      sel.id = "tl-key";
      var ob = el("option", null, "Phases of the build"); ob.value = "build"; sel.appendChild(ob);
      S.tree.programs.forEach(function (p) {
        var o = el("option", null, "Topics of " + p.slug + (p.state === "active" ? " (active)" : p.state === "queued" ? " (queued)" : ""));
        o.value = p.key; sel.appendChild(o);
      });
      sel.value = TL.key;
      sel.addEventListener("change", function () {
        var m = null;
        try { m = JSON.parse(load(LS_TL) || "null"); } catch (e) { m = null; }
        if (!m || typeof m !== "object") m = {};
        m[S.pid] = sel.value; store(LS_TL, JSON.stringify(m));
        renderTimeline();
      });
      lab.appendChild(sel); bar.appendChild(lab);
      if (TL.pvOn) {
        var clab = el("label", "tl-color", "Colour by "), csel = el("select");
        csel.id = "tl-color";
        [["state", "state"], ["provider", "provider"]].forEach(function (c) { var o = el("option", null, c[1]); o.value = c[0]; csel.appendChild(o); });
        csel.value = tlColor();
        csel.addEventListener("change", function () { tlColorSet(csel.value); tlDraw(); });
        clab.appendChild(csel); bar.appendChild(clab);
      }
      bar.appendChild(el("span", "muted", "Drag to zoom, double-click to reset; click an attempt to open its step."));
      root.appendChild(bar);
      TL.card = window.LoopCharts.chartCard(root, { id: "timeline", title: "Step attempts over time",
        subtitle: "One bar per attempt, coloured by model · effort; ✓ done, ↻ retried, ↑ escalated, ✕ failed, ⏸ waiting, ▶ running; shaded = waits", name: "Timeline" });
      TL.card.loading();
      TL.ex = exAttach(TL.card, "timeline", tlExData, tlExView);
    }
    if (TL.chart && TL.chart.setTz) TL.chart.setTz(S.tz);
    if (TL.ex) TL.ex.update();
    var ver = S.pid + "|" + TL.key + "|" + (S.treeEtag || "");
    if (TL.ver !== ver) tlLoad(); else tlDraw();
  }
  function renderActivity() {
    var root = actSection(), LC = window.LoopCharts;
    if (chipOn.activity && lazyWait(root, "Activity", renderActivity)) return;
    if (ACT.chart) { try { ACT.chart.destroy(); } catch (e) { /* gone */ } ACT.chart = null; }
    if (ACT.card) { ACT.card.destroy(); ACT.card = null; }
    clear(root);
    if (!chipOn.activity) return;
    root.appendChild(cgTitle("Activity"));
    var ser = S.tree && S.tree.aggregates && S.tree.aggregates.series;
    if (!ser || !LC) { root.appendChild(el("p", "chart-empty", !S.tree ? "Loading…" : ser ? "Chart module missing." : "No activity data for this project.")); return; }
    var cells = ser.activity || [], total = 0;
    cells.forEach(function (c) { total += +c[2] || 0; });
    ACT.card = LC.chartCard(root, { id: "activity", title: "Steps done by hour and day",
      subtitle: "Last 28 days, hours in " + tzLabel(S.tz) + "; darker = more steps done (legend below)", name: "Activity" });
    exAttach(ACT.card, "activity", function () { return { cells: cells, days: 28 }; });
    if (!total) { ACT.card.empty("No steps finished in the last 28 days."); return; }
    ACT.card.ready();
    try {
      ACT.chart = LC.heatmap(ACT.card.body, cells, { tz: S.tz, days: 28,
        label: "Activity heatmap: " + total + " steps done in the last 28 days by hour of day in " + tzLabel(S.tz) });
    } catch (e) { ACT.card.error(e.message); }
  }
  document.addEventListener("loopster:tree", function () { renderTimeline(); renderActivity(); });
  document.addEventListener("loopster:log", function (ev) { // a wait starts or ends: refetch the Gantt's bands
    var es = (ev.detail && ev.detail.events) || [];
    if (TL.card && es.some(function (e) { return e && PG_WAIT_TYPES[e.type]; })) tlLoad();
  });
  document.addEventListener("loopster:chips", function () { renderTimeline(); renderActivity(); });

  // ---------- logs: live loopster.log events, owner queue, deferred (PLAN § 8.8) ----------
  var LOG_CAP = 500;
  var LOG = { events: [], paused: false, held: 0, older: [], olderQ: null, olderSeq: 0 }; // older: matching events before the window (S009)
  var EVENT_CLS = { stuck: "st-bad", env_fault: "st-bad", usage_wait: "st-warn", deferred: "st-warn", escalation: "st-warn",
    fable_fallback: "st-warn", no_progress: "st-warn", step_done: "st-ok", program_archived: "st-ok", iteration_start: "st-run",
    blocked: "st-bad", waiting_blocked: "st-bad", park_failed: "st-bad", connection: "st-warn", skip_ahead: "st-warn",
    same_fault: "st-warn", blocked_check: "st-warn", unblocked: "st-ok", unpark: "st-ok" }; // FEATURES § 14.10
  function typeWord(t) { return String(t).replace(/^program_/, "phase_").replace(/_/g, " "); }
  function addEvents(list) { // oldest first; a refetch and the live stream may overlap, so drop repeats
    var seen = {};
    function key(e) { return e.t + "|" + e.type + "|" + e.text; }
    LOG.events.forEach(function (e) { seen[key(e)] = true; });
    (list || []).forEach(function (e) { if (!seen[key(e)]) { seen[key(e)] = true; LOG.events.push(e); } });
    LOG.events.sort(function (a, b) { return (a.t || 0) - (b.t || 0); });
    LOG.events = LOG.events.slice(-LOG_CAP);
    if (!LOG.paused) renderLogList(); else { LOG.held++; logPauseText(); }
    logBadge();
    if (STEP.pick && STEP.tab === "log") renderStep();
    Object.keys(SPIN).forEach(function (id) { if (SPIN[id].tab === "log" && SPIN[id].pick) secRefresh(id); }); // pinned Steps' Log tab
  }
  function loadLog() {
    var pid = S.pid;
    if (!pid) return;
    api("/api/log?p=" + encodeURIComponent(pid) + "&n=" + LOG_CAP).then(function (d) {
      if (pid === S.pid) addEvents(d.events);
    }).catch(function (e) { notice(e.message); });
  }
  function resetLogs() {
    var D = window.LoopCardDialog;
    if (D && D.isOpen() && /^(step:|logs$|finished$)/.test(D.key() || "")) D.close(); // another project: its dialogs go
    LOG.events = []; LOG.older = []; LOG.olderQ = null; LOG.olderSeq++; LOG.held = 0; STEP.pick = null; STEP.data = null; STEP.seq++;
    Object.keys(SPIN).forEach(function (id) { SPIN[id].seq++; SPIN[id].pick = null; SPIN[id].data = null; SPIN[id].error = null; }); // another project
    logBadge();
  }
  // ---------- the Logs dialog (OWNER-UX § 6j): the panel's Logs button carries #logs-badge, new problems (§ 6k.3 4) ----------
  function logSeenKey() { return "loopster.logseen." + (S.pid || ""); }
  function logNew() { var D = window.LoopCardDialog; return D ? D.newProblems(LOG.events, Number(load(logSeenKey()) || 0)) : 0; }
  function logBadge() {
    var D = window.LoopCardDialog; if (!D) return;
    if (D.key() === "logs" || (window.LoopPanel && window.LoopPanel.isPinned("logs"))) store(logSeenKey(), String(now()));
    if (window.LoopPanel) window.LoopPanel.renderButtons(); // the Logs button and its #logs-badge (count, words)
  }
  function openLogs() {
    var o = logsSpec(); if (!o) return;
    LOG.paused = false; LOG.held = 0;
    window.LoopCardDialog.open(o);
    logBadge();
  }
  function logsSpec() {
    var D = window.LoopCardDialog; if (!D) return null;
    return { key: "logs", dlg: function () { return fltDlg("logs", { dlg: "logs" }); },
      title: function () { return D.title("Logs"); },
      stamp: cdlStamp,
      render: function (body) { cdlLiveReset(); renderLogs(body); },
      refocus: function () { return lpBtn("logs"); } };
  }
  function logPauseText() {
    var b = $("log-pause"); if (!b) return;
    b.textContent = LOG.paused ? "▶ Follow live" + (LOG.held ? " (" + LOG.held + " new)" : "") : "⏸ Pause";
    b.setAttribute("aria-pressed", LOG.paused ? "true" : "false");
  }
  function renderLogs(root) { // inside the Logs dialog; the skeleton stays, so a live event never closes the open filter
    if (!root) {
      if (window.LoopCardDialog && window.LoopCardDialog.key() === "logs") window.LoopCardDialog.refresh();
      if (window.LoopPanel) window.LoopPanel.refresh("logs");
      return;
    }
    var head = el("div", "panel-head"), progs = {};
    ((S.tree && S.tree.programs) || []).forEach(function (p) { if (p.slug) progs[p.slug] = 1; });
    LOG.events.forEach(function (e) { if (e.program) progs[e.program] = 1; });
    var zone = " (times in the zone chosen in the left panel)";
    var fcount = fltBar(root, "logs", [ // OWNER-UX § 6j (filters.js logMatch); older events come from /api/log
      ["q", "Search", "Shows events whose text contains this", "text", "text"],
      ["kind", "Event kind", "Shows only events of this kind; errors only = stuck, environment faults, blocked, parked, deferred and no progress", "select",
        window.LoopFilters.LOG_KINDS.map(function (k) { return [k[0], k[1]]; })],
      ["phase", "Phase", "Shows only events of this phase (program)", "select", Object.keys(progs).sort().map(function (v) { return [v, v]; })],
      ["sid", "Step", "Shows only events of this step and of the steps inserted under it (S009 also shows S009a, S009dx)", "text", "e.g. S009"],
      ["from", "From", "Shows events at or after this time" + zone + "; older events are fetched from the server", "date"],
      ["to", "To", "Shows events at or before this time" + zone, "date"]
    ], function () { renderLogs(); }); // the whole dialog, so clear-all resets the fields too (scroll kept)
    fcount.id = "log-count";
    var pz = el("button", "chip", ""); pz.type = "button"; pz.id = "log-pause";
    pz.title = "Pause the live tail to read; new events are kept and shown when you follow live again";
    pz.addEventListener("click", function () { LOG.paused = !LOG.paused; if (!LOG.paused) { LOG.held = 0; renderLogList(); } logPauseText(); });
    head.appendChild(pz); root.insertBefore(head, root.firstChild);
    var list = el("ol", "log"); list.id = "log-list"; list.tabIndex = 0; list.setAttribute("aria-label", "Log events, newest first");
    root.appendChild(list);
    var side = el("div"); side.id = "log-side"; root.appendChild(side);
    logPauseText(); renderLogList(); renderLogSide(); logOlder();
  }
  function logOlder() { // a filter over a full window also searches the log before it (server since/until/kind)
    var LF = window.LoopFilters, pid = S.pid;
    var oldest = LOG.events.length ? LOG.events[0].t : null;
    var q = LF.olderQuery(fltGet("logs"), oldest, LOG.events.length >= LOG_CAP, S.tz);
    if (q === LOG.olderQ) return;
    LOG.olderQ = q; LOG.older = []; var seq = ++LOG.olderSeq;
    if (!q || !pid) { renderLogList(); return; }
    api("/api/log?p=" + encodeURIComponent(pid) + "&n=" + LOG_CAP + q).then(function (d) {
      if (seq !== LOG.olderSeq || pid !== S.pid) return;
      LOG.older = (d.events || []).filter(function (e) { return e.t < oldest; }); renderLogList();
    }).catch(function (e) { notice(e.message); });
  }
  function renderLogList() {
    var list = $("log-list"), LF = window.LoopFilters, LD = window.LoopCardDialog;
    if (!list) return;
    var all = LOG.older.concat(LOG.events), f = fltGet("logs");
    var rows = all.filter(function (e) { return LF.logMatch(e, f, { tz: S.tz, stepOf: function (x) { return LD ? LD.logStep(x) : x.step; } }); });
    var top = list.scrollTop, height = list.scrollHeight;
    clear(list);
    for (var i = rows.length - 1; i >= 0; i--) {
      var e = rows[i], li = el("li", "log-row");
      li.appendChild(el("span", "log-time muted", at(e.t)));
      li.appendChild(el("span", "log-type " + (EVENT_CLS[e.type] || "st-muted"), typeWord(e.type)));
      li.appendChild(el("span", "log-text", (e.program ? "[" + e.program + "] " : "") + e.text));
      logStepButton(li, e);
      list.appendChild(li);
    }
    if (top > 0) list.scrollTop = top + list.scrollHeight - height; // a reader who scrolled down keeps their place
    $("log-count").textContent = !all.length ? "No log events." : LF.countText(rows.length, all.length) + " events, newest first (the page keeps the last " +
      LOG_CAP + (LOG.older.length ? "; " + LOG.older.length + " older matching events fetched from the log" : "") + ")";
  }
  function logStepButton(li, e) { // a log line that names a step opens it (stacked over Logs: ← Back)
    var id = window.LoopCardDialog ? window.LoopCardDialog.logStep(e) : null;
    var progKey = null;
    if (e.program) ((S.tree && S.tree.programs) || []).forEach(function (p) { if (p.slug === e.program || p.key === e.program) progKey = progKey || p.key; });
    var sp = id ? stepSpec(id, progKey) : null;
    if (!sp) return;
    var b = el("button", "linkish small log-step", "Step " + id + " ⤢"); b.type = "button";
    b.setAttribute("aria-haspopup", "dialog"); b.setAttribute("aria-label", "Open step " + id);
    b.addEventListener("click", function () { pickStep(sp, b); });
    li.appendChild(b);
  }
  function renderLogSide() {
    var root = $("log-side"); if (!root) return;
    clear(root);
    var queue = (S.tree && S.tree.owner_queue) || [];
    root.appendChild(el("h3", "det-sub", "Owner queue (" + queue.length + ")"));
    if (!queue.length) note(root, S.tree ? "Nothing waits for the owner." : "Loading…");
    var ul = el("ul", "queue-lines");
    queue.forEach(function (l) { ul.appendChild(el("li", null, l.replace(/^- /, ""))); });
    root.appendChild(ul);
    var deferred = [];
    ((S.tree && S.tree.programs) || []).forEach(function (p) {
      (p.phases || []).forEach(function (ph) {
        (ph.steps || []).forEach(function (r) {
          var o = rowObj(r);
          if (o.state === "deferred") deferred.push({ p: p, o: o });
        });
      });
    });
    root.appendChild(el("h3", "det-sub", "Deferred steps (" + deferred.length + ")"));
    if (!deferred.length) note(root, S.tree ? "No deferred step." : "Loading…");
    var dl = el("ul", "queue-lines");
    deferred.forEach(function (d) {
      var li = el("li"), b = el("button", "linkish", d.o.id); b.type = "button";
      b.setAttribute("aria-haspopup", "dialog");
      b.addEventListener("click", function () {
        pickStep({ key: d.p.key + "/" + d.o.id, program: d.p.slug, program_key: d.p.key, step: d.o.id, state: d.o.state }, b);
      });
      li.appendChild(b); li.appendChild(el("span", null, " " + d.p.slug + " — " + (d.o.name || "")));
      dl.appendChild(li);
    });
    root.appendChild(dl);
  }

  // ---------- one step: task text, PROGRESS entries, commits (/api/step) ----------
  var STEP = { pick: null, data: null, error: null, seq: 0, msg: null, tab: "overview", opener: null };
  function loadStep() { loadStepState(STEP, renderStep); }
  function loadStepState(st, done) { // st: the Step dialog's STEP or a pinned Step's own state (4.4 S012)
    var sp = st.pick, seq = ++st.seq;
    if (!sp || !S.pid) return;
    st.loading = true;
    api("/api/step?p=" + encodeURIComponent(S.pid) + "&program=" + encodeURIComponent(sp.program_key) +
        "&step=" + encodeURIComponent(sp.step)).then(function (d) {
      if (seq !== st.seq) return;
      st.loading = false; st.data = d; st.error = null; done();
    }).catch(function (e) {
      if (seq !== st.seq) return;
      st.loading = false; st.error = e.message; done();
    });
  }
  // ---------- pinned Steps (OWNER-UX § 6k): step:<program key>/<id> follows its id, step:current the running step ----------
  var SPIN = {}; // pin id → {pick, data, error, seq, tab, loading}
  function stepPinState(id) { return SPIN[id] || (SPIN[id] = { pick: null, data: null, error: null, seq: 0, tab: "overview", loading: false }); }
  function pickId(pk) { return pk ? pk.program_key + "/" + pk.step : ""; }
  function stepPinPick(q) {
    if (q.current) { var cur = S.snap && S.snap.current; return cur && cur.id ? stepSpec(cur.id) : null; }
    return stepSpec(q.step, q.program_key) ||
      { key: q.program_key + "/" + q.step, program: q.program_key, program_key: q.program_key, step: q.step, state: null, name: "" };
  }
  function loadStepPin(id) { // a new running step (step:current) starts on its Overview with fresh data
    var LP = window.LoopPanel, q = LP && LP.parseStepPin(id); if (!q) return;
    var st = stepPinState(id), pk = stepPinPick(q);
    if (!pk) { if (st.pick) { st.pick = null; st.data = null; st.error = null; secRefresh(id); } return; }
    if (!st.pick || pickId(st.pick) !== pickId(pk)) { st.data = null; st.error = null; if (st.pick) st.tab = "overview"; }
    st.pick = pk;
    loadStepState(st, function () { secRefresh(id); });
  }
  function loadStepPins() { // live updates: every pinned Step (and an open dialog of one) reads its step again
    var LP = window.LoopPanel, D = window.LoopCardDialog; if (!LP) return;
    var ids = LP.stepPins(LP.pins()), k = D && D.key();
    if (k && LP.parseStepPin(k) && SPIN[k] && ids.indexOf(k) < 0) ids.push(k);
    ids.forEach(loadStepPin);
  }
  function stepPinSpec(id) {
    var LP = window.LoopPanel, D = window.LoopCardDialog, q = LP && LP.parseStepPin(id); if (!q || !D) return null;
    var st = stepPinState(id);
    return { key: id,
      title: function () {
        var pk = st.pick || stepPinPick(q);
        var t = q.current ? "Current step" + (pk ? " — " + pk.step + (pk.name ? " " + pk.name : "") : "")
          : "Step " + (pk ? pk.step + (pk.name ? " — " + pk.name : "") : q.step);
        return D.title(t);
      },
      stamp: cdlStamp,
      render: function (body) {
        var pk = stepPinPick(q);
        if (!pk) { note(body, q.current ? "No step is running now. This section shows the running step as soon as one starts." : "Loading…"); return; }
        if (!st.pick || pickId(st.pick) !== pickId(pk) || (!st.data && !st.error && !st.loading)) loadStepPin(id);
        cdlLiveReset(); stepBody(body, st.pick || pk, st, function () { secRefresh(id); });
      } };
  }
  function stepPinFromDialog(o) { // 📌 in a Step dialog: the pin starts with the dialog's tab and data
    var LP = window.LoopPanel, q = LP && LP.parseStepPin(o.key); if (!q || q.current || !STEP.pick) return;
    var st = stepPinState(o.key);
    st.pick = STEP.pick; st.data = STEP.data; st.error = STEP.error; st.tab = STEP.tab;
  }
  var STEP_TABS = [["overview", "Overview"], ["work", "Work"], ["how", "How it went"], ["progress", "PROGRESS entries"], ["commits", "Commits"], ["log", "Log"]];
  function stepKey(pk) { return "step:" + pk.program_key + "/" + pk.step; }
  function openStepDialog(sp, opener, tab) { // the Step dialog (OWNER-UX § 6j); opened inside another dialog it stacks (← Back)
    var D = window.LoopCardDialog; if (!D) return;
    var pk = sp, k = stepKey(pk);
    if (!STEP.pick || stepKey(STEP.pick) !== k) STEP.tab = "overview";
    if (tab) STEP.tab = tab;
    STEP.pick = pk; STEP.data = null; STEP.error = null;
    var o = { key: k,
      dlg: function () { return fltDlg("step", { dlg: "step", prog: pk.program_key, step: pk.step, tab: STEP.tab !== "overview" ? STEP.tab : null }); },
      title: function () { return D.title("Step " + stepNest(pk).path + (pk.name ? " — " + pk.name : "")); },
      stamp: cdlStamp,
      render: function (body) {
        if (STEP.pick !== pk) { STEP.pick = pk; STEP.data = null; STEP.error = null; T.sel = pk.key; loadStep(); } // ← Back to an earlier step
        cdlLiveReset(); stepBody(body, pk);
      },
      refocus: stepRefocus(pk, opener) }; // 📌 pins step:<program key>/<id>: the pinned Step follows its id (4.4 S012)
    D.open(o);
    loadStep();
  }
  function stepDotLine(pk) { // § 6l: the Step dialog's state in words beside its dot
    var t = S.tree, p = null, o = null;
    ((t && t.programs) || []).forEach(function (x) { if (!p && x.key === pk.program_key) p = x; });
    if (!p) return null;
    (p.phases || []).forEach(function (ph) { (ph.steps || []).forEach(function (r) { if (!o) { var y = stepObj(p, r); if (y.id === pk.step) o = y; } }); });
    var d = o && dotState(p, o);
    if (!d) return null;
    var line = el("p", "step-state-line"), dot = el("span", "sdot sd-" + d.key);
    dot.setAttribute("data-state", d.key); dot.setAttribute("aria-hidden", "true");
    line.appendChild(dot); line.appendChild(el("span", "", d.text.charAt(0).toUpperCase() + d.text.slice(1)));
    return line;
  }
  function stepRefocus(pk, opener) {
    return function () {
      var q = '[data-step-key="' + (window.CSS && CSS.escape ? CSS.escape(pk.key) : pk.key) + '"]';
      if (opener && opener.isConnected) return opener;
      var cls = opener && opener.classList && opener.classList.contains("state-open") ? ".state-open" : ".step-open";
      var n = document.querySelector("#tree " + cls + q) || document.querySelector("#tree " + q);
      if (n) return n;
      if (opener && opener.id) return $(opener.id);
      return null;
    };
  }
  function renderStep() { // the open Step dialog follows live data (scroll kept)
    var D = window.LoopCardDialog;
    if (D && STEP.pick && D.key() === stepKey(STEP.pick)) D.refresh();
  }
  function stepBody(root, pk, st, redo) { // st/redo: a pinned Step's own state and refresh (default: the Step dialog)
    st = st || STEP; redo = redo || function () { window.LoopCardDialog.refresh(); };
    var head = el("p", "card-dlg-links"), act = S.snap && (!S.snap.program || S.snap.program === pk.program);
    screenBtn(head, pk); // § 6f.2 (S009g): the step's screen, live or its history
    if (act) { // § 2.12: open the drawer at the panel that acts on this step
      var oc = el("button", "chip", "Open in Controls"); oc.type = "button";
      oc.title = "Open the Controls drawer at the panel for step " + pk.step;
      oc.addEventListener("click", function () { if (window.LoopCardDialog) window.LoopCardDialog.close(); openDrawer(panelFor(pk)); });
      head.appendChild(oc);
      var urow = st.data && st.data.step === pk.step ? (Array.isArray(st.data.row) ? (S.tree ? rowObj(st.data.row) : null) : st.data.row) : null;
      if (urow && urow.state === "done" && C.data && (C.data.capabilities || {}).full && !readOnly()) {
        var ub = el("button", "chip", "Undo step…"); ub.type = "button"; // FEATURES § 4.5 (S034)
        var uwhy = ctlReason("undo-step");
        ub.setAttribute("aria-label", "Undo step " + pk.step);
        if (uwhy) { ub.disabled = true; ub.title = uwhy; }
        else { ub.title = "Revert this step's commits and queue it again"; ub.addEventListener("click", function () { undoDialog(pk.step); }); }
        head.appendChild(ub);
      }
    }
    var sdl = stepDotLine(pk);
    if (sdl) root.appendChild(sdl);
    if (head.firstChild) root.appendChild(head);
    if (st.error) root.appendChild(el("p", "st-bad", st.error));
    if (STEP.msg && STEP.msg.step === pk.step) {
      var um = el("p", "ctl-res " + (STEP.msg.ok ? "st-ok" : "st-bad"), STEP.msg.text); um.setAttribute("role", "status"); root.appendChild(um);
    }
    var tab = STEP_TABS.some(function (t) { return t[0] === st.tab; }) ? st.tab : "overview";
    var pane = window.LoopCardDialog.tabs(root, STEP_TABS, tab, function (t) {
      st.tab = t; redo(); dlgSync();
    });
    if (tab === "log") { stepLogTab(pane, pk); return; }
    if (tab === "how") { stepHowTab(pane, pk, redo); return; } // OWNER-UX § 6f.1 (S009c)
    var d = st.data && st.data.step === pk.step ? st.data : null;
    if (!d) { if (!st.error) note(pane, "Loading…"); return; }
    if (tab === "work") { stepWorkTab(pane, d, pk, redo); return; } // OWNER-UX § 6f
    var LF = window.LoopFilters, sf = fltGet("step");
    if (tab === "progress") {
      var pe = d.progress || [], att = LF.progAttempts(pe), atts = {};
      if (!pe.length) { note(pane, "No PROGRESS entry for this step."); return; }
      att.forEach(function (a) { atts[a] = 1; });
      var pc = fltBar(pane, "step", [ // OWNER-UX § 6j: PROGRESS entries by status and attempt
        ["st", "Status", "Shows only entries with this status", "select", LF.PROGRESS_STATUSES.map(function (v) { return [v, v]; })],
        ["att", "Attempt", "Shows only the entries of this attempt; a new attempt starts after an INCOMPLETE or FAILED entry", "select",
          Object.keys(atts).map(function (a) { return [a, "attempt " + a]; })]
      ], redo);
      var shown = 0;
      pe.forEach(function (e, i) {
        if (!LF.progMatch(e, att[i], sf)) return;
        shown++;
        pane.appendChild(el("div", "entry-head", e.status + " · attempt " + att[i] + " · " + e.time));
        pane.appendChild(el("pre", "step-text", e.text));
      });
      pc.textContent = LF.countText(shown, pe.length) + " entries";
      if (!shown) note(pane, "No entry matches the filters.");
      return;
    }
    if (tab === "commits") {
      if (!(d.commits || []).length) { note(pane, "No commit mapped to this step."); return; }
      var cc = fltBar(pane, "step", [
        ["path", "File path", "Shows only commits that touch a file whose path contains this text (or whose subject does)", "text", "e.g. kit/web"]
      ], redo);
      var cm = (d.commits || []).filter(function (c) { return LF.commitMatch(c, sf); });
      cc.textContent = LF.countText(cm.length, d.commits.length) + " commits";
      if (!cm.length) note(pane, "No commit matches the filter.");
      var ul = el("ul", "queue-lines");
      cm.forEach(function (c) {
        var li = el("li");
        li.appendChild(el("code", null, String(c.sha).slice(0, 7)));
        li.appendChild(el("span", "muted", " " + at(c.time) + " "));
        li.appendChild(el("span", null, c.subject));
        ul.appendChild(li);
      });
      pane.appendChild(ul);
      return;
    }
    stepOverview(pane, d, pk);
  }
  function stepLogTab(pane, pk) {
    var LD = window.LoopCardDialog;
    var ev = LOG.events.filter(function (e) { return LD.logStep(e) === pk.step || LD.stepLog([e], pk.step, 1).length > 0; });
    if (!ev.length) { note(pane, "No log line names " + pk.step + " yet (the page keeps the last " + LOG_CAP + " events)."); return; }
    var ul = el("ul", "card-dlg-log");
    ev.slice().reverse().forEach(function (e) {
      ul.appendChild(el("li", EVENT_CLS[e.type] || "", at(e.t, true) + " · " + typeWord(e.type || "") + " · " + String(e.text || "")));
    });
    pane.appendChild(ul);
  }
  // ---------- Step details Work tab (OWNER-UX § 6f, 4.5 S009) ----------
  // Locked (no token in this tab, or a read-only server): only the PROGRESS entries, the commit titles and the unlock
  // line; no activity or diff request is made and nothing is cached. Unlocked: the live feed of a running step (polls
  // /api/activity with since=, auto-scroll with pause, files touched, elapsed and tokens against expected), "What it
  // did" for a finished one (PROGRESS fields, attempts with replay, the final message, files changed with diffs), the
  // reason and the unblocking action of a waiting one. WK holds one step's feed; it is dropped on lock.
  var WK = { key: null, att: null, ans: null, events: [], err: null, seq: 0, timer: null, paused: false,
    diff: null, diffKey: null, diffErr: null, feed: null, meter: null, files: null };
  var WORK_POLL_MS = 2000;
  function wkReset(key) {
    if (WK.timer) clearTimeout(WK.timer);
    WK = { key: key || null, att: null, ans: null, events: [], err: null, seq: WK.seq + 1, timer: null, paused: false,
      diff: null, diffKey: null, diffErr: null, feed: null, meter: null, files: null };
  }
  function wkQuery(pk) {
    return "p=" + encodeURIComponent(S.pid) + "&program=" + encodeURIComponent(pk.program_key) + "&step=" + encodeURIComponent(pk.step);
  }
  function wkOpen() { return unlocked() && !readOnly(); }
  function wkLoad(pk, redo, poll) { // one /api/activity call; a poll appends to the feed in place (no re-render)
    var key = stepKey(pk), seq = WK.seq;
    if (WK.timer) { clearTimeout(WK.timer); WK.timer = null; }
    var since = poll ? (WK.ans ? WK.ans.next : 0) : 0;
    tokenFetch("/api/activity?" + wkQuery(pk) + (WK.att ? "&attempt=" + WK.att : "") + "&since=" + since + "&limit=2000").then(function (r) {
      if (seq !== WK.seq || WK.key !== key) return;
      if (!r.ok) {
        WK.err = r.status === 403 || r.status === 401 ? "locked" : ((r.data && r.data.error) || "HTTP " + r.status);
        if (WK.err === "locked") { WK.events = []; WK.ans = null; }
        redo(); return;
      }
      var a = r.data || {}, fresh = !poll;
      WK.err = null; WK.ans = a; if (!WK.att && a.attempt) WK.att = a.attempt;
      var before = WK.events.length;
      WK.events = fresh ? (a.events || []) : window.LoopCardDialog.workMerge(WK.events, a.events);
      if (a.more) { wkLoad(pk, redo, true); }
      if (fresh || !WK.feed || !WK.feed.isConnected) { redo(); }
      else if (!a.running) redo(); // the attempt ended: show what it did
      else { wkAppend(WK.events.slice(before)); wkMeter(pk); wkFiles(); }
      if (a.running && !a.more) WK.timer = setTimeout(function () {
        WK.timer = null;
        if (WK.key === key && WK.feed && WK.feed.isConnected && wkOpen()) wkLoad(pk, redo, true);
      }, WORK_POLL_MS);
    });
  }
  function wkLoadDiff(pk, redo) {
    var key = stepKey(pk), seq = WK.seq;
    WK.diffKey = key;
    tokenFetch("/api/diff?" + wkQuery(pk)).then(function (r) {
      if (seq !== WK.seq || WK.key !== key) return;
      if (r.ok) { WK.diff = r.data; WK.diffErr = null; } else WK.diffErr = r.status === 403 || r.status === 401 ? "locked" : ((r.data && r.data.error) || "HTTP " + r.status);
      redo();
    });
  }
  function wkLine(e) {
    var LD = window.LoopCardDialog, l = LD.workLine(e);
    var cls = { call: "", ok: "muted", bad: "st-bad", msg: "", think: "muted", todo: "", end: "st-ok", seg: "muted" }[l.cls] || "";
    var row = el("div", "work-ev work-" + (l.cls || "other") + (cls ? " " + cls : ""));
    row.setAttribute("data-i", String(e.i));
    if (e.kind === "tool_result" && e.text) { // the tool's output, folded
      var det = el("details"), sm = el("summary", null, l.text);
      det.appendChild(sm); det.appendChild(el("pre", "step-text", String(e.text) + (e.cut ? "\n… (cut)" : "")));
      row.appendChild(det);
    } else if (e.kind === "message" && e.text && String(e.text) !== l.text) row.textContent = String(e.text);
    else row.textContent = l.text;
    if (num(e.t)) row.title = at(e.t, true);
    return row;
  }
  function wkAppend(evs) {
    var f = WK.feed; if (!f || !f.isConnected || !evs.length) return;
    evs.forEach(function (e) { f.appendChild(wkLine(e)); });
    if (!WK.paused) f.scrollTop = f.scrollHeight;
  }
  function wkTokens() { var e = WK.events[WK.events.length - 1]; return e && num(e.tokens) ? e.tokens : 0; }
  function wkMeter(pk) {
    if (!WK.meter || !WK.meter.isConnected) return;
    var row = stepSpecRow(pk), cur = S.snap && S.snap.current, started = null;
    ((S.snap && S.snap.running) || []).forEach(function (r) { if (r && r.id === pk.step && num(r.started)) started = r.started; });
    if (started === null && cur && cur.id === pk.step && num(cur.started)) started = cur.started;
    if (started === null && row && num(row.run_started)) started = row.run_started;
    WK.meter.textContent = window.LoopCardDialog.workMeter(started === null ? null : Math.max(0, now() - started),
      row && row.est_secs, wkTokens(), row && row.est_tokens, { span: span, tok: tok });
  }
  function wkFiles() {
    var box = WK.files; if (!box || !box.isConnected) return;
    var fs = window.LoopCardDialog.workFiles(WK.events, WK.ans && WK.ans.summary);
    clear(box);
    if (!fs.length) { box.appendChild(el("li", "muted", "none yet")); return; }
    fs.forEach(function (f) { box.appendChild(el("li", null, f)); });
  }
  function stepSpecRow(pk) { // the step's tree row object (est_secs, est_tokens, run_started, state)
    var p = ((S.tree && S.tree.programs) || []).filter(function (x) { return x.key === pk.program_key; })[0], hit = null;
    if (!p) return null;
    (p.phases || []).forEach(function (ph) { (ph.steps || []).forEach(function (r) { var o = rowObj(r); if (o.id === pk.step) hit = o; }); });
    return hit;
  }
  function wkLocked(pane, d) {
    var u = el("p", "work-unlock", "Unlock with the write token to see the live work" + (readOnly() ? " (this server is read-only)" : "") + ".");
    pane.appendChild(u);
    pane.appendChild(el("h3", "det-sub", "PROGRESS entries"));
    var pe = d.progress || [];
    if (!pe.length) note(pane, "No PROGRESS entry for this step.");
    pe.forEach(function (e) { pane.appendChild(el("div", "entry-head", e.status + " · " + e.time)); pane.appendChild(el("pre", "step-text", e.text)); });
    pane.appendChild(el("h3", "det-sub", "Commits"));
    if (!(d.commits || []).length) note(pane, "No commit mapped to this step.");
    var ul = el("ul", "queue-lines work-commits");
    (d.commits || []).forEach(function (c) { ul.appendChild(el("li", null, String(c.subject || ""))); });
    pane.appendChild(ul);
  }
  function wkFeedBox(pane) {
    var f = el("div", "step-text work-feed"); f.setAttribute("role", "log"); f.setAttribute("aria-live", "off");
    f.setAttribute("aria-label", "Work feed of the step");
    f.addEventListener("scroll", function () { // scrolling up pauses the auto-scroll; back at the bottom resumes it
      var bottom = f.scrollHeight - f.scrollTop - f.clientHeight < 8;
      if (!bottom && !WK.paused && WK.ans && WK.ans.running) { WK.paused = true; if (WK.pauseBtn) WK.pauseBtn.textContent = "Resume auto-scroll"; }
    });
    WK.feed = f; pane.appendChild(f);
    WK.events.forEach(function (e) { f.appendChild(wkLine(e)); });
    if (!WK.paused) setTimeout(function () { f.scrollTop = f.scrollHeight; }, 0);
    return f;
  }
  function wkAttempts(pane, pk, d, redo) { // each attempt with rung, time, outcome, tokens; a click replays its feed
    var atts = (WK.ans && WK.ans.attempts) || [], meta = {};
    (d.attempts || []).forEach(function (a) { meta[a.attempt] = a; });
    if (!atts.length) return;
    pane.appendChild(el("h3", "det-sub", "Attempts"));
    var bar = el("p", "card-dlg-links work-attempts");
    atts.forEach(function (a) {
      var m = meta[a.attempt] || {};
      var txt = "Attempt " + a.attempt + " · " + rungText(a.rung || m.rung) + (m.outcome ? " · " + m.outcome : (a.running ? " · running" : "")) +
        (num(m.secs) ? " · " + span(m.secs) : "") + (num(m.tokens) ? " · " + tok(m.tokens) : "") + (a.removed ? " · stream removed" : "");
      var b = el("button", "chip" + (a.attempt === WK.att ? " on" : ""), txt); b.type = "button";
      b.setAttribute("aria-pressed", a.attempt === WK.att ? "true" : "false");
      b.title = a.kept || a.running ? "Replay this attempt's feed" : "Only the summary of this attempt is kept";
      b.addEventListener("click", function () { WK.att = a.attempt; WK.ans = null; WK.events = []; WK.paused = false; wkLoad(pk, redo, false); redo(); });
      bar.appendChild(b);
    });
    pane.appendChild(bar);
  }
  function wkDiffs(pane, pk, redo) {
    pane.appendChild(el("h3", "det-sub", "Files changed"));
    if (WK.diffKey !== stepKey(pk)) { wkLoadDiff(pk, redo); note(pane, "Loading…"); return; }
    if (WK.diffErr) { note(pane, WK.diffErr === "locked" ? "Unlock with the write token to see the diffs." : "Diffs unavailable: " + WK.diffErr); return; }
    if (!WK.diff) { note(pane, "Loading…"); return; }
    var n = 0, LD = window.LoopCardDialog;
    (WK.diff.commits || []).forEach(function (c) {
      (c.files || []).forEach(function (f) {
        n++;
        var det = el("details", "work-diff"), sm = el("summary", null, f.path + " · " + f.status + " · +" + (f.add || 0) + " −" + (f.del || 0) +
          " · " + String(c.sha).slice(0, 7));
        det.appendChild(sm);
        det.addEventListener("toggle", function () { // the patch is drawn on first open
          if (!det.open || det.querySelector("pre")) return;
          var pre = el("pre", "step-text work-patch");
          String(f.patch || "").split("\n").forEach(function (ln) {
            var k = LD.diffCls(ln);
            pre.appendChild(el("span", k === "add" ? "st-ok" : k === "del" ? "st-bad" : k ? "muted" : null, ln + "\n"));
          });
          if (f.cut) pre.appendChild(el("span", "muted", "… cut (the diff is capped)"));
          det.appendChild(pre);
        });
        pane.appendChild(det);
      });
    });
    if (!n) note(pane, "No file changed by this step's commits.");
    if (WK.diff.cut) note(pane, "Some diffs were cut: the answer is capped.");
  }
  document.addEventListener("loopster:token", function () { if (!wkOpen()) wkReset(null); }); // locked: drop the feed
  function stepWorkTab(pane, d, pk, redo) {
    var LD = window.LoopCardDialog, key = stepKey(pk);
    var row = stepSpecRow(pk), state = (row && row.state) || pk.state || "";
    var mine = /^active:/.test(String(pk.program_key || "")) ? pbItems().filter(function (p) { return p && p.step === pk.step; }) : [];
    if (mine.length && state !== "running" && state !== "finishing" && state !== "done") state = mine[0].kind === "parked" ? "parked" : "waiting";
    var view = LD.workView(state, wkOpen());
    if (view === "locked") { wkReset(null); wkLocked(pane, d); return; }
    if (WK.key !== key) wkReset(key);
    if (WK.err === "locked") { wkLocked(pane, d); return; } // the server refused this token the Work view
    if (view === "none") { note(pane, "Not started yet: the Work view fills in when the step runs."); return; }
    var wpb = provBadgeEl(row, state === "finishing" ? "running" : state); // § 23.4: the step's finishing (or running) attempt
    if (wpb) { var wph = el("p", "work-prov"); wph.appendChild(el("span", "work-prov-id", pk.step)); wph.appendChild(wpb); pane.appendChild(wph); }
    if (view === "waiting") {
      pane.appendChild(el("h3", "det-sub", "Why it waits"));
      if (!mine.length) note(pane, "Nothing recorded holds it up now: it runs when the steps before it are done (" + state + ").");
      mine.forEach(function (p) { pane.appendChild(problemCard(p)); });
      if (!(d.attempts || []).length) return;
    }
    if (!WK.ans && !WK.err) { wkLoad(pk, redo, false); note(pane, "Loading…"); return; }
    if (WK.err) { pane.appendChild(el("p", "st-bad", "Work feed unavailable: " + WK.err)); return; }
    var live = !!(WK.ans && WK.ans.running);
    if (view === "live" && live) {
      var m = el("p", "work-meter"); WK.meter = m; pane.appendChild(m); wkMeter(pk);
      var pb = el("button", "chip", WK.paused ? "Resume auto-scroll" : "Pause auto-scroll"); pb.type = "button";
      pb.setAttribute("aria-label", "Pause or resume the feed's auto-scroll");
      pb.addEventListener("click", function () {
        WK.paused = !WK.paused; pb.textContent = WK.paused ? "Resume auto-scroll" : "Pause auto-scroll";
        if (!WK.paused && WK.feed) WK.feed.scrollTop = WK.feed.scrollHeight;
      });
      WK.pauseBtn = pb;
      var bar = el("p", "card-dlg-links"); bar.appendChild(pb);
      bar.appendChild(el("span", "muted small", " attempt " + (WK.att || "–") + " · live, new events every " + WORK_POLL_MS / 1000 + " s"));
      pane.appendChild(bar);
      wkFeedBox(pane);
      pane.appendChild(el("h3", "det-sub", "Files touched"));
      var fl = el("ul", "queue-lines work-files"); WK.files = fl; pane.appendChild(fl); wkFiles();
      wkAttempts(pane, pk, d, redo);
      return;
    }
    // What it did (a finished, failed or retried step; or an earlier attempt of a waiting one)
    var pe = d.progress || [], last = null;
    pe.forEach(function (e) { if (e.status === "DONE") last = e; });
    last = last || pe[pe.length - 1];
    pane.appendChild(el("h3", "det-sub", "What it did"));
    var fields = last ? LD.progressFields(last.text) : [];
    if (fields.length) cdlRows(pane, fields.map(function (x) { return [x[0] === "Verified" ? "Verify results" : x[0], x[1]]; }));
    else note(pane, "No PROGRESS entry with Did / Verified lines.");
    wkAttempts(pane, pk, d, redo);
    var sm = WK.ans && WK.ans.summary, end = null;
    WK.events.forEach(function (e) { if (e.kind === "end") end = e; });
    var fin = (end && end.text) || (sm && sm.final) || "";
    if (fin) { pane.appendChild(el("h3", "det-sub", "Final message")); pane.appendChild(el("pre", "step-text work-final", String(fin))); }
    if (WK.att) {
      var rp = el("details", "work-replay"), rs = el("summary", null, "Replay attempt " + WK.att + " (" + WK.events.length + " events)");
      rp.appendChild(rs); pane.appendChild(rp);
      if (WK.events.length) wkFeedBox(rp); else rp.appendChild(el("p", "muted small", "No kept stream for this attempt."));
    }
    wkDiffs(pane, pk, redo);
  }
  function stepNest(pk) { // § 6h: {path, kids: [step objects]} of a Step dialog's step, from the tree
    var p = ((S.tree && S.tree.programs) || []).filter(function (x) { return x.key === pk.program_key; })[0];
    if (!p || !window.LoopNest) return { path: pk.step, kids: [], p: null };
    var par = progParents(p), objs = [];
    (p.phases || []).forEach(function (ph) { (ph.steps || []).forEach(function (r) { var o = stepObj(p, r); if (par[o.id] === pk.step) objs.push(o); }); });
    return { path: window.LoopNest.pathText(pk.step, par), kids: objs, p: p };
  }
  function stepKids(root, nk) { // a parent step's sub-steps with their states; each opens its own Step dialog
    if (!nk.kids.length) return;
    root.appendChild(el("h3", "det-sub", "Sub-steps (" + nk.kids.length + ")"));
    var ul = el("ul", "step-kids");
    nk.kids.forEach(function (o) {
      var li = el("li"), b = el("button", "linkish", o.id); b.type = "button"; b.setAttribute("aria-haspopup", "dialog");
      b.addEventListener("click", function () {
        pickStep({ key: nk.p.key + "/" + o.id, program: nk.p.slug, program_key: nk.p.key, step: o.id, state: o.state }, b);
      });
      li.appendChild(b); li.appendChild(document.createTextNode(" "));
      li.appendChild(el("span", "small " + (STATE_CLS[o.state] || ""), STATE_MARK[o.state] || o.state));
      if (o.name) li.appendChild(el("span", "muted small", " · " + o.name));
      ul.appendChild(li);
    });
    root.appendChild(ul);
  }
  function stepOverview(root, d, pk) {
    var row = d.row && !Array.isArray(d.row) ? d.row : (Array.isArray(d.row) && S.tree ? rowObj(d.row) : null);
    var nk = stepNest(pk);
    if (row) cdlRows(root, (nk.path !== pk.step ? [["Path", nk.path]] : []).concat([["State", String(row.state || pk.state || "–")], ["Model · effort", rungText(row.final_rung || row.rung)],
      ["Attempts", String(row.attempts || 0)], ["Expected", span(row.est_secs)], ["Actual", num(row.secs) ? span(row.secs) : "–"],
      ["Tokens", num(row.tokens) ? tok(row.tokens) + " of " + tok(row.est_tokens) + " expected" : "–"],
      ["Started", whenFull(row.started)], ["Finished", row.state === "done" ? whenFull(row.finished) : "–"],
      ["Phase", String(pk.program || "–")]].concat(row.tests ? [["Tests", testsText(row), "st-tests" + (testsAmber(row.tests) ? " ctl-amber" : "")]] : [])));
    if (row && row.tests) stepTestsPicker(root, row, pk);
    stepKids(root, nk);
    root.appendChild(el("pre", "step-text", d.text || "(no step text)"));
    renderStepDeps(root, d, pk);
    if ((d.attempts || []).length) { // FEATURES § 6.7: the agent of each attempt, a limit-fallback marker
      root.appendChild(el("h3", "det-sub", "Attempts"));
      // § 17.5: reading and working per attempt (time · tokens), orientation, turns and the source
      var rwT = function (a, b, fa, fb) { return num(a) && num(b) ? fa(a) + " · " + fb(b) : "n/a"; };
      var rwP = function (x) { return num(x) ? Math.round(100 * x) + "%" : "n/a"; };
      var rwSrc = { transcript: "transcript", stream: "stream (no times)", none: "no transcript", pending: "not read yet" };
      // FEATURES § 19.3 (4.8 S013): provider, model id, effort, account and actor of each attempt
      grid(root, ["#", "Agent", "Provider", "Model · effort", "Model id", "Account", "Person", "Outcome", "Started", "Time", "Tokens", "Cost",
                  "Reading", "Working", "Read % (time · tokens)", "Orientation", "Turns (read · work)", "Source"],
        d.attempts.map(function (a) {
          return [String(a.attempt), (a.agent || "claude") + (a.fallback ? " (limit fallback)" : ""),
            a.provider ? (a.maker ? window.LoopCharts.provInfo(a.provider, provNames(), a.maker).name : a.provider) : "–",
            a.rung ? rungText(a.rung) : a.model ? a.model + (a.effort ? " · " + a.effort : "") : "–", a.model_id || "–",
            a.account || "–", a.actor || "–",
            a.outcome || "–", num(a.started) ? at(a.started) : "–", num(a.secs) ? span(a.secs) : "–",
            num(a.tokens) ? tok(a.tokens) : "–", num(a.cost) ? "$" + a.cost.toFixed(2) : "—",
            rwT(a.read_secs, a.read_tokens, span, tok), rwT(a.work_secs, a.work_tokens, span, tok),
            num(a.read_pct_time) || num(a.read_pct_tokens) ? rwP(a.read_pct_time) + " · " + rwP(a.read_pct_tokens) : "n/a",
            rwT(a.orient_secs, a.orient_tokens, span, tok), rwT(a.read_turns, a.work_turns, String, String),
            rwSrc[a.rw_source] || a.rw_source || "–"];
        }), ["num", "", "", "", "", "", "", "", "", "num", "num", "num", "num", "num", "num", "num", "num", ""]);
      var costTh = root.lastChild && root.lastChild.querySelectorAll("thead th")[11];
      if (costTh) costTh.title = COST_TIP;
      var rt = (d.row && !Array.isArray(d.row) && d.row.rw) || null;
      if (rt && rt.attempts) {
        var cs = function (f, k, fm) { return W.rwCell(rt, f, k, fm).text || "–"; };
        note(root, "Step total — reading " + cs("read_secs", "time", span) + " · " + cs("read_tokens", "tokens", tok) +
          ", working " + cs("work_secs", "time", span) + " · " + cs("work_tokens", "tokens", tok) +
          ", read % " + cs(null, "pct", null) + ", orientation " + cs("orient_secs", "time", span) + " · " +
          cs("orient_tokens", "tokens", tok) + (rt.rw_timed < rt.attempts ? " (* some attempts have no transcript)" : ""));
      }
      // FEATURES § 18.3 (4.7 S018): a "Repeat guard" row per attempt the in-session repeat guard fired in
      var gAtt = d.attempts.filter(function (a) { return a && typeof a.guard_trigger === "string" && a.guard_trigger; });
      if (gAtt.length) {
        root.appendChild(el("h3", "det-sub", "Repeat guard"));
        var gStop = { note: "stop note given", ended: "attempt ended by the guard" };
        grid(root, ["#", "Trigger", "Redirects", "Looping", "Stopped"], gAtt.map(function (a) {
          return [String(a.attempt), a.guard_trigger, num(a.guard_nudges) ? String(a.guard_nudges) : "0",
            String(a.guard_looping) === "1" ? "yes" : "no", gStop[a.guard_stop] || "no"];
        }), ["num", "", "num", "", ""]);
      }
    }
    // FEATURES § 18.3: the learned pitfalls the step's topic carries, those seen in this topic first
    var pits = Array.isArray(d.pitfalls) ? d.pitfalls.filter(function (x) { return x && typeof x.title === "string"; }) : [];
    if (pits.length) {
      root.appendChild(el("h3", "det-sub", "Learned pitfalls"));
      var ul = el("ul", "step-pitfalls");
      pits.forEach(function (x) {
        var li = el("li", "", x.title);
        var meta = [];
        if (num(x.confirmations)) meta.push(x.confirmations + (x.confirmations === 1 ? " confirmation" : " confirmations"));
        if (typeof x.learned === "string" && x.learned) meta.push("learned " + x.learned);
        if (x.in_topic === true) meta.push("seen in this topic");
        if (meta.length) li.appendChild(el("span", "muted", " — " + meta.join(" · ")));
        ul.appendChild(li);
      });
      root.appendChild(ul);
    }
  }
  document.addEventListener("loopster:step", function (ev) {
    var o = STEP.opener, tab = STEP.openTab; STEP.opener = null; STEP.openTab = null;
    openStepDialog(ev.detail, o, tab);
  });
  document.addEventListener("loopster:log", function (ev) { addEvents(ev.detail.events); });
  document.addEventListener("loopster:tree", function () {
    renderLogSide(); loadStep(); loadStepPins(); renderFinished(); dlgFromHash(); wnPending();
    var fb = $("fin-open"); if (fb && S.tree) fb.textContent = "Finished steps (" + finishedCount(S.tree) + ")";
    syncSections();
  });
  // ---------- deep links: #dlg=step&prog=…&step=…&tab=… | #dlg=finished | #dlg=logs (OWNER-UX § 6j) ----------
  var DL = { done: false };
  function dlgSetHash(st) {
    var D = window.LoopCardDialog; if (!D) return;
    var h = D.withDlg(location.hash, st);
    if (h === (location.hash || "")) return;
    try { history.replaceState(null, "", location.pathname + location.search + h); } catch (e) { /* the dialog still works */ }
  }
  function dlgSync() { // the address follows the dialog on screen (a card dialog has no link of its own)
    var D = window.LoopCardDialog, o = D && D.current();
    dlgSetHash(o && o.dlg ? (typeof o.dlg === "function" ? o.dlg() : o.dlg) : null);
    if (!o) { STEP.pick = null; STEP.data = null; STEP.seq++; if (T.sel) { T.sel = null; renderTree(); } } // closed
  }
  function dlgOpenFrom(h) {
    var D = window.LoopCardDialog, x = D && D.dlgHash(h);
    if (!x) return false;
    if (x.dlg === "logs") { fltLink("logs", h); if (D.key() !== "logs") openLogs(); else renderLogs(); return true; }
    if (x.dlg === "finished") { fltLink("finished", h); if (D.key() !== "finished") openFinished(); else renderFinished(); return true; }
    if (x.dlg === "warnings") { fltLink("warnings", h); if (D.key() !== "warnings") openWarnings(); else renderWarnings(); return true; }
    fltLink("step", h);
    if (!S.tree) return false;
    var sp = stepSpec(x.step, x.prog);
    if (!sp) return true; // no such step in this project: nothing to open
    if (D.key() !== stepKey(sp)) { T.sel = sp.key; openStepDialog(sp, null, x.tab); renderTree(); }
    else { if (x.tab && x.tab !== STEP.tab) STEP.tab = x.tab; renderStep(); } // same step: a new tab or filter
    return true;
  }
  function dlgFromHash() { // once per page: a reload with #dlg=… reopens it as soon as the tree is in
    if (DL.done) return;
    var D = window.LoopCardDialog, x = D && D.dlgHash(location.hash);
    if (!x) { DL.done = true; return; }
    // after the project is chosen (choosing one closes its dialogs); the Warnings dialog is account-wide, so an
    // unmonitored project (no tree ever) opens it too (4.5 S009n)
    if (!S.pid || (!S.tree && !(S.monOff && x.dlg === "warnings"))) return;
    DL.done = true; dlgOpenFrom(location.hash);
  }

  // ---------- problems: banner, Problems panel, step-row labels, step dependencies (FEATURES § 14.8, S018) ----------
  // The snapshot carries the problem list without `detail`; /api/problems (with detail) is fetched again whenever
  // that list changes. Every text from Loopster goes in through textContent.
  var PB = { pid: null, sig: null, data: null, dataSig: null, err: null, seq: 0, msg: {}, busy: false, bkey: null, red: null,
    open: {}, gate: null };
  var LS_PBHIDE = "loopster.pbhide.";
  function pbL() { return window.LoopDrawer; }
  function pbSnap() { var p = S.snap && S.snap.problems; return p && typeof p === "object" ? p : null; }
  function pbSnapItems() { var sp = pbSnap(); return sp && Array.isArray(sp.items) ? sp.items : []; }
  function pbItems() { // with detail when /api/problems answered for the snapshot's current list
    if (PB.data && PB.pid === S.pid && PB.dataSig === PB.sig && Array.isArray(PB.data.problems)) return PB.data.problems;
    return pbSnapItems();
  }
  function pbReset() {
    PB.pid = S.pid; PB.sig = null; PB.data = null; PB.dataSig = null; PB.err = null; PB.seq++; PB.msg = {}; PB.busy = false;
    PB.bkey = null; PB.red = null; PB.open = {};
    renderProblems();
  }
  function pbOnSnapshot() {
    if (!pbL() || !pbL().problemsSig) return;
    if (PB.pid !== S.pid) pbReset();
    var items = pbSnapItems(), sig = pbL().problemsSig(items) + (pbSnap() && pbSnap().unsupported ? "|old" : "");
    var cur = S.snap && S.snap.current, sk = cur && Array.isArray(cur.skip_ahead) ? cur.id + ":" + cur.skip_ahead.join(",") : "";
    sig += "|" + sk;
    if (sig === PB.sig) { renderBanner(); return; }
    PB.sig = sig;
    gFetch();
    pbAnnounce(items);
    if (items.length) pbFetch(); else { PB.data = null; PB.err = null; }
    renderProblems(); renderTree(); renderProjects(); if (STEP.pick) renderStep();
  }
  function pbAnnounce(items) { // a new red problem is said once by screen readers (the banner itself stays quiet)
    var reds = items.filter(function (p) { return p && p.severity === "red"; }), first = PB.red === null, fresh = [];
    if (first) PB.red = {};
    reds.forEach(function (p) { if (!PB.red[p.id]) { PB.red[p.id] = true; if (!first) fresh.push(p); } });
    var a = $("pb-announce");
    if (a && fresh.length) a.textContent = "New problem: " + fresh.map(function (p) { return (p.label || p.kind) + (p.step ? " " + p.step : ""); }).join("; ");
  }
  function pbFetch() {
    var pid = S.pid, seq = ++PB.seq, sig = PB.sig;
    api("/api/problems?p=" + encodeURIComponent(pid)).then(function (d) {
      if (seq !== PB.seq || pid !== S.pid) return;
      PB.data = d; PB.dataSig = sig; PB.err = null;
      renderProblems(); renderTree(); if (STEP.pick) renderStep();
    }).catch(function (e) {
      if (seq !== PB.seq || pid !== S.pid) return;
      PB.err = e.message; renderProblems();
    });
  }
  function pbBtn(label, fn, cls) {
    var b = el("button", cls || "chip small", label); b.type = "button"; b.addEventListener("click", fn); return b;
  }
  function pbAge(ts) { return span(Math.max(0, now() - ts)); }
  // The strip under the top bar while a red or amber problem exists; "Hide" lasts until the problem set changes.
  function renderBanner() {
    var b = $("pb-banner"); if (!b || !pbL() || !pbL().bannerView) return;
    var hid = S.pid ? load(LS_PBHIDE + S.pid) : null;
    var v = S.pid && pbSnap() ? pbL().bannerView(pbItems(), { hidden: hid, age: pbAge }) : null;
    var k = v ? JSON.stringify([S.pid, v.severity, v.collapsed, v.lines, v.more]) : "";
    if (k === PB.bkey) return;
    PB.bkey = k; clear(b); b.hidden = !v;
    if (!v) return;
    b.className = "pb-banner pb-" + v.severity;
    if (v.collapsed) {
      var row = el("div", "pb-line");
      row.appendChild(el("span", "pb-text", v.summary + " —"));
      row.appendChild(pbBtn("Details", function () { openProblems(null); }));
      row.appendChild(pbBtn("Show", function () { store(LS_PBHIDE + S.pid, ""); PB.bkey = null; renderBanner(); }));
      b.appendChild(row); return;
    }
    v.lines.forEach(function (ln) {
      var row = el("div", "pb-line pb-l-" + ln.severity);
      row.appendChild(el("span", "pb-sev", ln.severity === "red" ? "!!" : "!"));
      row.appendChild(el("span", "pb-text", ln.text));
      if (ln.command) { // OWNER-UX § 6d.3 (4.7 S007): the command the owner runs, with its ⓘ tip
        row.appendChild(el("code", "pb-cmd", ln.command));
        tipAdd(null, "Command to run", tipId("pb-command"), { into: row, id: "pb-command" });
      }
      var d = pbBtn("Details", function () { openProblems(ln.id); });
      d.setAttribute("aria-label", "Details: " + ln.text.split(" · ").slice(0, 2).join(" · "));
      row.appendChild(d); b.appendChild(row);
    });
    var foot = el("div", "pb-line pb-foot");
    if (v.more) foot.appendChild(el("span", "pb-text", "and " + v.more + " more"));
    var hb = pbBtn("Hide", function () { store(LS_PBHIDE + S.pid, v.key); PB.bkey = null; renderBanner(); });
    hb.title = "Collapse to one line until the problems change"; foot.appendChild(hb);
    b.appendChild(foot);
  }
  function openProblems(id) {
    renderProblems();
    var root = hostEl("problems", "Problems"), LP = window.LoopPanel, dl = root.closest("dialog");
    if (root.hidden) return;
    if (LP && !root.closest("#pins") && !(dl && dl.open)) LP.activate("problems"); // its dialog, or its pinned section (4.4 S012)
    var card = id ? Array.prototype.filter.call(root.querySelectorAll(".pb-card"), function (c) { return c.getAttribute("data-pb") === id; })[0] : null;
    var target = card || root;
    target.scrollIntoView({ block: "start" });
    if (card) { card.focus(); card.classList.add("pb-flash"); setTimeout(function () { card.classList.remove("pb-flash"); }, 1500); }
  }
  // The tree row of a step id (the active program unless a program key is given) → the step details panel.
  function stepSpec(id, progKey) {
    var progs = ((S.tree && S.tree.programs) || []).filter(function (p) { return progKey ? p.key === progKey : p.state === "active"; });
    for (var i = 0; i < progs.length; i++) {
      var p = progs[i];
      for (var j = 0; j < (p.phases || []).length; j++) {
        var rows = p.phases[j].steps || [];
        for (var k = 0; k < rows.length; k++) {
          var o = rowObj(rows[k]);
          if (o.id === id) return { key: o.key, program: p.slug, program_key: p.key, step: id, state: o.state, name: o.name };
        }
      }
    }
    return null;
  }
  function stepLink(id, text, progKey) {
    var b = el("button", "linkish pb-step", text); b.type = "button";
    b.setAttribute("aria-label", "Show details of step " + id);
    b.addEventListener("click", function () { var sp = stepSpec(id, progKey); if (sp) pickStep(sp); });
    return b;
  }
  function pbGateKey() { return JSON.stringify([readOnly(), unlocked(), scoped(), !!C.data, PB.busy, ctlReason("retry-now"), ctlReason("skip"), ctlReason("resolve")]); }
  function renderProblems() {
    renderBanner();
    var sp = pbSnap(), items = pbItems(), root = hostEl("problems", "Problems"), was = root.hidden;
    PB.gate = pbGateKey();
    if (!S.pid || !sp || (!items.length && !sp.unsupported)) {
      clear(root); root.hidden = true;
      if (!was) secRefresh("problems");
      syncSections(); return;
    }
    clear(root); root.hidden = false; syncSections();
    if (was) secRefresh("problems");
    root.classList.add("pb-panel");
    var head = el("div", "panel-head");
    head.appendChild(el("h2", "panel-title", "Problems" + (items.length ? " (" + items.length + ")" : "")));
    root.appendChild(head);
    if (sp.unsupported) { note(root, "Problems need kit 4.2: this project's Loopster is older."); return; }
    if (PB.err) root.appendChild(el("p", "st-bad small", "Details could not be loaded: " + PB.err));
    var wrap = el("div", "pb-cards");
    items.forEach(function (p) { wrap.appendChild(problemCard(p)); });
    root.appendChild(wrap);
  }
  function problemCard(p) {
    var L = pbL(), sev = p.severity === "red" || p.severity === "amber" ? p.severity : "info";
    var c = el("article", "pb-card pb-c-" + sev); c.setAttribute("data-pb", p.id); c.tabIndex = -1;
    var h = el("div", "pb-card-head");
    h.appendChild(el("span", "pb-badge pb-" + sev, p.label || p.kind));
    if (p.step) h.appendChild(stepLink(p.step, p.step + (p.title ? " — " + p.title : "")));
    c.appendChild(h);
    if (num(p.since)) c.appendChild(el("div", "small muted", "since " + at(p.since) + " (" + pbAge(p.since) + " ago)"));
    if (p.reason) {
      var r = el("div", "pb-reason", p.reason), src = L.problemSource(p);
      if (src) r.appendChild(el("span", "small muted pb-src", " " + src));
      c.appendChild(r);
    }
    if (p.now) c.appendChild(el("div", null, "Loopster now: " + p.now));
    if (num(p.next_check)) c.appendChild(el("div", null, (p.kind === "gate" ? "Recommended answers taken at " : "Next check: ") + at(p.next_check)
      + (p.kind === "gate" ? " (in " + clock(p.next_check - now()) + ")" : "")));
    var hl = L.heldList(p.held_up);
    if (hl.shown.length) {
      var hu = el("div", "pb-held", "Held up: ");
      hl.shown.forEach(function (id, i) { if (i) hu.appendChild(document.createTextNode(", ")); hu.appendChild(stepLink(id, id)); });
      if (hl.more) hu.appendChild(document.createTextNode(" +" + hl.more));
      c.appendChild(hu);
    }
    var dt = p.detail || {};
    if (dt.parked && typeof dt.parked === "object") {
      var files = Array.isArray(dt.parked.files) ? dt.parked.files : [], pd = el("details", "pb-parked");
      pd.open = !!PB.open[p.id];
      pd.addEventListener("toggle", function () { PB.open[p.id] = pd.open; });
      pd.appendChild(el("summary", null, "Parked: " + files.length + (files.length === 1 ? " file" : " files") + " on " +
        (dt.parked.ref || "loopster/parked/" + p.step)));
      var ul = el("ul", "queue-lines");
      files.forEach(function (f) { ul.appendChild(el("li", null, String(f))); });
      pd.appendChild(ul); c.appendChild(pd);
    }
    if (dt.owner_line) c.appendChild(el("div", "small", "Owner queue: " + dt.owner_line));
    pbButtons(c, p);
    var m = PB.msg[p.id];
    if (m) { var mp = el("p", "ctl-res " + (m.ok ? "st-ok" : "st-bad"), m.text); mp.setAttribute("role", "status"); c.appendChild(mp); }
    return c;
  }
  // Action buttons: locked without the token, greyed with the reason for a scoped token without the permission,
  // absent on a read-only server.
  function pbButtons(c, p) {
    if (readOnly()) return;
    var acts = pbL().problemActions(p.actions);
    if (!acts.length) return;
    var bar_ = el("div", "ctl-btns pb-acts");
    acts.forEach(function (a) {
      var b = el("button", "chip small", a.label), why = ctlReason(a.verb === "answer" ? "gate-answer" : a.verb); b.type = "button";
      b.setAttribute("data-verb", a.verb);
      if (p.step) b.setAttribute("aria-label", a.label + " " + p.step);
      if (why || PB.busy) { b.disabled = true; b.title = why || "busy"; }
      else b.addEventListener("click", function () { pbDo(p, a); });
      bar_.appendChild(b);
    });
    c.appendChild(bar_);
  }
  function pbDo(p, a) {
    var s = p.step;
    if (a.verb === "answer") return openDrawer("questions"); // OWNER-UX § 6.7: the stage gate's questions
    if (a.verb === "skip") return skipDialog(p);
    if (a.verb === "defer") return deferDialog(s, function (args) { pbAct(p, "Defer " + s, "defer", args, s); }, p.held_up);
    if (a.verb === "note") return noteDialog(s, function (t) { pbAct(p, "Note under " + s, "note", { step: s, text: t }); });
    var label = a.label + (s ? " " + s : "");
    pbAct(p, label, a.verb, s ? { step: s } : {});
  }
  function pbAct(p, label, action, args, confirm) {
    if (PB.busy) return;
    PB.busy = true; PB.msg[p.id] = { text: label + "…", ok: true }; renderProblems(); if (STEP.pick) renderStep();
    post("/api/action", { p: S.pid, action: action, args: args || {}, confirm: confirm === undefined ? null : confirm }).then(function (r) {
      PB.busy = false;
      var d = r.data || {};
      PB.msg[p.id] = r.ok ? { text: "✓ " + label + ": " + (r.status === 202 || d.result === "pending" ?
        "requested; the runner applies it at its next check" : resultText(d)), ok: true } : { text: "✗ " + label + " refused: " + errText(r), ok: false };
      renderProblems(); if (STEP.pick) renderStep(); fetchControls();
    });
  }
  // Set aside (skip): a reason and the step id typed to confirm (FEATURES § 14.8).
  function skipDialog(p) {
    var s = p.step, reason, conf;
    dialog("Set aside " + s, function (b, okB) {
      b.appendChild(el("p", "muted", "Parks this step's work on loopster/parked/" + s + " and runs the next step that does not depend on it. " +
        "Retry now or Mark resolved brings it back."));
      var lb = el("label", null, "Reason (required) "); reason = el("input"); reason.type = "text"; reason.id = "ctl-skip-reason";
      reason.maxLength = 200; lb.htmlFor = reason.id; lb.appendChild(reason); b.appendChild(lb);
      var lc = el("label", null, "Type " + s + " to confirm "); conf = el("input"); conf.type = "text"; conf.id = "ctl-skip-confirm";
      conf.autocomplete = "off"; lc.htmlFor = conf.id; lc.appendChild(conf); b.appendChild(lc);
      okB.disabled = true;
      function upd() { okB.disabled = conf.value.trim() !== s || !reason.value.trim(); }
      conf.addEventListener("input", upd); reason.addEventListener("input", upd);
    }, "Set aside", function () {
      var r = reason.value.replace(/\s+/g, " ").trim();
      if (conf.value.trim() !== s || !r) return false;
      pbAct(p, "Set aside " + s, "skip", { step: s, reason: r }, s);
    });
  }
  // Labels on the active program's step rows: at most 2 badges, the most severe first, all of them in the tip.
  function pbBadges() {
    if (!pbL() || !pbL().stepBadges) return {};
    var cur = S.snap && S.snap.current, sa = {};
    if (cur && cur.id && Array.isArray(cur.skip_ahead)) sa[cur.id] = cur.skip_ahead;
    return pbL().stepBadges(pbItems(), { skipAhead: sa });
  }
  function addBadges(td, b) {
    if (!b || !b.badges.length) return;
    var lbl = td.querySelector(".lbl"), box = el("span", "pb-badges");
    box.title = b.tip;
    b.badges.forEach(function (x) { var s = el("span", "pb-badge " + x.cls, x.text); if (x.tip) s.title = x.tip; box.appendChild(s); });
    td.insertBefore(box, lbl ? lbl.nextSibling : null);
  }
  // Step details: "Depends on" and "Holds up" from /api/step `deps`, and the step's problem cards.
  var DEP_CLS = { done: "pb-st-ok", deferred: "pb-grey", running: "pb-blue", blocked: "pb-red", parked: "pb-red-outline",
    stuck: "pb-red", ready: "pb-st-ok", waiting: "pb-st-muted" };
  function depItem(ul, x, progKey) {
    var li = el("li", "pb-dep"), sp = stepSpec(x.id, progKey);
    li.appendChild(stepLink(x.id, x.id, progKey));
    if (sp && sp.name) li.appendChild(el("span", "muted", " " + (sp.name.length > 60 ? sp.name.slice(0, 59) + "…" : sp.name) + " "));
    li.appendChild(el("span", "pb-badge " + (DEP_CLS[x.state] || "pb-st-muted"), x.state || "?"));
    ul.appendChild(li);
  }
  function renderStepDeps(root, d, pk) {
    var dp = d.deps;
    if (dp && typeof dp === "object") {
      root.appendChild(el("h3", "det-sub", "Depends on"));
      var on = Array.isArray(dp.depends_on) ? dp.depends_on : [];
      if (!on.length) note(root, "Depends on: nothing (first step)");
      else {
        var ul = el("ul", "queue-lines pb-deps");
        on.forEach(function (x) { depItem(ul, x, pk.program_key); });
        if (dp.kind === "barrier") ul.appendChild(el("li", "muted", "and every step before it"));
        root.appendChild(ul);
      }
      root.appendChild(el("h3", "det-sub", "Holds up"));
      var hu = Array.isArray(dp.holds_up) ? dp.holds_up : [];
      if (!hu.length) note(root, "No step waits for this one.");
      else {
        var ul2 = el("ul", "queue-lines pb-deps");
        hu.forEach(function (x) { depItem(ul2, x, pk.program_key); });
        root.appendChild(ul2);
        if (num(dp.holds_up_total)) note(root, dp.holds_up_total + " in all (with the steps that wait for these)");
      }
      if (window.LoopDepMap && pk.program_key) {
        var back = DM.back && DM.back.step === pk.step && DM.back.key === pk.program_key;
        var mb = el("button", "chip dm-show", back ? "Back to map" : "Show in map"); mb.type = "button";
        mb.setAttribute("aria-haspopup", "dialog");
        mb.setAttribute("aria-label", (back ? "Back to the dependency map at " : "Show ") + pk.step + (back ? "" : " in the dependency map"));
        mb.addEventListener("click", function () {
          openDepMap(pk.program_key, pk.step, function () { return document.querySelector("#card-dlg .dm-show") || lpBtn("deps"); });
        });
        root.appendChild(mb);
      }
    }
    if (!/^active:/.test(String(pk.program_key || ""))) return;
    var ids = dp && Array.isArray(dp.problems) ? dp.problems : [];
    var mine = pbItems().filter(function (p) { return p && (p.step === pk.step || ids.indexOf(p.id) >= 0); });
    if (!mine.length) return;
    root.appendChild(el("h3", "det-sub", "Problems"));
    mine.forEach(function (p) { root.appendChild(problemCard(p)); });
  }
  // ---------- dependency map dialog (FEATURES § 14.9; the dialog itself is depmap.js) ----------
  var DM = { back: null, hashDone: false, has: false };
  function dmPrograms() { // the active program first, then the queued ones in queue order, then the archived, newest first
    var ps = (S.tree && S.tree.programs) || [], out = [];
    function add(p, tag) { out.push({ key: p.key, label: (p.slug || p.key) + " (" + tag + ")" }); }
    ps.forEach(function (p) { if (p.state === "active") add(p, "running"); });
    ps.forEach(function (p) { if (p.state === "queued") add(p, "queued"); });
    ps.slice().reverse().forEach(function (p) { if (p.state !== "active" && p.state !== "queued") add(p, "archived"); });
    return out;
  }
  function dmProblem(id) {
    var it = pbItems().filter(function (p) { return p && p.step === id; })[0];
    return it ? { label: it.label || it.kind || "problem", reason: it.reason || "", now: it.now || "" } : null;
  }
  function dmHash(key, step, scope, topic) {
    var h = window.LoopDepMap.withHash(location.hash, key, step, scope, topic);
    try { history.replaceState(null, "", location.pathname + location.search + h); } catch (e) { /* the map still works */ }
  }
  function openDepMap(key, step, opener, scope, topic) { // scope: a deep link's; Show in map passes a step (Phase scope)
    var LM = window.LoopDepMap, progs = dmPrograms(), pid = S.pid;
    if (!LM || !pid || !progs.length) return;
    if (!key || !progs.some(function (p) { return p.key === key; })) key = progs[0].key;
    LM.open({ programs: progs, key: key, step: step || null, opener: opener || lpBtn("deps"), pid: pid, scope: scope || null, topic: topic || null,
      load: function (k, q) {
        var u = "/api/deps?p=" + encodeURIComponent(pid) + "&program=" + encodeURIComponent(k);
        Object.keys(q || {}).forEach(function (n) { u += "&" + n + "=" + encodeURIComponent(q[n]); });
        return api(u);
      },
      problem: dmProblem, csvText: window.LoopCharts && window.LoopCharts.csvText, onHash: dmHash,
      openStep: function (k, id) {
        var sp = stepSpec(id, k); if (!sp || pid !== S.pid) return;
        DM.back = { key: k, step: id };
        T.open[k] = true; pickStep(sp);
      } });
  }
  function depsButton(tr, p) { // the program row's "Dependencies" button
    if (!window.LoopDepMap) return;
    var b = el("button", "linkish small dm-prog", "Dependencies"); b.type = "button";
    b.setAttribute("aria-haspopup", "dialog"); b.setAttribute("data-key", p.key);
    b.setAttribute("aria-label", "Dependency map of " + (p.slug || p.key));
    b.addEventListener("click", function (ev) {
      ev.stopPropagation();
      openDepMap(p.key, null, function () {
        return Array.prototype.filter.call(document.querySelectorAll("#tree .dm-prog"), function (x) { return x.getAttribute("data-key") === p.key; })[0] || lpBtn("deps");
      }, "phase");
    });
    tr.firstChild.appendChild(b);
  }
  // ---------- program brief dialog (FEATURES § 15.5; the content is brief.js, text only) ----------
  // ---------- the screen button on every step (OWNER-UX § 6f.2, 4.5 S009g; live.js stepButton) ----------
  // Running → the Live screen pinned to the step; started before → its whole history; not started → disabled.
  function treeStep(pkey, id) { // the step's tree object (state, attempts), or null
    var t = S.tree, iId = fi("id"), hit = null;
    ((t && t.programs) || []).forEach(function (p) {
      if (hit || p.key !== pkey) return;
      (p.phases || []).forEach(function (ph) { (ph.steps || []).forEach(function (r) { if (!hit && r[iId] === id) hit = stepObj(p, r); }); });
    });
    return hit;
  }
  function screenBtn(parent, sp, o) { // sp: {program (slug), program_key, step, state}; o: its tree object when known
    var LL = window.LoopLive;
    if (!LL || !LL.stepButton || !parent || !sp || !sp.step) return null;
    o = o || treeStep(sp.program_key, sp.step) || {};
    var b = LL.stepButton({ slug: sp.program, pkey: sp.program_key, step: sp.step, state: o.state || sp.state, attempts: o.attempts || 0 });
    parent.appendChild(b); return b;
  }
  function runScreenBtn(parent, id) { // the Current step card(s): the running program's step
    var prog = runningProgram();
    if (prog) screenBtn(parent, { program: prog.slug, program_key: prog.key, step: id, state: "running" }, { state: "running" });
  }
  function briefButton(tr, p) { // the program row's "Brief" button: only for a program that has a brief
    if (!p.brief || !window.LoopBrief) return;
    var b = el("button", "linkish small brief-prog", "Brief"); b.type = "button";
    b.setAttribute("aria-haspopup", "dialog"); b.setAttribute("aria-label", "Brief of " + (p.slug || p.key));
    b.addEventListener("click", function (ev) { ev.stopPropagation(); openBrief(p); });
    tr.firstChild.appendChild(b);
  }
  function openBrief(p) {
    var LB = window.LoopBrief, pid = S.pid;
    if (!LB || !pid) return;
    dialog("Brief · " + (p.slug || p.key), function (body, okB) {
      body.classList.add("brief-body");
      body.appendChild(el("p", "muted", "Loading the brief…"));
      api("/api/brief?p=" + encodeURIComponent(pid) + "&program=" + encodeURIComponent(p.key)).then(function (d) {
        clear(body); body.appendChild(LB.build(document, d));
      }).catch(function (e) {
        clear(body); body.appendChild(el("p", "bad", "The brief could not be loaded (" + e.message + ")."));
      });
      okB.focus();
    }, "Close", function () {});
  }
  // a left-panel section button (4.5 S009q: the Logs and Dependencies chips left the top bar for the panel)
  function lpBtn(id) { return document.querySelector('#lp-list button[data-sec="' + id + '"]'); }
  function depsTop() { // the panel's Dependency map button, and a reload with #deps=… reopens the map once the tree is in
    var has = !!(window.LoopDepMap && S.tree && (S.tree.programs || []).length);
    if (has !== DM.has) { DM.has = has; syncSections(); }
    if (!has || DM.hashDone) return;
    DM.hashDone = true;
    var hh = window.LoopDepMap.parseHash(location.hash);
    if (hh) openDepMap(hh.key, hh.step, null, hh.scope || (hh.step ? "phase" : null), hh.topic);
  }
  function projProblems(p) { // red + amber count of a project card: the live snapshot for the open project
    var c = p.id === S.pid && pbSnap() && pbSnap().counts;
    if (c) { var n = (c.red || 0) + (c.amber || 0); return n ? { n: n, red: c.red || 0 } : null; }
    return p.problems ? { n: p.problems, red: p.problems_red || 0 } : null;
  }

  // ---------- unlock and controls (CONTROLS § 10.1, § 10.2) ----------
  // The write token lives only in memory and sessionStorage (never localStorage, a URL or a log).
  var SS_TOKEN = "loopster.token";
  var C = { data: null, pid: null, error: null, fetching: false, again: false, timer: null, mem: "", msg: "", form: false, treeKey: null,
    sched: null, schedErr: null };
  function tokenGet() {
    var t = null; try { t = sessionStorage.getItem(SS_TOKEN); } catch (e) { t = null; }
    return t || C.mem || "";
  }
  // Stores a token that passes the shape check (tokencheck.js); false, and nothing changed, when it does not.
  var TC = window.LoopsterTokenCheck || null;
  function tokenSet(t) {
    if (t) { t = TC ? TC.clean(String(t)) : null; if (!t) return false; }
    C.mem = t || "";
    try { if (t) sessionStorage.setItem(SS_TOKEN, t); else sessionStorage.removeItem(SS_TOKEN); } catch (e) { /* private mode: memory only */ }
    TK.me = null; TK.list = null; TK.secret = null;
    if (t) loadMe();
    document.dispatchEvent(new CustomEvent("loopster:token")); // the chat box (chat.js) reads again or locks
    return true;
  }
  var NOT_TOKEN = TC ? TC.MSG : "Not a token: it holds characters a token never has (paste only the part after #token=)";
  // ---------- admin and scoped tokens (FEATURES § 13.9, S052) ----------
  // TK.me = GET /api/token/me of the token in this tab; TK.pm = GET /api/permissions (catalogue, presets, maps);
  // TK.list = GET /api/tokens (admin only). A scoped token greys out every control it cannot use.
  var LT = window.LoopTokens || null;
  var TK = { me: null, pm: null, list: null, hosts: [], err: null, msg: null, busy: false, secret: null,
    form: { label: "", perms: [], platforms: "*", hosts: "*", expiry: "30", days: "" } };
  function tokenFetch(path) { // GET with the token; 401 drops it and locks the page
    if (remoteH()) return remoteCall("GET", path); // 4.12 S010c: another machine's project
    var t = tokenGet(), h = { "Accept": "application/json" };
    if (t) h["X-Loop-Token"] = t;
    return fetch(path, { headers: h, credentials: "same-origin" }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (r.status === 401 && t && tokenGet() === t) {
          tokenSet(""); C.msg = "Locked: token rejected (" + ((d && d.error) || "not valid") + ")"; renderLock(); renderControls();
        }
        return { status: r.status, ok: r.ok, data: d || {} };
      });
    }, function (e) { return { status: 0, ok: false, data: { error: e.message || "network error" } }; });
  }
  function loadMe() {
    var t = tokenGet();
    if (!t || TK.loadingFor === t) return;
    TK.loadingFor = t;
    if (!TK.pm) api("/api/permissions").then(function (d) { TK.pm = d; renderControls(); }, function () { /* old server: no maps */ });
    tokenFetch("/api/token/me").then(function (r) {
      if (TK.loadingFor === t) TK.loadingFor = null;
      if (tokenGet() !== t) return;
      TK.me = r.ok ? r.data : null;
      if (TK.me && TK.me.admin) loadTokens();
      renderLock(); renderControls(); renderTree(); renderMonitor(); renderProjects(); // the switches' permission
    });
  }
  function loadTokens() {
    tokenFetch("/api/tokens").then(function (r) {
      if (r.ok) { TK.list = r.data.tokens || []; TK.hosts = r.data.hosts || []; TK.err = null; }
      else TK.err = (r.data && r.data.error) || "HTTP " + r.status;
      renderControls();
    });
  }
  function scoped() { return !!(TK.me && TK.me.admin === false); }
  function isAdmin() { return !!(TK.me && TK.me.admin === true); }
  // Why the token in this tab cannot use a control (null = it can or the server decides).
  function permWhy(what) {
    if (!LT || !scoped()) return null;
    var perm = LT.permFor(TK.pm && TK.pm.maps, what);
    return LT.reason(TK.me, perm, S.pid, TK.pm && TK.pm.catalogue);
  }
  function readHashToken() { // #token=<t> → sessionStorage, then strip it from the address bar
    var h = location.hash || "", m = /(?:^#|&)token=([^&]*)/.exec(h);
    if (!m) return;
    var t = m[1]; try { t = decodeURIComponent(t); } catch (e) { /* keep raw */ }
    if (t) { if (tokenSet(t)) { C.msg = ""; DW.openAfterUnlock = true; } else C.msg = NOT_TOKEN; }
    var rest = h.replace(/(^#|&)token=[^&]*/, "$1").replace(/^#&/, "#").replace(/&$/, "");
    if (rest === "#") rest = "";
    try { history.replaceState(null, "", location.pathname + location.search + rest); } catch (e) { location.hash = ""; }
  }
  function readOnly() { return !!(C.data && C.data.server && C.data.server.read_only); }
  function unlocked() { return !!tokenGet(); }
  // Why a control cannot be used now, in text (null = usable). `action` is a § 8 action name; omit it
  // for settings, which need the full 3.7 kit.
  function ctlReason(action) {
    var d = C.data;
    if (!d) return C.error ? "Controls unavailable: " + C.error : "Loading controls";
    var cap = d.capabilities || {};
    if (readOnly()) return "Server is read-only";
    var acts = Array.isArray(cap.actions) ? cap.actions : [];
    if (action ? acts.indexOf(action) < 0 : !cap.full) {
      return cap.reason || ("Needs kit 3.7 (installed: " + (d.kit_installed || d.kit_version || "unknown") + ")");
    }
    if (!unlocked()) return "Unlock to change";
    if (scoped()) {
      if (action) return permWhy({ action: action });
      if (LT && !LT.anySettings(TK.me)) return "needs permission settings.…";
    }
    return null;
  }
  // POST helper for the write routes: token header, JSON body; 401 (token not valid) forgets the token, 429 says
  // wait; 403 with `permission` (a scoped token without it, FEATURES § 13.3) keeps it and shows the reason.
  function post(path, body) {
    if (remoteH()) return remoteCall("POST", path, body); // 4.12 S010c: another machine's project
    A.lastPost = now();
    var t = tokenGet(), h = { "Content-Type": "application/json", "Accept": "application/json" };
    if (t) h["X-Loop-Token"] = t;
    return fetch(path, { method: "POST", headers: h, body: JSON.stringify(body || {}), credentials: "same-origin" }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (r.status === 401 && t) {
          tokenSet(""); C.msg = "Locked: " + (d && d.error && d.error !== "token needed" ? String(d.error) : "token rejected (server restarted or rotated?)");
          renderLock(); renderControls();
        }
        else if (r.status === 429) { C.msg = "Too many bad tokens: wait 60 s"; renderLock(); }
        return { status: r.status, ok: r.ok && !(d && d.ok === false), data: d || {} };
      });
    }, function (e) { return { status: 0, ok: false, data: { ok: false, error: e.message || "network error" } }; });
  }
  // A call for a project on another machine (4.12 S010c, HUB-REMOTE.md § 5.2): LoopRemote sends it through the hub
  // route that reaches that machine (a page-level route stays here), with the token; {status, ok, data} as post()
  // gives it, and a rejected token locks the page the same way.
  function remoteCall(method, path, body) {
    var t = tokenGet(), h = { "Accept": "application/json" };
    if (method === "POST") { A.lastPost = now(); h["Content-Type"] = "application/json"; }
    if (t) h["X-Loop-Token"] = t;
    return window.LoopRemote.request(function (u, init) { return fetch(u, init); }, method, path, body,
      { h: S.h, p: S.pid }, h).then(function (r) {
      if (r.status === 401 && t && tokenGet() === t) {
        tokenSet(""); C.msg = "Locked: token rejected (" + ((r.data && r.data.error) || "not valid") + ")"; renderLock(); renderControls();
      }
      else if (r.status === 429 && /bad token/.test(String((r.data && r.data.error) || ""))) { C.msg = "Too many bad tokens: wait 60 s"; renderLock(); }
      return r;
    });
  }
  // The lock widget is drawn three times: in the Page group (#lock, ids "lock-…"), in the drawer head
  // (#ctl-drawer-lock, ids "dlock-…", DRAWER § 2.6) and in ⚙ Settings › Access (#access-lock, ids "alock-…"). Both share C.form and C.msg; renderLock() redraws both
  // and keeps the focus, caret and typed value of a token field that an SSE refetch redraws.
  function renderLock() {
    var keep = null;
    ["lock-input", "dlock-input", "alock-input"].forEach(function (id) {
      var n = $(id); if (!n) return;
      if (document.activeElement === n || n.value) {
        keep = keep || {};
        var k = { value: n.value, focus: document.activeElement === n, caret: null };
        try { k.caret = k.focus ? [n.selectionStart, n.selectionEnd] : null; } catch (e) { k.caret = null; }
        keep[id] = k;
      }
    });
    lockInto($("lock"), "lock");
    lockInto($("ctl-drawer-lock"), "dlock");
    lockInto($("access-lock"), "alock"); // ⚙ Settings › Access (4.5 S009w)
    if (keep) Object.keys(keep).forEach(function (id) {
      var n = $(id), k = keep[id]; if (!n) return;
      n.value = k.value;
      if (k.focus) { n.focus(); if (k.caret) { try { n.setSelectionRange(k.caret[0], k.caret[1]); } catch (e) { /* no selection API */ } } }
    });
    renderCtlButton();
    if (DW.ready && DW.openAfterUnlock) { DW.openAfterUnlock = false; if (unlocked()) openDrawer(null, { soft: true }); }
  }
  // Page-group "🎛 Controls" button (⚙ is Settings since 4.5 S009v) (DRAWER § 2.7): lock glyph or "(read-only)", and the pending + failed badge.
  // Called from renderLock, so it follows every token change (unlock, lock, a 403) and every controls refetch (SSE).
  function renderCtlButton() {
    var b = $("ctl-open"); if (!b) return;
    var ro = readOnly(), on = unlocked(), d = C.data;
    var n = d && (d.capabilities || {}).full ? LD.badgeCount(d.requests, now()) : 0;
    var lbl = ro ? "🎛 Controls (read-only)" : "🎛 Controls " + (on ? "🔓" : "🔒");
    var badge = $("ctl-badge") || el("span", "badge ctl-badge");
    badge.id = "ctl-badge";
    clear(b);
    b.appendChild(document.createTextNode(lbl));
    badge.textContent = n ? String(n) : ""; badge.hidden = !n;
    b.appendChild(badge);
    b.title = ro ? "Controls: values only, the server is read-only" : on ? "Controls: unlocked, changes allowed" : "Controls: locked, unlock to change";
    var al = ro ? "Controls, read-only" : "Controls, " + (on ? "unlocked" : "locked");
    if (n) al += ", " + n + (n === 1 ? " request" : " requests") + " pending or failed";
    b.setAttribute("aria-label", al);
  }
  function lockInto(root, prefix) {
    if (!root) return; clear(root);
    var on = unlocked(), ro = readOnly();
    var b = el("button", "chip lock-btn" + (on && !ro ? " on" : ""), ro ? "🔒 Read-only" : on ? (scoped() ? "🔓 " + String(TK.me.label || "scoped") : "🔓 Unlocked") : "🔒 Locked");
    b.type = "button"; b.id = prefix + "-btn";
    b.title = ro ? "Server is read-only: no change is possible" : on ? "Changes allowed. Click to lock." : "Click to paste the write token";
    b.setAttribute("aria-expanded", C.form ? "true" : "false");
    b.addEventListener("click", function () { C.form = !C.form; renderLock(); var i = $(prefix + "-input"); if (i) i.focus(); });
    root.appendChild(b);
    if (C.msg) root.appendChild(el("span", "lock-msg", C.msg));
    if (!C.form || ro) return;
    var f = el("form", "lock-form");
    if (on && scoped()) root.appendChild(meBox(prefix));
    if (on) {
      var lb = el("button", "chip", "Lock"); lb.type = "submit";
      lb.title = "Forget the token in this tab";
      f.appendChild(lb);
      f.addEventListener("submit", function (ev) {
        ev.preventDefault(); tokenSet(""); C.msg = ""; C.form = false; renderLock(); renderControls();
      });
    } else {
      var inp = el("input"); inp.id = prefix + "-input"; inp.type = "password"; inp.autocomplete = "off";
      inp.placeholder = "paste token"; inp.setAttribute("aria-label", "Write token"); inp.spellcheck = false;
      var ub = el("button", "chip", "Unlock"); ub.type = "submit";
      f.appendChild(inp); f.appendChild(ub);
      f.addEventListener("submit", function (ev) {
        ev.preventDefault();
        var v = inp.value.trim(); inp.value = "";
        var m = /(?:#|^)token=([^&\s]+)/.exec(v); if (m) v = m[1]; // a pasted URL works too
        if (!v) return;
        ["lock-input", "dlock-input", "alock-input"].forEach(function (id) { var o = $(id); if (o) o.value = ""; });
        if (!tokenSet(v)) { C.msg = NOT_TOKEN; renderLock(); return; }
        C.msg = ""; C.form = false; DW.openAfterUnlock = true; renderLock(); renderControls();
      });
    }
    root.appendChild(f);
  }
  function meBox(prefix) { // the scoped token's label, expiry and permissions (GET /api/token/me)
    var me = TK.me, box = el("div", "lock-me"); box.id = prefix + "-me";
    var ex = typeof me.expires === "number" ? "expires " + at(me.expires) : "never expires";
    box.appendChild(el("p", "lock-me-head", "Scoped token “" + String(me.label || "") + "” · " + ex));
    if (LT) box.appendChild(el("p", "muted small", LT.scopeText(me, platformNames())));
    var ul = el("ul", "lock-me-perms"), cat = (TK.pm && TK.pm.catalogue) || [];
    (Array.isArray(me.perms) ? me.perms : []).forEach(function (pid) {
      var e = null; cat.forEach(function (c) { if (c.id === pid) e = c; });
      var li = el("li", null, pid + (e ? " — " + e.allows : ""));
      ul.appendChild(li);
    });
    box.appendChild(ul);
    return box;
  }
  function platformNames() {
    var m = {}; (S.platforms || []).forEach(function (p) { if (p && p.id) m[p.id] = p.name || p.id; }); return m;
  }
  function fetchControls() { // one fetch per platform at a time; a request during it fetches again afterwards
    var pid = S.pid; if (!pid) return;
    if (C.fetching) { C.again = true; return; }
    C.fetching = true; C.again = false;
    api("/api/controls?p=" + encodeURIComponent(pid)).then(function (d) {
      if (pid !== S.pid) return;
      C.data = d; C.pid = pid; C.error = null;
      alertsFromControls(pid, d);
    }, function (e) {
      if (pid !== S.pid) return;
      C.data = null; C.error = e.message;
    }).then(function () {
      C.fetching = false;
      if (pid === S.pid) { renderLock(); renderControls(); fetchSchedule(pid); }
      if (C.again || pid !== S.pid) fetchControls();
    });
  }
  // The Schedule panel's rules (FEATURES § 12.6, S035), fetched after every controls fetch.
  function fetchSchedule(pid) {
    api("/api/schedule?p=" + encodeURIComponent(pid)).then(function (d) {
      C.sched = { pid: pid, data: d }; C.schedErr = null;
    }, function (e) { C.sched = null; C.schedErr = e.message; }).then(function () { if (pid === S.pid) renderControls(); });
  }
  function scheduleControls() { // SSE `controls` → refetch, debounced 500 ms (§ 9.7)
    clearTimeout(C.timer); C.timer = setTimeout(fetchControls, 500);
  }
  function valueText(v) {
    if (v === null || v === undefined || v === "") return "(empty)";
    if (Array.isArray(v)) return v.join(" ");
    if (typeof v === "object") { try { return JSON.stringify(v); } catch (e) { return String(v); } }
    return String(v);
  }
  // The controls render into the drawer (DRAWER § 3.2), open or closed, so the badge, the tree's rung…
  // buttons and the alerts keep working while it is closed. The focus and caret logic covers the drawer
  // head's quick actions and the body (the head's lock copy keeps its own in renderLock).
  function renderControls() {
    var root = $("ctl-drawer-body"); if (!root) return;
    var scope = $("ctl-drawer") || root, sdlg = $("settings-dlg"), sbody = $("settings-body");
    var ae = document.activeElement, fid = ae && ae.id && (scope.contains(ae) || (sdlg && sdlg.contains(ae))) ? ae.id : null, caret = null;
    try { caret = fid && (ae.type === "text" || ae.tagName === "TEXTAREA") ? [ae.selectionStart, ae.selectionEnd] : null; } catch (e) { caret = null; }
    var top = root.scrollTop, stop = sbody ? sbody.scrollTop : 0, tback = keepTableScroll(root), sback = keepTableScroll(sbody);
    renderDrawerHead();
    clear(root);
    renderControlsBody(root);
    renderSettings(); // the settings that left the drawer, in ⚙ Settings (4.5 S009w)
    root.scrollTop = top; tback();
    if (sbody) { sbody.scrollTop = stop; sback(); }
    if (fid && $(fid)) { // an SSE refetch re-renders while the owner types: keep the focus and caret
      var n = $(fid); n.focus();
      if (caret) { try { n.setSelectionRange(caret[0], caret[1]); } catch (e) { /* not a text field */ } }
    }
    var tk = JSON.stringify([C.data && C.data.overrides, ctlReason(), !!(C.data && (C.data.capabilities || {}).full)]);
    if (tk !== C.treeKey) { C.treeKey = tk; renderTree(); } // rung… buttons and override badges live in the tree
    if (pbGateKey() !== PB.gate) { renderProblems(); if (STEP.pick) renderStep(); } // problem buttons: lock, scope, read-only
    if (DW.panel && DW.open && $("ctl-p-" + DW.panel)) showPanel(DW.panel, DW.panelFocus);
  }
  // The 🎛 Controls drawer keeps the actions (OWNER-UX § 6k.4 6, 4.5 S009w; order: LoopDrawer.layout("drawer")).
  // Browser alerts and outside messages are in ⚙ Settings › Notifications (4.5 S009x).
  function renderControlsBody(root) {
    var d = C.data;
    if (!d) {
      root.appendChild(el("p", "muted", C.error ? "Controls unavailable: " + C.error : "Loading controls…"));
      settingsLink(root); return;
    }
    var why = ctlReason();
    ctlStateLine(root, d, why);
    remoteLocks(root); // 4.12 S010d: another machine's project
    renderRunner(root, d);
    renderForms(root, d, "drawer"); // 4.13: how many steps run at once
    renderQuestions(root, d);
    renderSchedule(root, d);
    renderTasks(root, d);
    renderRequests(root, d);
    renderOverrides(root, d);
    renderGated(root, d, why, "drawer");
    settingsLink(root);
  }
  function ctlStateLine(root, d, why) { // the kit, why changes are off, and the overlay and read errors
    var cap = d.capabilities || {};
    var st = el("p", "ctl-state");
    st.appendChild(el("span", "badge", cap.full ? "kit " + (d.kit_version || "3.7") : "limited"));
    st.appendChild(document.createTextNode(" " + (why ? "Settings: " + why + "." : "Settings can be changed (token set).")));
    if (!cap.full && !readOnly() && Array.isArray(cap.actions) && cap.actions.length) {
      st.appendChild(document.createTextNode(" Available here: " + cap.actions.join(", ") + "."));
    }
    root.appendChild(st);
    var errs = [];
    if (d.overlay_error) errs.push("Overlay: " + d.overlay_error);
    if (Array.isArray(d.errors)) errs = errs.concat(d.errors.map(String));
    errs.forEach(function (t) { root.appendChild(el("p", "ctl-err", "⚠ " + t)); });
  }
  function settingsLink(root) { // the drawer's way to the settings that moved out of it (§ 6k.4 6)
    var p = el("p", "ctl-settings-link"), a = el("a", "chip", "⚙ Settings…");
    a.href = "#settings=project"; a.id = "ctl-settings-link";
    p.appendChild(a);
    p.appendChild(document.createTextNode(" Settings of this project, this machine, notifications and access are in ⚙ Settings."));
    root.appendChild(p);
  }

  // ---------- ⚙ Settings tabs drawn from the controls data (OWNER-UX § 6k.4 5, 4.5 S009w) ----------
  // Warnings, This project, Machine and Access: the same render functions, write paths, token rules, validation
  // and audit as in the drawer before; drawn again on every controls render (view.js empties each tab's box).
  function setTab(root) { // the Settings tab a root sits in, or null (the drawer)
    var n = root && root.closest ? root.closest(".settings-box") : null;
    return n ? n.id.replace(/^settings-c-/, "") : null;
  }
  var SET_KIND = { notifications: "project", warnings: "project", project: "project", tiers: "project", machine: "machine", access: "access" };
  var SET_CLOSED = { presets: 1, history: 1, all: 1 }; // long panels start closed in the dialog
  function markSetting(node, tab, label, key, tip, kind, applies) {
    var LV = window.LoopView;
    if (node && tab && LV && LV.markSetting) LV.markSetting(node, tab, label, key, tip, kind || SET_KIND[tab], applies);
    return node;
  }
  function lockedLine(root) { // locked: the values are text to read; say why and where to unlock (§ 6k.4 4)
    if (readOnly() || unlocked()) return;
    var p = el("p", "card-sub ctl-why-off settings-locked"), a = el("a", null, "Access tab");
    a.href = "#settings=access";
    p.appendChild(document.createTextNode("Locked: these values can be read; unlock to change them ("));
    p.appendChild(a); p.appendChild(document.createTextNode(")."));
    root.appendChild(p);
  }
  function renderSettings() {
    var LV = window.LoopView;
    if (!LV || !LV.settingsPanel || !$("settings-c-project")) return;
    var d = C.data, why = ctlReason();
    var w = LV.settingsPanel("warnings"), pj = LV.settingsPanel("project"), m = LV.settingsPanel("machine");
    var tok = $("alock-input"), tv = tok ? tok.value : "", a = LV.settingsPanel("access"), nt = LV.settingsPanel("notifications");
    if (nt) renderNotifications(nt, d);
    // Warnings: the machine's usage level and the project's time and token levels (§ 6k.2)
    lockedLine(w);
    renderWarnLevel(w);
    if (d) renderForms(w, d, "warnings");
    else line(w, "muted", C.error ? "Project settings unavailable: " + C.error : "Loading the project's settings…");
    // This project
    if (!d) line(pj, "muted", C.error ? "Project settings unavailable: " + C.error : "Loading the project's settings…");
    else {
      ctlStateLine(pj, d, why);
      lockedLine(pj);
      renderForms(pj, d, "project");
      renderPresets(pj, d);
      renderHistory(pj, d);
      renderGated(pj, d, why, "project");
      renderAllSettings(pj, d, why);
    }
    // Tiers and vendors (FEATURES § 21.3–21.4, 4.8 S024)
    var tt = LV.settingsPanel("tiers");
    if (tt) renderTiersTab(tt, d, why);
    // Machine
    lockedLine(m);
    renderPolicy(m);
    // Access: the lock (a third copy of #lock, ids "alock-…"), the write token and the scoped tokens
    var al = el("div", "lock-row settings-item-lock"); al.id = "access-lock";
    var ls = el("section", "ctl-panel settings-access-lock");
    ls.appendChild(el("h4", "ctl-sub", "This tab's write token"));
    line(ls, "muted small", readOnly() ? "The server is read-only: nothing can be changed from this page." :
      "Unlock with the write token (or a scoped token) to change project, machine and access settings and to use 🎛 Controls. The token stays in this tab only.");
    ls.appendChild(al); a.appendChild(ls);
    markSetting(ls, "access", "Lock and unlock", "write token lock unlock", "Paste the write token to change settings; Lock forgets it in this tab", "tab");
    lockInto(al, "alock");
    if (tv && $("alock-input")) $("alock-input").value = tv;
    renderToken(a);
    renderTokens(a);
    if (!readOnly() && scoped()) line(a, "muted small", "Rotating the token and the scoped tokens list need the admin token.");
    if (LV.settingsRefresh) LV.settingsRefresh();
  }
  // ⚙ Settings › Tiers and vendors: the tier map (tier, candidates in order, installed and usable now, source) with
  // a per-tier edit (POST /api/control {op: "tiers"}: controls.py validates, audits, applies at the next attempt),
  // then the vendor keys (LOOPSTER_VENDOR_POLICY, LOOPSTER_RUNG_TRIAL_VENDORS, the limit fallback) as a form.
  var TIER_EDIT = { tier: null, text: "", err: "" };
  function renderTiersTab(root, d, why) {
    if (!d) { line(root, "muted", C.error ? "Project settings unavailable: " + C.error : "Loading the project's settings…"); return; }
    lockedLine(root);
    var tv = d.tiers, p = ctlPanel(root, "tiers", "Tier map", true);
    if (!tv || !LD.tierRows) { line(p, "muted", "No tier map: this project's kit is older than 4.8, or its agents.conf cannot be read."); return; }
    line(p, "card-sub", "Each step is planned on a tier (t1 simplest … t6 hardest). A tier lists the agents and models that can run it, in order; the first usable one runs the step. Changes apply from the next attempt.");
    var pwhy = permWhy({ op: "tiers" }), off = readOnly() || !unlocked() || !!why || !!pwhy || R.busy;
    if (pwhy && unlocked()) line(p, "card-sub ctl-why-off", "Disabled: " + pwhy);
    (tv.problems || []).forEach(function (pr) { line(p, "card-sub ctl-why-off", "tiers.conf line " + pr.line + ": " + pr.problem); });
    var wrap = el("div", "tablewrap"), tb = el("table", "fin ctl-table tier-table"), thr = el("tr");
    ["Tier", "Candidates, in order", "Source", ""].forEach(function (h) { thr.appendChild(el("th", null, h)); });
    var thead = el("thead"); thead.appendChild(thr); tb.appendChild(thead);
    var body = el("tbody"), ST = { ok: "✓", off: "⏸", missing: "✗" };
    LD.tierRows(tv).forEach(function (r) {
      var tr = el("tr"); tr.appendChild(el("td", "name", r.tier));
      var cc = el("td");
      if (TIER_EDIT.tier === r.tier && !off) {
        var inp = el("input", "ctl-input"); inp.type = "text"; inp.value = TIER_EDIT.text || r.text;
        inp.setAttribute("aria-label", "Candidates of " + r.tier + ", separated by spaces");
        inp.addEventListener("input", function () { TIER_EDIT.text = inp.value; });
        cc.appendChild(inp);
        if (TIER_EDIT.err) cc.appendChild(el("div", "card-sub ctl-why-off", TIER_EDIT.err));
      } else {
        r.candidates.forEach(function (c, i) {
          var chip = el("span", "badge tier-cand tier-" + c.state, (i + 1) + ". " + c.rung + " " + ST[c.state]);
          chip.title = c.state === "ok" ? "installed and usable now" : c.reason || (c.state === "off" ? "not usable now" : "not installed");
          cc.appendChild(chip); cc.appendChild(document.createTextNode(" "));
        });
        if (r.none) cc.appendChild(el("div", "card-sub ctl-why-off", "No candidate can run now: a step on this tier waits for one."));
      }
      tr.appendChild(cc);
      tr.appendChild(el("td", null, r.source));
      var ac = el("td", "ctl-btns");
      function btn(label, fn, title) { var b = el("button", "chip small", label); b.type = "button"; b.disabled = off; if (title) b.title = title; b.addEventListener("click", fn); ac.appendChild(b); }
      if (TIER_EDIT.tier === r.tier && !off) {
        btn("Save", function () {
          var rq = LD.tierRequest(r.tier, TIER_EDIT.text || r.text);
          if (rq.error) { TIER_EDIT.err = rq.error; renderControls(); return; }
          var t = r.tier; TIER_EDIT.err = "";
          runAct("Tier " + t + " = " + rq.candidates.join(" "), "/api/control", rq, function () { TIER_EDIT.tier = null; TIER_EDIT.text = ""; });
        });
        btn("Cancel", function () { TIER_EDIT.tier = null; TIER_EDIT.text = ""; TIER_EDIT.err = ""; renderControls(); });
      } else {
        btn("Edit", function () { TIER_EDIT.tier = r.tier; TIER_EDIT.text = r.text; TIER_EDIT.err = ""; renderControls(); }, "Change the candidates of " + r.tier);
        if (r.custom) btn("Reset", function () { runAct("Tier " + r.tier + " back to the default", "/api/control", { op: "tiers", verb: "reset", tier: r.tier }); }, "Back to the default: " + r.defaultText);
      }
      tr.appendChild(ac); body.appendChild(tr);
    });
    tb.appendChild(body); wrap.appendChild(tb); p.appendChild(wrap);
    line(p, "muted small", "✓ installed and usable now · ⏸ installed, not usable now · ✗ not installed. Write a candidate as <agent>:<model>-<effort>, e.g. claude:opus-high or codex:gpt-6.2-sol-medium.");
    renderForms(root, d, "tiers");
  }
  function renderAllSettings(root, d, why) { // the catalogue table: setting, value, source, since
    var cat = Array.isArray(d.catalogue) ? d.catalogue : [], vals = d.values || {};
    var nkeys = cat.filter(function (k) { return k && k.key; }).length;
    var all = ctlPanel(root, "all", "All settings (" + nkeys + ")", readOnly());
    if (!cat.length) {
      all.appendChild(el("p", "muted", "No settings table: " + (why || "the project reports no keys") + "."));
      return;
    }
    var runner = !!(d.state && d.state.runner_active);
    var wrap = el("div", "tablewrap"), tb = el("table", "fin ctl-table");
    var thr = el("tr");
    ["Setting", "Value", "Source", "Since"].forEach(function (h) { thr.appendChild(el("th", null, h)); });
    var thead = el("thead"); thead.appendChild(thr); tb.appendChild(thead);
    var body = el("tbody"), group = null;
    cat.forEach(function (k) {
      if (!k || !k.key) return;
      if (k.group !== group) {
        group = k.group;
        var gr = el("tr", "ctl-group"), gc = el("th", null, group || "Other"); gc.colSpan = 4; gc.scope = "colgroup";
        gr.appendChild(gc); body.appendChild(gr);
      }
      var v = vals[k.key] || {}, tr = el("tr");
      var nm = el("td", "name");
      nm.appendChild(el("span", "lbl", k.label || k.key));
      if (k.label && k.label !== k.key) nm.appendChild(el("span", "sub muted", k.key));
      tipAdd(null, k.label || k.key, k.help || tipId(k.key), { into: nm, id: k.key, key: k.key });
      tr.appendChild(nm);
      var vc = el("td", "ctl-val", valueText(v.value));
      if (v.below && v.source === "overlay") vc.appendChild(el("span", "sub muted", "below: " + valueText(v.below.value) + " (" + (v.below.source || "default") + ")"));
      tr.appendChild(vc);
      var src = v.source || "default";
      var sc = el("td"); sc.appendChild(el("span", "badge src-" + src.replace(/[^a-z.-]/g, ""), src === "env" && !runner ? "env (at next start)" : src));
      tr.appendChild(sc);
      tr.appendChild(el("td", "num", k.since ? "since " + k.since : "–"));
      body.appendChild(tr);
    });
    tb.appendChild(body); wrap.appendChild(tb); all.appendChild(wrap);
  }

  // ---------- Runner panel (CONTROLS § 10.2 item 1, § 10.4, S023) ----------
  var LS_CTLOPEN = "loopster.ctlopen";
  var R = { msg: null, busy: false, wait: null }; // msg = {text, ok}: the last action's result, kept across re-renders
  function ctlOpen(id, dflt) {
    var m = {}; try { m = JSON.parse(load(LS_CTLOPEN) || "{}") || {}; } catch (e) { m = {}; }
    return m[id] === undefined ? dflt : !!m[id];
  }
  // An old-kit platform (CONTROLS § 1.7): every 3.7 control area shows as a closed, disabled panel that
  // names the gate, so the owner sees what the upgrade brings. Nothing in it can be changed.
  // The panels (GATED_PANELS: LoopDrawer.gatedPanels) split as the drawer and This project split (4.5 S009w).
  function renderGated(root, d, why, where) {
    if ((d.capabilities || {}).full || readOnly()) return;
    LD.gatedPanels(where).forEach(function (g) {
      var p = ctlPanel(root, g[0], g[1] + " — " + (why || "needs kit 3.7"), false);
      p.classList.add("ctl-gated");
      line(p, "card-sub ctl-why-off", "Disabled: " + (why || "needs kit 3.7"));
    });
  }
  function ctlPanel(root, id, title, dflt) {
    var tab = setTab(root), sk = tab ? "s:" + id : id; // in ⚙ Settings: open unless long, own open state
    var det = el("details", "ctl-panel"); det.id = "ctl-p-" + id; det.open = ctlOpen(sk, tab ? !SET_CLOSED[id] : dflt);
    var sum = el("summary", null, title); det.appendChild(sum);
    var pid = id.indexOf("form-") === 0 ? null : "panel:" + id;
    tipAdd(null, title.replace(/ \(.*$/, ""), function () { return (pid && LTP && LTP.lookup(pid)) || PANEL_TIPS[id] || null; }, { into: sum, id: pid });
    det.addEventListener("toggle", function () {
      var m = {}; try { m = JSON.parse(load(LS_CTLOPEN) || "{}") || {}; } catch (e) { m = {}; }
      m[sk] = det.open; store(LS_CTLOPEN, JSON.stringify(m));
    });
    root.appendChild(det);
    // a form's fields are searchable one by one (renderForms); every other panel as a whole
    if (tab && id.indexOf("form-") !== 0) markSetting(det, tab, title.replace(/ \(.*$/, ""), id, PANEL_TIPS[id] || title, PANEL_KIND[id]);
    return det;
  }
  var PANEL_KIND = { "warn-level": "machine", policy: "machine", token: "access", tokens: "access", alerts: "browser", notify: "secret" }; // else the tab's kind
  var PANEL_TIPS = { // search words of the panels that are one item in ⚙ Settings
    presets: "Presets: named sets of settings to apply at once; save the current values as a preset",
    history: "History of setting changes; Undo a change, Reset overlay, Save as defaults",
    all: "All settings table: every key with its value, source and since version",
    policy: "Machine policy: max active workers slots, plan guard weekly 5-hour, platform priority order, chat into terminal sessions channel",
    "warn-level": "Usage warning level warn_usage_pct: plan usage % at which the logo turns amber and the Warnings list warns",
    token: "Write token: rotate the token; every other tab is locked",
    alerts: "Browser alerts: per event list pop-up sound, quiet hours, urgent repeat, tones volume, mute, desktop pop-up permission, recent alerts",
    notify: "Outside messages channels: ntfy Telegram e-mail desktop webhook, configured, Send test, loopster notify setup",
    tokens: "Scoped tokens: create a token with chosen permissions for other people or tabs, list and revoke" };
  function epochOf(v) { var n = typeof v === "number" ? v : parseFloat(v); return isFinite(n) && n > 0 ? n : null; }
  function errText(r) {
    var d = r.data || {};
    var t = d.error || d.reason || (r.status ? "HTTP " + r.status : "no answer");
    return String(t) + (d.field ? " (" + d.field + ")" : "");
  }
  function resultText(d) {
    if (!d) return "done";
    if (d.result === "pending") return "queued" + (d.waiting ? " (" + d.waiting + ")" : "");
    var out = d.output ? String(d.output).trim().split("\n").pop() : "";
    return (d.result || "done") + (out ? ": " + out.slice(0, 200) : "");
  }
  // Send one action or control change; the result or the server's refusal shows in the panel.
  function runAct(label, path, body, after) {
    if (R.busy) return;
    R.busy = true; R.msg = { text: label + "…", ok: true }; renderControls();
    post(path, Object.assign({ p: S.pid }, body)).then(function (r) {
      R.busy = false;
      R.msg = r.ok ? { text: "✓ " + label + ": " + resultText(r.data), ok: true } : { text: "✗ " + label + " refused: " + errText(r), ok: false };
      if (r.ok && after) after();
      renderControls(); fetchControls();
    });
  }
  function act(label, action, args, confirm, after) {
    runAct(label, "/api/action", { action: action, args: args || {}, confirm: confirm === undefined ? null : confirm }, after);
  }
  // Modal dialog (one at a time): build(body) fills it; ok() returns false to keep it open.
  function dialog(title, build, okLabel, ok) {
    var dl = $("ctl-dialog");
    if (!dl) { dl = el("dialog", "ctl-dialog"); dl.id = "ctl-dialog"; document.body.appendChild(dl); }
    clear(dl);
    var f = el("form", "ctl-dlg-form"); f.method = "dialog";
    var h = el("h3", null, title); h.id = "ctl-dialog-title"; f.appendChild(h);
    dl.setAttribute("aria-labelledby", "ctl-dialog-title");
    var body = el("div", "ctl-dlg-body"); f.appendChild(body);
    var bar_ = el("div", "ctl-btns");
    var okB = el("button", "chip on", okLabel); okB.type = "submit";
    var noB = el("button", "chip", "Cancel"); noB.type = "button";
    noB.addEventListener("click", function () { dl.close(); });
    bar_.appendChild(okB); bar_.appendChild(noB); f.appendChild(bar_);
    f.addEventListener("submit", function (ev) { ev.preventDefault(); if (ok() !== false) dl.close(); });
    dl.appendChild(f);
    build(body, okB);
    if (typeof dl.showModal === "function") { if (!dl.open) dl.showModal(); } else dl.setAttribute("open", "");
    var first = body.querySelector("input, select"); if (first) first.focus(); else okB.focus();
  }
  function radio(parent, name, value, label, help, checked) {
    var lb = el("label", "ctl-radio"), r = el("input"); r.type = "radio"; r.name = name; r.value = value; r.checked = !!checked;
    lb.appendChild(r); lb.appendChild(el("span", "lbl", " " + label));
    if (help) lb.appendChild(el("span", "sub muted", help));
    parent.appendChild(lb); return r;
  }
  function picked(parent, name) { var r = parent.querySelector("input[name=" + name + "]:checked"); return r ? r.value : null; }
  function localToEpoch(v) { // "YYYY-MM-DDTHH:MM" in the chosen display zone → epoch seconds
    var m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(v || ""); if (!m) return null;
    return Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]) / 1000 - S.tz * 60;
  }
  function epochToLocal(ts) {
    var d = new Date((ts + S.tz * 60) * 1000);
    return d.getUTCFullYear() + "-" + pad(d.getUTCMonth() + 1) + "-" + pad(d.getUTCDate()) + "T" + pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes());
  }
  function waitInfo(st) { // the current hold, window, guard, slot or usage wait → {kind, reason, until, since}
    var w = st.wait || (S.snap && S.snap.controls && S.snap.controls.wait) || null;
    if (w && (w.kind || w.reason || w.text)) {
      return { kind: w.kind || "wait", reason: w.reason || w.text || "", until: epochOf(w.until), since: epochOf(w.since) };
    }
    if (st.hold) return { kind: "hold", reason: st.hold.reason || "paused by the owner", until: epochOf(st.hold.until), since: null };
    if (S.snap && num(S.snap.waiting_until) && S.snap.waiting_until > now())
      return { kind: "wait", reason: S.snap.wait || "", until: S.snap.waiting_until, since: null };
    return null;
  }
  var WAIT_KIND = { hold: "paused (owner hold)", window: "outside the run window", guard: "plan-usage guard", slot: "waiting for a machine slot",
    usage: "usage limit", limit: "usage limit", budget: "budget reached", env: "environment fault back-off" };
  function waitText(w, t) {
    var s = "◐ Why waiting: " + (WAIT_KIND[w.kind] || w.kind) + (w.reason && w.reason !== w.kind ? " — " + w.reason : "");
    if (w.until) s += " · until " + at(w.until) + " " + tzLabel(S.tz) + " (in " + span(Math.max(0, w.until - t)) + (w.until - t < 3600 ? ", " + mss(Math.max(0, w.until - t)) : "") + ")";
    else s += w.kind === "hold" ? " · until released" : " · no end time";
    if (w.since) s += " · since " + at(w.since);
    return s;
  }
  function tickControls(t) {
    if (R.wait && R.wait.node.isConnected) R.wait.node.textContent = waitText(R.wait.w, t);
  }
  function boundaryWord(b) { return b === "program" ? "phase" : b; } // API value -> owner's word
  function btn(parent, label, action, onClick, reasons, extraWhy) {
    var why = extraWhy || ctlReason(action);
    var b = el("button", "chip", label); b.type = "button";
    if (readOnly()) return b; // read-only server: values only, no button (DRAWER § 2.8); the node stays detached
    if (why || R.busy) {
      b.disabled = true; b.title = why || "busy";
      if (why) { (reasons[why] = reasons[why] || []).push(label); }
    } else b.addEventListener("click", onClick);
    parent.appendChild(b);
    tipAdd(b, label, tipId(action), { why: why || null, docId: action }); // § 6b: what it does, and why it is disabled
    return b;
  }
  // One runner state line for the Runner panel and the drawer head (DRAWER § 2.6 item 3).
  function runnerStateText(st, step, w) {
    return !st.runner_active ? (st.hold ? "○ stopped · paused" : "○ stopped") :
      w && w.kind === "hold" ? "◐ paused" : w ? "◐ waiting" : st.stop_after_program ? "● running · stopping after phase" : step ? "● running " + step : "● between steps";
  }
  function runnerStateClass(st, w) { return st.runner_active ? (w ? "st-warn" : "st-ok") : "st-muted"; }
  function runnerWait(st) { return st.runner_active ? waitInfo(st) : (st.hold ? waitInfo({ hold: st.hold }) : null); }
  function runnerStep(st) {
    var cur = st.current || null, snapCur = S.snap && S.snap.current;
    return (cur && cur.step) || (snapCur && snapCur.id) || null;
  }
  // Sticky drawer head (DRAWER § 2.6): platform and kit, the lock copy, runner state and the quick actions
  // Stop after step · Resume · Pause…, gated and posted exactly like the Runner panel's buttons.
  function renderDrawerHead() {
    var plat = $("ctl-drawer-plat"), quick = $("ctl-drawer-quick"), d = C.data;
    if (plat) {
      var p = S.platforms.filter(function (x) { return x.id === S.pid; })[0];
      var kit = (p && p.kit_version) || (d && d.kit_version); // the project's own kit (kit_installed = machine's)
      plat.textContent = (p ? p.name : S.pid || "") + (kit ? " · kit " + kit : "");
      plat.title = plat.textContent;
    }
    renderLock();
    if (!quick) return;
    clear(quick);
    if (!d) { quick.appendChild(el("p", "muted small", C.error ? "Controls unavailable: " + C.error : "Loading controls…")); return; }
    var st = d.state || {}, w = runnerWait(st);
    line(quick, "ctl-state " + runnerStateClass(st, w), runnerStateText(st, runnerStep(st), w));
    if (readOnly()) return;
    var reasons = {}, row = el("div", "ctl-btns");
    btn(row, "Stop after step", "stop", function () { act("Stop after step", "stop"); }, reasons).id = "dq-stop";
    btn(row, "Resume", "resume", function () { act("Resume", "resume"); }, reasons).id = "dq-resume";
    btn(row, "Pause…", "pause", function () { pauseDialog(); }, reasons).id = "dq-pause";
    quick.appendChild(row);
    var whys = Object.keys(reasons);
    if (whys.length) line(quick, "card-sub ctl-why-off", "Disabled: " + whys.join("; "));
    if (R.msg) line(quick, "ctl-res small " + (R.msg.ok ? "st-ok" : "st-bad"), R.msg.text).setAttribute("role", "status");
  }
  function renderRunner(root, d) {
    var st = d.state || {}, cur = st.current || null, snapCur = S.snap && S.snap.current;
    var step = (cur && cur.step) || (snapCur && snapCur.id) || null;
    var prog = (cur && cur.program) || (S.snap && S.snap.program) || null;
    var p = ctlPanel(root, "runner", "Runner", true);
    R.wait = null;
    var w = st.runner_active ? waitInfo(st) : (st.hold ? waitInfo({ hold: st.hold }) : null);
    var sap = st.stop_after_program;
    line(p, "ctl-state card-value " + runnerStateClass(st, w), runnerStateText(st, step, w));
    var facts = [];
    if (st.stop_flag) facts.push("⚑ stop requested: ends after the current step");
    if (sap) facts.push("⚑ stopping after phase " + (sap.program || "current") + (String(sap.stay) === "1" ? " (stays stopped)" : ""));
    if (st.hold) facts.push("⏸ paused " + (epochOf(st.hold.until) ? "until " + at(epochOf(st.hold.until)) : "until released") + (st.hold.reason ? " — " + st.hold.reason : "") + (st.hold.by ? " (by " + st.hold.by + ")" : ""));
    var nsx = window.LoopDrawer && window.LoopDrawer.schedText ? window.LoopDrawer.schedText(st.next_scheduled, at) : "";
    if (nsx) facts.push("⏲ " + nsx);
    if (st.kill) facts.push("✖ kill pending: " + (st.kill.step || "?") + ", mode " + (st.kill.mode || "?"));
    if (st.upgrade) facts.push("⇪ upgrade pending at the next " + boundaryWord(st.upgrade.at || "step") + " boundary");
    if (st.upgrade_available) facts.push("kit " + st.upgrade_available.to + " is installed (this project: " + st.upgrade_available.from + ")");
    facts.push("autostart " + (st.autostart ? "on" : "off"));
    facts.forEach(function (f) { line(p, "card-line", f); });
    if (w) {
      R.wait = { node: line(p, "card-line st-warn ctl-why", ""), w: w };
      R.wait.node.setAttribute("role", "status");
      tickControls(now());
    } else line(p, "card-sub", st.runner_active ? "Why waiting: not waiting" : "");

    var reasons = {}, row = el("div", "ctl-btns");
    btn(row, "Stop after step", "stop", function () { act("Stop after step", "stop"); }, reasons);
    btn(row, "Resume", "resume", function () { act("Resume", "resume"); }, reasons);
    if (sap) btn(row, "Cancel stop after phase", "stop-after-program", function () { act("Cancel stop after phase", "stop-after-program", { cancel: true }); }, reasons);
    else btn(row, "Stop after phase…", "stop-after-program", function () {
      var also;
      dialog("Stop after phase", function (b) {
        b.appendChild(el("p", null, "The runner stops when phase " + (prog || "(current)") + " is finished, before the next queued phase starts."));
        b.appendChild(el("p", "muted", st.autostart ? "Autostart is on: the watchdog will start the runner again later (on the next queued phase) unless you tick Stay stopped."
          : "Autostart is off: the runner stays stopped until you resume it."));
        var lb = el("label", "ctl-radio"); also = el("input"); also.type = "checkbox"; also.checked = false;
        lb.appendChild(also); lb.appendChild(el("span", null, " Stay stopped after it (sets the stop flag when the phase ends, so the watchdog does not restart it)"));
        b.appendChild(lb);
      }, "Stop after phase", function () {
        var a = { program: "current" };
        if (also.checked) a.stay = true;
        act("Stop after phase", "stop-after-program", a);
      });
    }, reasons);
    btn(row, "Pause…", "pause", function () { pauseDialog(); }, reasons);
    if (st.hold) btn(row, "Release", "release", function () { act("Release", "release"); }, reasons);
    btn(row, "Kill now…", "kill", function () { killDialog(step, runningIds(st)); }, reasons, step && st.runner_active ? null : (ctlReason("kill") || "no step is running"));
    btn(row, st.autostart ? "Autostart: turn off" : "Autostart: turn on", "autostart", function () {
      act(st.autostart ? "Autostart off" : "Autostart on", "autostart", { state: st.autostart ? "off" : "on" });
    }, reasons);
    if (st.upgrade) btn(row, "Cancel upgrade", "upgrade", function () { act("Cancel upgrade", "upgrade", { cancel: true }); }, reasons);
    else if (st.upgrade_available) {
      ["step", "program"].forEach(function (bd) {
        btn(row, "Upgrade at next " + boundaryWord(bd) + "…", "upgrade", function () {
          dialog("Upgrade the kit", function (b) {
            b.appendChild(el("p", null, "Upgrade this project's kit from " + st.upgrade_available.from + " to " + st.upgrade_available.to +
              " at the next " + boundaryWord(bd) + " boundary."));
            b.appendChild(el("p", "muted", "The runner stops there, install.sh runs and commits, then the runner starts again."));
          }, "Upgrade at next " + boundaryWord(bd), function () { act("Upgrade at next " + boundaryWord(bd), "upgrade", { at: bd }); });
        }, reasons);
      });
    }
    if (row.firstChild) p.appendChild(row);

    // Max iterations: a key (§ 8.1), set through /api/control. Read-only: the value is in All settings.
    var mi = (d.values || {}).MAX_ITERATIONS, miWhy = ctlReason();
    if (!readOnly() && (mi || (d.catalogue || []).some(function (k) { return k && k.key === "MAX_ITERATIONS"; }))) {
      var f = el("form", "ctl-inline");
      var lb = el("label", null, "Max iterations "), inp = el("input");
      inp.type = "text"; inp.setAttribute("inputmode", "numeric"); inp.size = 7; inp.id = "ctl-maxit";
      inp.value = mi && mi.value !== undefined && mi.value !== null ? String(mi.value) : "0";
      lb.htmlFor = "ctl-maxit"; f.appendChild(lb); f.appendChild(inp);
      f.appendChild(el("span", "muted small", " 0 = no limit · " + (mi && mi.source ? mi.source : "default") + " "));
      var sb = el("button", "chip", "Set"); sb.type = "submit"; f.appendChild(sb);
      if (miWhy || R.busy) { inp.disabled = true; sb.disabled = true; sb.title = miWhy || "busy"; if (miWhy) (reasons[miWhy] = reasons[miWhy] || []).push("Max iterations"); }
      f.addEventListener("submit", function (ev) {
        ev.preventDefault();
        var v = inp.value.trim();
        if (!/^\d{1,6}$/.test(v)) { R.msg = { text: "✗ Max iterations: enter a whole number (0 = no limit)", ok: false }; renderControls(); return; }
        runAct("Max iterations = " + v, "/api/control", { op: "set", key: "MAX_ITERATIONS", value: v });
      });
      p.appendChild(f);
    }
    Object.keys(reasons).forEach(function (why) { line(p, "card-sub ctl-why-off", "Disabled (" + reasons[why].join(", ") + "): " + why); });
    if (R.msg) {
      var m = line(p, "ctl-res " + (R.msg.ok ? "st-ok" : "st-bad"), R.msg.text);
      m.setAttribute("role", "status");
    }
  }
  function pauseDialog() {
    var body;
    dialog("Pause the runner", function (b) {
      body = b;
      b.appendChild(el("p", "muted", "The runner stays alive and starts no new step; the running step finishes. Times are in " + tzLabel(S.tz) + "."));
      var r1 = radio(b, "pmode", "hours", "For N hours", null, true);
      var h = el("input"); h.type = "text"; h.setAttribute("inputmode", "decimal"); h.value = "2"; h.size = 6; h.name = "phours";
      h.setAttribute("aria-label", "Hours (0.25 to 720)"); r1.parentNode.appendChild(h); r1.parentNode.appendChild(el("span", "muted small", " hours (0.25–720)"));
      var r2 = radio(b, "pmode", "until", "Until a time", null, false);
      var u = el("input"); u.type = "datetime-local"; u.name = "puntil"; u.value = epochToLocal(Math.ceil(now() / 3600) * 3600 + 3600);
      u.setAttribute("aria-label", "Until (" + tzLabel(S.tz) + ")"); r2.parentNode.appendChild(u);
      radio(b, "pmode", "indefinite", "Until released", "Only Release (or Resume) ends it.", false);
      var rl = el("label", "ctl-radio", "Reason (optional) "), rs = el("input"); rs.type = "text"; rs.name = "preason"; rs.maxLength = 120;
      rl.appendChild(rs); b.appendChild(rl);
      b.appendChild(el("p", "ctl-err", "")).id = "ctl-dlg-err";
    }, "Pause", function () {
      var mode = picked(body, "pmode"), err = $("ctl-dlg-err"), args = {}, until = null;
      var reason = body.querySelector("input[name=preason]").value.trim();
      if (mode === "hours") {
        var hv = body.querySelector("input[name=phours]").value.trim();
        if (!/^\d{1,3}(\.\d{1,2})?$/.test(hv) || +hv < 0.25 || +hv > 720) { err.textContent = "Hours: a number from 0.25 to 720."; return false; }
        args.hours = hv; until = now() + 3600 * hv;
      } else if (mode === "until") {
        until = localToEpoch(body.querySelector("input[name=puntil]").value);
        if (!until || until <= now()) { err.textContent = "Until: pick a time in the future."; return false; }
        args.until = Math.round(until);
      } else args.indefinite = true;
      if (reason) args.reason = reason;
      var label = mode === "indefinite" ? "Pause until released" : "Pause until " + at(until);
      if (mode === "indefinite" || until - now() > 86400) { // § 10.4: longer than 24 h or until released → confirm
        if (!err.dataset.confirmed) {
          err.dataset.confirmed = "1";
          err.textContent = mode === "indefinite" ? "This pause has no end: press Pause again to confirm." :
            "This pause lasts until " + at(until) + " " + tzLabel(S.tz) + " (more than 24 h): press Pause again to confirm.";
          return false;
        }
      }
      act(label, "pause", args);
    });
    var radios = body.querySelectorAll("input[name=pmode]"), e0 = $("ctl-dlg-err");
    Array.prototype.forEach.call(body.querySelectorAll("input"), function (i) {
      i.addEventListener("input", function () { delete e0.dataset.confirmed; e0.textContent = ""; });
      i.addEventListener("change", function () { delete e0.dataset.confirmed; e0.textContent = ""; });
    });
    void radios;
  }
  var KILL_MODES = [
    ["retry", "Retry on the same rung", "The step starts again on the same model; not counted as a stall."],
    ["escalate", "Escalate", "The step starts again one rung stronger."],
    ["defer", "Defer the step", "The step is marked deferred and goes to the owner queue; the runner moves on."],
    ["stop", "Stop the runner", "The attempt ends and the runner stops."]];
  function runningIds(st) { // the controls state's running steps (parallel mode), else the snapshot's
    var ids = (st && Array.isArray(st.running) ? st.running : []).map(function (r) { return r.step; }).filter(Boolean);
    return ids.length ? ids : snapRunning().map(function (c) { return c.id; }).filter(Boolean);
  }
  // ---------- Schedule panel (FEATURES § 12.6, S035): buttons and pickers only, every change confirmed ----------
  function schedAt(t) { return at(t, true) + " " + tzLabel(S.tz); }
  function renderSchedule(root, d) {
    var LD = window.LoopDrawer, p = ctlPanel(root, "schedule", "Schedule", false);
    if (!LD || !LD.schedRows) return;
    var sc = C.sched && C.sched.pid === S.pid ? C.sched.data : null;
    line(p, "card-sub", "Pause, stop, resume or start the runner later: at a time, after a step, or after a step of another project; or retry, resolve or skip a blocked step at a time. Times are in " + tzLabel(S.tz) + ".");
    var reasons = {}, row = el("div", "ctl-btns");
    btn(row, "Pause…", "schedule-add", function () { schedDialog("pause"); }, reasons).id = "sch-pause";
    btn(row, "Stop after a step…", "schedule-add", function () { schedDialog("stop"); }, reasons).id = "sch-stop";
    btn(row, "Resume or start…", "schedule-add", function () { schedDialog("resume"); }, reasons).id = "sch-resume";
    btn(row, "Retry, resolve or skip a step…", "schedule-add", function () { schedDialog("problem"); }, reasons).id = "sch-problem";
    if (row.firstChild) p.appendChild(row);
    if (!sc) { line(p, "muted", C.schedErr ? "Schedule unavailable: " + C.schedErr : "Loading the schedule…"); return; }
    if (sc.error) line(p, "card-sub ctl-why-off", "Schedule: " + sc.error);
    var rows = LD.schedRows(sc.rules, schedAt), list = el("ul", "sch-list");
    list.id = "sch-list";
    rows.forEach(function (r) {
      var li = el("li", "sch-row sch-" + r.state.replace(/[^a-z]/g, ""));
      li.appendChild(el("span", "badge", r.state));
      li.appendChild(el("span", "sch-text", " " + r.text));
      if (r.result) li.appendChild(el("span", "sub muted", " " + r.result));
      if (r.cancel) {
        var cb = btn(li, "Cancel", "schedule-cancel", function () {
          dialog("Cancel a scheduled action", function (b) {
            b.appendChild(el("p", null, "Cancel “" + r.text + "”? Nothing else changes."));
          }, "Cancel the action", function () { act("Cancel scheduled action", "schedule-cancel", { id: r.id }); });
        }, reasons);
        cb.classList.add("sch-cancel");
      }
      list.appendChild(li);
    });
    if (rows.length) p.appendChild(list); else line(p, "muted", "No scheduled action.");
    var startPending = (sc.rules || []).some(function (r) { return r && r.state === "pending" && /^(resume-at|start-at|resume-after)$/.test(r.kind); });
    if (startPending && sc.scheduler && sc.scheduler.running === false) {
      line(p, "card-line st-warn", "The machine scheduler is not running: a resume or start of a stopped runner fires only while it runs.").id = "sch-hint";
      var hb = el("div", "ctl-btns");
      btn(hb, "Start the machine scheduler", "scheduler-start", function () {
        dialog("Start the machine scheduler", function (b) {
          b.appendChild(el("p", null, "Start the machine scheduler in the background. It starts stopped runners at their scheduled time and never starts a second runner."));
        }, "Start it", function () { act("Start the machine scheduler", "scheduler-start"); });
      }, reasons);
      if (hb.firstChild) p.appendChild(hb);
    }
    Object.keys(reasons).forEach(function (why) { line(p, "card-sub ctl-why-off", "Disabled (" + reasons[why].join(", ") + "): " + why); });
  }
  function schedOption(sel, value, text) { var o = el("option", null, text); o.value = value; sel.appendChild(o); return o; }
  function schedStepOptions(sel, steps, programs) {
    clear(sel);
    if (!steps.length && !(programs || []).length) { schedOption(sel, "", "no pending step").disabled = true; return; }
    steps.forEach(function (st) { schedOption(sel, st.id, st.id + (st.state === "running" ? " (running)" : "") + (st.title ? " — " + st.title.slice(0, 60) : "")); });
    (programs || []).forEach(function (pg) { schedOption(sel, pg.slug, "phase " + pg.slug + " finished (" + pg.state + ")"); });
  }
  function schedDialog(what) {
    var LD = window.LoopDrawer, body, okBtn;
    var titles = { pause: "Schedule a pause", stop: "Stop after a step", resume: "Resume or start the runner",
      problem: "Retry, resolve or skip a blocked step later" };
    var whens = what === "pause" ? [["now", "Now"], ["time", "At a time"], ["step", "Right after a step is done"], ["program", "When the current phase is finished (the runner stops)"]]
      : what === "stop" ? [["step", "Right after a step is done"]]
      : what === "problem" ? [["time", "At a time"]]
      : [["now", "Now"], ["time", "At a time"], ["other", "When a step or phase of another project is done"]];
    dialog(titles[what], function (b, okB) {
      body = b; okBtn = okB;
      b.appendChild(el("p", "muted", "Times are in " + tzLabel(S.tz) + ". A running step always finishes first."));
      if (what === "problem") { // FEATURES § 14.7 (S023b): the request is written at the time; a step that is not blocked then fails it
        var fp = el("fieldset", "ctl-fs"); fp.appendChild(el("legend", null, "What"));
        radio(fp, "sprob", "retry-now", "Retry now", "Check the step again; a step you set aside runs again. Without a step: every blocked step, and the current wait ends.", true);
        radio(fp, "sprob", "resolve", "Mark resolved", "The blocked step runs next, without a check.", false);
        radio(fp, "sprob", "skip", "Skip", "Set the step aside; the steps that do not depend on it run first. Needs a reason.", false);
        b.appendChild(fp);
      }
      var fw = el("fieldset", "ctl-fs"); fw.appendChild(el("legend", null, "When"));
      whens.forEach(function (w, i) { radio(fw, "swhen", w[0], w[1], null, i === (what === "pause" ? 1 : 0)); });
      b.appendChild(fw);
      var tl = el("label", "ctl-radio sch-for-time", "Time "), ti = el("input"); ti.type = "datetime-local"; ti.name = "sat";
      ti.value = epochToLocal(Math.ceil(now() / 3600) * 3600 + 3600); tl.appendChild(ti); b.appendChild(tl);
      var sl = el("label", "ctl-radio sch-for-step", "Step "), ss = el("select"); ss.name = "sstep";
      schedStepOptions(ss, LD.schedSteps(S.tree), null); sl.appendChild(ss); b.appendChild(sl);
      if (what === "problem") {
        ss.insertBefore(schedOption(ss, "", "every blocked step (retry now only)"), ss.firstChild); ss.value = "";
        var rl = el("label", "ctl-radio", "Reason (needed to skip) "), ri = el("input"); ri.type = "text"; ri.name = "sreason"; ri.maxLength = 200;
        rl.appendChild(ri); b.appendChild(rl);
      }
      if (what === "resume") {
        var pl = el("label", "ctl-radio sch-for-other", "Project "), ps = el("select"); ps.name = "splat";
        var others = S.platforms.filter(function (x) { return x && x.id && x.id !== S.pid; });
        schedOption(ps, "", others.length ? "pick a project" : "no other project").disabled = true;
        others.forEach(function (x) { schedOption(ps, x.id, x.name || x.id); });
        ps.value = "";
        var gl = el("label", "ctl-radio sch-for-other", "Step or phase "), gs = el("select"); gs.name = "starget";
        schedOption(gs, "", "pick a project first").disabled = true;
        ps.addEventListener("change", function () {
          var pid = ps.value; clear(gs); schedOption(gs, "", "loading…").disabled = true;
          api("/api/tree?p=" + encodeURIComponent(pid)).then(function (t) {
            if (ps.value === pid) schedStepOptions(gs, LD.schedSteps(t), LD.schedPrograms(t));
          }, function (e) { clear(gs); schedOption(gs, "", "unavailable: " + e.message).disabled = true; });
        });
        pl.appendChild(ps); gl.appendChild(gs); b.appendChild(pl); b.appendChild(gl);
        var kl = el("label", "ctl-radio"), kc = el("input"); kc.type = "checkbox"; kc.name = "sstart";
        kl.appendChild(kc); kl.appendChild(el("span", null, " Start only: keep a pause (only for a time)")); b.appendChild(kl);
      }
      if (what === "pause") {
        var fd = el("fieldset", "ctl-fs sch-for-pause"); fd.appendChild(el("legend", null, "How long"));
        radio(fd, "sdur", "indefinite", "Until released", null, true);
        var rh = radio(fd, "sdur", "hours", "For N hours", null, false);
        var hi = el("input"); hi.type = "text"; hi.name = "shours"; hi.size = 6; hi.value = "2"; hi.setAttribute("inputmode", "decimal");
        hi.setAttribute("aria-label", "Hours (0.25 to 720)"); rh.parentNode.appendChild(hi);
        var ru = radio(fd, "sdur", "until", "Until a time", null, false);
        var ui = el("input"); ui.type = "datetime-local"; ui.name = "suntil"; ui.value = epochToLocal(Math.ceil(now() / 3600) * 3600 + 3 * 3600);
        ui.setAttribute("aria-label", "Until (" + tzLabel(S.tz) + ")"); ru.parentNode.appendChild(ui);
        b.appendChild(fd);
      }
      var nl = el("label", "ctl-radio sch-for-rule", "Note (optional) "), ni = el("input"); ni.type = "text"; ni.name = "snote"; ni.maxLength = 120;
      nl.appendChild(ni); b.appendChild(nl);
      b.appendChild(el("p", "ctl-err", "")).id = "ctl-dlg-err";
      function sync() {
        var w = picked(b, "swhen");
        function show(cls, on) { Array.prototype.forEach.call(b.querySelectorAll("." + cls), function (n) { n.hidden = !on; }); }
        show("sch-for-time", w === "time"); show("sch-for-step", w === "step" || what === "problem"); show("sch-for-other", w === "other");
        show("sch-for-pause", w !== "program"); show("sch-for-rule", w === "time" || w === "step" || w === "other");
        var e = $("ctl-dlg-err"); if (e) { e.textContent = ""; delete e.dataset.confirmed; }
        okBtn.textContent = "Schedule";
      }
      Array.prototype.forEach.call(b.querySelectorAll("input, select"), function (n) { n.addEventListener("change", sync); });
      sync();
    }, "Schedule", function () {
      var err = $("ctl-dlg-err"), q = function (n) { return body.querySelector("[name=" + n + "]"); };
      var f = { what: what, when: picked(body, "swhen") };
      if (what === "resume" && q("sstart") && q("sstart").checked && f.when !== "other") f.what = "start";
      if (f.when === "time") f.at = localToEpoch(q("sat").value);
      if (f.when === "step") f.step = q("sstep").value;
      if (what === "problem") { f.what = picked(body, "sprob"); f.step = q("sstep").value; f.reason = q("sreason").value; }
      if (f.when === "other") { f.platform = q("splat").value; f.target = q("starget").value; }
      if (what === "pause" && f.when !== "program") {
        var dur = picked(body, "sdur");
        if (dur === "hours") f.hours = q("shours").value.trim();
        else if (dur === "until") f.until = localToEpoch(q("suntil").value);
      }
      if (q("snote") && f.when !== "now" && f.when !== "program") f.note = q("snote").value;
      var req = LD.schedRequest(f, now());
      if (req.error) { err.textContent = req.error + "."; delete err.dataset.confirmed; return false; }
      var text = LD.schedSummary(req, schedAt), key = JSON.stringify(req);
      if (err.dataset.confirmed !== key) { // confirm: the plain sentence first, the second press sends it
        err.dataset.confirmed = key;
        err.textContent = text + " Press Schedule again to confirm.";
        okBtn.textContent = "Confirm";
        return false;
      }
      act(text.replace(/\.$/, ""), req.action, req.args);
    });
  }
  function killDialog(step, ids) {
    if (!step) return;
    var body, okBtn, typed, many = ids && ids.length > 1;
    dialog(many ? "Kill one running step now" : "Kill step " + step + " now", function (b, okB) {
      body = b; okBtn = okB;
      if (many) { // parallel mode (FEATURES § 5.6): "Kill now…" targets one step; the others keep running
        var sf = el("fieldset", "ctl-fs"); sf.appendChild(el("legend", null, "Step to kill (the other running steps go on)"));
        ids.forEach(function (id, i) { radio(sf, "kstepid", id, id, null, i === 0); });
        b.appendChild(sf);
        sf.addEventListener("change", function () {
          step = picked(b, "kstepid") || step; okBtn.disabled = typed.value.trim() !== step;
          lb.firstChild.textContent = "Type the step id (" + step + ") to confirm ";
        });
        step = ids[0];
      }
      b.appendChild(el("p", null, "The running attempt of " + (many ? "the chosen step" : step) + " is ended at once. Its uncommitted work stays in " + (many ? "its worktree" : "the working tree") + " for the next attempt."));
      var fs = el("fieldset", "ctl-fs"); fs.appendChild(el("legend", null, "After the kill"));
      KILL_MODES.forEach(function (m, i) { radio(fs, "kmode", m[0], m[1], m[2], i === 0); });
      b.appendChild(fs);
      var lb = el("label", "ctl-radio", "Type the step id (" + step + ") to confirm ");
      typed = el("input"); typed.type = "text"; typed.autocomplete = "off"; typed.spellcheck = false; typed.size = 8; typed.name = "kstep";
      lb.appendChild(typed); b.appendChild(lb);
      okB.disabled = true;
      typed.addEventListener("input", function () { okBtn.disabled = typed.value.trim() !== step; });
    }, "Kill now", function () {
      if (typed.value.trim() !== step) return false;
      var mode = picked(body, "kmode") || "retry";
      act("Kill " + step + " (" + mode + ")", "kill", { step: step, mode: mode }, step);
    });
  }

  // ---------- Settings forms from the catalogue (CONTROLS § 10.2 item 2, § 10.3, S024) ----------
  // No hand-written key list: every key of a group in FORM_GROUPS gets the widget of its catalogue type.
  // Edits stay in F across re-renders (SSE refetches) until applied or discarded; the server's message
  // for a key shows under its field.
  var FORM_GROUPS = ["Time", "Models", "Budget", "Retries", "Worker", "Runner", "Notifications"];
  var ADVANCED_TYPES = { ladder: 1, ere: 1 };
  var F = { pid: null, edits: {}, errs: {}, msg: null, busy: false };
  var DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
  function formState() {
    if (F.pid !== S.pid) { F.pid = S.pid; F.edits = {}; F.errs = {}; F.msg = null; }
    return F;
  }
  function ladderOf(d) {
    var v = d && d.values && d.values.LOOPSTER_LADDER;
    return String(v && v.value || "").split(/\s+/).filter(Boolean);
  }
  function durText(secs) {
    if (!num(secs)) return "";
    if (secs % 86400 === 0 && secs >= 86400 * 2) return secs / 86400 + "d";
    if (secs % 3600 === 0 && secs >= 3600) return secs / 3600 + "h";
    if (secs % 60 === 0 && secs >= 60) return secs / 60 + "m";
    return secs + "s";
  }
  function rangeHint(k) {
    var t = k.type, lo = k.lo, hi = k.hi, h = [];
    if (t === "auto_int") h.push("automatic, or a number " + lo + "–" + hi);
    else if (num(lo) && num(hi)) h.push(t === "duration" ? durText(lo) + "–" + durText(hi) : lo + "–" + hi);
    else if (num(hi)) h.push("max " + (t === "money" ? "$" : "") + (hi % 1e9 === 0 ? hi / 1e9 + "G" : hi % 1e6 === 0 ? hi / 1e6 + "M" : hi));
    if (t === "percent") h.push("0–100 %");
    // 0 switches the limit off: these types, a 0 allowed outside the range, or an int that defaults to 0.
    if ({ ratio: 1, percent: 1, count: 1, money: 1 }[t] || k.zero_ok || (t === "int" && lo === 0 && k["default"] === "0")) h.push("0 = off");
    if (t === "count") h.push("k, M, G allowed");
    return h.join(" · ");
  }
  function appliesText(a) {
    return a === "next" ? "next attempt" : a === "wait" ? "in waits" : a || "";
  }
  // Windows grammar (§ 7.1): "<days> <HH:MM>-<HH:MM>" joined by ";". days: daily | mon-fri | sat,sun | mon.
  function parseDays(s) {
    var out = {};
    String(s).toLowerCase().split(",").forEach(function (part) {
      part = part.trim(); if (!part) return;
      if (part === "daily") { DAYS.forEach(function (x) { out[x] = 1; }); return; }
      var m = part.split("-"), a = DAYS.indexOf(m[0]), b = m.length > 1 ? DAYS.indexOf(m[1]) : a;
      if (a < 0 || b < 0) return;
      for (var i = a; ; i = (i + 1) % 7) { out[DAYS[i]] = 1; if (i === b) break; }
    });
    return out;
  }
  function parseWindows(s) {
    return String(s || "").split(";").map(function (e) { return e.trim(); }).filter(Boolean).map(function (e) {
      var m = /^(\S+)\s+(\d{1,2}:\d{2})-(\d{1,2}:\d{2})$/.exec(e);
      return m ? { days: parseDays(m[1]), from: m[2], to: m[3] } : { days: {}, from: "", to: "", raw: e };
    });
  }
  function daysText(days) {
    var on = DAYS.filter(function (x) { return days[x]; });
    if (on.length === 7) return "daily";
    var a = DAYS.indexOf(on[0]), contiguous = on.length > 2 && on.every(function (x, i) { return DAYS.indexOf(x) === a + i; });
    return contiguous ? on[0] + "-" + on[on.length - 1] : on.join(",");
  }
  function windowsText(rows) {
    return rows.map(function (r) { return r.raw !== undefined ? r.raw : daysText(r.days) + " " + r.from + "-" + r.to; }).join("; ");
  }
  function splitDuration(v) {
    var m = /^(\d+)([smhd]?)$/.exec(String(v || "").trim());
    return m ? { n: m[1], u: m[2] || "s" } : { n: String(v || ""), u: "m" };
  }
  var TZ_LIST = null;
  function tzList() {
    if (TZ_LIST === null) {
      try { TZ_LIST = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : []; } catch (e) { TZ_LIST = []; }
    }
    return TZ_LIST;
  }
  function option(sel, value, text) { var o = el("option", null, text); o.value = value; sel.appendChild(o); return o; }
  // One widget per catalogue type; set(v) records an edit (a string in the § 7.1 grammar).
  function fieldWidget(k, cur, ladder, set, disabled) {
    var id = "ctl-f-" + k.key, t = k.type, box = el("div", "ctl-widget"), first = null;
    function text(mode) {
      var i = el("input"); i.type = "text"; i.id = id; i.value = cur; i.disabled = disabled;
      if (mode) i.setAttribute("inputmode", mode);
      i.addEventListener("input", function () { set(i.value.trim()); });
      return i;
    }
    if (t === "bool") {
      var c = el("input"); c.type = "checkbox"; c.id = id; c.checked = cur === "1" || cur === "true"; c.disabled = disabled;
      c.setAttribute("role", "switch");
      var lb = el("label", "ctl-switch"), st = el("span", null, c.checked ? " on" : " off"); lb.appendChild(c); lb.appendChild(st);
      c.addEventListener("change", function () { st.textContent = c.checked ? " on" : " off"; set(c.checked ? "1" : "0"); });
      box.appendChild(lb); first = c;
    } else if (t === "auto_int") { // 4.13: automatic, or a number (the number box shows only for that choice)
      var an = LD.autoNumber(cur), as = el("select"), ai = text("numeric");
      as.id = id; as.disabled = disabled; ai.id = id + "-n"; ai.classList.add("ctl-q-num"); ai.value = an.n; ai.hidden = an.auto;
      ai.setAttribute("aria-label", (k.label || k.key) + ": the number, " + k.lo + " to " + k.hi);
      option(as, "auto", "Automatic"); option(as, "n", "A number"); as.value = an.auto ? "auto" : "n";
      as.addEventListener("change", function () {
        ai.hidden = as.value === "auto";
        if (!ai.hidden && !ai.value) ai.value = "2"; // the smallest number that still runs steps side by side
        set(ai.hidden ? "auto" : ai.value.trim());
      });
      box.appendChild(as); box.appendChild(ai); first = as;
    } else if (t === "enum" || t === "rung") {
      var s = el("select"); s.id = id; s.disabled = disabled;
      var opts = t === "enum" ? (k.choices || []) : ladder.slice();
      if (t === "rung" && k.empty_ok) option(s, "", "none");
      if (cur && opts.indexOf(cur) < 0) option(s, cur, cur + " (not in ladder)");
      opts.forEach(function (o) { option(s, o, t === "rung" ? rungText(o) : o); });
      s.value = cur;
      s.addEventListener("change", function () { set(s.value); });
      box.appendChild(s); first = s;
    } else if (t === "rungs") {
      var have = String(cur).split(/\s+/).filter(Boolean), fs = el("fieldset", "ctl-checks");
      fs.appendChild(el("legend", "sub muted", "none ticked = every rung allowed"));
      ladder.forEach(function (r, i) {
        var l = el("label", "ctl-check"), cb = el("input"); cb.type = "checkbox"; cb.value = r; cb.checked = have.indexOf(r) >= 0;
        cb.disabled = disabled; if (!i) { cb.id = id; first = cb; }
        cb.addEventListener("change", function () {
          set(Array.prototype.filter.call(fs.querySelectorAll("input"), function (x) { return x.checked; })
            .map(function (x) { return x.value; }).join(" "));
        });
        l.appendChild(cb); l.appendChild(el("span", null, " " + rungText(r))); fs.appendChild(l);
      });
      box.appendChild(fs);
    } else if (t === "duration") {
      var dv = splitDuration(cur), n = el("input"), u = el("select");
      n.type = "text"; n.id = id; n.size = 6; n.value = dv.n; n.disabled = disabled; n.setAttribute("inputmode", "numeric");
      u.disabled = disabled; u.setAttribute("aria-label", (k.label || k.key) + " unit");
      [["s", "seconds"], ["m", "minutes"], ["h", "hours"], ["d", "days"]].forEach(function (x) { option(u, x[0], x[1]); });
      u.value = dv.u;
      function dset() { var nv = n.value.trim(); set(nv === "" ? "" : nv + (u.value === "s" ? "" : u.value)); }
      n.addEventListener("input", dset); u.addEventListener("change", dset);
      box.appendChild(n); box.appendChild(u); first = n;
    } else if (t === "windows") {
      first = windowsEditor(box, id, cur, set, disabled);
    } else if (t === "tz") {
      var zones = tzList();
      if (zones.length) {
        var z = el("select"); z.id = id; z.disabled = disabled;
        option(z, "", "runner's local time");
        if (zones.indexOf("UTC") < 0) option(z, "UTC", "UTC");
        if (cur && cur !== "UTC" && zones.indexOf(cur) < 0) option(z, cur, cur);
        zones.forEach(function (x) { option(z, x, x); });
        z.value = cur;
        z.addEventListener("change", function () { set(z.value); });
        box.appendChild(z); first = z;
      } else { first = text(); first.placeholder = "e.g. Europe/Istanbul (empty = local)"; box.appendChild(first); }
    } else if ({ int: 1, ratio: 1, percent: 1, count: 1, money: 1 }[t]) {
      if (t === "money") box.appendChild(el("span", "muted", "$ "));
      first = text("decimal"); first.size = 10; box.appendChild(first);
      if (t === "percent") box.appendChild(el("span", "muted", " %"));
    } else { // names, ladder, ere and any type a later kit adds
      first = text(); first.className = "ctl-wide"; box.appendChild(first);
    }
    if (first) first.setAttribute("aria-describedby", id + "-msg");
    return box;
  }
  function windowsEditor(box, id, cur, set, disabled) {
    var rows = parseWindows(cur), list = el("div", "ctl-win"), raw = el("div", "sub muted ctl-raw"), first = null;
    function emit() { var s = windowsText(rows); raw.textContent = s ? "= " + s : "= always (no window)"; set(s); }
    function draw() {
      clear(list);
      rows.forEach(function (r, ri) {
        var row = el("div", "ctl-win-row");
        if (r.raw !== undefined) row.appendChild(el("span", "ctl-err", "unreadable entry kept as is: " + r.raw + " "));
        else {
          var all = DAYS.every(function (x) { return r.days[x]; });
          var dl = el("button", "chip small" + (all ? " on" : ""), "Daily"); dl.type = "button"; dl.disabled = disabled;
          dl.setAttribute("aria-pressed", all ? "true" : "false");
          dl.addEventListener("click", function () { DAYS.forEach(function (x) { r.days[x] = all ? 0 : 1; }); draw(); emit(); });
          row.appendChild(dl);
          DAYS.forEach(function (x) {
            var b = el("button", "chip small" + (r.days[x] ? " on" : ""), x.charAt(0).toUpperCase() + x.slice(1)); b.type = "button";
            b.disabled = disabled; b.setAttribute("aria-pressed", r.days[x] ? "true" : "false");
            b.addEventListener("click", function () { r.days[x] = r.days[x] ? 0 : 1; draw(); emit(); });
            row.appendChild(b);
          });
          ["from", "to"].forEach(function (w) {
            var lb = el("label", "ctl-time", w + " "), i = el("input"); i.type = "text"; i.size = 5; i.placeholder = "HH:MM";
            i.value = r[w]; i.disabled = disabled; i.setAttribute("inputmode", "numeric");
            if (ri === 0 && w === "from") { i.id = id; first = i; }
            i.addEventListener("input", function () { r[w] = i.value.trim(); emit(); });
            lb.appendChild(i); row.appendChild(lb);
          });
        }
        var rm = el("button", "chip small", "Remove"); rm.type = "button"; rm.disabled = disabled;
        rm.setAttribute("aria-label", "Remove window " + (ri + 1));
        rm.addEventListener("click", function () { rows.splice(ri, 1); draw(); emit(); });
        row.appendChild(rm); list.appendChild(row);
      });
    }
    draw();
    var add = el("button", "chip small", "Add window"); add.type = "button"; add.disabled = disabled || rows.length >= 14;
    add.addEventListener("click", function () { rows.push({ days: parseDays("mon-fri"), from: "09:00", to: "17:00" }); draw(); emit(); });
    if (!first) { first = add; add.id = id; }
    box.appendChild(list); box.appendChild(add);
    raw.textContent = cur ? "= " + cur : "= always (no window)"; box.appendChild(raw);
    return first;
  }
  // where = "drawer" | a Settings tab (LoopDrawer.layout(where).forms: the groups it shows, 4.5 S009w). Every
  // place with a form gets its own bar; each bar applies every edit (F.edits is one set for the project).
  function renderForms(root, d, where) {
    var cat = Array.isArray(d.catalogue) ? d.catalogue : [];
    if (!cat.length || readOnly()) return; // read-only: the values are in "All settings" (DRAWER § 2.8)
    var f = formState(), vals = d.values || {}, ladder = ladderOf(d), why = ctlReason(), off = !!why || f.busy;
    var lay = LD.layout ? LD.layout(where) : null, groups = lay ? lay.forms : FORM_GROUPS, tab = setTab(root), drawn = 0;
    groups.forEach(function (g) {
      var keys = LD.formKeys ? LD.formKeys(cat, g)
        : cat.filter(function (k) { return k && k.key && k.group === g && k.key !== "MAX_ITERATIONS"; });
      if (!keys.length) return;
      var gwhy = (why && why !== "needs permission settings.…" ? why : null) || permWhy({ group: g === "Vendors" || g === "Parallel" ? "Throughput" : g }) || null, off = !!gwhy || f.busy;
      var p = ctlPanel(root, "form-" + g, g === "Parallel" ? "Steps at once" : g + " settings", g === "Parallel"), adv = null;
      if (gwhy) line(p, "card-sub ctl-why-off", "Disabled: " + gwhy);
      keys.forEach(function (k) {
        var v = vals[k.key] || {}, has = Object.prototype.hasOwnProperty.call(f.edits, k.key);
        var cur = has ? f.edits[k.key] : (v.value === null || v.value === undefined ? "" : String(v.value));
        var host = p;
        if (ADVANCED_TYPES[k.type]) {
          if (!adv) { adv = el("details", "ctl-adv"); adv.appendChild(el("summary", null, "Advanced")); p.appendChild(adv); }
          host = adv;
          if (has) adv.open = true;
        }
        var row = el("div", "ctl-field" + (has ? " edited" : ""));
        var head = el("div", "ctl-fhead"), lb = el("label", "lbl", k.label || k.key);
        lb.htmlFor = "ctl-f-" + k.key; head.appendChild(lb);
        if (k.label && k.label !== k.key) head.appendChild(el("span", "sub muted", " " + k.key));
        var src = v.source || "default";
        head.appendChild(el("span", "badge src-" + src.replace(/[^a-z.-]/g, ""), src));
        if (has) head.appendChild(el("span", "badge ctl-edited", "edited"));
        if (src === "overlay" && !has) {
          var ub = el("button", "chip small", "↺"); ub.type = "button"; ub.disabled = off;
          var below = v.below ? valueText(v.below.value) + " (" + (v.below.source || "default") + ")" : "the value below";
          ub.title = "Remove the overlay value: back to " + below; ub.setAttribute("aria-label", "Unset " + k.key + ", back to " + below);
          ub.addEventListener("click", function () {
            whatifDialog("Unset " + k.key, "Back to " + below + ".", { unset: [k.key] }, function () { unsetKey(k.key); });
          });
          head.appendChild(ub);
        }
        row.appendChild(head);
        row.appendChild(fieldWidget(k, cur, ladder, function (nv) {
          var base = v.value === null || v.value === undefined ? "" : String(v.value);
          if (nv === base) delete f.edits[k.key]; else f.edits[k.key] = nv;
          delete f.errs[k.key];
          row.classList.toggle("edited", Object.prototype.hasOwnProperty.call(f.edits, k.key));
          updateFormBar();
        }, off));
        var meta = [rangeHint(k), k.since ? "since " + k.since : "", "applies: " + appliesText(k.applies)].filter(Boolean).join(" · ");
        row.appendChild(el("div", "sub muted", meta));
        // OWNER-UX § 6n (4.7 S008): fast or off tests show an amber note under both tests keys
        var tred = (k.key === "LOOPSTER_TESTS" || k.key === "LOOPSTER_TESTS_AT_REVIEW") && LD.testsReduced ? LD.testsReduced(vals) : null;
        if (tred) row.appendChild(el("div", "ctl-fmsg ctl-amber", "⚠ " + tred));
        tipAdd(null, k.label || k.key, k.help || tipId(k.key), { into: head, why: gwhy, id: k.key, key: k.key });
        var msg = el("div", "ctl-fmsg ctl-err", f.errs[k.key] ? "✗ " + f.errs[k.key] : ""); msg.id = "ctl-f-" + k.key + "-msg";
        if (f.errs[k.key]) msg.setAttribute("role", "alert");
        row.appendChild(msg);
        if (tab) markSetting(row, tab, k.label || k.key, k.key, helpLine(k.help || (LTP && LTP.lookup(k.key))), "project", k.applies);
        host.appendChild(row); drawn++;
      });
    });
    if (!drawn) return;
    var bar = el("div", "ctl-btns ctl-formbar"); bar.id = where === "drawer" ? "ctl-formbar" : "ctl-formbar-" + where;
    root.appendChild(bar);
    updateFormBar();
  }
  function updateFormBar() {
    Array.prototype.forEach.call(document.querySelectorAll(".ctl-formbar"), formBar);
  }
  function formBar(bar) {
    clear(bar);
    var f = formState(), n = Object.keys(f.edits).length, why = ctlReason();
    var ap = el("button", "chip on", "Preview and apply (" + n + " change" + (n === 1 ? "" : "s") + ")"); ap.type = "button";
    ap.disabled = !n || !!why || f.busy; if (why) ap.title = why;
    ap.addEventListener("click", previewEdits);
    var dc = el("button", "chip", "Discard"); dc.type = "button"; dc.disabled = !n || f.busy;
    dc.addEventListener("click", function () { f.edits = {}; f.errs = {}; f.msg = null; renderControls(); });
    bar.appendChild(ap); bar.appendChild(dc);
    if (f.msg) { var m = el("span", "ctl-res " + (f.msg.ok ? "st-ok" : "st-bad"), f.msg.text); m.setAttribute("role", "status"); bar.appendChild(m); }
  }
  // Sends one `set` per edited key, in catalogue order (floor before ceiling and so on); a refused key keeps
  // its edit and shows the server's message under its field.
  function editKeys() {
    var f = formState(), cat = (C.data && C.data.catalogue) || [];
    return cat.map(function (k) { return k.key; }).filter(function (k) { return Object.prototype.hasOwnProperty.call(f.edits, k); });
  }
  // Preview first (CONTROLS § 10.5): what-if field errors go under the fields and keep Apply disabled.
  function previewEdits() {
    var f = formState(), keys = editKeys(), vals = {};
    if (!keys.length || f.busy) return;
    keys.forEach(function (k) { vals[k] = f.edits[k]; });
    whatifDialog("Preview " + keys.length + " change" + (keys.length === 1 ? "" : "s"),
      keys.map(function (k) { return k + " = " + valueText(vals[k]); }), { values: vals }, applyEdits, function (errs) {
        Object.keys(errs).forEach(function (k) { if (keys.indexOf(k) >= 0) f.errs[k] = String(errs[k]); });
        f.msg = errs.rules ? { text: "✗ " + String(errs.rules), ok: false } : f.msg;
        renderControls();
      });
  }
  function applyEdits() {
    var f = formState(), pid = S.pid, keys = editKeys();
    if (!keys.length || f.busy) return;
    f.busy = true; f.msg = { text: "Applying " + keys.length + "…", ok: true }; renderControls();
    var ok = 0, bad = 0;
    keys.reduce(function (p, key) {
      return p.then(function () {
        if (pid !== S.pid) return;
        return post("/api/control", { p: pid, op: "set", key: key, value: f.edits[key] }).then(function (r) {
          if (r.ok) { ok++; delete f.edits[key]; delete f.errs[key]; }
          else { bad++; f.errs[key] = String((r.data && (r.data.error || r.data.reason)) || errText(r)); }
        });
      });
    }, Promise.resolve()).then(function () {
      f.busy = false;
      if (pid !== S.pid) return;
      f.msg = { text: (bad ? "✗ " : "✓ ") + ok + " applied" + (bad ? ", " + bad + " refused (see the fields)" : ""), ok: !bad };
      renderControls(); fetchControls();
    });
  }
  function unsetKey(key) {
    var f = formState(), pid = S.pid;
    if (f.busy) return;
    f.busy = true; f.msg = { text: "Unset " + key + "…", ok: true }; renderControls();
    post("/api/control", { p: pid, op: "unset", key: key }).then(function (r) {
      f.busy = false;
      if (pid !== S.pid) return;
      if (r.ok) { delete f.errs[key]; f.msg = { text: "✓ " + key + " unset", ok: true }; }
      else { f.errs[key] = errText(r); f.msg = { text: "✗ unset " + key + " refused", ok: false }; }
      renderControls(); fetchControls();
    });
  }

  // ---------- Tests level per step (OWNER-UX § 6n.1, 4.7 S008c) ----------
  // The server resolves each step's level (tests, tests_from, tests_default); the page shows it and writes overrides.
  function testsAmber(level) { var U = window.LoopDrawer; return !!(U && U.testsAmber && U.testsAmber(level)); }
  function testsText(row) {
    var U = window.LoopDrawer, src = U && U.testsSource ? U.testsSource(row.tests_from) : String(row.tests_from || "");
    return row.tests + " (set by " + src + ")" + (row.state === "done" ? "" : row.tests_default && row.tests_default !== row.tests
      ? "; project default " + row.tests_default : "");
  }
  function testsBadgeEl(td, o) { // a small badge on a step whose level differs from the platform default
    var U = window.LoopDrawer, b = U && U.testsBadge ? U.testsBadge(o.tests, o.tests_from, o.tests_default) : null;
    if (!b) return;
    var s = el("span", "badge tests-badge" + (b.amber ? " tests-amber" : ""), b.text); s.title = b.title;
    var lbl = td.querySelector(".lbl"); td.insertBefore(s, lbl ? lbl.nextSibling : null);
  }
  function testsWritable() { return !!(C.data && (C.data.capabilities || {}).full) && !readOnly() && "tests_overrides" in (C.data || {}); }
  // Step details: a level picker for a step not yet finished (it writes the step's own override; a running step
  // changes from its next attempt). A locked or read-only page shows the level only.
  function stepTestsPicker(root, row, pk) {
    var U = window.LoopDrawer, act = S.snap && (!S.snap.program || S.snap.program === pk.program);
    if (row.state === "done" || !act || !U || !U.testsRequest || !testsWritable()) return;
    var cur = (((C.data.tests_overrides || {})[pk.program]) || {})[pk.step] || "", why = ctlReason();
    var box = el("div", "ctl-inline st-tests-pick"), lb = el("label", null, "Tests for " + pk.step + " "), sel = el("select");
    sel.id = "st-tests-sel"; lb.htmlFor = sel.id;
    option(sel, "", cur ? "clear the step's override" : "(no override for this step)");
    U.TESTS_LEVELS.forEach(function (v) { option(sel, v, v); });
    sel.value = cur;
    lb.appendChild(sel); box.appendChild(lb);
    var b = el("button", "chip small", "Set"); b.type = "button"; b.id = "st-tests-set";
    b.setAttribute("aria-label", "Set the tests level of " + pk.step);
    if (why || R.busy) { b.disabled = true; sel.disabled = true; b.title = why || "busy"; }
    else b.addEventListener("click", function () {
      var v = sel.value;
      if (v === cur) return;
      STEP.msg = { step: pk.step, text: "Tests for " + pk.step + "…", ok: true }; renderStep();
      post("/api/control", Object.assign({ p: S.pid }, U.testsRequest(pk.program, pk.step, v))).then(function (r) {
        STEP.msg = { step: pk.step, ok: r.ok, text: r.ok ? "✓ Tests for " + pk.step + (v ? " set to " + v : ": override cleared") +
          (row.state === "running" ? "; it counts from the next attempt" : "") : "✗ Tests for " + pk.step + " refused: " + errText(r) };
        renderStep(); fetchControls();
      });
    });
    box.appendChild(b);
    root.appendChild(box);
    if (why) root.appendChild(el("p", "card-sub ctl-why-off", "Disabled: " + why));
  }
  // The Tests part of the Overrides panel: every tests override with Clear, and a field to set one.
  var TOV = { target: "", level: "changed" };
  function renderTestsOverrides(p, d) {
    var U = window.LoopDrawer;
    if (!U || !U.testsOverrideRows || !("tests_overrides" in d)) return;
    var rows = U.testsOverrideRows(d.tests_overrides), why = ctlReason(), slug = S.snap && S.snap.program;
    p.appendChild(el("h4", "ctl-sub", "Tests level (" + rows.length + ")"));
    if (!rows.length) line(p, "muted", "None: every step runs the level its tag or the project's settings give it.");
    rows.forEach(function (r) {
      var row = el("div", "ctl-inline tests-ovr-row");
      row.appendChild(el("span", "lbl", r[1] === r[0] ? "whole phase" : r[1]));
      row.appendChild(el("span", "muted", r[0]));
      row.appendChild(el("span", testsAmber(r[2]) ? "ctl-amber" : null, "→ tests " + r[2]));
      var c = el("button", "chip small", "Clear"); c.type = "button"; c.setAttribute("aria-label", "Clear tests override " + r[1]);
      if (why || R.busy) { c.disabled = true; c.title = why || "busy"; }
      else c.addEventListener("click", function () {
        runAct("Clear tests override " + r[1], "/api/control", U.testsRequest(r[0], r[1], ""), renderTree);
      });
      if (!readOnly()) row.appendChild(c);
      p.appendChild(row);
    });
    if (readOnly() || !slug) return;
    var f = el("div", "ctl-inline tests-ovr-form");
    var tl = el("label", null, "Step, topic or phase "), ti = el("input"); ti.type = "text"; ti.id = "tests-ovr-target";
    ti.placeholder = "S012, T3 or " + slug; ti.value = TOV.target; ti.maxLength = 64; tl.htmlFor = ti.id;
    ti.addEventListener("input", function () { TOV.target = ti.value; });
    tl.appendChild(ti); f.appendChild(tl);
    var ll = el("label", null, " Tests "), ls = el("select"); ls.id = "tests-ovr-level"; ll.htmlFor = ls.id;
    U.TESTS_LEVELS.forEach(function (v) { option(ls, v, v); });
    ls.value = TOV.level; ls.addEventListener("change", function () { TOV.level = ls.value; });
    ll.appendChild(ls); f.appendChild(ll);
    var b = el("button", "chip small", "Set"); b.type = "button"; b.id = "tests-ovr-set";
    if (why || R.busy) { b.disabled = true; b.title = why || "busy"; }
    else b.addEventListener("click", function () {
      var t = String(TOV.target || "").trim();
      if (!U.testsTargetOk(t, slug)) { R.msg = { text: "✗ Tests: give a pending step id (S012), a topic id (T3) or " + slug, ok: false }; renderControls(); return; }
      runAct("Tests for " + t + " = " + TOV.level, "/api/control", U.testsRequest(slug, t, TOV.level), function () { TOV.target = ""; renderTree(); });
    });
    f.appendChild(b); p.appendChild(f);
    line(p, "card-sub muted", "First match wins: step > topic > phase > the step's tag > the settings. A change counts from the step's next attempt.");
  }

  // ---------- Rung overrides from the tree (CONTROLS § 7.3, § 10.2 item 3, § 10.3) ----------
  function phaseId(ph) { var m = /^(T\d{1,3}[a-z]?)\b/.exec(String(ph && ph.name || "")); return m ? m[1] : null; }
  function overrideOf(slug, target) {
    var o = C.data && C.data.overrides && C.data.overrides[slug];
    return o && typeof o === "object" && o[target] ? String(o[target]) : null;
  }
  // A small "rung…" button (and the current override) in a pending step or phase row of the active program.
  function rungButton(tr, slug, target, label) {
    if (!C.data || !(C.data.capabilities || {}).full || readOnly()) return;
    var td = tr.firstChild, cur = overrideOf(slug, target), why = ctlReason();
    if (cur) td.appendChild(el("span", "badge src-overlay ctl-ovr", "override: " + rungText(cur)));
    var b = el("button", "linkish small ctl-rung", "rung…"); b.type = "button";
    b.setAttribute("aria-label", "Rung override for " + label);
    if (why) { b.disabled = true; b.title = why; }
    else b.addEventListener("click", function (ev) { ev.stopPropagation(); overrideDialog(slug, target, label); });
    td.appendChild(b);
  }
  function overrideDialog(slug, target, label) {
    var ladder = ladderOf(C.data), cur = overrideOf(slug, target), sel;
    dialog("Rung for " + label, function (b) {
      b.appendChild(el("p", "muted", "Phase " + slug + ". The override applies from the next attempt; allowed rungs, floor and ceiling still map it."));
      var lb = el("label", null, "Model · effort "); sel = el("select"); sel.id = "ctl-ovr-sel"; lb.htmlFor = sel.id;
      ladder.forEach(function (r) { option(sel, r, rungText(r)); });
      if (cur) option(sel, "", "clear override (back to the tag)");
      sel.value = cur || C.data.values && C.data.values.LOOPSTER_DEFAULT_RUNG && C.data.values.LOOPSTER_DEFAULT_RUNG.value || ladder[0] || "";
      lb.appendChild(sel); b.appendChild(lb);
      if (cur) b.appendChild(el("p", "sub muted", "Current override: " + rungText(cur)));
    }, "Preview…", function () {
      var r = sel.value, ov = {}; ov[target] = r || null;
      whatifDialog((r ? "Override " + target + " = " + rungText(r) : "Clear override " + target), "Phase " + slug + ".", { overrides: ov }, function () {
        if (!r) runAct("Clear override " + target, "/api/control", { op: "override", verb: "clear", program: slug, target: target }, renderTree);
        else runAct("Override " + target + " = " + r, "/api/control", { op: "override", verb: "set", program: slug, target: target, rung: r }, renderTree);
      });
      return false; // the shared dialog now holds the preview: keep it open
    });
  }
  // Overrides panel: the active program's overrides with Clear.
  function renderOverrides(root, d) {
    if (!(d.capabilities || {}).full) return;
    var ov = d.overrides || {}, rows = [];
    Object.keys(ov).forEach(function (slug) {
      Object.keys(ov[slug] || {}).forEach(function (t) { rows.push([slug, t, String(ov[slug][t])]); });
    });
    var tn = (window.LoopDrawer && window.LoopDrawer.testsOverrideRows ? window.LoopDrawer.testsOverrideRows(d.tests_overrides) : []).length;
    var p = ctlPanel(root, "overrides", "Overrides (" + (rows.length + tn) + ")", false), why = ctlReason();
    p.appendChild(el("h4", "ctl-sub", "Rung (" + rows.length + ")"));
    if (!rows.length) line(p, "muted", "None. Use “rung…” on a pending step or topic row in the tree.");
    rows.forEach(function (r) {
      var row = el("div", "ctl-inline");
      row.appendChild(el("span", "lbl", r[1]));
      row.appendChild(el("span", "muted", r[0]));
      row.appendChild(el("span", null, "→ " + rungText(r[2])));
      var c = el("button", "chip small", "Clear"); c.type = "button"; c.setAttribute("aria-label", "Clear override " + r[1]);
      if (why || R.busy) { c.disabled = true; c.title = why || "busy"; }
      else c.addEventListener("click", function () {
        var ov = {}; ov[r[1]] = null;
        whatifDialog("Clear override " + r[1], "Phase " + r[0] + ": back to the tag's rung.", { overrides: ov }, function () {
          runAct("Clear override " + r[1], "/api/control", { op: "override", verb: "clear", program: r[0], target: r[1] }, renderTree);
        });
      });
      if (!readOnly()) row.appendChild(c);
      p.appendChild(row);
    });
    renderTestsOverrides(p, d); // OWNER-UX § 6n.1 (4.7 S008c)
    if (why) line(p, "card-sub ctl-why-off", "Disabled: " + why);
  }

  // ---------- Tasks, queue and requests (CONTROLS § 10.2 items 4–5, § 10.4, S026) ----------
  // Q.v: form values kept across SSE re-renders; Q.msg[sink]: {text, ok, full} the last result per panel.
  var Q = { v: { ctx: "", text: "", rung: "", est: "", tok: "", verify: "", slug: "", steps: "" }, msg: {}, busy: false };
  function qAct(sink, label, action, args, confirm, after) {
    if (Q.busy) return;
    Q.busy = true; Q.msg[sink] = { text: label + "…", ok: true }; renderControls();
    post("/api/action", { p: S.pid, action: action, args: args || {}, confirm: confirm === undefined ? null : confirm }).then(function (r) {
      Q.busy = false;
      var d = r.data || {}, full = r.ok ? String(d.commit || d.output || "") : String(d.error || "");
      Q.msg[sink] = r.ok ? { text: "✓ " + label + ": " + resultText(d), ok: true, full: full }
        : { text: "✗ " + label + " refused: " + errText(r), ok: false, full: full };
      if (r.ok && after) after();
      renderControls(); fetchControls();
    });
  }
  function qMsg(parent, sink, withFull) {
    var m = Q.msg[sink]; if (!m) return;
    var p = line(parent, "ctl-res " + (m.ok ? "st-ok" : "st-bad"), m.text); p.setAttribute("role", "status");
    if (withFull && m.full && m.full.indexOf("\n") >= 0) parent.appendChild(el("pre", "ctl-out", m.full.slice(0, 4096)));
  }
  function qBtn(parent, label, action, onClick, aria) {
    var why = ctlReason(action), b = el("button", "chip small", label); b.type = "button";
    if (readOnly()) return b; // read-only server: no button (DRAWER § 2.8)
    if (aria) b.setAttribute("aria-label", aria);
    if (why || Q.busy) { b.disabled = true; b.title = why || "busy"; } else b.addEventListener("click", onClick);
    parent.appendChild(b);
    tipAdd(b, aria || label, tipId(action), { why: why || null, docId: action });
    return b;
  }
  function qInput(parent, key, label, cls, area) {
    var lb = el("label", "ctl-q-lbl", label + " "), inp = el(area ? "textarea" : "input", cls || null);
    if (!area) inp.type = "text";
    inp.id = "ctl-q-" + key; lb.htmlFor = inp.id; inp.value = Q.v[key] || "";
    inp.addEventListener("input", function () { Q.v[key] = inp.value; if (key !== "ctx" && key !== "slug" && key !== "steps") updatePreview(); });
    lb.appendChild(inp); parent.appendChild(lb); return inp;
  }
  function entrySlug(e) { return String(e).replace(/\.md$/, "").replace(/^[0-9]+-/, ""); }
  // Note / Defer on pending step rows and Un-defer on deferred rows of the active program's tree.
  function taskButtons(tr, slug, o) {
    if (!C.data || !(C.data.capabilities || {}).full || readOnly()) return;
    var td = tr.firstChild;
    function mk(label, action, aria, fn) {
      var b = el("button", "linkish small ctl-rung", label); b.type = "button"; b.setAttribute("aria-label", aria);
      var why = ctlReason(action);
      if (why) { b.disabled = true; b.title = why; }
      else b.addEventListener("click", function (ev) { ev.stopPropagation(); fn(); });
      td.appendChild(b);
    }
    if (o.state === "pending") {
      mk("note…", "note", "Add an owner note under " + o.id, function () { noteDialog(o.id); });
      mk("defer…", "defer", "Defer " + o.id, function () { deferDialog(o.id); });
    } else if (o.state === "deferred") {
      mk("un-defer", "undefer", "Un-defer " + o.id, function () { qAct("tasks", "Un-defer " + o.id, "undefer", { step: o.id }); });
    }
  }
  // "Undo step…" (FEATURES § 4.5, S034): the dry run from GET /api/undo-plan, a reason, --force when the
  // plan warns, the step id typed to confirm; POST /api/action undo-step (token + Origin like every write).
  function undoDialog(step) {
    var body, okB, reason, conf, force, view = null;
    var U = window.LoopDrawer || null;
    function sync() { okB.disabled = !(U && view && U.undoCanSubmit(view, !!(force && force.checked), conf ? conf.value : "")); }
    function list(title, items, cls) {
      if (!items.length) return;
      body.appendChild(el("h4", "det-sub", title));
      var ul = el("ul", "queue-lines" + (cls ? " " + cls : ""));
      items.forEach(function (t) { ul.appendChild(el("li", null, t)); }); body.appendChild(ul);
    }
    function fill(plan, err) {
      clear(body);
      if (err || !U) { body.appendChild(el("p", "st-bad", err || "drawer.js missing")); sync(); return; }
      view = U.undoView(plan);
      body.appendChild(el("p", "muted", view.summary + ". Program " + view.program + ". The runner applies it between steps (at once when no runner is active), as one commit."));
      body.appendChild(el("h4", "det-sub", "Commits"));
      var ul = el("ul", "queue-lines");
      view.commits.forEach(function (c) {
        var li = el("li"); li.appendChild(el("code", null, c.sha)); li.appendChild(el("span", null, " " + c.subject));
        if (c.files.length) li.appendChild(el("span", "muted", " — " + c.files.join(", ")));
        ul.appendChild(li);
      });
      if (!view.commits.length) ul.appendChild(el("li", "muted", "none"));
      body.appendChild(ul);
      list("Files restored to their state before " + step, view.files);
      list("Inserted steps (they stay)", view.inserted);
      list("Later steps on the same files", view.later);
      list("Refused", view.refusals, "st-bad");
      list("Needs --force", view.warnings, "st-warn");
      if (view.blocked) { sync(); return; }
      var lb = el("label", null, "Reason (optional) "); reason = el("input"); reason.type = "text"; reason.id = "ctl-undo-reason"; reason.maxLength = 200; lb.htmlFor = reason.id;
      lb.appendChild(reason); body.appendChild(lb);
      if (view.needsForce) {
        var lf = el("label", "ctl-radio"); force = el("input"); force.type = "checkbox"; force.id = "ctl-undo-force";
        lf.appendChild(force); lf.appendChild(el("span", "lbl", " Force (override the warnings above)")); body.appendChild(lf);
        force.addEventListener("change", sync);
      }
      var lc = el("label", null, "Type " + step + " to confirm "); conf = el("input"); conf.type = "text"; conf.id = "ctl-undo-confirm"; lc.htmlFor = conf.id;
      conf.autocomplete = "off"; lc.appendChild(conf); body.appendChild(lc);
      conf.addEventListener("input", sync); sync(); conf.focus();
    }
    dialog("Undo " + step, function (b, ok) { body = b; okB = ok; okB.disabled = true; b.appendChild(el("p", "muted", "Loading the dry run…")); }, "Undo step", function () {
      if (!U || !view || !U.undoCanSubmit(view, !!(force && force.checked), conf ? conf.value : "")) return false;
      var a = { step: step }, r = reason ? reason.value.replace(/\s+/g, " ").trim() : ""; if (r) a.reason = r;
      if (force && force.checked) a.force = true;
      STEP.msg = { step: step, ok: true, text: "Undo " + step + "…" }; renderStep();
      post("/api/action", { p: S.pid, action: "undo-step", args: a, confirm: step }).then(function (res) {
        var dd = res.data || {};
        STEP.msg = { step: step, ok: res.ok, text: res.ok ? "✓ Undo " + step + ": " + resultText(dd) : "✗ Undo " + step + " refused: " + errText(res) };
        renderStep(); fetchControls();
      });
    });
    fetch(remoteUrl("/api/undo-plan?p=" + encodeURIComponent(S.pid) + "&step=" + encodeURIComponent(step)), { headers: remoteHeaders({ "Accept": "application/json" }) }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (r.ok) fill(d, null); else fill(null, "Dry run failed: " + ((d && d.error) || "HTTP " + r.status));
      });
    }, function (e) { fill(null, "Dry run failed: " + (e.message || "network error")); });
  }
  function noteDialog(step, send) { // send(text): the Problems panel's sender; default the Tasks panel's
    var inp;
    dialog("Note under " + step, function (b) {
      b.appendChild(el("p", "muted", "Written as “  - Note from owner (date): …” below the step's existing notes. One line, at most 1000 characters; it cannot start with “- [” or “#”."));
      var lb = el("label", null, "Note "); inp = el("input"); inp.type = "text"; inp.id = "ctl-note-text"; inp.maxLength = 1000; lb.htmlFor = inp.id;
      lb.appendChild(inp); b.appendChild(lb);
    }, "Add note", function () {
      var t = inp.value.replace(/\s+/g, " ").trim();
      if (!t) { inp.focus(); return false; }
      if (send) send(t); else qAct("tasks", "Note under " + step, "note", { step: step, text: t });
    });
  }
  function deferDialog(step, send, dependents) { // dependents: the steps deferred with it (FEATURES § 14.8)
    var reason, conf;
    dialog("Defer " + step, function (b, okB) {
      b.appendChild(el("p", "muted", "The step is marked “- [~]” and skipped; an owner-queue line records it. Un-defer brings it back. The running step cannot be deferred here (use Kill now with mode defer)."));
      if (Array.isArray(dependents) && dependents.length) b.appendChild(el("p", null, "Also deferred (they depend on it): " + dependents.join(", ")));
      var lb = el("label", null, "Reason (optional) "); reason = el("input"); reason.type = "text"; reason.id = "ctl-defer-reason"; reason.maxLength = 200; lb.htmlFor = reason.id;
      lb.appendChild(reason); b.appendChild(lb);
      var lc = el("label", null, "Type " + step + " to confirm "); conf = el("input"); conf.type = "text"; conf.id = "ctl-defer-confirm"; lc.htmlFor = conf.id;
      conf.autocomplete = "off"; lc.appendChild(conf); b.appendChild(lc);
      okB.disabled = true;
      conf.addEventListener("input", function () { okB.disabled = conf.value.trim() !== step; });
    }, "Defer", function () {
      if (conf.value.trim() !== step) return false;
      var a = { step: step }, r = reason.value.replace(/\s+/g, " ").trim(); if (r) a.reason = r;
      if (send) send(a); else qAct("tasks", "Defer " + step, "defer", a, step);
    });
  }
  function nextStepId() { // display only: the server assigns the next free id at apply
    var prog = runningProgram(), top = null, width = 3;
    if (!prog) return null;
    (prog.phases || []).forEach(function (ph) {
      (ph.steps || []).forEach(function (r) {
        var m = /^S([0-9]+)$/.exec(String(rowObj(r).id || ""));
        if (m && (top === null || +m[1] > top)) { top = +m[1]; width = Math.max(3, m[1].length); }
      });
    });
    var n = String(top === null ? 1 : top + 1); while (n.length < width) n = "0" + n;
    return "S" + n;
  }
  function stepLine() { // the line append-step sends (without id; the server adds the next free one)
    var v = Q.v, est = String(v.est).trim(), tk = String(v.tok).trim();
    if (est && /^[0-9]+$/.test(est)) est += "m";
    var tag = "{rung:" + (v.rung || "?") + " est:" + (est || "?") + " tok:" + (tk || "?") + "}";
    var body = String(v.text).replace(/\s+/g, " ").trim(), ver = String(v.verify).replace(/\s+/g, " ").trim();
    return tag + " " + body + (ver ? (/[.!?]$/.test(body) || !body ? " " : ". ") + "Verify: " + ver : "");
  }
  function updatePreview() {
    var n = $("ctl-q-preview"); if (!n) return;
    var id = nextStepId();
    n.textContent = "- [ ] **" + (id || "S…") + "** " + stepLine();
  }
  function renderTasks(root, d) {
    if (!(d.capabilities || {}).full) return;
    var q = d.queue || {}, queued = q.queued || [], held = q.held || [], removed = q.removed || [];
    var p = ctlPanel(root, "tasks", "Tasks and queue (" + queued.length + " queued" + (held.length ? ", " + held.length + " held" : "") + ")", false);
    line(p, "muted small", "Notes, deferrals and new steps are committed by the runner between steps (at once when no runner is active). Existing steps are never reworded, ticked or deleted here. Note / defer… / un-defer buttons sit on the step rows of the tree.");
    qMsg(p, "tasks", true);
    // context-loading note
    p.appendChild(el("h4", "det-sub", "Note for every remaining step"));
    var cf = el("div", "ctl-inline");
    var ci = qInput(cf, "ctx", "Context-loading note", "ctl-q-wide"); ci.maxLength = 1000;
    qBtn(cf, "Add note", "note", function () {
      var t = Q.v.ctx.replace(/\s+/g, " ").trim(); if (!t) { $("ctl-q-ctx").focus(); return; }
      qAct("tasks", "Context-loading note", "note", { context: true, text: t }, null, function () { Q.v.ctx = ""; });
    });
    p.appendChild(cf);
    // append step
    p.appendChild(el("h4", "det-sub", "Append step"));
    var af = el("div", "ctl-q-form");
    qInput(af, "text", "What to do", "ctl-q-wide");
    var row = el("div", "ctl-inline");
    var lb = el("label", "ctl-q-lbl", "Rung "), sel = el("select"); sel.id = "ctl-q-rung"; lb.htmlFor = sel.id;
    var ladder = ladderOf(d);
    ladder.forEach(function (r) { option(sel, r, rungText(r)); });
    if (!Q.v.rung || ladder.indexOf(Q.v.rung) < 0) {
      var dr = d.values && d.values.LOOPSTER_DEFAULT_RUNG && d.values.LOOPSTER_DEFAULT_RUNG.value;
      Q.v.rung = ladder.indexOf(dr) >= 0 ? dr : ladder[0] || "";
    }
    sel.value = Q.v.rung;
    sel.addEventListener("change", function () { Q.v.rung = sel.value; updatePreview(); });
    lb.appendChild(sel); row.appendChild(lb);
    var e1 = qInput(row, "est", "Est (minutes)", "ctl-q-num"); e1.setAttribute("inputmode", "numeric");
    qInput(row, "tok", "Tokens (e.g. 1.5M)", "ctl-q-num");
    af.appendChild(row);
    qInput(af, "verify", "Verify", "ctl-q-wide");
    var pv = el("p", "ctl-q-preview"); pv.appendChild(el("span", "muted small", "Line to append: "));
    var code = el("code"); code.id = "ctl-q-preview"; pv.appendChild(code); af.appendChild(pv);
    var ab = el("div", "ctl-btns");
    qBtn(ab, "Append step", "append-step", function () {
      if (!Q.v.text.trim() || !String(Q.v.est).trim() || !String(Q.v.tok).trim() || !Q.v.verify.trim()) {
        Q.msg.tasks = { text: "✗ Append step: fill in text, est, tok and Verify", ok: false }; renderControls(); return;
      }
      if (!/^[0-9]+m?$/.test(String(Q.v.est).trim())) {
        Q.msg.tasks = { text: "✗ Append step: est is whole minutes, e.g. 12", ok: false }; renderControls(); return;
      }
      qAct("tasks", "Append step", "append-step", { text: stepLine() }, null, function () { Q.v.text = ""; Q.v.verify = ""; Q.v.est = ""; Q.v.tok = ""; });
    });
    af.appendChild(ab); p.appendChild(af);
    // queued programs
    p.appendChild(el("h4", "det-sub", "Queued phases"));
    qMsg(p, "queue", false);
    if (!queued.length && !held.length && !removed.length) line(p, "muted", "No queued phase.");
    queued.forEach(function (e, i) {
      var r = el("div", "ctl-inline ctl-q-row");
      r.appendChild(el("span", "lbl", "#" + (i + 1) + " " + entrySlug(e)));
      r.appendChild(el("span", "muted small", e));
      function move(dir) {
        var o = queued.slice(), j = i + dir, t = o[i]; o[i] = o[j]; o[j] = t;
        qAct("queue", "Move " + entrySlug(e) + (dir < 0 ? " up" : " down"), "queue-reorder", { order: o });
      }
      var up = qBtn(r, "↑ Up", "queue-reorder", function () { move(-1); }, "Move " + entrySlug(e) + " up");
      if (i === 0) { up.disabled = true; up.title = "already first"; }
      var dn = qBtn(r, "↓ Down", "queue-reorder", function () { move(1); }, "Move " + entrySlug(e) + " down");
      if (i === queued.length - 1) { dn.disabled = true; dn.title = "already last"; }
      qBtn(r, "Hold", "queue-hold", function () { qAct("queue", "Hold " + entrySlug(e), "queue-hold", { entry: e }); }, "Hold " + entrySlug(e));
      edBtn(r, "Edit…", "queued:" + e, "Edit queued phase " + entrySlug(e) + " in the program editor");
      qBtn(r, "Remove…", "queue-remove", function () { removeDialog(e); }, "Remove " + entrySlug(e));
      p.appendChild(r);
    });
    held.forEach(function (e) {
      var r = el("div", "ctl-inline ctl-q-row");
      r.appendChild(el("span", "lbl", entrySlug(e))); r.appendChild(el("span", "badge", "held"));
      edBtn(r, "Edit…", "queued:" + e, "Edit held phase " + entrySlug(e) + " in the program editor");
      qBtn(r, "Release", "queue-release", function () { qAct("queue", "Release " + entrySlug(e), "queue-release", { entry: e }); }, "Release " + entrySlug(e));
      qBtn(r, "Remove…", "queue-remove", function () { removeDialog(e); }, "Remove " + entrySlug(e));
      p.appendChild(r);
    });
    removed.forEach(function (e) {
      var r = el("div", "ctl-inline ctl-q-row");
      r.appendChild(el("span", "lbl muted", entrySlug(e))); r.appendChild(el("span", "badge", "removed"));
      qBtn(r, "Restore", "queue-restore", function () { qAct("queue", "Restore " + entrySlug(e), "queue-restore", { entry: e }); }, "Restore " + entrySlug(e));
      p.appendChild(r);
    });
    // program editor (FEATURES § 9, S021)
    p.appendChild(el("h4", "det-sub", "Program editor"));
    var eb = el("div", "ctl-btns");
    edBtn(eb, "New program…", "new", "Write a new phase in the program editor");
    edBtn(eb, "Edit queued…", queued[0] ? "queued:" + queued[0] : null, "Edit the first queued phase in the program editor (each queued row has its own Edit…)");
    edBtn(eb, "Running: notes and steps…", "running", "Add notes or append steps to the running phase");
    p.appendChild(eb);
    // queue a new program
    p.appendChild(el("h4", "det-sub", "Queue phase"));
    var qf = el("div", "ctl-q-form");
    var si = qInput(qf, "slug", "Slug", "ctl-q-num"); si.maxLength = 64; si.autocomplete = "off";
    var ta = qInput(qf, "steps", "Steps (paste the step lines, as for new_program.sh)", "ctl-q-area", true); ta.rows = 6;
    var qb = el("div", "ctl-btns");
    qBtn(qb, "Queue phase", "queue-program", function () {
      var s = Q.v.slug.trim();
      if (!s || !Q.v.steps.trim()) { Q.msg.program = { text: "✗ Queue phase: give a slug and the steps", ok: false }; renderControls(); return; }
      qAct("program", "Queue phase " + s, "queue-program", { slug: s, text: Q.v.steps }, null, function () { Q.v.slug = ""; Q.v.steps = ""; });
    });
    qf.appendChild(qb); qMsg(qf, "program", true); p.appendChild(qf);
    var why = ctlReason("note"); if (why) line(p, "card-sub ctl-why-off", "Disabled: " + why);
    updatePreview();
  }
  // Open the program editor (editor.js) on a base: "new", "running" or "queued:<file>"; null = nothing to edit.
  function edBtn(parent, label, base, aria) {
    var b = el("button", "chip", label); b.type = "button"; b.setAttribute("aria-label", aria || label);
    if (!window.LoopEditor || !base) { b.disabled = true; b.title = !base ? "No queued phase" : "Editor not loaded"; }
    b.addEventListener("click", function () { openEditor(base); });
    parent.appendChild(b); return b;
  }
  function openEditor(base) {
    if (DW.open) closeDrawer();
    window.LoopEditor.open({ pid: S.pid, name: platName(S.pid), post: post, reason: ctlReason, ladder: ladderOf(C.data),
      onChange: function () { fetchControls(); } }, { base: base });
  }
  function removeDialog(e) {
    var slug = entrySlug(e), conf;
    dialog("Remove queued phase " + slug, function (b, okB) {
      b.appendChild(el("p", "muted", "Moves " + e + " to loopster/queue/removed/. Restore brings it back."));
      var lc = el("label", null, "Type " + slug + " to confirm "); conf = el("input"); conf.type = "text"; conf.id = "ctl-rm-confirm"; lc.htmlFor = conf.id;
      conf.autocomplete = "off"; lc.appendChild(conf); b.appendChild(lc);
      okB.disabled = true;
      conf.addEventListener("input", function () { okB.disabled = conf.value.trim() !== slug; });
    }, "Remove", function () {
      if (conf.value.trim() !== slug) return false;
      qAct("queue", "Remove " + slug, "queue-remove", { entry: e }, slug);
    });
  }
  function reqArgs(a) {
    if (!a || typeof a !== "object") return "";
    return Object.keys(a).filter(function (k) { return k !== "text"; }).map(function (k) {
      var v = a[k]; return k + "=" + (Array.isArray(v) ? v.join(",") : String(v));
    }).join(" ").slice(0, 200) + (typeof a.text === "string" ? " “" + a.text.slice(0, 80) + (a.text.length > 80 ? "…" : "") + "”" : "");
  }
  // ---------- Questions: stage gates (OWNER-UX § 6.7, 4.7 S003) ----------
  // GQ.data: /api/gates of GQ.pid; GQ.picks[gate][Q]: {n} | {other}; GQ.otherText[gate][Q]: the Other field's text.
  var GQ = { pid: null, data: null, err: null, busy: false, msg: {}, picks: {}, otherText: {}, seq: 0 };
  function gFetch() {
    var pid = S.pid; if (!pid) return;
    var seq = ++GQ.seq;
    api("/api/gates?p=" + encodeURIComponent(pid)).then(function (d) {
      if (seq !== GQ.seq || pid !== S.pid) return;
      if (GQ.pid !== pid) { GQ.picks = {}; GQ.otherText = {}; GQ.msg = {}; }
      GQ.pid = pid; GQ.data = d; GQ.err = null;
    }, function (e) {
      if (seq !== GQ.seq || pid !== S.pid) return;
      GQ.pid = pid; GQ.data = null; GQ.err = e.message;
    }).then(function () { if (pid === S.pid) { renderControls(); renderCards(); } });
  }
  function gViews() {
    var LDr = window.LoopDrawer;
    if (!LDr || !LDr.gateView || !GQ.data || GQ.pid !== S.pid) return [];
    return (Array.isArray(GQ.data.gates) ? GQ.data.gates : []).map(function (g) { return LDr.gateView(g, now()); }).filter(Boolean);
  }
  function gAnswer(v, ids, label) {
    var args = window.LoopDrawer.gateRequest(v.step, GQ.picks[v.step], ids);
    if (!args || GQ.busy) return;
    var pid = S.pid;
    GQ.busy = true; GQ.msg[v.step] = { text: label + "…", ok: true }; renderControls();
    post("/api/action", { p: pid, action: "gate-answer", args: args, confirm: null }).then(function (r) {
      GQ.busy = false;
      GQ.msg[v.step] = r.ok ? { text: "✓ " + label + ": " + resultText(r.data || {}), ok: true } : { text: "✗ " + label + " refused: " + errText(r), ok: false };
      if (r.ok) ids.forEach(function (q) { delete (GQ.picks[v.step] || {})[q]; });
      renderControls(); fetchControls(); gFetch();
    });
  }
  function renderQuestions(root, d) {
    if (!(d.capabilities || {}).full) return;
    var vs = gViews();
    if (!vs.length && !(GQ.data && GQ.data.unsupported) && !GQ.err) return; // the panel shows only while a gate waits
    var open = vs.filter(function (v) { return v.status === "open"; }).length;
    var p = ctlPanel(root, "questions", "Questions (" + (open ? open + " stage gate" + (open > 1 ? "s" : "") + " open" : "none open") + ")", open > 0);
    if (GQ.data && GQ.data.unsupported) { line(p, "muted", "Stage gates need kit 4.7: this project's Loopster is older."); return; }
    if (GQ.err) line(p, "st-bad small", "Questions could not be loaded: " + GQ.err);
    var why = ctlReason("gate-answer");
    if (why && !readOnly()) line(p, "card-sub ctl-why-off", "Read only: " + why);
    vs.forEach(function (v) {
      var c = el("article", "gate-card" + (v.status === "open" ? " gate-open" : "")); c.setAttribute("data-gate", v.step);
      var h = el("div", "gate-head");
      h.appendChild(el("span", "pb-badge pb-amber", v.status === "open" ? "stage gate" : v.status === "pending" ? "answers kept" : "upcoming"));
      h.appendChild(stepLink(v.step, v.step + (v.section ? " — " + v.section : "")));
      c.appendChild(h);
      var when = v.status !== "open" ? "Loopster asks these when it reaches " + v.step + "; answers given now are kept until then."
        : v.leftText ? "Recommended answers are taken in " + v.leftText + " (" + at(now() + v.left) + ")."
        : v.strategy === "continue" ? "Steps that do not need the answers keep running." : "Loopster waits for your answers.";
      c.appendChild(el("p", "small gate-when", when));
      if (v.holds.length) c.appendChild(el("p", "small muted", "Waiting for the answers: " + v.holds.join(", ")));
      var pk = GQ.picks[v.step] = GQ.picks[v.step] || {}, ot = GQ.otherText[v.step] = GQ.otherText[v.step] || {}, ready = [];
      v.questions.forEach(function (q) {
        var fs = el("fieldset", "gate-q"); fs.setAttribute("data-q", q.id);
        fs.appendChild(el("legend", null, q.id + ": " + q.text));
        if (q.affects.length) fs.appendChild(el("div", "small muted", "Affects " + q.affects.join(", ")));
        if (q.answer) fs.appendChild(el("div", "small st-ok", "Answered: " + q.answer.value + (q.answer.by ? " (" + q.answer.by + ")" : "")));
        var name = "gate-" + v.step + "-" + q.id, dis = !!why || readOnly() || !!q.answer || GQ.busy;
        function radio(val, text, rec) {
          var lb = el("label", "gate-opt" + (rec ? " gate-rec" : "")), r = el("input"); r.type = "radio"; r.name = name; r.value = val;
          r.disabled = dis; r.checked = val === "other" ? !!(pk[q.id] && typeof pk[q.id].other === "string") : !!(pk[q.id] && pk[q.id].n === Number(val));
          r.addEventListener("change", function () {
            pk[q.id] = val === "other" ? { other: ot[q.id] || "" } : { n: Number(val) }; renderControls();
          });
          lb.appendChild(r); lb.appendChild(document.createTextNode(" " + text)); if (rec) lb.appendChild(el("span", "badge gate-rec-mark", "recommended"));
          fs.appendChild(lb); return lb;
        }
        q.options.forEach(function (o) { radio(String(o.n), o.text, o.recommended); });
        var olb = radio("other", "Other:", false), oi = el("input", "gate-other"); oi.type = "text"; oi.maxLength = 300;
        oi.id = name + "-other"; oi.value = ot[q.id] || ""; oi.disabled = dis; oi.setAttribute("aria-label", q.id + " other answer");
        oi.addEventListener("input", function () { ot[q.id] = oi.value; if (pk[q.id] && typeof pk[q.id].other === "string") pk[q.id].other = oi.value; });
        oi.addEventListener("focus", function () { if (!(pk[q.id] && typeof pk[q.id].other === "string")) { pk[q.id] = { other: oi.value }; } });
        olb.appendChild(oi);
        if (!q.answer) {
          ready.push(q.id);
          if (!readOnly()) {
            var b = el("button", "chip small", "Answer"); b.type = "button"; b.setAttribute("aria-label", "Answer " + q.id + " of " + v.step);
            if (why || GQ.busy) { b.disabled = true; b.title = why || "busy"; }
            else b.addEventListener("click", function () { gAnswer(v, [q.id], "Answer " + q.id + " of " + v.step); });
            fs.appendChild(b);
          }
        }
        c.appendChild(fs);
      });
      if (ready.length > 1 && !readOnly()) {
        var all = el("button", "chip", "Answer all"); all.type = "button"; all.setAttribute("aria-label", "Answer all questions of " + v.step);
        if (why || GQ.busy) { all.disabled = true; all.title = why || "busy"; }
        else all.addEventListener("click", function () { gAnswer(v, ready, "Answer all of " + v.step); });
        c.appendChild(all);
      }
      var m = GQ.msg[v.step];
      if (m) { var mp = el("p", "ctl-res " + (m.ok ? "st-ok" : "st-bad"), m.text); mp.setAttribute("role", "status"); c.appendChild(mp); }
      p.appendChild(c);
    });
  }
  function renderRequests(root, d) {
    if (!(d.capabilities || {}).full) return;
    var rq = d.requests || {}, pend = Array.isArray(rq.pending) ? rq.pending : [], failed = Array.isArray(rq.failed) ? rq.failed : [];
    var p = ctlPanel(root, "requests", "Requests (" + pend.length + " pending)", pend.length > 0);
    qMsg(p, "requests", false);
    if (!pend.length) line(p, "muted", "No pending request. Applied requests show in History.");
    pend.forEach(function (r) {
      var row = el("div", "ctl-inline ctl-q-row");
      row.appendChild(el("span", "lbl", String(r.action || "(unreadable)")));
      var ar = reqArgs(r.args); if (ar) row.appendChild(el("span", null, ar));
      if (num(r.created)) row.appendChild(el("span", "muted small", at(r.created, true)));
      row.appendChild(el("span", "badge", (r.source || "?") + (r.actor ? " · " + r.actor : "")));
      row.appendChild(el("span", "st-warn small", r.broken ? "unreadable file" : "waiting: " + (r.waiting || "runner applies it between steps")));
      if (r.id) qBtn(row, "Cancel", "request-cancel", function () { qAct("requests", "Cancel " + r.action + " request", "request-cancel", { id: r.id }); }, "Cancel request " + r.id);
      p.appendChild(row);
    });
    if (failed.length) {
      p.appendChild(el("h4", "det-sub", "Last " + failed.length + " failed or cancelled"));
      failed.slice().reverse().forEach(function (r) {
        var row = el("div", "ctl-inline ctl-q-row");
        row.appendChild(el("span", "lbl", String(r.action || "?")));
        var ar = reqArgs(r.args); if (ar) row.appendChild(el("span", null, ar));
        if (num(r.finished)) row.appendChild(el("span", "muted small", at(r.finished, true)));
        row.appendChild(el("span", "st-bad small", String(r.reason || "failed").slice(0, 300)));
        p.appendChild(row);
      });
    }
  }

  // ---------- What-if, presets, history and token (CONTROLS § 10.2 items 6–7, §§ 10.4–10.5, S027) ----------
  // H.msg: {text, ok} the last result of a preset, undo, reset, save-defaults or token change.
  var H = { msg: null, busy: false, seq: 0 };
  function hAct(label, path, body, after) {
    if (H.busy) return;
    var pid = S.pid;
    H.busy = true; H.msg = { text: label + "…", ok: true }; renderControls();
    post(path, Object.assign({ p: pid }, body)).then(function (r) {
      H.busy = false;
      H.msg = r.ok ? { text: "✓ " + label + ": " + resultText(r.data), ok: true } : { text: "✗ " + label + " refused: " + errText(r), ok: false };
      if (r.ok && after) after(r);
      renderControls(); if (pid === S.pid) fetchControls();
    });
  }
  function hMsg(parent) {
    if (!H.msg) return;
    var m = el("p", "ctl-res " + (H.msg.ok ? "st-ok" : "st-bad"), H.msg.text); m.setAttribute("role", "status"); parent.appendChild(m);
  }
  function money(v) { return num(v) ? "$" + (Math.abs(v) < 10 ? v.toFixed(2) : Math.round(v).toLocaleString()) : "–"; }
  function signed(d, fmt) { return !num(d) ? "–" : d === 0 ? "no change" : (d > 0 ? "+" : "−") + fmt(Math.abs(d)); }
  function overlayKeys(d) {
    var v = (d && d.values) || {};
    return Object.keys(v).filter(function (k) { return v[k] && v[k].source === "overlay"; });
  }
  // The preview of a settings change: posts /api/whatif with PROPOSAL {values, unset, preset, overrides};
  // Apply (enabled only when the preview has no error) calls APPLY(). ON_ERRORS(errors) puts field errors
  // on the form.
  function whatifDialog(title, summary, proposal, apply, onErrors) {
    var seq = ++H.seq, pid = S.pid, okBtn = null, box = null, ready = false;
    dialog(title, function (b, okB) {
      okBtn = okB; okB.disabled = true;
      if (summary) (Array.isArray(summary) ? summary : [summary]).forEach(function (t) { b.appendChild(el("p", "muted", t)); });
      box = el("div", "ctl-whatif"); box.setAttribute("aria-live", "polite"); b.appendChild(box);
      box.appendChild(el("p", "muted", "Computing preview…"));
    }, "Apply", function () { if (!ready) return false; apply(); });
    var dl = $("ctl-dialog");
    if (dl && !dl.wiDone) { dl.wiDone = true; dl.addEventListener("close", function () { if (G.whatif) pgWhatifSet(null); }); }
    if (G.whatif) pgWhatifSet(null);
    post("/api/whatif", Object.assign({ p: pid }, proposal)).then(function (r) {
      if (seq !== H.seq || !box || !box.isConnected) return;
      clear(box);
      var d = r.data || {};
      if (!r.ok && r.status !== 200) {
        box.appendChild(el("p", "ctl-err", "✗ No preview: " + errText(r)));
        if (r.status !== 400 && r.status !== 403 && r.status !== 429) { // the server could not project (old kit, read-only, no answer): the change itself may still go through
          box.appendChild(el("p", "muted", "Apply sends the change without a preview; the server still validates it."));
          ready = true; okBtn.disabled = false; okBtn.textContent = "Apply without preview";
        }
        return;
      }
      var errs = d.errors || {}, ek = Object.keys(errs);
      if (ek.length) {
        box.appendChild(el("p", "ctl-err", "✗ The change is refused; fix it first:"));
        var ul = el("ul", "ctl-err");
        ek.forEach(function (k) { ul.appendChild(el("li", null, (k === "rules" ? "cross-key rule" : k) + ": " + String(errs[k]))); });
        box.appendChild(ul);
        if (onErrors) onErrors(errs);
      }
      var bf = d.before || {}, af = d.after || {};
      if (!ek.length) { // S020: before and after projections on the progress line graph while the preview is open
        pgWhatifSet({ pid: pid, before: bf, after: af });
        box.appendChild(el("p", "muted", G.level === "phase" ? "The progress graph shows both finishes: dashed now, dotted with the change."
          : "Switch the progress graph to Phases to see both finishes."));
      }
      var wrap = el("div", "tablewrap"), tb = el("table", "fin ctl-whatif-table"), th = el("tr");
      ["", "Before", "After", "Change"].forEach(function (h) { th.appendChild(el("th", null, h)); });
      var thead = el("thead"); thead.appendChild(th); tb.appendChild(thead);
      var body = el("tbody");
      function row(label, a, b2, fmt, diff) {
        var tr = el("tr"), h = el("th", null, label); h.scope = "row"; tr.appendChild(h);
        tr.appendChild(el("td", "num", fmt(a))); tr.appendChild(el("td", "num", fmt(b2)));
        tr.appendChild(el("td", "num", num(a) && num(b2) ? signed(b2 - a, diff || fmt) : "–"));
        body.appendChild(tr);
      }
      var fin = function (v) { return num(v) ? at(v) + " " + tzLabel(S.tz) : "no end (held)"; };
      row("Remaining time", bf.remaining_secs, af.remaining_secs, span);
      row("Tokens", bf.tokens, af.tokens, tok);
      row("Cost-equivalent", bf.cost, af.cost, money);
      row("Finish", bf.finish, af.finish, fin, span);
      row("Steps", bf.steps, af.steps, function (v) { return num(v) ? String(v) : "–"; });
      tb.appendChild(body); wrap.appendChild(tb); box.appendChild(wrap);
      var ch = (Array.isArray(d.steps) ? d.steps : []).filter(function (s) { return s && s.before !== s.after; });
      box.appendChild(el("h4", "det-sub", ch.length ? "Rung changes (" + ch.length + ")" : "No step changes rung"));
      if (ch.length) {
        var ul2 = el("ul", "ctl-whatif-steps");
        ch.slice(0, 40).forEach(function (s) { ul2.appendChild(el("li", null, s.id + ": " + rungText(s.before) + " → " + rungText(s.after))); });
        if (ch.length > 40) ul2.appendChild(el("li", "muted", "… and " + (ch.length - 40) + " more"));
        box.appendChild(ul2);
      }
      (Array.isArray(d.waits) ? d.waits : []).forEach(function (w) {
        if (!w) return;
        var t = w.kind === "window" ? "Waits for the run window: next start " + (num(w.next_start) ? at(w.next_start) + " " + tzLabel(S.tz) : "unknown")
          : w.kind === "hold" ? "Held by the owner " + (num(w.until) ? "until " + at(w.until) + " " + tzLabel(S.tz) : "until released")
          : "Wait: " + String(w.kind || "?");
        box.appendChild(el("p", "st-warn", "◐ " + t));
      });
      (Array.isArray(d.warnings) ? d.warnings : []).forEach(function (w) { box.appendChild(el("p", "st-warn", "⚠ " + String(w))); });
      if (!ek.length) { ready = true; okBtn.disabled = false; okBtn.focus(); }
    });
  }
  // The last overlay change no later undo reverted (mirrors controls.py `undo`; the audit list is the last 50 lines).
  function undoTarget(d) {
    var a = Array.isArray(d.audit) ? d.audit : [], done = {};
    a.forEach(function (e) { if (e && e.kind === "undo" && e.result === "ok" && e.undoes !== undefined) done[e.undoes] = 1; });
    for (var i = a.length - 1; i >= 0; i--) {
      var e = a[i];
      if (e && ["set", "unset", "reset", "preset"].indexOf(e.kind) >= 0 && e.result === "ok" && !done[e.t]) return e;
    }
    return null;
  }
  function undoProposal(d, e) {
    if (e.kind === "set" || e.kind === "unset") {
      if (e.old === null || e.old === undefined) return { unset: [e.key] };
      var v = {}; v[e.key] = String(e.old); return { values: v };
    }
    var old = e.old && typeof e.old === "object" ? e.old : {}, vals = {};
    Object.keys(old).forEach(function (k) { vals[k] = String(old[k]); });
    return { values: vals, unset: overlayKeys(d).filter(function (k) { return !(k in old); }) };
  }
  function undoDialog() {
    var d = C.data || {}, e = undoTarget(d);
    if (!e) { H.msg = { text: "✗ Nothing to undo in the last " + ((d.audit || []).length) + " history lines", ok: false }; renderControls(); return; }
    var what = e.kind + (e.key ? " " + e.key : "") + " at " + at(e.t) + " " + tzLabel(S.tz);
    whatifDialog("Undo: " + what, "Restores the overlay as it was before this change.", undoProposal(d, e), function () {
      hAct("Undo " + e.kind + (e.key ? " " + e.key : ""), "/api/control", { op: "undo" });
    });
  }
  function resetDialog() {
    var keys = overlayKeys(C.data);
    whatifDialog("Reset the overlay", "Removes every overlay value (" + (keys.join(", ") || "none") + "). Rung overrides stay.",
      { unset: keys }, function () { hAct("Reset overlay", "/api/control", { op: "reset" }); });
  }
  function presetApplyDialog(name) {
    whatifDialog("Apply preset " + name, "Merges the preset into the overlay in one change (Undo restores it).", { preset: name },
      function () { hAct("Preset " + name, "/api/control", { op: "preset", verb: "apply", name: name }); });
  }
  function presetSaveDialog() {
    var inp, msg;
    dialog("Save the overlay as a preset", function (b) {
      b.appendChild(el("p", "muted", "Stores the current overlay values (" + (overlayKeys(C.data).join(", ") || "none") + ") under a name, machine-wide."));
      var lb = el("label", null, "Name "); inp = el("input"); inp.type = "text"; inp.id = "ctl-preset-name"; inp.maxLength = 40;
      inp.autocomplete = "off"; lb.htmlFor = inp.id; lb.appendChild(inp); b.appendChild(lb);
      msg = el("p", "ctl-err"); b.appendChild(msg);
    }, "Save", function () {
      var n = inp.value.trim();
      if (!/^[A-Za-z0-9 _-]{1,40}$/.test(n)) { msg.textContent = "Use 1–40 letters, digits, spaces, _ or -."; return false; }
      hAct("Save preset " + n, "/api/control", { op: "preset", verb: "save", name: n });
    });
  }
  function presetDeleteDialog(name) {
    dialog("Delete preset " + name + "?", function (b) {
      b.appendChild(el("p", null, "The owner preset “" + name + "” is removed for every project on this machine."));
    }, "Delete", function () { hAct("Delete preset " + name, "/api/control", { op: "preset", verb: "delete", name: name }); });
  }
  function saveDefaultsDialog() {
    var v = (C.data && C.data.values) || {}, keys = overlayKeys(C.data);
    dialog("Save the overlay as defaults", function (b) {
      b.appendChild(el("p", null, "These values are written into loopster/models.conf and committed (chore(loopster): owner save-defaults); they then leave the overlay. The runner applies the request between steps."));
      var ul = el("ul");
      keys.forEach(function (k) { ul.appendChild(el("li", null, k + "=" + valueText(v[k].value))); });
      if (!keys.length) ul.appendChild(el("li", "muted", "(the overlay is empty)"));
      b.appendChild(ul);
    }, "Save as defaults", function () {
      hAct("Save as defaults", "/api/action", { action: "save-defaults", args: {}, confirm: null });
    });
  }
  function rotateDialog() {
    dialog("Rotate the write token?", function (b) {
      b.appendChild(el("p", "st-warn", "⚠ Other open tabs lose write access at once and show Locked. This tab keeps the new token."));
      b.appendChild(el("p", "muted", "To unlock another tab, run “loopster web token” (server.py --token) for the new URL, or paste the new token there."));
    }, "Rotate", function () {
      hAct("Rotate token", "/api/token/rotate", {}, function (r) {
        var t = r.data && r.data.token;
        if (t) { if (!tokenSet(String(t))) C.msg = NOT_TOKEN; renderLock(); }
      });
    });
  }
  // ---------- Tokens panel (FEATURES § 13.9, S052): admin token only ----------
  // The catalogue as a grouped checklist (allows text, risk badge), presets, project and host scope, label and
  // expiry; Create shows the secret once in a dialog. The table lists every scoped token with Revoke.
  function renderTokens(root) {
    if (readOnly() || !isAdmin() || !LT) return;
    var n = TK.list ? TK.list.filter(function (t) { return LT.stateOf(t, now()) === "active"; }).length : 0;
    var p = ctlPanel(root, "tokens", "Tokens (" + n + " active)", false), f = TK.form;
    line(p, "muted small", "Scoped tokens for other people or tabs: each one can use only the permissions you tick here. Only the admin token sees this panel.");
    if (TK.msg) line(p, "ctl-res " + (TK.msg.ok ? "st-ok" : "st-bad"), TK.msg.text).setAttribute("role", "status");
    if (!TK.pm) { line(p, "muted", "Loading the permission catalogue…"); return; }
    var form = el("form", "tk-form"); form.id = "tk-form";
    var lb = el("label", "ctl-field"), li = el("input"); li.id = "tk-label"; li.type = "text"; li.maxLength = 64; li.value = f.label;
    lb.appendChild(el("span", "lbl", "Label ")); lb.appendChild(li); form.appendChild(lb);
    li.addEventListener("input", function () { f.label = li.value; });
    var pr = el("div", "ctl-btns tk-presets"); pr.appendChild(el("span", "lbl", "Presets: "));
    Object.keys(TK.pm.presets || {}).forEach(function (name) {
      var b = el("button", "chip small", name); b.type = "button"; b.id = "tk-preset-" + name;
      b.title = "Tick the " + name + " permissions: " + LT.presetPerms(TK.pm.presets, name).join(", ");
      b.addEventListener("click", function () { f.perms = LT.presetPerms(TK.pm.presets, name); renderControls(); });
      pr.appendChild(b);
    });
    var nb = el("button", "chip small", "none"); nb.type = "button";
    nb.addEventListener("click", function () { f.perms = []; renderControls(); });
    pr.appendChild(nb); form.appendChild(pr);
    LT.groupCatalogue(TK.pm.catalogue).forEach(function (g) {
      var fs = el("fieldset", "tk-group"); fs.appendChild(el("legend", null, g.group));
      g.items.forEach(function (e) {
        var row = el("label", "tk-perm"), cb = el("input"); cb.type = "checkbox"; cb.id = "tk-perm-" + e.id; cb.value = e.id;
        cb.checked = f.perms.indexOf(e.id) >= 0;
        cb.addEventListener("change", function () {
          var i = f.perms.indexOf(e.id);
          if (cb.checked && i < 0) f.perms.push(e.id); else if (!cb.checked && i >= 0) f.perms.splice(i, 1);
        });
        var rb = LT.riskBadge(e.risk);
        row.appendChild(cb); row.appendChild(el("span", "lbl", " " + e.id));
        row.appendChild(el("span", "badge " + rb.cls, rb.text));
        row.appendChild(el("span", "sub muted", " " + e.allows + (e.scope === "machine" ? " (whole machine)" : "")));
        fs.appendChild(row);
      });
      form.appendChild(fs);
    });
    form.appendChild(scopePicker("Projects", "tk-plat", (S.platforms || []).map(function (x) { return [x.id, x.name || x.id]; }), "platforms"));
    form.appendChild(scopePicker("Hosts", "tk-host", (TK.hosts || []).map(function (h) { return [h, h]; }), "hosts"));
    var ex = el("div", "ctl-inline tk-expiry"); ex.appendChild(el("span", "lbl", "Expires: "));
    [["30", "in 30 days"], ["days", "in n days"], ["never", "never"]].forEach(function (o) {
      var r = radio(ex, "tk-exp", o[0], o[1], null, f.expiry === o[0]);
      r.id = "tk-exp-" + o[0];
      r.addEventListener("change", function () { if (r.checked) { f.expiry = o[0]; renderControls(); } });
    });
    var di = el("input"); di.id = "tk-days"; di.type = "text"; di.size = 5; di.value = f.days; di.placeholder = "days";
    di.disabled = f.expiry !== "days"; di.setAttribute("aria-label", "Days until the token expires");
    di.addEventListener("input", function () { f.days = di.value; });
    ex.appendChild(di); form.appendChild(ex);
    var cb_ = el("div", "ctl-btns"), cr = el("button", "chip on", "Create token"); cr.type = "submit"; cr.id = "tk-create";
    cr.disabled = TK.busy; cb_.appendChild(cr); form.appendChild(cb_);
    form.addEventListener("submit", function (ev) {
      ev.preventDefault(); if (TK.busy) return;
      var r = LT.createBody(f);
      if (r.error) { TK.msg = { text: "✗ " + r.error, ok: false }; renderControls(); return; }
      tokensPost("Create token “" + r.body.label + "”", r.body, function (d) {
        TK.form = { label: "", perms: [], platforms: "*", hosts: "*", expiry: "30", days: "" };
        secretDialog(d.secret, d.token || {});
      });
    });
    p.appendChild(form);
    tokenTable(p);
  }
  function scopePicker(title, id, opts, key) { // "all" or a list of ticked names
    var f = TK.form, fs = el("fieldset", "tk-scope"); fs.id = id;
    fs.appendChild(el("legend", null, title));
    var all = el("label", "tk-perm"), ac = el("input"); ac.type = "checkbox"; ac.id = id + "-all"; ac.checked = f[key] === "*";
    all.appendChild(ac); all.appendChild(el("span", "lbl", " all " + title.toLowerCase() + (key === "hosts" ? " (also hosts added later)" : " (also later ones)")));
    ac.addEventListener("change", function () { f[key] = ac.checked ? "*" : []; renderControls(); });
    fs.appendChild(all);
    if (f[key] !== "*") opts.forEach(function (o) {
      var lb = el("label", "tk-perm"), c = el("input"); c.type = "checkbox"; c.id = id + "-" + o[0]; c.checked = f[key].indexOf(o[0]) >= 0;
      c.addEventListener("change", function () {
        var i = f[key].indexOf(o[0]); if (c.checked && i < 0) f[key].push(o[0]); else if (!c.checked && i >= 0) f[key].splice(i, 1);
      });
      lb.appendChild(c); lb.appendChild(el("span", "lbl", " " + o[1])); fs.appendChild(lb);
    });
    if (f[key] !== "*" && !opts.length) fs.appendChild(el("p", "muted small", key === "hosts" ? "No hosts.conf on this machine." : "No projects found."));
    return fs;
  }
  function tokenTable(p) {
    if (TK.err) { line(p, "ctl-err", "⚠ Tokens: " + TK.err); return; }
    if (!TK.list) { line(p, "muted", "Loading tokens…"); return; }
    if (!TK.list.length) { line(p, "muted", "No scoped tokens yet."); return; }
    var wrap = el("div", "tablewrap"), tb = el("table", "fin ctl-table tk-table"); tb.id = "tk-table";
    var thr = el("tr");
    ["Label", "Permissions", "Scope", "Last used", "Expires", "State", ""].forEach(function (h) { thr.appendChild(el("th", null, h)); });
    var th = el("thead"); th.appendChild(thr); tb.appendChild(th);
    var body = el("tbody"), names = platformNames(), t0 = now(), active = 0;
    TK.list.forEach(function (t) {
      var st = LT.stateOf(t, t0), tr = el("tr"); tr.id = "tk-row-" + t.id;
      tr.appendChild(el("td", "name", String(t.label || t.id)));
      var pc = el("td", "num", String((t.perms || []).length)); pc.title = (t.perms || []).join(", "); tr.appendChild(pc);
      tr.appendChild(el("td", "small", LT.scopeText(t, names)));
      tr.appendChild(el("td", "num", num(t.last_used) ? at(t.last_used) : "never"));
      tr.appendChild(el("td", "num", num(t.expires) ? at(t.expires) : "never"));
      tr.appendChild(el("td", st === "active" ? "st-ok" : "st-muted", st));
      var ac = el("td");
      if (st === "active") {
        active++;
        var b = el("button", "chip small", "Revoke…"); b.type = "button"; b.disabled = TK.busy;
        b.setAttribute("aria-label", "Revoke token " + (t.label || t.id));
        b.addEventListener("click", function () {
          dialog("Revoke token “" + (t.label || t.id) + "”?", function (bd) {
            bd.appendChild(el("p", "st-warn", "⚠ Every tab and script that uses this token loses access at once. This cannot be undone."));
          }, "Revoke", function () { tokensPost("Revoke “" + (t.label || t.id) + "”", { action: "revoke", id: t.id }); });
        });
        ac.appendChild(b);
      }
      tr.appendChild(ac); body.appendChild(tr);
    });
    tb.appendChild(body); wrap.appendChild(tb); p.appendChild(wrap);
    if (active) {
      var bar = el("div", "ctl-btns"), ra = el("button", "chip", "Revoke all…"); ra.type = "button"; ra.id = "tk-revoke-all"; ra.disabled = TK.busy;
      ra.addEventListener("click", function () {
        dialog("Revoke all " + active + " active tokens?", function (bd) {
          bd.appendChild(el("p", "st-warn", "⚠ Every scoped token stops working at once. The admin token keeps working."));
        }, "Revoke all", function () { tokensPost("Revoke all tokens", { action: "revoke-all" }); });
      });
      bar.appendChild(ra); p.appendChild(bar);
    }
  }
  function tokensPost(label, body, after) {
    TK.busy = true; TK.msg = { text: label + "…", ok: true }; renderControls();
    post("/api/tokens", body).then(function (r) {
      TK.busy = false;
      TK.msg = r.ok ? { text: "✓ " + label, ok: true } : { text: "✗ " + label + " refused: " + errText(r), ok: false };
      if (r.ok && after) after(r.data || {});
      renderControls(); if (isAdmin()) loadTokens();
    });
  }
  function secretDialog(secret, tok) { // shown once: the secret is never sent again and not kept by the page
    var link = LT.tokenLink(location.origin, secret);
    dialog("Token “" + String(tok.label || "") + "” created", function (b) {
      b.appendChild(el("p", "st-warn", "⚠ Copy it now: this secret is shown only once and cannot be shown again."));
      [["Token", secret, "tk-secret"], ["Link that unlocks a tab", link, "tk-link"]].forEach(function (x) {
        var row = el("div", "ctl-field"), i = el("input"); i.type = "text"; i.readOnly = true; i.value = x[1]; i.id = x[2]; i.size = 48;
        i.spellcheck = false; i.autocomplete = "off";
        var c = el("button", "chip small", "Copy"); c.type = "button"; c.id = x[2] + "-copy";
        c.addEventListener("click", function () {
          var done = function () { c.textContent = "Copied"; };
          if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(x[1]).then(done, function () { i.select(); });
          else { i.select(); try { document.execCommand("copy"); done(); } catch (e) { /* select only */ } }
        });
        row.appendChild(el("span", "lbl", x[0] + " ")); row.appendChild(i); row.appendChild(c); b.appendChild(row);
      });
      b.appendChild(el("p", "muted small", "Open the link in another browser, or paste the token into its lock menu."));
    }, "Done", function () { var d = $("ctl-dialog"); if (d) d.querySelectorAll("input").forEach(function (i) { i.value = ""; }); });
  }
  // ---------- Notifications panel (FEATURES § 7.7, S015) ----------
  // Each channel "configured" or "not configured" (GET /api/notify: never a value; the page has no secret field:
  // secrets are typed into the terminal with `loopster notify setup <channel>`). The LOOPSTER_NOTIFY* keys are in the
  // "Notifications settings" form; "Send test" is the action notify-test (token required).
  var NT = { pid: null, data: null, error: null, loading: false };
  var NOTIFY_CHANNEL_NAMES = { ntfy: "ntfy", telegram: "Telegram", email: "E-mail", desktop: "Desktop", webhook: "Webhook" };
  function fetchNotify() {
    if (NT.loading || !S.pid) return;
    NT.loading = true; var pid = S.pid;
    api("/api/notify?p=" + encodeURIComponent(pid)).then(function (d) {
      NT.loading = false; if (pid !== S.pid) return;
      NT.data = d; NT.error = null; renderControls();
    }, function (e) {
      NT.loading = false; if (pid !== S.pid) return;
      NT.data = null; NT.error = /HTTP 409/.test(String(e && e.message)) ? "this platform's kit has no notifications (kit 4.1 or later)" : "unavailable";
      renderControls();
    });
  }
  // ---------- ⚙ Settings › Notifications (OWNER-UX § 6k.4 5, 4.5 S009x) ----------
  // A status line, then Browser alerts (this browser: renderAlerts, the recent alerts list with it) and Outside
  // messages (this project: the channels and the catalogue group Notifications). Drawn on every controls render.
  function notifyState(d) { // for LA.notifyStatus: null = not known yet, {error} = this project has none
    var acts = d && (d.capabilities || {}).actions;
    if (d && (!Array.isArray(acts) || acts.indexOf("notify-test") < 0)) return { error: "no notifications" };
    if (NT.pid !== S.pid) return null;
    return NT.error ? { error: NT.error } : NT.data;
  }
  function renderNotifications(root, d) {
    if (!A.cfg) loadAlertCfg();
    var st = el("p", "settings-line notify-status"); st.id = "notify-status";
    root.appendChild(st);
    root.appendChild(el("h4", "ctl-sub", "Browser alerts (this browser)"));
    renderAlerts(root);
    var ft = el("div", "settings-foot"), rb = el("button", "chip settings-reset", "Reset browser alerts");
    rb.type = "button"; rb.id = "settings-reset-alerts";
    rb.title = "Puts the browser alert switches, quiet hours, repeat, volume and mute back to the defaults (this browser only; Undo for 10 s)";
    rb.addEventListener("click", function () {
      var before = JSON.stringify(A.cfg), LV = window.LoopView;
      A.cfg = LA.parseCfg(null); A.msg = null; saveAlertCfg(); renderControls();
      if (LV && LV.settingsToast) LV.settingsToast("Browser alerts reset to the defaults.", function () { A.cfg = LA.parseCfg(before); saveAlertCfg(); renderControls(); });
    });
    ft.appendChild(rb); root.appendChild(ft);
    root.appendChild(el("h4", "ctl-sub", "Outside messages (this project)"));
    if (!d) line(root, "muted", C.error ? "Project settings unavailable: " + C.error : "Loading the project's settings…");
    else {
      lockedLine(root);
      renderNotify(root, d);
      renderForms(root, d, "notifications");
    }
    st.textContent = LA.notifyStatus(A.cfg, notifyState(d)); // after renderNotify: it starts the /api/notify fetch
  }
  function copySetup(b, cmd) {
    var done = function () { b.textContent = "Copied"; };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(cmd).then(done, function () { b.textContent = "Copy failed: select the command"; });
    else b.textContent = "Copy failed: select the command";
  }
  function renderNotify(root, d) {
    var acts = (d.capabilities || {}).actions;
    if (!Array.isArray(acts) || acts.indexOf("notify-test") < 0) {
      line(root, "card-sub muted", "This project's kit has no outside messages (kit 4.1 or later).");
      return;
    }
    if (NT.pid !== S.pid) { NT.pid = S.pid; NT.data = null; NT.error = null; fetchNotify(); }
    var p = ctlPanel(root, "notify", "Channels", false), n = NT.data;
    if (NT.error) { line(p, "card-sub muted", "Notifications: " + NT.error + "."); return; }
    if (!n) { line(p, "card-sub muted", "Loading…"); return; }
    line(p, "card-sub", (n.on ? "On" : "Off (LOOPSTER_NOTIFY=off)") + " for this platform" +
      (n.on && Array.isArray(n.events) ? " · events: " + n.events.join(", ") : "") + ".");
    if (n.mode_problem) line(p, "ctl-err", "⚠ The secrets file notify.env is readable by others: run loopster doctor.");
    var reasons = {}, list = el("div", "ctl-notify");
    Object.keys(NOTIFY_CHANNEL_NAMES).forEach(function (c) {
      var ok = n.channels && n.channels[c] === "configured", row = el("div", "ctl-inline");
      row.appendChild(el("span", "lbl", NOTIFY_CHANNEL_NAMES[c]));
      row.appendChild(el("span", "badge " + (ok ? "st-ok" : "st-muted"), ok ? "configured" : "not configured"));
      if (ok) {
        var b = btn(row, "Send test", "notify-test", function () { act("Test message on " + NOTIFY_CHANNEL_NAMES[c], "notify-test", { channel: c }); }, reasons);
        b.setAttribute("aria-label", "Send a test message on " + NOTIFY_CHANNEL_NAMES[c]);
      }
      list.appendChild(row);
      var info = LA.setupInfo(c);
      if (!info) return;
      var su = el("div", "ctl-notify-setup"), cmd = el("code", "notify-cmd", info.command);
      var cp = el("button", "chip small", "Copy"); cp.type = "button"; cp.id = "notify-setup-" + c;
      cp.title = "Copy the terminal command " + info.command;
      cp.setAttribute("aria-label", "Copy the terminal command that sets up " + NOTIFY_CHANNEL_NAMES[c]);
      cp.addEventListener("click", function () { copySetup(cp, info.command); });
      su.appendChild(cmd); su.appendChild(document.createTextNode(" ")); su.appendChild(cp);
      su.appendChild(el("div", "sub muted", info.text));
      list.appendChild(su);
    });
    p.appendChild(list);
    Object.keys(reasons).forEach(function (w) { line(p, "card-sub ctl-why-off", "Send test: " + w); });
    line(p, "card-sub muted", "Set up or change a channel in a terminal on this machine (Linux, macOS and Windows PowerShell: the same command). Secrets are typed there and never reach this page.");
  }

  function renderPresets(root, d) {
    if (!(d.capabilities || {}).full) return;
    var pr = d.presets || {}, bi = Array.isArray(pr.builtin) ? pr.builtin : [], ow = Array.isArray(pr.owner) ? pr.owner : [];
    var p = ctlPanel(root, "presets", "Presets (" + (bi.length + ow.length) + ")", false), why = ctlReason();
    if (why) line(p, "card-sub ctl-why-off", "Disabled: " + why);
    hMsg(p);
    function pRow(name, owner) {
      var row = el("div", "ctl-inline");
      row.appendChild(el("span", "lbl", name));
      row.appendChild(el("span", "badge", owner ? "owner" : "built-in"));
      var a = el("button", "chip small", "Apply…"); a.type = "button"; a.setAttribute("aria-label", "Preview and apply preset " + name);
      if (why || H.busy) { a.disabled = true; a.title = why || "busy"; } else a.addEventListener("click", function () { presetApplyDialog(name); });
      row.appendChild(a);
      if (owner) {
        var x = el("button", "chip small", "Delete…"); x.type = "button"; x.setAttribute("aria-label", "Delete preset " + name);
        if (why || H.busy) { x.disabled = true; x.title = why || "busy"; } else x.addEventListener("click", function () { presetDeleteDialog(name); });
        row.appendChild(x);
      }
      p.appendChild(row);
    }
    bi.forEach(function (n) { pRow(String(n), false); });
    ow.forEach(function (n) { pRow(String(n), true); });
    var bar = el("div", "ctl-btns"), n = overlayKeys(d).length;
    var sv = el("button", "chip", "Save current as…"); sv.type = "button";
    var swhy = why || (n ? null : "the overlay is empty");
    if (swhy || H.busy) { sv.disabled = true; sv.title = swhy || "busy"; } else sv.addEventListener("click", presetSaveDialog);
    bar.appendChild(sv); p.appendChild(bar);
    if (!why && !n) line(p, "card-sub ctl-why-off", "Save current as… needs overlay values.");
  }
  function auditVal(v) {
    if (v === null || v === undefined) return "–";
    var t = valueText(v);
    return t.length > 120 ? t.slice(0, 119) + "…" : t;
  }
  function renderHistory(root, d) {
    if (!(d.capabilities || {}).full) return;
    var a = Array.isArray(d.audit) ? d.audit : [], why = ctlReason();
    var p = ctlPanel(root, "history", "History (" + a.length + ")", false);
    hMsg(p);
    var n = overlayKeys(d).length, ut = undoTarget(d), bar = el("div", "ctl-btns");
    [["Undo…", undoDialog, ut ? null : "nothing to undo"], ["Reset overlay…", resetDialog, n ? null : "the overlay is empty"],
     ["Save as defaults…", saveDefaultsDialog, n ? null : "the overlay is empty"]].forEach(function (b) {
      var x = el("button", "chip", b[0]); x.type = "button";
      var w = why || b[2];
      if (w || H.busy) { x.disabled = true; x.title = w || "busy"; x.setAttribute("aria-label", b[0].replace("…", "") + " (" + (w || "busy") + ")"); }
      else x.addEventListener("click", b[1]);
      bar.appendChild(x);
    });
    p.appendChild(bar);
    if (why) line(p, "card-sub ctl-why-off", "Disabled: " + why);
    else if (ut) line(p, "card-sub muted", "Undo reverts: " + ut.kind + (ut.key ? " " + ut.key : "") + " at " + at(ut.t) + ".");
    if (!a.length) { line(p, "muted", "No control change recorded yet."); return; }
    var undone = {};
    a.forEach(function (e) { if (e && e.kind === "undo" && e.result === "ok") undone[e.undoes] = 1; });
    var wrap = el("div", "tablewrap"), tb = el("table", "fin ctl-hist"), th = el("tr");
    ["Time (" + tzLabel(S.tz) + ")", "Kind", "Key / action", "Old → new", "Result", "By"].forEach(function (h) { th.appendChild(el("th", null, h)); });
    var thead = el("thead"); thead.appendChild(th); tb.appendChild(thead);
    var body = el("tbody");
    a.slice().reverse().forEach(function (e) {
      if (!e) return;
      var tr = el("tr");
      tr.appendChild(el("td", "num", at(e.t)));
      var kc = el("td", null, String(e.kind || "?"));
      if (undone[e.t]) kc.appendChild(el("span", "badge", "undone"));
      tr.appendChild(kc);
      tr.appendChild(el("td", "ctl-val", String(e.key || "–")));
      tr.appendChild(el("td", "ctl-val", auditVal(e.old) + " → " + auditVal(e.new)));
      var res = String(e.result || "ok");
      tr.appendChild(el("td", res === "ok" ? "st-ok" : res === "pending" ? "st-warn" : "st-bad", res));
      tr.appendChild(el("td", "small", (e.src || "?") + (e.actor ? " · " + e.actor : "")));
      body.appendChild(tr);
    });
    tb.appendChild(body); wrap.appendChild(tb); p.appendChild(wrap);
  }
  function renderToken(root) {
    if (readOnly() || scoped()) return; // "Rotate token" is admin only (FEATURES § 13.9)
    var p = ctlPanel(root, "token", "Write token", false);
    line(p, "muted", "The token lives only in this tab (sessionStorage). Rotating it locks every other tab.");
    if (!(C.data && C.data.capabilities && C.data.capabilities.full)) hMsg(p);
    var bar = el("div", "ctl-btns"), x = el("button", "chip", "Rotate token…"); x.type = "button";
    if (!unlocked() || H.busy) { x.disabled = true; x.title = unlocked() ? "busy" : "Unlock to change"; }
    else x.addEventListener("click", rotateDialog);
    bar.appendChild(x); p.appendChild(bar);
    if (!unlocked()) line(p, "card-sub ctl-why-off", "Disabled: Unlock to change");
  }

  // ---------- Machine policy panel (CONTROLS § 5, § 9.4, § 10.2 item 8, S028) ----------
  // The policy is machine-wide (`~/.claude/loopster/policy.json`): its write route needs the token but
  // no platform, so a platform's old kit does not disable it. Old-kit platforms are shown "not bound".
  var P = { data: null, error: null, fetching: false, again: false, timer: null, v: {}, msg: null, busy: false };
  function fetchPolicy() {
    if (P.fetching) { P.again = true; return; }
    P.fetching = true; P.again = false;
    api("/api/policy").then(function (d) { P.data = d; P.error = null; }, function (e) { P.data = null; P.error = e.message; }).then(function () {
      P.fetching = false; renderControls();
      if (P.again) fetchPolicy();
    });
  }
  function schedulePolicy() { clearTimeout(P.timer); P.timer = setTimeout(fetchPolicy, 500); }
  function policyReason(key) {
    var rm = curMachine(), mo = rm && key ? window.LoopRemote.machineOnlyText(rm.name, key) : null;
    if (mo) return mo; // 4.12 S010d: remote_control and channel stay the machine's own
    if (readOnly()) return "Server is read-only";
    if (!P.data) return P.error ? "Policy unavailable: " + P.error : "Loading policy";
    if (!unlocked()) return "Unlock to change";
    if (key && scoped()) return permWhy({ policy: key });
    return null;
  }
  function policySet(label, changes, after) {
    if (P.busy) return;
    P.busy = true; P.msg = { text: label + "…", ok: true }; renderControls();
    post("/api/policy", { set: changes }).then(function (r) {
      P.busy = false;
      if (r.ok) {
        P.data = r.data; P.msg = { text: "✓ " + label, ok: true }; if (after) after();
        if (r.data && r.data.policy) setWarnPct(r.data.policy.warn_usage_pct); // no key = the default level
      }
      else P.msg = { text: "✗ " + label + " refused: " + errText(r), ok: false };
      renderControls();
    });
  }
  function policyOrder(d) { // listed ids in policy order, then the bound platforms not listed yet
    var prio = Array.isArray(d.policy && d.policy.priority) ? d.policy.priority.slice() : [];
    (d.platforms || []).forEach(function (pl) { if (pl.bound && prio.indexOf(pl.id) < 0) prio.push(pl.id); });
    return prio;
  }
  function policyNum(parent, id, label, value, hint) {
    var lb = el("label", "ctl-q-lbl"), inp = el("input", "ctl-q-num");
    inp.id = id; inp.type = "text"; inp.inputMode = "numeric"; inp.autocomplete = "off";
    inp.value = P.v[id] !== undefined ? P.v[id] : value;
    inp.addEventListener("input", function () { P.v[id] = inp.value; });
    lb.appendChild(el("span", "lbl", label)); lb.appendChild(inp);
    if (hint) lb.appendChild(el("span", "muted small", hint));
    parent.appendChild(lb); return inp;
  }
  function intOrNull(v) { v = String(v === undefined || v === null ? "" : v).trim(); return v === "" ? null : /^\d+$/.test(v) ? parseInt(v, 10) : NaN; }
  // The machine's plan-usage warning level (4.5 S009t), in ⚙ Settings › Warnings since 4.5 S009w: the policy key
  // warn_usage_pct, written through POST /api/policy like the rest of the machine policy.
  function renderWarnLevel(root) {
    var p = ctlPanel(root, "warn-level", "Usage warning level (this machine)", true), d = P.data;
    if (!d) { line(p, "muted", P.error ? "Machine policy unavailable: " + P.error : "Loading policy…"); return; }
    var pol = d.policy || {}, ro = readOnly();
    if (P.msg) line(p, "ctl-res " + (P.msg.ok ? "st-ok" : "st-bad"), P.msg.text).setAttribute("role", "status");
    // plan-usage warning level (4.5 S009t): one machine value for the logo's amber, the Usage rows and the Warnings
    var B = window.LoopBrand, dflt = B && B.WARN_PCT_DEFAULT ? B.WARN_PCT_DEFAULT : 90;
    var lvl = typeof pol.warn_usage_pct === "number" ? pol.warn_usage_pct : null, w5 = policyReason("warn_usage_pct");
    var lvlTip = "The plan-usage % at which the logo turns amber and the Warnings section warns; " + dflt + " by default. " +
      "One value for this machine: plan usage belongs to the account, not to one project. Projects still wait only at 100 %.";
    var f5 = el("form", "ctl-q-form ctl-inline"); f5.id = "pol-warn-form";
    var wu = policyNum(f5, "pol-warn", "Usage warning level %", String(lvl === null ? dflt : lvl),
      "50–99 · empty = default " + dflt + (lvl === null ? " (in use)" : ""));
    wu.disabled = !!w5;
    var tb = el("button", "view-tip-btn", "i"), tt = el("p", "view-tip muted", lvlTip);
    tb.type = "button"; tb.title = lvlTip; tt.hidden = true; tt.id = "pol-warn-tip";
    tb.setAttribute("aria-label", "About: Usage warning level"); tb.setAttribute("aria-expanded", "false"); tb.setAttribute("aria-controls", tt.id);
    tb.addEventListener("click", function () { tt.hidden = !tt.hidden; tb.setAttribute("aria-expanded", tt.hidden ? "false" : "true"); });
    f5.appendChild(tb);
    var b5 = el("button", "chip", "Apply"); b5.type = "submit"; b5.disabled = !!w5 || P.busy; if (w5) b5.title = w5;
    f5.appendChild(b5);
    f5.addEventListener("submit", function (ev) {
      ev.preventDefault(); if (w5 || P.busy) return;
      var n = intOrNull(wu.value);
      if (n !== null && (isNaN(n) || n < 50 || n > 99)) { P.msg = { text: "✗ The usage warning level must be a whole number 50–99", ok: false }; renderControls(); return; }
      policySet(n === null ? "Usage warning level back to " + dflt + "%" : "Usage warning level " + n + "%",
        { warn_usage_pct: n }, function () { delete P.v["pol-warn"]; });
    });
    if (ro) line(p, "card-line", "Usage warning level: " + (lvl === null ? dflt + "% (default)" : lvl + "%"));
    else { p.appendChild(f5); p.appendChild(tt); }
    if (w5 && !ro && w5 !== "Loading policy") line(p, "card-sub ctl-why-off", "Disabled: " + w5);
  }
  function renderPolicy(root) {
    var p = ctlPanel(root, "policy", "Machine policy", false), d = P.data;
    line(p, "muted small", "Applies to every project on this machine whose kit is 3.7 or newer, at its next attempt.");
    if (!d) { line(p, "muted", P.error ? "Machine policy unavailable: " + P.error : "Loading policy…"); return; }
    var pol = d.policy || {}, why = policyReason(), sl = d.slots || {};
    if (!d.valid) line(p, "ctl-err", "⚠ " + (d.error || "invalid policy file") + ". A change replaces the file.");
    if (d.path_is_default === false) line(p, "muted small", "Policy file: a test path (LOOPSTER_POLICY), not the machine default.");
    line(p, "card-line", sl.max ? "Machine slots: " + (sl.busy || 0) + " of " + sl.max + " busy" : "Machine slots: no limit (max active workers 0)");
    if (P.msg) line(p, "ctl-res " + (P.msg.ok ? "st-ok" : "st-bad"), P.msg.text).setAttribute("role", "status");
    var dis = !!why || P.busy, ro = readOnly(); // read-only: values as text lines, no form or button (§ 2.8)
    // a scoped token: each policy key needs its own permission (FEATURES § 13.4)
    var w1 = policyReason("max_active_workers"), w2 = policyReason("plan_guard"), w3 = policyReason("priority"), w4 = policyReason("channel");
    // max active workers
    var f1 = el("form", "ctl-q-form ctl-inline");
    var mw = policyNum(f1, "pol-maw", "Max active workers", String(pol.max_active_workers || 0), "0–32 · 0 = no limit");
    mw.disabled = !!w1;
    var b1 = el("button", "chip", "Apply"); b1.type = "submit"; b1.disabled = !!w1 || P.busy; if (w1) b1.title = w1;
    f1.appendChild(b1);
    f1.addEventListener("submit", function (ev) {
      ev.preventDefault(); if (w1 || P.busy) return;
      var n = intOrNull(mw.value);
      if (n !== null && (isNaN(n) || n > 32)) { P.msg = { text: "✗ Max active workers must be a whole number 0–32", ok: false }; renderControls(); return; }
      policySet("Max active workers " + (n || 0), { max_active_workers: n ? n : null }, function () { delete P.v["pol-maw"]; });
    });
    if (ro) line(p, "card-line", "Max active workers: " + (pol.max_active_workers || 0) + " (0 = no limit)"); else p.appendChild(f1);
    // machine plan guard
    var g = pol.plan_guard || {};
    var f2 = el("form", "ctl-q-form ctl-inline");
    var wk = policyNum(f2, "pol-wk", "Plan guard weekly %", String(g.weekly || 0), null);
    var fh = policyNum(f2, "pol-fh", "5-hour %", String(g.five_hour || 0), "0–100 · 0 = off · the stricter of machine and project wins");
    wk.disabled = fh.disabled = !!w2;
    var b2 = el("button", "chip", "Apply"); b2.type = "submit"; b2.disabled = !!w2 || P.busy; if (w2) b2.title = w2;
    f2.appendChild(b2);
    f2.addEventListener("submit", function (ev) {
      ev.preventDefault(); if (w2 || P.busy) return;
      var a = intOrNull(wk.value), b = intOrNull(fh.value);
      if ((a !== null && (isNaN(a) || a > 100)) || (b !== null && (isNaN(b) || b > 100))) {
        P.msg = { text: "✗ Plan guard thresholds must be whole numbers 0–100", ok: false }; renderControls(); return;
      }
      policySet("Machine plan guard " + (a || 0) + "% weekly, " + (b || 0) + "% 5-hour",
        { plan_guard: { weekly: a ? a : null, five_hour: b ? b : null } }, function () { delete P.v["pol-wk"]; delete P.v["pol-fh"]; });
    });
    if (ro) line(p, "card-line", "Plan guard: weekly " + (g.weekly || 0) + "% · 5-hour " + (g.five_hour || 0) + "% (0 = off)"); else p.appendChild(f2);
    // how much room stays free before more work starts (4.13, CAPACITY.md § 6)
    LD.capacityPolicy(pol).forEach(function (r) {
      if (ro) { line(p, "card-line", r.label + ": " + r.text); return; }
      var wc = policyReason(r.key), id = "pol-" + r.key, f = el("form", "ctl-q-form ctl-inline");
      var inp = policyNum(f, id, r.label + (r.unit ? " (" + r.unit.trim() + ")" : ""), r.value, r.lo + "–" + r.hi + " · empty = " + r.dflt);
      inp.inputMode = "decimal"; inp.disabled = !!wc;
      tipAdd(null, r.label, tipId(r.key), { into: f, why: wc, id: r.key });
      var b = el("button", "chip", "Apply"); b.type = "submit"; b.disabled = !!wc || P.busy; if (wc) b.title = wc;
      f.appendChild(b);
      f.addEventListener("submit", function (ev) {
        ev.preventDefault(); if (wc || P.busy) return;
        var n = LD.decimalIn(inp.value, r.lo, r.hi), set = {};
        if (n !== null && isNaN(n)) { P.msg = { text: "✗ " + r.label + " must be a number from " + r.lo + " to " + r.hi + " with at most one decimal", ok: false }; renderControls(); return; }
        set[r.key] = n;
        policySet(r.label + (n === null ? " back to the default" : " " + n + r.unit), set, function () { delete P.v[id]; });
      });
      p.appendChild(f);
    });
    // priority order
    p.appendChild(el("h4", "ctl-sub", "Priority (first waits least for a slot)"));
    var order = policyOrder(d), byId = {};
    (d.platforms || []).forEach(function (pl) { byId[pl.id] = pl; });
    var ol = el("ol", "ctl-prio");
    order.forEach(function (id, i) {
      var pl = byId[id], li = el("li", "ctl-q-row");
      li.appendChild(el("span", "lbl", pl ? pl.name : id));
      li.appendChild(el("span", "sub muted", " " + id + (pl ? " · kit " + (pl.kit_version || "?") : " · not found here")));
      var tags = [];
      if (pl && pl.rank === null) tags.push("not listed yet");
      if (pl && pl.holds_slot) tags.push("holds a slot");
      if (pl && pl.waiting) tags.push("waiting for a slot");
      tags.forEach(function (t) { li.appendChild(el("span", "badge", t)); });
      if (!ro) [["↑ Up", -1], ["↓ Down", 1]].forEach(function (m) {
        var j = i + m[1], b = el("button", "chip", m[0]); b.type = "button";
        b.setAttribute("aria-label", (m[1] < 0 ? "Move up " : "Move down ") + (pl ? pl.name : id));
        if (w3 || P.busy || j < 0 || j >= order.length) { b.disabled = true; if (w3) b.title = w3; }
        else b.addEventListener("click", function () {
          var o = order.slice(), x = o[i]; o[i] = o[j]; o[j] = x;
          policySet("Priority: " + (pl ? pl.name : id) + (m[1] < 0 ? " up" : " down"), { priority: o });
        });
        li.appendChild(b);
      });
      ol.appendChild(li);
    });
    if (!order.length) p.appendChild(el("p", "muted", "No project is bound by the policy."));
    else p.appendChild(ol);
    var old = (d.platforms || []).filter(function (pl) { return !pl.bound; });
    if (old.length) {
      var ul = el("ul", "ctl-prio-old");
      old.forEach(function (pl) {
        ul.appendChild(el("li", null, pl.name + " — not bound by policy (kit " + (pl.kit_version || "unknown") + ")"));
      });
      p.appendChild(ul);
    }
    renderChannelToggle(p, pol, !!w4 || P.busy, ro);
    if (why && !ro && why !== "Loading policy") line(p, "card-sub ctl-why-off", "Disabled: " + why);
    else if (!ro && (w1 || w2 || w3 || w4)) line(p, "card-sub ctl-why-off", "Partly disabled: " + [w1, w2, w3, w4].filter(function (x, i, a) { return x && a.indexOf(x) === i; }).join("; "));
    // policy log
    var lg = Array.isArray(d.log) ? d.log.slice(-5).reverse() : [];
    if (lg.length) {
      var det = el("details", "ctl-adv"); det.appendChild(el("summary", null, "Policy changes (last " + lg.length + ")"));
      grid(det, ["Time", "Key", "Old → new", "By"], lg.map(function (e) {
        return [at(e.t), String(e.key || ""), valueText(e.old) + " → " + valueText(e.new), (e.src || "") + " · " + (e.actor || "")];
      }), ["num", "", "ctl-val", ""]);
      p.appendChild(det);
    }
  }

  // The preview channel into terminal sessions (4.1 S040, FEATURES § 12.9): the machine policy key `channel`
  // (off|on, default off). The toggle appears only after token unlock and asks for confirmation; never via the hub.
  function renderChannelToggle(p, pol, dis, ro) {
    if (ro || !unlocked()) return;
    var on = pol.channel === "on", f = el("div", "ctl-inline ctl-channel");
    f.appendChild(el("span", "lbl", "Chat into terminal sessions (preview): " + (on ? "on" : "off")));
    var b = el("button", "chip", on ? "Turn off…" : "Turn on…"); b.type = "button"; b.id = "pol-channel";
    b.disabled = dis;
    b.addEventListener("click", function () {
      dialog(on ? "Turn off chat into terminal sessions?" : "Turn on chat into terminal sessions (preview)?", function (body) {
        body.appendChild(el("p", null, on
          ? "Terminal sessions stop getting chat messages, and every message still waiting for one is dropped."
          : "Claude Code sessions in a terminal that you started with the Loopster channel can then get messages " +
            "from the chat box and reply to it. The message reaches Claude as if you typed it. This is a preview " +
            "and applies to every project on this machine. Set the channel up with: loopster chat channel"));
      }, on ? "Turn off" : "Turn on", function () {
        policySet("Chat into terminal sessions " + (on ? "off" : "on"), { channel: on ? "off" : "on" }, function () {
          if (window.LoopChat) window.LoopChat.refresh();
        });
      });
    });
    f.appendChild(b);
    p.appendChild(f);
  }

  // ---------- Alerts (CONTROLS § 10.6, S028; 4.1 S057 pop-ups and sound) ----------
  // In-page list, optional desktop pop-ups and sounds from this page. Nothing leaves the machine: the
  // Notification API shows pop-ups locally, the Web Audio API makes the tones (no audio file); no request is
  // sent for an alert. Pure helpers (types, switches, quiet hours, repeat, detection) in alerts.js.
  var LA = window.LoopAlerts;
  var LS_ALERTS = "loopster.alerts", LS_ALERT_FIRED = "loopster.alertfired";
  var A = { list: [], seen: {}, recent: {}, cfg: null, start: Date.now() / 1000, lastPost: 0, wait: {}, audit: {}, msg: null,
    ctx: null, prevSnap: null, prevPid: null, logMemo: {} };
  function loadAlertCfg() { A.cfg = LA.parseCfg(load(LS_ALERTS)); }
  function saveAlertCfg() {
    store(LS_ALERTS, JSON.stringify(A.cfg)); renderAlertTop();
    var ns = $("notify-status"); if (ns) ns.textContent = LA.notifyStatus(A.cfg, notifyState(C.data)); // ⚙ Settings › Notifications
  }
  function alertLabel(type) { return LA.label(type); }
  function platName(pid) { var p = S.platforms.filter(function (x) { return x.id === pid; })[0]; return p ? (p.name || pid) : (pid || ""); }
  function quietNow() { return LA.inQuiet(A.cfg.quiet, LA.minuteOfDay(now(), S.tz)); }
  function claimAlert(key) { // one tab of this browser pops up and sounds an alert; the others only list it
    var map = null; try { map = JSON.parse(load(LS_ALERT_FIRED) || "null"); } catch (e) { map = null; }
    var r = LA.claim(map, key, Date.now(), 10 * 60 * 1000);
    if (r.ok) store(LS_ALERT_FIRED, JSON.stringify(r.map));
    return r.ok;
  }
  function addAlert(type, step, t, text) {
    if (!A.cfg) loadAlertCfg();
    var key = type + "|" + (step || "") + "|" + (t || 0), rk = type + "|" + (step || "");
    if (A.seen[key]) return;
    A.seen[key] = true;
    var tn = now();
    if (step && A.recent[rk] && tn - A.recent[rk] < 300) return; // the log and the snapshot saw the same event
    A.recent[rk] = tn;
    var ch = LA.channels(A.cfg, type, quietNow());
    if (!ch.list && !ch.popup && !ch.sound) return;
    var a = { type: type, step: step || null, t: t || tn, text: String(text || ""), plat: platName(S.pid), key: key,
      urgent: LA.isUrgent(type), ack: false, last: null, listed: ch.list };
    if (ch.list) { A.list.unshift(a); A.list = A.list.slice(0, 50); }
    if ((ch.popup || ch.sound) && claimAlert(key)) fireAlert(a, ch);
    renderAlertList();
  }
  function fireAlert(a, ch) {
    a.last = now();
    if (ch.popup && typeof Notification !== "undefined" && Notification.permission === "granted") {
      try { new Notification("Loopster: " + alertLabel(a.type), { body: (a.plat ? a.plat + " · " : "") + a.text, tag: a.key }); } catch (e) { /* not allowed here */ }
    }
    if (ch.sound) playTone(a.urgent);
  }
  // ---- sound: Web Audio tones; browsers start audio only after a click on the page ----
  function audioCtx(create) {
    if (A.ctx || !create) return A.ctx;
    var AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    try { A.ctx = new AC(); } catch (e) { A.ctx = null; }
    return A.ctx;
  }
  function audioReady() { return !!(A.ctx && A.ctx.state === "running"); }
  function unlockAudio() { // on any click or key press: create or resume the audio context
    if (!A.cfg || !LA.anySound(A.cfg) || audioReady()) return;
    var c = audioCtx(true);
    if (c && c.state !== "running" && typeof c.resume === "function") {
      try { var p = c.resume(); if (p && typeof p.then === "function") p.then(renderAlertTop, renderAlertTop); } catch (e) { /* stays blocked */ }
    }
    renderAlertTop();
  }
  function playTone(urgent) {
    var c = audioCtx(false);
    if (!c || c.state !== "running") { renderAlertTop(); return false; }
    var t = c.currentTime + 0.02, vol = Math.max(0, Math.min(1, A.cfg.volume)) * 0.3;
    LA.tone(urgent).forEach(function (s) {
      try {
        var o = c.createOscillator(), g = c.createGain();
        o.type = s.w; o.frequency.value = s.f;
        g.gain.setValueAtTime(0.0001, t);
        g.gain.linearRampToValueAtTime(vol, t + 0.01);
        g.gain.linearRampToValueAtTime(0.0001, t + s.d);
        o.connect(g); g.connect(c.destination);
        o.start(t); o.stop(t + s.d + 0.02);
      } catch (e) { /* this browser's audio refused the tone */ }
      t += s.d + 0.04;
    });
    return true;
  }
  document.addEventListener("pointerdown", unlockAudio, true);
  document.addEventListener("keydown", unlockAudio, true);
  // ---- top bar: mute button and the "Click to enable sound" chip ----
  function renderAlertTop() {
    var m = $("alert-mute"), s = $("alert-sound");
    if (!A.cfg) return;
    if (m) {
      m.textContent = A.cfg.mute ? "🔕" : "🔔";
      m.setAttribute("aria-pressed", A.cfg.mute ? "true" : "false");
      m.setAttribute("aria-label", A.cfg.mute ? "Alerts muted: unmute" : "Mute alert sounds and pop-ups");
      m.title = A.cfg.mute ? "Alerts muted (the list still fills): click to unmute" : "Mute alert sounds and pop-ups (the list still fills)";
      m.classList.toggle("on", A.cfg.mute);
    }
    if (s) s.hidden = !(LA.anySound(A.cfg) && !A.cfg.mute && !audioReady());
  }
  function toggleMute() { A.cfg.mute = !A.cfg.mute; saveAlertCfg(); renderControls(); }
  function initAlertTop() {
    var m = $("alert-mute"), s = $("alert-sound");
    if (m) m.addEventListener("click", toggleMute);
    if (s) s.addEventListener("click", function () { unlockAudio(); });
    renderAlertTop();
  }
  // ---- detection: log tail, snapshots, controls (waits, audit), the clock ----
  document.addEventListener("loopster:log", function (ev) {
    ((ev.detail && ev.detail.events) || []).forEach(function (e) {
      if (!e || !(e.t >= A.start - 120)) return; // live events only, never the backlog of an old log
      var memo = A.logMemo[S.pid] || (A.logMemo[S.pid] = {}); // "waiting on blocked" once per stretch
      var x = LA.logAlert(e, memo);
      if (x) addAlert(x.type, x.step, e.t, x.text);
    });
  });
  function alertsFromSnap(pid, snap) {
    if (A.prevPid === pid) LA.snapAlerts(A.prevSnap, snap).forEach(function (x) { addAlert(x.type, x.step, Math.floor(now()), x.text); });
    A.prevPid = pid; A.prevSnap = snap;
  }
  var HOLD_KINDS = { hold: 1, guard: 1, budget: 1, window: 1 };
  function alertsFromControls(pid, d) {
    var st = d.state || {};
    var w = st.runner_active ? waitInfo(st) : (st.hold ? { kind: "hold", reason: st.hold.reason || "paused by the owner", until: epochOf(st.hold.until) } : null);
    var kind = w && HOLD_KINDS[w.kind] ? w.kind : "";
    if (A.wait[pid] !== undefined && kind && kind !== A.wait[pid]) { // entering a hold, guard, budget or window wait
      addAlert("hold", kind, Math.floor(now()), (WAIT_KIND[kind] || kind) + (w.reason ? ": " + w.reason : "") + (w.until ? " · until " + at(w.until) : ""));
    }
    A.wait[pid] = kind;
    var aud = Array.isArray(d.audit) ? d.audit : [], last = A.audit[pid];
    aud.forEach(function (e) {
      if (!e || !num(e.t) || last === undefined || e.t <= last) return;
      if (e.src === "web" && Math.abs(e.t - A.lastPost) < 15) return; // most likely this tab's own change
      if (e.src === "runner") return;
      addAlert("owner_change", e.key || e.kind, e.t, (e.kind || "change") + (e.key ? " " + e.key : "") + " by " + (e.src || "?") + " · " + (e.actor || "?") + ": " + valueText(e.old) + " → " + valueText(e.new));
    });
    var mx = last === undefined ? 0 : last;
    aud.forEach(function (e) { if (e && num(e.t) && e.t > mx) mx = e.t; });
    A.audit[pid] = mx;
  }
  function tickAlerts(t) {
    var v = C.data && C.data.values && C.data.values.LOOPSTER_RELATIVE_CAP, k = parseFloat(v && v.value);
    if (!(k > 0)) k = 2;
    snapRunning().forEach(function (sc) { // every running step (one per worker in parallel mode)
      if (!sc || !sc.started || !sc.est_secs) return;
      var secs = (sc.prior_secs || 0) + Math.max(0, t - sc.started);
      if (secs > k * sc.est_secs) addAlert("over_time", sc.id, sc.started, "step " + sc.id + " has run " + mss(secs) + ", over " + k + " × its expected " + span(sc.est_secs));
    });
    if (!A.cfg || !A.cfg.repeat.on) return;
    var quiet = quietNow();
    A.list.forEach(function (a) { // urgent alerts sound again every N minutes until acknowledged
      if (!LA.repeatDue(a, t, A.cfg)) return;
      var ch = LA.channels(A.cfg, a.type, quiet);
      a.last = t;
      if (ch.popup || ch.sound) fireAlert(a, ch);
    });
  }
  function desktopToggle() {
    if (typeof Notification === "undefined") { A.msg = "This browser has no desktop notifications."; renderControls(); return; }
    if (A.cfg.desktop) { A.cfg.desktop = false; saveAlertCfg(); A.msg = "Desktop pop-ups off."; renderControls(); return; }
    var done = function (perm) {
      if (perm === "granted") { A.cfg.desktop = true; saveAlertCfg(); A.msg = "Desktop pop-ups on (while a tab of this page is open)."; }
      else A.msg = "The browser did not allow notifications (" + perm + "). Change it in the site settings.";
      renderControls();
    };
    try { // permission is asked here, on the owner's click only, never on load
      var pr = Notification.requestPermission(done);
      if (pr && typeof pr.then === "function") pr.then(done);
    } catch (e) { done("error"); }
  }
  function renderAlertList() {
    var box = $("alert-list"); if (!box) return;
    clear(box);
    var sum = $("alert-count"); if (sum) sum.textContent = A.list.length ? " (" + A.list.length + ")" : "";
    if (!A.list.length) { box.appendChild(el("p", "muted", "No alerts since this page was opened.")); return; }
    var ul = el("ul", "alert-ul");
    A.list.forEach(function (a) {
      var li = el("li", "alert-li alert-" + a.type + (a.urgent ? " alert-urgent" : ""));
      li.appendChild(el("span", "num muted", at(a.t) + " "));
      li.appendChild(el("span", "badge", alertLabel(a.type)));
      li.appendChild(el("span", null, " " + (a.plat ? a.plat + " · " : "") + a.text));
      if (a.urgent && A.cfg.repeat.on && !a.ack) {
        var ok = el("button", "chip alert-ack", "Acknowledge"); ok.type = "button";
        ok.title = "Stop repeating this alert";
        ok.addEventListener("click", function () { a.ack = true; renderAlertList(); });
        li.appendChild(document.createTextNode(" ")); li.appendChild(ok);
      }
      ul.appendChild(li);
    });
    box.appendChild(ul);
  }
  function alertCheck(parent, text, on, change) {
    var lb = el("label", "ctl-check"), c = el("input"); c.type = "checkbox"; c.checked = !!on;
    c.addEventListener("change", function () { change(c.checked); saveAlertCfg(); });
    lb.appendChild(c); lb.appendChild(document.createTextNode(" " + text)); parent.appendChild(lb);
    return c;
  }
  function renderAlerts(root) {
    if (!A.cfg) loadAlertCfg();
    var det = ctlPanel(root, "alerts", "Alerts", false);
    var cnt = el("span", null, A.list.length ? " (" + A.list.length + ")" : ""); cnt.id = "alert-count";
    det.firstChild.appendChild(cnt);
    line(det, "muted small", "Alerts come from this page while any tab of it is open and stay on this machine. Pop-ups and sounds are off until you turn them on; settings are kept in this browser.");
    var tb = el("table", "alert-grid"), th = el("tr");
    ["Event", "List", "Pop-up", "Sound"].forEach(function (h, i) {
      var c = el("th", null, h); c.scope = "col"; th.appendChild(c);
      if (!i) tipAdd(null, "Alert events", function () { return LTP && LTP.lookup("panel:alert-grid"); }, { into: c, id: "panel:alert-grid" });
    });
    var thead = el("thead"); thead.appendChild(th); tb.appendChild(thead);
    var tbody = el("tbody");
    LA.TYPES.forEach(function (t) {
      var tr = el("tr"), name = el("th", null, t[1] + (t[2] ? " ⚠" : "")); name.scope = "row";
      if (t[2]) name.title = "Urgent: its own tone; can repeat until acknowledged";
      tr.appendChild(name);
      ["list", "popup", "sound"].forEach(function (k) {
        var td = el("td"), c = el("input"); c.type = "checkbox"; c.checked = !!A.cfg.types[t[0]][k];
        c.setAttribute("aria-label", t[1] + ": " + (k === "popup" ? "pop-up" : k));
        c.dataset.alert = t[0] + ":" + k;
        c.addEventListener("change", function () { A.cfg.types[t[0]][k] = c.checked; saveAlertCfg(); });
        td.appendChild(c); tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
    tb.appendChild(tbody); det.appendChild(tb);
    var bar = el("div", "ctl-btns");
    var mute = el("button", "chip" + (A.cfg.mute ? " on" : ""), A.cfg.mute ? "🔕 Muted: unmute" : "🔔 Mute"); mute.type = "button";
    mute.setAttribute("aria-pressed", A.cfg.mute ? "true" : "false");
    mute.title = "Mute stops pop-ups and sounds; the list still fills";
    mute.addEventListener("click", toggleMute);
    var perm = typeof Notification === "undefined" ? "unsupported" : Notification.permission;
    var dn = el("button", "chip" + (A.cfg.desktop ? " on" : ""), A.cfg.desktop ? "Disable desktop pop-ups" : "Enable desktop pop-ups"); dn.type = "button";
    if (perm === "unsupported") { dn.disabled = true; dn.title = "This browser has no desktop notifications"; }
    else dn.addEventListener("click", desktopToggle);
    var cl = el("button", "chip", "Clear"); cl.type = "button";
    cl.addEventListener("click", function () { A.list = []; renderAlertList(); });
    bar.appendChild(mute); bar.appendChild(dn); bar.appendChild(cl); det.appendChild(bar);
    // sound: volume and test tones
    var sb = el("div", "ctl-btns alert-sound-row"), vl = el("label", "ctl-check"), vol = el("input");
    vol.type = "range"; vol.min = "0"; vol.max = "100"; vol.step = "5"; vol.value = String(Math.round(A.cfg.volume * 100)); vol.id = "alert-volume";
    vol.addEventListener("change", function () { A.cfg.volume = (parseInt(vol.value, 10) || 0) / 100; saveAlertCfg(); });
    vl.appendChild(document.createTextNode("Volume ")); vl.appendChild(vol); sb.appendChild(vl);
    [["Test", false], ["Test urgent", true]].forEach(function (b) {
      var x = el("button", "chip", b[0]); x.type = "button";
      x.addEventListener("click", function () {
        var c = audioCtx(true), go = function () { A.msg = playTone(b[1]) ? null : "The browser has not started sound yet: click the page once and try again."; renderAlertTop(); };
        if (c && c.state !== "running" && typeof c.resume === "function") { try { c.resume().then(go, go); } catch (e) { go(); } } else go();
      });
      sb.appendChild(x);
    });
    det.appendChild(sb);
    // quiet hours and urgent repeat
    var qf = el("fieldset", "ctl-checks"); qf.appendChild(el("legend", "lbl", "Quiet hours (no sound or pop-up; the list still fills)"));
    alertCheck(qf, "On", A.cfg.quiet.on, function (v) { A.cfg.quiet.on = v; });
    ["from", "to"].forEach(function (k) {
      var lb = el("label", "ctl-check"), x = el("input"); x.type = "time"; x.value = A.cfg.quiet[k]; x.id = "alert-quiet-" + k;
      x.addEventListener("change", function () { if (/^\d\d:\d\d$/.test(x.value)) { A.cfg.quiet[k] = x.value; saveAlertCfg(); } });
      lb.appendChild(document.createTextNode(k === "from" ? " from " : " to ")); lb.appendChild(x); qf.appendChild(lb);
    });
    line(qf, "muted small", "In the page time zone (" + tzLabel(S.tz) + "); a window such as 22:00–07:00 runs across midnight.");
    det.appendChild(qf);
    var rf = el("fieldset", "ctl-checks"); rf.appendChild(el("legend", "lbl", "Repeat urgent alerts"));
    alertCheck(rf, "Repeat until acknowledged, every", A.cfg.repeat.on, function (v) { A.cfg.repeat.on = v; renderAlertList(); });
    var rm = el("input"); rm.type = "number"; rm.min = String(LA.REPEAT_MIN); rm.max = String(LA.REPEAT_MAX); rm.value = String(A.cfg.repeat.mins);
    rm.className = "num alert-mins"; rm.setAttribute("aria-label", "Repeat every N minutes");
    rm.addEventListener("change", function () { A.cfg.repeat = LA.parseCfg({ repeat: { on: A.cfg.repeat.on, mins: parseInt(rm.value, 10) } }).repeat; rm.value = String(A.cfg.repeat.mins); saveAlertCfg(); });
    rf.appendChild(rm); rf.appendChild(document.createTextNode(" minutes"));
    det.appendChild(rf);
    line(det, "card-sub muted", "Desktop pop-ups: " + (A.cfg.desktop ? "on" : "off") + " · browser permission: " + perm +
      " · sound: " + (audioReady() ? "ready" : LA.anySound(A.cfg) ? "waiting for a click on the page" : "off") + (A.cfg.mute ? " · muted" : "") + (quietNow() ? " · quiet hours now" : ""));
    if (A.msg) line(det, "ctl-res", A.msg).setAttribute("role", "status");
    var box = el("div", "alert-box"); box.id = "alert-list"; box.setAttribute("aria-live", "polite");
    det.appendChild(box);
    renderAlertList();
  }

  // ---------- Controls drawer (3.9, DRAWER §§ 2–4) ----------
  // Open state and width per viewer in localStorage "loopster.drawer"; #controls[=panel] deep link; open once
  // after an unlock; docked (non-modal) ≥ 1200 px, overlay (page inert, focus trapped) below.
  var LS_DRAWER = "loopster.drawer";
  var DW = { open: false, mode: "docked", w: 460, ready: false, openAfterUnlock: false, lastFocus: null, panel: null, panelFocus: false, drag: false };
  var LD = window.LoopDrawer || { BREAK: 1200, W_DEF: 460, drawerMode: function (w) { return w >= 1200 ? "docked" : "overlay"; },
    clampWidth: function () { return 460; }, parseState: function () { return { open: false, w: 460 }; },
    serializeState: function (o) { return JSON.stringify({ open: !!o.open, w: 460 }); },
    parseHash: function () { return { controls: false, panel: null }; }, stripControlsHash: function (h) { return h; },
    badgeCount: function () { return 0; } };
  function drawerSave() { store(LS_DRAWER, LD.serializeState({ open: DW.open, w: DW.w })); }
  function pageParts() { return Array.prototype.slice.call(document.querySelectorAll("body > nav.lp, body > header.top, body > main, body > footer")); }
  function drawerWidth() { // CSSOM custom properties only (§ 3.5)
    var de = document.documentElement, eff = DW.mode === "docked" ? LD.clampWidth(DW.w, window.innerWidth) : DW.w;
    de.style.setProperty("--drawer-w", DW.w + "px");
    de.style.setProperty("--drawer-w-eff", eff + "px");
    var h = document.querySelector("#ctl-drawer .drawer-handle"); if (h) h.setAttribute("aria-valuenow", String(DW.w));
  }
  function applyDrawer() {
    var dr = $("ctl-drawer"), bd = $("ctl-backdrop"), btn = $("ctl-open"), b = document.body;
    if (!dr) return;
    DW.mode = LD.drawerMode(window.innerWidth);
    var ov = DW.open && DW.mode === "overlay";
    dr.classList.toggle("open", DW.open);
    b.classList.toggle("drawer-docked", DW.open && DW.mode === "docked");
    b.classList.toggle("drawer-overlay", ov);
    if (bd) bd.hidden = !ov;
    if (btn) btn.setAttribute("aria-expanded", DW.open ? "true" : "false");
    if (ov) { dr.setAttribute("role", "dialog"); dr.setAttribute("aria-modal", "true"); }
    else { dr.removeAttribute("role"); dr.removeAttribute("aria-modal"); }
    pageParts().forEach(function (n) { n.inert = ov; if (ov) n.setAttribute("inert", ""); else n.removeAttribute("inert"); });
    drawerWidth();
  }
  function typing() {
    var a = document.activeElement;
    return !!(a && (a.tagName === "INPUT" || a.tagName === "TEXTAREA" || a.tagName === "SELECT"));
  }
  function setCtlOpen(id) { // the panel is expanded on its next render too (same map as ctlPanel's toggle)
    var m = {}; try { m = JSON.parse(load(LS_CTLOPEN) || "{}") || {}; } catch (e) { m = {}; }
    m[id] = true; store(LS_CTLOPEN, JSON.stringify(m));
  }
  function showPanel(id, focus) { // expand a drawer panel, scroll it into view inside the body, focus its summary
    var p = $("ctl-p-" + id), body = $("ctl-drawer-body");
    DW.panel = null;
    if (!p) return;
    p.open = true;
    if (body) body.scrollTop = Math.max(0, p.offsetTop - body.offsetTop - 4);
    var sm = p.querySelector("summary"); if (focus && sm) sm.focus();
  }
  // Which panel acts on a step picked in the tree (§ 2.12).
  function panelFor(sp) {
    if (!sp) return null;
    if (sp.state === "running") return "runner";
    if (sp.state === "pending" || sp.state === "deferred") return overrideOf(sp.program, sp.step) ||
      ((((C.data && C.data.tests_overrides) || {})[sp.program]) || {})[sp.step] ? "overrides" : "tasks";
    if (sp.state === "done") return "history";
    return null;
  }
  // opts.soft: auto-open (stored state, deep link at load, unlock) does not take focus from a field in docked mode.
  function openDrawer(panel, opts) {
    opts = opts || {};
    if (panel && openSettingsAt(panel)) return;
    if (!DW.open) {
      if (window.LoopPanel) window.LoopPanel.closeDrawer(); // the off-canvas Sections panel never sits under the drawer
      DW.lastFocus = document.activeElement;
      DW.open = true; applyDrawer(); drawerSave();
    }
    var focus = !(opts.soft && DW.mode === "docked" && (typing() || opts.load));
    if (panel) {
      setCtlOpen(panel);
      if ($("ctl-p-" + panel)) showPanel(panel, focus);
      else { DW.panel = panel; DW.panelFocus = focus; } // controls not loaded yet: renderControls finishes it
      if ($("ctl-p-" + panel) || !focus) return;
    }
    if (focus) { var c = $("ctl-close"); if (c) c.focus(); }
  }
  // A panel that moved into ⚙ Settings (4.5 S009w, e.g. History for a finished step picked in the tree): open
  // its tab and show the panel there. false = it is a drawer panel (or its tab is not built yet).
  function openSettingsAt(panel) {
    var LV = window.LoopView, tab = LD.panelPlace ? LD.panelPlace(panel) : null;
    if (!tab || tab === "drawer" || !LV || !LV.openSettings || (LV.BUILT_TABS || []).indexOf(tab) < 0) return false;
    LV.openSettings(tab);
    var p = $("ctl-p-" + panel);
    if (p) { p.open = true; if (p.scrollIntoView) p.scrollIntoView({ block: "nearest" }); }
    return true;
  }
  function closeDrawer() {
    if (!DW.open) return;
    DW.open = false; DW.panel = null; applyDrawer(); drawerSave();
    var h = location.hash || "", rest = LD.stripControlsHash(h);
    if (rest !== h) { try { history.replaceState(null, "", location.pathname + location.search + rest); } catch (e) { /* keep the hash */ } }
    var lf = DW.lastFocus, dr = $("ctl-drawer");
    if (lf && lf !== document.body && document.contains(lf) && !(dr && dr.contains(lf)) && !(lf.closest && lf.closest("[inert]"))) lf.focus();
    else { var btn = $("ctl-open"); if (btn) btn.focus(); }
    DW.lastFocus = null;
  }
  function focusables(root) {
    return Array.prototype.filter.call(root.querySelectorAll("a[href], button, input, select, textarea, summary, [tabindex]"), function (n) {
      return !n.disabled && n.tabIndex >= 0 && n.getClientRects().length > 0;
    });
  }
  function setWidth(w, save) { DW.w = LD.clampWidth(w); drawerWidth(); if (save) drawerSave(); }
  function initResize(h) {
    h.addEventListener("pointerdown", function (e) {
      if (e.button !== 0) return;
      DW.drag = true; document.body.classList.add("drawer-resizing");
      try { h.setPointerCapture(e.pointerId); } catch (x) { /* old browser */ }
      e.preventDefault();
    });
    h.addEventListener("pointermove", function (e) { if (DW.drag) setWidth(window.innerWidth - e.clientX, false); });
    function end() { if (!DW.drag) return; DW.drag = false; document.body.classList.remove("drawer-resizing"); drawerSave(); }
    h.addEventListener("pointerup", end); h.addEventListener("pointercancel", end); h.addEventListener("lostpointercapture", end);
    h.addEventListener("keydown", function (e) { // the drawer is on the right: ArrowLeft widens
      var w = { ArrowLeft: DW.w + 20, ArrowRight: DW.w - 20, Home: LD.W_MAX || 720, End: LD.W_MIN || 360 }[e.key];
      if (w === undefined) return;
      e.preventDefault(); setWidth(w, true);
    });
  }
  function initDrawer() {
    var btn = $("ctl-open"), c = $("ctl-close"), bd = $("ctl-backdrop"), dr = $("ctl-drawer");
    if (!dr) return;
    var st = LD.parseState(load(LS_DRAWER)), hs = LD.parseHash(location.hash);
    // a panel that moved into ⚙ Settings opens its tab there, not the drawer (OWNER-UX § 6k.4 3; view.js routes it)
    function movedToSettings(h) { var LV = window.LoopView; return !!(LV && LV.settingsHash && LV.settingsHash(h).moved); }
    if (movedToSettings(location.hash)) hs.controls = false;
    DW.w = st.w;
    if (btn) btn.addEventListener("click", function () { if (DW.open) closeDrawer(); else openDrawer(); });
    if (c) c.addEventListener("click", closeDrawer);
    if (bd) bd.addEventListener("click", closeDrawer);
    document.addEventListener("keydown", function (e) {
      if (e.key !== "Escape" || !DW.open || e.defaultPrevented) return;
      var dl = $("ctl-dialog"); if (dl && dl.open) return;
      closeDrawer();
    });
    dr.addEventListener("keydown", function (e) { // overlay: Tab and Shift+Tab wrap inside the drawer
      if (e.key !== "Tab" || !DW.open || DW.mode !== "overlay") return;
      var f = focusables(dr); if (!f.length) return;
      var first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    });
    var h = dr.querySelector(".drawer-handle"); if (h) initResize(h);
    window.addEventListener("resize", function () { if (DW.open) applyDrawer(); });
    window.addEventListener("hashchange", function () {
      var x = LD.parseHash(location.hash); if (x.controls && !movedToSettings(location.hash)) openDrawer(x.panel);
    });
    DW.ready = true;
    applyDrawer();
    var unl = DW.openAfterUnlock && unlocked(); DW.openAfterUnlock = false;
    if (hs.controls || unl || st.open) openDrawer(hs.panel, { soft: true, load: true });
  }

  function initDialogs() { // 4.4 S008: the Logs button, the address following the dialog, links opened by hash
    var D = window.LoopCardDialog;
    if (!D) return;
    D.onNav(function (o) { dlgSync(); if (o && o.key === "logs") logBadge(); hostPark(); if (window.LoopPanel) window.LoopPanel.dialogChanged(); });
    window.addEventListener("hashchange", function () {
      if (window.LoopFilters && window.LoopFilters.fromHash(location.hash, "tree")) { fltLink("tree", location.hash); renderTree(); }
      dlgOpenFrom(location.hash);
    });
    dlgFromHash();
  }

  // ---------- warnings: the left panel's Warnings section (OWNER-UX § 6k.2, 4.5 S009l; warnlist.js) ----------
  // GET /api/warnings (every project, the account and the machine; with the token A3–A5 rows too) is fetched at
  // start, when the snapshot's or a platforms row's warnings.sig changes, on a token change, and every 60 s while
  // the dialog or pin is open. R4 (page older than the server) is built here from /api/config and stale.js.
  var WN = { data: null, err: null, seq: 0, busy: false, again: false, key: null, cfgAt: 0, pageVer: null, srvVer: null,
    r4sig: null, r4since: null, pending: null };
  function wnL() { return window.LoopWarnings; }
  function wnSeen() { var W = wnL(); return W ? W.parseSeen(load(W.SEEN_KEY)) : {}; }
  function wnSeenSave(seen) { var W = wnL(); if (W) store(W.SEEN_KEY, W.serializeSeen(seen)); }
  function wnR4() {
    var W = wnL(); if (!W) return null;
    var v = SW ? SW.view() : { state: "live", age: null };
    var r = W.pageWarning({ pageVersion: WN.pageVer, serverVersion: WN.srvVer, watchdog: S.conn === "off" ? "live" : v.state, age: v.age });
    var sig = r ? r.sig : null;
    if (sig !== WN.r4sig) { WN.r4sig = sig; WN.r4since = sig ? Math.round(now()) : null; }
    if (r) r.since = WN.r4since;
    return r;
  }
  function wnList() {
    var list = (WN.data && Array.isArray(WN.data.warnings) ? WN.data.warnings : []).slice(), r4 = wnR4();
    if (r4) list.push(r4);
    return list;
  }
  function wnBadge() { var W = wnL(); return W ? W.badge(wnList(), wnSeen()) : { n: 0, tone: null, text: "", label: "" }; }
  function wnOpen() {
    var D = window.LoopCardDialog, LP = window.LoopPanel;
    return !!((D && D.key() === "warnings") || (LP && LP.pins().indexOf("warnings") >= 0));
  }
  function wnFetch() {
    if (WN.busy) { WN.again = true; return; }
    WN.busy = true; var seq = ++WN.seq, t = tokenGet(), h = { "Accept": "application/json" };
    if (t) h["X-Loop-Token"] = t;
    fetch("/api/warnings", { headers: h, credentials: "same-origin" }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    }).then(function (d) {
      if (seq !== WN.seq) return;
      WN.data = d && typeof d === "object" ? d : null; WN.err = null;
      var part = !!(WN.data && WN.data.loading); // the server is still working them out (4.11 S006): not the whole list
      var W = wnL(); if (W && !part) wnSeenSave(W.pruneSeen(wnSeen(), wnList())); // ids that are gone leave the seen set
      if (part) setTimeout(wnFetch, 2000);
    }).catch(function (e) { if (seq === WN.seq) WN.err = e.message || "network error"; }).then(function () {
      WN.busy = false; renderWarnings();
      if (WN.again) { WN.again = false; wnFetch(); }
    });
    if (Date.now() - WN.cfgAt > 55000) { // R4: the server's version now (the page's own is the first answer)
      WN.cfgAt = Date.now();
      api("/api/config").then(function (cfg) {
        if (!cfg || !cfg.version) return;
        if (!WN.pageVer) WN.pageVer = String(cfg.version);
        WN.srvVer = String(cfg.version); renderWarnings();
      }).catch(function () {});
    }
  }
  function wnSigs() { // the warnings signatures the page has seen: a change refetches the list
    var parts = [S.snap && S.snap.warnings ? S.snap.warnings.sig : ""];
    (S.platforms || []).forEach(function (p) { if (p.warnings) parts.push(p.id + "=" + p.warnings.sig); });
    return parts.join("|");
  }
  function wnCheck() { var k = wnSigs(); if (k !== WN.key) { WN.key = k; wnFetch(); } }
  function warningsSpec() {
    var D = window.LoopCardDialog; if (!D) return null;
    return { key: "warnings", dlg: function () { return fltDlg("warnings", { dlg: "warnings" }); },
      title: function () { return D.title("Warnings"); },
      stamp: function () { return D.asOf(WN.data && num(WN.data.generated) ? WN.data.generated : now(), function (t) { return at(t, true); }); },
      render: function (body) { renderWarnings(body); },
      refocus: function () { return lpBtn("warnings"); } };
  }
  function openWarnings() { var o = warningsSpec(); if (o) { window.LoopCardDialog.open(o); wnFetch(); } }
  function renderWarnings(root) {
    var W = wnL(); if (!W) return;
    if (!root) {
      var D = window.LoopCardDialog;
      if (D && D.key() === "warnings") D.refresh();
      if (window.LoopPanel) window.LoopPanel.refresh("warnings");
      syncSections(); // the badge
      return;
    }
    W.render(document, root, { list: wnList(), seen: wnSeen(), filters: fltGet("warnings"), selected: S.pid, now: now(),
      fmtFull: function (t) { return at(t, true); }, idPrefix: "wn", error: WN.err, loading: !WN.data || WN.data.loading === true,
      onFilter: function (f) { FLT.warnings = f; fltSave("warnings"); renderWarnings(); },
      onSeen: function (w) {
        wnSeenSave(W.markSeen(wnSeen(), w));
        if (w.kind === "R3" && w.project && wnCan("queue.seen")) // the server's seen mark too (R3 goes away at once)
          // "local": this machine's warning, whatever machine is selected
          post("/api/owner-queue/seen", { h: w.project.h || "local", p: w.project.id }).then(function () { wnFetch(); });
        renderWarnings();
      },
      onUnsee: function (id) { wnSeenSave(W.unsee(wnSeen(), id)); renderWarnings(); },
      onLink: wnGo });
  }
  function wnCan(perm) {
    if (!unlocked() || readOnly()) return false;
    return !scoped() || (Array.isArray(TK.me.perms) && TK.me.perms.indexOf(perm) >= 0);
  }
  // a link of a warning card; a link into another project selects that project first and finishes once its tree is in
  function wnGo(l, w, btn) {
    var pid = w.project && w.project.id ? w.project.id : null, D = window.LoopCardDialog;
    if (l.kind === "usage") { cdlOpen("usage"); return; }
    if (l.kind === "hub") { window.location.href = "/hub"; return; }
    if (l.kind === "controls" && !pid) { openDrawer(l.section || null); return; }
    if (pid && pid !== S.pid) {
      if (D && D.isOpen()) D.close();
      WN.pending = l.kind === "monitor" ? null : { pid: pid, l: l };
      var sel = $("platform"); if (sel) sel.value = pid;
      selectPlatform(pid);
      return;
    }
    wnRun(l, btn);
  }
  function wnRun(l, btn) {
    var D = window.LoopCardDialog;
    if (l.kind === "step") {
      var sp = l.step ? stepSpec(l.step) : null;
      if (sp) pickStep(sp, btn || null, l.tab || null); else notice("Step " + (l.step || "") + " is not in this project's active program.");
    } else if (l.kind === "brief") {
      var p = ((S.tree && S.tree.programs) || []).filter(function (x) { return x.state === "active"; })[0];
      if (p) openBrief(p);
    } else if (l.kind === "owner_queue") { openLogs(); }
    else if (l.kind === "controls") { if (D && D.isOpen()) D.close(); openDrawer(l.section || null); }
    else if (l.kind === "monitor") { if (D && D.isOpen()) D.close(); renderMonitor(); var m = $("mon-slot"); if (m) m.scrollIntoView({ block: "nearest" }); }
    else if (l.kind === "editor") { // the running program opens in the editor; a queued one is edited from the drawer's queue
      var ap = ((S.tree && S.tree.programs) || []).filter(function (x) { return x.state === "active"; })[0];
      if (D && D.isOpen()) D.close();
      if (ap && ap.slug === l.program) openEditor("running"); else openDrawer(null);
    }
  }
  function wnPending() { // the selected project's tree is in: finish a link that switched project
    var x = WN.pending; if (!x || x.pid !== S.pid || !S.tree) return;
    WN.pending = null; wnRun(x.l, null);
  }
  // ---------- the left panel and pins (OWNER-UX § 6k, 4.4 S011–S012; panel.js) ----------
  // Sections: id, label, icon, tip, live badge and the dialog object (spec) whose render also fills the pinned section.
  // Nothing below the Charts panel shows unless pinned (4.4 S012): the step tree, Problems, Projects and Chat wait in
  // #parked; each Details card is a section of its own (its tile stays parked as the dialog's source).
  var DET_SECTIONS = [ // Details card → [label, icon]; listed while the Details panel has the card
    ["build", "Build", "🏗"], ["done", "Done steps: time", "⏱"], ["rungs", "Done by model · effort", "🧮"],
    ["providers", "Providers", "🏢"], ["models", "Models", "🤖"], ["people", "People", "👤"],
    ["avg", "Average step time", "⌛"], ["donesteps", "Done steps", "📋"], ["current", "Current step figures", "🔎"],
    ["remaining", "Remaining work", "⏳"], ["remrungs", "Remaining by model · effort", "🧩"], ["tokens", "Tokens", "🪙"],
    ["quality", "Quality", "🎯"], ["trial", "Trial arms", "⚖"]];
  function panelSections() {
    var LP = window.LoopPanel, list = [];
    var add = function (id, label, icon, tip, spec, more) {
      var o = { id: id, label: label, icon: icon, tip: tip, spec: spec };
      Object.keys(more || {}).forEach(function (k) { o[k] = more[k]; });
      list.push(o);
    };
    add("steps", "Steps", "🌳", "Steps: phases, topics and steps with their live counters and the filter bar",
      function () { return hostSpec("steps", "tree", "Steps"); },
      { badge: function () { return snapRunning().length; }, badgeLabel: function (n) { return n + " running"; } });
    add(LP.CURRENT_STEP, "Current step", "▶", "Current step: the Step details of whichever step is running; pinned, it follows the next step",
      function () { return stepPinSpec(LP.CURRENT_STEP); });
    add("finished", "Finished steps", "✔", "Finished steps: every step that has finished, with filters", finishedSpec,
      { badge: function () { return S.tree ? finishedCount(S.tree) : null; }, badgeLabel: function (n) { return n + " finished"; } });
    add("logs", "Logs", "📜", "Logs: Loopster's events, live; the badge counts new problems since you last looked", logsSpec,
      { badge: function () { return logNew(); }, badgeId: "logs-badge",
        badgeLabel: function (n) { return n + " new problem" + (n === 1 ? "" : "s") + " since you last looked"; } });
    if (window.LoopWarnings) add("warnings", "Warnings", "⚑", window.LoopWarnings.TIP, warningsSpec,
      { badge: function () { return wnBadge().n || null; }, badgeTone: function () { return wnBadge().tone; },
        badgeLabel: function () { return wnBadge().label; } });
    add("problems", "Problems", "⚠", "Problems: what holds Loopster up now (waits, blocked or parked steps, gates, faults) and what you can do",
      function () { return hostSpec("problems", "problems", "Problems", function (body, n) { if (n.hidden) note(body, "No problems now."); }); },
      { badge: function () { return S.pid && pbSnap() ? pbItems().length : null; }, badgeLabel: function (n) { return n + " problem" + (n === 1 ? "" : "s"); } });
    DET_SECTIONS.forEach(function (d) {
      if (!document.querySelector('#details [data-card="det-' + d[0] + '"]')) return;
      add("det-" + d[0], d[1], d[2], d[1] + ": the Details card with its full tables", function () { return cdlSpec("det-" + d[0]); });
    });
    if (document.querySelector('#cards [data-card="usage"]'))
      add("usage", "Usage", "📶", "Usage: the plan's usage windows, their resets and the guard thresholds", function () { return cdlSpec("usage"); });
    add("projects", "Projects", "🗂", "Projects: every project this dashboard reads; pick one to show it",
      function () { return hostSpec("projects", "projects", "Projects"); });
    add("chat", "Chat", "💬", "Chat: messages to and from Loopster's sessions (needs the write token)",
      function () { return hostSpec("chat", "chat", "Chat"); });
    add("docs", "Docs", "📖", "Docs: where the guides are", docsSpec);
    if (DM.has) add("deps", "Dependency map", "🕸", "Dependency map: which steps wait for which (opens its own dialog; it has no pin)", null,
      { open: function (opener) { openDepMap(null, null, opener); } });
    LP.stepPins(LP.pins()).forEach(function (id) { // pinned Steps get a button of their own
      if (id === LP.CURRENT_STEP) return;
      var q = LP.parseStepPin(id);
      add(id, "Step " + q.step, "📍", "Step " + q.step + " (" + q.program_key + "): pinned, it follows this step",
        function () { return stepPinSpec(id); });
    });
    return list;
  }
  function syncSections() { if (window.LoopPanel) window.LoopPanel.setSections(panelSections()); }
  function docsSpec() { // until the docs viewer (OWNER-UX § 6g) is built: where the guides are
    var D = window.LoopCardDialog; if (!D) return null;
    return { key: "docs", title: function () { return D.title("Docs"); },
      render: function (body) {
        body.appendChild(el("p", null, "The guides will open inside this dashboard in a later version."));
        body.appendChild(el("p", null, "Until then they are in the docs folder of the Loopster download. Good places to start:"));
        var ul = el("ul");
        [["web-dashboard.md", "this dashboard: sections, dialogs, pins and the Controls drawer"],
         ["concepts.md", "the words used here: project, phase, topic, step, model · effort"],
         ["troubleshooting.md", "what to do when something goes wrong"]].forEach(function (x) {
          var li = el("li"); li.appendChild(el("code", null, x[0])); li.appendChild(el("span", null, " — " + x[1])); ul.appendChild(li);
        });
        body.appendChild(ul);
      } };
  }
  function initPanel() {
    var LP = window.LoopPanel, D = window.LoopCardDialog; if (!LP || !D) return;
    LP.setSections(panelSections());
    D.onPin(function (o) { stepPinFromDialog(o); LP.pin(o); if (o.key === "logs") logBadge(); });
    LP.mount({ resolve: function (id) { return cdlIsCard(id) ? cdlSpec(id) : LP.parseStepPin(id) ? stepPinSpec(id) : null; },
      onChange: function () { hostPark(); syncSections(); } });
    syncSections(); // the pins from the address or this browser add their Step buttons
  }

  // ---------- start ----------
  function start() {
    initTz();
    var lastClock = window.LoopView && window.LoopView.clock ? window.LoopView.clock() : "24";
    window.addEventListener("loopster:view", function () { // View menu: a clock change rewrites every time on the page
      var c = window.LoopView && window.LoopView.clock ? window.LoopView.clock() : "24";
      if (c !== lastClock) { lastClock = c; rerenderTz(); }
      renderLogo(); // the logo's Show on switches
    });
    initHubLink();
    $("charts").classList.add("g-charts");
    initDialogs(); initPanel();
    loadChips(); applyChips(); renderChips();
    readHashToken(); if (unlocked() && !TK.me) loadMe(); renderLock(); renderControls(); initDrawer();
    loadAlertCfg(); initAlertTop(); fetchPolicy();
    if (window.LoopChat) window.LoopChat.attach({ pid: function () { return S.pid; }, token: tokenGet, post: post, readOnly: readOnly,
      running: function () { var p = (S.platforms || []).filter(function (x) { return x.id === S.pid; })[0]; return !!(p && p.runner_active); },
      when: function (ts) { return at(ts); }, remote: curMachine, get: tokenFetch });
    $("platform").addEventListener("change", function () { selectPlatform($("platform").value); });
    renderCards();
    api("/api/platforms").then(setPlatforms).catch(function (e) { notice(e.message); setConn("lost"); });
    $("stale-reload").addEventListener("click", function () { window.location.reload(); });
    document.addEventListener("visibilitychange", function () { if (document.visibilityState === "visible") { tick(); reconnectNow(); } }); // counters catch up at once
    window.addEventListener("online", reconnectNow);
    setInterval(tick, 1000);
    setInterval(renderBanner, 30000); // the banner's ages
    setInterval(refreshPlatformsQuiet, 20000); // the logo state of the other loops (§ 6c)
    document.addEventListener("loopster:token", function () { renderMonitor(); renderProjects(); }); // § 6c.2 D switches
    document.addEventListener("loopster:token", function () { wnFetch(); }); // A3–A5 rows come and go with the token
    setInterval(function () { if (wnOpen() && document.visibilityState !== "hidden") wnFetch(); else renderWarnings(); }, 60000); // § 6k.2
  }
  window.LoopWeb = { state: S, el: el, clear: clear, at: at, span: span, clock: clock, tok: tok, pct: pct, rungText: rungText, paceWord: paceWord,
    chips: chipOn, renderTree: renderTree, controls: C, post: post, ctlReason: ctlReason, renderControls: renderControls,
    tokenFetch: tokenFetch, unlocked: unlocked, now: now,
    machineProjects: function () { return window.LoopRemote ? machineProjects() : S.platforms || []; } }; // 4.5 S009f: live.js (the Live screen) reads with the token
  if (window.LoopLive && window.LoopLive.mount) window.LoopLive.mount(window.LoopWeb);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
