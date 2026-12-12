/* Loop hub page (4.1 S023, FEATURES § 10.4): a card per host (platforms, runners, progress, waits, errors),
   a cross-host progress chart, and a drill-down into one platform of one host (status, steps, log).
   Data: GET /api/hub/hosts and GET /api/hub/platform?h=&p= (read-only). Remote control (4.1 S037, FEATURES § 12.7):
   a host whose effective level is `actions` or `full` gets the runner and Schedule buttons in its drill-down; every
   read and change goes through POST /api/hub/action with the write token (sessionStorage, as on the local page),
   each behind a confirm dialog. A `full` host also gets settings, presets, overrides, requests, the queue, upgrade,
   autostart and the notification test (S037b) and the program editor (S037c: editor.js with a context whose reads and
   writes are hub verbs). An `off` host keeps the read-only statement.
   Remote strings are untrusted: textContent only; no remote value becomes a link, a URL or a style.
   Plain script, no library, no build step (CSP unchanged). Browser: window.LoopHub; Node tests: module.exports
   (pure helpers only). Tests: tests/hub.test.mjs, tests/test_hub_page.py. */
(function (root, factory) {
  var api = factory(root && root.document ? root : null);
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root && root.document) root.LoopHub = api;
})(typeof window !== "undefined" ? window : this, function (win) {
  "use strict";
  var SVGNS = "http://www.w3.org/2000/svg";
  var HOSTS_EVERY = 5000, PLATFORM_EVERY = 10000;
  var RO_ALL = "Hosts are read-only unless both this hub and the remote machine allow control; each card shows its level.";
  var LEVEL_TEXT = {
    off: "Read-only: nothing on this machine can be changed from here.",
    view: "See everything, change nothing: you can read its Live screen, sessions and chat, but not change anything.",
    actions: "Runner controls: pause, resume, stop, kill and the schedule.",
    full: "Full control: settings, requests, the queue and the program editor too. This can run code on that machine."
  };
  var SS_TOKEN = "loopster.token"; // the same key as the local page: one server, one token
  var NOT_TOKEN = "Not a token: it holds characters a token never has (paste only the part after #token=)"; // tokencheck.js MSG

  // ---------- pure helpers (Node tests) ----------
  function num(v) { return typeof v === "number" && isFinite(v); }
  function str(v) { return typeof v === "string" ? v : v === null || v === undefined ? "" : String(v); }
  function frac(done, total) { return num(done) && num(total) && total > 0 ? Math.max(0, Math.min(1, done / total)) : 0; }
  function pace(r) { // expected ÷ actual: above 1 = faster than expected
    if (!num(r) || r <= 0) return "–";
    var p = Math.round((r - 1) * 100);
    return r.toFixed(2) + "× (" + (p === 0 ? "on time" : Math.abs(p) + "% " + (p > 0 ? "faster" : "slower")) + ")";
  }
  function ago(secs) {
    if (!num(secs)) return "never";
    secs = Math.max(0, Math.round(secs));
    if (secs < 60) return secs + " s ago";
    if (secs < 3600) return Math.floor(secs / 60) + " min ago";
    return Math.floor(secs / 3600) + " h " + Math.floor(secs % 3600 / 60) + " min ago";
  }
  function when(ts) { // viewer's own zone; the host's zone is on its card
    if (!num(ts) || ts <= 0) return "–";
    var d = new Date(ts * 1000);
    function p2(n) { return (n < 10 ? "0" : "") + n; }
    return ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][d.getDay()] + " " + d.getDate() + " " +
      ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][d.getMonth()] + " " +
      p2(d.getHours()) + ":" + p2(d.getMinutes());
  }
  function hostName(h) { return str(h && (h.label || h.name)) || "?"; }
  // A host's effective control level (the lower of hosts.conf `control` and the remote's cap, computed by the
  // server as `level`); anything unknown is off. The local machine has none: it is changed from its own page.
  function levelOf(h) {
    if (!h || h.local) return null;
    return Object.prototype.hasOwnProperty.call(LEVEL_TEXT, h.level) ? h.level : "off";
  }
  function canControl(h) { var l = levelOf(h); return l === "actions" || l === "full"; }
  // The level statement of one host, and why it is lower than hosts.conf asks for.
  function roText(h) {
    if (h && h.local) return "This machine: change it from its own dashboard, not from the hub.";
    var lvl = levelOf(h), want = str(h && h.control) || "off", rank = { off: 0, view: 1, actions: 2, full: 3 };
    var t = LEVEL_TEXT[lvl];
    if ((rank[want] || 0) > rank[lvl]) {
      var cap = str(h && h.remote_control);
      t += " (hosts.conf asks for control = " + want + "; " + (rank[cap] === undefined ?
        "the remote machine does not report remote control, so it is off there)." : cap === "off" ?
        "the remote machine does not allow remote control: its remote_control setting is off)." :
        "the remote machine allows only " + cap + ": its remote_control setting).");
    }
    return t;
  }
  // The runner buttons for a remote controls view (`controls-show`): {id, label, verb, args, ask, why, step}.
  // `why` = why it cannot be used (null = usable); the remote's own capabilities decide which actions exist.
  function runnerButtons(view) {
    if (!view || typeof view !== "object") return [];
    var st = view.state || {}, acts = (view.capabilities && Array.isArray(view.capabilities.actions)) ? view.capabilities.actions : [];
    var cur = st.current && typeof st.current === "object" ? str(st.current.step) : "";
    function b(id, label, verb, args, ask) {
      return { id: id, label: label, verb: verb, args: args || {}, ask: ask || "confirm",
               why: acts.indexOf(verb) >= 0 ? null : "the remote kit does not offer " + verb };
    }
    var out = [b("stop", "Stop after step", "stop", {}, "confirm"), b("resume", "Resume", "resume", {}, "confirm")];
    out.push(st.stop_after_program ? b("sap-cancel", "Cancel stop after phase", "stop-after-program", { cancel: true }, "confirm")
      : b("sap", "Stop after phase", "stop-after-program", { program: "current" }, "confirm"));
    out.push(b("pause", "Pause…", "pause", {}, "pause"));
    if (st.hold) out.push(b("release", "Release", "release", {}, "confirm"));
    var k = b("kill", "Kill now…", "kill", {}, "kill");
    k.step = cur || null;
    if (!k.why && !(cur && st.runner_active)) k.why = "no step is running";
    out.push(k);
    return out;
  }
  function actionBody(h, p, verb, args, confirm) {
    var b = { h: h, p: p, verb: verb, args: args || {} };
    if (confirm !== undefined && confirm !== null) b.confirm = confirm;
    return b;
  }
  // One result line from a POST /api/hub/action answer {status, ok, data}.
  function actionResult(label, r) {
    var d = (r && r.data) || {};
    if (r && r.ok && d.ok !== false) {
      if (r.status === 202) return { ok: true, text: "✓ " + label + ": accepted; the remote runner applies it between attempts" };
      var res = d.result && typeof d.result === "object" ? d.result : {};
      var out = str(res.output || (res.result && typeof res.result === "string" ? res.result : "")).trim().split("\n")[0];
      return { ok: true, text: "✓ " + label + ": " + (out ? out.slice(0, 200) : "done") };
    }
    return { ok: false, text: "✗ " + label + " refused: " + (str(d.error).slice(0, 300) || "HTTP " + (r ? r.status : 0)) };
  }
  function tokenFrom(v) { // a pasted token, or a pasted address with #token=…
    var t = str(v).trim(), m = /(?:#|&|^)token=([^&\s]+)/.exec(t);
    if (m) { try { t = decodeURIComponent(m[1]); } catch (e) { t = m[1]; } }
    return t;
  }
  // The verb sets of hub.py (ACTION_VERBS / FULL_VERBS): the page offers a verb only at a level that allows it;
  // the hub and the remote check it again.
  var ACTION_VERBS = ["pause", "release", "resume", "stop", "stop-after-program", "kill", "schedule-add",
                      "schedule-cancel", "controls-show", "schedule-show"];
  var FULL_VERBS = ["control", "save-defaults", "note", "append-step", "defer", "undefer", "undo-step", "request-cancel",
                    "queue-reorder", "queue-hold", "queue-release", "queue-remove", "queue-restore", "queue-program",
                    "draft-save", "draft-delete", "draft-submit", "draft-check", "drafts", "draft-get", "draft-base",
                    "templates", "template", "undo-plan", "whatif", "upgrade", "autostart", "notify-test"];
  function verbAllowed(level, verb) {
    if (level === "full" && FULL_VERBS.indexOf(verb) >= 0) return true;
    return (level === "actions" || level === "full") && ACTION_VERBS.indexOf(verb) >= 0;
  }
  function list(a) { return Array.isArray(a) ? a : []; }
  // Settings groups in catalogue order, and one group's rows (formKeys = drawer.js LoopDrawer.formKeys).
  function settingGroups(view) {
    var out = [];
    list(view && view.catalogue).forEach(function (k) { if (k && typeof k.group === "string" && out.indexOf(k.group) < 0) out.push(k.group); });
    return out;
  }
  function settingRows(view, group, formKeys) {
    var vals = (view && view.values && typeof view.values === "object") ? view.values : {};
    return list(formKeys(list(view && view.catalogue), group)).map(function (k) {
      var v = vals[k.key] && typeof vals[k.key] === "object" ? vals[k.key] : {};
      var value = v.value !== undefined && v.value !== null ? str(v.value) : str(k.default);
      var source = str(v.source) || "default";
      return { key: k.key, value: value, source: source, def: str(k.default), type: str(k.type), choices: list(k.choices).map(str),
               applies: str(k.applies), changed: source !== "default" };
    });
  }
  function entrySlug(e) { return str(e).replace(/\.md$/, "").replace(/^[0-9]+-/, ""); }
  // Queue rows: queued (with the order for a move up / down; null = cannot move), held, removed; acts = verbs offered.
  function queueRows(view) {
    var q = (view && view.queue && typeof view.queue === "object") ? view.queue : {}, out = [];
    var queued = list(q.queued).map(str);
    function moved(i, j) { var o = queued.slice(), t = o[i]; o[i] = o[j]; o[j] = t; return o; }
    queued.forEach(function (e, i) {
      out.push({ entry: e, slug: entrySlug(e), state: "queued", acts: ["queue-hold", "queue-remove"],
                 order_up: i > 0 ? moved(i, i - 1) : null, order_down: i < queued.length - 1 ? moved(i, i + 1) : null });
    });
    list(q.held).forEach(function (e) { out.push({ entry: str(e), slug: entrySlug(e), state: "held", acts: ["queue-release", "queue-remove"], order_up: null, order_down: null }); });
    list(q.removed).forEach(function (e) { out.push({ entry: str(e), slug: entrySlug(e), state: "removed", acts: ["queue-restore"], order_up: null, order_down: null }); });
    return out;
  }
  function reqText(a) {
    if (!a || typeof a !== "object") return "";
    return Object.keys(a).filter(function (k) { return k !== "text"; }).map(function (k) {
      var v = a[k]; return k + "=" + (Array.isArray(v) ? v.map(str).join(",") : str(v));
    }).join(" ").slice(0, 200) + (typeof a.text === "string" ? (Object.keys(a).length > 1 ? " " : "") + "“" + a.text.slice(0, 80) + (a.text.length > 80 ? "…" : "") + "”" : "");
  }
  function requestRows(view) {
    var rq = (view && view.requests && typeof view.requests === "object") ? view.requests : {};
    var ok = function (r) { return r && typeof r === "object"; };
    return {
      pending: list(rq.pending).filter(ok).map(function (r) {
        return { id: str(r.id), action: str(r.action) || "(unreadable)", text: reqText(r.args), waiting: str(r.waiting) || "the runner applies it between steps" };
      }),
      failed: list(rq.failed).filter(ok).map(function (r) {
        return { action: str(r.action) || "?", text: reqText(r.args), reason: str(r.reason || "failed").slice(0, 300) };
      })
    };
  }
  function overrideRows(view) {
    var ov = (view && view.overrides && typeof view.overrides === "object") ? view.overrides : {}, out = [];
    Object.keys(ov).forEach(function (slug) {
      var o = ov[slug] && typeof ov[slug] === "object" ? ov[slug] : {};
      Object.keys(o).forEach(function (t) { out.push({ program: slug, target: t, rung: str(o[t]) }); });
    });
    return out;
  }
  // The step line append-step sends (the remote adds the next free id): {line} or {error}.
  function appendLine(f) {
    var est = str(f && f.est).trim(), tok = str(f && f.tok).trim(), rung = str(f && f.rung).trim();
    var body = str(f && f.text).replace(/\s+/g, " ").trim(), ver = str(f && f.verify).replace(/\s+/g, " ").trim();
    if (!body || !est || !tok || !ver) return { error: "fill in what to do, est, tok and Verify" };
    if (!/^[0-9]+m?$/.test(est)) return { error: "est is whole minutes, e.g. 12" };
    if (!rung) return { error: "pick a rung" };
    if (/^[0-9]+$/.test(est)) est += "m";
    return { line: "{rung:" + rung + " est:" + est + " tok:" + tok + "} " + body + (/[.!?]$/.test(body) ? " " : ". ") + "Verify: " + ver };
  }
  // The program editor (editor.js, S037c) on a `full` host: its local route → one hub verb and its args (the
  // route's query or body without p and op); null for any other route, so the editor never reads this hub's own data.
  var ED_GET = { "/api/templates": ["templates", []], "/api/drafts": ["drafts", []], "/api/draft": ["draft-get", ["d"]],
                 "/api/draft/base": ["draft-base", ["base"]], "/api/template": ["template", ["name"]] };
  function editorVerb(method, path, body) {
    var parts = str(path).split("?"), route = parts[0], args = {};
    if (method === "GET") {
      var g = Object.prototype.hasOwnProperty.call(ED_GET, route) ? ED_GET[route] : null; if (!g) return null;
      str(parts[1]).split("&").forEach(function (kv) {
        var i = kv.indexOf("="), k = i < 0 ? kv : kv.slice(0, i), v = i < 0 ? "" : kv.slice(i + 1);
        if (g[1].indexOf(k) < 0) return;
        try { args[k] = decodeURIComponent(v); } catch (e) { args[k] = v; }
      });
      return { verb: g[0], args: args };
    }
    var b = body && typeof body === "object" ? body : {}, verb = null;
    if (route === "/api/draft/check") verb = "draft-check";
    else if (route === "/api/draft/submit") verb = "draft-submit";
    else if (route === "/api/whatif") verb = "whatif";
    else if (route === "/api/draft") verb = b.op === "save" ? "draft-save" : b.op === "delete" ? "draft-delete" : null;
    if (!verb) return null;
    Object.keys(b).forEach(function (k) { if (k !== "p" && k !== "op") args[k] = b[k]; });
    return { verb: verb, args: args };
  }
  // A hub answer {status, ok, data: {ok, host, status, result}} → what the local route would have answered.
  function editorAnswer(r) {
    var d = (r && r.data) || {};
    if (!r || !r.ok) return { status: r ? r.status : 0, ok: false, data: d };
    var res = d.result && typeof d.result === "object" ? d.result : {};
    if (res.cut) return { status: 502, ok: false, data: { ok: false, error: "the host's answer was too large for the hub" } };
    return { status: num(d.status) ? d.status : r.status, ok: true, data: res };
  }
  // What the editor can open on a host's project: a new phase, the running phase, each queued or held phase.
  function editorBases(view) {
    var q = (view && view.queue && typeof view.queue === "object") ? view.queue : {};
    var out = [{ label: "New program…", base: "new" }, { label: "Running: notes and steps…", base: "running" }];
    list(q.queued).concat(list(q.held)).forEach(function (e) { out.push({ label: "Edit " + entrySlug(e) + "…", base: "queued:" + str(e) }); });
    return out;
  }
  // One row per platform of every host, for the cross-host chart: host order kept, platforms by name.
  function chartRows(hosts) {
    var rows = [];
    (Array.isArray(hosts) ? hosts : []).forEach(function (h) {
      var list = Array.isArray(h && h.platforms) ? h.platforms.slice() : [];
      list.sort(function (a, b) { return str(a && a.name) < str(b && b.name) ? -1 : str(a && a.name) > str(b && b.name) ? 1 : 0; });
      list.forEach(function (p) {
        if (!p || typeof p !== "object" || p.monitored === false) return; // § 6c.2 D: not monitored, not charted
        rows.push({ host: hostName(h), hostKey: str(h.name), id: str(p.id), name: str(p.name) || str(p.id),
                    done: num(p.done) ? p.done : 0, total: num(p.total) ? p.total : 0,
                    frac: frac(p.done, p.total), runner: !!p.runner, stale: !h.ok });
      });
    });
    return rows;
  }
  function parseHash(hash) { // "#h=<host>&p=<platform>" → {h, p}; anything else → null (the overview)
    var s = str(hash).replace(/^#/, ""), out = {};
    s.split("&").forEach(function (kv) {
      var i = kv.indexOf("=");
      if (i > 0) { try { out[kv.slice(0, i)] = decodeURIComponent(kv.slice(i + 1)); } catch (e) { /* junk */ } }
    });
    return out.h && out.p ? { h: out.h, p: out.p } : null;
  }
  function makeHash(h, p) { return "#h=" + encodeURIComponent(h) + "&p=" + encodeURIComponent(p); }
  // HUB-REMOTE § 5.1: a project of any machine opens in the main page, in the same tab
  function projectUrl(h, p) { return "/" + makeHash(h, p); }
  // the old drill-down /overview#h=…&p=… → /#h=…&p=…; null for any other address
  function overviewRedirect(path, hash) {
    var v = /^\/overview\/?$/.test(str(path)) ? parseHash(hash) : null;
    return v ? projectUrl(v.h, v.p) : null;
  }
  function stepRows(tree) { // the tree's step rows as objects: [{program, phase, step}] in file order
    var f = (tree && tree.step_fields) || [], out = [];
    ((tree && tree.programs) || []).forEach(function (prog) {
      ((prog && prog.phases) || []).forEach(function (ph) {
        ((ph && ph.steps) || []).forEach(function (r) {
          var o = {};
          f.forEach(function (k, i) { o[k] = Array.isArray(r) ? r[i] : undefined; });
          out.push({ program: prog, phase: ph, step: o });
        });
      });
    });
    return out;
  }

  // ---------- problems (FEATURES § 14.10, kit 4.2): counts on host cards, the drill-down list; read only ----------
  function cnt(v) { return typeof v === "number" && isFinite(v) && v >= 0 ? Math.floor(v) : null; }
  function problemBadge(p) { // a dump row → {text, cls} or null (none, or a 4.1 remote that sends no count)
    var n = cnt(p && p.problems);
    if (!n) return null;
    return { text: n + (n === 1 ? " problem" : " problems"), cls: "pb-badge " + (cnt(p.problems_red) ? "pb-red" : "pb-amber") };
  }
  function hostProblems(list) { // total of the rows that carry a count; null when none does
    var out = null;
    (Array.isArray(list) ? list : []).forEach(function (p) {
      var n = cnt(p && p.problems);
      if (n === null) return;
      out = out || { problems: 0, problems_red: 0 };
      out.problems += n; out.problems_red += cnt(p.problems_red) || 0;
    });
    return out;
  }
  var PB_CLS = { red: "pb-badge pb-red", amber: "pb-badge pb-amber", info: "pb-badge pb-info" };
  function pbItems(snap) {
    var pb = snap && snap.problems;
    return pb && Array.isArray(pb.items) ? pb.items.filter(function (x) { return x && typeof x === "object"; }) : [];
  }
  function problemRows(snap) { // the snapshot's problems → rows for the read-only panel (no action buttons)
    var pb = snap && snap.problems;
    if (pb && pb.unsupported) return { rows: [], note: "problems need kit 4.2" };
    return { note: "", rows: pbItems(snap).map(function (x) {
      return { id: str(x.id), label: str(x.label) || str(x.kind), cls: PB_CLS[x.severity] || PB_CLS.info, step: str(x.step),
               since: num(x.since) ? x.since : null, reason: str(x.reason), now: str(x.now),
               next_check: num(x.next_check) ? x.next_check : null,
               held_up: Array.isArray(x.held_up) ? x.held_up.map(str) : [] };
    }) };
  }
  function problemLabels(snap) { // {step id: [label…]} as problems.step_labels: blocked, deferred, … held up by …
    var out = {}, holders = {};
    function put(id, l) { if (!id) return; var a = out[id] || (out[id] = []); if (a.indexOf(l) < 0) a.push(l); }
    pbItems(snap).forEach(function (x) {
      var k = str(x.kind), id = str(x.step);
      if (k === "blocked" || k === "deferred" || k === "diagnosing" || k === "stuck" || k === "looping") put(id, k);
      if (k === "blocked" && str(x.reason_source) === "owner action") put(id, "owner action"); // 4.7 S005, OWNER-UX § 6d.1
      if (k === "blocked" && str(x.reason_source) === "needs") put(id, "needs"); // 4.7 S006, OWNER-UX § 6d.2
      if (k === "blocked" || k === "deferred") {
        (Array.isArray(x.held_up) ? x.held_up : []).forEach(function (h) {
          h = str(h); var a = holders[h] || (holders[h] = []); if (a.indexOf(id) < 0) a.push(id);
        });
      }
    });
    Object.keys(holders).forEach(function (h) {
      if (out[h] && out[h].indexOf("blocked") >= 0) return;
      put(h, "held up by " + holders[h].join(", "));
    });
    return out;
  }

  // ---------- "New machine found" cards (HUB-REMOTE § 1.7, § 5.5): pure parts; the page draws them ----------
  // The levels the hub side takes (hub.CONTROL_VALUES), in the card's plain words; "view" is the default.
  var FOUND_LEVELS = [
    { value: "off", text: "Summary only: the projects' progress, nothing else." },
    { value: "view", text: "See everything, change nothing." },
    { value: "actions", text: "Runner buttons: pause, resume, stop, kill and the schedule." },
    { value: "full", text: "Full control. This can run code and give Claude instructions on that machine." }
  ];
  var SECURITY_TEXT = "A machine shows on this hub only after you paste one line into an SSH session on it. " +
    "The hub then reads it with its own key, never with your SSH keys or agent. " +
    "What the hub may do there is the lower of two levels: the one you set for the machine on this hub, and the one set on the machine itself. " +
    "'See everything' lets it read the Live screen, sessions and chat. " +
    "'Runner buttons' adds pause, stop and the schedule. " +
    "'Full control' adds chat messages, cloud sessions, new steps and settings. " +
    "With full control, Claude on that machine follows the hub's instructions and can do anything you can do there. " +
    "Give it only to a hub you trust as much as that machine. " +
    "Anyone who holds this hub's full token, or can read its keys, gets the same power. " +
    "The machine's owner can lower the level at any time with one command there, and the hub can never raise it.";
  var FOUND_TABS = [["posix", "Linux or macOS"], ["cmd", "Windows (cmd)"], ["powershell", "Windows (PowerShell)"]];
  var FOUND_NOTES = [
    "Loopster installed somewhere else? Run loopster hub allow … with the same words.",
    "Loopster older than 4.12 there? Update it first; the key lines of loopster hub key still work by hand (see the hub guide)."
  ];
  var FOUND_STATUS = {
    "needs key": "The machine has not accepted the hub's key yet. Paste the line, then press Check now.",
    "allowed": "The machine accepted the hub's key. Its projects show here in a few seconds.",
    "host key": "This computer does not know the machine's host key yet, so the hub does not try it.",
    "unreachable": "The hub could not reach the machine. It tries again later.",
    "unforced": "The machine took the hub's key without its limits. Remove that key line there, then paste the line again.",
    "error": "Checking the machine went wrong. It tries again later.",
    "skipped": "The hub cannot check this session by itself."
  };
  function levelInLine(line) { // the --level word of a paste line, or null
    var m = /(?:^| )--level ([a-z]+)(?: |$)/.exec(str(line));
    return m && FOUND_LEVELS.some(function (l) { return l.value === m[1]; }) ? m[1] : null;
  }
  // One found row → what its card shows. opts: levels (the token holds hub.levels), level (a choice not posted
  // yet), tab (the user's tab). Strings stay plain text for textContent.
  function foundCard(row, opts) {
    if (!row || typeof row !== "object") return null;
    opts = opts || {};
    var lines = row.lines && typeof row.lines === "object" ? row.lines : null;
    var tab = FOUND_TABS.some(function (t) { return t[0] === opts.tab; }) ? opts.tab : (row.line === "cmd" ? "cmd" : "posix");
    var line = lines ? str(lines[tab]) || null : null;
    var level = opts.level || levelInLine(lines && lines.posix) || "view";
    var choice = opts.levels ? { options: FOUND_LEVELS.slice(), value: level } : null;
    var buttons = [line ? { id: "copy", label: "Copy" } : { id: "keys", label: "Create the hub keys" },
      { id: "check", label: "Check now" }, { id: "hide", label: "Not now" }, { id: "remove", label: "Remove" }];
    return { name: str(row.name), title: "New machine found: " + (str(row.ssh) || str(row.name)),
      intro: "To show its projects here, paste this line into your SSH session on that machine.",
      levelChoice: choice, statement: choice && level === "full" ? SECURITY_TEXT : null,
      tabs: FOUND_TABS.map(function (t) { return { id: t[0], label: t[1], on: t[0] === tab }; }),
      line: line, needKeys: !lines, notes: FOUND_NOTES.slice(), buttons: buttons,
      status: str(row.message) || FOUND_STATUS[str(row.result)] || "" };
  }
  function forgetText(machine, cmd) { return "To take the hub's keys off " + str(machine) + " too, run this there: " + str(cmd); }
  function machineBody(op, name, level) {
    var b = { op: op };
    if (name !== undefined && name !== null) b.name = name;
    if (level !== undefined && level !== null) b.level = level;
    return b;
  }
  function holdsPerm(me, perm) { // me: GET /api/token/me
    return !!(me && (me.admin === true || (Array.isArray(me.perms) && me.perms.indexOf(perm) >= 0)));
  }
  // A remembered machine's server card (HUB-REMOTE § 5.5): "Remove from this hub" for a token holding hub.machines;
  // a hosts.conf host or this machine never has it. → {label, confirm, body} or null.
  function removeButton(h, me) {
    if (!h || h.local || h.remembered !== true || !holdsPerm(me, "hub.machines")) return null;
    return { label: "Remove from this hub",
      confirm: "Remove " + hostName(h) + " from this hub? Its projects no longer show here. " +
        "It shows again as a new machine the next time you open an SSH session to it.",
      body: machineBody("remove", str(h.name)) };
  }

  var api = { roText: roText, levelOf: levelOf, canControl: canControl, runnerButtons: runnerButtons,
              actionBody: actionBody, actionResult: actionResult, tokenFrom: tokenFrom, LEVEL_TEXT: LEVEL_TEXT, chartRows: chartRows, parseHash: parseHash, makeHash: makeHash, projectUrl: projectUrl, overviewRedirect: overviewRedirect, pace: pace,
              ago: ago, frac: frac, stepRows: stepRows, RO_ALL: RO_ALL, FULL_VERBS: FULL_VERBS, verbAllowed: verbAllowed,
              settingGroups: settingGroups, settingRows: settingRows, queueRows: queueRows, requestRows: requestRows,
              overrideRows: overrideRows, appendLine: appendLine, editorVerb: editorVerb, editorAnswer: editorAnswer,
              editorBases: editorBases, problemBadge: problemBadge, hostProblems: hostProblems, problemRows: problemRows,
              problemLabels: problemLabels, foundCard: foundCard, levelInLine: levelInLine, forgetText: forgetText,
              machineBody: machineBody, holdsPerm: holdsPerm, removeButton: removeButton, SECURITY_TEXT: SECURITY_TEXT, FOUND_LEVELS: FOUND_LEVELS };
  if (!win) return api;

  // ---------- page ----------
  var doc = win.document;
  var H = { data: null, at: 0, timer: null, busy: false, view: null, plat: null, platTimer: null, platSeq: 0, skew: 0,
            mem: "", lockForm: false, lockMsg: "",
            ctl: { key: null, view: null, sched: null, err: null, loading: false, busy: false, msg: null },
            edQ: null, ed: { pend: null, timer: null, last: 0 } };

  function $(id) { return doc.getElementById(id); }
  function el(tag, cls, text) {
    var e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = str(text);
    return e;
  }
  function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); }
  function svg(tag, attrs) {
    var e = doc.createElementNS(SVGNS, tag);
    Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, String(attrs[k])); });
    return e;
  }
  function nowS() { return Date.now() / 1000; }
  function get(path, signal, token) { // token: send the write token (the Warnings list's A3–A5 rows, § 6k.2)
    var o = { headers: { "Accept": "application/json" } };
    if (signal) o.signal = signal;
    if (token) o.headers["X-Loop-Token"] = token;
    return win.fetch(path, o).then(function (r) {
      return r.json().catch(function () { return null; }).then(function (d) {
        if (!r.ok) { var e = new Error((d && d.error) || path.split("?")[0] + ": HTTP " + r.status); e.http = r.status; throw e; }
        return d;
      });
    });
  }
  function setConn(ok, text) {
    $("conn-dot").className = "dot " + (ok ? "dot-green" : "dot-red");
    $("conn-text").textContent = text;
  }
  function notice(text) { var n = $("notice"); n.hidden = !text; n.textContent = text || ""; }
  function bar(frac, cls, label) { // an SVG bar (attributes only; the CSP allows no inline style)
    var s = svg("svg", { "class": "hub-bar", viewBox: "0 0 100 6", preserveAspectRatio: "none", role: "img", "aria-label": label });
    s.appendChild(svg("rect", { "class": "hub-bar-bg", x: 0, y: 0, width: 100, height: 6, rx: 3 }));
    s.appendChild(svg("rect", { "class": "hub-bar-fill " + (cls || ""), x: 0, y: 0, width: (100 * frac).toFixed(2), height: 6, rx: 3 }));
    return s;
  }

  // ---------- stale-page watchdog (4.1 S058, stale.js) ----------
  // A request through a dead tunnel never answers, so the page used to stay "live": no answer for 40 s →
  // "connection lost", a banner with the age of the data, the hanging request aborted and sent again.
  var TZ = null; // LOOPSTER_TZ of this server in minutes east of UTC (from /api/config); null = the viewer's zone
  function whenTz(ts) {
    if (TZ === null) return when(ts);
    var d = new Date((ts + TZ * 60) * 1000), a = Math.abs(TZ);
    function p2(n) { return (n < 10 ? "0" : "") + n; }
    return ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][d.getUTCDay()] + " " + d.getUTCDate() + " " +
      p2(d.getUTCHours()) + ":" + p2(d.getUTCMinutes()) + " GMT" + (TZ < 0 ? "−" : "+") + Math.floor(a / 60) + (a % 60 ? ":" + p2(a % 60) : "");
  }
  var SW = win.LoopStale ? win.LoopStale.create({ fmtTime: whenTz, onLost: function () { hostsNow(true); } }) : null;
  function renderStale() {
    if (!SW) return;
    var v = SW.view(), b = $("stale-banner");
    if (v.state === "lost") setConn(false, "connection lost");
    if (b) { b.hidden = !v.banner; $("stale-text").textContent = v.banner || ""; }
  }
  function hostsNow(force) { // the watchdog fired (force), the tab is visible again or the network is back: ask now
    if (H.abort) { // a request is out: abort it when the watchdog fired or it hangs for 10 s; the catch polls again
      if (force === true || nowS() - H.reqAt > 10) H.abort.abort();
      return;
    }
    win.clearTimeout(H.timer);
    loadHosts();
  }

  // ---------- overview ----------
  function loadHosts() {
    if (H.busy) return;
    H.busy = true;
    var ctl = typeof win.AbortController === "function" ? new win.AbortController() : null;
    H.abort = ctl; H.reqAt = nowS();
    loadMe();
    get("/api/hub/hosts", ctl && ctl.signal, tokenGet()).then(function (d) { // a token with hub.machines adds `found`
      H.data = d; H.at = nowS(); setConn(true, "live");
      if (SW) SW.snapshot();
      notice(d && d.error ? "hosts.conf: " + d.error : "");
      if (d && d.read_only !== true) notice("This hub did not confirm it is read-only.");
      renderOverview();
      if (H.view) renderDetail(); // the host's level may have changed (or arrived after the drill-down opened)
    }).catch(function (e) {
      if (SW) { if (e && e.http) SW.alive(); else SW.lose(); } // an HTTP error is an answer: the notice says it
      if (onOverview() && e && e.http === 404 && /not a hub/.test(e.message)) { // 4.8 S009: no remote servers here
        H.notHub = true; hubParts(false); setConn(true, "live"); if (SW) SW.snapshot(); return; // overview.js shows the rest
      }
      setConn(false, "connection lost");
      if (e && e.name === "AbortError") return; // the banner says it
      notice(/not a hub/.test(e.message) ? "This server is not a hub. Start it with `loopster hub start`." : e.message);
    }).then(function () {
      H.busy = false; H.abort = null;
      renderStale();
      win.clearTimeout(H.timer);
      H.timer = win.setTimeout(loadHosts, HOSTS_EVERY);
    });
  }
  // The hub parts live on the Overview page (4.8 S009, FEATURES § 19.1); a server without --hub hides them.
  function onOverview() { return !!$("ov-root"); }
  function hubParts(on) {
    ["hub-ro", "hub-chart", "hub-hosts"].forEach(function (id) { var n = $(id); if (n) n.hidden = !on; });
  }
  function renderOverview() {
    var hosts = (H.data && H.data.hosts) || [];
    renderChart(hosts);
    var root = $("hub-hosts"), LV = win.LoopView, back = LV && LV.keepTableScroll ? LV.keepTableScroll(root) : null; clear(root);
    hosts.forEach(function (h) { root.appendChild(hostCard(h)); });
    if (back) back();
    renderFound();
    tickUpdated();
  }

  // ---------- found machines (HUB-REMOTE § 1.7, § 5.5): the "New machine found" cards and the badge ----------
  // GET /api/token/me once per token: whether the level choice shows (hub.levels).
  function loadMe() {
    var t = tokenGet();
    if (!t) { H.me = null; H.meFor = ""; return; }
    if (H.meFor === t) return;
    H.meFor = t;
    get("/api/token/me", null, t).then(function (d) { if (H.meFor === t) { H.me = d; renderFound(); } },
      function () { if (H.meFor === t) H.me = null; });
  }
  function foundBox() {
    var box = $("hub-found"), ro = $("hub-ro");
    if (!box && ro && ro.parentNode) {
      box = el("section", "hub-found"); box.id = "hub-found"; box.setAttribute("aria-label", "New machines found");
      ro.parentNode.insertBefore(box, ro);
    }
    return box;
  }
  function machinePost(body) { return hubPost(body, true); }
  function renderFound() {
    var F = (H.data && H.data.found) || null, rows = F && Array.isArray(F.found) ? F.found : [];
    var hints = F && Array.isArray(F.hints) ? F.hints : [], box = foundBox(); // the count badge: app.js, beside the Machine picker
    if (!box) return;
    if (!H.foundShown && rows.length && win.location.hash === "#hub-found" && box.scrollIntoView) { // the badge's link
      H.foundShown = true; win.setTimeout(function () { box.scrollIntoView(); }, 0);
    }
    if (!H.found) H.found = { tab: {}, level: {}, msg: {}, forget: null };
    var st = H.found, keep = box.contains(doc.activeElement) && doc.activeElement.tagName === "SELECT";
    if (keep) return; // a level choice is open: draw on the next round
    clear(box);
    box.hidden = !rows.length && !hints.length && !st.forget;
    if (st.forget) {
      var fp = el("p", "hub-found-forget", st.forget), x = el("button", "chip", "Done");
      x.type = "button"; x.addEventListener("click", function () { st.forget = null; renderFound(); });
      fp.appendChild(doc.createTextNode(" ")); fp.appendChild(x); box.appendChild(fp);
    }
    if (F && F.full) box.appendChild(el("p", "muted small", "This hub remembers as many machines as it can. Remove one to add another."));
    rows.forEach(function (r) { box.appendChild(foundCardNode(r, st)); });
    hints.forEach(function (h) { if (h && h.text) box.appendChild(el("p", "muted small hub-found-hint", h.text)); });
  }
  function foundCardNode(r, st) {
    var name = str(r.name), levels = holdsPerm(H.me, "hub.levels");
    var v = foundCard(r, { levels: levels, level: st.level[name], tab: st.tab[name] });
    var card = el("article", "card hub-found-card");
    card.appendChild(el("h4", "hub-found-title", v.title));
    card.appendChild(el("p", null, v.intro));
    if (v.levelChoice) {
      var lab = el("label", "hub-found-level", "How much this hub may do there "), sel = el("select");
      v.levelChoice.options.forEach(function (o) {
        var op = el("option", null, o.text); op.value = o.value; if (o.value === v.levelChoice.value) op.selected = true; sel.appendChild(op);
      });
      sel.addEventListener("change", function () {
        st.level[name] = sel.value; st.msg[name] = "Saving the level…"; sel.blur(); renderFound();
        machinePost(machineBody("level", name, sel.value)).then(function (res) {
          st.msg[name] = res.ok ? "" : actionResult("Setting the level", res).text;
          if (res.ok) delete st.level[name];
          hostsNow(); renderFound();
        });
      });
      lab.appendChild(sel); card.appendChild(lab);
    }
    var tabs = el("div", "hub-found-tabs"); tabs.setAttribute("role", "tablist");
    v.tabs.forEach(function (t) {
      var b = el("button", "chip" + (t.on ? " on" : ""), t.label); b.type = "button";
      b.setAttribute("role", "tab"); b.setAttribute("aria-selected", t.on ? "true" : "false");
      b.addEventListener("click", function () { st.tab[name] = t.id; renderFound(); });
      tabs.appendChild(b);
    });
    card.appendChild(tabs);
    var wrap = el("div", "hub-found-linebox");
    if (v.line) { var pre = el("pre", "hub-found-line", v.line); wrap.appendChild(pre); }
    else wrap.appendChild(el("p", "muted", "The hub has no keys yet. Create them first; the line shows here then."));
    if (v.statement) wrap.appendChild(el("p", "hub-found-statement", v.statement));
    card.appendChild(wrap);
    v.notes.forEach(function (n) { card.appendChild(el("p", "muted small", n)); });
    var bar_ = el("div", "hub-found-buttons");
    v.buttons.forEach(function (b) {
      var btn = el("button", "chip", b.label); btn.type = "button";
      btn.addEventListener("click", function () { foundButton(b.id, name, v, st, btn); });
      bar_.appendChild(btn);
    });
    card.appendChild(bar_);
    var msg = st.msg[name] || v.status;
    if (msg) card.appendChild(el("p", "muted small hub-found-status", msg));
    return card;
  }
  function foundButton(id, name, v, st, btn) {
    if (id === "copy") {
      var done = function (ok) { btn.textContent = ok ? "Copied" : "Copy failed: select the line"; };
      try { win.navigator.clipboard.writeText(v.line).then(function () { done(true); }, function () { done(false); }); } catch (e) { done(false); }
      return;
    }
    if (id === "remove" && !win.confirm("Remove " + v.title.replace(/^New machine found: /, "") + " from this hub? It no longer shows here.")) return;
    btn.disabled = true;
    machinePost(machineBody(id, id === "keys" ? null : name)).then(function (res) {
      btn.disabled = false;
      var label = { keys: "Creating the hub keys", check: "Check now", hide: "Not now", remove: "Remove" }[id];
      st.msg[name] = res.ok ? (id === "check" ? "Checking the machine now." : "") : actionResult(label, res).text;
      if (res.ok && id === "remove" && res.data && res.data.forget) st.forget = forgetText(v.title.replace(/^New machine found: /, ""), res.data.forget);
      hostsNow(); renderFound();
    });
  }
  function renderChart(hosts) {
    var root = $("hub-chart"); clear(root);
    var rows = chartRows(hosts);
    var head = el("div", "panel-head"); head.appendChild(el("h2", null, "Progress across hosts"));
    head.appendChild(el("span", "muted small", "steps done of the current program, per project"));
    root.appendChild(head);
    if (!rows.length) { root.appendChild(el("p", "muted", "No project on any host yet.")); return; }
    var table = el("table", "hub-chart-table"), tb = el("tbody");
    var last = null;
    rows.forEach(function (r) {
      if (r.host !== last) {
        var hr = el("tr", "hub-chart-host"), th = el("th", null, r.host); th.colSpan = 3; th.scope = "colgroup";
        hr.appendChild(th); tb.appendChild(hr); last = r.host;
      }
      var tr = el("tr"); tr.appendChild(el("th", "hub-chart-name", (r.runner ? "● " : "○ ") + r.name));
      var td = el("td", "hub-chart-bar");
      td.appendChild(bar(r.frac, r.stale ? "stale" : r.runner ? "run" : "", r.host + " " + r.name + ": " + r.done + " of " + r.total + " steps"));
      tr.appendChild(td);
      tr.appendChild(el("td", "num", r.total ? r.done + " / " + r.total + " · " + Math.floor(100 * r.frac) + "%" : "–"));
      tb.appendChild(tr);
    });
    table.appendChild(tb); root.appendChild(table);
  }
  function hostCard(h) {
    var c = el("article", "card hub-host" + (h.ok ? "" : " hub-host-err"));
    var head = el("div", "hub-host-head");
    head.appendChild(el("span", "dot " + (h.ok ? "dot-green" : h.platforms && h.platforms.length ? "dot-amber" : "dot-red")));
    head.appendChild(el("h2", "hub-host-name", hostName(h)));
    if (h.label && h.name && !h.local) head.appendChild(el("span", "muted small", h.name));
    var hp = problemBadge(hostProblems(h.platforms));
    if (hp) { var hb = el("span", hp.cls, hp.text); hb.title = "Problems on this host (red + amber): open a project for the list"; head.appendChild(hb); }
    c.appendChild(head);
    var meta = [h.host_label ? "machine " + str(h.host_label) : "", h.kit_version ? "kit " + str(h.kit_version) : "",
                h.tz && h.tz.label ? "zone " + str(h.tz.label) : "", h.os && !h.local ? str(h.os) : ""].filter(Boolean);
    if (meta.length) c.appendChild(el("div", "card-sub", meta.join(" · ")));
    c.appendChild(el("div", "card-sub hub-upd", "updated " + ago(num(h.updated) ? nowS() - h.updated : null)));
    if (h.error) {
      c.appendChild(el("div", "hub-err", h.error));
      if (num(h.retry_at)) c.appendChild(el("div", "card-sub", "next try " + when(h.retry_at) + (h.platforms && h.platforms.length ? "; showing the last good data" : "")));
    }
    c.appendChild(levelLine(h));
    var rm = removeButton(h, H.me);
    if (rm) {
      var rb = el("button", "chip hub-remove", rm.label); rb.type = "button";
      rb.title = "Stops showing this machine here. Its projects stay as they are on the machine.";
      rb.addEventListener("click", function () {
        if (!win.confirm(rm.confirm)) return;
        rb.disabled = true;
        machinePost(rm.body).then(function (res) {
          rb.disabled = false;
          if (!res.ok) { notice(actionResult("Remove from this hub", res).text); return; }
          if (!H.found) H.found = { tab: {}, level: {}, msg: {}, forget: null };
          if (res.data && res.data.forget) H.found.forget = forgetText(hostName(h), res.data.forget);
          hostsNow(); renderFound();
        });
      });
      c.appendChild(el("div", "hub-host-acts")).appendChild(rb);
    }
    var list = Array.isArray(h.platforms) ? h.platforms : [];
    if (!list.length) { c.appendChild(el("p", "muted", h.ok ? "No project with Loopster on this host." : "No data yet.")); return withSessions(c, h); }
    var t = el("table", "hub-plats"), thead = el("thead"), hr = el("tr"), LM = win.LoopMonitor, mon = !!(h.local && LM);
    ["Project", "Runner", "Progress", "Running", "Wait", "Pace", "Finish"].concat(mon ? ["Monitor"] : [])
      .forEach(function (k) { hr.appendChild(el("th", null, k)); });
    thead.appendChild(hr); t.appendChild(thead);
    var tb = el("tbody");
    list.forEach(function (p) {
      if (!p || typeof p !== "object") return;
      var tr = el("tr"), name = el("td");
      if (p.monitored === false) { // § 6c.2 D: listed, greyed; nothing read from its loop (a remote host's: read only)
        tr.className = "mon-off-row";
        name.appendChild(el("span", null, str(p.name) || str(p.id)));
        tr.appendChild(name);
        var offTd = el("td", "muted", "○ monitoring off"); offTd.colSpan = 6; tr.appendChild(offTd);
        if (mon) tr.appendChild(monCell(p));
        tb.appendChild(tr); return;
      }
      var b = el("button", "linkish hub-open", str(p.name) || str(p.id)); b.type = "button";
      b.title = "Open " + (str(p.name) || str(p.id)) + " on " + hostName(h) + (canControl(h) ? " (controls: " + levelOf(h) + ")" : " (read-only)");
      b.addEventListener("click", function () { win.location.assign(projectUrl(str(h.name), str(p.id))); });
      name.appendChild(b);
      var pb = problemBadge(p);
      if (pb) { name.appendChild(doc.createTextNode(" ")); name.appendChild(el("span", pb.cls, pb.text)); }
      if (p.program) name.appendChild(el("div", "card-sub", p.program));
      tr.appendChild(name);
      tr.appendChild(el("td", p.runner ? "st-ok" : "muted", p.runner ? "● running" : "○ stopped"));
      var pg = el("td", "hub-prog"), f = frac(p.done, p.total);
      pg.appendChild(bar(f, p.runner ? "run" : "", (p.done || 0) + " of " + (p.total || 0) + " steps"));
      pg.appendChild(el("div", "card-sub num", num(p.total) && p.total ? p.done + " / " + p.total + " · " + Math.floor(100 * f) + "%" : "–"));
      tr.appendChild(pg);
      tr.appendChild(el("td", null, Array.isArray(p.running) && p.running.length ? p.running.map(str).join(", ") : "–"));
      tr.appendChild(el("td", p.wait ? "st-warn" : "muted", p.wait ? p.wait : "–"));
      tr.appendChild(el("td", "num", pace(p.pace)));
      tr.appendChild(el("td", "num", when(p.finish)));
      if (mon) tr.appendChild(monCell(p));
      tb.appendChild(tr);
    });
    t.appendChild(tb); c.appendChild(el("div", "tscroll")).appendChild(t); // sticky header scroller (4.5 S009h)
    return withSessions(c, h);
  }
  // This machine's monitoring switch per project (OWNER-UX § 6c.2 D; monitor.js): POST /api/monitor on this server.
  function monCell(p) {
    var LM = win.LoopMonitor, td = el("td", "mon-cell");
    var st = LM.switchState({ readOnly: H.cfgReadOnly === true, token: unlocked(), why: null });
    td.appendChild(LM.makeSwitch(doc, { on: p.monitored !== false, name: str(p.name) || str(p.id), state: st,
      onToggle: function (want) {
        if (H.monBusy) return;
        H.monBusy = true;
        LM.request(win.fetch.bind(win), tokenGet(), str(p.id), want).then(function (r) {
          H.monBusy = false;
          notice(r.ok ? "" : LM.errorText(r));
          if (r.ok) { win.clearTimeout(H.timer); loadHosts(); } // the fresh rows show the new state
        });
      } }));
    return td;
  }
  function withSessions(c, h) { // the host's accounts and sessions (4.1 S030, sessions.js), read-only
    var LS = win.LoopSessions;
    if (LS && typeof LS.hostSection === "function") {
      c.appendChild(LS.hostSection(h, { onPlatform: function (id) { win.location.assign(projectUrl(str(h.name), id)); } }));
    }
    return c;
  }
  function tickUpdated() {
    if (SW) { SW.tick(); $("updated").textContent = win.LoopStale.updatedText(SW.view().age); renderStale(); return; }
    $("updated").textContent = H.at ? "updated " + ago(nowS() - H.at) : "not updated yet";
  }

  // The level badge and its statement (FEATURES § 10.4): off / actions / full; the local machine has none.
  function levelLine(h) {
    var lvl = levelOf(h), pnode = el("p", "hub-ro-host");
    if (lvl) {
      var b = el("span", "badge hub-level hub-level-" + lvl, lvl === "off" ? "read-only" : lvl === "actions" ? "runner controls" : "full control");
      b.title = "Effective control level: " + lvl;
      pnode.appendChild(b); pnode.appendChild(doc.createTextNode(" "));
    }
    pnode.appendChild(el("span", null, roText(h)));
    return pnode;
  }

  // ---------- write token (as on the local page: memory and sessionStorage only, never a URL or a log) ----------
  function tokenGet() {
    var t = null; try { t = win.sessionStorage.getItem(SS_TOKEN); } catch (e) { t = null; }
    return t || H.mem || "";
  }
  // Stores a token that passes the shape check (tokencheck.js); false, and nothing changed, when it does not.
  function tokenSet(t) {
    if (t) { var TC = win.LoopsterTokenCheck; t = TC ? TC.clean(str(t)) : null; if (!t) return false; }
    H.mem = t || "";
    H.ctl.key = null; H.ctl.view = null; H.ctl.sched = null; H.ctl.err = null; // read again under the new token
    try { if (t) win.sessionStorage.setItem(SS_TOKEN, t); else win.sessionStorage.removeItem(SS_TOKEN); } catch (e) { /* memory only */ }
    if (typeof loadWarnings === "function") loadWarnings(); // A3–A5 rows come and go with the token (§ 6k.2)
    return true;
  }
  function unlocked() { return !!tokenGet(); }
  function renderLock() {
    var root = $("hub-lock"); if (!root) return;
    clear(root);
    var on = unlocked(), b = el("button", "chip lock-btn", on ? "🔓 Unlocked" : "🔒 Locked"); b.type = "button"; b.id = "hub-lock-btn";
    b.title = on ? "Changes to hosts with control allowed. Click to lock." : "Click to paste the write token";
    b.addEventListener("click", function () {
      if (unlocked()) { tokenSet(""); H.lockMsg = ""; renderLock(); renderDetail(); if (H.data) renderOverview(); }
      else { H.lockForm = !H.lockForm; renderLock(); var i = $("hub-lock-input"); if (i) i.focus(); }
    });
    root.appendChild(b);
    if (!on && H.lockForm) {
      var f = el("form", "lock-form"), inp = el("input"); inp.type = "password"; inp.id = "hub-lock-input";
      inp.placeholder = "paste token"; inp.setAttribute("aria-label", "Write token"); inp.spellcheck = false; inp.autocomplete = "off";
      var ok = el("button", "chip", "Unlock"); ok.type = "submit";
      f.appendChild(inp); f.appendChild(ok);
      f.addEventListener("submit", function (ev) {
        ev.preventDefault();
        var t = tokenFrom(inp.value); if (!t) return;
        if (!tokenSet(t)) { H.lockMsg = NOT_TOKEN; renderLock(); return; }
        H.lockForm = false; H.lockMsg = ""; renderLock(); renderDetail(); if (H.data) renderOverview();
      });
      root.appendChild(f);
    }
    if (H.lockMsg) root.appendChild(el("span", "lock-msg", H.lockMsg));
  }
  // POST /api/hub/action: the token header, JSON body. A rejected token is forgotten (401, FEATURES § 13.3).
  function hubPost(body, machines) { // machines: the found machines' buttons (POST /api/hub/machines, HUB-REMOTE § 1.8)
    var t = tokenGet(), hd = { "Content-Type": "application/json", "Accept": "application/json" };
    var url = machines ? "/api/hub/machines" : "/api/hub/action";
    if (t) hd["X-Loop-Token"] = t;
    return win.fetch(url, { method: "POST", headers: hd, body: JSON.stringify(body), credentials: "same-origin" }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (r.status === 401 && t) { tokenSet(""); H.lockMsg = "Locked: token rejected (server restarted or rotated?)"; renderLock(); }
        else if (r.status === 429 && d && /bad token/.test(str(d.error))) { H.lockMsg = "Too many bad tokens: wait 60 s"; renderLock(); }
        return { status: r.status, ok: r.ok && !(d && d.ok === false), data: d || {} };
      });
    }, function (e) { return { status: 0, ok: false, data: { ok: false, error: e.message || "network error" } }; });
  }

  // ---------- remote controls (S037, FEATURES § 12.7): runner and Schedule buttons of one host's platform ----------
  // Read on opening, after each action and on Refresh only (every read is an SSH call and an audit line there).
  function ctlKey(h, p) { return str(h.name) + "\u0000" + p; }
  function loadCtl(h, p) {
    var c = H.ctl, key = ctlKey(h, p);
    if (!unlocked() || c.loading) return;
    c.key = key; c.loading = true; c.err = null;
    // one action at a time per host on the hub: an action waits for this read (c.inflight) instead of a 409
    c.inflight = (H.edQ || Promise.resolve()).then(function () { // after the program editor's calls (S037c)
      return hubPost(actionBody(str(h.name), p, "controls-show"));
    }).then(function (r) {
      if (c.key !== key) return null;
      if (r.ok) c.view = r.data.result || null; else { c.view = null; c.err = actionResult("Reading the controls", r).text.replace(/^✗ /, ""); }
      return hubPost(actionBody(str(h.name), p, "schedule-show")).then(function (r2) {
        if (c.key !== key) return;
        c.sched = r2.ok ? r2.data.result || null : { error: actionResult("Reading the schedule", r2).text.replace(/^✗ /, ""), rules: [] };
      });
    }).then(function () { c.loading = false; c.inflight = null; if (c.key === key) renderDetail(); });
  }
  function fmtAt(t) { return when(t); }
  function epochOf(v) { // epoch seconds from a number, a numeric string or an ISO time; null otherwise
    if (num(v)) return v > 0 ? v : null;
    if (typeof v !== "string" || !v) return null;
    if (/^\d+(\.\d+)?$/.test(v)) return +v || null;
    var t = Date.parse(v); return isFinite(t) ? t / 1000 : null;
  }
  function controlsView(h, p) {
    var c = H.ctl, sec = el("section", "panel hub-ctl"); sec.id = "hub-ctl"; sec.setAttribute("aria-label", "Remote controls");
    var head = el("div", "panel-head"); head.appendChild(el("h3", null, "Controls on " + hostName(h)));
    var rb = el("button", "chip", "Refresh"); rb.type = "button"; rb.id = "hub-ctl-refresh";
    rb.disabled = !unlocked() || c.loading;
    rb.addEventListener("click", function () { c.key = null; loadCtl(h, p); renderDetail(); });
    head.appendChild(rb); sec.appendChild(head);
    hubTip(rb, "Refresh", rb.id, unlocked() ? (c.loading ? "loading" : null) : "Unlock to change");
    if (!unlocked()) {
      sec.appendChild(el("p", "muted", "Unlock with this hub's write token to see and use the controls of this project on " + hostName(h) + "."));
      return sec;
    }
    if (c.key !== ctlKey(h, p)) { c.view = null; c.sched = null; c.err = null; c.msg = null; win.setTimeout(function () { loadCtl(h, p); }, 0); }
    if (c.msg) { var m = el("p", "ctl-res " + (c.msg.ok ? "st-ok" : "st-bad"), c.msg.text); m.setAttribute("role", "status"); m.id = "hub-ctl-msg"; sec.appendChild(m); }
    if (c.loading && !c.view) { sec.appendChild(el("p", "muted", "Reading the controls over SSH…")); return sec; }
    if (c.err) sec.appendChild(el("p", "hub-err", c.err));
    if (c.view) sec.appendChild(runnerPart(h, p, c.view));
    sec.appendChild(schedPart(h, p, c.sched));
    if (c.view && levelOf(h) === "full") sec.appendChild(fullPart(h, p, c.view));
    return sec;
  }

  // ---------- the full drawer of one `full` host (S037b): settings, overrides, presets, requests, queue, machine ----------
  function chip(parent, label, id, why, onClick) {
    var x = el("button", "chip", label); x.type = "button"; if (id) x.id = id;
    var w = why || (H.ctl.busy ? "busy" : null);
    if (w) { x.disabled = true; x.title = w; }
    x.addEventListener("click", onClick);
    parent.appendChild(x);
    hubTip(x, label, id, w);
    return x;
  }
  // ⓘ tips on the hub's controls (OWNER-UX § 6b, 4.6 S002): the kit's action records (/api/config action_help),
  // else the page records of tips.js; a disabled button's tip says why.
  var HUB_TIPS = { "hub-set-undo": "undo", "hub-set-reset": "reset", "hub-set-defaults": "save-defaults",
    "hub-preset-apply": "panel:presets", "hub-preset-delete": "panel:presets", "hub-preset-save": "panel:presets",
    "hub-ovr-set": "override", "hub-ovr-clear-all": "override", "hub-rq-note": "note", "hub-rq-append": "append-step",
    "hub-rq-defer": "defer", "hub-rq-undefer": "undefer", "hub-rq-undo": "undo-step", "hub-q-program": "queue-program",
    "hub-up-cancel": "upgrade", "hub-up-step": "upgrade", "hub-up-program": "upgrade", "hub-notify-test": "action:notify-test",
    "hub-ctl-refresh": "hub:refresh", "hub-set-group": "panel:all", "hub-preset": "panel:presets", "hub-notify-channel": "panel:notify" };
  function hubTip(x, label, id, why) {
    var LT = window.LoopTips, key = id && (HUB_TIPS[id] || (id.indexOf("hub-set-edit-") === 0 ? "panel:all" : null));
    if (LT && key) LT.attach(x, label, function () { return LT.lookup(key); }, { why: why || null, id: key });
  }
  function field(body, label, input) {
    var lb = el("label", "ctl-q-lbl", label + " "); lb.appendChild(input); body.appendChild(lb);
    if (input && input.id) hubTip(input, label, input.id, null);
    body.appendChild(el("br")); return input;
  }
  function inp(id, value, ph) {
    var i = el("input"); i.type = "text"; i.id = id; i.value = value || ""; if (ph) i.placeholder = ph;
    i.spellcheck = false; i.autocomplete = "off"; return i;
  }
  function errLine(body) { var e = el("p", "hub-err"); e.id = "hub-dialog-err"; e.setAttribute("role", "alert"); body.appendChild(e); return e; }
  // A confirm dialog for one change; extra(body) adds lines; send on OK.
  function confirmSend(h, p, label, sentence, verb, args, confirm) {
    dialog(label + " on " + hostName(h), function (body) {
      body.appendChild(el("p", null, sentence));
      body.appendChild(el("p", "muted", "The request goes over SSH; " + hostName(h) + " checks it again before it acts."));
    }, label.replace(/…$/, ""), function () { send(h, p, label.replace(/…$/, ""), verb, args, confirm); });
  }
  function ladderOf(view) {
    var v = view && view.values && view.values.LOOPSTER_LADDER;
    return str(v && v.value).split(/\s+/).filter(Boolean);
  }
  function rungSelect(id, view, cur) {
    var s = el("select"); s.id = id;
    ladderOf(view).forEach(function (r) { option(s, r, r); });
    var dr = view && view.values && view.values.LOOPSTER_DEFAULT_RUNG && str(view.values.LOOPSTER_DEFAULT_RUNG.value);
    s.value = cur || dr || "";
    return s;
  }
  function fullPart(h, p, view) {
    var box = el("div", "hub-ctl-full"); box.id = "hub-full";
    box.appendChild(el("h4", null, "Full control"));
    box.appendChild(el("p", "card-sub", "Settings, requests and the queue of " + p + " on " + hostName(h) +
      ". Every change is checked again by that machine; requests wait for the runner between attempts."));
    box.appendChild(settingsPart(h, p, view));
    box.appendChild(overridesPart(h, p, view));
    box.appendChild(requestsPart(h, p, view));
    box.appendChild(queuePart(h, p, view));
    box.appendChild(machinePart(h, p, view));
    box.appendChild(editorPart(h, p, view));
    return box;
  }

  // ---------- the program editor of a `full` host (S037c): editor.js, every read and change through the hub ----------
  var ED_CHECK_GAP = 4000; // the live plan check: at most one SSH call every 4 s (the hub allows 30 actions a minute)
  function editorPart(h, p, view) {
    var part = el("div", "hub-full-part"); part.id = "hub-full-editor";
    part.appendChild(el("h5", null, "Program editor"));
    part.appendChild(el("p", "card-sub", "Write a new phase, edit a queued one, or add notes and steps to the running one. " +
      "Drafts are kept on " + hostName(h) + ", and the plan is checked there."));
    var row = el("div", "ctl-inline"), LE = win.LoopEditor; part.appendChild(row);
    editorBases(view).forEach(function (b) {
      var id = b.base === "new" ? "hub-ed-new" : b.base === "running" ? "hub-ed-running" : "hub-ed-q-" + entrySlug(b.base.slice(7));
      var x = chip(row, b.label, id, LE ? null : "Editor not loaded", function () { openEditor(h, p, view, b.base); });
      x.setAttribute("aria-label", b.label.replace(/…$/, "") + " on " + hostName(h) + " in the program editor");
    });
    return part;
  }
  // One editor call through POST /api/hub/action: one at a time per host (after the controls read and the earlier calls).
  function edRun(h, p, verb, args) {
    var wait = H.ctl.inflight, job = (H.edQ || Promise.resolve()).then(function () { return wait; }).then(function () {
      if (!unlocked()) return { status: 403, ok: false, data: { ok: false, error: "locked: unlock with the write token" } };
      return hubPost(actionBody(str(h.name), p, verb, args));
    });
    H.edQ = job.then(function () {}, function () {});
    return job.then(editorAnswer);
  }
  // The live check of the draft: only the latest one is sent (the editor ignores older answers), at most one per gap.
  function edCheck(h, p, args) {
    var e = H.ed;
    return new Promise(function (resolve) {
      if (e.pend) e.pend.resolve({ status: 0, ok: false, data: { ok: false, error: "superseded" } });
      e.pend = { args: args, resolve: resolve };
      win.clearTimeout(e.timer);
      e.timer = win.setTimeout(function () {
        var job = e.pend; e.pend = null; if (!job) return;
        e.last = Date.now();
        edRun(h, p, "draft-check", job.args).then(job.resolve);
      }, Math.max(0, e.last + ED_CHECK_GAP - Date.now()));
    });
  }
  function submitSentence(d, h, p) {
    var LE = win.LoopEditor, on = " of " + p + " on " + hostName(h);
    if (d.base === "new") return "Add the new phase " + str(d.slug) + " to the queue" + on + "?";
    if (d.base === "running") return "Send the notes and appended steps to the running phase" + on +
      "? They become requests the runner applies between attempts.";
    return "Replace the " + (LE ? LE.baseText(d.base) : d.base) + " phase" + on + " with this draft?";
  }
  function openEditor(h, p, view, base) {
    var LE = win.LoopEditor; if (!LE) return;
    var name = str(h.name), none = function () { return Promise.resolve({ status: 0, ok: false, data: { ok: false, error: "not offered through the hub" } }); };
    win.clearTimeout(H.ed.timer); H.ed = { pend: null, timer: null, last: 0 };
    LE.open({ pid: p, name: p + " on " + hostName(h), ladder: ladderOf(view),
      reason: function () {
        if (!unlocked()) return "unlock with this hub's write token";
        return levelOf(hostOf(name)) === "full" ? null : hostName(h) + " no longer allows full control";
      },
      get: function (path) { var v = editorVerb("GET", path); return v ? edRun(h, p, v.verb, v.args) : none(); },
      post: function (path, body) {
        var v = editorVerb("POST", path, body); if (!v) return none();
        return v.verb === "draft-check" && v.args.draft ? edCheck(h, p, v.args) : edRun(h, p, v.verb, v.args);
      },
      confirmSubmit: function (d, go) {
        dialog("Submit on " + hostName(h), function (body) {
          body.appendChild(el("p", null, submitSentence(d, h, p)));
          body.appendChild(el("p", "muted", "The draft is saved first; " + hostName(h) + " checks the plan again before it acts."));
        }, "Submit", function () { go(); });
      },
      onChange: function () { // after a submit and on close: read the controls again once the editor is closed
        var box = $("editor"); if (box && !box.hidden) return;
        H.ctl.key = null; loadCtl(h, p); renderDetail();
      } }, { base: base });
  }
  function settingsPart(h, p, view) {
    var c = H.ctl, LD = win.LoopDrawer, part = el("div", "hub-full-part"); part.id = "hub-full-settings";
    part.appendChild(el("h5", null, "Settings"));
    var groups = settingGroups(view);
    if (!groups.length || !LD || !LD.formKeys) { part.appendChild(el("p", "muted", "The remote kit reports no settings.")); return part; }
    if (groups.indexOf(c.group) < 0) c.group = groups[0];
    var sel = el("select"); sel.id = "hub-set-group";
    groups.forEach(function (g) { option(sel, g, g); });
    sel.value = c.group;
    sel.addEventListener("change", function () { c.group = sel.value; renderDetail(); });
    field(part, "Group", sel);
    var tb = el("table", "hub-set-table"), tbody = el("tbody");
    settingRows(view, c.group, LD.formKeys).forEach(function (r) {
      var tr = el("tr"); tr.id = "hub-set-" + r.key;
      tr.appendChild(el("td", "lbl", r.key));
      tr.appendChild(el("td", null, r.value === "" ? "(empty)" : r.value));
      tr.appendChild(el("td", "muted small", r.source + (r.changed ? " · default " + (r.def || "(empty)") : "")));
      var td = el("td");
      chip(td, "Change…", "hub-set-edit-" + r.key, null, function () { settingDialog(h, p, view, r); });
      if (r.source === "overlay") chip(td, "Use default", null, null, function () {
        confirmSend(h, p, "Use the default of " + r.key, r.key + " goes back to " + (r.def || "(empty)") + ".", "control", { op: "unset", key: r.key });
      });
      tr.appendChild(td); tbody.appendChild(tr);
    });
    tb.appendChild(tbody); part.appendChild(tb);
    var row = el("div", "ctl-btns");
    chip(row, "Undo last change", "hub-set-undo", null, function () { confirmSend(h, p, "Undo last change", "Undo the last settings change of " + p + "?", "control", { op: "undo" }); });
    chip(row, "Reset all…", "hub-set-reset", null, function () { confirmSend(h, p, "Reset all settings…", "Remove every settings change made from the dashboards of " + p + " (models.conf stays)?", "control", { op: "reset" }); });
    chip(row, "Save as defaults…", "hub-set-defaults", null, function () { confirmSend(h, p, "Save as defaults…", "Write the current settings of " + p + " into its loopster/models.conf (committed by the runner)?", "save-defaults", {}); });
    part.appendChild(row);
    // presets
    var pr = view.presets && typeof view.presets === "object" ? view.presets : {}, owner = list(pr.owner).map(str);
    var names = list(pr.builtin).map(str).concat(owner), ps = el("select"); ps.id = "hub-preset";
    names.forEach(function (n) { option(ps, n, n + (owner.indexOf(n) >= 0 ? " (saved)" : "")); });
    var prow = el("div", "ctl-btns"); field(prow, "Preset", ps);
    chip(prow, "Apply…", "hub-preset-apply", names.length ? null : "no preset", function () {
      confirmSend(h, p, "Apply preset " + ps.value, "Apply preset " + ps.value + " to the settings of " + p + "?", "control", { op: "preset", verb: "apply", name: ps.value });
    });
    chip(prow, "Delete…", "hub-preset-delete", owner.length ? null : "no saved preset", function () {
      if (owner.indexOf(ps.value) < 0) { c.msg = { ok: false, text: "✗ Delete preset: built-in presets cannot be deleted" }; renderDetail(); return; }
      confirmSend(h, p, "Delete preset " + ps.value, "Delete the saved preset " + ps.value + " on " + hostName(h) + "?", "control", { op: "preset", verb: "delete", name: ps.value });
    });
    chip(prow, "Save current as…", "hub-preset-save", null, function () {
      var n;
      dialog("Save the settings as a preset", function (body) { n = field(body, "Name", inp("hub-preset-name", "", "my-preset")); }, "Save", function () {
        if (!n.value.trim()) { n.focus(); return false; }
        send(h, p, "Save preset " + n.value.trim(), "control", { op: "preset", verb: "save", name: n.value.trim() });
      });
    });
    part.appendChild(prow);
    return part;
  }
  function settingDialog(h, p, view, r) {
    var input;
    dialog("Change " + r.key, function (body) {
      if (r.type === "bool") { input = el("select"); option(input, "1", "on"); option(input, "0", "off"); input.value = r.value === "1" || r.value === "true" ? "1" : "0"; }
      else if (r.type === "enum" && r.choices.length) { input = el("select"); r.choices.forEach(function (o) { option(input, o, o); }); input.value = r.value; }
      else if (r.type === "rung") { input = rungSelect("x", view, r.value); }
      else input = inp("x", r.value);
      input.id = "hub-set-value";
      field(body, r.key, input);
      body.appendChild(el("p", "muted", "Now: " + (r.value || "(empty)") + " (" + r.source + "). Default: " + (r.def || "(empty)") + "." +
        (r.applies ? " Applies at " + r.applies + "." : "")));
      body.appendChild(el("p", "muted", "On " + hostName(h) + ", " + p + "; that machine checks the value."));
    }, "Set", function () {
      send(h, p, "Set " + r.key, "control", { op: "set", key: r.key, value: input.value.trim() });
    });
  }
  function overridesPart(h, p, view) {
    var part = el("div", "hub-full-part"); part.id = "hub-full-overrides";
    part.appendChild(el("h5", null, "Rung overrides"));
    var rows = overrideRows(view);
    if (!rows.length) part.appendChild(el("p", "muted", "No override: every step runs on its tag's rung."));
    rows.forEach(function (o) {
      var row = el("div", "ctl-inline ctl-q-row");
      row.appendChild(el("span", "lbl", o.program + " · " + o.target)); row.appendChild(el("span", null, " " + o.rung + " "));
      chip(row, "Clear", null, null, function () {
        confirmSend(h, p, "Clear override " + o.target, o.target + " of phase " + o.program + " goes back to its tag's rung.", "control",
          { op: "override", verb: "clear", program: o.program, target: o.target });
      });
      part.appendChild(row);
    });
    var bar_ = el("div", "ctl-btns");
    chip(bar_, "Set override…", "hub-ovr-set", ladderOf(view).length ? null : "no ladder", function () {
      var pg, tg, rg;
      dialog("Set a rung override", function (body) {
        pg = field(body, "Phase (program slug)", inp("hub-ovr-program", rows.length ? rows[0].program : ""));
        tg = field(body, "Step or topic id", inp("hub-ovr-target", "", "S004 or T2"));
        rg = field(body, "Rung", rungSelect("hub-ovr-rung", view));
      }, "Set", function () {
        if (!pg.value.trim() || !tg.value.trim()) { (pg.value.trim() ? tg : pg).focus(); return false; }
        send(h, p, "Override " + tg.value.trim() + " = " + rg.value, "control",
          { op: "override", verb: "set", program: pg.value.trim(), target: tg.value.trim(), rung: rg.value });
      });
    });
    if (rows.length) chip(bar_, "Clear all…", "hub-ovr-clear-all", null, function () {
      confirmSend(h, p, "Clear all overrides…", "Clear every rung override of " + p + "?", "control", { op: "override", verb: "clear", all: true });
    });
    part.appendChild(bar_);
    return part;
  }
  function requestsPart(h, p, view) {
    var part = el("div", "hub-full-part"); part.id = "hub-full-requests";
    part.appendChild(el("h5", null, "Steps and requests"));
    part.appendChild(el("p", "card-sub", "Notes, new steps and deferrals are committed by the remote runner between steps (at once when no runner is active)."));
    var bar_ = el("div", "ctl-btns");
    chip(bar_, "Note…", "hub-rq-note", null, function () {
      var where, st, tx;
      dialog("Add a note", function (body) {
        where = el("div"); radio(where, "hub-note-where", "step", "for one step", true); radio(where, "hub-note-where", "context", "for every remaining step");
        body.appendChild(where);
        st = field(body, "Step id", inp("hub-note-step", "", "S004"));
        tx = el("textarea"); tx.id = "hub-note-text"; tx.rows = 3; tx.maxLength = 1000; field(body, "Note", tx);
      }, "Add note", function () {
        var ctx = picked(where, "hub-note-where") === "context", t = tx.value.replace(/\s+/g, " ").trim();
        if (!t || (!ctx && !st.value.trim())) { (t ? st : tx).focus(); return false; }
        send(h, p, "Note", "note", ctx ? { context: true, text: t } : { step: st.value.trim(), text: t });
      });
    });
    chip(bar_, "Append step…", "hub-rq-append", null, function () {
      var f = {}, err;
      dialog("Append a step", function (body) {
        f.text = field(body, "What to do", inp("hub-app-text", ""));
        f.rung = field(body, "Rung", rungSelect("hub-app-rung", view));
        f.est = field(body, "Est (minutes)", inp("hub-app-est", "", "12"));
        f.tok = field(body, "Tokens", inp("hub-app-tok", "", "1.5M"));
        f.verify = field(body, "Verify", inp("hub-app-verify", "", "the command that proves it"));
        err = errLine(body);
      }, "Append step", function () {
        var r = appendLine({ text: f.text.value, rung: f.rung.value, est: f.est.value, tok: f.tok.value, verify: f.verify.value });
        if (r.error) { err.textContent = r.error; return false; }
        send(h, p, "Append step", "append-step", { text: r.line });
      });
    });
    chip(bar_, "Defer…", "hub-rq-defer", null, function () {
      var st, rs, ty;
      dialog("Defer a step", function (body) {
        st = field(body, "Step id", inp("hub-def-step", "", "S004"));
        rs = field(body, "Reason", inp("hub-def-reason", ""));
        ty = field(body, "Type the step id again to confirm", inp("hub-def-confirm", ""));
        body.appendChild(el("p", "muted", "The runner skips the step; its notes go to the owner queue."));
      }, "Defer", function () {
        var s = st.value.trim();
        if (!s || ty.value.trim() !== s) { ty.focus(); return false; }
        send(h, p, "Defer " + s, "defer", rs.value.trim() ? { step: s, reason: rs.value.trim() } : { step: s }, s);
      });
    });
    chip(bar_, "Un-defer…", "hub-rq-undefer", null, function () {
      var st;
      dialog("Un-defer a step", function (body) { st = field(body, "Step id", inp("hub-undef-step", "", "S004")); }, "Un-defer", function () {
        if (!st.value.trim()) { st.focus(); return false; }
        send(h, p, "Un-defer " + st.value.trim(), "undefer", { step: st.value.trim() });
      });
    });
    chip(bar_, "Undo step…", "hub-rq-undo", null, function () {
      var st;
      dialog("Undo a step", function (body) {
        st = field(body, "Step id", inp("hub-undo-step", "", "S004"));
        body.appendChild(el("p", "muted", "Next: " + hostName(h) + " lists what the undo would revert, before anything changes."));
      }, "Check", function () {
        if (!st.value.trim()) { st.focus(); return false; }
        undoDialog(h, p, st.value.trim());
      });
    });
    part.appendChild(bar_);
    var rq = requestRows(view);
    if (!rq.pending.length) part.appendChild(el("p", "muted", "No pending request."));
    rq.pending.forEach(function (r) {
      var row = el("div", "ctl-inline ctl-q-row");
      row.appendChild(el("span", "lbl", r.action)); row.appendChild(el("span", null, " " + r.text + " "));
      row.appendChild(el("span", "st-warn small", "waiting: " + r.waiting + " "));
      if (r.id) chip(row, "Cancel", null, null, function () { confirmSend(h, p, "Cancel " + r.action + " request", "Cancel the pending " + r.action + " request?", "request-cancel", { id: r.id }); });
      part.appendChild(row);
    });
    if (rq.failed.length) {
      part.appendChild(el("p", "card-sub", "Last " + rq.failed.length + " failed or cancelled:"));
      rq.failed.slice().reverse().forEach(function (r) {
        part.appendChild(el("p", "card-line st-bad", r.action + " " + r.text + " — " + r.reason));
      });
    }
    return part;
  }
  // Undo step: read the remote dry run (undo-plan), then the same checks as the local dialog (drawer.js undoView).
  function undoDialog(h, p, step) {
    var c = H.ctl, LD = win.LoopDrawer;
    c.busy = true; c.msg = { ok: true, text: "Reading the undo plan of " + step + "…" }; renderDetail();
    (c.inflight || Promise.resolve()).then(function () { return hubPost(actionBody(str(h.name), p, "undo-plan", { step: step })); }).then(function (r) {
      c.busy = false; c.msg = null; renderDetail();
      if (!r.ok || !LD || !LD.undoView) { c.msg = actionResult("Undo plan", r); renderDetail(); return; }
      var v = LD.undoView(r.data.result), force, typed, okB;
      dialog("Undo step " + step + " on " + hostName(h), function (body, ok) {
        okB = ok;
        body.appendChild(el("p", null, v.summary));
        v.commits.forEach(function (cm) { body.appendChild(el("p", "card-line", cm.sha + " " + cm.subject)); });
        v.refusals.forEach(function (t) { body.appendChild(el("p", "st-bad", "Refused: " + t)); });
        v.warnings.forEach(function (t) { body.appendChild(el("p", "st-warn", "Warning: " + t)); });
        if (v.needsForce) { var lb = el("label", "ctl-check"); force = el("input"); force.type = "checkbox"; force.id = "hub-undo-force"; lb.appendChild(force); lb.appendChild(el("span", null, " undo anyway (--force)")); body.appendChild(lb); }
        typed = field(body, "Type " + step + " to confirm", inp("hub-undo-confirm", ""));
        function upd() { okB.disabled = !LD.undoCanSubmit(v, force ? force.checked : false, typed.value); }
        typed.addEventListener("input", upd); if (force) force.addEventListener("change", upd); upd();
      }, "Undo step", function () {
        if (!LD.undoCanSubmit(v, force ? force.checked : false, typed.value)) return false;
        send(h, p, "Undo step " + step, "undo-step", { step: step, force: !!(force && force.checked) }, step);
      });
    });
  }
  function queuePart(h, p, view) {
    var part = el("div", "hub-full-part"); part.id = "hub-full-queue";
    part.appendChild(el("h5", null, "Queue"));
    var rows = queueRows(view);
    if (!rows.length) part.appendChild(el("p", "muted", "No queued phase."));
    var VL = { "queue-hold": "Hold", "queue-release": "Release", "queue-restore": "Restore", "queue-remove": "Remove…" };
    rows.forEach(function (q) {
      var row = el("div", "ctl-inline ctl-q-row"); row.id = "hub-q-" + q.slug;
      row.appendChild(el("span", "badge", q.state)); row.appendChild(el("span", "lbl", " " + q.slug + " "));
      if (q.state === "queued") {
        chip(row, "↑", null, q.order_up ? null : "already first", function () { send(h, p, "Move " + q.slug + " up", "queue-reorder", { order: q.order_up }); });
        chip(row, "↓", null, q.order_down ? null : "already last", function () { send(h, p, "Move " + q.slug + " down", "queue-reorder", { order: q.order_down }); });
      }
      q.acts.forEach(function (verb) {
        chip(row, VL[verb], null, null, function () {
          if (verb !== "queue-remove") return confirmSend(h, p, VL[verb] + " " + q.slug, VL[verb] + " queued phase " + q.slug + " on " + hostName(h) + "?", verb, { entry: q.entry });
          var ty;
          dialog("Remove queued phase " + q.slug, function (body) {
            body.appendChild(el("p", null, "The phase leaves the queue (it can be restored)."));
            ty = field(body, "Type " + q.slug + " to confirm", inp("hub-q-confirm", ""));
          }, "Remove", function () {
            if (ty.value.trim() !== q.slug) { ty.focus(); return false; }
            send(h, p, "Remove " + q.slug, "queue-remove", { entry: q.entry }, q.slug);
          });
        });
      });
      part.appendChild(row);
    });
    var bar_ = el("div", "ctl-btns");
    chip(bar_, "Queue a program…", "hub-q-program", null, function () {
      var sl, tx;
      dialog("Queue a program on " + hostName(h), function (body) {
        sl = field(body, "Slug", inp("hub-qp-slug", "", "my-next-phase"));
        tx = el("textarea"); tx.id = "hub-qp-text"; tx.rows = 10; tx.cols = 60; field(body, "Program (TASKS.md text)", tx);
        body.appendChild(el("p", "muted", "The remote checks the program before it joins the queue."));
      }, "Queue", function () {
        if (!sl.value.trim() || !tx.value.trim()) { (sl.value.trim() ? tx : sl).focus(); return false; }
        send(h, p, "Queue program " + sl.value.trim(), "queue-program", { slug: sl.value.trim(), text: tx.value });
      });
    });
    part.appendChild(bar_);
    return part;
  }
  function machinePart(h, p, view) {
    var st = view.state || {}, part = el("div", "hub-full-part"); part.id = "hub-full-machine";
    part.appendChild(el("h5", null, "Kit, autostart and notifications"));
    var up = st.upgrade, bar_ = el("div", "ctl-btns");
    if (up) {
      part.appendChild(el("p", "card-line", "⬆ kit upgrade scheduled" + (up.at ? " at the end of the " + (up.at === "program" ? "phase" : "step") : "")));
      chip(bar_, "Cancel upgrade", "hub-up-cancel", null, function () { confirmSend(h, p, "Cancel upgrade", "Cancel the scheduled kit upgrade of " + p + "?", "upgrade", { cancel: true }); });
    } else {
      chip(bar_, "Upgrade after step…", "hub-up-step", null, function () { confirmSend(h, p, "Upgrade after step", "Install " + hostName(h) + "'s machine kit into " + p + " after the current step?", "upgrade", { at: "step" }); });
      chip(bar_, "Upgrade after phase…", "hub-up-program", null, function () { confirmSend(h, p, "Upgrade after phase", "Install " + hostName(h) + "'s machine kit into " + p + " after the current phase?", "upgrade", { at: "program" }); });
    }
    var on = !!st.autostart;
    chip(bar_, on ? "Autostart off…" : "Autostart on…", "hub-autostart", null, function () {
      confirmSend(h, p, on ? "Autostart off" : "Autostart on", on ? "Stop restarting the runner of " + p + " at boot?" : "Restart the runner of " + p + " at boot on " + hostName(h) + "?", "autostart", { state: on ? "off" : "on" });
    });
    part.appendChild(bar_);
    part.appendChild(el("p", "card-sub", "Autostart is " + (on ? "on" : "off") + "."));
    var nrow = el("div", "ctl-btns"), ch = el("select"); ch.id = "hub-notify-channel";
    ["ntfy", "telegram", "email", "desktop", "webhook"].forEach(function (x) { option(ch, x, x); });
    field(nrow, "Channel", ch);
    chip(nrow, "Send a test…", "hub-notify-test", null, function () {
      confirmSend(h, p, "Notification test", "Send one test message on " + ch.value + " from " + hostName(h) + "?", "notify-test", { channel: ch.value });
    });
    part.appendChild(nrow);
    return part;
  }
  function runnerPart(h, p, view) {
    var st = view.state || {}, box = el("div", "hub-ctl-runner"), LD = win.LoopDrawer;
    box.appendChild(el("h4", null, "Runner"));
    var cur = st.current && st.current.step ? str(st.current.step) : "";
    box.appendChild(el("p", "card-value", (st.runner_active ? "● running" : "○ stopped") + (cur ? " · step " + cur : "")));
    var facts = [];
    if (st.stop_flag) facts.push("⚑ stop requested: ends after the current step");
    if (st.stop_after_program) facts.push("⚑ stopping after phase " + (str(st.stop_after_program.program) || "current"));
    var hu = st.hold ? epochOf(st.hold.until) : null;
    if (st.hold) facts.push("⏸ paused " + (hu ? "until " + when(hu) : "until released") + (st.hold.reason ? " — " + str(st.hold.reason) : ""));
    var nsx = LD && LD.schedText ? LD.schedText(st.next_scheduled, fmtAt) : "";
    if (nsx) facts.push("⏲ " + nsx);
    facts.forEach(function (f) { box.appendChild(el("p", "card-line", f)); });
    var row = el("div", "ctl-btns"), offs = [];
    runnerButtons(view).forEach(function (b) {
      var x = el("button", "chip", b.label); x.type = "button"; x.id = "hub-ctl-" + b.id;
      var why = b.why || (H.ctl.busy ? "busy" : null);
      if (why) { x.disabled = true; x.title = why; if (b.why) offs.push(b.label + ": " + b.why); }
      x.addEventListener("click", function () {
        if (b.ask === "pause") return schedDialog(h, p, "pause");
        if (b.ask === "kill") return killDialog(h, p, b.step);
        dialog(b.label + " on " + hostName(h), function (body) {
          body.appendChild(el("p", null, b.label.replace(/…$/, "") + " the runner of " + p + " on " + hostName(h) + "?"));
          body.appendChild(el("p", "muted", "The request goes over SSH; " + hostName(h) + " checks it again before it acts."));
        }, b.label.replace(/…$/, ""), function () { send(h, p, b.label, b.verb, b.args); });
      });
      row.appendChild(x);
    });
    box.appendChild(row);
    offs.forEach(function (t) { box.appendChild(el("p", "card-sub ctl-why-off", "Disabled: " + t)); });
    return box;
  }
  function schedPart(h, p, sc) {
    var box = el("div", "hub-ctl-sched"), LD = win.LoopDrawer;
    box.appendChild(el("h4", null, "Schedule"));
    box.appendChild(el("p", "card-sub", "Pause, stop, resume or start this runner later. Times are in this browser's zone."));
    var row = el("div", "ctl-btns");
    [["pause", "Pause…"], ["stop", "Stop after a step…"], ["resume", "Resume or start…"]].forEach(function (w) {
      var x = el("button", "chip", w[1]); x.type = "button"; x.id = "hub-sch-" + w[0];
      x.disabled = H.ctl.busy || !LD;
      x.addEventListener("click", function () { schedDialog(h, p, w[0]); });
      row.appendChild(x);
    });
    box.appendChild(row);
    if (!sc) { box.appendChild(el("p", "muted", "Loading the schedule…")); return box; }
    if (sc.error) box.appendChild(el("p", "card-sub ctl-why-off", "Schedule: " + str(sc.error)));
    var rows = LD && LD.schedRows ? LD.schedRows(sc.rules, fmtAt) : [], ul = el("ul", "sch-list"); ul.id = "hub-sch-list";
    rows.forEach(function (r) {
      var li = el("li", "sch-row");
      li.appendChild(el("span", "badge", r.state)); li.appendChild(el("span", "sch-text", " " + r.text));
      if (r.result) li.appendChild(el("span", "sub muted", " " + r.result));
      if (r.cancel) {
        var cb = el("button", "chip sch-cancel", "Cancel"); cb.type = "button"; cb.disabled = H.ctl.busy;
        cb.addEventListener("click", function () {
          dialog("Cancel a scheduled action", function (body) {
            body.appendChild(el("p", null, "Cancel “" + r.text + "” on " + hostName(h) + "? Nothing else changes."));
          }, "Cancel the action", function () { send(h, p, "Cancel scheduled action", "schedule-cancel", { id: r.id }); });
        });
        li.appendChild(cb);
      }
      ul.appendChild(li);
    });
    if (rows.length) box.appendChild(ul); else box.appendChild(el("p", "muted", "No scheduled action."));
    var startPending = (sc.rules || []).some(function (r) { return r && r.state === "pending" && /^(resume-at|start-at|resume-after)$/.test(r.kind); });
    if (startPending && sc.scheduler && sc.scheduler.running === false) {
      box.appendChild(el("p", "card-line st-warn", "The machine scheduler is not running on " + hostName(h) +
        ": a resume or start of a stopped runner fires only while it runs. Start it on that machine (loopster scheduler start); the hub cannot."));
    }
    return box;
  }
  function send(h, p, label, verb, args, confirm) {
    var c = H.ctl;
    if (c.busy) return;
    c.busy = true; c.msg = { ok: true, text: label + "…" }; renderDetail();
    (c.inflight || Promise.resolve()).then(function () {
      return hubPost(actionBody(str(h.name), p, verb, args, confirm));
    }).then(function (r) {
      c.busy = false; c.msg = actionResult(label, r);
      c.key = ctlKey(h, p); loadCtl(h, p); renderDetail();
    });
  }
  // Modal dialog (one at a time), the local page's classes: build(body, okButton); ok() returns false to stay open.
  function dialog(title, build, okLabel, ok) {
    var dl = $("hub-dialog");
    if (!dl) { dl = el("dialog", "ctl-dialog"); dl.id = "hub-dialog"; doc.body.appendChild(dl); }
    clear(dl);
    var f = el("form", "ctl-dlg-form"); f.method = "dialog";
    var t = el("h3", null, title); t.id = "hub-dialog-title"; f.appendChild(t);
    dl.setAttribute("aria-labelledby", "hub-dialog-title");
    var body = el("div", "ctl-dlg-body"); f.appendChild(body);
    var bar_ = el("div", "ctl-btns"), okB = el("button", "chip on", okLabel); okB.type = "submit"; okB.id = "hub-dialog-ok";
    var noB = el("button", "chip", "Cancel"); noB.type = "button";
    noB.addEventListener("click", function () { dl.close(); });
    bar_.appendChild(okB); bar_.appendChild(noB); f.appendChild(bar_);
    f.addEventListener("submit", function (ev) { ev.preventDefault(); if (ok() !== false) dl.close(); });
    dl.appendChild(f);
    build(body, okB);
    if (typeof dl.showModal === "function") { if (!dl.open) dl.showModal(); } else dl.setAttribute("open", "");
  }
  function radio(parent, name, value, label, checked) {
    var lb = el("label", "ctl-radio"), r = el("input"); r.type = "radio"; r.name = name; r.value = value; r.checked = !!checked;
    lb.appendChild(r); lb.appendChild(el("span", null, " " + label)); parent.appendChild(lb); return r;
  }
  function picked(parent, name) { var r = parent.querySelector("input[name=" + name + "]:checked"); return r ? r.value : null; }
  function p2(n) { return (n < 10 ? "0" : "") + n; }
  function toLocal(ts) { var d = new Date(ts * 1000); return d.getFullYear() + "-" + p2(d.getMonth() + 1) + "-" + p2(d.getDate()) + "T" + p2(d.getHours()) + ":" + p2(d.getMinutes()); }
  function fromLocal(v) { var m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(v || ""); return m ? new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]).getTime() / 1000 : null; }
  function option(sel, value, text) { var o = el("option", null, text); o.value = value; sel.appendChild(o); return o; }
  function stepOptions(sel, steps, programs) {
    clear(sel);
    if (!steps.length && !(programs || []).length) { option(sel, "", "no pending step").disabled = true; return; }
    steps.forEach(function (s) { option(sel, s.id, s.id + (s.state === "running" ? " (running)" : "") + (s.title ? " — " + str(s.title).slice(0, 60) : "")); });
    (programs || []).forEach(function (pg) { option(sel, pg.slug, "phase " + pg.slug + " finished (" + pg.state + ")"); });
  }
  // The local Schedule dialog (app.js schedDialog), bound to one host: drawer.js builds and checks the request.
  function schedDialog(h, p, what) {
    var LD = win.LoopDrawer, body, okBtn;
    if (!LD || !LD.schedRequest) return;
    var titles = { pause: "Pause the runner on " + hostName(h), stop: "Stop after a step on " + hostName(h), resume: "Resume or start the runner on " + hostName(h) };
    var whens = what === "pause" ? [["now", "Now"], ["time", "At a time"], ["step", "Right after a step is done"], ["program", "When the current phase is finished (the runner stops)"]]
      : what === "stop" ? [["step", "Right after a step is done"]]
      : [["now", "Now"], ["time", "At a time"], ["other", "When a step or phase of another project on " + hostName(h) + " is done"]];
    var nowS_ = nowS();
    dialog(titles[what], function (b, okB) {
      body = b; okBtn = okB;
      b.appendChild(el("p", "muted", "Times are in this browser's zone. A running step always finishes first."));
      var fw = el("fieldset", "ctl-fs"); fw.appendChild(el("legend", null, "When"));
      whens.forEach(function (w, i) { radio(fw, "swhen", w[0], w[1], i === 0); });
      b.appendChild(fw);
      var tl = el("label", "ctl-radio sch-for-time", "Time "), ti = el("input"); ti.type = "datetime-local"; ti.name = "sat";
      ti.value = toLocal(Math.ceil(nowS_ / 3600) * 3600 + 3600); tl.appendChild(ti); b.appendChild(tl);
      var sl = el("label", "ctl-radio sch-for-step", "Step "), ss = el("select"); ss.name = "sstep";
      stepOptions(ss, LD.schedSteps(H.plat && H.plat.tree), null); sl.appendChild(ss); b.appendChild(sl);
      if (what === "resume") {
        var pl = el("label", "ctl-radio sch-for-other", "Project "), ps = el("select"); ps.name = "splat";
        var others = (Array.isArray(h.platforms) ? h.platforms : []).filter(function (x) { return x && x.id && x.id !== p; });
        option(ps, "", others.length ? "pick a project" : "no other project").disabled = true;
        others.forEach(function (x) { option(ps, str(x.id), str(x.name) || str(x.id)); });
        ps.value = "";
        var gl = el("label", "ctl-radio sch-for-other", "Step or phase "), gs = el("select"); gs.name = "starget";
        option(gs, "", "pick a project first").disabled = true;
        ps.addEventListener("change", function () {
          var pid = ps.value; clear(gs); option(gs, "", "loading…").disabled = true;
          get("/api/hub/platform?h=" + encodeURIComponent(str(h.name)) + "&p=" + encodeURIComponent(pid)).then(function (d) {
            if (ps.value === pid) stepOptions(gs, LD.schedSteps(d && d.tree), LD.schedPrograms(d && d.tree));
          }, function (e) { clear(gs); option(gs, "", "unavailable: " + e.message).disabled = true; });
        });
        pl.appendChild(ps); gl.appendChild(gs); b.appendChild(pl); b.appendChild(gl);
        var kl = el("label", "ctl-radio"), kc = el("input"); kc.type = "checkbox"; kc.name = "sstart";
        kl.appendChild(kc); kl.appendChild(el("span", null, " Start only: keep a pause (only for a time)")); b.appendChild(kl);
      }
      if (what === "pause") {
        var fd = el("fieldset", "ctl-fs sch-for-pause"); fd.appendChild(el("legend", null, "How long"));
        radio(fd, "sdur", "indefinite", "Until released", true);
        var rh = radio(fd, "sdur", "hours", "For N hours", false);
        var hi = el("input"); hi.type = "text"; hi.name = "shours"; hi.size = 6; hi.value = "2"; hi.setAttribute("inputmode", "decimal");
        hi.setAttribute("aria-label", "Hours (0.25 to 720)"); rh.parentNode.appendChild(hi);
        var ru = radio(fd, "sdur", "until", "Until a time", false);
        var ui = el("input"); ui.type = "datetime-local"; ui.name = "suntil"; ui.value = toLocal(Math.ceil(nowS_ / 3600) * 3600 + 3 * 3600);
        ui.setAttribute("aria-label", "Until"); ru.parentNode.appendChild(ui);
        b.appendChild(fd);
      }
      var nl = el("label", "ctl-radio sch-for-rule", "Note (optional) "), ni = el("input"); ni.type = "text"; ni.name = "snote"; ni.maxLength = 120;
      nl.appendChild(ni); b.appendChild(nl);
      var er = el("p", "ctl-err", ""); er.id = "hub-dlg-err"; b.appendChild(er);
      function sync() {
        var w = picked(b, "swhen");
        function show(cls, on) { Array.prototype.forEach.call(b.querySelectorAll("." + cls), function (n) { n.hidden = !on; }); }
        show("sch-for-time", w === "time"); show("sch-for-step", w === "step"); show("sch-for-other", w === "other");
        show("sch-for-pause", w !== "program"); show("sch-for-rule", w === "time" || w === "step" || w === "other");
        er.textContent = ""; delete er.dataset.confirmed; okBtn.textContent = "Send";
      }
      Array.prototype.forEach.call(b.querySelectorAll("input, select"), function (n) { n.addEventListener("change", sync); });
      sync();
    }, "Send", function () {
      var err = $("hub-dlg-err"), q = function (n) { return body.querySelector("[name=" + n + "]"); };
      var f = { what: what, when: picked(body, "swhen") };
      if (what === "resume" && q("sstart") && q("sstart").checked && f.when !== "other") f.what = "start";
      if (f.when === "time") f.at = fromLocal(q("sat").value);
      if (f.when === "step") f.step = q("sstep").value;
      if (f.when === "other") { f.platform = q("splat").value; f.target = q("starget").value; }
      if (what === "pause" && f.when !== "program") {
        var dur = picked(body, "sdur");
        if (dur === "hours") f.hours = q("shours").value.trim();
        else if (dur === "until") f.until = fromLocal(q("suntil").value);
      }
      if (q("snote") && f.when !== "now" && f.when !== "program") f.note = q("snote").value;
      var req = LD.schedRequest(f, nowS());
      if (req.error) { err.textContent = req.error + "."; delete err.dataset.confirmed; return false; }
      var text = LD.schedSummary(req, fmtAt), key = JSON.stringify(req);
      if (err.dataset.confirmed !== key) { // confirm: the plain sentence first, the second press sends it
        err.dataset.confirmed = key;
        err.textContent = text.replace(/\.$/, "") + " on " + hostName(h) + ". Press Confirm to send it.";
        okBtn.textContent = "Confirm";
        return false;
      }
      send(h, p, text.replace(/\.$/, ""), req.action, req.args);
    });
  }
  var KILL_MODES = [["retry", "Retry on the same rung"], ["escalate", "Escalate one rung"], ["defer", "Defer the step"], ["stop", "Stop the runner"]];
  function killDialog(h, p, step) {
    if (!step) return;
    var typed, okBtn, body;
    dialog("Kill step " + step + " on " + hostName(h), function (b, okB) {
      body = b; okBtn = okB;
      b.appendChild(el("p", null, "The running attempt of " + step + " on " + hostName(h) + " is ended at once. Its uncommitted work stays for the next attempt."));
      var fs = el("fieldset", "ctl-fs"); fs.appendChild(el("legend", null, "After the kill"));
      KILL_MODES.forEach(function (m, i) { radio(fs, "kmode", m[0], m[1], i === 0); });
      b.appendChild(fs);
      var lb = el("label", "ctl-radio", "Type the step id (" + step + ") to confirm ");
      typed = el("input"); typed.type = "text"; typed.id = "hub-kill-confirm"; typed.autocomplete = "off";
      lb.appendChild(typed); b.appendChild(lb);
      okB.disabled = true;
      typed.addEventListener("input", function () { okBtn.disabled = typed.value.trim() !== step; });
    }, "Kill now", function () {
      if (typed.value.trim() !== step) return false;
      var mode = picked(body, "kmode") || "retry";
      send(h, p, "Kill " + step + " (" + mode + ")", "kill", { step: step, mode: mode }, step);
    });
  }

  // ---------- drill-down ----------
  function route() {
    var to = onOverview() ? overviewRedirect(win.location.pathname, win.location.hash) : null;
    if (to) { win.location.replace(to); return; } // HUB-REMOTE § 5.1: the project opens on the main page
    var v = parseHash(win.location.hash);
    H.view = v;
    if (H.platTimer) { win.clearTimeout(H.platTimer); H.platTimer = null; }
    $("hub-overview").hidden = !!v;
    $("hub-detail").hidden = !v;
    if (v) { H.plat = null; renderDetail(); loadPlatform(); }
  }
  function loadPlatform() {
    var v = H.view; if (!v) return;
    var seq = ++H.platSeq;
    get("/api/hub/platform?h=" + encodeURIComponent(v.h) + "&p=" + encodeURIComponent(v.p)).then(function (d) {
      if (seq !== H.platSeq) return;
      H.plat = d; renderDetail();
    }).catch(function (e) {
      if (seq !== H.platSeq) return;
      H.plat = { ok: false, error: e.message }; renderDetail();
    }).then(function () {
      if (seq === H.platSeq && H.view) H.platTimer = win.setTimeout(loadPlatform, PLATFORM_EVERY);
    });
  }
  function hostOf(name) {
    return ((H.data && H.data.hosts) || []).filter(function (h) { return h.name === name; })[0] || { name: name };
  }
  function renderDetail() { // a live re-render keeps the steps table's place (4.5 S009h)
    var root = $("hub-detail"), LV = win.LoopView, back = root && LV && LV.keepTableScroll ? LV.keepTableScroll(root) : null;
    try { renderDetailNow(); } finally { if (back) back(); }
  }
  function renderDetailNow() {
    var root = $("hub-detail"), v = H.view; clear(root);
    if (!v) return;
    var h = hostOf(v.h), d = H.plat;
    var nav = el("div", "panel-head");
    var back = el("button", "chip hub-back", onOverview() ? "← Overview" : "← All hosts"); back.type = "button";
    back.addEventListener("click", function () { win.location.hash = ""; });
    nav.appendChild(back);
    var snap = d && d.snapshot, title = hostName(h) + " › " + ((snap && snap.program) ? v.p + " — " + str(snap.program) : v.p);
    nav.appendChild(el("h2", "hub-detail-title", title));
    root.appendChild(nav);
    root.appendChild(levelLine(h));
    if (canControl(h)) root.appendChild(controlsView(h, v.p));
    if (!d) { root.appendChild(el("p", "muted", "Loading…")); return; }
    if (d.error) root.appendChild(el("p", "hub-err", d.error + (snap ? " (showing the last good data from " + ago(nowS() - d.updated) + ")" : "")));
    if (num(d.updated)) root.appendChild(el("p", "card-sub", "read " + ago(nowS() - d.updated)));
    if (snap) root.appendChild(statusCards(snap));
    if (snap && snap.problems) root.appendChild(problemsView(snap));
    if (d.tree) root.appendChild(stepsView(d.tree, problemLabels(snap)));
    if (d.log) root.appendChild(logView(d.log));
  }
  function statusCards(s) {
    var wrap = el("section", "cards hub-status"); wrap.setAttribute("aria-label", "Status");
    function card(title, value, sub) {
      var c = el("div", "card"); c.appendChild(el("div", "card-title", title)); c.appendChild(el("div", "card-value", value));
      if (sub) c.appendChild(el("div", "card-sub", sub)); wrap.appendChild(c); return c;
    }
    var f = frac(s.steps_done, s.steps_total);
    var pc = card("Progress", num(s.steps_total) ? s.steps_done + " / " + s.steps_total + " steps" : "–", s.program ? str(s.program) : "");
    pc.appendChild(bar(f, "", Math.floor(100 * f) + "%"));
    card("Runner", s.runner_active ? "● running" : "○ stopped", s.stop_flag ? "stops after this step" : "");
    var run = Array.isArray(s.running) ? s.running : [];
    var cur = run.length ? run.map(function (r) { return str(r && r.id) + (r && r.rung ? " · " + str(r.rung) : ""); }).join(", ") : "none";
    card("Running", cur, run[0] && run[0].name ? str(run[0].name) : "");
    card("Wait", s.wait ? str(s.wait) : "none", num(s.waiting_until) && s.waiting_until > 0 ? "until " + when(s.waiting_until) : "");
    card("Pace", pace(s.pace), "expected ÷ actual time");
    card("Finish", when(s.eta_busy), num(s.remaining_steps) ? s.remaining_steps + " steps left" : "");
    return wrap;
  }
  function problemsView(snap) { // FEATURES § 14.10: the Problems panel, read only (no hub verbs for its actions in 4.2)
    var sec = el("section", "panel hub-problems"), r = problemRows(snap); sec.setAttribute("aria-label", "Problems");
    sec.appendChild(el("h3", null, "Problems"));
    if (r.note) { sec.appendChild(el("p", "muted", r.note)); return sec; }
    if (!r.rows.length) { sec.appendChild(el("p", "muted", "No problems.")); return sec; }
    var ul = el("ul", "hub-problem-list");
    r.rows.forEach(function (x) {
      var li = el("li"), head = el("div");
      head.appendChild(el("span", x.cls, x.label));
      if (x.step) head.appendChild(el("span", "mono", " " + x.step));
      if (x.since !== null) head.appendChild(el("span", "muted", " · since " + when(x.since)));
      li.appendChild(head);
      if (x.reason) li.appendChild(el("div", "card-sub", x.reason));
      var more = [x.now ? "Loopster " + x.now : "", x.next_check !== null ? "next check " + when(x.next_check) : "",
                  x.held_up.length ? "holds up " + x.held_up.slice(0, 8).join(", ") + (x.held_up.length > 8 ? " +" + (x.held_up.length - 8) : "") : ""].filter(Boolean);
      if (more.length) li.appendChild(el("div", "card-sub", more.join(" · ")));
      ul.appendChild(li);
    });
    sec.appendChild(ul);
    sec.appendChild(el("p", "muted small", "Read only here: retry, resolve and skip are on the project's own page."));
    return sec;
  }
  function stepsView(tree, labels) {
    labels = labels || {};
    var sec = el("section", "panel hub-steps"); sec.setAttribute("aria-label", "Steps");
    sec.appendChild(el("h3", null, "Steps"));
    var rows = stepRows(tree);
    var progs = ((tree && tree.programs) || []).filter(function (p) { return p && (p.state === "active" || p.state === "queued"); });
    var keys = progs.map(function (p) { return p.key; });
    rows = rows.filter(function (r) { return keys.indexOf(r.program.key) >= 0; });
    if (!rows.length) { sec.appendChild(el("p", "muted", "No running or queued program.")); return sec; }
    var t = el("table", "hub-steps-table"), hr = el("tr"), th = el("thead"), tb = el("tbody");
    ["Step", "Name", "State", "Rung", "Expected", "Actual", "Attempts"].forEach(function (k) { hr.appendChild(el("th", null, k)); });
    th.appendChild(hr); t.appendChild(th);
    var lastPh = null;
    rows.forEach(function (r) {
      var phKey = r.program.key + "#" + str(r.phase.name);
      if (phKey !== lastPh) {
        var pr = el("tr", "hub-phase"), c = el("th", null, str(r.program.title || r.program.slug) + " › " + str(r.phase.name));
        c.colSpan = 7; pr.appendChild(c); tb.appendChild(pr); lastPh = phKey;
      }
      var s = r.step, tr = el("tr", "st-" + str(s.state));
      tr.appendChild(el("td", "mono", s.id));
      tr.appendChild(el("td", null, s.name));
      var stc = el("td", null, s.state);
      (labels[s.id] || []).slice(0, 2).forEach(function (l) {
        stc.appendChild(doc.createTextNode(" "));
        stc.appendChild(el("span", "pb-badge " + (l === "blocked" || l === "stuck" ? "pb-red" : "pb-amber"), l));
      });
      tr.appendChild(stc);
      tr.appendChild(el("td", null, s.final_rung || s.rung || "–"));
      tr.appendChild(el("td", "num", num(s.est_secs) ? Math.round(s.est_secs / 60) + " min" : "–"));
      tr.appendChild(el("td", "num", num(s.secs) ? Math.round(s.secs / 60) + " min" : "–"));
      tr.appendChild(el("td", "num", num(s.attempts) ? s.attempts : "–"));
      tb.appendChild(tr);
    });
    t.appendChild(tb); sec.appendChild(el("div", "tscroll")).appendChild(t);
    return sec;
  }
  function logView(log) {
    var sec = el("section", "panel hub-log"); sec.setAttribute("aria-label", "Log");
    sec.appendChild(el("h3", null, "Log (last 200 lines)"));
    var ev = (log && Array.isArray(log.events)) ? log.events.slice(-200).reverse() : [];
    if (!ev.length) { sec.appendChild(el("p", "muted", "No log lines.")); return sec; }
    var ul = el("ul", "hub-log-list");
    ev.forEach(function (e) {
      if (!e || typeof e !== "object") return;
      var li = el("li"); li.appendChild(el("span", "muted mono", when(e.t) + " "));
      li.appendChild(el("span", null, e.text)); ul.appendChild(li);
    });
    sec.appendChild(ul);
    return sec;
  }

  // ---------- Warnings of every project of this machine (OWNER-UX § 6k.2, 4.5 S009l; warnlist.js) ----------
  // The dashboard's list (same render, filters, seen set and deep-link items); links open the dashboard there.
  var HW = { data: null, err: null, seq: 0, f: null };
  function hwFilters() {
    var LF = win.LoopFilters, W = win.LoopWarnings;
    if (!HW.f) HW.f = LF && W ? LF.restore("warnings", W.get(LF.SETS.warnings.store), win.location.hash) : {};
    return HW.f;
  }
  function loadWarnings() {
    var W = win.LoopWarnings; if (!W || !$("hub-warnings")) return;
    var seq = ++HW.seq;
    get("/api/warnings", null, tokenGet() || null).then(function (d) {
      if (seq !== HW.seq) return;
      HW.data = d; HW.err = null;
      if (d && d.loading) win.setTimeout(loadWarnings, 2000); // still being worked out (4.11 S006): ask again soon
      else W.saveSeen(W.pruneSeen(W.loadSeen(), d && d.warnings)); // only a whole list drops seen marks
      renderWarnings();
    }).catch(function (e) { if (seq === HW.seq) { HW.err = e.message || "network error"; renderWarnings(); } });
  }
  function renderWarnings() {
    var W = win.LoopWarnings, LF = win.LoopFilters, box = $("hub-warnings-list"); if (!W || !box) return;
    var list = (HW.data && Array.isArray(HW.data.warnings)) ? HW.data.warnings : [];
    var b = W.badge(list, W.loadSeen()), cnt = $("hub-warnings-count");
    if (cnt) { cnt.textContent = b.text; cnt.hidden = !b.n; if (b.tone) cnt.setAttribute("data-tone", b.tone); cnt.title = b.label; }
    W.render(doc, box, { list: list, seen: W.loadSeen(), filters: hwFilters(), selected: null,
      now: Date.now() / 1000, fmtFull: whenTz, idPrefix: "hwn", error: HW.err, loading: !HW.data || HW.data.loading === true,
      onFilter: function (f) {
        HW.f = f;
        if (LF) {
          W.put(LF.SETS.warnings.store, JSON.stringify(LF.items("warnings", f)));
          var hh = LF.withHash(win.location.hash, "warnings", f);
          if (hh !== (win.location.hash || "")) try { win.history.replaceState(null, "", win.location.pathname + win.location.search + hh); } catch (e) { /* still filters */ }
        }
        renderWarnings();
      },
      onSeen: function (w) { W.saveSeen(W.markSeen(W.loadSeen(), w)); renderWarnings(); },
      onUnsee: function (id) { W.saveSeen(W.unsee(W.loadSeen(), id)); renderWarnings(); },
      onLink: function (l, w) { // the dashboard of that project, its Warnings dialog narrowed to it
        var pid = w.project && w.project.id;
        win.location.assign("/" + (pid ? "?p=" + encodeURIComponent(pid) : "") + "#dlg=warnings" + (pid ? "&wproj=" + encodeURIComponent(pid) : ""));
      } });
  }

  function start() {
    if (win.LoopPanel) win.LoopPanel.mount({ page: "hub", pageOnly: true }); // the Page group (OWNER-UX § 6k.3 4)
    $("hub-ro").textContent = RO_ALL;
    get("/api/config").then(function (cfg) { // the Loopster version next to the title
      if (window.LoopTips && cfg && cfg.action_help) window.LoopTips.setActionHelp(cfg.action_help); // ⓘ tips (§ 6b)
      var v = $("brand-ver"); if (v && cfg && cfg.version) v.textContent = "v" + cfg.version;
      var d = cfg && cfg.display_tz, m = d && d.mode !== "local" ? parseInt(d.offset_min, 10) : NaN;
      if (isFinite(m)) TZ = m;
      H.cfgReadOnly = !!(cfg && cfg.read_only === true); if (H.data) renderOverview(); // § 6c.2 D: hides the switch
    }).catch(function () {});
    $("stale-reload").addEventListener("click", function () { win.location.reload(); });
    doc.addEventListener("visibilitychange", function () { if (doc.visibilityState === "visible") hostsNow(); });
    win.addEventListener("online", function () { hostsNow(); });
    if (SW) SW.arm();
    renderLock();
    win.addEventListener("hashchange", route);
    route();
    loadHosts();
    loadWarnings(); win.setInterval(function () { if (doc.visibilityState !== "hidden") loadWarnings(); }, 60000); // § 6k.2
    win.setInterval(tickUpdated, 1000);
    // the logo (§ 6c.2 A): no selected project, every monitored project of this machine; remote hosts do not count
    // the Overview (4.8 S009, § 19.1) keeps the brand colours: overview.js paints it, never a state
    if (!onOverview() && win.LoopBrand && win.LoopBrand.watchLogo) win.LoopBrand.watchLogo(get);
  }
  if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", start); else start();
  return api;
});
