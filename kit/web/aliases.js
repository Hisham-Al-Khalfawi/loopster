"use strict";
/* Browser storage keys from before Loopster (RENAME.md §§ 5, 8): twin of `kit/engine/aliases.py` (its STORAGE
   table; `kit/web/tests/test_aliases.py` checks they match); drop at 5.0.
   names: old-file — this file names the old keys on purpose.
   Loaded first on every page (before tips.js and view.js read their settings): each localStorage and
   sessionStorage key with an old name is copied to its new name when that one is not set yet, then the old key is
   removed, so the move happens once and silently (no notice in the page). A key ending in "." is a prefix.
   Browser: window.LoopsterAliases {STORAGE, newName, migrate, migrateAll}; Node tests: module.exports. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else { root.LoopsterAliases = api; api.migrateAll(root); }
})(typeof window !== "undefined" ? window : this, function () {
  var STORAGE = {
    "loopweb.": "loopster.",
    "loop.warnings.seen": "loopster.warnings.seen",
    "loopWebAlerts": "loopster.alerts",
    "loopWebAlertFired": "loopster.alertfired",
    "loopWebToken": "loopster.token"
  };

  // The new name of an old key, or null when the key is not an old one.
  function newName(key) {
    var k = String(key);
    for (var old in STORAGE) {
      if (!Object.prototype.hasOwnProperty.call(STORAGE, old)) continue;
      if (old.charAt(old.length - 1) === ".") {
        if (k.length > old.length && k.slice(0, old.length) === old) return STORAGE[old] + k.slice(old.length);
      } else if (k === old) return STORAGE[old];
    }
    return null;
  }

  // Moves the old keys of one Storage; returns how many old keys it found. Never throws.
  function migrate(store) {
    var moved = 0;
    try {
      var olds = [];
      for (var i = 0; i < store.length; i++) {
        var k = store.key(i);
        if (k !== null && newName(k) !== null) olds.push(k);
      }
      olds.forEach(function (k) {
        var nk = newName(k);
        if (store.getItem(nk) === null) store.setItem(nk, store.getItem(k));
        store.removeItem(k);
        moved++;
      });
    } catch (e) { /* storage blocked or full: the page works with defaults */ }
    return moved;
  }

  function migrateAll(win) {
    var n = 0;
    ["localStorage", "sessionStorage"].forEach(function (name) {
      var s = null;
      try { s = win[name]; } catch (e) { s = null; }
      if (s) n += migrate(s);
    });
    return n;
  }

  return { STORAGE: STORAGE, newName: newName, migrate: migrate, migrateAll: migrateAll };
});
