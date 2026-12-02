/* Loop dashboard Controls drawer helpers (docs/web/DRAWER.md § 2.3). Plain script, no library, no build step.
   Browser: defines window.LoopDrawer. Node tests: module.exports. Pure functions only (no DOM).
   Tests: tests/drawer.test.mjs. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root && root.document) root.LoopDrawer = api;
})(typeof window !== "undefined" ? window : this, function () {
  "use strict";
  var BREAK = 1200, W_DEF = 460;

  function drawerMode(viewportWidth) { return viewportWidth >= BREAK ? "docked" : "overlay"; }
  var W_MIN = 360, W_MAX = 720, KEEP = 480, PANEL_RE = /^[a-z][a-z0-9_-]{0,31}$/;

  // Stored width: 360–720, junk → 460. With a viewport: the docked cap (content keeps 480 px), never below 360.
  function clampWidth(w, viewport) {
    var n = typeof w === "string" && w.trim() !== "" ? Number(w) : w;
    n = typeof n === "number" && isFinite(n) ? Math.round(n) : W_DEF;
    n = Math.max(W_MIN, Math.min(W_MAX, n));
    if (typeof viewport === "number" && isFinite(viewport)) n = Math.max(W_MIN, Math.min(n, viewport - KEEP));
    return n;
  }
  // localStorage "loopweb.drawer" value → {open, w}; junk, missing or wrong types → closed 460.
  function parseState(raw) {
    var o = null;
    try { o = JSON.parse(raw); } catch (e) { o = null; }
    if (!o || typeof o !== "object" || Array.isArray(o)) return { open: false, w: W_DEF };
    return { open: o.open === true, w: typeof o.w === "number" ? clampWidth(o.w) : W_DEF };
  }
  function serializeState(s) {
    return JSON.stringify({ open: !!(s && s.open), w: clampWidth(s && s.w) });
  }
  function hashItems(hash) {
    var h = typeof hash === "string" ? hash.replace(/^#/, "") : "";
    return h ? h.split("&") : [];
  }
  // "#controls", "#controls=<panel>", "&"-joined with token=… in any order. Bad panel ids → drawer only.
  function parseHash(hash) {
    var items = hashItems(hash), r = { controls: false, panel: null };
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      if (it === "controls") r.controls = true;
      else if (it.indexOf("controls=") === 0) {
        r.controls = true;
        var p = it.slice(9);
        try { p = decodeURIComponent(p); } catch (e) { p = ""; }
        r.panel = PANEL_RE.test(p) ? p : null;
      }
    }
    return r;
  }
  // The hash without its controls item ("" when nothing is left), for history.replaceState on close.
  function stripControlsHash(hash) {
    var rest = hashItems(hash).filter(function (it) { return it !== "controls" && it.indexOf("controls=") !== 0; });
    return rest.length ? "#" + rest.join("&") : "";
  }
  // Top-bar badge (§ 2.7): every pending request plus failed or cancelled ones finished in the last 24 h.
  // A failed entry without a numeric `finished` (or no valid clock) is not counted.
  var DAY = 86400;
  function badgeCount(requests, nowEpoch) {
    var rq = requests && typeof requests === "object" ? requests : {};
    var pend = Array.isArray(rq.pending) ? rq.pending.length : 0, fail = 0;
    if (Array.isArray(rq.failed) && typeof nowEpoch === "number" && isFinite(nowEpoch)) {
      rq.failed.forEach(function (r) {
        var f = r && r.finished;
        if (typeof f === "number" && isFinite(f) && nowEpoch - f < DAY) fail++;
      });
    }
    return pend + fail;
  }
  // Settings forms (CONTROLS § 10.3): the catalogue keys one form shows, in catalogue order. MAX_ITERATIONS
  // stays out (a runner start option). The Worker form also holds the worker sandbox (FEATURES § 1, kit 4.0):
  // the Safety group's LOOP_SANDBOX* keys, which apply at attempt start like the worker keys.
  function formKeys(catalogue, group) {
    var cat = Array.isArray(catalogue) ? catalogue : [];
    return cat.filter(function (k) {
      if (!k || typeof k.key !== "string" || !k.key || k.key === "MAX_ITERATIONS") return false;
      if (k.group === group) return true;
      return group === "Worker" && k.group === "Safety" && k.key.indexOf("LOOP_SANDBOX") === 0;
    });
  }

  // Undo step dialog (FEATURES § 4.5, S034): the `controls.py undo-plan --json` answer → what the dialog shows
  // and whether it may submit. blocked = a hard refusal or nothing to revert; needsForce = warnings that only
  // --force overrides (the force checkbox appears).
  function undoView(plan) {
    var pl = plan && typeof plan === "object" && !Array.isArray(plan) ? plan : {};
    function list(a) { return Array.isArray(a) ? a : []; }
    function why(r) { return r && typeof r === "object" ? "(" + r.n + ") " + String(r.text || "") : String(r); }
    var commits = list(pl.commits).filter(function (c) { return c && typeof c.sha === "string"; }).map(function (c) {
      return { sha: c.sha.slice(0, 7), subject: String(c.subject || ""), files: list(c.files).map(String),
        loopFiles: list(c.loop_files).map(String) };
    });
    var refusals = list(pl.refusals).map(why), warnings = list(pl.warnings).map(why), files = list(pl.files).map(String);
    if (!commits.length && !refusals.length) refusals.push("no commit of this step to revert");
    var later = list(pl.later).filter(function (x) { return x && x.step; }).map(function (x) {
      return String(x.step) + ": " + list(x.files).join(", ");
    });
    return { step: String(pl.step || ""), program: String(pl.program || ""), commits: commits, files: files,
      inserted: list(pl.inserted).map(String), later: later, refusals: refusals, warnings: warnings,
      blocked: refusals.length > 0, needsForce: warnings.length > 0,
      summary: commits.length + " commit" + (commits.length === 1 ? "" : "s") + " reverted, newest first; " +
        (files.length ? files.length + " code file" + (files.length === 1 ? "" : "s") : "no code file") +
        " restored; the step is unticked and queued again" };
  }
  // The dialog's OK button: not blocked, --force ticked when needed, and the step id typed to confirm.
  function undoCanSubmit(view, force, typed) {
    if (!view || view.blocked) return false;
    if (view.needsForce && force !== true) return false;
    return typeof typed === "string" && typed.trim() === view.step && view.step !== "";
  }

  return { BREAK: BREAK, W_DEF: W_DEF, drawerMode: drawerMode, clampWidth: clampWidth, parseState: parseState,
    serializeState: serializeState, parseHash: parseHash, stripControlsHash: stripControlsHash,
    badgeCount: badgeCount, formKeys: formKeys, undoView: undoView, undoCanSubmit: undoCanSubmit, W_MIN: W_MIN, W_MAX: W_MAX };
});
