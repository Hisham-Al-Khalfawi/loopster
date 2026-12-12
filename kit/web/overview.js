/* Overview page (4.8 S009, FEATURES § 19.1): one page for everything under monitoring. This part paints the Projects,
   Servers and Accounts cards from GET /api/overview (S008); hub.js (loaded on the same page) keeps the progress chart
   across servers, the server detail cards, the Warnings list and the detail panel of a remote project (#h=…&p=…).
   Project cards take their state, colour and glow from brand.js (projectDot/projectState, the logo's per-project rules:
   never amber, paused grey without glow); the header logo keeps the brand colours (LoopBrand.brandLogo). Remote values
   are plain text (textContent only). Node tests: module.exports (pure parts). */
(function (root, factory) {
  var api = factory(root && root.document ? root : null);
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root && root.document) root.LoopOverview = api;
})(typeof window !== "undefined" ? window : this, function (win) {
  "use strict";
  var EVERY = 10000;
  var KEYS = ["range", "from", "to", "server", "provider", "project"];
  var RANGES = ["24h", "7d", "30d", "90d", "all"];

  // ---------- pure helpers (Node tests) ----------
  function str(v) { return typeof v === "string" ? v : v === null || v === undefined ? "" : String(v); }
  function num(v) { return typeof v === "number" && isFinite(v); }
  // The page's URL query → the /api/overview query (only the § 19.1 keys, one value each; bad values left out).
  function apiQuery(search) {
    var out = [], seen = {};
    str(search).replace(/^\?/, "").split("&").forEach(function (kv) {
      if (!kv) return;
      var i = kv.indexOf("="), k = i < 0 ? kv : kv.slice(0, i), v = i < 0 ? "" : kv.slice(i + 1);
      try { k = decodeURIComponent(k); v = decodeURIComponent(v.replace(/\+/g, " ")); } catch (e) { return; }
      if (KEYS.indexOf(k) < 0 || seen[k] || !v) return;
      if (k === "range" && RANGES.indexOf(v) < 0) return;
      if ((k === "from" || k === "to") && !/^\d{4}-\d{2}-\d{2}$/.test(v)) return;
      seen[k] = true;
      out.push(encodeURIComponent(k) + "=" + encodeURIComponent(v));
    });
    return out.join("&");
  }
  // The URL query with KEY set to VALUE ("all" or empty removes it).
  function withFilter(search, key, value) {
    var parts = str(search).replace(/^\?/, "").split("&").filter(function (kv) {
      return kv && decodeURIComponent(kv.split("=")[0]) !== key;
    });
    if (value && value !== "all") parts.push(encodeURIComponent(key) + "=" + encodeURIComponent(value));
    return parts.length ? "?" + parts.join("&") : "";
  }
  function paceText(p) { // expected ÷ actual, as status.py: above 1 = faster than expected
    if (!num(p) || p <= 0) return "n/a";
    var d = Math.round((p - 1) * 100);
    return d === 0 ? "on pace" : Math.abs(d) + " % " + (d > 0 ? "faster" : "slower");
  }
  function tokensText(n) {
    if (!num(n)) return "n/a";
    if (n >= 1e9) return (n / 1e9).toFixed(1) + "B";
    if (n >= 1e6) return (n / 1e6).toFixed(1) + "M";
    if (n >= 1e3) return (n / 1e3).toFixed(1) + "k";
    return String(Math.round(n));
  }
  // cost {usd, priced, attempts, local} → "$1.23", "$1.23 *" (some attempts unpriced), "local" or "n/a".
  function costText(c) {
    if (!c || typeof c !== "object") return "n/a";
    if (c.local) return "local";
    if (!num(c.usd)) return "n/a";
    var t = "$" + (c.usd >= 100 ? c.usd.toFixed(0) : c.usd.toFixed(2));
    return num(c.attempts) && num(c.priced) && c.priced < c.attempts ? t + " *" : t;
  }
  function costTitle(c) {
    if (!c || !num(c.attempts) || !c.attempts) return "no attempt in the range";
    if (c.local) return "every attempt ran on a local model (no cost)";
    return c.priced + " of " + c.attempts + " attempts priced";
  }
  function isLocal(c) { return !c.server || c.server === "local"; }
  // Local projects first, then by server and name.
  function sortCards(cards) {
    return (Array.isArray(cards) ? cards : []).filter(function (c) { return c && typeof c === "object"; }).slice()
      .sort(function (a, b) {
        var la = isLocal(a) ? 0 : 1, lb = isLocal(b) ? 0 : 1;
        if (la !== lb) return la - lb;
        var s = str(a.server).localeCompare(str(b.server));
        return s || str(a.name || a.id).localeCompare(str(b.name || b.id));
      });
  }
  // One project card → what the page paints. B = brand.js (projectDot over the card's facts: the logo's per-project
  // state, colour variable and words; warn never applies to a project).
  function cardView(c, B, fmtTime) {
    var name = str(c.name) || str(c.id), row = {};
    Object.keys(c.facts && typeof c.facts === "object" ? c.facts : {}).forEach(function (k) { row[k] = c.facts[k]; });
    row.name = name; row.id = c.id;
    var dot = B && B.projectDot ? B.projectDot(row) : { state: "none", words: name };
    var state = dot.state === "warn" || dot.state === "off" ? "none" : dot.state;
    var done = num(c.steps_done) ? c.steps_done : 0, total = num(c.steps_total) ? c.steps_total : 0;
    var frac = total > 0 ? Math.max(0, Math.min(1, done / total)) : 0;
    var cur = c.current && typeof c.current === "object" && c.current.id
      ? str(c.current.id) + (c.current.text ? " " + str(c.current.text).slice(0, 80) : "") : "idle";
    var local = isLocal(c);
    return {
      name: name, server: local ? "This machine" : str(c.server), local: local, state: state, words: dot.words,
      frac: frac, progress: total ? done + " / " + total + " · " + Math.floor(100 * frac) + "%" : "no steps",
      current: cur, pace: paceText(c.pace), finish: num(c.finish) && fmtTime ? fmtTime(c.finish) : "–",
      tokens: c.tokens === null ? "n/a" : tokensText(c.tokens), cost: c.tokens === null ? "n/a" : costText(c.cost),
      costTitle: costTitle(c.cost), providers: Array.isArray(c.providers) ? c.providers.map(str) : [],
      // HUB-REMOTE § 5.1: a remote project opens in the main page, in the same tab
      href: local ? "/?p=" + encodeURIComponent(str(c.id)) : "/#h=" + encodeURIComponent(str(c.server)) + "&p=" + encodeURIComponent(str(c.id)),
      hash: null
    };
  }
  function loopsText(l) {
    if (!l || typeof l !== "object") return "";
    return ["running", "paused", "stopped", "idle"].map(function (k) { return (num(l[k]) ? l[k] : 0) + " " + k; }).join(" · ");
  }
  function agoText(secs) {
    if (!num(secs)) return "never polled";
    if (secs < 60) return "polled just now";
    if (secs < 3600) return "polled " + Math.floor(secs / 60) + " min ago";
    return "polled " + Math.floor(secs / 3600) + " h ago";
  }
  // 4.11 S015 (HEALTH.md § 5): the Machine line of the This machine card from the figures the server's warnings
  // worker last read (load per processor, processors busy, free memory, CPU pressure, the least free disk space);
  // only the figures this system has, "" when none.
  function machineText(m) {
    if (!m || typeof m !== "object") return "";
    var out = [];
    if (num(m.load_per_cpu)) out.push("load " + String(Math.round(m.load_per_cpu * 10) / 10) + " per processor");
    if (num(m.cpu_busy)) out.push("processors " + Math.round(m.cpu_busy) + " % busy");
    if (num(m.mem_free_pct)) out.push(Math.round(m.mem_free_pct) + " % of memory free");
    if (num(m.cpu_pressure)) out.push("CPU pressure " + Math.round(m.cpu_pressure) + " %");
    if (num(m.disk_free_mb)) out.push(Math.floor(m.disk_free_mb / 1024) + " GB free");
    return out.length ? "Machine: " + out.join(" · ") : "";
  }
  function serverView(s) {
    var local = !!s.local || s.name === "local";
    return {
      machine: local ? machineText(s.machine) : "",
      name: local ? "This machine" : str(s.label || s.name), filter: local ? "local" : str(s.name), local: local,
      ok: s.reachable !== false, status: s.reachable === false ? "unreachable" + (s.error ? ": " + str(s.error) : "") : "reachable",
      version: s.version ? "kit " + str(s.version) : "kit version not known",
      stats: s.statistics === false && s.reachable !== false ? "kit " + (str(s.version) || "?") + ": no statistics; update it to 4.8" : "",
      loops: loopsText(s.loops), age: local ? "this machine" : agoText(s.age)
    };
  }
  // Plan usage of one account (Claude only): [{name, pct, level: ok|warn|full, resets}] or [] (n/a).
  function usageRows(plan, warnPct, now) {
    var out = [];
    if (!plan || typeof plan !== "object") return out;
    [["five_hour", "5-hour"], ["seven_day", "weekly"]].forEach(function (w) {
      var x = plan[w[0]];
      if (!x || typeof x !== "object" || !num(Number(x.used_percentage))) return;
      if (num(x.resets_at) && now && x.resets_at <= now) return;
      var p = Number(x.used_percentage), lvl = num(warnPct) ? warnPct : 90;
      out.push({ name: w[1], pct: Math.round(p), level: p >= 100 ? "full" : p >= lvl ? "warn" : "ok",
                 resets: num(x.resets_at) ? x.resets_at : null });
    });
    return out;
  }
  function accountView(a, warnPct, now) {
    var local = !a.server || a.server === "local";
    return {
      label: str(a.label) + (local ? "" : "@" + str(a.server)),
      kind: [str(a.provider) || "provider not known", str(a.agent)].filter(Boolean).join(" · "),
      note: str(a.note), usage: usageRows(a.plan, warnPct, now),
      line: (num(a.attempts) ? a.attempts : 0) + " attempts · " + tokensText(a.tokens) + " tokens · " +
        costText({ usd: a.cost_usd, priced: a.cost_priced, attempts: a.cost_attempts }),
      projects: Array.isArray(a.projects) ? a.projects.map(str) : []
    };
  }
  function unmonitoredText(n) {
    if (!num(n) || n <= 0) return "";
    return n === 1 ? "1 project is not monitored" : n + " projects are not monitored";
  }

  // ---------- tables (S010, § 19.1 item 4): Models, Providers, Accounts, People ----------
  // Rows are the § 19.2 row objects; rates come from their sums (never averaged). Each cell: {key, text, title, sort}.
  var LF = win ? win.LoopFilters : (typeof require === "function" ? require("./filters.js") : null);
  var TABLES = {
    models: { title: "Models", name: "Model", nameTip: "Provider · model · effort of the rung that ran the attempts; the model ids the agent reported are in each cell's tooltip" },
    providers: { title: "Providers", name: "Provider", nameTip: "The AI provider that ran the attempts (Anthropic for Claude, OpenAI for Codex, …)" },
    accounts: { title: "Accounts", name: "Account", nameTip: "The AI account that ran the attempts (its label in accounts.conf; @server for another server)" },
    people: { title: "People", name: "Person", nameTip: "Who queued the program the attempts belong to: the computer user, or a web token by its label" }
  };
  var COLS = [
    { key: "attempts", label: "Attempts", num: true, tip: "Attempts in the range that belong to this row" },
    { key: "steps", label: "Steps", num: true, tip: "Steps finished by an attempt of this row (the attempt that ended done)" },
    { key: "success", label: "Success", num: true, tip: "Finished attempts ÷ counted attempts. Counted leaves out attempts ended by something outside the worker: a usage-limit wait (limit, limit_fable), an owner kill (owner_kill), an environment fault, a blocked set-aside, an interruption, a turn-budget continue or a background wait" },
    { key: "retry", label: "Retry rate", num: true, tip: "Steps this row finished after more than one counted attempt ÷ steps this row finished" },
    { key: "secs", label: "Time", num: true, tip: "Time the attempts ran, added up" },
    { key: "tokens", label: "Tokens", num: true, tip: "Tokens the attempts used, added up; * when some attempts reported none" },
    { key: "cost", label: "Cost", num: true, tip: "List-price cost of the attempts, added up; * when some attempts have no price (the tooltip says how many are priced)" },
    { key: "rw", label: "Reading · working", num: true, tip: "Share of reading (orienting: reading files and context) against working, in % by time · by tokens; n/a for agents without a session transcript" }
  ];
  var PEOPLE_COLS = [
    { key: "programs", label: "Programs", num: true, tip: "Programs this person queued (the names are in the tooltip)" },
    { key: "controls", label: "Controls", num: true, tip: "Controls this person used in the range (pause, stop, start, …) from the audit log" }
  ];
  var DEFAULT_SORT = { key: "tokens", dir: -1 };
  function columns(kind) {
    var t = TABLES[kind] || TABLES.providers;
    var cols = [{ key: "name", label: t.name, tip: t.nameTip }].concat(COLS);
    return kind === "people" ? cols.concat(PEOPLE_COLS) : cols;
  }
  function n0(v) { return num(v) ? v : null; }
  function rateCell(key, a, b) {
    if (!num(a) || !num(b) || b <= 0) return { key: key, text: "n/a", title: "nothing to count in the range", sort: null };
    return { key: key, text: Math.round(100 * a / b) + "%", title: a + " of " + b, sort: a / b };
  }
  function secsText(s) {
    if (!num(s)) return "n/a";
    if (s < 60) return Math.round(s) + " s";
    if (s < 3600) return Math.round(s / 60) + " min";
    var h = Math.floor(s / 3600), m = Math.round((s - 3600 * h) / 60);
    if (m === 60) { h += 1; m = 0; }
    return h + " h" + (m ? " " + m + " min" : "");
  }
  function rwCell(rw) {
    var na = { key: "rw", text: "n/a", title: "no session transcript for these attempts", sort: null };
    if (!rw || typeof rw !== "object" || !rw.attempts) return na;
    var t = num(rw.read_pct_time) ? rw.read_pct_time : null, k = num(rw.read_pct_tokens) ? rw.read_pct_tokens : null;
    if (t === null && k === null) return na;
    var p = function (x) { return x === null ? "n/a" : String(Math.round(100 * x)); };
    var timed = num(rw.rw_timed) ? rw.rw_timed : 0;
    return { key: "rw", text: p(t) + " · " + p(k) + (timed < rw.attempts ? "*" : ""),
      title: "reading share by time " + (t === null ? "n/a" : (100 * t).toFixed(1) + "%") + " · by tokens " +
        (k === null ? "n/a" : (100 * k).toFixed(1) + "%") + (timed < rw.attempts ? "; " + (rw.attempts - timed) + " of " + rw.attempts + " attempts have no transcript" : ""),
      sort: t !== null ? t : k };
  }
  function nameCell(kind, r) {
    var text, title;
    if (kind === "models") {
      text = [str(r.provider), str(r.model), str(r.effort)].filter(Boolean).join(" · ") || "n/a";
      var ids = Array.isArray(r.model_ids) ? r.model_ids.map(str).filter(Boolean) : [];
      title = ids.length ? "model ids reported: " + ids.join(", ") : "no model id reported";
    } else if (kind === "providers") {
      text = str(r.name) || str(r.provider) || "n/a"; title = "provider id: " + (str(r.provider) || "n/a");
    } else if (kind === "accounts") {
      var local = !r.server || r.server === "local";
      text = (str(r.label) || "n/a") + (local ? "" : "@" + str(r.server));
      title = [str(r.provider) || "provider not known", str(r.agent)].filter(Boolean).join(" · ");
    } else {
      text = str(r.name) || str(r.actor) || "n/a"; title = (str(r.actor) || "n/a") + (r.kind ? " (" + str(r.kind) + ")" : "");
    }
    return { key: "name", text: text, title: title, sort: text.toLowerCase() };
  }
  function rowCells(kind, r) {
    r = r && typeof r === "object" ? r : {};
    var missing = num(r.tokens_missing) && r.tokens_missing > 0;
    var cost = { usd: r.cost_usd, priced: r.cost_priced, attempts: r.cost_attempts };
    var out = [nameCell(kind, r),
      { key: "attempts", text: num(r.attempts) ? String(r.attempts) : "n/a", title: num(r.counted) ? r.counted + " counted" : "", sort: n0(r.attempts) },
      { key: "steps", text: num(r.steps) ? String(r.steps) : "n/a", title: "", sort: n0(r.steps) },
      rateCell("success", r.finished, r.counted), rateCell("retry", r.retried_steps, r.steps),
      { key: "secs", text: secsText(r.secs), title: num(r.secs) ? r.secs + " s" : "", sort: n0(r.secs) },
      { key: "tokens", text: num(r.tokens) ? tokensText(r.tokens) + (missing ? " *" : "") : "n/a",
        title: num(r.tokens) ? r.tokens + " tokens" + (missing ? "; " + r.tokens_missing + " attempts reported none" : "") : "", sort: n0(r.tokens) },
      { key: "cost", text: costText(cost), title: num(r.cost_attempts) && r.cost_attempts ? costTitle(cost) : "", sort: n0(r.cost_usd) },
      rwCell(r.rw)];
    if (kind === "people") {
      var pg = r.programs && typeof r.programs === "object" ? r.programs : {}, slugs = Array.isArray(pg.slugs) ? pg.slugs.map(str) : [];
      var ctl = r.controls && typeof r.controls === "object" ? r.controls : {}, ck = Object.keys(ctl).filter(function (k) { return num(ctl[k]); }).sort();
      var cn = ck.reduce(function (a, k) { return a + ctl[k]; }, 0);
      out.push({ key: "programs", text: String(num(pg.count) ? pg.count : 0), title: slugs.join(", "), sort: num(pg.count) ? pg.count : 0 });
      out.push({ key: "controls", text: String(cn), title: ck.length ? ck.map(function (k) { return k + " " + ctl[k]; }).join(" · ") : "no controls in the range", sort: cn });
    }
    return out;
  }
  // Rows sorted by a column (SORT {key, dir: 1 up | -1 down}); rows without a value last either way; ties keep order.
  function sortRows(kind, rows, sort) {
    sort = sort || DEFAULT_SORT;
    var list = (Array.isArray(rows) ? rows : []).filter(function (r) { return r && typeof r === "object"; });
    var keyed = list.map(function (r, i) {
      var c = rowCells(kind, r).filter(function (x) { return x.key === sort.key; })[0];
      return { r: r, i: i, v: c ? c.sort : null };
    });
    keyed.sort(function (a, b) {
      var x = a.v, y = b.v, nx = x === null || x === undefined, ny = y === null || y === undefined;
      if (nx || ny) return nx && ny ? a.i - b.i : nx ? 1 : -1;
      var d = typeof x === "string" || typeof y === "string" ? String(x).localeCompare(String(y)) : x - y;
      return d * sort.dir || a.i - b.i;
    });
    return keyed.map(function (k) { return k.r; });
  }
  function nextSort(cur, key) {
    if (cur && cur.key === key) return { key: key, dir: -cur.dir };
    return { key: key, dir: key === "name" ? 1 : -1 };
  }
  function emptyText(f) {
    f = f || {};
    if (f.from || f.to) return "No steps ran " + (f.from && f.to ? "from " + f.from + " to " + f.to : f.from ? "since " + f.from : "up to " + f.to) + ". Pick other dates.";
    var r = LF && LF.ovRangeText ? LF.ovRangeText(f) : "the range";
    return f.range === "all" ? "No steps ran in " + r + "." : "No steps ran in " + r + ". Pick a longer range.";
  }

  // ---------- graphs (S011, FEATURES § 19.1 item 5) ----------
  // /api/overview `series`: buckets (epochs: hours up to 2 days, else days in LOOPSTER_TZ), by.<breakdown> = {label:
  // {tokens, cost, steps}: one value per bucket} (at most 8 labels + "Other"), pace = {project: [ratio|null]},
  // plan = {account: [{t, five_hour, seven_day}]}.
  var OTHER = "Other", DAY = 86400;
  var BREAKDOWNS = [["provider", "Provider"], ["project", "Project"], ["model", "Model"], ["account", "Account"], ["person", "Person"]];
  var GRAPHS = [
    { slot: "ovw-tokens", title: "Tokens over time", field: "tokens", id: "ov-tokens" },
    { slot: "ovw-cost", title: "Cost over time", field: "cost", id: "ov-cost" },
    { slot: "ovw-steps", title: "Steps finished", field: "steps", id: "ov-steps" },
    { slot: "ovw-pace", title: "Pace per project", id: "ov-pace" },
    { slot: "ovw-plan", title: "Plan usage per account", id: "ov-plan" }
  ];
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function breakdownOf(v) { return BREAKDOWNS.some(function (b) { return b[0] === v; }) ? v : "provider"; }
  function bucketLabel(t, unit, tzMin, clock) {
    var d = new Date((t + (num(tzMin) ? tzMin : 0) * 60) * 1000), day = d.getUTCDate() + " " + MONTHS[d.getUTCMonth()];
    if (unit !== "hour") return day;
    var h = d.getUTCHours();
    return day + " " + (String(clock) === "12" ? ((h % 12) || 12) + (h < 12 ? " am" : " pm") : (h < 10 ? "0" : "") + h + ":00");
  }
  // Axis tick of a bucket: the day, or for hours the hour alone ("14:00") and the day at midnight.
  function tickLabel(t, unit, tzMin, clock) {
    var full = bucketLabel(t, unit, tzMin, clock);
    if (unit !== "hour") return full;
    var d = new Date((t + (num(tzMin) ? tzMin : 0) * 60) * 1000);
    return d.getUTCHours() === 0 ? bucketLabel(t, "day", tzMin) : full.replace(/^\d+ \w+ /, "");
  }
  // Day buckets start at midnight in the display zone: the latest one gives its offset (minutes east of UTC).
  function bucketZone(ser, unit, fallback) {
    var b = ser && Array.isArray(ser.buckets) ? ser.buckets.filter(num) : [];
    if (unit !== "day" || !b.length) return num(fallback) ? fallback : 0;
    var off = -(((b[b.length - 1] % DAY) + DAY) % DAY);
    if (off <= -12 * 3600) off += DAY;
    return Math.round(off / 60);
  }
  function seriesOf(ser, by) {
    var s = ser && typeof ser === "object" && ser.by && typeof ser.by === "object" ? ser.by[by] : null;
    return s && typeof s === "object" ? s : {};
  }
  function sumOf(vals) { return vals.reduce(function (a, v) { return a + (num(v) ? v : 0); }, 0); }
  // One field of one breakdown → {buckets, series: [{name, values, total}] (by total, Other last; no all-empty
  // series), total}. Cost keeps null where nothing was priced (an empty segment, not 0).
  function stackData(ser, by, field) {
    var buckets = ser && Array.isArray(ser.buckets) ? ser.buckets.filter(num) : [], src = seriesOf(ser, by), out = [];
    Object.keys(src).forEach(function (name) {
      var arr = src[name] && Array.isArray(src[name][field]) ? src[name][field] : [];
      var values = buckets.map(function (t, i) { return num(arr[i]) ? arr[i] : null; }), total = sumOf(values);
      if (total > 0) out.push({ name: name, values: values, total: Math.round(total * 1e6) / 1e6 });
    });
    out.sort(function (a, b) { return (a.name === OTHER) - (b.name === OTHER) || b.total - a.total || a.name.localeCompare(b.name); });
    return { buckets: buckets, series: out, total: Math.round(sumOf(out.map(function (s) { return s.total; })) * 1e6) / 1e6 };
  }
  // Colour slot per label of a breakdown, from its tokens order, so a label keeps one colour in every chart.
  function slotMap(ser, by) {
    var src = seriesOf(ser, by), m = {}, n = 0;
    Object.keys(src).map(function (k) {
      var t = src[k] && Array.isArray(src[k].tokens) ? sumOf(src[k].tokens) : 0;
      return [k, t];
    }).sort(function (a, b) { return b[1] - a[1] || a[0].localeCompare(b[0]); }).forEach(function (x) {
      m[x[0]] = x[0] === OTHER || n >= 8 ? "other" : ++n;
    });
    return m;
  }
  function barRows(sd, unit, tzMin, clock) {
    return sd.buckets.map(function (t, i) {
      return { label: bucketLabel(t, unit, tzMin, clock), t: t, values: sd.series.map(function (s) { return s.values[i]; }) };
    });
  }
  // Pace per project: [{key, name, points: [[bucket, expected ÷ actual]]}], buckets without finished steps left out.
  function paceLines(ser) {
    var b = ser && Array.isArray(ser.buckets) ? ser.buckets : [], p = ser && ser.pace && typeof ser.pace === "object" ? ser.pace : {};
    return Object.keys(p).sort().map(function (name) {
      var v = Array.isArray(p[name]) ? p[name] : [], pts = [];
      b.forEach(function (t, i) { if (num(t) && num(v[i]) && v[i] > 0) pts.push([t, v[i]]); });
      return { key: name, name: name, points: pts };
    }).filter(function (l) { return l.points.length; });
  }
  function pctOf(plan, k) {
    var w = plan && typeof plan === "object" ? plan[k] : null, v = w && typeof w === "object" ? Number(w.used_percentage) : NaN;
    return num(v) ? v : null;
  }
  // Plan usage per account: lines of the 5-hour and weekly % from the samples when an account has two or more;
  // otherwise bars of the current values (last sample, else the account's plan). mode: line | bar | none.
  function planGraph(plan, accounts) {
    var lines = [], current = [], seen = {};
    plan = plan && typeof plan === "object" ? plan : {};
    Object.keys(plan).sort().forEach(function (acct) {
      var s = (Array.isArray(plan[acct]) ? plan[acct] : []).filter(function (x) { return x && num(x.t); })
        .sort(function (a, b) { return a.t - b.t; });
      if (!s.length) return;
      [["five_hour", "5-hour"], ["seven_day", "weekly"]].forEach(function (w) {
        var pts = s.filter(function (x) { return num(x[w[0]]); }).map(function (x) { return [x.t, x[w[0]]]; });
        if (pts.length) lines.push({ key: acct + " · " + w[1], name: acct + " · " + w[1], points: pts, dash: w[0] === "five_hour" ? "4 3" : undefined });
      });
      var last = s[s.length - 1];
      seen[acct] = true;
      current.push({ account: acct, five_hour: num(last.five_hour) ? last.five_hour : null, seven_day: num(last.seven_day) ? last.seven_day : null });
    });
    (Array.isArray(accounts) ? accounts : []).forEach(function (a) {
      if (!a || typeof a !== "object") return;
      var name = str(a.label) + (!a.server || a.server === "local" ? "" : "@" + str(a.server));
      var fh = pctOf(a.plan, "five_hour"), sd = pctOf(a.plan, "seven_day");
      if (seen[name] || (fh === null && sd === null)) return;
      seen[name] = true;
      current.push({ account: name, five_hour: fh, seven_day: sd });
    });
    var mode = lines.some(function (l) { return l.points.length >= 2; }) ? "line" : current.length ? "bar" : "none";
    return { mode: mode, lines: lines, current: current };
  }

  // The count beside the Server picker (HUB-REMOTE § 5.5): "" when the hub found no new machine.
  function foundBadgeText(n) {
    n = typeof n === "number" && isFinite(n) && n > 0 ? Math.floor(n) : 0;
    return n ? n + (n === 1 ? " new machine found" : " new machines found") : "";
  }
  var api = { foundBadgeText: foundBadgeText, apiQuery: apiQuery, withFilter: withFilter, paceText: paceText, tokensText: tokensText, costText: costText,
              sortCards: sortCards, cardView: cardView, serverView: serverView, machineText: machineText, usageRows: usageRows,
              accountView: accountView, unmonitoredText: unmonitoredText, loopsText: loopsText,
              TABLES: TABLES, DEFAULT_SORT: DEFAULT_SORT, columns: columns, rowCells: rowCells, sortRows: sortRows,
              nextSort: nextSort, secsText: secsText, emptyText: emptyText,
              BREAKDOWNS: BREAKDOWNS, GRAPHS: GRAPHS, breakdownOf: breakdownOf, bucketLabel: bucketLabel, tickLabel: tickLabel,
              bucketZone: bucketZone, stackData: stackData, slotMap: slotMap, barRows: barRows, paceLines: paceLines,
              planGraph: planGraph };
  if (!win) return api;

  // ---------- page ----------
  var doc = win.document;
  var O = { data: null, timer: null, busy: false, warnPct: null, seq: 0, sort: {}, optKey: {}, graphs: [], graphKey: null,
            tz: -new Date().getTimezoneOffset(), breakdown: "provider" };
  var LS_BREAKDOWN = "loopster.ovbreakdown";
  try { O.breakdown = breakdownOf(win.localStorage.getItem(LS_BREAKDOWN)); } catch (e) { /* not remembered */ }
  function $(id) { return doc.getElementById(id); }
  function el(tag, cls, text) {
    var e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = str(text);
    return e;
  }
  function clear(n) { while (n && n.firstChild) n.removeChild(n.firstChild); }
  function fmtTime(ts) {
    var LV = win.LoopView;
    if (LV && LV.fmtTime) return LV.fmtTime(ts);
    return new Date(ts * 1000).toLocaleString();
  }
  function get(path) {
    return win.fetch(path, { headers: { "Accept": "application/json" } }).then(function (r) {
      return r.json().catch(function () { return null; }).then(function (d) {
        if (!r.ok) { var e = new Error((d && d.error) || "HTTP " + r.status); e.http = r.status; throw e; }
        return d;
      });
    });
  }
  function load() {
    if (O.busy || doc.visibilityState === "hidden") return;
    O.busy = true;
    var seq = ++O.seq, q = apiQuery(win.location.search);
    get("/api/overview" + (q ? "?" + q : "")).then(function (d) {
      if (seq !== O.seq) return;
      O.data = d; O.err = null; render();
    }).catch(function (e) {
      if (seq !== O.seq) return;
      O.err = e.message; render();
    }).then(function () {
      O.busy = false;
      win.clearTimeout(O.timer);
      O.timer = win.setTimeout(load, EVERY);
    });
  }
  function render() {
    var d = O.data || {};
    renderFilters(d);
    renderProjects(d);
    renderServers(d);
    renderAccounts(d);
    renderTables(d);
    renderGraphs(d);
  }
  // One filter changed (S010): the URL keeps it (a link reopens the same view) and every section reloads.
  function setFilter(key, value) {
    var q = LF && LF.ovSet ? LF.ovSet(win.location.search, key, value) : withFilter(win.location.search, key, value);
    win.history.replaceState(null, "", win.location.pathname + q + win.location.hash);
    render(); win.clearTimeout(O.timer); O.busy = false; load();
  }
  function fillSelect(sel, key, opts, value) {
    if (!sel) return;
    var k = JSON.stringify(opts);
    if (O.optKey[key] !== k) { // rebuilt only when the choices change, so an open list is not closed by the poll
      O.optKey[key] = k; clear(sel);
      opts.forEach(function (o) { var op = el("option", null, o.label); op.value = o.value; sel.appendChild(op); });
    }
    sel.value = value;
  }
  function renderFilters(d) {
    if (!LF || !LF.ovFilters) return;
    var f = LF.ovFilters(win.location.search), o = LF.ovOptions(O.data ? d : null, f);
    var ranges = LF.OV_RANGES.slice();
    if (f.range === "custom") ranges.push({ value: "custom", label: "dates below" });
    fillSelect($("ovf-range"), "range", ranges, f.range);
    fillSelect($("ovf-server"), "server", o.server, f.server);
    fillSelect($("ovf-provider"), "provider", o.provider, f.provider);
    fillSelect($("ovf-project"), "project", o.project, f.project);
    if ($("ovf-from") && doc.activeElement !== $("ovf-from")) $("ovf-from").value = f.from;
    if ($("ovf-to") && doc.activeElement !== $("ovf-to")) $("ovf-to").value = f.to;
    var n = LF.ovActive(f), c = $("ovf-count");
    if (c) c.textContent = n ? n + (n === 1 ? " filter" : " filters") + " on · " + LF.ovRangeText(f) : LF.ovRangeText(f);
    if ($("ovf-clear")) $("ovf-clear").disabled = !n;
  }
  function wireFilters() {
    ["range", "server", "provider", "project", "from", "to"].forEach(function (k) {
      var e = $("ovf-" + k);
      if (e) e.addEventListener("change", function () { if (!(k === "range" && e.value === "custom")) setFilter(k, e.value); });
    });
    var f = $("ov-filters");
    if (f) f.addEventListener("submit", function (e) { e.preventDefault(); });
    var c = $("ovf-clear");
    if (c) c.addEventListener("click", function () {
      var q = win.location.search;
      ["range", "server", "provider", "project"].forEach(function (k) { q = LF.ovSet(q, k, "all"); });
      win.history.replaceState(null, "", win.location.pathname + q + win.location.hash);
      render(); win.clearTimeout(O.timer); O.busy = false; load();
    });
  }
  function tableEl(kind, rows) {
    var sort = O.sort[kind] || DEFAULT_SORT, cols = columns(kind);
    var wrap = el("div", "tablewrap"), table = el("table", "ov-table"), tr = el("tr");
    table.setAttribute("aria-label", TABLES[kind].title);
    cols.forEach(function (c) {
      var h = el("th", c.num ? "num" : ""); h.scope = "col"; h.title = c.tip;
      h.setAttribute("aria-sort", sort.key === c.key ? (sort.dir < 0 ? "descending" : "ascending") : "none");
      var b = el("button", "linkish sort", c.label + (sort.key === c.key ? (sort.dir < 0 ? " ▼" : " ▲") : "")); b.type = "button";
      b.setAttribute("aria-label", c.label + ": sort by this column. " + c.tip);
      b.addEventListener("click", function () { O.sort[kind] = nextSort(sort, c.key); renderTables(O.data || {}); });
      h.appendChild(b); tr.appendChild(h);
    });
    var thead = el("thead"); thead.appendChild(tr); table.appendChild(thead);
    var tbody = el("tbody");
    sortRows(kind, rows, sort).forEach(function (r) {
      var row = el("tr");
      rowCells(kind, r).forEach(function (x, i) {
        var td = el(i ? "td" : "th", (cols[i] && cols[i].num ? "num" : "name") + (x.text === "n/a" ? " muted" : ""), x.text);
        if (!i) td.scope = "row";
        if (x.title) td.title = x.title;
        row.appendChild(td);
      });
      tbody.appendChild(row);
    });
    table.appendChild(tbody); wrap.appendChild(table);
    return wrap;
  }
  function renderTables(d) {
    var root = $("ov-tables-list"); if (!root) return;
    var LV = win.LoopView, restore = LV && LV.keepTableScroll ? LV.keepTableScroll(root) : function () {};
    clear(root);
    if (!O.data) { root.appendChild(el("p", "muted", O.err ? "Overview data: " + O.err : "Loading…")); return; }
    var f = LF && LF.ovFilters ? LF.ovFilters(win.location.search) : {};
    Object.keys(TABLES).forEach(function (kind) {
      var rows = Array.isArray(d[kind]) ? d[kind] : [];
      var sec = el("div", "ov-table-sec"), h = el("h4", "ov-table-h", TABLES[kind].title);
      h.appendChild(el("span", "muted small", " " + rows.length + (rows.length === 1 ? " row" : " rows")));
      sec.appendChild(h);
      if (!rows.length) sec.appendChild(el("p", "muted small", emptyText(f)));
      else sec.appendChild(tableEl(kind, rows));
      root.appendChild(sec);
    });
    restore();
  }
  // Graphs (S011, § 19.1 item 5): rebuilt only when the series, the breakdown, the zone or the clock change (the
  // 10 s poll leaves the charts, their zoom and hover alone otherwise).
  function clockOf() {
    var LV = win.LoopView;
    try { return LV && LV.get ? String(LV.get().clock || "24") : "24"; } catch (e) { return "24"; }
  }
  function graphKey(d, by) {
    var acc = (Array.isArray(d.accounts) ? d.accounts : []).map(function (a) { return a && [a.label, a.server, a.plan]; });
    return JSON.stringify([d.series || null, d.range ? d.range.bucket : null, acc, by, O.tz, clockOf()]);
  }
  function dropGraphs() {
    O.graphs.forEach(function (g) {
      try { if (g.chart && g.chart.destroy) g.chart.destroy(); } catch (e) { /* already gone */ }
      g.card.destroy();
    });
    O.graphs = [];
  }
  function renderGraphs(d) {
    var root = $("ov-graphs-list"), sel = $("ov-breakdown"), by = breakdownOf(O.breakdown);
    if (!root) return;
    if (sel && !sel.options.length) {
      BREAKDOWNS.forEach(function (b) { var op = el("option", null, b[1]); op.value = b[0]; sel.appendChild(op); });
      sel.addEventListener("change", function () {
        O.breakdown = breakdownOf(sel.value);
        try { win.localStorage.setItem(LS_BREAKDOWN, O.breakdown); } catch (e) { /* not remembered */ }
        renderGraphs(O.data || {});
      });
    }
    if (sel) sel.value = by;
    var LC = win.LoopCharts, EX = win.LoopExplain;
    if (!O.data || !LC || !LC.chartCard) {
      dropGraphs(); clear(root); O.graphKey = null;
      root.appendChild(el("p", "muted", !LC ? "Charts are not loaded." : O.err ? "Overview data: " + O.err : "Loading…"));
      return;
    }
    var key = graphKey(d, by);
    if (key === O.graphKey) return;
    O.graphKey = key;
    dropGraphs(); clear(root);
    var ser = d.series && typeof d.series === "object" ? d.series : {}, unit = d.range && d.range.bucket === "hour" ? "hour" : "day";
    var zone = d.zone && typeof d.zone === "object" && num(d.zone.offset_min) ? d.zone.offset_min : O.tz; // LOOPSTER_TZ
    var tz = bucketZone(ser, unit, zone), clock = clockOf(), slots = slotMap(ser, by);
    var f = LF && LF.ovFilters ? LF.ovFilters(win.location.search) : {}, byName = BREAKDOWNS.filter(function (b) { return b[0] === by; })[0][1].toLowerCase();
    var proj = f.project && f.project !== "all" ? (sortCards(d.projects).filter(function (c) { return str(c.id) === f.project; })[0] || {}).name || f.project : "";
    var per = unit === "hour" ? "per hour" : "per day";
    function view() { return { project: proj, scope: { level: "project" }, zoom: null, tz: tz, clock: clock, hidden: [] }; }
    GRAPHS.forEach(function (g) {
      var sub = g.field ? per + " by " + byName : g.slot === "ovw-pace" ? per + ", expected ÷ actual" : "5-hour and weekly %";
      var card = LC.chartCard(root, { id: g.id, title: g.title, subtitle: sub, name: "overview " + g.title.toLowerCase() });
      var data, chart = null, label = g.title + ", " + sub;
      if (g.field) {
        var sd = stackData(ser, by, g.field);
        data = { unit: unit, tz: tz, by: by, buckets: sd.buckets, series: sd.series };
        if (!sd.series.length) card.empty(g.field === "cost" ? "No priced attempt in the range." : emptyText(f));
        else chart = LC.bar(card.body, barRows(sd, unit, tz, clock), {
          stacked: true, labels: false, height: 240, catTick: function (r) { return tickLabel(r.t, unit, tz, clock); }, label: label, xTitle: unit === "hour" ? "Hour" : "Day",
          yTitle: g.field === "cost" ? "Cost (USD)" : g.field === "tokens" ? "Tokens" : "Steps",
          series: sd.series.map(function (s) { return { key: s.name, name: s.name, slot: slots[s.name] || "other" }; }),
          fmt: g.field === "cost" ? LC.fmtCost : g.field === "tokens" ? LC.fmtTokens : LC.fmtCount });
      } else if (g.slot === "ovw-pace") {
        var lines = paceLines(ser);
        data = { lines: lines };
        if (!lines.length) card.empty("No project finished a timed step in the range.");
        else chart = LC.line(card.body, lines, { tz: tz, yMin: 0, markers: true, height: 240, label: label,
          fmtY: LC.fmtPace, yTitle: "Pace (1.00× = as expected)" });
      } else {
        var pg = planGraph(ser.plan, d.accounts), pctF = function (v) { return num(v) ? Math.round(v) + " %" : "–"; };
        data = pg;
        if (pg.mode === "line") chart = LC.line(card.body, pg.lines, { tz: tz, yMin: 0, yMax: 100, markers: true, height: 240,
          label: label, fmtY: pctF, yTitle: "Plan used" });
        else if (pg.mode === "bar") chart = LC.bar(card.body, pg.current.map(function (c) {
          return { label: c.account, values: [c.five_hour, c.seven_day] };
        }), { horizontal: true, yMax: 100, label: label + " (current values: fewer than two samples so far)", fmt: pctF,
              series: [{ key: "five_hour", name: "5-hour" }, { key: "seven_day", name: "weekly" }] });
        else card.empty("No account with plan usage figures: only Claude publishes them.");
      }
      if (EX && EX.attach) EX.attach(card, g.slot, function () { return { view: view(), data: data }; });
      O.graphs.push({ card: card, chart: chart });
    });
  }
  function chips(parent, list) {
    if (!list.length) return;
    var w = el("div", "ov-chips");
    list.forEach(function (p) { w.appendChild(el("span", "ov-chip", p)); });
    parent.appendChild(w);
  }
  function projectCard(c) {
    var v = cardView(c, win.LoopBrand, fmtTime);
    var a = el("article", "card card-open ov-card ov-proj");
    a.setAttribute("data-state", v.state);
    a.tabIndex = 0; a.setAttribute("role", "link");
    a.setAttribute("aria-label", v.name + " on " + v.server + ": " + v.words + ". Open " + (v.local ? "its project page" : "its details"));
    var head = el("div", "ov-card-head"), dot = el("span", "dot pdot");
    dot.setAttribute("data-state", v.state); dot.setAttribute("aria-hidden", "true");
    head.appendChild(dot); head.appendChild(el("h4", "ov-card-name", v.name));
    head.appendChild(el("span", "muted small", v.server));
    a.appendChild(head);
    a.appendChild(el("div", "card-sub ov-why", v.words));
    var pr = el("progress", "ov-bar"); pr.max = 1; pr.value = v.frac; pr.setAttribute("aria-label", "Progress " + v.progress);
    a.appendChild(pr);
    a.appendChild(el("div", "card-line num", v.progress));
    a.appendChild(el("div", "card-line ov-cur", v.current));
    a.appendChild(el("div", "card-sub", "pace " + v.pace + " · finish " + v.finish));
    var tc = el("div", "card-sub", "tokens " + v.tokens + " · cost " + v.cost); tc.title = v.costTitle;
    a.appendChild(tc);
    chips(a, v.providers);
    function open() { win.location.assign(v.href); }
    a.addEventListener("click", open);
    a.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } });
    return a;
  }
  function renderProjects(d) {
    var root = $("ov-projects-list"); clear(root);
    if (O.err && !O.data) { root.appendChild(el("p", "hub-err", "Overview data: " + O.err)); return; }
    var cards = sortCards(d.projects);
    if (!cards.length) root.appendChild(el("p", "muted", O.data ? "No monitored project yet." : "Loading…"));
    cards.forEach(function (c) { root.appendChild(projectCard(c)); });
    var u = $("ov-unmonitored"), t = unmonitoredText(d.unmonitored);
    u.hidden = !t; u.textContent = t;
  }
  function renderServers(d) {
    var root = $("ov-servers-list"); clear(root);
    var list = Array.isArray(d.servers) ? d.servers : [];
    list.forEach(function (s) {
      var v = serverView(s);
      var a = el("article", "card card-open ov-card ov-srv" + (v.ok ? "" : " hub-host-err"));
      a.tabIndex = 0; a.setAttribute("role", "button");
      a.setAttribute("aria-label", v.name + ": " + v.status + ". Show only its projects");
      var head = el("div", "ov-card-head");
      head.appendChild(el("span", "dot " + (v.ok ? "dot-green" : "dot-red")));
      head.appendChild(el("h4", "ov-card-name", v.name));
      a.appendChild(head);
      a.appendChild(el("div", v.ok ? "card-sub" : "hub-err", v.status));
      a.appendChild(el("div", "card-sub", v.version + " · " + v.age));
      if (v.stats) a.appendChild(el("div", "card-sub st-warn", v.stats));
      a.appendChild(el("div", "card-line", v.loops));
      if (v.machine) {
        var ml = el("div", "card-sub ov-machine", v.machine);
        ml.setAttribute("data-tipkey", "ov:machine");
        a.appendChild(ml);
        if (win.LoopTips && win.LoopTips.decorate) win.LoopTips.decorate(a);
      }
      function pick() { setFilter("server", v.filter); }
      a.addEventListener("click", pick);
      a.addEventListener("keydown", function (e) { if (e.target === a && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); pick(); } });
      root.appendChild(a);
    });
    if (O.data && list.length < 2) {
      root.appendChild(el("p", "muted small", "No remote servers: add a server to hosts.conf, then run loopster hub test."));
    }
  }
  function renderAccounts(d) {
    var root = $("ov-accounts-list"); clear(root);
    var list = Array.isArray(d.accounts) ? d.accounts : [], now = Date.now() / 1000;
    if (O.data && !list.length) root.appendChild(el("p", "muted", "No accounts besides the default one ran steps in the range."));
    list.forEach(function (a) {
      var v = accountView(a, O.warnPct, now), worst = "ok";
      v.usage.forEach(function (u) { if (u.level === "full" || (u.level === "warn" && worst === "ok")) worst = u.level; });
      var c = el("article", "card ov-card ov-acct");
      c.setAttribute("data-usage", worst);
      var head = el("div", "ov-card-head");
      head.appendChild(el("h4", "ov-card-name", v.label));
      head.appendChild(el("span", "muted small", v.kind));
      c.appendChild(head);
      if (v.note) c.appendChild(el("div", "card-sub", v.note));
      if (!v.usage.length) c.appendChild(el("div", "card-sub", "plan usage n/a"));
      v.usage.forEach(function (u) {
        var line = el("div", "card-line ov-usage", u.name + " " + u.pct + "%" + (u.resets ? " · resets " + fmtTime(u.resets) : ""));
        line.setAttribute("data-usage", u.level);
        c.appendChild(line);
      });
      c.appendChild(el("div", "card-sub", v.line));
      chips(c, v.projects);
      root.appendChild(c);
    });
  }
  function start() {
    if (!$("ov-projects")) return; // loaded by the project page for its tables (4.8 S013): nothing to start there
    if (win.LoopBrand && win.LoopBrand.brandLogo) win.LoopBrand.brandLogo(); // § 19.1: brand colours, never a state
    get("/api/config").then(function (cfg) {
      O.warnPct = win.LoopBrand && win.LoopBrand.warnPct ? win.LoopBrand.warnPct(cfg && cfg.warn_usage_pct) : 90;
      if (O.data) render();
    }).catch(function () {});
    doc.addEventListener("visibilitychange", function () { if (doc.visibilityState === "visible") load(); });
    win.addEventListener("loopster:view", function () { if (O.data) render(); }); // clock and colours
    wireFilters();
    render();
    load();
  }
  if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", start); else start();
  return api;
});
