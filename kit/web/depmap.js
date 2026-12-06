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
  var LIGHT = { bg: "#ffffff", surface: "#f5f6f8", text: "#1a1d21", muted: "#5b6470", border: "#d9dde3", accent: "#2563eb",
    ok: "#15803d", warn: "#b45309", bad: "#b91c1c", okSoft: "#dcfce7", badSoft: "#fee2e2", greySoft: "#e5e7eb", band: "#eef1f5" };

  function str(v) { return v === null || v === undefined ? "" : String(v); }
  function cut(s, n) { s = str(s); return s.length > n ? s.slice(0, n - 1) + "…" : s; }
  function stateOf(s) { var v = s.display_state || s.state; return LETTER[v] !== undefined ? v : "waiting"; }
  function sectionShort(name) {
    var n = str(name).trim(); if (!n) return "steps";
    var m = /^(\S+)\s+[—–-]\s+/.exec(n);
    return m ? m[1] : cut(n, 16);
  }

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
        var gk = "done:" + str(s.section);
        if (!groups[gk]) {
          groups[gk] = { id: gk, label: "", title: "", section: str(s.section), state: "done", members: [], file: g.pos[s.id], collapsed: true };
          nodes.push(groups[gk]);
        }
        groups[gk].members.push(s.id); nodeOf[s.id] = gk;
        return;
      }
      var n = { id: s.id, label: s.id, title: str(s.title), section: str(s.section), state: st, members: [s.id], file: g.pos[s.id],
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
    var c = lay.cols[n.layer], i = n.row + (key === "ArrowUp" ? -1 : key === "ArrowDown" ? 1 : 0);
    return i !== n.row && c[i] ? c[i].id : null;
  }
  function search(lay, q) { // visible node ids whose step id or title holds q (case-insensitive), file order
    q = str(q).trim().toLowerCase();
    if (!q) return [];
    var hit = {}, out = [];
    lay.g.steps.forEach(function (s) {
      if (str(s.id).toLowerCase().indexOf(q) < 0 && str(s.title).toLowerCase().indexOf(q) < 0) return;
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
      return { id: s.id, title: str(s.title), section: str(s.section), state: stateOf(s), kind: str(s.kind),
        depends_on: g.ups[s.id].slice(), holds_up: closure(g, s.id, "down").length, problem: s.problem || null,
        held_by: Array.isArray(s.held_by) ? s.held_by : [] };
    });
  }
  function csvRows(data) { // through charts.js csvText (formula-injection safe)
    var out = [["id", "title", "section", "state", "kind", "depends_on", "holds_up"]];
    listRows(data).forEach(function (r) { out.push([r.id, r.title, r.section, r.state, r.kind, r.depends_on.join(" "), r.holds_up]); });
    return out;
  }
  function fileName(program, ext) {
    return "deps-" + (str(program).toLowerCase().replace(/[^a-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "") || "program") + "." + ext;
  }
  function hashItems(h) { return str(h).replace(/^#/, "").split("&").filter(function (x) { return x; }); }
  function parseHash(h) { // #deps=<program key>[:<step>] (the key is URI-encoded, so its own ':' are %3A)
    var it = hashItems(h).filter(function (x) { return x.indexOf("deps=") === 0; })[0];
    if (!it) return null;
    var v = it.slice(5), i = v.lastIndexOf(":"), key = i >= 0 ? v.slice(0, i) : v, step = i >= 0 ? v.slice(i + 1) : null;
    try { key = decodeURIComponent(key); step = step ? decodeURIComponent(step) : null; } catch (e) { return null; }
    return key ? { key: key, step: step || null } : null;
  }
  function withHash(h, key, step) {
    var rest = hashItems(h).filter(function (x) { return x.indexOf("deps=") !== 0; });
    if (key) rest.push("deps=" + encodeURIComponent(key) + (step ? ":" + encodeURIComponent(step) : ""));
    return rest.length ? "#" + rest.join("&") : "";
  }

  // ---------- scene: one drawing for the live map and the export ----------
  // item = {t: tag, a: attrs, c: css classes, p: [fill token, stroke token, width, dash] (export only), x: text, k: kids, id}
  function curve(a, b) {
    var x1 = a.x + a.w, y1 = a.y + a.h / 2, x2 = b.x, y2 = b.y + b.h / 2, m = (x2 - x1) / 2;
    return "M" + x1 + "," + y1 + " C" + (x1 + m) + "," + y1 + " " + (x2 - m) + "," + y2 + " " + x2 + "," + y2;
  }
  function nodeTip(n, problemText) {
    var t = n.collapsed ? n.title : n.id + " — " + n.title + "\nstate: " + STATE_TEXT[n.state];
    if (n.held && n.held.length && n.state === "waiting") t += "\nheld up by " + n.held.join(", ");
    if (problemText) t += "\nproblem: " + problemText;
    return t;
  }
  function scene(lay, opts) {
    opts = opts || {};
    var items = [], ch = lay.chain.all, rel = opts.selected ? related(lay, opts.selected) : null;
    function dim(id) { return rel && id !== opts.selected && !rel.up[id] && !rel.down[id]; }
    lay.bands.forEach(function (b) {
      items.push({ t: "g", c: "dm-band", k: [
        { t: "rect", a: { x: b.x, y: b.y, width: b.w, height: b.h, rx: 6 }, c: "dm-band-bg", p: ["band", null, 0, null] },
        { t: "text", a: { x: b.x + 6, y: b.y + 15, "font-size": 11 }, c: "dm-band-label", p: ["muted", null, 0, null],
          x: cut(b.label, Math.max(6, Math.floor(b.w / 6.5))) }] });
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
      var kids = [
        { t: "title", x: nodeTip(n, opts.problemText ? opts.problemText(n) : "") },
        { t: "rect", a: { x: n.x, y: n.y, width: n.w, height: n.h, rx: 6 }, c: "dm-box",
          p: [pt[0], stroke, inChain ? 2.5 : pt[2], dash] },
        { t: "text", a: { x: n.x + 8, y: n.y + 16, "font-size": FONT, "font-weight": 700 }, c: "dm-id", p: ["text", null, 0, null],
          x: n.collapsed ? cut(n.label, 20) : n.label }];
      if (!n.collapsed) kids.push({ t: "text", a: { x: n.x + 8, y: n.y + 32, "font-size": FONT }, c: "dm-title", p: ["muted", null, 0, null], x: cut(n.title, TITLE_MAX) });
      if (letter) kids.push({ t: "text", a: { x: n.x + n.w - 8, y: n.y + 16, "font-size": FONT, "font-weight": 700, "text-anchor": "end" },
        c: "dm-letter", p: ["text", null, 0, null], x: letter });
      items.push({ t: "g", c: cls, id: n.id, k: kids });
    });
    return items;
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
    var top = 28, legH = 30, w = Math.max(lay.width, 640), h = top + lay.height + legH, x = PAD;
    var out = ['<svg xmlns="' + NS + '" width="' + w + '" height="' + h + '" viewBox="0 0 ' + w + " " + h +
      '" font-family="system-ui, sans-serif" role="img" aria-label="' + esc(title) + '">',
      '<defs><pattern id="dm-stripe" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">' +
      '<rect width="8" height="8" fill="' + esc(pal.badSoft) + '"/><rect width="3" height="8" fill="' + esc(pal.bad) + '" opacity="0.35"/></pattern></defs>',
      '<rect x="0" y="0" width="' + w + '" height="' + h + '" fill="' + esc(pal.bg) + '"/>',
      '<text x="' + PAD + '" y="19" font-size="14" font-weight="700" fill="' + esc(pal.text) + '">' + esc(title) + "</text>",
      '<g transform="translate(0,' + top + ')">'];
    scene(lay, {}).forEach(function (it) { out.push(itemText(it, pal)); });
    out.push("</g>");
    var ly = top + lay.height + 18;
    legend().forEach(function (l) {
      var pt = PAINT[l.state];
      out.push('<rect x="' + x + '" y="' + (ly - 11) + '" width="22" height="14" rx="3"' + paintAttrs(pt, pal, "rect") + "/>");
      if (l.letter) out.push('<text x="' + (x + 11) + '" y="' + ly + '" font-size="10" font-weight="700" text-anchor="middle" fill="' + esc(pal.text) + '">' + esc(l.letter) + "</text>");
      out.push('<text x="' + (x + 28) + '" y="' + ly + '" font-size="11" fill="' + esc(pal.text) + '">' + esc(l.text) + "</text>");
      x += 40 + l.text.length * 6.5;
    });
    out.push("</svg>");
    return out.join("");
  }

  var api = { NODE_W: NW, NODE_H: NH, STATES: STATES, LIGHT: LIGHT, graph: graph, closure: closure, chain: chain, layout: layout,
    related: related, neighbor: neighbor, search: search, fitScale: fitScale, listRows: listRows, csvRows: csvRows,
    fileName: fileName, parseHash: parseHash, withHash: withHash, scene: scene, legend: legend, svgText: svgText,
    sectionShort: sectionShort };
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
    var d = D = { o: o, key: o.key, data: null, lay: null, sel: o.step || null, view: narrow ? "list" : "map", hideDone: null,
      s: 1, tx: 0, ty: 0, matches: [], mi: 0, gen: 0 };
    var dlg = d.dlg = el("dialog", "dm-dialog" + (narrow ? " dm-full" : ""));
    dlg.setAttribute("aria-labelledby", "dm-title");
    var wrap = el("div", "dm-wrap"); dlg.appendChild(wrap);
    var head = el("div", "dm-head"), h = el("h2", "dm-h", "Dependencies"); h.id = "dm-title"; head.appendChild(h);
    var bar = el("div", "dm-bar"), pick = el("select", "dm-pick"); pick.setAttribute("aria-label", "Program");
    (o.programs || []).forEach(function (p) { var op = el("option", null, p.label); op.value = p.key; pick.appendChild(op); });
    pick.value = o.key;
    var q = el("input", "dm-search"); q.type = "search"; q.placeholder = "Find a step (id or title)"; q.setAttribute("aria-label", "Find a step");
    var hdl = el("label", "dm-check"), hd = el("input"); hd.type = "checkbox"; hdl.appendChild(hd); hdl.appendChild(doc.createTextNode(" Hide done"));
    var bMap = btn("Map", "chip dm-vmap"), bList = btn("List", "chip dm-vlist");
    var zOut = btn("−", "chip dm-zout", "Zoom out"), zIn = btn("+", "chip dm-zin", "Zoom in"), zFit = btn("Fit", "chip dm-zfit", "Fit the map");
    var xSvg = btn("Export SVG", "chip dm-xsvg"), xCsv = btn("Export CSV", "chip dm-xcsv"), xClose = btn("✕", "chip dm-close", "Close the dependency map");
    [pick, q, hdl, bMap, bList, zOut, zIn, zFit, xSvg, xCsv].forEach(function (x) { bar.appendChild(x); });
    head.appendChild(bar); head.appendChild(xClose); wrap.appendChild(head);
    var leg = el("div", "dm-legend"); leg.setAttribute("aria-label", "Legend");
    legend().forEach(function (l) {
      var it = el("span", "dm-leg"), k = el("span", "dm-key dm-st-" + l.state, l.letter || " ");
      k.setAttribute("aria-hidden", "true"); it.appendChild(k); it.appendChild(doc.createTextNode(" " + l.text)); leg.appendChild(it);
    });
    var hl = el("span", "dm-leg"), hk = el("span", "dm-key dm-key-chain", " "); hk.setAttribute("aria-hidden", "true");
    hl.appendChild(hk); hl.appendChild(doc.createTextNode(" held up by a blocked or deferred step")); leg.appendChild(hl);
    wrap.appendChild(leg);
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
    d.parts = { pick: pick, q: q, hd: hd, bMap: bMap, bList: bList, msg: msg, port: port, sv: sv, gz: gz, list: list, info: info, zoom: [zOut, zIn, zFit] };

    pick.addEventListener("change", function () { d.key = pick.value; d.sel = null; d.hideDone = null; q.value = ""; load(); });
    hd.addEventListener("change", function () { d.hideDone = hd.checked; relayout(true); });
    bMap.addEventListener("click", function () { setView("map"); });
    bList.addEventListener("click", function () { setView("list"); });
    zIn.addEventListener("click", function () { zoomAt(1.25); });
    zOut.addEventListener("click", function () { zoomAt(1 / 1.25); });
    zFit.addEventListener("click", fit);
    xClose.addEventListener("click", close);
    xSvg.addEventListener("click", function () {
      if (!d.data) return;
      var full = layout(d.data, { hideDone: false });
      download(svgText(full, palette(), "Dependencies — " + (d.data.program || d.key)), "image/svg+xml", fileName(d.data.program || d.key, "svg"));
    });
    xCsv.addEventListener("click", function () {
      if (!d.data) return;
      var text = (o.csvText || function (rows) { return rows.map(function (r) { return r.join(","); }).join("\r\n"); })(csvRows(d.data));
      download(text, "text/csv;charset=utf-8", fileName(d.data.program || d.key, "csv"));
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
    load();
    return d;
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
    if (d.o.onHash) d.o.onHash(d.key, d.sel);
    Promise.resolve(d.o.load(d.key)).then(function (data) {
      if (D !== d || gen !== d.gen) return;
      d.data = data || { steps: [] };
      d.parts.msg.textContent = d.data.steps && d.data.steps.length ? "" : "This program has no steps.";
      relayout(false);
      if (d.sel && d.lay.byId[d.lay.nodeOf[d.sel] || ""]) select(d.lay.nodeOf[d.sel], true); else fit();
    }, function (e) {
      if (D !== d || gen !== d.gen) return;
      d.parts.msg.textContent = "Could not load the dependencies: " + ((e && e.message) || "error");
    });
  }
  function relayout(keepView) {
    var d = D; if (!d || !d.data) return;
    var n = (d.data.steps || []).length;
    if (d.hideDone === null) d.hideDone = n > 60;
    d.parts.hd.checked = d.hideDone;
    d.lay = layout(d.data, { hideDone: d.hideDone });
    if (d.sel && !d.lay.byId[d.sel]) d.sel = d.lay.nodeOf[d.sel] || null;
    d.matches = search(d.lay, d.parts.q.value);
    draw(); renderList(); renderInfo();
    if (!keepView) return;
    if (d.sel) centre(d.sel); else fit();
  }
  function sceneNow(d) {
    var mset = {}; d.matches.forEach(function (id) { mset[id] = 1; });
    var probs = function (n) { var p = !n.collapsed && n.problem && d.o.problem ? d.o.problem(n.id) : null; return p ? p.label + (p.reason ? ": " + p.reason : "") : ""; };
    return scene(d.lay, { selected: d.sel, matches: mset, problemText: probs });
  }
  function draw() { // a new layout: rebuild the SVG
    var d = D; if (!d || !d.lay) return;
    clear(d.parts.gz);
    sceneNow(d).forEach(function (it) { d.parts.gz.appendChild(build(it)); });
    d.drawn = d.lay;
    applyView();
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
  function select(id, centreIt) {
    var d = D; if (!d || !d.lay || !d.lay.byId[id]) return;
    d.sel = id; restyle(); renderInfo();
    if (centreIt) centre(id);
    var row = d.parts.list.querySelector('tr[data-id="' + (root.CSS && root.CSS.escape ? root.CSS.escape(id) : id) + '"]');
    if (row && d.view === "list") row.scrollIntoView({ block: "nearest" });
    if (d.o.onHash) d.o.onHash(d.key, d.lay.byId[id].collapsed ? null : id);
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
    var key = d.key, o = d.o;
    close();
    if (o.openStep) o.openStep(key, id);
  }
  function stepButton(id, text) {
    var b = btn(text || id, "linkish dm-link"); b.addEventListener("click", function () {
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
    var g = d.lay.g, h = el("div", "dm-info-head");
    h.appendChild(el("strong", null, n.id + " "));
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
    box.appendChild(line);
    var all = closure(g, n.id, "down"), direct = g.downs[n.id] || [], l2 = el("p", "dm-info-line");
    l2.appendChild(el("span", "muted", "Holds up: "));
    if (!all.length) l2.appendChild(doc.createTextNode("nothing"));
    direct.slice(0, 8).forEach(function (x, i) { if (i) l2.appendChild(doc.createTextNode(" ")); l2.appendChild(stepButton(x)); });
    if (direct.length > 8) l2.appendChild(doc.createTextNode(" +" + (direct.length - 8)));
    if (all.length) l2.appendChild(el("span", "muted", " (" + all.length + " in all)"));
    box.appendChild(l2);
    var ob = btn("Open step details", "chip dm-open-step"); ob.addEventListener("click", function () { openStep(n.id); });
    box.appendChild(ob);
  }
  function renderList() {
    var d = D; if (!d) return;
    var box = d.parts.list; clear(box);
    if (!d.data || d.view !== "list") return;
    var q = d.parts.q.value.trim().toLowerCase();
    var rows = listRows(d.data).filter(function (r) { return !q || r.id.toLowerCase().indexOf(q) >= 0 || r.title.toLowerCase().indexOf(q) >= 0; });
    if (d.hideDone) rows = rows.filter(function (r) { return r.state !== "done"; });
    var t = el("table", "dm-table"), cap = el("caption", "sr-only", "Steps of " + (d.data.program || d.key) + " in file order");
    t.appendChild(cap);
    var th = el("thead"), hr = el("tr");
    ["Step", "Title", "Topic", "State", "Depends on", "Holds up", "Problem"].forEach(function (x) { var c = el("th", null, x); c.scope = "col"; hr.appendChild(c); });
    th.appendChild(hr); t.appendChild(th);
    var tb = el("tbody");
    rows.forEach(function (r) {
      var tr = el("tr", r.id === d.sel ? "dm-row-sel" : null); tr.setAttribute("data-id", r.id);
      var c0 = el("td"), b = btn(r.id, "linkish dm-row-open"); b.setAttribute("aria-label", "Open step details of " + r.id);
      b.addEventListener("click", function () { if (d.lay && d.lay.byId[r.id]) openStep(r.id); else { var k = d.key, o = d.o; close(); if (o.openStep) o.openStep(k, r.id); } });
      c0.appendChild(b); tr.appendChild(c0);
      tr.appendChild(el("td", null, r.title)); tr.appendChild(el("td", "muted", r.section));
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
  api.current = function () { return D ? { key: D.key, step: D.sel, view: D.view, scale: D.s } : null; };
  return api;
});
