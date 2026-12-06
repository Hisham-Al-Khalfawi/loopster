"use strict";
/* Stale-page watchdog (4.1 S058), shared by the dashboard (app.js) and the hub page (hub.js).
   A half-open connection (an SSH tunnel dropped, a laptop that slept, a network change) never closes the
   EventSource, so the page used to stay "live" with frozen data. The server now sends a named `ping` event
   every 15 s; this watchdog counts the time since the last event of any kind:
   - no event for LOST_AFTER s → state "lost", the caller's onLost() closes and reconnects (once per LOST_AFTER s),
     and view().banner says how old the data is ("Data not updated for 1 min 05 s — last update 14:05. Reconnecting…");
   - the next snapshot clears it;
   - a ping carries {t: server time, checked: the server's last finished status check}: when the data was last
     confirmed is now − (t − checked), so the server's clock never matters; older than STALE_AFTER s → "stale"
     (amber: pings arrive but the server-side status read is stuck).
   The caller ticks it every second. Plain script, no library; browser: window.LoopStale, Node tests: module.exports. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.LoopStale = api;
})(typeof window !== "undefined" ? window : this, function () {
  var LOST_AFTER = 40, STALE_AFTER = 60;

  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function fmtAge(secs) {
    if (typeof secs !== "number" || !isFinite(secs)) return "–";
    var s = Math.max(0, Math.floor(secs));
    if (s < 60) return s + " s";
    if (s < 3600) return Math.floor(s / 60) + " min " + pad(s % 60) + " s";
    return Math.floor(s / 3600) + " h " + pad(Math.floor(s % 3600 / 60)) + " min";
  }
  function updatedText(age) {
    return typeof age === "number" && isFinite(age) ? "updated " + fmtAge(age) + " ago" : "not updated yet";
  }
  function finite(v) { return typeof v === "number" && isFinite(v); }

  function create(opts) {
    opts = opts || {};
    var now = opts.now || function () { return Date.now(); };
    var lostMs = (opts.lostAfter || LOST_AFTER) * 1000, staleMs = (opts.staleAfter || STALE_AFTER) * 1000;
    var w = { lost: false, deadline: null, freshAt: null }; // ms, client clock

    function fresh(t) { if (w.freshAt === null || t > w.freshAt) w.freshAt = t; }
    w.arm = function () { w.deadline = now() + lostMs; }; // a new connection: LOST_AFTER s for its first event
    function touch() { w.deadline = now() + lostMs; }
    w.alive = touch; // an answer without data (an HTTP error): the connection works, the data is no fresher
    w.event = function () { touch(); fresh(now()); }; // log, tree, controls…: the server's watcher made it just now
    w.ping = function (d) {
      touch();
      if (d && typeof d === "object" && finite(d.t) && finite(d.checked)) fresh(now() - Math.max(0, d.t - d.checked) * 1000);
    };
    w.snapshot = function () { touch(); w.lost = false; fresh(now()); };
    w.lose = function () { w.lost = true; }; // the stream closed: the caller reconnects itself
    w.tick = function () {
      var t = now();
      if (w.deadline === null || t < w.deadline) return false;
      w.deadline = t + lostMs;
      w.lost = true;
      if (opts.onLost) opts.onLost();
      return true;
    };
    w.view = function () {
      var t = now(), age = w.freshAt === null ? null : Math.max(0, (t - w.freshAt) / 1000), banner = null;
      if (w.lost) {
        banner = age === null ? "No data received yet. Reconnecting…" :
          "Data not updated for " + fmtAge(age) + " — last update " +
          (opts.fmtTime ? opts.fmtTime(w.freshAt / 1000) : new Date(w.freshAt).toISOString()) + ". Reconnecting…";
      }
      return { state: w.lost ? "lost" : (age !== null && age * 1000 > staleMs ? "stale" : "live"), age: age, banner: banner };
    };
    return w;
  }

  return { create: create, fmtAge: fmtAge, updatedText: updatedText, LOST_AFTER: LOST_AFTER, STALE_AFTER: STALE_AFTER };
});
