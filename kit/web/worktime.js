/* Loopster web dashboard: work time (OWNER-UX § 6i, 4.5 S006). The JS twin of kit/engine/worktime.py: an atomic
   step's time = the sum of its attempts + the running attempt so far (now − its start), whole seconds per step so
   every sum is exact; a parent step = its own time + its sub-steps; a topic = the steps shown in it at the top
   level (a sub-step listed in another topic counts under its parent); a phase = its topics; the build = its
   phases. Waits are never work time. `wall` = the wall-clock span (union of attempt intervals) shown beside the
   work time when parallel steps overlap. Both are tested on kit/web/tests/worktime_cases.json.
   Plain script, pure helpers. Browser: window.LoopWorkTime (needs window.LoopNest). Node tests: module.exports. */
(function (root, factory) {
  var api = factory(typeof require === "function" && typeof module === "object" ? require("./nest.js") : null);
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.LoopWorkTime = api;
})(typeof window !== "undefined" ? window : null, function (nestMod) {
  "use strict";
  function N() { return nestMod || (typeof window !== "undefined" ? window.LoopNest : null); }
  function num(x) { return typeof x === "number" && isFinite(x) ? x : 0; }
  function stepSecs(finished, runStarted, now) {
    var s = Math.round(num(finished));
    if (runStarted && now !== undefined && now !== null) s += Math.max(0, Math.floor(now) - Math.floor(runStarted));
    return s;
  }
  // steps: [{id, topic, secs, run_started}] in file order → {steps: {id: own + sub-steps}, topics: [], program}
  function program(steps, now) {
    var ids = steps.map(function (s) { return s.id; }), par = N().parents(ids), kids = N().children(par);
    var own = {}, topic = {}, total = {}, order = [];
    steps.forEach(function (s) {
      if (Object.prototype.hasOwnProperty.call(own, s.id)) return;
      own[s.id] = stepSecs(s.secs, s.run_started, now); topic[s.id] = s.topic || 0; order.push(s.id);
    });
    function tot(id, seen) {
      if (Object.prototype.hasOwnProperty.call(total, id)) return total[id];
      seen = seen || {}; seen[id] = true;
      var t = own[id] || 0;
      (kids[id] || []).forEach(function (k) { if (!seen[k]) t += tot(k, seen); });
      total[id] = t;
      return t;
    }
    var n = 0, topics;
    order.forEach(function (id) { tot(id); n = Math.max(n, topic[id] + 1); });
    topics = []; for (var i = 0; i < n; i++) topics.push(0);
    order.forEach(function (id) { if (!par[id]) topics[topic[id]] += total[id]; });
    return { steps: total, topics: topics, program: topics.reduce(function (a, b) { return a + b; }, 0) };
  }
  function build(programSecs) { return (programSecs || []).reduce(function (a, b) { return a + (Math.floor(num(b))); }, 0); }
  // union length of [start, end or null (running → now)]
  function wall(spans, now) {
    var iv = [];
    (spans || []).forEach(function (sp) {
      if (!sp || !sp[0]) return;
      var a = Math.floor(sp[0]), b = sp.length > 1 && sp[1] ? sp[1] : now;
      if (b === undefined || b === null) return;
      b = Math.floor(b);
      if (b > a) iv.push([a, b]);
    });
    iv.sort(function (x, y) { return x[0] - y[0] || x[1] - y[1]; });
    var out = 0, ca = null, cb = null;
    iv.forEach(function (x) {
      if (cb === null || x[0] > cb) { if (cb !== null) out += cb - ca; ca = x[0]; cb = x[1]; }
      else if (x[1] > cb) cb = x[1];
    });
    if (cb !== null) out += cb - ca;
    return out;
  }
  // The wall-clock figure is shown only when it differs from the work time (parallel attempts overlapped).
  function wallText(work, w, fmt) { return w > 0 && w < work ? "wall " + fmt(w) : ""; }
  return { stepSecs: stepSecs, program: program, build: build, wall: wall, wallText: wallText };
});
