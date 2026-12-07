/* Loopster web dashboard: step states and the parent roll-up (OWNER-UX § 6l, 4.5 S007). The JS twin of
   kit/engine/stepstate.py: done (steady green, even after several attempts), run (first attempt, blinking dark
   cyan), retry (2nd attempt or later, blinking yellow), halt (steady magenta: deferred, stuck, blocked, parked, a
   failed attempt with nothing running, or the step the runner is held on), todo (hollow, muted; "held: waits for …"
   when a blocked step holds it up). A parent takes halt > retry > run > done (only when all are done) > todo.
   Both are tested on kit/web/tests/stepstate_cases.json. Plus the shared blink clock (one 2 s cycle for every
   blinking mark). Plain script, pure helpers. Browser: window.LoopStepState. Node tests: module.exports. */
(function (root, factory) {
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.LoopStepState = api;
})(typeof window !== "undefined" ? window : null, function () {
  "use strict";
  var KEYS = ["done", "run", "retry", "halt", "todo"], PRECEDENCE = ["halt", "retry", "run"];
  var HALT_MARKS = [["stuck", "stuck"], ["blocked", "blocked"], ["parked", "work parked"], ["deferred", "deferred"],
    ["usage_wait", "usage-limit wait"], ["env_fault", "environment fault"], ["connection", "connection lost"],
    ["killed", "killed or crashed"], ["merge_conflict", "merge conflict"], ["diagnosing", "being diagnosed"]];
  var WAIT_MARKS = ["waiting", "waiting_blocked"];
  var CYCLE = 2000; // ms: 1 s down to 30 % and 1 s back up
  var LABEL = { done: "finished", run: "running", retry: "running again (retry)", halt: "halted", todo: "not started" };
  var ROLLUP_TEXT = { done: "all finished", run: "a sub-step runs", retry: "a sub-step runs again (retry)",
    halt: "a sub-step is halted", todo: "nothing running" };
  function int(v) {
    if (v === null || v === undefined || typeof v === "boolean") return 0;
    var n = parseInt(v, 10);
    return isFinite(n) ? n : 0;
  }
  function stepState(o) {
    o = o && typeof o === "object" ? o : {};
    var st = o.state, marks = (Array.isArray(o.marks) ? o.marks : []).filter(function (m) { return typeof m === "string"; });
    if (st === "done") return { key: "done", text: "finished" };
    var halts = HALT_MARKS.filter(function (h) { return marks.indexOf(h[0]) >= 0; }).map(function (h) { return h[1]; });
    if (st === "deferred" && marks.indexOf("deferred") < 0) halts.unshift("deferred");
    if (typeof o.held === "string" && o.held) halts.push(o.held);
    if (halts.length) return { key: "halt", text: "halted: " + halts.join(", ") };
    if (st === "running" || st === "finishing") {
      var n = int(o.attempt) || int(o.attempts);
      return { key: n >= 2 ? "retry" : "run", text: "running" + (n ? ", attempt " + n : "") };
    }
    if (WAIT_MARKS.some(function (m) { return marks.indexOf(m) >= 0; })) {
      var ids = (Array.isArray(o.waits_for) ? o.waits_for : []).filter(function (x) { return typeof x === "string"; });
      return { key: "todo", text: "held: waits for " + (ids.length ? ids.join(", ") : "blocked steps") };
    }
    var a = int(o.attempts);
    if (st === "pending" && a > 0) return { key: "halt", text: "halted: attempt " + a + " did not finish" };
    return { key: "todo", text: "not started" };
  }
  function rollup(keys) {
    keys = Array.isArray(keys) ? keys : [];
    for (var i = 0; i < PRECEDENCE.length; i++) if (keys.indexOf(PRECEDENCE[i]) >= 0) return PRECEDENCE[i];
    return keys.length && keys.every(function (k) { return k === "done"; }) ? "done" : "todo";
  }
  function treeRollup(steps, parents) { // {parent id: key} over every descendant at any depth
    var desc = {};
    Object.keys(steps || {}).forEach(function (sid) {
      var p = parents[sid], seen = {};
      while (p && !seen[p]) { seen[p] = true; (desc[p] = desc[p] || []).push(steps[sid]); p = parents[p]; }
    });
    var out = {};
    Object.keys(desc).forEach(function (p) { out[p] = rollup(desc[p]); });
    return out;
  }
  function blinks(key) { return key === "run" || key === "retry"; }
  function label(key) { return LABEL[key] || LABEL.todo; }
  function rollupText(key) { return ROLLUP_TEXT[key] || ROLLUP_TEXT.todo; }
  // The shared blink clock: an animation started at page time `ms` with this delay is on the same phase as every
  // other blinking mark (all run one CYCLE-long animation from the page's time origin).
  function blinkDelay(ms) {
    var d = Math.floor(Number(ms) || 0) % CYCLE;
    return d ? "-" + d + "ms" : "0ms";
  }
  return { KEYS: KEYS, PRECEDENCE: PRECEDENCE, CYCLE: CYCLE, stepState: stepState, rollup: rollup,
    treeRollup: treeRollup, blinks: blinks, label: label, rollupText: rollupText, blinkDelay: blinkDelay };
});
