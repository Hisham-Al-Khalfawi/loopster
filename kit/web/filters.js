/* Loopster web dashboard: the filters of the Finished steps, Logs and Step dialogs and of the tree's filter bar
   (OWNER-UX § 6j, 4.4 S009). Plain script, no library, no build step. Every filter set has a clear-all, the count
   "showing N of M", its state remembered per browser (localStorage) and reflected in the deep link
   (#dlg=finished&rung=opus-high&…; the tree's own items tq, tstate, trung, ttopic, tattn sit next to it).
   Filtering is client side over loaded data; only Logs older than the page's window come from the server
   (/api/log since / until / kind). Pure helpers only, exported for the node tests. Browser: window.LoopFilters.
   Node tests: module.exports. */
(function (root, factory) {
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.LoopFilters = api;
})(typeof window !== "undefined" ? window : null, function () {
  "use strict";

  // filter sets: their keys (also the deep-link item names) and the localStorage key
  var SETS = {
    finished: { store: "loopster.filter.finished", keys: ["phase", "topic", "rung", "outcome", "from", "to", "dmin", "dmax", "pace", "tmin", "tmax", "q", "hlate", "hretry", "hup", "prov", "provany"] },
    logs: { store: "loopster.filter.logs", keys: ["kind", "phase", "sid", "from", "to", "q"] },
    step: { store: "loopster.filter.step", keys: ["st", "att", "path"] },
    tree: { store: "loopster.filter.tree", keys: ["tq", "tstate", "trung", "ttopic", "tattn"] },
    // 4.5 S009l (OWNER-UX § 6k.2): the Warnings dialog, pin and hub list (warnlist.js view)
    warnings: { store: "loopster.filter.warnings", keys: ["wproj", "wkind", "wsev", "wseen"] }
  };
  function set(name) { return SETS[name] || { keys: [] }; }
  function empty(name) { var o = {}; set(name).keys.forEach(function (k) { o[k] = ""; }); return o; }
  function clean(name, f) {
    var o = empty(name);
    if (f && typeof f === "object") set(name).keys.forEach(function (k) { if (f[k] !== undefined && f[k] !== null) o[k] = String(f[k]).trim(); });
    return o;
  }
  function active(name, f) { return set(name).keys.filter(function (k) { return f && f[k]; }).length; }
  function countText(n, m) { return "showing " + n + " of " + m; }

  // ---------- deep link and memory ----------
  function hashItems(h) { return String(h || "").replace(/^#/, "").split("&").filter(function (x) { return x; }); }
  function dec(v) { try { return decodeURIComponent(v); } catch (e) { return v; } }
  function fromHash(h, name) { // the set's items in the address; null when it holds none
    var keys = set(name).keys, o = null;
    hashItems(h).forEach(function (x) {
      var i = x.indexOf("="); if (i < 0) return;
      var k = x.slice(0, i);
      if (keys.indexOf(k) >= 0) { o = o || empty(name); o[k] = dec(x.slice(i + 1)).trim(); }
    });
    return o;
  }
  function withHash(h, name, f) { // the address with the set's items replaced by f (empty values left out)
    var keys = set(name).keys;
    var rest = hashItems(h).filter(function (x) { var i = x.indexOf("="); return keys.indexOf(i < 0 ? x : x.slice(0, i)) < 0; });
    keys.forEach(function (k) { if (f && f[k]) rest.push(k + "=" + encodeURIComponent(f[k])); });
    return rest.length ? "#" + rest.join("&") : "";
  }
  function items(name, f) { var o = {}; set(name).keys.forEach(function (k) { if (f && f[k]) o[k] = f[k]; }); return o; }
  function restore(name, stored, h) { // the deep link wins over the browser's memory
    var x = fromHash(h, name);
    if (x) return x;
    var v = null;
    try { v = typeof stored === "string" ? JSON.parse(stored) : stored; } catch (e) { v = null; }
    return clean(name, v);
  }

  // ---------- values ----------
  function amount(s) { // "250k", "1.5M", "2000" → a number; "" or nonsense → null
    var m = /^\s*(\d+(?:\.\d+)?)\s*([kKmM]?)\s*$/.exec(String(s === undefined || s === null ? "" : s));
    if (!m) return null;
    return parseFloat(m[1]) * (m[2] === "" ? 1 : /k/i.test(m[2]) ? 1e3 : 1e6);
  }
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function localStamp(ts, tzMin) { // epoch s → "YYYY-MM-DDTHH:MM" in a zone given as minutes east of UTC
    if (typeof ts !== "number" || !isFinite(ts)) return "";
    var d = new Date((ts + (tzMin || 0) * 60) * 1000);
    return d.getUTCFullYear() + "-" + pad(d.getUTCMonth() + 1) + "-" + pad(d.getUTCDate()) + "T" + pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes());
  }
  function stampEpoch(s, tzMin) { // the inverse: "YYYY-MM-DD[THH:MM]" in that zone → epoch s; null when not a date
    var m = /^(\d{4})-(\d\d)-(\d\d)(?:[T ](\d\d):(\d\d))?$/.exec(String(s || "").trim());
    if (!m) return null;
    return Date.UTC(+m[1], +m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0)) / 1000 - (tzMin || 0) * 60;
  }
  function inRange(stamp, from, to) { // date-only bounds take the whole day
    if (!stamp) return !from && !to;
    if (from && stamp < (from.length === 10 ? from + "T00:00" : from)) return false;
    if (to && stamp > (to.length === 10 ? to + "T23:59" : to)) return false;
    return true;
  }
  function has(hay, q) { return !q || String(hay || "").toLowerCase().indexOf(String(q).toLowerCase()) >= 0; }
  function num(x) { return typeof x === "number" && isFinite(x); }

  // ---------- Finished steps ----------
  var OUTCOMES = [["first", "done first try"], ["retried", "retried"], ["escalated", "escalated"]];
  function outcome(o) { // escalated: finished on a stronger rung than tagged; retried: more than one attempt
    if (o.final_rung && o.rung && o.final_rung !== o.rung) return "escalated";
    if ((o.attempts || 0) > 1) return "retried";
    return "first";
  }
  function finMatch(o, f, tzMin) {
    if (!f) return true;
    if (f.phase && o.prog !== f.phase) return false;
    if (f.topic && o.phase !== f.topic) return false;
    if (f.rung && (o.final_rung || o.rung) !== f.rung && o.rung !== f.rung) return false;
    if (f.outcome && outcome(o) !== f.outcome) return false;
    // 4.5 S009c (OWNER-UX § 6f.1): the "How it went" chips read the step's report (o.how, step_report.summary)
    if (f.hlate && !(o.how && o.how.verdict === "late")) return false;
    if (f.hretry && !(o.how && o.how.retried)) return false;
    if (f.hup && !(o.how && o.how.upgraded)) return false;
    if ((f.from || f.to) && !inRange(localStamp(o.ended, tzMin), f.from, f.to)) return false;
    var mins = num(o.secs) ? o.secs / 60 : null, a = amount(f.dmin), b = amount(f.dmax);
    if ((a !== null || b !== null) && mins === null) return false;
    if (a !== null && mins < a) return false;
    if (b !== null && mins > b) return false;
    if (f.pace) {
      if (!num(o.pace)) return false;
      if (f.pace === "faster" && !(o.pace >= 1)) return false;
      if (f.pace === "slower" && !(o.pace < 1)) return false;
    }
    var ta = amount(f.tmin), tb = amount(f.tmax);
    if ((ta !== null || tb !== null) && !num(o.tokens)) return false;
    if (ta !== null && o.tokens < ta) return false;
    if (tb !== null && o.tokens > tb) return false;
    if (f.q && !has(o.id + " " + (o.name || ""), f.q)) return false;
    if (f.prov && !provMatch(o, f.prov, f.provany)) return false;
    return true;
  }
  // FEATURES § 23.4 (4.10 S023): the step's finishing provider is one of the chosen ids ("openai,deepseek");
  // with provany, any attempt on one of them is enough
  function provMatch(o, prov, any) {
    var want = String(prov || "").split(",").map(function (v) { return v.trim(); }).filter(function (v) { return v; });
    if (!want.length) return true;
    if (o.provider && want.indexOf(o.provider) >= 0) return true;
    if (!any) return false;
    return (Array.isArray(o.providers) ? o.providers : []).some(function (a) { return a && want.indexOf(a.provider) >= 0; });
  }
  function provOptions(rows, names) { // [[id, short name, option class]] of the providers in the rows (finishing or any attempt)
    var seen = {}, order = ["claude", "openai", "google", "qwen", "deepseek", "openrouter", "local"];
    (rows || []).forEach(function (o) {
      if (o && o.provider) seen[o.provider] = 1;
      (o && Array.isArray(o.providers) ? o.providers : []).forEach(function (a) { if (a && a.provider) seen[a.provider] = 1; });
    });
    return Object.keys(seen).sort(function (a, b) {
      var i = order.indexOf(a), j = order.indexOf(b);
      return (i < 0 ? 99 : i) - (j < 0 ? 99 : j) || (a < b ? -1 : 1);
    }).map(function (id) {
      var r = names && names[id] && typeof names[id] === "object" ? names[id] : {};
      return [id, String(r.short || id), typeof r.slot === "number" ? "prov-opt prov-s" + r.slot : "prov-opt"];
    });
  }

  // ---------- Logs ----------
  // event kinds the filter offers (OWNER-UX § 6j and its 4.3 refinement), each a set of loopster.log event types
  var LOG_KINDS = [
    ["step_done", "step done", ["step_done"]],
    ["attempt", "attempt start and end", ["iteration_start", "iteration_end", "continue"]],
    ["escalation", "escalation", ["escalation", "fable_fallback"]],
    ["usage_wait", "wait: usage limit", ["usage_wait"]],
    ["waiting_blocked", "wait: on blocked steps", ["waiting_blocked"]],
    ["env_fault", "environment fault", ["env_fault", "same_fault", "connection"]],
    ["owner", "owner action (queue, start, archive, trial)", ["program_queued", "program_started", "program_archived", "trial"]],
    ["blocked", "blocked", ["blocked", "blocked_check"]],
    ["skip_ahead", "skip ahead", ["skip_ahead"]],
    ["unblocked", "unblocked", ["unblocked"]],
    ["park", "park / unpark", ["unpark", "park_failed"]],
    ["gate_open", "gate open", ["gate_open"]],
    ["gate_answered", "gate answered", ["gate_answered"]],
    ["gate_default", "gate default taken", ["gate_default"]],
    ["stop", "stop and start", ["stop", "loop_start"]],
    ["errors", "errors only", ["stuck", "env_fault", "blocked", "waiting_blocked", "park_failed", "deferred", "no_progress", "same_fault", "error"]]
  ];
  function kindTypes(kind) {
    for (var i = 0; i < LOG_KINDS.length; i++) if (LOG_KINDS[i][0] === kind) return LOG_KINDS[i][2];
    return kind ? [kind] : [];
  }
  function stepIn(id, want) { // the step itself or one inserted under it (S009a, S009dx, S009a1)
    if (!want) return true;
    if (!id) return false;
    id = String(id); want = String(want).trim();
    return id.toLowerCase() === want.toLowerCase() || (id.indexOf(want) === 0 && /^[a-z][a-z0-9]*$/.test(id.slice(want.length)));
  }
  function logMatch(e, f, ctx) { // ctx: {tz, stepOf(e)}
    if (!f) return true;
    if (f.kind && kindTypes(f.kind).indexOf(e.type) < 0) return false;
    if (f.phase && e.program !== f.phase) return false;
    if (f.sid && !stepIn(ctx && ctx.stepOf ? ctx.stepOf(e) : e.step, f.sid)) return false;
    if ((f.from || f.to) && !inRange(localStamp(e.t, ctx && ctx.tz), f.from, f.to)) return false;
    if (f.q && !has((e.program || "") + " " + (e.type || "") + " " + (e.text || ""), f.q)) return false;
    return true;
  }
  // the /api/log query for events older than the loaded window: null when the window already holds everything
  // the filter could match (it starts at the beginning of the log, or the time range ends inside it)
  function olderQuery(f, oldest, full, tzMin) {
    if (!f || !full || !num(oldest) || !(f.kind || f.from || f.to || f.sid || f.phase || f.q)) return null;
    var since = f.from ? stampEpoch(f.from, tzMin) : null;
    if (since !== null && since >= oldest) return null;
    var q = "&until=" + Math.floor(oldest);
    if (since !== null) q += "&since=" + Math.floor(since);
    if (f.kind) q += "&kind=" + encodeURIComponent(kindTypes(f.kind).join(","));
    return q;
  }

  // ---------- Step dialog ----------
  var PROGRESS_STATUSES = ["DONE", "CONTINUE", "INCOMPLETE", "FAILED", "ENV_FAULT", "WAITING", "STUCK"];
  function progAttempts(entries) { // attempt number of each entry: a new attempt starts after INCOMPLETE or FAILED
    var n = 1;
    return (entries || []).map(function (e) {
      var a = n;
      if (e && (e.status === "INCOMPLETE" || e.status === "FAILED")) n++;
      return a;
    });
  }
  function progMatch(e, attempt, f) {
    if (!f) return true;
    if (f.st && e.status !== f.st) return false;
    if (f.att && String(attempt) !== String(f.att)) return false;
    return true;
  }
  function commitMatch(c, f) { // by file path text (the subject too while commits carry no file list)
    if (!f || !f.path) return true;
    return has((Array.isArray(c.files) ? c.files.join(" ") : "") + " " + (c.subject || ""), f.path);
  }

  // ---------- tree ----------
  var TREE_STATES = ["running", "waiting", "blocked", "parked", "pending", "done", "deferred"];
  var ATTN_STATES = ["waiting", "blocked", "parked", "deferred", "stuck", "gate", "env_fault"];
  function treeMatch(o, f, ctx) { // ctx: {topic, prog, marks: problem marks of the step (["blocked", "parked", …])}
    if (!f) return true;
    var marks = (ctx && ctx.marks) || [];
    if (f.tstate) {
      var st = o.state === "finishing" ? "running" : o.state;
      if (st !== f.tstate && marks.indexOf(f.tstate) < 0) return false;
    }
    if (f.trung && o.rung !== f.trung && o.final_rung !== f.trung) return false;
    if (f.ttopic && (ctx && ctx.topic) !== f.ttopic) return false;
    if (f.tattn && ATTN_STATES.indexOf(o.state) < 0 && !marks.some(function (m) { return ATTN_STATES.indexOf(m) >= 0; })) return false;
    if (f.tq && !has(o.id + " " + (o.name || "") + " " + ((ctx && ctx.prog) || "") + " " + ((ctx && ctx.topic) || ""), f.tq)) return false;
    return true;
  }

  // ---------- Overview page filter bar (4.8 S010, FEATURES § 19.1) ----------
  // Kept in the URL query (not the hash): range (24h, 7d default, 30d, 90d, all) or from/to (YYYY-MM-DD in the
  // display zone; they win over range, as /api/overview does), server (local = this machine), provider, project;
  // one value each, "all" = no filter. overview.js turns the same query into the /api/overview request.
  var OV_RANGES = [{ value: "24h", label: "last 24 hours" }, { value: "7d", label: "last 7 days" },
    { value: "30d", label: "last 30 days" }, { value: "90d", label: "last 90 days" }, { value: "all", label: "all the history" }];
  var OV_KEYS = ["range", "from", "to", "server", "provider", "project"];
  var OV_DATE = /^\d{4}-\d{2}-\d{2}$/, OV_NAME = /^[A-Za-z0-9._:@-]{1,120}$/;
  function ovPairs(search) {
    return String(search || "").replace(/^\?/, "").split("&").filter(function (x) { return x; }).map(function (kv) {
      var i = kv.indexOf("="), k = i < 0 ? kv : kv.slice(0, i), v = i < 0 ? "" : kv.slice(i + 1);
      return { raw: kv, k: dec(k), v: dec(v.replace(/\+/g, " ")) };
    });
  }
  function ovFilters(search) {
    var f = { range: "7d", from: "", to: "", server: "all", provider: "all", project: "all" }, seen = {};
    ovPairs(search).forEach(function (p) {
      if (OV_KEYS.indexOf(p.k) < 0 || seen[p.k] || !p.v) return;
      var ok = p.k === "range" ? OV_RANGES.some(function (r) { return r.value === p.v; })
        : p.k === "from" || p.k === "to" ? OV_DATE.test(p.v) : OV_NAME.test(p.v);
      if (!ok) return;
      seen[p.k] = true; f[p.k] = p.v;
    });
    if (f.from || f.to) f.range = "custom";
    return f;
  }
  // The URL query with KEY set to VALUE ("all", "" and the default range leave it out); a range clears from/to and
  // a date clears the range. Other items of the query stay in place.
  function ovSet(search, key, value) {
    var drop = [key];
    if (key === "range") drop.push("from", "to");
    if (key === "from" || key === "to") drop.push("range");
    var parts = ovPairs(search).filter(function (p) { return drop.indexOf(p.k) < 0; }).map(function (p) { return p.raw; });
    if (value && value !== "all" && !(key === "range" && value === "7d")) parts.push(encodeURIComponent(key) + "=" + encodeURIComponent(value));
    return parts.length ? "?" + parts.join("&") : "";
  }
  function ovActive(f) {
    if (!f) return 0;
    return (f.range !== "7d" ? 1 : 0) + ["server", "provider", "project"].filter(function (k) { return f[k] && f[k] !== "all"; }).length;
  }
  function ovRangeText(f) {
    f = f || {};
    if (f.from || f.to) return f.from && f.to ? f.from + " to " + f.to : f.from ? "since " + f.from : "up to " + f.to;
    var r = OV_RANGES.filter(function (x) { return x.value === f.range; })[0] || OV_RANGES[1];
    return r.value === "all" ? r.label : "the " + r.label;
  }
  // Choices of the server, provider and project lists from an /api/overview answer; "all" first, the chosen value
  // always kept (a filter that matches nothing must stay visible to be cleared).
  function ovOptions(d, f) {
    d = d && typeof d === "object" ? d : {};
    f = f || {};
    function arr(x) { return Array.isArray(x) ? x.filter(function (o) { return o && typeof o === "object"; }) : []; }
    function str(v) { return typeof v === "string" ? v : v === null || v === undefined ? "" : String(v); }
    var server = [{ value: "all", label: "all servers" }], provider = [{ value: "all", label: "all providers" }],
      project = [{ value: "all", label: "all projects" }];
    var srv = arr(d.servers).map(function (s) {
      var local = !!s.local || s.name === "local";
      return { value: local ? "local" : str(s.name), label: local ? "This machine" : str(s.label || s.name), local: local };
    }).filter(function (o) { return o.value; });
    srv.sort(function (a, b) { return (a.local ? 0 : 1) - (b.local ? 0 : 1); });
    srv.forEach(function (o) { server.push({ value: o.value, label: o.label }); });
    var names = {}, ids = [];
    function addProv(id, name) {
      id = str(id); if (!id) return;
      if (ids.indexOf(id) < 0) ids.push(id);
      if (name) names[id] = str(name);
    }
    arr(d.providers).forEach(function (p) { addProv(p.provider, p.name); });
    arr(d.models).forEach(function (m) { addProv(m.provider); });
    arr(d.accounts).forEach(function (a) { addProv(a.provider); });
    arr(d.projects).forEach(function (c) { (Array.isArray(c.providers) ? c.providers : []).forEach(function (p) { addProv(p); }); });
    ids.sort().forEach(function (id) { provider.push({ value: id, label: names[id] || id }); });
    arr(d.projects).map(function (c) {
      var local = !c.server || c.server === "local", name = str(c.name) || str(c.id);
      return { value: str(c.id), label: local ? name : name + " (" + str(c.server) + ")" };
    }).filter(function (o) { return o.value; }).sort(function (a, b) { return a.label.localeCompare(b.label); })
      .forEach(function (o) { if (!project.some(function (x) { return x.value === o.value; })) project.push(o); });
    [[server, "server"], [provider, "provider"], [project, "project"]].forEach(function (x) {
      var v = f[x[1]];
      if (v && v !== "all" && !x[0].some(function (o) { return o.value === v; })) x[0].push({ value: v, label: v });
    });
    return { server: server, provider: provider, project: project };
  }

  // ---------- project page filters (4.8 S013, FEATURES § 19.3) ----------
  // The Providers, Models and People panels take the range and provider filters of § 19.1, kept in the URL query
  // as range, from, to and provider (server and project do not apply). Default range: all the history (the
  // snapshot's rows; no extra request), so "7d" is written to the URL like any other range.
  var PG_KEYS = ["range", "from", "to", "provider"];
  function pgFilters(search) {
    var f = ovFilters(String(search || "").replace(/^\?/, "") + "&range=all"); // the first valid range wins
    return { range: f.range, from: f.from, to: f.to, provider: f.provider };
  }
  function pgSet(search, key, value) {
    if (PG_KEYS.indexOf(key) < 0) return search || "";
    var drop = [key];
    if (key === "range") drop.push("from", "to");
    if (key === "from" || key === "to") drop.push("range");
    var parts = ovPairs(search).filter(function (p) { return drop.indexOf(p.k) < 0; }).map(function (p) { return p.raw; });
    if (value && value !== "all") parts.push(encodeURIComponent(key) + "=" + encodeURIComponent(value));
    return parts.length ? "?" + parts.join("&") : "";
  }
  function pgDefault(f) { return !f || (f.range === "all" && !f.from && !f.to && (!f.provider || f.provider === "all")); }
  // The /api/overview request of one local project under filters F (one aggregate with the Overview page).
  function pgQuery(pid, f) {
    f = f || {};
    var q = ["project=" + encodeURIComponent(pid), "server=local"];
    if (f.from || f.to) { if (f.from) q.push("from=" + f.from); if (f.to) q.push("to=" + f.to); }
    else q.push("range=" + encodeURIComponent(f.range || "all"));
    if (f.provider && f.provider !== "all") q.push("provider=" + encodeURIComponent(f.provider));
    return "/api/overview?" + q.join("&");
  }
  // The page's own query items, without the § 19.3 filters (the "?p=<id>" link of other pages).
  function pgKeep(search) {
    return ovPairs(search).filter(function (p) { return PG_KEYS.indexOf(p.k) >= 0; }).map(function (p) { return p.raw; });
  }

  return { OV_RANGES: OV_RANGES, ovFilters: ovFilters, ovSet: ovSet, pgFilters: pgFilters, pgSet: pgSet, pgDefault: pgDefault,
    pgQuery: pgQuery, pgKeep: pgKeep, ovActive: ovActive, ovRangeText: ovRangeText, ovOptions: ovOptions,
    SETS: SETS, empty: empty, clean: clean, active: active, countText: countText, fromHash: fromHash,
    withHash: withHash, items: items, restore: restore, amount: amount, localStamp: localStamp, stampEpoch: stampEpoch,
    inRange: inRange, OUTCOMES: OUTCOMES, outcome: outcome, finMatch: finMatch, provMatch: provMatch, provOptions: provOptions, LOG_KINDS: LOG_KINDS, kindTypes: kindTypes,
    stepIn: stepIn, logMatch: logMatch, olderQuery: olderQuery, PROGRESS_STATUSES: PROGRESS_STATUSES,
    progAttempts: progAttempts, progMatch: progMatch, commitMatch: commitMatch, TREE_STATES: TREE_STATES,
    ATTN_STATES: ATTN_STATES, treeMatch: treeMatch };
});
