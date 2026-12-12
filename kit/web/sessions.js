/* Accounts and sessions view (4.1 S030, FEATURES §§ 12.1-12.4): a card per Claude account (plan usage for the
   5-hour and weekly windows with reset times, or "not available") with its Claude Code sessions (state, status,
   waiting for, folder or project, started, last event). Interactive sessions and Loopster workers are view-only.
   Page /sessions reads GET /api/accounts and GET /api/sessions only; the hub page (hub.js) renders a host's dump
   keys `accounts` and `sessions` with the same cards. Strings from claude and from remote hosts are untrusted:
   textContent only; the one link is to this server's own dashboard for a checked platform id.
   Plain script, no library, no build step. Browser: window.LoopSessions; Node tests: module.exports.
   Tests: tests/sessions.test.mjs, tests/test_sessions_web.py. */
(function (root, factory) {
  var api = factory(root && root.document ? root : null);
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root && root.document) root.LoopSessions = api;
})(typeof window !== "undefined" ? window : this, function (win) {
  "use strict";
  var EVERY = 10000;
  var ID_RE = /^[A-Za-z0-9._-]{1,200}$/;
  var VIEW_ONLY = "view-only";
  var NOT_REPORTED = "not reported (kit before 4.1 on that host)";
  var NOT_SHARED = "sessions not shared: this host has no accounts.conf";

  // ---------- pure helpers (Node tests) ----------
  function num(v) { return typeof v === "number" && isFinite(v); }
  function str(v) { return typeof v === "string" ? v : v === null || v === undefined ? "" : String(v); }
  function p2(n) { return (n < 10 ? "0" : "") + n; }
  function when(ts) { // the viewer's own zone
    if (!num(ts)) return "–";
    var d = new Date(ts * 1000);
    return p2(d.getMonth() + 1) + "-" + p2(d.getDate()) + " " + p2(d.getHours()) + ":" + p2(d.getMinutes());
  }
  function ago(secs) {
    if (!num(secs)) return "–";
    secs = Math.max(0, Math.round(secs));
    if (secs < 60) return secs + " s ago";
    if (secs < 3600) return Math.floor(secs / 60) + " min ago";
    if (secs < 86400) return Math.floor(secs / 3600) + " h ago";
    return Math.floor(secs / 86400) + " d ago";
  }
  // [{name, pct, resets}] of a plan_usage record (5-hour, then weekly); [] = "not available"
  function usageRows(pu) {
    var out = [];
    if (!pu || typeof pu !== "object") return out;
    [["five_hour", "5-hour"], ["seven_day", "Weekly"]].forEach(function (k) {
      var w = pu[k[0]];
      if (!w || typeof w !== "object" || !num(w.used_percentage)) return;
      out.push({ name: k[1], pct: Math.max(0, Math.min(100, w.used_percentage)), resets: num(w.resets_at) ? w.resets_at : null });
    });
    return out;
  }
  function usageText(pu) {
    var rows = usageRows(pu);
    if (!rows.length) return "Plan usage: not available";
    return "Plan usage: " + rows.map(function (r) {
      return r.name + " " + Math.round(r.pct) + "%" + (r.resets ? " (resets " + when(r.resets) + ")" : "");
    }).join(" · ");
  }
  function stateText(s) { // state for background sessions, status for live ones, and Loopster step
    if (!s || typeof s !== "object") return "–";
    var t = str(s.state) || str(s.status) || "–";
    if (s.state && s.status) t += " · " + str(s.status);
    if (s.role === "loop-worker") t += " (step " + str(s.step) + ")";
    return t;
  }
  function viewOnly(s) { return !(s && Array.isArray(s.actions) && s.actions.indexOf("message") >= 0); }
  function accessText(s) {
    if (!viewOnly(s)) return "can take a message";
    if (s && s.role === "loop-worker") return VIEW_ONLY + " (Loopster runs it)";
    return VIEW_ONLY;
  }
  function eventText(e) {
    if (!e || typeof e !== "object" || !e.event) return "–";
    return str(e.event) + (e.tool ? " " + str(e.tool) : "");
  }
  function platformId(s) { return s && typeof s.platform === "string" && ID_RE.test(s.platform) ? s.platform : null; }
  // One entry per account: the account row joined with its session group by label. SESSIONS null/undefined
  // (not shared, not reported) gives entries with `sessions: null`; groups without an account row are kept.
  function join(accounts, sessions) {
    var out = [], by = {};
    (Array.isArray(accounts) ? accounts : []).forEach(function (a) {
      if (!a || typeof a !== "object") return;
      var e = { label: str(a.label), note: str(a.note), default: a.default === true, plan_usage: a.plan_usage || null,
                hooks: a.hooks === true, error: null, age: null, truncated: false, sessions: null,
                // FEATURES § 20.3 (4.8): the account's agent and provider; key_env is a variable NAME, never a key
                agent: str(a.agent) || "claude", provider: str(a.provider) || "claude",
                provider_name: str(a.provider_name) || str(a.provider) || "Claude (Anthropic)",
                key_env: str(a.key_env), set_up: a.set_up !== false };
      e.claude = e.agent === "claude";
      by[e.label] = e; out.push(e);
    });
    if (Array.isArray(sessions)) {
      out.forEach(function (e) { if (e.claude) e.sessions = []; });   // sessions stay Claude-only (§ 20.3)
      sessions.forEach(function (g) {
        if (!g || typeof g !== "object") return;
        var lb = str(g.label), e = by[lb];
        if (!e) { e = { label: lb, note: "", default: false, plan_usage: null, hooks: false, agent: "claude", provider: "claude",
                        provider_name: "Claude (Anthropic)", key_env: "", set_up: true, claude: true }; by[lb] = e; out.push(e); }
        e.error = g.error ? str(g.error) : null;
        e.age = num(g.age) ? g.age : null;
        e.truncated = g.truncated === true;
        e.sessions = (Array.isArray(g.sessions) ? g.sessions : []).filter(function (s) { return s && typeof s === "object"; });
      });
    }
    return out;
  }

  // Cloud sessions (4.1 S031, FEATURES § 12.5): the one outside link the page builds, from a checked id only.
  var CLOUD_ID_RE = /^(session|cse)_[A-Za-z0-9]{8,64}$/;
  function cloudLink(id) { return typeof id === "string" && CLOUD_ID_RE.test(id) ? "https://claude.ai/code/" + id : null; }
  function cloudResult(e) {
    if (!e || !num(e.last_sent) && !e.last_result) return "never sent";
    return (num(e.last_sent) ? "last send " + when(e.last_sent) : "no send yet") + (e.last_result ? " · " + str(e.last_result) : "");
  }
  // ---------- another machine's accounts and sessions (4.12 S010g, HUB-REMOTE.md § 5.4) ----------
  // The page's address names the machine: /sessions#h=<machine> (none, or "local" = this machine).
  var LOCAL = "local", NAME_RE = /^[A-Za-z0-9._-]{1,64}$/;
  function LR() { // remote.js: window.LoopRemote in the browser, the module in Node tests
    if (win && win.LoopRemote) return win.LoopRemote;
    try { return typeof require === "function" ? require("./remote.js") : null; } catch (e) { return null; }
  }
  function isLocal(h) { return !h || h === LOCAL; }
  function hashParts(hash) { return str(hash).replace(/^#/, "").split("&").filter(function (x) { return x; }); }
  function machineOf(hash) {
    var h = LOCAL;
    hashParts(hash).forEach(function (kv) {
      if (kv.indexOf("h=") !== 0) return;
      var v = kv.slice(2); try { v = decodeURIComponent(v); } catch (e) { v = ""; }
      h = NAME_RE.test(v) ? v : LOCAL;
    });
    return h;
  }
  function machineHash(hash, h) { // the address for machine h: h first, the rest of the address kept
    var rest = hashParts(hash).filter(function (kv) { return !/^h(=|$)/.test(kv); });
    var parts = isLocal(h) ? rest : ["h=" + encodeURIComponent(h)].concat(rest);
    return parts.length ? "#" + parts.join("&") : "";
  }
  // GET path for machine h: unchanged for this machine, else through the hub's /api/hub/get (remote.js)
  function readUrl(path, h) {
    var R = LR();
    if (isLocal(h) || !R) return path;
    return R.read(path, { h: h }).url || path;
  }
  // What the page shows for a machine picker row (remote.js machineRows): this machine everything; another machine
  // its accounts, sessions and cloud list at `view` with Loopster 4.12, else one lock line; cloud changes at `full`
  // (S010h), else `cloudLock` says what to change.
  function remoteView(row) {
    if (!row || isLocal(row.h)) return { remote: false, lock: null, accounts: true, sessions: true, cloud: true, cloudLock: null, cloudWrite: true };
    var R = LR(), name = str(row.name || row.h);
    var lock = R ? R.lockText("sessions", row.level, row.remoteApi, name) : null;
    var cloudLock = lock ? null : R ? R.lockText("cloud", row.level, row.remoteApi, name) : null;
    return { remote: true, lock: lock, accounts: !lock, sessions: !lock, cloud: !lock, cloudLock: cloudLock, cloudWrite: !lock && !cloudLock };
  }
  // A cloud change (POST /api/cloud) for machine h: this machine's own route (ctx null), else the hub's `cloud` verb
  // on one of that machine's projects (the machine files `new` and `add` under it): the chosen one, else the first.
  function cloudCall(body, h, projects) {
    if (isLocal(h)) return { path: "/api/cloud", ctx: null };
    var ids = (Array.isArray(projects) ? projects : []).map(function (p) { return p && str(p.id); }).filter(function (id) { return ID_RE.test(id); });
    var want = body && typeof body.project === "string" && ids.indexOf(body.project) >= 0 ? body.project : ids[0];
    if (!want) return { path: "/api/cloud", ctx: null, error: "No project on " + h + " to send this through." };
    return { path: "/api/cloud", ctx: { h: h, p: want } };
  }
  // Commands the user copies to run on another machine: built from this page's own templates; a label from that
  // machine goes in only when it matches accounts.py LABEL_RE, else no command (a lying machine plants no shell text).
  var LABEL_RE = /^[a-z0-9][a-z0-9_-]{0,31}$/, SESSION_RE = /^[A-Za-z0-9_-]{1,100}$/;
  var ADD_ACCOUNT = { what: "Add an account on that machine (put in a short name and the account's folder)",
                      cmd: "loopster accounts add <name> <folder>" };
  function accountCommands(label, hooks) {
    if (typeof label !== "string" || !LABEL_RE.test(label)) return [];
    var out = [hooks
      ? { what: "Turn off live events for this account", cmd: "loopster sessions hooks remove --account " + label }
      : { what: "Turn on live events for this account", cmd: "loopster sessions hooks install --account " + label }];
    if (label !== "default") out.push({ what: "Remove this account from Loopster (its folder stays)", cmd: "loopster accounts remove " + label });
    return out;
  }
  function hookText(on) {
    return on ? "Live events: on. Each session's latest step shows as it happens."
      : "Live events: off. Turn them on to see what each session is doing as it happens.";
  }
  // GET one session's live events (server.py api_session_events) on machine h; null for names that fail the checks
  function eventsUrl(label, sid, h) {
    if (typeof label !== "string" || !LABEL_RE.test(label) || typeof sid !== "string" || !SESSION_RE.test(sid)) return null;
    return readUrl("/api/sessions/events?account=" + label + "&session=" + sid, h);
  }
  function eventLine(e) {
    var o = e && typeof e === "object" ? e : {};
    var t = str(o.event) + (o.tool ? " " + str(o.tool) : "") + (o.message ? ": " + str(o.message) : "") + (o.reason ? " (" + str(o.reason) + ")" : "");
    return { time: num(o.time) ? o.time : null, text: t || "–" };
  }
  function remoteHeading(row) {
    return !row || isLocal(row.h) ? "Accounts and sessions" : "Accounts and sessions on " + str(row.name || row.h);
  }
  var api = { machineOf: machineOf, machineHash: machineHash, readUrl: readUrl, remoteView: remoteView,
              remoteHeading: remoteHeading, LOCAL: LOCAL, cloudCall: cloudCall, accountCommands: accountCommands,
              ADD_ACCOUNT: ADD_ACCOUNT, hookText: hookText, eventsUrl: eventsUrl, eventLine: eventLine,
              usageRows: usageRows, usageText: usageText, stateText: stateText, viewOnly: viewOnly,
              accessText: accessText, eventText: eventText, platformId: platformId, join: join, ago: ago, when: when,
              VIEW_ONLY: VIEW_ONLY, NOT_REPORTED: NOT_REPORTED, NOT_SHARED: NOT_SHARED,
              cloudLink: cloudLink, cloudResult: cloudResult, CLOUD_ID_RE: CLOUD_ID_RE };
  if (!win) return api;

  // ---------- rendering (shared with the hub page) ----------
  var doc = win.document;
  function el(tag, cls, text) {
    var e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = str(text);
    return e;
  }
  function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); }
  function nowS() { return Date.now() / 1000; }

  // OPTS.onPlatform(id): a button (hub); else a link to this server's dashboard for that project.
  function whereCell(s, opts) {
    var td = el("td", "sess-where"), id = platformId(s);
    if (id) {
      var name = id.replace(/-[0-9a-f]{6}$/, "");
      if (opts && typeof opts.onPlatform === "function") {
        var b = el("button", "linkish", name); b.type = "button";
        b.addEventListener("click", function () { opts.onPlatform(id); });
        td.appendChild(b);
      } else {
        var a = el("a", null, name);
        a.setAttribute("href", "/?p=" + encodeURIComponent(id));
        td.appendChild(a);
      }
      if (s.worker) td.appendChild(el("span", "muted", " " + str(s.worker)));
    } else {
      td.appendChild(el("span", "mono", str(s.cwd) || "–"));
    }
    return td;
  }
  // Another machine's session: a button that reads its live events (S010h); the list stays open across redraws.
  function eventsCell(td, label, s, ev) {
    var key = label + "/" + str(s.id), open = ev.open[key];
    var b = el("button", "chip", open ? "Hide events" : "Show events"); b.type = "button";
    b.addEventListener("click", function () { ev.toggle(label, str(s.id)); });
    td.appendChild(b);
    if (!open) return;
    if (open.error) { td.appendChild(el("div", "hub-err", open.error)); return; }
    if (!open.events) { td.appendChild(el("div", "muted", "Reading…")); return; }
    if (!open.events.length) { td.appendChild(el("div", "muted", "No events yet.")); return; }
    var ul = el("ul", "sess-events");
    open.events.slice(-20).reverse().forEach(function (e) {
      var l = eventLine(e), li = el("li");
      li.appendChild(el("span", "muted mono", when(l.time) + " ")); li.appendChild(el("span", null, l.text)); ul.appendChild(li);
    });
    td.appendChild(ul);
  }
  // A command to run on another machine, with a Copy button (the text is this page's own, see accountCommands)
  function commandBox(c) {
    var box = el("div", "sess-cmd");
    box.appendChild(el("div", "card-sub", c.what));
    var row = el("div", "sess-cmd-row"), code = el("code", "mono", c.cmd), b = el("button", "chip", "Copy");
    b.type = "button";
    b.addEventListener("click", function () {
      var cb = win.navigator && win.navigator.clipboard;
      if (!cb || !cb.writeText) { b.textContent = "Select the text to copy"; return; }
      cb.writeText(c.cmd).then(function () { b.textContent = "Copied"; }, function () { b.textContent = "Copy failed: select the text"; });
    });
    row.appendChild(code); row.appendChild(b); box.appendChild(row);
    return box;
  }
  function sessionRow(s, opts, label) {
    var tr = el("tr", "sess-row" + (s.status === "waiting" || s.state === "blocked" ? " sess-wait" : ""));
    var nm = el("td");
    nm.appendChild(el("div", null, str(s.name) || (s.id ? str(s.id) : "(no name)")));
    nm.appendChild(el("div", "card-sub", str(s.kind)));
    tr.appendChild(nm);
    tr.appendChild(el("td", null, stateText(s)));
    tr.appendChild(el("td", s.waiting_for ? "st-warn" : "muted", str(s.waiting_for) || "–"));
    tr.appendChild(whereCell(s, opts));
    tr.appendChild(el("td", "num", when(s.started)));
    var ev = el("td", null, eventText(s.last_event));
    if (s.last_event && num(s.last_event.time)) ev.appendChild(el("div", "card-sub", ago(nowS() - s.last_event.time)));
    if (opts && opts.events && label !== undefined) eventsCell(ev, label, s, opts.events);
    tr.appendChild(ev);
    var acc = el("td");
    acc.appendChild(el("span", viewOnly(s) ? "badge sess-ro" : "badge", accessText(s)));
    if (s.kind === "background" && s.alive && s.id) acc.appendChild(el("div", "card-sub mono", "claude attach " + str(s.id)));
    tr.appendChild(acc);
    return tr;
  }
  function accountCard(e, opts) {
    var c = el("article", "card acc-card" + (e.error ? " acc-err" : ""));
    var head = el("div", "acc-head");
    head.appendChild(el("h3", "acc-name", e.label || "?"));
    if (e.default) head.appendChild(el("span", "badge", "default"));
    if (e.hooks) head.appendChild(el("span", "badge", "live events on"));
    c.appendChild(head);
    var who = e.provider_name + (e.agent && e.agent !== "claude" ? " · agent " + e.agent : "");
    if (e.key_env) who += " · key in $" + e.key_env;
    if (!e.set_up) who += " · not set up";
    c.appendChild(el("div", "card-sub acc-provider", who));
    if (e.note) c.appendChild(el("div", "card-sub", e.note));
    var u = el("div", "acc-usage"), rows = e.claude === false ? [] : usageRows(e.plan_usage);
    if (!rows.length) u.appendChild(el("div", "muted", e.claude === false ? "Plan usage: n/a (the provider does not publish it)" : "Plan usage: not available"));
    rows.forEach(function (r) {
      u.appendChild(el("div", "num", r.name + ": " + Math.round(r.pct) + "% used" + (r.resets ? " · resets " + when(r.resets) : "")));
    });
    if (rows.length && e.plan_usage && num(e.plan_usage.age)) u.appendChild(el("div", "card-sub", "recorded " + ago(e.plan_usage.age)));
    c.appendChild(u);
    if (opts && opts.machine && e.claude !== false) { // another machine (S010h): its hook state and the commands for it
      var hk = el("div", "acc-hooks");
      hk.appendChild(el("p", "card-sub", hookText(e.hooks)));
      var cmds = accountCommands(e.label, e.hooks);
      if (cmds.length) hk.appendChild(el("p", "card-sub", "To change this, run on " + opts.machine + ":"));
      cmds.forEach(function (x) { hk.appendChild(commandBox(x)); });
      c.appendChild(hk);
    }
    if (e.error) c.appendChild(el("div", "hub-err", "Sessions: " + e.error + (num(e.age) ? " (list from " + ago(e.age) + ")" : "")));
    if (e.claude === false) { c.appendChild(el("p", "muted", "Sessions are listed for Claude accounts only.")); return c; }
    if (e.sessions === null) {
      c.appendChild(el("p", "muted", (opts && opts.nullText) || "Sessions not loaded yet."));
      return c;
    }
    if (!e.sessions.length) { c.appendChild(el("p", "muted", "No Claude Code session.")); return c; }
    var t = el("table", "hub-plats sess-table"), thead = el("thead"), hr = el("tr");
    ["Session", "State", "Waiting for", "Project or folder", "Started", "Last event", "Access"].forEach(function (k) { hr.appendChild(el("th", null, k)); });
    thead.appendChild(hr); t.appendChild(thead);
    var tb = el("tbody");
    e.sessions.forEach(function (s) { tb.appendChild(sessionRow(s, opts, e.label)); });
    t.appendChild(tb); c.appendChild(el("div", "tscroll")).appendChild(t); // sticky header scroller (4.5 S009h)
    if (e.truncated) c.appendChild(el("p", "muted", "More than 500 sessions: the rest are not shown."));
    return c;
  }
  // The cards into CONTAINER; ACCOUNTS / SESSIONS as GET /api/accounts|sessions give them (or a dump's keys).
  function render(container, accounts, sessions, opts) {
    var LV = typeof window !== "undefined" && window.LoopView, back = LV && LV.keepTableScroll && container.querySelectorAll ? LV.keepTableScroll(container) : null;
    try { renderNow(container, accounts, sessions, opts); } finally { if (back) back(); } // tables keep their place (4.5 S009h)
  }
  function renderNow(container, accounts, sessions, opts) {
    clear(container);
    var list = join(accounts, sessions);
    if (!list.length) { container.appendChild(el("p", "muted", (opts && opts.emptyText) || "No account.")); return; }
    list.forEach(function (e) { container.appendChild(accountCard(e, opts)); });
    if (opts && opts.machine) { // adding an account is per machine, not per card
      var add = el("article", "card acc-card acc-add");
      add.appendChild(el("h3", "acc-name", "Another account on " + opts.machine));
      add.appendChild(commandBox(ADD_ACCOUNT));
      container.appendChild(add);
    }
  }
  // A hub host card's section: "not reported" when the host's dump has no `accounts` key (a 4.0 kit).
  function hostSection(h, opts) {
    var sec = el("section", "acc-host");
    sec.appendChild(el("h3", "acc-host-title", "Accounts and sessions"));
    if (!h || !("accounts" in h)) { sec.appendChild(el("p", "muted", NOT_REPORTED)); return sec; }
    var box = el("div", "acc-cards");
    render(box, h.accounts, h.sessions, { onPlatform: opts && opts.onPlatform, nullText: NOT_SHARED, emptyText: NOT_REPORTED });
    sec.appendChild(box);
    return sec;
  }
  api.render = render;
  api.hostSection = hostSection;

  // ---------- the /sessions page ----------
  var P = { accounts: null, sessions: null, all: false, busy: false, open: {} };
  // the Machine picker (hub mode only): M.h the chosen machine, M.hosts the last /api/hub/hosts answer
  var M = { on: false, h: LOCAL, want: LOCAL, hosts: null };
  function curRow() { // the chosen machine's picker row; null for this machine
    if (isLocal(M.h)) return null;
    var R = LR(), rows = R && M.hosts ? R.machineRows(M.hosts) : [];
    return rows.filter(function (r) { return r.h === M.h; })[0] ||
      { h: M.h, name: M.h, level: "off", levelWords: "", remoteApi: 1, state: "wait" };
  }
  function $(id) { return doc.getElementById(id); }
  function get(path) {
    var t = tokenGet(), h = { "Accept": "application/json" };
    if (t) h["X-Loop-Token"] = t; // the account and session reads are token-only (FEATURES § 13.6)
    return win.fetch(path, { headers: h }).then(function (r) {
      return r.json().catch(function () { return null; }).then(function (d) {
        if (!r.ok) {
          // 401: no token or a rejected one (dropped: every page locks); 403 {permission}: a scoped token without it
          if (r.status === 401 && t && tokenGet() === t) { tokenSet(""); drawLock(); }
          var err = new Error((d && d.error) || path.split("?")[0] + ": HTTP " + r.status);
          err.status = r.status; err.permission = d && d.permission;
          throw err;
        }
        return d;
      });
    });
  }
  function setConn(ok, text) {
    $("conn-dot").className = "dot " + (ok ? "dot-green" : "dot-red");
    $("conn-text").textContent = text;
  }
  function draw() {
    var a = P.accounts || {}, errs = Array.isArray(a.errors) ? a.errors : [];
    var n = $("notice"); n.hidden = !errs.length; n.textContent = errs.map(str).join(" · ");
    render($("acc-cards"), a.accounts, P.sessions ? P.sessions.accounts : null, isLocal(M.h) ? {} :
      { emptyText: "No account on " + M.h + ".", machine: str((curRow() || {}).name || M.h), events: { open: P.open, toggle: toggleEvents } });
    fillAccounts();
  }
  // Opens or closes one session's live events on the chosen machine (another machine only)
  function toggleEvents(label, sid) {
    var key = label + "/" + sid, h = M.h;
    if (P.open[key]) { delete P.open[key]; draw(); return; }
    var u = eventsUrl(label, sid, h);
    P.open[key] = u ? { events: null } : { error: "This session's name cannot be read safely." };
    draw();
    if (!u) return;
    get(u).then(function (d) {
      if (h !== M.h || !P.open[key]) return;
      P.open[key] = { events: d && Array.isArray(d.events) ? d.events : [] }; draw();
    }, function (e) {
      if (h !== M.h || !P.open[key]) return;
      P.open[key] = { error: "Events: " + str(e && e.message) }; draw();
    });
  }
  function drawMachine() { // heading, lock line and cloud card for the chosen machine
    var row = curRow(), v = remoteView(row), t = doc.querySelector(".page-title");
    if (t) t.textContent = remoteHeading(row);
    var lock = $("remote-lock"); if (lock) { lock.hidden = !v.lock; lock.textContent = v.lock || ""; }
    var cc = $("cloud-card"); if (cc) cc.hidden = !v.cloud;
    if (cc) drawLock();
    $("sess-all").parentNode.parentNode.hidden = !v.sessions;
    return v;
  }
  function load() {
    if (P.busy) return;
    var h = M.h, v = drawMachine();
    if (!v.accounts) { clear($("acc-cards")); $("notice").hidden = true; return; } // the lock line says why
    P.busy = true;
    get(readUrl("/api/accounts", h)).then(function (a) {
      if (h !== M.h) return null; // the machine changed meanwhile: the next load draws it
      P.accounts = a; draw();
      return get(readUrl("/api/sessions" + (P.all ? "?all=1" : ""), h));
    }).then(function (s) {
      if (h !== M.h || !s) return;
      P.sessions = s; draw();
      setConn(true, "connected"); $("updated").textContent = "updated " + when(nowS());
    }).catch(function (e) {
      if (e && (e.status === 401 || e.status === 403)) {
        var box = $("acc-cards"); clear(box);
        box.appendChild(el("p", "muted", e.status === 401 ? "Unlock to see accounts and sessions (paste the write token in the cloud sessions card below)."
          : "This token cannot see accounts and sessions: " + (e.permission ? "needs permission " + e.permission : str(e.message)) + "."));
        setConn(true, e.status === 401 ? "locked" : "no permission");
        return;
      }
      if (h !== M.h) return;
      if (!isLocal(h)) { var box2 = $("acc-cards"); clear(box2); box2.appendChild(el("p", "hub-err", str(e && e.message))); }
      setConn(false, "error: " + str(e && e.message));
    }).then(function () { P.busy = false; });
  }
  // ---------- the Machine picker (hub mode, 4.12 S010g, HUB-REMOTE.md § 5.4): as on the main page ----------
  function chooseMachine(h) {
    h = isLocal(h) ? LOCAL : h;
    if (h === M.h) return;
    M.h = h; P.accounts = null; P.sessions = null; P.open = {}; CL.data = null; clear($("acc-cards"));
    if ($("cloud-card")) drawCloud();
    var want = machineHash(win.location.hash, h);
    try { win.history.replaceState(null, "", win.location.pathname + win.location.search + want); } catch (e) { /* keep the address */ }
    renderMachines();
    if ($("cloud-card")) { cloudMsg("", false); if (remoteView(curRow()).cloud) loadCloud(); }
    P.busy = false; load();
  }
  function renderMachines() {
    var R = LR(), sel = $("machine"); if (!R || !sel) return;
    var rows = R.machineRows(M.hosts), cur = M.h;
    if (!rows.some(function (r) { return r.h === cur; })) rows.push({ h: cur, name: cur, state: "wait", level: "off",
      levelWords: R.LEVEL_WORDS.off, title: cur + ": not in this hub's list" });
    clear(sel);
    rows.forEach(function (r) {
      var mark = r.state === "ok" ? "● " : r.state === "error" ? "✕ " : "○ ";
      var o = el("option", null, mark + r.name + (r.levelWords ? " · " + r.levelWords : ""));
      o.value = r.h; o.title = r.title; sel.appendChild(o);
    });
    sel.value = cur;
    var row = rows.filter(function (r) { return r.h === cur; })[0], dot = $("machine-dot"), lv = $("machine-level");
    dot.setAttribute("data-state", row.state); dot.title = row.title;
    sel.title = row.title + " — choose another machine";
    lv.hidden = !row.levelWords; lv.textContent = row.levelWords || "";
    lv.setAttribute("data-level", row.level || ""); lv.title = row.levelWords ? "What this hub may do on " + row.name : "";
    drawMachine();
  }
  function loadMachines() {
    get("/api/hub/hosts").then(function (body) {
      var first = !M.hosts;
      M.hosts = body && typeof body === "object" ? body : {};
      renderMachines();
      if (first && !isLocal(M.want)) chooseMachine(M.want);
    }).catch(function () { /* the picker keeps the last list */ });
  }
  function initMachines() {
    var field = $("machine-field");
    if (M.on || !LR() || !field) return;
    M.on = true; field.hidden = false;
    $("machine").addEventListener("change", function () { chooseMachine($("machine").value); });
    win.addEventListener("hashchange", function () { if (M.hosts) chooseMachine(machineOf(win.location.hash)); });
    renderMachines(); loadMachines();
    win.setInterval(loadMachines, 20000);
  }
  // ---------- cloud sessions card (FEATURES § 12.5): GET /api/cloud; changes POST /api/cloud with the token ----------
  // The write token lives only in memory and this tab's sessionStorage, as on the dashboard (app.js).
  var SS_TOKEN = "loopster.token";
  var CL = { data: null, mem: "", busy: false };
  function tokenGet() { var t = null; try { t = win.sessionStorage.getItem(SS_TOKEN); } catch (e) { t = null; } return t || CL.mem || ""; }
  // Stores a token that passes the shape check (tokencheck.js); false, and nothing changed, when it does not.
  function tokenSet(t) {
    if (t) { var TC = win.LoopsterTokenCheck; t = TC ? TC.clean(str(t)) : null; if (!t) return false; }
    CL.mem = t || "";
    try { if (t) win.sessionStorage.setItem(SS_TOKEN, t); else win.sessionStorage.removeItem(SS_TOKEN); } catch (e) { /* memory only */ }
    return true;
  }
  var NOT_TOKEN = "Not a token: it holds characters a token never has (paste only the part after #token=)"; // tokencheck.js MSG
  function readHashToken() {
    var h = win.location.hash || "", m = /(?:^#|&)token=([^&]*)/.exec(h);
    if (!m) return;
    var t = m[1]; try { t = decodeURIComponent(t); } catch (e) { /* keep raw */ }
    if (t && !tokenSet(t)) cloudMsg(NOT_TOKEN, true);
    try { win.history.replaceState(null, "", win.location.pathname + win.location.search); } catch (e) { win.location.hash = ""; }
  }
  function cloudMsg(text, bad) {
    var n = $("cloud-msg"); n.hidden = !text; n.textContent = str(text);
    n.className = "notice" + (bad ? " hub-err" : "");
  }
  function cloudPost(body) {
    var t = tokenGet(), h = { "Content-Type": "application/json", "Accept": "application/json" };
    if (!t) { cloudMsg("Unlock with the write token first.", true); return win.Promise.resolve(null); }
    h["X-Loop-Token"] = t;
    if (!isLocal(M.h)) return remoteCloudPost(body, h);
    CL.busy = true; drawLock();
    return win.fetch("/api/cloud", { method: "POST", headers: h, body: JSON.stringify(body), credentials: "same-origin" }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (r.status === 401) { tokenSet(""); cloudMsg("Locked: the token was rejected.", true); return null; }
        if (!r.ok) { cloudMsg((d && d.error) || (d && d.permission ? "needs permission " + d.permission : "HTTP " + r.status), true); return null; }
        return d || {};
      });
    }, function (e) { cloudMsg("error: " + str(e && e.message), true); return null; }).then(function (d) {
      CL.busy = false; drawLock(); loadCloud(); return d;
    });
  }
  // A cloud change on another machine: the hub's `cloud` verb (remote.js request), answered as the local route is
  function remoteCloudPost(body, headers) {
    var R = LR(), c = cloudCall(body, M.h, CL.data && CL.data.projects), mh = M.h;
    if (!remoteView(curRow()).cloudWrite) { cloudMsg(remoteView(curRow()).cloudLock || "Not allowed on " + mh + ".", true); return win.Promise.resolve(null); }
    if (c.error || !R) { cloudMsg(c.error || "This page cannot reach other machines.", true); return win.Promise.resolve(null); }
    headers["Content-Type"] = "application/json";
    CL.busy = true; drawLock();
    return R.request(function (u, init) { return win.fetch(u, init); }, "POST", c.path, body, c.ctx, headers).then(function (r) {
      if (r.status === 401) { tokenSet(""); cloudMsg("Locked: the token was rejected.", true); return null; }
      var d = r.data || {};
      if (!r.ok && !("result" in d) && !("id" in d)) { cloudMsg(str(d.error) || "HTTP " + r.status, true); return null; }
      return d;
    }).then(function (d) { CL.busy = false; drawLock(); if (mh === M.h) loadCloud(); return d; });
  }
  function drawLock() {
    var on = !!tokenGet(), v = remoteView(curRow()); // another machine below Full control: the list only (S010h)
    $("cloud-unlock").hidden = on; $("cloud-token").hidden = on; $("cloud-relock").hidden = !on;
    $("cloud-lockstate").textContent = v.cloudLock ? "Changes are locked. " + v.cloudLock
      : on ? "Unlocked in this tab." : "Locked: unlock with the write token to create, register, send or remove.";
    var forms = doc.querySelectorAll("#cloud-card button[type=submit], #cloud-list button");
    for (var i = 0; i < forms.length; i++) forms[i].disabled = !on || !v.cloudWrite || CL.busy;
  }
  function fillSelect(sel, items, keep) {
    var old = sel.value;
    clear(sel);
    items.forEach(function (it) { var o = el("option", null, it.text); o.value = it.value; sel.appendChild(o); });
    if (keep && old) sel.value = old;
  }
  function cloudRow(e) {
    var row = el("tr");
    var name = el("td");
    name.appendChild(el("div", null, str(e.title) || "(no title)"));
    name.appendChild(el("div", "card-sub mono", e.id));
    row.appendChild(name);
    row.appendChild(el("td", null, str(e.account) || "default"));
    row.appendChild(el("td", null, str(e.project) || str(e.platform) || "–"));
    row.appendChild(el("td", null, cloudResult(e)));
    var act = el("td"), href = cloudLink(e.id);
    if (href) {
      var a = el("a", "chip", "Open");
      a.href = href; a.target = "_blank"; a.rel = "noopener noreferrer";
      act.appendChild(a);
    }
    var f = el("form", "cloud-send"), inp = el("input");
    inp.type = "text"; inp.maxLength = 8000; inp.placeholder = "Message"; inp.setAttribute("aria-label", "Message to " + e.id);
    var send = el("button", null, "Send"); send.type = "submit";
    f.appendChild(inp); f.appendChild(send);
    f.addEventListener("submit", function (ev) {
      ev.preventDefault();
      if (!inp.value.trim()) return;
      cloudPost({ action: "send", id: e.id, message: inp.value }).then(function (d) {
        if (d) { cloudMsg(e.id + ": " + str(d.result), !d.ok); if (d.ok) inp.value = ""; }
      });
    });
    act.appendChild(f);
    var rm = el("button", null, "Remove"); rm.type = "button";
    rm.addEventListener("click", function () {
      if (!win.confirm("Remove " + e.id + " from this list? The cloud session itself stays on claude.ai.")) return;
      cloudPost({ action: "remove", id: e.id }).then(function (d) { if (d) cloudMsg("Removed " + e.id + " from the list.", false); });
    });
    act.appendChild(rm);
    row.appendChild(act);
    return row;
  }
  function drawCloud() {
    var d = CL.data || {}, box = $("cloud-list"), rows = Array.isArray(d.sessions) ? d.sessions : [];
    var LV = window.LoopView, back = LV && LV.keepTableScroll ? LV.keepTableScroll(box) : null;
    clear(box);
    if (d.error) box.appendChild(el("p", "hub-err", d.error));
    if (!rows.length) box.appendChild(el("p", "muted", "No cloud session registered."));
    else {
      var t = el("table", "hub-plats sess-table"), thead = el("thead"), hr = el("tr");
      ["Cloud session", "Account", "Project", "Last send", "Actions"].forEach(function (k) { hr.appendChild(el("th", null, k)); });
      thead.appendChild(hr); t.appendChild(thead);
      var tb = el("tbody");
      rows.forEach(function (e) { if (cloudLink(e.id)) tb.appendChild(cloudRow(e)); });
      t.appendChild(tb); box.appendChild(el("div", "tscroll")).appendChild(t);
    }
    if (back) back();
    $("cloud-statement").textContent = str(d.statement);
    var projects = (Array.isArray(d.projects) ? d.projects : []).map(function (p) { return { value: str(p.id), text: str(p.name) + " (" + str(p.id) + ")" }; });
    fillSelect($("cloud-new-project"), projects, true);
    fillSelect($("cloud-add-project"), [{ value: "", text: "none" }].concat(projects), true);
    fillAccounts();
    drawLock();
  }
  function fillAccounts() { // the account pickers follow GET /api/accounts; the list is redrawn only after a load
    if (!$("cloud-card")) return;
    var accs = ((P.accounts && P.accounts.accounts) || []).map(function (a) { return { value: str(a.label), text: str(a.label) }; });
    if (!accs.length) accs = [{ value: "default", text: "default" }];
    fillSelect($("cloud-new-account"), accs, true);
    fillSelect($("cloud-add-account"), accs, true);
  }
  function loadCloud() {
    var h = M.h; // another machine's list through the hub (S010h)
    return get(readUrl("/api/cloud", h)).then(function (d) { if (h === M.h) { CL.data = d; drawCloud(); } },
      function (e) { if (h === M.h) cloudMsg("Cloud sessions: " + str(e && e.message), true); });
  }
  function startCloud() {
    if (!$("cloud-card")) return;
    readHashToken();
    $("cloud-unlock").addEventListener("click", function () {
      var v = $("cloud-token").value.trim(); if (!v) return;
      $("cloud-token").value = "";
      if (!tokenSet(v)) { cloudMsg(NOT_TOKEN, true); drawLock(); return; }
      cloudMsg("", false); drawLock(); load(); loadCloud();
    });
    $("cloud-relock").addEventListener("click", function () { tokenSet(""); drawLock(); load(); });
    $("cloud-new").addEventListener("submit", function (ev) {
      ev.preventDefault();
      var task = $("cloud-new-task").value;
      if (!task.trim()) return;
      if (!win.confirm(str(CL.data && CL.data.statement) + "\n\nCreate the cloud session?")) return;
      cloudPost({ action: "new", confirm: true, task: task, project: $("cloud-new-project").value, account: $("cloud-new-account").value }).then(function (d) {
        if (!d) return;
        if (d.ok) { $("cloud-new-task").value = ""; cloudMsg("Created " + str(d.id) + ".", false); }
        else cloudMsg(str(d.error) + (Array.isArray(d.tail) && d.tail.length ? " · " + d.tail.map(str).join(" / ") : ""), true);
      });
    });
    $("cloud-add").addEventListener("submit", function (ev) {
      ev.preventDefault();
      var ref = $("cloud-add-ref").value.trim(); if (!ref) return;
      cloudPost({ action: "add", ref: ref, title: $("cloud-add-title").value, project: $("cloud-add-project").value || null, account: $("cloud-add-account").value }).then(function (d) {
        if (d) { $("cloud-add-ref").value = ""; $("cloud-add-title").value = ""; cloudMsg("Registered " + str(d.id) + ".", false); }
      });
    });
    loadCloud();
  }
  function start() {
    var box = $("acc-cards");
    if (!box) return; // the hub page loads this file for its renderer only
    get("/api/config").then(function (cfg) { // the Loopster version next to the title
      var v = $("brand-ver"); if (v && cfg && cfg.version) v.textContent = "v" + cfg.version;
    }).catch(function () {});
    var hl = $("hub-link"); // 🖧 Hosts in the Page group, only on a hub server (as on the dashboard)
    M.want = machineOf(win.location.hash); // /sessions#h=<machine>: shown once this server says it is a hub
    get("/api/config").then(function (cfg) {
      if (cfg && cfg.hub === true) { if (hl) hl.hidden = false; initMachines(); }
    }).catch(function () {});
    if (win.LoopPanel) win.LoopPanel.mount({ page: "sessions", pageOnly: true }); // the Page group (OWNER-UX § 6k.3 4)
    var all = $("sess-all");
    all.addEventListener("change", function () { P.all = all.checked; load(); });
    startCloud();
    load();
    win.setInterval(load, EVERY);
    // the logo (§ 6c.2 A): no selected project, every monitored project of this machine
    if (win.LoopBrand && win.LoopBrand.watchLogo) win.LoopBrand.watchLogo(get);
  }
  if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", start); else start();
  return api;
});
