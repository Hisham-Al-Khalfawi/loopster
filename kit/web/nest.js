/* Loopster web dashboard: nested steps (OWNER-UX § 6h, 4.5 S004). The JS twin of kit/engine/nesting.py: a step's
   parent is the longest OTHER step id of the same program that is a proper prefix of its id, where the character
   after the prefix is a letter or the prefix itself ends in a letter (S028a, S028dx → S028; S013y1 → S013y;
   S0281 is top-level). Display only: execution order and dependencies do not change. Both are tested on
   kit/web/tests/nesting_cases.json. Also the tree's layout (children under their parents, a cross-topic child
   shown in its parent's topic), the parent's roll-up and the forced-open rule. Plain script, pure helpers.
   Browser: window.LoopNest. Node tests: module.exports. */
(function (root, factory) {
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.LoopNest = api;
})(typeof window !== "undefined" ? window : null, function () {
  "use strict";
  var SEP = " › ";
  function isLetter(c) { return !!c && c.toLowerCase() !== c.toUpperCase(); }
  function nests(prefix, id) {
    if (prefix.length >= id.length || id.slice(0, prefix.length) !== prefix) return false;
    return isLetter(id.charAt(prefix.length)) || isLetter(prefix.charAt(prefix.length - 1));
  }
  // {id: parent id or null} for every id of one program
  function parents(ids) {
    var have = {}, out = {};
    (ids || []).forEach(function (id) { have[id] = true; });
    (ids || []).forEach(function (id) {
      if (Object.prototype.hasOwnProperty.call(out, id)) return;
      out[id] = null;
      for (var n = id.length - 1; n > 0; n--) {
        var p = id.slice(0, n);
        if (have[p] === true && nests(p, id)) { out[id] = p; break; }
      }
    });
    return out;
  }
  function parentOf(id, ids) {
    var best = null;
    (ids || []).forEach(function (p) { if (p !== id && nests(p, id) && (best === null || p.length > best.length)) best = p; });
    return best;
  }
  function path(id, par) { // [root, …, id]
    var out = [id], seen = {}, p = par && par[id];
    seen[id] = true;
    while (p && !seen[p]) { out.unshift(p); seen[p] = true; p = par[p]; }
    return out;
  }
  function pathText(id, par) { return path(id, par).join(SEP); }
  function depth(id, par) { return path(id, par).length - 1; }
  function children(par) { // {parent: [children in file order]}
    var out = {};
    Object.keys(par || {}).forEach(function (id) { var p = par[id]; if (p) (out[p] = out[p] || []).push(id); });
    return out;
  }
  function descendants(id, kids) {
    var out = [];
    (kids[id] || []).forEach(function (c) { out.push(c); out = out.concat(descendants(c, kids)); });
    return out;
  }
  // The tree's layout of one program. items: [{id, topic}] in file order (topic = index of its topic).
  // Returns one list per topic index: [{id, depth, parent, home, hasKids}] — each step once, in the topic of its
  // top-most ancestor, children right after their parent (file order); `home` = its own topic when it is shown
  // elsewhere (a cross-topic child), else null.
  function layout(items) {
    var ids = items.map(function (x) { return x.id; }), par = parents(ids), kids = children(par), topic = {}, out = {};
    items.forEach(function (x) { if (!Object.prototype.hasOwnProperty.call(topic, x.id)) topic[x.id] = x.topic; });
    function walk(id, d, shownIn, list, seen) {
      if (seen[id]) return;
      seen[id] = true;
      list.push({ id: id, depth: d, parent: par[id], home: topic[id] !== shownIn ? topic[id] : null, hasKids: !!(kids[id] && kids[id].length) });
      (kids[id] || []).forEach(function (c) { walk(c, d + 1, shownIn, list, seen); });
    }
    var seen = {};
    items.forEach(function (x) {
      if (par[x.id] || seen[x.id]) return;
      var t = topic[x.id], list = out[t] = out[t] || [];
      walk(x.id, 0, t, list, seen);
    });
    return out;
  }
  // Re-roots a filtered list: a row whose parent is not shown moves up to the nearest shown ancestor's depth + 1
  // (or the top level). rows: layout rows in display order; keep(id) → shown.
  function prune(rows, keep, par) {
    var shown = {}, d = {}, out = [];
    rows.forEach(function (r) {
      if (!keep(r.id)) return;
      var a = r.parent;
      while (a && !shown[a]) a = par[a];
      d[r.id] = a ? d[a] + 1 : 0;
      shown[r.id] = true;
      out.push({ id: r.id, depth: d[r.id], parent: a || null, home: r.home, hasKids: false });
    });
    out.forEach(function (r) { if (r.parent) out.forEach(function (q) { if (q.id === r.parent) q.hasKids = true; }); });
    return out;
  }
  var RUN = { running: 1, finishing: 1 };
  var WAIT = { waiting: 1, blocked: 1, parked: 1, gate: 1, env_fault: 1, stuck: 1 };
  // A parent's roll-up from its descendants: [{state, marks}] (marks: problem kinds, e.g. waiting, parked).
  // → {n, done, running, waiting, deferred, text} ("3/5 sub-steps done", plus "a sub-step runs" / "waits").
  function rollup(desc) {
    var r = { n: 0, done: 0, running: 0, waiting: 0, deferred: 0 };
    (desc || []).forEach(function (x) {
      r.n++;
      if (x.state === "done") r.done++;
      else if (RUN[x.state]) r.running++;
      else if (x.state === "deferred") r.deferred++;
      if ((x.marks || []).some(function (m) { return WAIT[m]; })) r.waiting++;
    });
    var t = r.done + "/" + r.n + " sub-step" + (r.n === 1 ? "" : "s") + " done";
    if (r.running) t += " · ▶ " + (r.running === 1 ? "a sub-step runs" : r.running + " sub-steps run");
    if (r.waiting) t += " · ⏸ " + (r.waiting === 1 ? "a sub-step waits" : r.waiting + " sub-steps wait");
    if (r.deferred) t += " · ⚠ " + r.deferred + " deferred";
    r.text = t;
    return r;
  }
  // A running or waiting descendant forces its parent open (a collapsed choice is kept for later).
  function forcedOpen(desc) { var r = rollup(desc); return r.running + r.waiting > 0; }
  // "runs in T4": the label of a cross-topic child (topic name → its "T<n>" id, else the name).
  function runsIn(name) {
    var m = /^(T\d{1,3}[a-z]?)\b/.exec(String(name || ""));
    return "runs in " + (m ? m[1] : String(name || "another topic"));
  }
  return { SEP: SEP, nests: nests, parents: parents, parentOf: parentOf, path: path, pathText: pathText, depth: depth,
    children: children, descendants: descendants, layout: layout, prune: prune, rollup: rollup, forcedOpen: forcedOpen,
    runsIn: runsIn };
});
