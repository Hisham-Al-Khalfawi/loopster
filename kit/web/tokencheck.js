"use strict";
/* The write token's shape check: the one check every page uses before it stores a token
   (app.js, hub.js and sessions.js `tokenSet`, which every caller goes through: the #token= address, the lock fields,
   the hub's token entry, the cloud card, the rotate result). A browser can only send ISO-8859-1 header values, so a
   pasted `…` or a smart quote must never be stored: the page would show Unlocked and every write would fail in fetch.
   Accepted shapes are exactly the ones the server issues:
     admin  `secrets.token_urlsafe(32)` (kit/web/server.py)  → 43 characters of A-Z a-z 0-9 _ -
     scoped `lt1.t<8 hex>.<43 url-safe>` (kit/engine/tokens.py)
   Leading and trailing whitespace is trimmed first. Loaded on every page right after aliases.js (which moves an old
   token key to `loopster.token`), it drops a stored token that fails the check, so the page loads Locked.
   Never echo the checked text: not in a message, a log or the console.
   Browser: window.LoopsterTokenCheck {ADMIN_RE, SCOPED_RE, MSG, KEY, clean, valid, dropBad}; Node tests:
   module.exports. Tests: tests/tokencheck.test.mjs. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else {
    root.LoopsterTokenCheck = api;
    try { api.dropBad(root.sessionStorage); } catch (e) { /* no storage: nothing stored */ }
  }
})(typeof window !== "undefined" ? window : this, function () {
  var ADMIN_RE = /^[A-Za-z0-9_-]{43}$/;
  var SCOPED_RE = /^lt1\.t[0-9a-f]{8}\.[A-Za-z0-9_-]{43}$/;
  var MSG = "Not a token: it holds characters a token never has (paste only the part after #token=)";
  var KEY = "loopster.token";

  // The trimmed token when it has a shape the server issues, else null.
  function clean(v) {
    if (typeof v !== "string") return null;
    var t = v.trim();
    return ADMIN_RE.test(t) || SCOPED_RE.test(t) ? t : null;
  }
  function valid(v) { return clean(v) !== null; }
  // Remove a stored token that fails the check (a valid one stored with spaces is stored trimmed); true when one
  // was removed.
  function dropBad(storage) {
    if (!storage) return false;
    var t = storage.getItem(KEY);
    if (t === null || t === undefined) return false;
    var c = clean(t);
    if (c === t) return false;
    if (c !== null) { storage.setItem(KEY, c); return false; }
    storage.removeItem(KEY);
    return true;
  }
  return { ADMIN_RE: ADMIN_RE, SCOPED_RE: SCOPED_RE, MSG: MSG, KEY: KEY, clean: clean, valid: valid, dropBad: dropBad };
});
