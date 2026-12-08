/* Dependency map dialog (FEATURES § 14.9). Plain script, no library, no build step.
   Browser: defines window.LoopDepMap. Node tests: module.exports (the pure parts need no DOM).
   One drawing description (scene) serves the live map (SVG through createElementNS, colours through CSS classes)
   and Export SVG (a standalone file with inline colours). Text goes in through textContent only. */
(function (root, factory) {
  var api = factory(root);
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root && root.document) root.LoopDepMap = api;
})(typeof window !== "undefined" ? window : this, function (root) {
  "use strict";
  var NW = 132, NH = 40, GX = 48, GY = 12, PAD = 16, TOP = 24, TITLE_MAX = 18, FONT = 12, MIN_TEXT = 11;
  var NS = "http://www.w3.org/2000/svg";
  // § 14.9 states, first match wins in the server's display state; the letter is the non-colour cue.
  var STATES = [
    ["done", "✓", "done"], ["deferred", "D", "deferred"], ["running", "R", "running"], ["stuck", "S", "stuck"],
    ["parked", "P", "parked (blocked, work parked)"], ["blocked", "B", "blocked"], ["ready", "→", "ready"],
    ["waiting", "", "waiting"]];
  var LETTER = {}, STATE_TEXT = {};
  STATES.forEach(function (s) { LETTER[s[0]] = s[1]; STATE_TEXT[s[0]] = s[2]; });
  // Export colours per state: [fill token, stroke token, stroke width, dash]
  var PAINT = { done: ["okSoft", "ok", 1, null], deferred: ["greySoft", "muted", 1, "4 3"], running: ["bg", "accent", 3, null],
    stuck: ["bg", "bad", 2, null], parked: ["stripe", "bad", 1.5, null], blocked: ["badSoft", "bad", 1.5, null],
    ready: ["bg", "ok", 1.5, null], waiting: ["bg", "muted", 1, null] };
  // § 14.9a E: scopes, the node limit and its messages, the project lanes
  var SCOPES = [["project", "Project"], ["phase", "Phase"], ["topic", "Topic"], ["step", "Step"]];
  var NODE_LIMIT = 400, LANE_HEAD = 30, LANE_GAP = 32;
  var WORST = ["stuck", "parked", "blocked", "deferred", "running", "waiting", "ready", "done"];
  var SCOPE_TIP = "Scope: Project shows every phase of this project as lanes; Phase one program; Topic one section of it; " +
    "Step one step with everything it needs and everything that needs it.";
  var LANE_MSG = "Too many steps on screen (limit " + NODE_LIMIT + "): collapse a phase first or turn on Hide done.";
  var LIGHT = { bg: "#ffffff", surface: "#f5f6f8", text: "#1a1d21", muted: "#5b6470", border: "#d9dde3", accent: "#2563eb",
    ok: "#15803d", warn: "#b45309", bad: "#b91c1c", okSoft: "#dcfce7", badSoft: "#fee2e2", greySoft: "#e5e7eb", band: "#eef1f5" };

  function str(v) { return v === null || v === undefined ? "" : String(v); }
  function cut(s, n) { s = str(s); return s.length > n ? s.slice(0, n - 1) + "…" : s; }
  function stateOf(s) { var v = s.display_state || s.state; return LETTER[v] !== undefined ? v : "waiting"; }
  function bare(id) { id = str(id); var i = id.lastIndexOf("|"); return i >= 0 ? id.slice(i + 1) : id; }
  function sectionShort(name) {
    var n = str(name).trim(); if (!n) return "steps";
    var m = /^(\S+)\s+[—–-]\s+/.exec(n);
    return m ? m[1] : cut(n, 16);
  }

  // § 14.9a F: level and parent from the id grammar only (no lookup of which ids exist). Base `S<digits>`; each
  // further token (`dx`, a digit run or one letter) is one level deeper; anything else is level 1 without a parent.
  function idLevel(id) {
    var m = /^(S[0-9]+)(.*)$/.exec(bare(id).trim());
    if (!m) return { level: 1, parent: null };
    var rest = m[2], toks = [], t;
    while (rest) {
      t = /^(dx|[0-9]+|[A-Za-z])/.exec(rest);
      if (!t) return { level: 1, parent: null };
      toks.push(t[1]); rest = rest.slice(t[1].length);
    }
    return { level: 1 + toks.length, parent: toks.length ? m[1] + toks.slice(0, -1).join("") : null };
  }
  var INSERTED = "\uD83E\uDDE9"; // 🧩
  function insertedTip(id) { var l = idLevel(id); return l.parent ? "inserted under " + l.parent : ""; }

  // § 14.9a G: topic colours, Okabe–Ito hues [name, light value, dark value], each at least 3:1 against the node
  // fills and the page background of its theme (tests check it with the WCAG formula).
  var TOPIC_PAL = [["orange", "#a35a00", "#e69f00"], ["sky blue", "#1f6fa3", "#56b4e9"], ["bluish green", "#00785a", "#1fbf8f"],
    ["yellow", "#7d6f00", "#f0e442"], ["blue", "#00508a", "#4d9fe0"], ["vermillion", "#c24a00", "#f07030"],
    ["reddish purple", "#a24a80", "#e08ac0"], ["grey", "#6b6b6b", "#a6a6a6"]];
  function hexRgb(c) {
    c = str(c).trim();
    var m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(c);
    if (m) { var h = m[1].length === 3 ? m[1].replace(/./g, "$&$&") : m[1]; return [0, 2, 4].map(function (i) { return parseInt(h.slice(i, i + 2), 16); }); }
    m = /^rgba?\(\s*([0-9.]+)[,\s]+([0-9.]+)[,\s]+([0-9.]+)/i.exec(c);
    return m ? [+m[1], +m[2], +m[3]] : null;
  }
  function isDark(bg) { var c = hexRgb(bg); return !!c && (0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]) / 255 < 0.4; }
  function topicColour(t, dark) { return TOPIC_PAL[t.colour % TOPIC_PAL.length][dark ? 2 : 1]; }
  function greedyColours(nbrs, k) { // in order: the first colour no assigned neighbour has, else the least used, striped
    k = k || TOPIC_PAL.length;
    var out = [], used = [];
    for (var c = 0; c < k; c++) used.push(0);
    nbrs.forEach(function (ns, i) {
      var taken = {};
      ns.forEach(function (j) { if (j < i && out[j]) taken[out[j].colour] = 1; });
      var pick = -1;
      for (c = 0; c < k && pick < 0; c++) if (!taken[c]) pick = c;
      var striped = pick < 0;
      if (striped) { pick = 0; for (c = 1; c < k; c++) if (used[c] < used[pick]) pick = c; }
      used[pick]++;
      out.push({ colour: pick, striped: striped });
    });
    return out;
  }
  function topicColours(lay) { // on when two or more phase lanes are drawn; fresh for what is drawn
    lay.topics = []; lay.topicIx = {};
    var lanes = lay.lanes || [];
    lay.nodes.forEach(function (n) { delete n.topic; });
    if (lanes.length < 2) return lay;
    var laneIx = {}, per = lanes.map(function () { return []; }), ix = {};
    lanes.forEach(function (l, i) { laneIx[l.key] = i; });
    lay.nodes.forEach(function (n) {
      if (!n.lane || !(n.lane in laneIx) || n.id === n.lane + "|lane") return;
      var key = n.lane + "|" + n.section, t = ix[key];
      if (!t) { t = ix[key] = { key: key, lane: n.lane, lix: laneIx[n.lane], section: n.section, lo: n.layer, hi: n.layer, file: n.file }; per[t.lix].push(t); }
      t.lo = Math.min(t.lo, n.layer); t.hi = Math.max(t.hi, n.layer); t.file = Math.min(t.file, n.file);
      n.topic = key;
    });
    var list = [];
    per.forEach(function (ts) { ts.sort(function (a, b) { return a.lo - b.lo || a.hi - b.hi || a.file - b.file; }); ts.forEach(function (t, j) { t.ord = j; t.i = list.length; list.push(t); }); });
    var nbrs = list.map(function (t) {
      var out = [], row = per[t.lix];
      if (t.ord > 0) out.push(row[t.ord - 1].i);
      if (t.ord < row.length - 1) out.push(row[t.ord + 1].i);
      [t.lix - 1, t.lix + 1].forEach(function (li) {
        (per[li] || []).forEach(function (u) { if (u.lo <= t.hi && t.lo <= u.hi) out.push(u.i); });
      });
      return out;
    });
    greedyColours(nbrs).forEach(function (c, i) {
      var t = list[i], m = /^(\S+)\s+[—–-]\s+(.*)$/.exec(t.section);
      t.colour = c.colour; t.striped = c.striped; t.phase = lanes[t.lix].phase; t.short = sectionShort(t.section);
      t.text = t.phase + " · " + t.short + (m ? " " + cut(m[2], 24) : "");
      t.nbrs = nbrs[i].map(function (j) { return list[j].key; });
      lay.topicIx[t.key] = t;
    });
    lay.topics = list;
    return lay;
  }
  function topicLegend(lay) { return (lay.topics || []).map(function (t) { return { key: t.key, colour: t.colour, striped: t.striped, text: t.text }; }); }

  // ---------- graph facts over every step (reduced edges, § 14.1) ----------
  function graph(data) {
    var steps = (data && Array.isArray(data.steps) ? data.steps : []).filter(function (s) { return s && s.id; });
    var byId = {}, pos = {}, ups = {}, downs = {};
    steps.forEach(function (s, i) { byId[s.id] = s; pos[s.id] = i; ups[s.id] = []; downs[s.id] = []; });
    var edges = Array.isArray(data && data.edges) ? data.edges : [];
    if (!edges.length) steps.forEach(function (s) { (s.deps || []).forEach(function (d) { edges.push([d, s.id]); }); });
    var seen = {};
    edges.forEach(function (e) {
      if (!e || !(e[0] in byId) || !(e[1] in byId) || e[0] === e[1] || seen[e[0] + ">" + e[1]]) return;
      seen[e[0] + ">" + e[1]] = 1; ups[e[1]].push(e[0]); downs[e[0]].push(e[1]);
    });
    function order(a, b) { return pos[a] - pos[b]; }
    steps.forEach(function (s) { ups[s.id].sort(order); downs[s.id].sort(order); });
    return { steps: steps, byId: byId, pos: pos, ups: ups, downs: downs, program: str(data && data.program), key: str(data && data.key) };
  }
  function closure(g, id, dir) { // every step reachable from id (not id itself), file order
    var out = {}, stack = [id], m = dir === "up" ? g.ups : g.downs;
    while (stack.length) {
      var cur = stack.pop();
      (m[cur] || []).forEach(function (n) { if (!out[n] && n !== id) { out[n] = 1; stack.push(n); } });
    }
    return Object.keys(out).sort(function (a, b) { return g.pos[a] - g.pos[b]; });
  }
  // The held-up chain (§ 14.9): every blocked, parked and deferred step and everything that depends on it.
  function chain(g) {
    var roots = {}, all = {};
    g.steps.forEach(function (s) { var st = stateOf(s); if (st === "blocked" || st === "parked" || st === "deferred") roots[s.id] = 1; });
    Object.keys(roots).forEach(function (id) { all[id] = 1; closure(g, id, "down").forEach(function (d) { all[d] = 1; }); });
    return { roots: roots, all: all };
  }

  // ---------- layout (§ 14.9): layers by longest path, barycentre sweeps, section bands ----------
  function layout(data, opts) {
    opts = opts || {};
    var g = graph(data), nodes = [], nodeOf = {}, groups = {};
    g.steps.forEach(function (s) {
      var st = stateOf(s);
      if (opts.hideDone && st === "done") {
        var gk = str(opts.prefix) + "done:" + str(s.section);
        if (!groups[gk]) {
          groups[gk] = { id: gk, label: "", title: "", section: str(s.section), state: "done", members: [], file: g.pos[s.id], collapsed: true };
          nodes.push(groups[gk]);
        }
        groups[gk].members.push(s.id); nodeOf[s.id] = gk;
        return;
      }
      var n = { id: s.id, label: s.label || s.id, step: s.step || s.id, program: s.program || null, title: str(s.title), section: str(s.section), state: st, members: [s.id], file: g.pos[s.id],
        held: Array.isArray(s.held_by) ? s.held_by.slice() : [], problem: s.problem || null, kind: s.kind || "" };
      nodes.push(n); nodeOf[s.id] = s.id;
    });
    Object.keys(groups).forEach(function (k) {
      var x = groups[k]; x.label = sectionShort(x.section) + " · " + x.members.length + " done";
      x.title = x.members.length + " done steps of " + (x.section || "this program");
    });
    var byId = {}; nodes.forEach(function (n, i) { n.index = i; n.ups = []; n.downs = []; byId[n.id] = n; });
    var edges = [];
    g.steps.forEach(function (s) {
      g.downs[s.id].forEach(function (t) {
        var a = byId[nodeOf[s.id]], b = byId[nodeOf[t]];
        if (!a || !b || a.collapsed || b.collapsed || a === b) return; // a hidden done step holds nothing up
        edges.push({ from: a.id, to: b.id }); a.downs.push(b.id); b.ups.push(a.id);
      });
    });
    // layer = longest path (iterative, cycle-safe)
    var layer = {}, busy = {};
    nodes.forEach(function (n0) {
      if (n0.id in layer) return;
      var stack = [[n0.id, 0]];
      while (stack.length) {
        var top = stack[stack.length - 1], id = top[0], n = byId[id];
        if (top[1] === 0) busy[id] = 1;
        if (top[1] < n.ups.length) {
          var u = n.ups[top[1]++];
          if (!(u in layer) && !busy[u]) stack.push([u, 0]);
          continue;
        }
        var L = 0; n.ups.forEach(function (u2) { if (u2 in layer) L = Math.max(L, layer[u2] + 1); });
        layer[id] = L; busy[id] = 0; stack.pop();
      }
    });
    var cols = [];
    nodes.forEach(function (n) { n.layer = layer[n.id]; (cols[n.layer] = cols[n.layer] || []).push(n); });
    for (var ci = 0; ci < cols.length; ci++) cols[ci] = cols[ci] || [];
    function rowsOf(c) { c.forEach(function (n, i) { n.row = i; }); }
    cols.forEach(rowsOf);
    function sweep(c, side) {
      c.forEach(function (n) {
        var nb = side === "up" ? n.ups : n.downs, sum = 0, k = 0;
        nb.forEach(function (id) { sum += byId[id].row; k++; });
        n.bary = k ? sum / k : n.row;
      });
      c.sort(function (a, b) { return a.bary - b.bary || a.file - b.file; });
      rowsOf(c);
    }
    for (var l = 1; l < cols.length; l++) sweep(cols[l], "up");
    for (var r = cols.length - 2; r >= 0; r--) sweep(cols[r], "down");
    var maxRows = 0;
    cols.forEach(function (c) { maxRows = Math.max(maxRows, c.length); });
    nodes.forEach(function (n) { n.x = PAD + n.layer * (NW + GX); n.y = PAD + TOP + n.row * (NH + GY); n.w = NW; n.h = NH; });
    var width = PAD * 2 + Math.max(1, cols.length) * (NW + GX) - GX, height = PAD * 2 + TOP + Math.max(1, maxRows) * (NH + GY) - GY;
    // section bands: column range per section, overlapping ranges merged into one band with every name
    var secs = [], secIx = {};
    nodes.slice().sort(function (a, b) { return a.file - b.file; }).forEach(function (n) {
      var k = n.section;
      if (!(k in secIx)) { secIx[k] = secs.length; secs.push({ names: [k || "(no topic)"], lo: n.layer, hi: n.layer }); }
      var s = secs[secIx[k]]; s.lo = Math.min(s.lo, n.layer); s.hi = Math.max(s.hi, n.layer);
    });
    secs.sort(function (a, b) { return a.lo - b.lo || a.hi - b.hi; });
    var bands = [];
    secs.forEach(function (s) {
      var last = bands[bands.length - 1];
      if (last && s.lo <= last.hi) { last.hi = Math.max(last.hi, s.hi); last.names = last.names.concat(s.names); }
      else bands.push({ lo: s.lo, hi: s.hi, names: s.names.slice() });
    });
    bands.forEach(function (b) {
      b.x = PAD + b.lo * (NW + GX) - GX / 4; b.w = (b.hi - b.lo) * (NW + GX) + NW + GX / 2;
      b.y = PAD - 4; b.h = height - 2 * PAD + 8; b.label = b.names.join(" · ");
    });
    var ch = chain(g);
    return { g: g, nodes: nodes, byId: byId, nodeOf: nodeOf, edges: edges, cols: cols, bands: bands, chain: ch,
      width: width, height: height, program: g.program, key: g.key };
  }

  // ---------- selection, navigation, search ----------
  function related(lay, id) { // the selected node's upstream and downstream chains (visible node ids)
    var n = lay.byId[id], up = {}, down = {};
    if (!n) return null;
    function walk(start, dir, out) {
      var stack = [start];
      while (stack.length) {
        var c = lay.byId[stack.pop()];
        (dir === "up" ? c.ups : c.downs).forEach(function (x) { if (!out[x]) { out[x] = 1; stack.push(x); } });
      }
    }
    walk(id, "up", up); walk(id, "down", down);
    return { up: up, down: down };
  }
  function neighbor(lay, id, key) {
    var n = lay.byId[id];
    if (!n) return lay.nodes.length ? lay.nodes[0].id : null;
    if (key === "ArrowLeft") return n.ups[0] || null;
    if (key === "ArrowRight") return n.downs[0] || null;
    var c = (n.cols || lay.cols)[n.layer] || [], i = n.row + (key === "ArrowUp" ? -1 : key === "ArrowDown" ? 1 : 0);
    return i !== n.row && c[i] ? c[i].id : null;
  }
  function search(lay, q) { // visible node ids whose step id or title holds q (case-insensitive), file order
    q = str(q).trim().toLowerCase();
    if (!q) return [];
    var hit = {}, out = [];
    lay.g.steps.forEach(function (s) {
      if (bare(s.id).toLowerCase().indexOf(q) < 0 && str(s.title).toLowerCase().indexOf(q) < 0) return;
      var v = lay.nodeOf[s.id];
      if (v && !hit[v]) { hit[v] = 1; out.push(v); }
    });
    return out;
  }
  function fitScale(lay, vw, vh) { // never below the scale at which node text is 11 px; beyond that the map pans
    var s = Math.min(vw / lay.width, vh / lay.height, 1.5);
    return Math.max(MIN_TEXT / FONT, s);
  }

  // ---------- list view, CSV, hash ----------
  function listRows(data) { // file order: id, title, section, state, depends on, holds up (closure size), problem id
    var g = graph(data);
    return g.steps.map(function (s) {
      return { id: s.id, step: bare(s.id), title: str(s.title), section: str(s.section), state: stateOf(s), kind: str(s.kind),
        depends_on: g.ups[s.id].map(bare), holds_up: closure(g, s.id, "down").length, problem: s.problem || null,
        held_by: Array.isArray(s.held_by) ? s.held_by : [], program: str(s.program || (data && (data.key || data.program))),
        topic: str(s.topic || sectionShort(s.section)), outside: (s.outside_deps || 0) + (s.outside_dependents || 0) };
    });
  }
  function csvRows(data) { // through charts.js csvText (formula-injection safe)
    var out = [["id", "title", "section", "state", "kind", "depends_on", "holds_up", "program", "topic"]];
    listRows(data).forEach(function (r) {
      out.push([r.step, r.title, r.section, r.state, r.kind, r.depends_on.join(" "), r.holds_up, r.program, r.topic]);
    });
    return out;
  }
  function slugPart(v) { return str(v).toLowerCase().replace(/[^a-z0-9._-]+/g, "-").replace(/^-+|-+$/g, ""); }
  function fileName(program, ext, scope, part) { // deps-<program>, deps-project, deps-<program>-<topic | step>
    if (scope === "project") return "deps-project." + ext;
    var tail = (scope === "topic" || scope === "step") && slugPart(part) ? "-" + slugPart(part) : "";
    return "deps-" + (slugPart(program) || "program") + tail + "." + ext;
  }
  function hashItems(h) { return str(h).replace(/^#/, "").split("&").filter(function (x) { return x; }); }
  function parseHash(h) { // #deps=<program key>[:<step>] (the key is URI-encoded, so its own ':' are %3A)
    var it = hashItems(h).filter(function (x) { return x.indexOf("deps=") === 0; })[0];
    if (!it) return null;
    var v = it.slice(5), i = v.lastIndexOf(":"), key = i >= 0 ? v.slice(0, i) : v, step = i >= 0 ? v.slice(i + 1) : null;
    try { key = decodeURIComponent(key); step = step ? decodeURIComponent(step) : null; } catch (e) { return null; }
    if (!key) return null;
    var out = { key: key, step: step || null, scope: null, topic: null };
    hashItems(h).forEach(function (x) {
      var v = null; try { v = decodeURIComponent(x.slice(x.indexOf("=") + 1)); } catch (e) { v = null; }
      if (x.indexOf("dscope=") === 0 && SCOPES.some(function (sc) { return sc[0] === v && v !== "phase"; })) out.scope = v;
      else if (x.indexOf("dtopic=") === 0 && v) out.topic = v;
    });
    return out;
  }
  function withHash(h, key, step, scope, topic) { // Phase scope keeps the 4.3 hash; other scopes add dscope (and dtopic)
    var rest = hashItems(h).filter(function (x) { return !/^(deps|dscope|dtopic)=/.test(x); });
    if (key) {
      rest.push("deps=" + encodeURIComponent(key) + (step ? ":" + encodeURIComponent(step) : ""));
      if (scope && scope !== "phase") rest.push("dscope=" + encodeURIComponent(scope));
      if (scope === "topic" && topic) rest.push("dtopic=" + encodeURIComponent(topic));
    }
    return rest.length ? "#" + rest.join("&") : "";
  }

  // ---------- Project scope (§ 14.9a E): one lane per program, collapse, the node limit ----------
  function worst(states) {
    var best = WORST.length - 1;
    states.forEach(function (x) { var i = WORST.indexOf(x); if (i >= 0 && i < best) best = i; });
    return WORST[best];
  }
  function laneSteps(p) { // a program's rows with ids unique over the project (<key>|<id>); label = the step id
    var k = str(p.key);
    return (p.steps || []).filter(function (s) { return s && s.id; }).map(function (s) {
      return Object.assign({}, s, { id: k + "|" + s.id, label: s.id, step: s.id, program: k,
        deps: (s.deps || []).map(function (x) { return k + "|" + x; }) });
    });
  }
  function laneEdges(p) { return (p.edges || []).map(function (e) { return [p.key + "|" + e[0], p.key + "|" + e[1]]; }); }
  function projectSteps(data) { // every program's rows in run order (the List view, CSV, the info box's graph)
    var steps = [], edges = [];
    ((data && data.programs) || []).forEach(function (p) { steps = steps.concat(laneSteps(p)); edges = edges.concat(laneEdges(p)); });
    return { program: "project", key: "project", steps: steps, edges: edges };
  }
  function laneCount(p, hideDone) { // nodes an expanded lane draws (a `T1 · 9 done` group counts as one)
    if (!p.steps) return 1;
    if (!hideDone) return p.steps.length || 1;
    var secs = {}, n = 0;
    p.steps.forEach(function (s) { if (stateOf(s) === "done") secs[str(s.section)] = 1; else n++; });
    return (n + Object.keys(secs).length) || 1;
  }
  function drawnCount(data, expanded, hideDone) {
    var n = 0;
    ((data && data.programs) || []).forEach(function (p) { n += expanded[p.key] && p.steps ? laneCount(p, hideDone) : 1; });
    return n;
  }
  function defaultLanes(data, hideDone, limit) { // the active lane, then queued, then archived newest first, while they fit
    limit = limit || NODE_LIMIT;
    var ps = (data && data.programs) || [], out = {}, n = ps.length;
    var order = ps.filter(function (p) { return p.kind === "active"; }).concat(ps.filter(function (p) { return p.kind === "queued"; }),
      ps.filter(function (p) { return p.kind !== "active" && p.kind !== "queued"; }).reverse());
    order.forEach(function (p) {
      if (!p.steps) return;
      var add = laneCount(p, hideDone) - 1;
      if (n + add <= limit) { out[p.key] = true; n += add; }
    });
    return out;
  }
  function canExpand(data, expanded, key, hideDone, limit) {
    var e = Object.assign({}, expanded); e[key] = true;
    return drawnCount(data, e, hideDone) <= (limit || NODE_LIMIT);
  }
  function limitNodes(lay, limit) { // at most `limit` nodes in display order, with the § 14.9a message past it
    limit = limit || NODE_LIMIT;
    var total = lay.nodes.length;
    if (total <= limit) return lay;
    var keep = {};
    lay.nodes = lay.nodes.slice(0, limit);
    lay.nodes.forEach(function (n) { keep[n.id] = 1; });
    lay.edges = lay.edges.filter(function (e) { return keep[e.from] && keep[e.to]; });
    lay.nodes.forEach(function (n) { n.ups = n.ups.filter(function (x) { return keep[x]; }); n.downs = n.downs.filter(function (x) { return keep[x]; }); });
    Object.keys(lay.byId).forEach(function (k) { if (!keep[k]) delete lay.byId[k]; });
    Object.keys(lay.nodeOf).forEach(function (k) { if (!keep[lay.nodeOf[k]]) delete lay.nodeOf[k]; });
    lay.truncated = true;
    lay.message = "Showing " + limit + " of " + total + " steps. Collapse a phase, turn on Hide done, or pick Phase, Topic or Step.";
    return lay;
  }
  function laneLabel(p) {
    var kind = p.held ? "held" : p.kind === "archived" ? "archived" : p.kind === "active" ? "active" : "queued";
    return { phase: str(p.slug || p.key), kind: kind, done: (p.done || 0) + "/" + (p.total || 0) + " done" };
  }
  function projectLayout(data, opts) { // lanes top to bottom in run order, 32 px apart, sharing the left edge
    opts = opts || {};
    var expanded = opts.expanded || {}, all = projectSteps(data), g = graph(all);
    var nodes = [], edges = [], bands = [], byId = {}, nodeOf = {}, lanes = [], y = PAD, width = 640;
    ((data && data.programs) || []).forEach(function (p) {
      var open = !!(expanded[p.key] && p.steps), lab = laneLabel(p), top = y, h;
      if (open) {
        var sub = layout({ program: p.slug, key: p.key, steps: laneSteps(p), edges: laneEdges(p) },
          { hideDone: opts.hideDone, prefix: p.key + "|" });
        var dy = top + LANE_HEAD - PAD;
        sub.nodes.forEach(function (n) { n.y += dy; n.cols = sub.cols; n.lane = p.key; if (n.collapsed) n.program = p.key; nodes.push(n); byId[n.id] = n; });
        sub.edges.forEach(function (e) { edges.push(e); });
        sub.bands.forEach(function (b) { b.y += dy; b.lane = p.key; bands.push(b); });
        Object.keys(sub.nodeOf).forEach(function (k) { nodeOf[k] = sub.nodeOf[k]; });
        h = sub.height - PAD; width = Math.max(width, sub.width);
      } else {
        var members = laneSteps(p).map(function (s) { return s.id; });
        var n = { id: p.key + "|lane", label: lab.phase + " · " + lab.done.replace(" done", ""), title: lab.phase + " (" + lab.kind + "): " + lab.done,
          section: "", state: worst((p.steps || []).map(stateOf).concat(p.steps ? [] : [p.done >= p.total ? "done" : "waiting"])),
          members: members, file: 0, collapsed: true, lane: p.key, program: p.key, layer: 0, row: 0,
          x: PAD, y: top + LANE_HEAD, w: NW + 60, h: NH, ups: [], downs: [] };
        n.cols = [[n]];
        nodes.push(n); byId[n.id] = n; members.forEach(function (m) { nodeOf[m] = n.id; });
        h = NH + PAD;
      }
      lanes.push({ key: p.key, phase: lab.phase, kind: lab.kind, done: lab.done, expanded: open, summary: !p.steps,
        x: PAD, y: top, h: LANE_HEAD + h, active: p.kind === "active" });
      y = top + LANE_HEAD + h + LANE_GAP;
    });
    nodes.forEach(function (n, i) { n.index = i; });
    lanes.forEach(function (l) { l.w = width - 2 * PAD; });
    var lay = { g: g, nodes: nodes, byId: byId, nodeOf: nodeOf, edges: edges, cols: [nodes], bands: bands, chain: chain(g),
      width: width, height: Math.max(y - LANE_GAP + PAD, 2 * PAD), program: "project", key: "project", lanes: lanes, data: all };
    return topicColours(limitNodes(lay, opts.limit));
  }

  // ---------- scene: one drawing for the live map and the export ----------
  // item = {t: tag, a: attrs, c: css classes, p: [fill token, stroke token, width, dash] (export only), x: text, k: kids, id}
  function curve(a, b) {
    var x1 = a.x + a.w, y1 = a.y + a.h / 2, x2 = b.x, y2 = b.y + b.h / 2, m = (x2 - x1) / 2;
    return "M" + x1 + "," + y1 + " C" + (x1 + m) + "," + y1 + " " + (x2 - m) + "," + y2 + " " + x2 + "," + y2;
  }
  function nodeTip(n, problemText) {
    var t = n.collapsed ? n.title : (n.label || n.id) + " — " + n.title + "\nstate: " + STATE_TEXT[n.state];
    if (!n.collapsed && insertedTip(n.step || n.label || n.id)) t += "\n" + insertedTip(n.step || n.label || n.id);
    if (n.topic && n.section) t += "\ntopic: " + n.section;
    if (n.held && n.held.length && n.state === "waiting") t += "\nheld up by " + n.held.join(", ");
    if (problemText) t += "\nproblem: " + problemText;
    return t;
  }
  function scene(lay, opts) {
    opts = opts || {};
    var items = [], ch = lay.chain.all, rel = opts.selected ? related(lay, opts.selected) : null, dark = !!opts.dark;
    function dim(id) { return rel && id !== opts.selected && !rel.up[id] && !rel.down[id]; }
    (lay.lanes || []).forEach(function (l) { // lane header: phase, kind, done count and the collapse toggle
      items.push({ t: "g", c: "dm-lane" + (l.active ? " dm-lane-active" : ""), k: [
        { t: "rect", a: { x: l.x - 6, y: l.y, width: l.w + 12, height: l.h, rx: 8 }, c: "dm-lane-bg", p: [null, "border", 1, null] },
        { t: "g", c: "dm-lane-toggle", a: { "data-lane": l.key, role: "button", tabindex: "0", "aria-expanded": String(l.expanded),
          "aria-label": (l.expanded ? "Collapse " : "Expand ") + l.phase }, k: [
          { t: "text", a: { x: l.x, y: l.y + 19, "font-size": 13, "font-weight": 700 }, c: "dm-lane-label", p: ["text", null, 0, null],
            x: (l.expanded ? "▾ " : "▸ ") + cut(l.phase, 48) + " · " + l.kind + " · " + l.done }] }] });
    });
    lay.bands.forEach(function (b) {
      var sw = [], tx = b.x + 6;
      b.names.forEach(function (name) { // § 14.9a G: a swatch per coloured topic in the band's title
        var tp = lay.topicIx && b.lane ? lay.topicIx[b.lane + "|" + (name === "(no topic)" ? "" : name)] : null;
        if (!tp || sw.length >= 4) return;
        sw.push(bandLine(tx, tx + 12, b.y + 11, tp, dark, 8, "dm-tswatch")); tx += 16;
      });
      items.push({ t: "g", c: "dm-band", k: [
        { t: "rect", a: { x: b.x, y: b.y, width: b.w, height: b.h, rx: 6 }, c: "dm-band-bg", p: ["band", null, 0, null] }].concat(sw, [
        { t: "text", a: { x: tx, y: b.y + 15, "font-size": 11 }, c: "dm-band-label", p: ["muted", null, 0, null],
          x: cut(b.label, Math.max(6, Math.floor((b.w - (tx - b.x)) / 6.5))) }]) });
    });
    lay.edges.forEach(function (e) {
      var a = lay.byId[e.from], b = lay.byId[e.to], red = !!(ch[e.from] && ch[e.to]);
      var hl = rel && (e.from === opts.selected || rel.up[e.from]) && (e.to === opts.selected || rel.down[e.to] || rel.up[e.to]);
      var cls = "dm-edge" + (red ? " dm-edge-chain" : "") + (rel && !hl ? " dm-dim" : "") + (hl ? " dm-edge-sel" : "");
      items.push({ t: "path", a: { d: curve(a, b), fill: "none" }, c: cls, p: [null, red ? "bad" : "muted", red ? 2 : 1.2, null] });
    });
    lay.nodes.forEach(function (n) {
      var pt = PAINT[n.state], letter = LETTER[n.state] || "", inChain = ch[n.id] && !lay.chain.roots[n.id];
      var held = n.state === "waiting" && n.held && n.held.length;
      var cls = "dm-node dm-st-" + n.state + (inChain ? " dm-chain" : "") + (held ? " dm-held" : "") +
        (opts.matches && opts.matches[n.id] ? " dm-match" : "") + (n.id === opts.selected ? " dm-sel" : "") + (dim(n.id) ? " dm-dim" : "");
      var stroke = inChain || held ? "warn" : pt[1], dash = held ? "5 3" : pt[3];
      // § 14.9a F: level n → n borders (at most 4), each 3 px inside the previous; text moves in 3 px per extra border
      var lv = n.collapsed ? { level: 1, parent: null } : idLevel(n.step || n.label || n.id), nb = Math.min(lv.level, 4), inset = 3 * (nb - 1);
      var tx = n.x + 8 + inset, tp = n.topic && lay.topicIx ? lay.topicIx[n.topic] : null;
      var kids = [
        { t: "title", x: nodeTip(n, opts.problemText ? opts.problemText(n) : "") },
        { t: "rect", a: { x: n.x, y: n.y, width: n.w, height: n.h, rx: 6 }, c: "dm-box",
          p: [pt[0], stroke, inChain ? 2.5 : pt[2], dash] }];
      for (var bi = 1; bi < nb; bi++) {
        kids.push({ t: "rect", a: { x: n.x + 3 * bi, y: n.y + 3 * bi, width: n.w - 6 * bi, height: n.h - 6 * bi, rx: Math.max(2, 6 - 2 * bi) },
          c: "dm-box-in", p: [null, stroke, 1, null] });
      }
      if (tp) kids.push(bandLine(n.x + 3, n.x + n.w - 3, n.y + 4, tp, dark, 4, "dm-tband"));
      if (lv.parent) {
        kids.push({ t: "text", a: { x: tx, y: n.y + 16, "font-size": FONT }, c: "dm-ins", p: ["text", null, 0, null], x: INSERTED,
          k: [{ t: "title", x: "inserted under " + lv.parent }] });
      }
      kids.push({ t: "text", a: { x: tx + (lv.parent ? 17 : 0), y: n.y + 16, "font-size": FONT, "font-weight": 700 }, c: "dm-id", p: ["text", null, 0, null],
        x: n.collapsed ? cut(n.label, 20) : n.label });
      if (!n.collapsed) kids.push({ t: "text", a: { x: tx, y: n.y + 32, "font-size": FONT }, c: "dm-title", p: ["muted", null, 0, null],
        x: cut(n.title, TITLE_MAX - (lv.parent ? 2 : 0) - (nb >= 4 ? 1 : 0)) });
      if (letter) kids.push({ t: "text", a: { x: n.x + n.w - 8 - inset, y: n.y + 16, "font-size": FONT, "font-weight": 700, "text-anchor": "end" },
        c: "dm-letter", p: ["text", null, 0, null], x: letter });
      if (lv.level > 4) kids.push({ t: "g", c: "dm-badge", k: [
        { t: "rect", a: { x: n.x + n.w - 30, y: n.y - 7, width: 26, height: 13, rx: 6 }, c: "dm-badge-bg", p: ["bg", stroke, 1, null] },
        { t: "text", a: { x: n.x + n.w - 17, y: n.y + 3, "font-size": 9, "font-weight": 700, "text-anchor": "middle" }, c: "dm-badge-t",
          p: ["text", null, 0, null], x: "L" + lv.level }] });
      items.push({ t: "g", c: cls, id: n.id, k: kids });
    });
    return items;
  }
  function bandLine(x1, x2, y, tp, dark, w, cls) { // a topic band or swatch: inline colour of the theme; striped when forced
    var a = { x1: x1, y1: y, x2: x2, y2: y, stroke: topicColour(tp, dark), "stroke-width": w };
    if (tp.striped) a["stroke-dasharray"] = "4 2";
    return { t: "line", a: a, c: cls + (tp.striped ? " dm-striped" : "") };
  }
  function legend() { return STATES.map(function (s) { return { state: s[0], letter: s[1], text: s[2] }; }); }

  // ---------- export: standalone SVG text with inline colours and the legend ----------
  function esc(s) { return str(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }
  function paintAttrs(p, pal, tag) {
    if (!p) return "";
    var out = "";
    if (p[0]) out += ' fill="' + (p[0] === "stripe" ? "url(#dm-stripe)" : esc(pal[p[0]] || p[0])) + '"';
    else if (tag !== "text") out += ' fill="none"';
    if (p[1]) out += ' stroke="' + esc(pal[p[1]] || p[1]) + '" stroke-width="' + p[2] + '"';
    if (p[3]) out += ' stroke-dasharray="' + p[3] + '"';
    return out;
  }
  function itemText(it, pal) {
    var a = "";
    Object.keys(it.a || {}).forEach(function (k) { if (!(k === "fill" && it.p)) a += " " + k + '="' + esc(it.a[k]) + '"'; });
    if (it.c && /dm-dim/.test(it.c)) a += ' opacity="0.3"';
    a += paintAttrs(it.p, pal, it.t);
    var body = (it.x !== undefined ? esc(it.x) : "") + (it.k || []).map(function (k) { return itemText(k, pal); }).join("");
    return "<" + it.t + a + ">" + body + "</" + it.t + ">";
  }
  function svgText(lay, pal, title) {
    pal = pal || LIGHT;
    var dark = isDark(pal.bg), tl = topicLegend(lay), trows = [], tx = PAD + 60, w = Math.max(lay.width, 640);
    tl.forEach(function (t) { // the Topics legend row, wrapped to the drawing width
      var iw = 30 + t.text.length * 6.5 + 14;
      if (!trows.length || (tx + iw > w - PAD && tx > PAD + 60)) { trows.push([]); tx = PAD + 60; }
      trows[trows.length - 1].push({ t: t, x: tx }); tx += iw;
    });
    var top = 28, legH = 30 + trows.length * 20, h = top + lay.height + legH, x = PAD;
    var out = ['<svg xmlns="' + NS + '" width="' + w + '" height="' + h + '" viewBox="0 0 ' + w + " " + h +
      '" font-family="system-ui, sans-serif" role="img" aria-label="' + esc(title) + '">',
      '<defs><pattern id="dm-stripe" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">' +
      '<rect width="8" height="8" fill="' + esc(pal.badSoft) + '"/><rect width="3" height="8" fill="' + esc(pal.bad) + '" opacity="0.35"/></pattern></defs>',
      '<rect x="0" y="0" width="' + w + '" height="' + h + '" fill="' + esc(pal.bg) + '"/>',
      '<text x="' + PAD + '" y="19" font-size="14" font-weight="700" fill="' + esc(pal.text) + '">' + esc(title) + "</text>",
      '<g transform="translate(0,' + top + ')">'];
    scene(lay, { dark: dark }).forEach(function (it) { out.push(itemText(it, pal)); });
    out.push("</g>");
    var ly = top + lay.height + 18;
    legend().forEach(function (l) {
      var pt = PAINT[l.state];
      out.push('<rect x="' + x + '" y="' + (ly - 11) + '" width="22" height="14" rx="3"' + paintAttrs(pt, pal, "rect") + "/>");
      if (l.letter) out.push('<text x="' + (x + 11) + '" y="' + ly + '" font-size="10" font-weight="700" text-anchor="middle" fill="' + esc(pal.text) + '">' + esc(l.letter) + "</text>");
      out.push('<text x="' + (x + 28) + '" y="' + ly + '" font-size="11" fill="' + esc(pal.text) + '">' + esc(l.text) + "</text>");
      x += 40 + l.text.length * 6.5;
    });
    trows.forEach(function (row, ri) {
      var y = ly + 20 * (ri + 1);
      if (!ri) out.push('<text x="' + PAD + '" y="' + y + '" font-size="11" font-weight="700" fill="' + esc(pal.text) + '">Topics</text>');
      row.forEach(function (c) {
        out.push(itemText(bandLine(c.x, c.x + 22, y - 4, c.t, dark, 8, "dm-tswatch"), pal));
        out.push('<text x="' + (c.x + 28) + '" y="' + y + '" font-size="11" fill="' + esc(pal.text) + '">' + esc(c.t.text) + "</text>");
      });
    });
    out.push("</svg>");
    return out.join("");
  }

  var api = { SCOPES: SCOPES, NODE_LIMIT: NODE_LIMIT, LANE_MSG: LANE_MSG, bare: bare, projectSteps: projectSteps,
    projectLayout: projectLayout, defaultLanes: defaultLanes, canExpand: canExpand, drawnCount: drawnCount, limitNodes: limitNodes,
    NODE_W: NW, NODE_H: NH, STATES: STATES, LIGHT: LIGHT, graph: graph, closure: closure, chain: chain, layout: layout,
    related: related, neighbor: neighbor, search: search, fitScale: fitScale, listRows: listRows, csvRows: csvRows,
    fileName: fileName, parseHash: parseHash, withHash: withHash, scene: scene, legend: legend, svgText: svgText,
    scopeTitle: scopeTitle, exportTitle: exportTitle, listCaption: listCaption,
    sectionShort: sectionShort, idLevel: idLevel, INSERTED: INSERTED, TOPIC_PAL: TOPIC_PAL, greedyColours: greedyColours,
    topicColours: topicColours, topicLegend: topicLegend, topicColour: topicColour, isDark: isDark };
  if (!root || !root.document) return api;

  // ====================================== browser: the dialog ======================================
  var doc = root.document;
  function el(tag, cls, text) {
    var e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }
  function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); }
  function btn(text, cls, label) {
    var b = el("button", cls || "chip", text); b.type = "button";
    if (label) b.setAttribute("aria-label", label);
    return b;
  }
  function build(it) {
    var e = doc.createElementNS(NS, it.t);
    Object.keys(it.a || {}).forEach(function (k) { e.setAttribute(k, it.a[k]); });
    if (it.c) e.setAttribute("class", it.c);
    if (it.id) e.setAttribute("data-id", it.id);
    if (it.x !== undefined) e.textContent = it.x;
    (it.k || []).forEach(function (k) { e.appendChild(build(k)); });
    return e;
  }
  function palette() {
    var cs = root.getComputedStyle(doc.documentElement), pal = {};
    Object.keys(LIGHT).forEach(function (k) {
      var v = cs.getPropertyValue("--dm-" + k.replace(/[A-Z]/g, function (c) { return "-" + c.toLowerCase(); })).trim();
      pal[k] = v || LIGHT[k];
    });
    return pal;
  }
  function download(text, type, name) { // client-side Blob; nothing is sent anywhere
    var url = root.URL.createObjectURL(new root.Blob([text], { type: type })), a = el("a");
    a.href = url; a.download = name;
    doc.body.appendChild(a); a.click(); doc.body.removeChild(a);
    setTimeout(function () { root.URL.revokeObjectURL(url); }, 1000);
  }

  // o: {programs: [{key, label}], key, step, load(key) → Promise(deps JSON), problem(step) → {label, reason, now} | null,
  //     openStep(key, id), opener, onHash(key, step | null), csvText(rows)}
  var D = null;
  function close() {
    if (!D) return;
    var d = D; D = null;
    try { d.dlg.close(); } catch (e) { d.dlg.removeAttribute("open"); }
    if (d.dlg.parentNode) d.dlg.parentNode.removeChild(d.dlg);
    if (d.o.onHash) d.o.onHash(null, null);
    var op = typeof d.o.opener === "function" ? d.o.opener() : d.o.opener;
    if (op && op.focus && op.isConnected !== false) op.focus();
  }
  function open(o) {
    if (D) close();
    var narrow = root.innerWidth < 700;
    var mem = memory(o.pid), scope = o.scope || (o.step ? "phase" : mem.scope) || "phase";
    if (!SCOPES.some(function (x) { return x[0] === scope; })) scope = "phase";
    var d = D = { o: o, key: o.key, data: null, lay: null, sel: o.step || null, view: narrow ? "list" : "map", hideDone: null,
      s: 1, tx: 0, ty: 0, matches: [], mi: 0, gen: 0, scope: scope, topic: o.topic || null,
      focus: scope === "step" ? o.step || null : null, lanes: mem.lanes || null, phase: null };
    var dlg = d.dlg = el("dialog", "dm-dialog" + (narrow ? " dm-full" : ""));
    dlg.setAttribute("aria-labelledby", "dm-title");
    var wrap = el("div", "dm-wrap"); dlg.appendChild(wrap);
    var head = el("div", "dm-head"), h = el("h2", "dm-h", "Dependencies"); h.id = "dm-title"; head.appendChild(h);
    var bar = el("div", "dm-bar"), pick = el("select", "dm-pick"); pick.setAttribute("aria-label", "Program");
    var sc = el("div", "dm-scope"); sc.setAttribute("role", "radiogroup"); sc.setAttribute("aria-label", "Scope");
    sc.title = SCOPE_TIP;
    var scB = SCOPES.map(function (x) {
      var b = btn(x[1], "chip dm-sc dm-sc-" + x[0]); b.setAttribute("role", "radio"); b.setAttribute("data-scope", x[0]);
      b.addEventListener("click", function () { setScope(x[0]); });
      sc.appendChild(b); return b;
    });
    sc.addEventListener("keydown", function (ev) {
      var i = SCOPES.map(function (x) { return x[0]; }).indexOf(d.scope), k = ev.key;
      if (k !== "ArrowRight" && k !== "ArrowDown" && k !== "ArrowLeft" && k !== "ArrowUp") return;
      ev.preventDefault();
      i = (i + (k === "ArrowRight" || k === "ArrowDown" ? 1 : SCOPES.length - 1)) % SCOPES.length;
      setScope(SCOPES[i][0]); scB[i].focus();
    });
    var tpick = el("select", "dm-pick dm-topic"); tpick.setAttribute("aria-label", "Topic");
    var spick = el("input", "dm-search dm-step"); spick.type = "search"; spick.placeholder = "Step (id or title)";
    spick.setAttribute("aria-label", "Step: type its id or title"); spick.setAttribute("list", "dm-step-list");
    var sdl = el("datalist"); sdl.id = "dm-step-list";
    (o.programs || []).forEach(function (p) { var op = el("option", null, p.label); op.value = p.key; pick.appendChild(op); });
    pick.value = o.key;
    var q = el("input", "dm-search"); q.type = "search"; q.placeholder = "Find a step (id or title)"; q.setAttribute("aria-label", "Find a step");
    var hdl = el("label", "dm-check"), hd = el("input"); hd.type = "checkbox"; hdl.appendChild(hd); hdl.appendChild(doc.createTextNode(" Hide done"));
    var bMap = btn("Map", "chip dm-vmap"), bList = btn("List", "chip dm-vlist");
    var zOut = btn("−", "chip dm-zout", "Zoom out"), zIn = btn("+", "chip dm-zin", "Zoom in"), zFit = btn("Fit", "chip dm-zfit", "Fit the map");
    var xSvg = btn("Export SVG", "chip dm-xsvg"), xCsv = btn("Export CSV", "chip dm-xcsv"), xClose = btn("✕", "chip dm-close", "Close the dependency map");
    [sc, pick, tpick, spick, sdl, q, hdl, bMap, bList, zOut, zIn, zFit, xSvg, xCsv].forEach(function (x) { bar.appendChild(x); });
    head.appendChild(bar); head.appendChild(xClose); wrap.appendChild(head);
    var leg = el("div", "dm-legend"); leg.setAttribute("aria-label", "Legend");
    legend().forEach(function (l) {
      var it = el("span", "dm-leg"), k = el("span", "dm-key dm-st-" + l.state, l.letter || " ");
      k.setAttribute("aria-hidden", "true"); it.appendChild(k); it.appendChild(doc.createTextNode(" " + l.text)); leg.appendChild(it);
    });
    var hl = el("span", "dm-leg"), hk = el("span", "dm-key dm-key-chain", " "); hk.setAttribute("aria-hidden", "true");
    hl.appendChild(hk); hl.appendChild(doc.createTextNode(" held up by a blocked or deferred step")); leg.appendChild(hl);
    wrap.appendChild(leg);
    var tleg = el("div", "dm-legend dm-topics"); tleg.setAttribute("aria-label", "Topics"); tleg.hidden = true; wrap.appendChild(tleg);
    var msg = el("p", "dm-msg muted"); msg.setAttribute("role", "status"); wrap.appendChild(msg);
    var body = el("div", "dm-body"), port = el("div", "dm-port"); port.tabIndex = 0;
    port.setAttribute("aria-label", "Dependency map: arrow keys move between steps, Enter opens the details");
    var sv = doc.createElementNS(NS, "svg"); sv.setAttribute("class", "dm-svg"); sv.setAttribute("role", "img");
    sv.setAttribute("aria-label", "Dependency map of the program; the List view shows the same as a table");
    var defs = build({ t: "defs", k: [{ t: "pattern", a: { id: "dm-stripe", width: 8, height: 8, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" },
      k: [{ t: "rect", a: { width: 8, height: 8 }, c: "dm-stripe-bg" }, { t: "rect", a: { width: 3, height: 8 }, c: "dm-stripe-fg" }] }] });
    var gz = doc.createElementNS(NS, "g"); sv.appendChild(defs); sv.appendChild(gz); port.appendChild(sv);
    var list = el("div", "dm-list"), info = el("div", "dm-info"); info.setAttribute("aria-live", "polite");
    body.appendChild(port); body.appendChild(list); body.appendChild(info); wrap.appendChild(body);
    d.parts = { sc: scB, tpick: tpick, spick: spick, sdl: sdl, pick: pick, q: q, hd: hd, bMap: bMap, bList: bList, msg: msg, port: port, sv: sv, gz: gz, list: list, info: info, zoom: [zOut, zIn, zFit], tleg: tleg };

    pick.addEventListener("change", function () {
      d.key = pick.value; d.sel = null; d.hideDone = null; d.phase = null; d.topic = null; d.focus = null; q.value = ""; load();
    });
    tpick.addEventListener("change", function () { d.topic = tpick.value; d.sel = null; d.hideDone = null; load(); });
    spick.addEventListener("change", function () {
      var v = /^\s*(S[0-9A-Za-z]{1,16})\b/.exec(spick.value), ok = v && d.phase && d.phase.steps.some(function (x) { return x.id === v[1]; });
      if (!ok) { d.parts.msg.textContent = "No step " + spick.value.trim() + " in this program."; return; }
      d.focus = v[1]; d.sel = v[1]; d.hideDone = null; load();
    });
    hd.addEventListener("change", function () { d.hideDone = hd.checked; relayout(true); });
    bMap.addEventListener("click", function () { setView("map"); });
    bList.addEventListener("click", function () { setView("list"); });
    zIn.addEventListener("click", function () { zoomAt(1.25); });
    zOut.addEventListener("click", function () { zoomAt(1 / 1.25); });
    zFit.addEventListener("click", fit);
    xClose.addEventListener("click", close);
    xSvg.addEventListener("click", function () {
      if (!d.data) return;
      var full = d.scope === "project" ? d.lay : limitNodes(layout(d.data, { hideDone: false }));
      download(svgText(full, palette(), exportTitle(d)), "image/svg+xml", exportName(d, "svg"));
    });
    xCsv.addEventListener("click", function () {
      if (!d.data) return;
      var text = (o.csvText || function (rows) { return rows.map(function (r) { return r.join(","); }).join("\r\n"); })(csvRows(listData(d)));
      download(text, "text/csv;charset=utf-8", exportName(d, "csv"));
    });
    q.addEventListener("input", function () { doSearch(false); });
    q.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") { ev.preventDefault(); doSearch(true); }
    });
    dlg.addEventListener("cancel", function (ev) {
      ev.preventDefault();
      if (q.value) { q.value = ""; doSearch(false); q.focus(); } else close();
    });
    dlg.addEventListener("click", function (ev) { if (ev.target === dlg) close(); }); // the backdrop
    dlg.addEventListener("keydown", function (ev) {
      var t = ev.target, typing = t && (t.tagName === "INPUT" || t.tagName === "SELECT");
      var lt = t && t.getAttribute && t.getAttribute("data-lane");
      if (lt && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); toggleLane(lt); return; }
      if (ev.key === "/" && !typing) { ev.preventDefault(); q.focus(); }
      else if (ev.key === "Escape") { // first clears a search, then closes (the page's own Esc handlers never see it)
        ev.preventDefault(); ev.stopPropagation();
        if (q.value) { q.value = ""; doSearch(false); q.focus(); } else close();
      }
    });
    port.addEventListener("keydown", function (ev) {
      if (!d.lay) return;
      if (/^Arrow/.test(ev.key)) {
        ev.preventDefault();
        var nx = d.sel && d.lay.byId[d.sel] ? neighbor(d.lay, d.sel, ev.key) : (d.lay.nodes[0] || {}).id;
        if (nx) select(nx, true);
      } else if (ev.key === "Enter" && d.sel) { ev.preventDefault(); openStep(d.sel); }
      else if (ev.key === "+" || ev.key === "=") { ev.preventDefault(); zoomAt(1.25); }
      else if (ev.key === "-") { ev.preventDefault(); zoomAt(1 / 1.25); }
      else if (ev.key === "0") { ev.preventDefault(); fit(); }
    });
    // pan (pointer drag on the background), wheel zoom around the pointer, click / double-click on a node
    var drag = null;
    sv.addEventListener("pointerdown", function (ev) {
      if (ev.button !== 0) return;
      drag = { x: ev.clientX, y: ev.clientY, tx: d.tx, ty: d.ty, moved: false, id: ev.pointerId };
    });
    sv.addEventListener("pointermove", function (ev) {
      if (!drag) return;
      var dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
      if (!drag.moved && Math.abs(dx) + Math.abs(dy) < 4) return;
      if (!drag.moved) { drag.moved = true; try { sv.setPointerCapture(drag.id); } catch (e) { /* fine */ } sv.classList.add("dm-panning"); }
      d.tx = drag.tx + dx; d.ty = drag.ty + dy; applyView();
    });
    function endDrag() { if (drag && drag.moved) { d.dragged = Date.now(); sv.classList.remove("dm-panning"); } drag = null; }
    sv.addEventListener("pointerup", endDrag); sv.addEventListener("pointercancel", endDrag);
    sv.addEventListener("wheel", function (ev) {
      ev.preventDefault();
      var r = sv.getBoundingClientRect();
      zoomAt(ev.deltaY < 0 ? 1.15 : 1 / 1.15, ev.clientX - r.left, ev.clientY - r.top);
    }, { passive: false });
    sv.addEventListener("click", function (ev) {
      if (d.dragged && Date.now() - d.dragged < 300) return;
      var lt = ev.target.closest ? ev.target.closest("[data-lane]") : null;
      if (lt) { toggleLane(lt.getAttribute("data-lane")); return; }
      var g = ev.target.closest ? ev.target.closest("[data-id]") : null;
      if (g) { select(g.getAttribute("data-id"), false); port.focus(); }
    });
    sv.addEventListener("dblclick", function (ev) {
      var g = ev.target.closest ? ev.target.closest("[data-id]") : null;
      if (g) openStep(g.getAttribute("data-id"));
    });

    doc.body.appendChild(dlg);
    if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", "");
    setView(d.view, true);
    scopeBar();
    load();
    return d;
  }
  function memory(pid) { // the last scope and the lanes a user expanded or collapsed, per browser and project
    try { var v = JSON.parse(root.localStorage.getItem("loopster.depmap." + str(pid)) || "{}"); return v && typeof v === "object" ? v : {}; }
    catch (e) { return {}; }
  }
  function remember(d) {
    try { root.localStorage.setItem("loopster.depmap." + str(d.o.pid), JSON.stringify({ scope: d.scope, lanes: d.lanes || null })); }
    catch (e) { /* private mode: nothing remembered */ }
  }
  function scopeBar() {
    var d = D; if (!d) return;
    d.parts.sc.forEach(function (b) {
      var on = b.getAttribute("data-scope") === d.scope;
      b.setAttribute("aria-checked", String(on)); b.tabIndex = on ? 0 : -1; b.classList.toggle("on", on);
    });
    d.parts.pick.hidden = d.scope === "project";
    d.parts.tpick.hidden = d.scope !== "topic";
    d.parts.spick.hidden = d.scope !== "step";
  }
  function setScope(v) {
    var d = D; if (!d || d.scope === v) return;
    d.scope = v; d.hideDone = null; d.data = null;
    if (v === "step" && /^S[0-9A-Za-z]{1,16}$/.test(bare(d.sel))) d.focus = bare(d.sel);
    if (v !== "step" && d.sel && d.sel.indexOf("|") >= 0) d.sel = bare(d.sel);
    remember(d); scopeBar(); load();
  }
  // The scope part of a title without the phase or project name (the page already shows them; 4.10.1 S003):
  // "" for the whole phase or project, else "topic <id>" / "step <id>". The export file name keeps the phase.
  function scopeTitle(d) {
    return d.scope === "topic" ? "topic " + d.topic : d.scope === "step" ? "step " + d.focus : "";
  }
  function exportTitle(d) { var s = scopeTitle(d); return "Dependencies" + (s ? " — " + s : ""); }
  function listCaption(d) {
    return "Steps of " + (scopeTitle(d) || (d.scope === "project" ? "this project" : "this phase")) + " in file order";
  }
  function exportName(d, ext) {
    return fileName((d.data && d.data.program) || d.key, ext, d.scope, d.scope === "topic" ? d.topic : d.focus);
  }
  function listData(d) { return d.scope === "project" ? projectSteps(d.data) : d.data; }
  function toggleLane(key) {
    var d = D; if (!d || d.scope !== "project" || !d.data) return;
    var lanes = Object.assign({}, d.lanes || {});
    if (lanes[key]) delete lanes[key];
    else {
      var p = (d.data.programs || []).filter(function (x) { return x.key === key; })[0];
      if (!p || !p.steps) { d.parts.msg.textContent = "This phase is shown as a summary: pick Phase scope to see its steps."; return; }
      if (!canExpand(d.data, lanes, key, d.hideDone)) { d.parts.msg.textContent = LANE_MSG; return; }
      lanes[key] = true;
    }
    d.lanes = lanes; remember(d); relayout(false);
    var t = d.parts.gz.querySelector('[data-lane="' + (root.CSS && root.CSS.escape ? root.CSS.escape(key) : key) + '"]');
    if (t && t.focus) t.focus();
  }
  function pickers(d, phase) { // the topic list and the step search of a program, from its Phase answer
    d.phase = phase || { steps: [] };
    var tp = d.parts.tpick, seen = {};
    clear(tp);
    d.phase.steps.forEach(function (x) {
      var t = str(x.topic || sectionShort(x.section));
      if (seen[t]) return; seen[t] = 1;
      var op = el("option", null, t + (x.section && x.section !== t ? " — " + cut(str(x.section).replace(/^\S+\s+[—–-]\s+/, ""), 40) : ""));
      op.value = t; tp.appendChild(op);
    });
    if (!d.topic || !seen[d.topic]) d.topic = Object.keys(seen)[0] || null;
    tp.value = d.topic || "";
    clear(d.parts.sdl);
    d.phase.steps.forEach(function (x) { var op = el("option"); op.value = x.id + " — " + str(x.title); d.parts.sdl.appendChild(op); });
    if (!d.focus || !d.phase.steps.some(function (x) { return x.id === d.focus; })) d.focus = (d.phase.steps[0] || {}).id || null;
    d.parts.spick.value = d.focus || "";
  }
  function setView(v, quiet) {
    var d = D; if (!d) return;
    d.view = v;
    d.parts.bMap.setAttribute("aria-pressed", String(v === "map")); d.parts.bList.setAttribute("aria-pressed", String(v === "list"));
    d.parts.bMap.classList.toggle("on", v === "map"); d.parts.bList.classList.toggle("on", v === "list");
    d.parts.port.hidden = v !== "map"; d.parts.list.hidden = v !== "list";
    d.parts.zoom.forEach(function (b) { b.disabled = v !== "map"; });
    if (!quiet) { renderList(); if (v === "map") { draw(); if (d.sel) centre(d.sel); else fit(); } }
  }
  function load() {
    var d = D; if (!d) return;
    var gen = ++d.gen;
    d.parts.msg.textContent = "Loading the dependencies…";
    d.data = null; d.lay = null; clear(d.parts.gz); clear(d.parts.list); clear(d.parts.info);
    hashNow(d);
    var need = (d.scope === "topic" || d.scope === "step") && (!d.phase || d.phase.key !== d.key);
    var first = need ? Promise.resolve(d.o.load(d.key, { scope: "phase" })).then(function (ph) {
      if (D === d && gen === d.gen) { pickers(d, ph); d.phase.key = d.key; }
    }) : Promise.resolve();
    first.then(function () {
      if (D !== d || gen !== d.gen) return null;
      if (d.scope === "project") return d.o.load(d.key, { scope: "project" });
      if (d.scope === "topic") return d.topic ? d.o.load(d.key, { scope: "topic", topic: d.topic }) : { steps: [] };
      if (d.scope === "step") return d.focus ? d.o.load(d.key, { scope: "step", step: d.focus }) : { steps: [] };
      return d.o.load(d.key);
    }).then(function (data) {
      if (D !== d || gen !== d.gen) return;
      d.data = data || { steps: [] };
      if (d.scope === "step" && d.focus && !d.sel) d.sel = d.focus;
      hashNow(d);
      var none = d.scope === "project" ? !(d.data.programs || []).length : !(d.data.steps && d.data.steps.length);
      d.parts.msg.textContent = none ? (d.scope === "project" ? "This project has no programs." : "This program has no steps.") : "";
      relayout(false);
      if (d.scope === "project" && !d.sel) centreLane(d);
      else if (d.sel && d.lay.byId[d.lay.nodeOf[d.sel] || ""]) select(d.lay.nodeOf[d.sel], true); else fit();
    }, function (e) {
      if (D !== d || gen !== d.gen) return;
      d.parts.msg.textContent = "Could not load the dependencies: " + ((e && e.message) || "error");
    });
  }
  function relayout(keepView) {
    var d = D; if (!d || !d.data) return;
    var proj = d.scope === "project", n = proj ? projectSteps(d.data).steps.length : (d.data.steps || []).length;
    if (d.hideDone === null) d.hideDone = n > 60;
    d.parts.hd.checked = d.hideDone;
    if (proj) {
      var known = {};
      (d.data.programs || []).forEach(function (p) { known[p.key] = 1; });
      if (!d.lanes || !Object.keys(d.lanes).some(function (k) { return known[k]; })) d.lanes = defaultLanes(d.data, d.hideDone);
      d.lay = projectLayout(d.data, { expanded: d.lanes, hideDone: d.hideDone });
    } else d.lay = limitNodes(layout(d.data, { hideDone: d.hideDone }));
    if (d.sel && !d.lay.byId[d.sel]) d.sel = d.lay.nodeOf[d.sel] || null;
    d.matches = search(d.lay, d.parts.q.value);
    var m = [d.lay.message, proj ? d.data.message : null].filter(function (x) { return x; }).join(" ");
    if (m || d.parts.msg.textContent === LANE_MSG || /^Showing /.test(d.parts.msg.textContent)) d.parts.msg.textContent = m;
    draw(); renderList(); renderInfo();
    if (!keepView) return;
    if (d.sel) centre(d.sel); else fit();
  }
  function sceneNow(d) {
    var mset = {}; d.matches.forEach(function (id) { mset[id] = 1; });
    var probs = function (n) { var p = !n.collapsed && n.problem && d.o.problem ? d.o.problem(n.id) : null; return p ? p.label + (p.reason ? ": " + p.reason : "") : ""; };
    return scene(d.lay, { selected: d.sel, matches: mset, problemText: probs, dark: d.dark });
  }
  function draw() { // a new layout: rebuild the SVG
    var d = D; if (!d || !d.lay) return;
    clear(d.parts.gz);
    d.dark = isDark(palette().bg);
    renderTopics(d);
    sceneNow(d).forEach(function (it) { d.parts.gz.appendChild(build(it)); });
    d.drawn = d.lay;
    applyView();
  }
  function renderTopics(d) { // § 14.9a G: the Topics legend row (swatch + phase · topic name) when colours are on
    var box = d.parts.tleg, tl = topicLegend(d.lay); clear(box);
    box.hidden = !tl.length;
    if (!tl.length) return;
    box.appendChild(el("strong", "dm-leg", "Topics"));
    tl.forEach(function (t) {
      var it = el("span", "dm-leg"), k = el("span", "dm-tkey" + (t.striped ? " dm-striped" : ""));
      k.setAttribute("aria-hidden", "true"); k.style.backgroundColor = topicColour(t, d.dark);
      it.appendChild(k); it.appendChild(doc.createTextNode(" " + t.text)); box.appendChild(it);
    });
  }
  function insMark(id, cls) { // 🧩 before an inserted step's id, with its own tooltip
    var tip = insertedTip(id);
    if (!tip) return null;
    var m = el("span", cls || "dm-ins-mark", INSERTED + " "); m.title = tip; m.setAttribute("aria-label", tip);
    return m;
  }
  function restyle() { // the same layout, a new selection or search: classes only (the nodes stay, so double-click works)
    var d = D; if (!d || !d.lay) return;
    if (d.drawn !== d.lay) { draw(); return; }
    var kids = d.parts.gz.childNodes;
    sceneNow(d).forEach(function (it, i) { if (kids[i] && it.c) kids[i].setAttribute("class", it.c); });
  }
  function applyView() {
    var d = D; if (!d) return;
    d.parts.gz.setAttribute("transform", "translate(" + d.tx.toFixed(1) + "," + d.ty.toFixed(1) + ") scale(" + d.s.toFixed(4) + ")");
  }
  function portSize() { var r = D.parts.sv.getBoundingClientRect(); return { w: r.width || 800, h: r.height || 500 }; }
  function fit() {
    var d = D; if (!d || !d.lay) return;
    var p = portSize(); d.s = fitScale(d.lay, p.w, p.h);
    d.tx = Math.max(0, (p.w - d.lay.width * d.s) / 2); d.ty = Math.max(0, (p.h - d.lay.height * d.s) / 2);
    applyView();
  }
  function zoomAt(f, px, py) {
    var d = D; if (!d || !d.lay) return;
    var p = portSize(); if (px === undefined) { px = p.w / 2; py = p.h / 2; }
    var s2 = Math.min(3, Math.max(0.15, d.s * f));
    d.tx = px - (px - d.tx) * s2 / d.s; d.ty = py - (py - d.ty) * s2 / d.s; d.s = s2;
    applyView();
  }
  function centre(id) {
    var d = D, n = d && d.lay && d.lay.byId[id]; if (!n) return;
    var p = portSize(); if (d.s < MIN_TEXT / FONT) d.s = MIN_TEXT / FONT;
    d.tx = p.w / 2 - (n.x + n.w / 2) * d.s; d.ty = p.h / 2 - (n.y + n.h / 2) * d.s;
    applyView();
  }
  function centreLane(d) { // Project scope opens with the active lane centred
    var l = (d.lay.lanes || []).filter(function (x) { return x.active; })[0];
    fit();
    var p = portSize();
    if (!l || d.lay.height * d.s <= p.h) return;
    d.ty = p.h / 2 - (l.y + l.h / 2) * d.s;
    applyView();
  }
  function hashNow(d, step) {
    if (!d.o.onHash) return;
    var st = step !== undefined ? step : d.scope === "step" ? d.focus : d.scope === "project" ? null : d.sel;
    d.o.onHash(d.key, st && st.indexOf("|") < 0 ? st : null, d.scope, d.topic);
  }
  function select(id, centreIt) {
    var d = D; if (!d || !d.lay || !d.lay.byId[id]) return;
    d.sel = id; restyle(); renderInfo();
    if (centreIt) centre(id);
    var row = d.parts.list.querySelector('tr[data-id="' + (root.CSS && root.CSS.escape ? root.CSS.escape(id) : id) + '"]');
    if (row && d.view === "list") row.scrollIntoView({ block: "nearest" });
    if (d.scope === "phase" || d.scope === "topic") hashNow(d, d.lay.byId[id].collapsed ? null : id);
  }
  function doSearch(next) {
    var d = D; if (!d || !d.lay) return;
    var q = d.parts.q.value;
    d.matches = search(d.lay, q);
    d.mi = next && d.matches.length ? (d.mi + 1) % d.matches.length : 0;
    d.parts.msg.textContent = !q.trim() ? "" : d.matches.length ? d.matches.length + (d.matches.length === 1 ? " step matches" : " steps match") +
      (d.matches.length > 1 ? " · Enter: next" : "") : "no step matches";
    renderList();
    if (d.matches.length) select(d.matches[d.mi], true); else restyle();
  }
  function openStep(id) {
    var d = D; if (!d || !d.lay) return;
    var n = d.lay.byId[id]; if (!n || n.collapsed) return;
    var key = n.program || d.key, sid = n.step || id, o = d.o;
    close();
    if (o.openStep) o.openStep(key, sid);
  }
  function stepButton(id, text) {
    var b = btn(text || bare(id), "linkish dm-link"); b.addEventListener("click", function () {
      var d = D; if (!d || !d.lay) return;
      var v = d.lay.nodeOf[id]; if (v) { if (d.view === "list") setView("map"); select(v, true); }
    });
    return b;
  }
  function renderInfo() {
    var d = D; if (!d) return;
    var box = d.parts.info; clear(box);
    var n = d.sel && d.lay && d.lay.byId[d.sel];
    if (!n) { box.hidden = true; return; }
    box.hidden = false;
    if (n.collapsed) {
      box.appendChild(el("strong", null, n.label));
      box.appendChild(el("p", "muted", n.members.join(", ")));
      return;
    }
    var g = d.lay.g, h = el("div", "dm-info-head"), im = insMark(n.step || n.label || n.id);
    if (im) h.appendChild(im);
    h.appendChild(el("strong", null, (n.label || n.id) + " "));
    h.appendChild(el("span", "dm-key dm-st-" + n.state, LETTER[n.state] || " "));
    h.appendChild(el("span", null, " " + STATE_TEXT[n.state]));
    box.appendChild(h);
    box.appendChild(el("p", "dm-info-title", n.title));
    if (n.held && n.held.length && n.state === "waiting") box.appendChild(el("p", "dm-held-text", "held up by " + n.held.join(", ")));
    var p = n.problem && d.o.problem ? d.o.problem(n.id) : null;
    if (p) {
      var pp = el("p", "dm-prob");
      pp.appendChild(el("strong", null, p.label || "problem"));
      if (p.reason) pp.appendChild(doc.createTextNode(": " + p.reason));
      box.appendChild(pp);
      if (p.now) box.appendChild(el("p", "muted", "Now: " + p.now));
    }
    var on = g.ups[n.id] || [], line = el("p", "dm-info-line");
    line.appendChild(el("span", "muted", "Depends on: "));
    if (!on.length) line.appendChild(doc.createTextNode("nothing"));
    on.forEach(function (x, i) { if (i) line.appendChild(doc.createTextNode(" ")); line.appendChild(stepButton(x)); });
    if (on.length && n.kind === "barrier") line.appendChild(el("span", "muted", " (and every step before it)"));
    var src = g.byId[n.id] || {};
    if (src.outside_deps) line.appendChild(el("span", "muted dm-outside", " +" + src.outside_deps + " outside this view"));
    box.appendChild(line);
    var all = closure(g, n.id, "down"), direct = g.downs[n.id] || [], l2 = el("p", "dm-info-line");
    l2.appendChild(el("span", "muted", "Holds up: "));
    if (!all.length) l2.appendChild(doc.createTextNode("nothing"));
    direct.slice(0, 8).forEach(function (x, i) { if (i) l2.appendChild(doc.createTextNode(" ")); l2.appendChild(stepButton(x)); });
    if (direct.length > 8) l2.appendChild(doc.createTextNode(" +" + (direct.length - 8)));
    if (all.length) l2.appendChild(el("span", "muted", " (" + all.length + " in all)"));
    if (src.outside_dependents) l2.appendChild(el("span", "muted dm-outside", " +" + src.outside_dependents + " outside this view"));
    box.appendChild(l2);
    var ob = btn("Open step details", "chip dm-open-step"); ob.addEventListener("click", function () { openStep(n.id); });
    box.appendChild(ob);
  }
  function renderList() {
    var d = D; if (!d) return;
    var box = d.parts.list; clear(box);
    if (!d.data || d.view !== "list") return;
    var q = d.parts.q.value.trim().toLowerCase();
    var rows = listRows(listData(d)).filter(function (r) { return !q || r.step.toLowerCase().indexOf(q) >= 0 || r.title.toLowerCase().indexOf(q) >= 0; });
    if (d.hideDone) rows = rows.filter(function (r) { return r.state !== "done"; });
    var t = el("table", "dm-table"), cap = el("caption", "sr-only", listCaption(d));
    t.appendChild(cap);
    var th = el("thead"), hr = el("tr");
    ["Step", "Title", "Topic", "State", "Depends on", "Holds up", "Problem"].forEach(function (x) { var c = el("th", null, x); c.scope = "col"; hr.appendChild(c); });
    th.appendChild(hr); t.appendChild(th);
    var tb = el("tbody");
    rows.forEach(function (r) {
      var tr = el("tr", r.id === d.sel ? "dm-row-sel" : null); tr.setAttribute("data-id", r.id);
      var c0 = el("td"), b = btn(r.step, "linkish dm-row-open"); b.setAttribute("aria-label", "Open step details of " + r.step);
      b.addEventListener("click", function () {
        if (d.lay && d.lay.byId[r.id]) openStep(r.id);
        else { var k = d.scope === "project" ? r.program : d.key, o = d.o; close(); if (o.openStep) o.openStep(k, r.step); }
      });
      var im = insMark(r.step); if (im) c0.appendChild(im);
      c0.appendChild(b); tr.appendChild(c0);
      tr.appendChild(el("td", null, r.title)); tr.appendChild(el("td", "muted", (d.scope === "project" ? r.program.replace(/^[a-z]+:/, "") + " · " : "") + r.section));
      var cs = el("td"), k = el("span", "dm-key dm-st-" + r.state, LETTER[r.state] || " "); k.setAttribute("aria-hidden", "true");
      cs.appendChild(k); cs.appendChild(doc.createTextNode(" " + r.state + (r.state === "waiting" && r.held_by.length ? " (held up by " + r.held_by.join(", ") + ")" : "")));
      tr.appendChild(cs);
      tr.appendChild(el("td", null, r.depends_on.length ? r.depends_on.join(" ") + (r.kind === "barrier" ? " (and every step before it)" : "") : "nothing"));
      tr.appendChild(el("td", "num", r.holds_up));
      var p = r.problem && d.o.problem ? d.o.problem(r.id) : null;
      tr.appendChild(el("td", null, p ? p.label + (p.reason ? ": " + p.reason : "") : ""));
      tb.appendChild(tr);
    });
    t.appendChild(tb); box.appendChild(t);
    if (!rows.length) box.appendChild(el("p", "muted", q ? "no step matches" : "No steps to show."));
  }
  api.open = open; api.close = close; api.isOpen = function () { return !!D; };
  api.current = function () {
    return D ? { key: D.key, step: D.sel, view: D.view, scale: D.s, scope: D.scope, topic: D.topic, focus: D.focus, lanes: D.lanes } : null;
  };
  return api;
});
