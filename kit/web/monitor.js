"use strict";
/* Project monitoring on the page (OWNER-UX § 6c.2 D, 4.4 S022). The server keeps the off-list (POST /api/monitor,
   permission view.monitor) and lists an unmonitored project as {id, name, monitored: false}; the page keeps such a
   row in its project lists, greyed with "monitoring off", sends no request naming it, and shows the "Monitoring is
   off" panel when it is selected. This file holds the pure rules (which request is refused, what the switch may do,
   the texts) and the switch itself; app.js (picker, Projects section, off panel) and hub.js (this machine's card)
   use it. Browser: window.LoopMonitor; Node tests: module.exports. Text only (textContent), no inline style (CSP). */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.LoopMonitor = api;
})(typeof window !== "undefined" ? window : this, function () {
  var PERM = "view.monitor";
  // The switch's ⓘ record (the § 6c.2 D effect, default on, the alerts caution).
  var TIP = {
    id: "monitor", title: "Monitor",
    lines: ["Monitor: whether this dashboard reads this project's loop. It is on by default.",
      "Off: this dashboard stops reading the project. It stays listed, greyed, with no live status, logs or charts, and it leaves the logo and the totals across projects.",
      "Loopster keeps running the project's loop and recording its progress; its own notifications still go out.",
      "Caution: browser alerts for this project stop while monitoring is off.",
      "Turn it on again to see everything recorded meanwhile."]
  };
  var OFF_TEXT = "Loopster keeps running this project's loop and recording its progress. " +
    "This dashboard does not read it until you turn monitoring on.";

  function rowOf(rows, pid) {
    var list = Array.isArray(rows) ? rows : [];
    for (var i = 0; i < list.length; i++) if (list[i] && list[i].id === pid) return list[i];
    return null;
  }
  function isOff(rows, pid) { var r = rowOf(rows, pid); return !!r && r.monitored === false; }
  function offIds(rows) {
    return (Array.isArray(rows) ? rows : []).filter(function (r) { return r && r.id && r.monitored === false; })
      .map(function (r) { return r.id; });
  }
  function monitoredRows(rows) { // the rows that count for totals, logo and charts across projects
    return (Array.isArray(rows) ? rows : []).filter(function (r) { return r && r.monitored !== false; });
  }
  // The project a request names: its `p` query parameter (null when none).
  function pidOf(path) {
    var q = String(path || "").split("#")[0], i = q.indexOf("?");
    if (i < 0) return null;
    var parts = q.slice(i + 1).split("&");
    for (var j = 0; j < parts.length; j++) {
      var kv = parts[j].split("=");
      if (kv[0] === "p" && kv.length > 1) { try { return decodeURIComponent(kv[1]); } catch (e) { return kv[1]; } }
    }
    return null;
  }
  // A request the page must not send: it names an unmonitored project. POST /api/monitor (turning it on) is the
  // only route that may name one.
  function blocked(path, rows) {
    if (/^\/api\/monitor(?:[?#]|$)/.test(String(path || ""))) return false;
    var p = pidOf(path);
    return !!p && isOff(rows, p);
  }
  // A server answer saying another viewer turned monitoring off (409 {"error": "monitoring off", monitored: false}).
  function offAnswer(status, body) {
    return status === 409 && !!body && (body.monitored === false || body.error === "monitoring off");
  }
  // The project picker's option text.
  function label(p) {
    if (!p) return "";
    var name = p.name || p.id || "";
    if (p.monitored === false) return "○ " + name + " — monitoring off";
    return (p.runner_active ? "● " : "○ ") + name + (p.program ? " — " + p.program : "");
  }
  // What the switch may do: o = {readOnly, token: bool, why: a scoped token's reason or null}.
  // Read-only server: hidden. No token: disabled. A token without view.monitor (or not for this project): disabled.
  function switchState(o) {
    o = o || {};
    if (o.readOnly) return { hidden: true, disabled: true, why: "The server is read-only" };
    if (!o.token) return { hidden: false, disabled: true, why: "Unlock with a token that holds " + PERM + " to change monitoring" };
    if (o.why) return { hidden: false, disabled: true, why: String(o.why) };
    return { hidden: false, disabled: false, why: null };
  }
  function switchTitle(on, name, st) {
    var t = "Monitoring of " + (name || "this project") + " is " + (on ? "on" : "off") + ". ";
    t += st && st.disabled ? "Disabled: " + st.why + "." : (on ? "Click to turn it off." : "Click to turn it on.");
    return t + " " + TIP.lines.slice(1).join(" ");
  }
  function offPanel(name) {
    return { title: "Monitoring is off for " + (name || "this project"), text: OFF_TEXT, button: "Turn monitoring on" };
  }
  // The switch: role="switch" with aria-checked. o = {on, name, state: switchState(…), onToggle(wantOn)}.
  function makeSwitch(doc, o) {
    var st = o.state || switchState({}), b = doc.createElement("button");
    b.type = "button"; b.className = "mon-switch" + (o.on ? " on" : "");
    b.setAttribute("role", "switch"); b.setAttribute("aria-checked", o.on ? "true" : "false");
    b.setAttribute("aria-label", "Monitor " + (o.name || "this project"));
    b.title = switchTitle(!!o.on, o.name, st);
    var knob = doc.createElement("span"); knob.className = "mon-knob"; knob.setAttribute("aria-hidden", "true");
    b.appendChild(knob); b.appendChild(doc.createTextNode(o.on ? "Monitor" : "Monitor off"));
    if (st.hidden) b.hidden = true;
    if (st.disabled) b.disabled = true;
    b.addEventListener("click", function (ev) {
      if (ev && ev.stopPropagation) ev.stopPropagation();
      if (!b.disabled && typeof o.onToggle === "function") o.onToggle(!o.on);
    });
    return b;
  }
  // POST /api/monitor {p, on} with the write token → {status, ok, data}.
  function request(fetchFn, token, pid, on) {
    var h = { "Content-Type": "application/json", "Accept": "application/json" };
    if (token) h["X-Loop-Token"] = token;
    return fetchFn("/api/monitor", { method: "POST", headers: h, body: JSON.stringify({ p: pid, on: !!on }), credentials: "same-origin" })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (d) {
          return { status: r.status, ok: r.ok && !(d && d.ok === false), data: d || {} };
        });
      }, function (e) { return { status: 0, ok: false, data: { ok: false, error: (e && e.message) || "network error" } }; });
  }
  function errorText(res) {
    var d = (res && res.data) || {};
    if (res && res.status === 403 && d.permission) return "Needs permission " + d.permission;
    if (res && res.status === 401) return "Unlock with a token to change monitoring";
    return "Monitoring not changed: " + (d.error || ("HTTP " + ((res && res.status) || 0)));
  }

  return { PERM: PERM, TIP: TIP, OFF_TEXT: OFF_TEXT, rowOf: rowOf, isOff: isOff, offIds: offIds,
    monitoredRows: monitoredRows, pidOf: pidOf, blocked: blocked, offAnswer: offAnswer, label: label,
    switchState: switchState, switchTitle: switchTitle, offPanel: offPanel, makeSwitch: makeSwitch,
    request: request, errorText: errorText };
});
