"use strict";
/* The page's one bridge to every other machine (added in 4.12). Pure: it maps each
   read and write the page makes for the selected project to the hub route that reaches that project's machine, and
   returns a local project's path unchanged, so the local page does not change. A context is {h: <machine>, p: <id>};
   no context, an empty `h` or `h` "local" means this machine.
   - reads: the routes of the hub's read table (engine/hub.py REMOTE_READS and SESSION_READS) → /api/hub/get?h=&path=;
     /api/snapshot, /api/tree, /api/log → the /api/hub/platform bundle (`pick` names the key); /api/live-follow →
     /api/hub/live-follow; page-level routes stay local; anything else is never read from a machine.
   - writes: POST /api/action, /api/control, /api/chat, /api/cloud, /api/policy and the program editor's writes →
     POST /api/hub/action {h, p, verb, args[, confirm]}.
   - request(fetch, method, path, body, ctx, headers): one page call, sent where read()/write() say (S010c).
   - FEATURES: the level each page part needs on both sides and the machine's `remote_api` it needs (2 = Loopster 4.12).
   Browser: window.LoopRemote; Node tests: module.exports. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.LoopRemote = api;
})(typeof window !== "undefined" ? window : this, function () {
  var LOCAL = "local";
  var LEVELS = { off: 0, view: 1, actions: 2, full: 3 };
  var CHAT_SEND_VERB = "chat-send"; // engine/hub.py CHAT_SEND_VERB: the hub drops its cached chat log after it
  // engine/hub.py REMOTE_READS (route → the hub token's permission beyond hub.view) and SESSION_READS
  var READS = {};
  function reads(routes, perm) { routes.forEach(function (r) { READS[r] = { level: "view", perm: perm }; }); }
  reads(["/api/step", "/api/step-reports", "/api/step-report", "/api/timeline", "/api/series", "/api/brief",
         "/api/notify", "/api/undo-plan", "/api/controls", "/api/schedule", "/api/problems", "/api/gates",
         "/api/policy"], null);
  reads(["/api/drafts", "/api/draft", "/api/draft/base", "/api/templates", "/api/template"], "editor.drafts");
  reads(["/api/live", "/api/live-follow", "/api/live-history"], "view.live");
  reads(["/api/activity", "/api/diff"], "view.work");
  reads(["/api/sessions/events", "/api/accounts", "/api/sessions", "/api/cloud"], "sessions.view");
  reads(["/api/chat"], "chat.view");
  var BUNDLE = { "/api/snapshot": "snapshot", "/api/tree": "tree", "/api/log": "log" };
  // the page's own routes: always this hub's, whatever project is selected
  var PAGE_ROUTES = ["/api/config", "/api/permissions", "/api/token/me", "/api/platforms", "/api/health", "/api/overview"];
  // writes the hub answers itself for another machine's project, with its `h` (HUB-REMOTE § 3.2, last row)
  var HUB_MARKS = ["/api/monitor", "/api/owner-queue/seen"];
  var WRITES = { "/api/action": "action", "/api/control": "control", "/api/chat": CHAT_SEND_VERB, "/api/cloud": "cloud",
                 "/api/policy": "policy-set" };
  // page part → {level on both sides, remote_api}; api 1 = what a 4.11 machine already answers
  var FEATURES = {
    summary: { level: "off", api: 1 }, tree: { level: "off", api: 1 }, details: { level: "off", api: 1 },
    controlsView: { level: "view", api: 2 }, stepReports: { level: "view", api: 2 }, live: { level: "view", api: 2 },
    work: { level: "view", api: 2 }, chatView: { level: "view", api: 2 }, editorView: { level: "view", api: 2 },
    sessions: { level: "view", api: 2 }, sessionEvents: { level: "view", api: 2 },
    runner: { level: "actions", api: 1 }, schedule: { level: "actions", api: 1 }, retryNow: { level: "actions", api: 2 },
    settings: { level: "full", api: 1 }, requests: { level: "full", api: 1 }, editor: { level: "full", api: 1 },
    problems: { level: "full", api: 2 }, scheduler: { level: "full", api: 2 }, chatSend: { level: "full", api: 2 },
    cloud: { level: "full", api: 2 }, policy: { level: "full", api: 2 }
  };
  var NOT_HERE = "not available on another machine";

  function str(v) { return v === undefined || v === null ? "" : String(v); }
  function has(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }
  function isRemote(ctx) { return !!(ctx && ctx.h && ctx.h !== LOCAL); }
  function split(path) {
    var s = str(path), i = s.indexOf("?");
    return i < 0 ? [s, ""] : [s.slice(0, i), s.slice(i + 1)];
  }
  function q(k, v) { return k + "=" + encodeURIComponent(str(v)); }

  // GET path → {url, local: true} | {url, pick?} | {url: null, error}
  function read(path, ctx) {
    if (!isRemote(ctx)) return { url: path, local: true };
    var parts = split(path), route = parts[0];
    if (PAGE_ROUTES.indexOf(route) >= 0 || route.indexOf("/api/hub/") === 0) return { url: path, local: true };
    if (has(BUNDLE, route)) return { url: "/api/hub/platform?" + q("h", ctx.h) + "&" + q("p", ctx.p), pick: BUNDLE[route] };
    if (route === "/api/live-follow") {
      var rest = parts[1].split("&").filter(function (kv) { return kv && !/^(h|p)(=|$)/.test(kv); });
      return { url: "/api/hub/live-follow?" + [q("h", ctx.h), q("p", ctx.p)].concat(rest).join("&") };
    }
    if (has(READS, route)) return { url: "/api/hub/get?" + q("h", ctx.h) + "&" + q("path", path) };
    return { url: null, error: route + " is " + NOT_HERE };
  }

  // the program editor's writes, as hub.js editorVerb maps them
  function editorWrite(route, b) {
    var verb = null, args = {};
    if (route === "/api/draft/check") verb = "draft-check";
    else if (route === "/api/draft/submit") verb = "draft-submit";
    else if (route === "/api/whatif") verb = "whatif";
    else if (route === "/api/draft") verb = b.op === "save" ? "draft-save" : b.op === "delete" ? "draft-delete" : null;
    if (!verb) return null;
    Object.keys(b).forEach(function (k) { if (k !== "p" && k !== "op") args[k] = b[k]; });
    return { verb: verb, args: args };
  }
  // POST path + body → {url, body, local: true} | {url: "/api/hub/action", body: {h, p, verb, args[, confirm]}} | {url: null, error}
  function write(path, body, ctx) {
    if (!isRemote(ctx)) return { url: path, body: body, local: true };
    var route = split(path)[0], b = body && typeof body === "object" ? body : {}, m = null;
    if (HUB_MARKS.indexOf(route) >= 0) { // 4.12 S010j: the hub keeps these per machine/project; nothing goes there
      var mb = { h: has(b, "h") ? b.h : ctx.h };
      Object.keys(b).forEach(function (k) { if (k !== "h") mb[k] = b[k]; });
      if (!has(mb, "p")) mb.p = str(ctx.p);
      return { url: path, body: mb, local: true };
    }
    if (route === "/api/action") {
      m = { verb: str(b.action), args: b.args && typeof b.args === "object" ? b.args : {} };
    } else if (has(WRITES, route)) {
      var args = {};
      // a cloud create carries its confirm inside the verb's args (server.py cloud_args); the others at the top
      Object.keys(b).forEach(function (k) { if (k !== "p" && (k !== "confirm" || route === "/api/cloud")) args[k] = b[k]; });
      m = { verb: WRITES[route], args: args };
    } else {
      m = editorWrite(route, b);
    }
    if (!m || !m.verb) return { url: null, error: route + " is " + NOT_HERE };
    var out = { h: ctx.h, p: str(ctx.p), verb: m.verb, args: m.args };
    if (b.confirm !== undefined) out.confirm = b.confirm;
    return { url: "/api/hub/action", body: out };
  }

  // Can this page part be used at the effective level on a machine with this remote_api? null = yes;
  // {needs: <level>} the level it needs; {needs: "api"} Loopster 4.12 on that machine; {needs: "unknown"} no such part.
  function allowed(part, level, remoteApi) {
    if (!has(FEATURES, part)) return { needs: "unknown" };
    var f = FEATURES[part], have = has(LEVELS, level) ? LEVELS[level] : 0;
    if (have < LEVELS[f.level]) return { needs: f.level };
    if ((Number(remoteApi) || 1) < f.api) return { needs: "api" };
    return null;
  }

  // ---------- the page's calls for the selected project (4.12 S010c, HUB-REMOTE.md § 5.2) ----------
  function queryP(path) {
    var m = /(?:^|&)p=([^&]*)/.exec(split(path)[1]);
    if (!m) return "";
    try { return decodeURIComponent(m[1]); } catch (e) { return ""; }
  }
  function failed(status, error) { return { status: status, ok: false, data: { ok: false, error: error } }; }
  // the hub's answer as the local route would give it: the bundle's part, the action's `result`, else as it came
  function answer(m, status, ok, d) {
    d = d && typeof d === "object" ? d : {};
    if (ok && m.pick) {
      var part = d[m.pick];
      if (part === undefined || part === null) {
        return failed(502, d.error ? str(d.error) : "No answer from " + m.h + " for this yet. Try again in a moment.");
      }
      return { status: status, ok: true, data: part };
    }
    if (ok && m.action && has(d, "result")) {
      var res = d.result && typeof d.result === "object" ? d.result : { ok: true, result: d.result };
      return { status: status, ok: res.ok !== false, data: res };
    }
    return { status: status, ok: ok && d.ok !== false, data: d };
  }
  // One call of the page: fetchFn(url, init) with the page's headers → Promise {status, ok, data}. A local project's
  // call is fetched as it is; a remote one through the hub route read()/write() name, the project taken from the
  // body's or the path's own `p` (else ctx.p). Never rejects.
  function request(fetchFn, method, path, body, ctx, headers) {
    var post = method === "POST", m, url, init = { method: post ? "POST" : "GET", headers: headers, credentials: "same-origin" };
    if (!isRemote(ctx)) {
      url = path; m = {};
      if (post) init.body = JSON.stringify(body || {});
    } else {
      var p = (post && body && typeof body === "object" && body.p) || queryP(path) || (ctx && ctx.p);
      var c = { h: ctx.h, p: p };
      m = post ? write(path, body, c) : read(path, c);
      if (!m.url) return Promise.resolve(failed(0, m.error));
      url = m.url; m.h = c.h; m.action = post;
      if (post) init.body = JSON.stringify(m.body);
    }
    return Promise.resolve().then(function () { return fetchFn(url, init); }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) { return answer(m, r.status, r.ok, d); });
    }, function (e) { return failed(0, (e && e.message) || "network error"); });
  }

  // ---------- the Machine and Project pickers (4.12 S010b, HUB-REMOTE.md § 5.1) ----------
  var NAME_RE = /^[A-Za-z0-9._-]{1,64}$/, ID_RE = /^[A-Za-z0-9._-]{1,200}$/;
  var LEVEL_WORDS = { off: "Read-only", view: "See only", actions: "Runner controls", full: "Full control" };
  function hostsOf(body) { return body && Array.isArray(body.hosts) ? body.hosts : []; }
  // /api/hub/hosts → [{h, name, state: ok|error|wait, level, levelWords, remoteApi, title}], this machine first
  function machineRows(body) {
    var out = [{ h: LOCAL, name: "This machine", state: "ok", level: null, levelWords: "", remoteApi: null,
                 title: "The projects on the computer that runs this page" }];
    hostsOf(body).forEach(function (c) {
      if (!c || c.local || !NAME_RE.test(str(c.name)) || c.name === LOCAL) return;
      var level = has(LEVEL_WORDS, c.level) ? c.level : "off";
      var state = c.ok ? "ok" : c.error ? "error" : "wait";
      var name = str(c.label || c.host_label) || c.name;
      var title = name + ": " + (state === "ok" ? "reachable" : state === "error" ? "cannot be reached (" + str(c.error) + ")" :
        "not read yet") + " · " + LEVEL_WORDS[level];
      out.push({ h: c.name, name: name, state: state, level: level, levelWords: LEVEL_WORDS[level],
                 remoteApi: Number(c.remote_api) || 1, title: title, updated: Number(c.updated) || null });
    });
    return out;
  }
  // the Project picker's rows for machine h: this machine's /api/platforms rows as they are, else that machine's
  // projects from its hub card, each a copy marked with h
  function projectRows(h, localRows, body) {
    if (!isRemote({ h: h })) return localRows;
    var card = hostsOf(body).filter(function (c) { return c && !c.local && c.name === h; })[0];
    var list = card && Array.isArray(card.platforms) ? card.platforms : [];
    return list.filter(function (p) { return p && ID_RE.test(str(p.id)); }).map(function (p) {
      var o = {}; Object.keys(p).forEach(function (k) { o[k] = p[k]; }); o.h = h; return o;
    });
  }
  function hashParts(hash) { return str(hash).replace(/^#/, "").split("&").filter(function (x) { return x; }); }
  // "#h=<machine>&p=<id>…" → {h, p}; null when the address names no remote project
  function parseAddress(hash) {
    var h = null, p = null;
    hashParts(hash).forEach(function (kv) {
      var i = kv.indexOf("="), k = i < 0 ? kv : kv.slice(0, i), v = i < 0 ? "" : kv.slice(i + 1);
      try { v = decodeURIComponent(v); } catch (e) { v = ""; }
      if (k === "h") h = v; else if (k === "p") p = v;
    });
    if (!h || !p || h === LOCAL || !NAME_RE.test(h) || !ID_RE.test(p)) return null;
    return { h: h, p: p };
  }
  // the address for project p on machine h: h and p first for a remote project, gone for a local one; the rest stays
  function addressHash(hash, h, p) {
    var rest = hashParts(hash).filter(function (kv) { return !/^(h|p)(=|$)/.test(kv); });
    var parts = isRemote({ h: h }) ? [q("h", h), q("p", p)].concat(rest) : rest;
    return parts.length ? "#" + parts.join("&") : "";
  }

  // ---------- where a remote project runs and what may be done there (4.12 S010d, HUB-REMOTE.md § 5.3, § 5.6) ----------
  // "<project> on <machine> · <level words> · updated <n> s ago"; "" for this machine. row: a machineRows row; now: s
  function whereLine(project, row, now) {
    if (!row || !isRemote(row)) return "";
    var u = Number(row.updated), when = u ? "updated " + Math.max(0, Math.round(Number(now) - u)) + " s ago" : "not read yet";
    return str(project) + " on " + str(row.name || row.h) + " · " + (row.levelWords || LEVEL_WORDS.off) + " · " + when;
  }
  // the one lock line for a page part the level or the machine's Loopster does not allow; null = allowed (or no such part)
  function lockText(part, level, remoteApi, machine) {
    var a = allowed(part, level, remoteApi);
    if (!a || a.needs === "unknown") return null;
    if (a.needs === "api") return "Needs Loopster 4.12 on " + machine + ": run `loopster update` there.";
    return "Needs '" + LEVEL_WORDS[a.needs] + "' on both sides. On " + machine + ": `loopster policy set remote_control " +
      a.needs + "`; on this hub: the machine's card.";
  }
  // the headers of a read the page fetches itself: /api/hub/get needs the token (4.12 S011); this machine's are unchanged
  function readHeaders(headers, token, ctx) {
    if (!isRemote(ctx) || !token) return headers;
    var o = {}; Object.keys(headers || {}).forEach(function (k) { o[k] = headers[k]; });
    o["X-Loop-Token"] = token;
    return o;
  }
  // policy keys only the machine itself may change; with a key, null when it is not one of them
  var MACHINE_ONLY = ["remote_control", "channel"];
  function machineOnlyText(machine, key) {
    if (key !== undefined && MACHINE_ONLY.indexOf(key) < 0) return null;
    return "Only someone on " + machine + " can change this.";
  }

  return { LOCAL: LOCAL, whereLine: whereLine, lockText: lockText, MACHINE_ONLY: MACHINE_ONLY, machineOnlyText: machineOnlyText, LEVEL_WORDS: LEVEL_WORDS, machineRows: machineRows, projectRows: projectRows,
           parseAddress: parseAddress, addressHash: addressHash, LEVELS: LEVELS, READS: READS, BUNDLE: BUNDLE, PAGE_ROUTES: PAGE_ROUTES, WRITES: WRITES,
           FEATURES: FEATURES, CHAT_SEND_VERB: CHAT_SEND_VERB, isRemote: isRemote, read: read, write: write,
           allowed: allowed, request: request, readHeaders: readHeaders };
});
