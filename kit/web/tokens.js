/* Admin and scoped tokens on the page (FEATURES § 13.9). Plain script, no library, no build step.
   Browser: defines window.LoopTokens. Node tests: module.exports. Pure functions only (no DOM).
   app.js draws the Tokens panel and greys out what a scoped token cannot use. Tests: tests/tokens.test.mjs. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root && root.document) root.LoopTokens = api;
})(typeof window !== "undefined" ? window : this, function () {
  "use strict";
  var IMPLIES = { "hub.full": ["hub.actions"], "hub.actions": ["hub.view"] }; // permissions.IMPLIES
  var RISK_CLS = { "runs code": "risk-runs", "change": "risk-change", "view sensitive": "risk-view" };

  // [{group, items}] in catalogue order; admin-only permissions can never be granted, so they are not listed.
  function groupCatalogue(cat) {
    var out = [], at = {};
    (Array.isArray(cat) ? cat : []).forEach(function (e) {
      if (!e || !e.id || e.admin_only) return;
      var g = String(e.group || "Other");
      if (!(g in at)) { at[g] = out.length; out.push({ group: g, items: [] }); }
      out[at[g]].items.push(e);
    });
    return out;
  }
  function riskBadge(risk) {
    var r = String(risk || "");
    return { text: r, cls: RISK_CLS[r] || "risk-other" };
  }
  function settingsPerm(group) { // permissions.settings_perm_for_group
    var s = String(group || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
    return s ? "settings." + s : null;
  }
  function impliesOf(id, cat) {
    if (Array.isArray(cat)) {
      for (var i = 0; i < cat.length; i++) if (cat[i] && cat[i].id === id) return cat[i].implies || [];
    }
    return IMPLIES[id] || [];
  }
  // A principal from GET /api/token/me: {admin:true} or {admin:false, perms, platforms, hosts}. null (not yet
  // known) holds everything: the server checks every request anyway.
  function holds(me, perm, cat) {
    if (!me || me.admin) return true;
    var seen = {}, todo = (Array.isArray(me.perms) ? me.perms : []).slice();
    while (todo.length) {
      var p = todo.shift();
      if (seen[p]) continue;
      seen[p] = true;
      if (p === perm) return true;
      todo = todo.concat(impliesOf(p, cat));
    }
    return false;
  }
  function scopeOf(perm, cat) {
    if (Array.isArray(cat)) {
      for (var i = 0; i < cat.length; i++) if (cat[i] && cat[i].id === perm) return cat[i].scope || null;
    }
    return /^(hub)\./.test(perm) ? "host" : /^(policy|scheduler|sessions|cloud)\./.test(perm) ? "machine" : "platform";
  }
  // Why the token cannot use `perm` on project `pid` (null = it can, or nothing is known to check).
  function reason(me, perm, pid, cat) {
    if (!me || me.admin || !perm) return null;
    if (!holds(me, perm, cat)) return "needs permission " + perm;
    if (pid && scopeOf(perm, cat) === "platform" && me.platforms !== "*" &&
        (!Array.isArray(me.platforms) || me.platforms.indexOf(pid) < 0)) return "token not valid for this project";
    return null;
  }
  // The permission of one page control, from the maps of GET /api/permissions.
  function permFor(maps, what) {
    if (!what) return null;
    if (what.group) return settingsPerm(what.group);
    if (!maps) return null;
    var k = what.action ? ["action", what.action] : what.op ? ["control_op", what.op] : what.policy ? ["policy", what.policy]
      : what.chat ? ["chat", what.chat] : what.cloud ? ["cloud", what.cloud] : null;
    if (!k || !maps[k[0]]) return null;
    return Object.prototype.hasOwnProperty.call(maps[k[0]], k[1]) ? maps[k[0]][k[1]] : null;
  }
  function anySettings(me) {
    if (!me || me.admin) return true;
    return (Array.isArray(me.perms) ? me.perms : []).some(function (p) { return /^settings\./.test(p); });
  }
  function presetPerms(presets, name) {
    var p = presets && Object.prototype.hasOwnProperty.call(presets, name) ? presets[name] : null;
    return Array.isArray(p) ? p.slice() : [];
  }
  function listText(v, names, all, none, word) {
    if (v === "*") return all;
    if (!Array.isArray(v) || !v.length) return none;
    return word + " " + v.map(function (x) { return (names && names[x]) || x; }).join(", ");
  }
  function scopeText(t, names) {
    return listText(t && t.platforms, names, "all projects", "no project", "projects") + " · " +
      listText(t && t.hosts, null, "all hosts", "no host", "hosts");
  }
  function stateOf(t, nowSec) {
    if (t && t.state) return String(t.state);
    if (t && t.revoked) return "revoked";
    if (t && typeof t.expires === "number" && t.expires <= nowSec) return "expired";
    return "active";
  }
  // The Tokens panel form → {body} for POST /api/tokens, or {error} in words.
  // form: {label, perms[], platforms "*"|[ids], hosts "*"|[names], expiry "30"|"days"|"never", days}
  function createBody(f) {
    var label = String((f && f.label) || "").trim();
    if (!label) return { error: "Give the token a label." };
    var perms = (Array.isArray(f.perms) ? f.perms : []).filter(function (p, i, a) { return p && a.indexOf(p) === i; }).sort();
    if (!perms.length) return { error: "Pick at least one permission or a preset." };
    var plats = f.platforms === undefined ? "*" : f.platforms, hosts = f.hosts === undefined ? "*" : f.hosts;
    if (plats !== "*" && (!Array.isArray(plats) || !plats.length)) return { error: "Pick at least one project, or all projects." };
    if (hosts !== "*" && !Array.isArray(hosts)) hosts = "*";
    var days = 30;
    if (f.expiry === "never") days = null;
    else if (f.expiry === "days") {
      var n = Number(String(f.days || "").trim());
      if (!/^\d+$/.test(String(f.days || "").trim()) || n < 1 || n > 3650) return { error: "Expiry: a whole number of days from 1 to 3650." };
      days = n;
    }
    return { body: { action: "create", label: label, perms: perms, platforms: plats, hosts: hosts, expires_days: days } };
  }
  function tokenLink(origin, secret) {
    return String(origin || "").replace(/\/+$/, "") + "/#token=" + encodeURIComponent(String(secret || ""));
  }
  // A 403 body {error, permission} → the reason shown to the user (null when it is not a permission refusal).
  function permError(d) {
    if (!d || !d.permission) return null;
    return d.error ? String(d.error) : "needs permission " + d.permission;
  }

  return { groupCatalogue: groupCatalogue, riskBadge: riskBadge, settingsPerm: settingsPerm, holds: holds, reason: reason,
    permFor: permFor, anySettings: anySettings, presetPerms: presetPerms, scopeText: scopeText, stateOf: stateOf,
    createBody: createBody, tokenLink: tokenLink, permError: permError };
});
