/* Loopster web dashboard: browser alerts (4.1 S057): event types, detection from the log tail and between two
   snapshots, per-type switches (list, desktop pop-up, sound), quiet hours, urgent repeat and tones.
   Plain script, no library, no build step. Browser: window.LoopAlerts. Node tests: module.exports.
   Pure functions only (no DOM, no audio). Tests: tests/alerts.test.mjs. */
(function (root, factory) {
  var api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root && root.document) root.LoopAlerts = api;
})(typeof window !== "undefined" ? window : this, function () {
  "use strict";
  // [type, label, urgent, list on by default]. Type names follow kit/engine/notify.py EVENTS where one exists.
  // Pop-up and sound are off for every type until the owner turns them on.
  var TYPES = [
    ["step_done", "Step finished", false, false],
    ["program_done", "Phase finished", false, true],
    ["all_done", "All done", false, true],
    ["verify_failed", "Verify failed", true, true],
    ["merge_conflict", "Merge conflict", false, true],
    ["limit_fallback", "Limit fallback (another agent took over)", false, true],
    ["owner_queue", "Owner-queue line", false, true],
    ["stuck", "Step stuck or deferred", true, true],
    ["usage_wait", "Usage-limit wait", false, true],
    ["runner_stopped", "Runner stopped", true, true],
    ["hold", "Hold, guard, budget or window wait", false, true],
    ["over_time", "Step over k × expected time", false, true],
    ["env_fault", "Environment fault", true, true],
    ["owner_change", "Change by another actor", false, false],
    // FEATURES § 14.10 (kit 4.2): blocked steps and skip-ahead; a connection wait stays env_fault
    ["blocked", "Step blocked (set aside)", true, true],
    ["waiting_blocked", "Waiting on blocked steps", true, true],
    ["unblocked", "Blocked step back", false, true],
    ["skip_ahead", "Skipped ahead past a blocked step", false, false],
    // OWNER-UX § 6d.3 (4.7 S007): a step set aside until the owner acts, and the Claude Code sign-in ending soon
    ["owner_action", "Owner action needed", true, true],
    ["signin_expiring", "Claude Code sign-in expiring", true, true],
    // FEATURES § 18.3 (4.7 S018): the repeat guard found a step looping; a learned pitfall was written (off by default)
    ["looping", "Step repeating (repeat guard)", false, true],
    ["pitfall_learned", "Pitfall learned", false, false]];
  var URGENT = {};
  TYPES.forEach(function (t) { if (t[2]) URGENT[t[0]] = true; });
  var REPEAT_MIN = 1, REPEAT_MAX = 120, REPEAT_DEF = 5, VOL_DEF = 0.5;
  var HM_RE = /^([01]\d|2[0-3]):([0-5]\d)$/;

  function isUrgent(type) { return URGENT[type] === true; }
  function label(type) {
    for (var i = 0; i < TYPES.length; i++) if (TYPES[i][0] === type) return TYPES[i][1];
    return String(type || "").replace(/_/g, " ");
  }
  function hm(v, def) { return typeof v === "string" && HM_RE.test(v) ? v : def; }
  function minutes(v) { var m = HM_RE.exec(v); return m ? parseInt(m[1], 10) * 60 + parseInt(m[2], 10) : null; }

  // localStorage "loopster.alerts" → normalised settings. Version 1 kept a boolean per type (the list and,
  // with desktop on, the pop-up); it becomes {list: b, popup: b, sound: false}. Junk → defaults.
  function parseCfg(raw) {
    var c = null;
    try { c = typeof raw === "string" ? JSON.parse(raw) : raw; } catch (e) { c = null; }
    if (!c || typeof c !== "object" || Array.isArray(c)) c = {};
    var src = c.types && typeof c.types === "object" ? c.types : {}, types = {};
    TYPES.forEach(function (t) {
      var v = src[t[0]];
      if (typeof v === "boolean") types[t[0]] = { list: v, popup: v, sound: false };
      else if (v && typeof v === "object") types[t[0]] = { list: v.list === true, popup: v.popup === true, sound: v.sound === true };
      else types[t[0]] = { list: t[3], popup: false, sound: false };
    });
    var vol = typeof c.volume === "number" && isFinite(c.volume) ? Math.max(0, Math.min(1, c.volume)) : VOL_DEF;
    var q = c.quiet && typeof c.quiet === "object" ? c.quiet : {};
    var r = c.repeat && typeof c.repeat === "object" ? c.repeat : {};
    var mins = typeof r.mins === "number" && isFinite(r.mins) ? Math.round(r.mins) : REPEAT_DEF;
    return { v: 2, types: types, mute: c.mute === true, desktop: c.desktop === true, volume: vol,
      quiet: { on: q.on === true, from: hm(q.from, "22:00"), to: hm(q.to, "07:00") },
      repeat: { on: r.on === true, mins: Math.max(REPEAT_MIN, Math.min(REPEAT_MAX, mins)) } };
  }

  // Quiet hours at a minute of the day (0–1439, page time zone). from == to is an empty window.
  // Across midnight (22:00–07:00): from ≤ m or m < to.
  function inQuiet(q, minuteOfDay) {
    if (!q || q.on !== true) return false;
    var f = minutes(q.from), t = minutes(q.to), m = Math.floor(minuteOfDay);
    if (f === null || t === null || f === t || !(m >= 0 && m < 1440)) return false;
    return f < t ? m >= f && m < t : m >= f || m < t;
  }
  // Epoch seconds + the page's offset in minutes → minute of the day in that zone.
  function minuteOfDay(epochSecs, offsetMins) {
    var s = Math.floor(epochSecs + (offsetMins || 0) * 60);
    return Math.floor((((s % 86400) + 86400) % 86400) / 60);
  }

  // What one alert of `type` does: {list, popup, sound}. Mute and quiet hours silence pop-up and sound only;
  // a pop-up also needs desktop notifications on (the browser permission was granted on a click).
  function channels(cfg, type, quiet) {
    var s = cfg && cfg.types && cfg.types[type];
    if (!s) return { list: false, popup: false, sound: false };
    var loud = !cfg.mute && !quiet;
    return { list: s.list === true, popup: loud && cfg.desktop === true && s.popup === true, sound: loud && s.sound === true };
  }
  function anySound(cfg) {
    if (!cfg || !cfg.types) return false;
    for (var k in cfg.types) if (Object.prototype.hasOwnProperty.call(cfg.types, k) && cfg.types[k].sound) return true;
    return false;
  }

  // Repeat of an urgent alert: on, not acknowledged, and N minutes since it last sounded or popped up.
  function repeatDue(a, nowSecs, cfg) {
    if (!a || !cfg || !cfg.repeat || cfg.repeat.on !== true || !isUrgent(a.type) || a.ack) return false;
    if (typeof a.last !== "number") return false;
    return nowSecs - a.last >= cfg.repeat.mins * 60;
  }

  // A parsed loopster.log event (model.parse_log_line: {t, type, step, program, text}) → {type, step, text} or null.
  // MEMO (optional, one object per platform kept by the caller): "waiting on blocked" repeats at every check, so
  // with a memo it fires once per stretch; the stretch ends when work shows again (or a step comes back).
  var WAIT_END = { unblocked: 1, iteration_start: 1, step_done: 1, loop_start: 1, program_started: 1 };
  var TEXT_RE = [["verify_failed", /^verify failed: (\S+)/], ["merge_conflict", /^merge conflict: (\S+)/],
    ["limit_fallback", /^limit fallback: (\S+)/]];
  function logAlert(e, memo) {
    if (!e || typeof e !== "object") return null;
    var text = String(e.text || ""), step = e.step || null;
    if (memo && typeof memo === "object" && WAIT_END[e.type]) memo.waitingBlocked = false;
    switch (e.type) {
      case "blocked":
        return { type: /^blocked: \S+ — owner action: /.test(text) ? "owner_action" : "blocked", step: step, text: text };
      case "unblocked": case "skip_ahead": return { type: e.type, step: step, text: text };
      case "waiting_blocked":
        if (memo && typeof memo === "object") { if (memo.waitingBlocked) return null; memo.waitingBlocked = true; }
        return { type: "waiting_blocked", step: step, text: text };
      case "step_done": return { type: "step_done", step: step, text: "step " + (step || "?") + " finished" };
      case "program_archived": return { type: "program_done", step: e.program || null, text: "phase " + (e.program || "?") + " finished" };
      case "stuck": case "deferred": return { type: "stuck", step: step, text: text };
      case "usage_wait": return { type: "usage_wait", step: step, text: text };
      case "env_fault": return /probe passed/.test(text) ? null : { type: "env_fault", step: step, text: text };
      case "looping": { // the message names the step, the trigger and the shape or path, never a command line
        var lg = /^(?:repeat|loop) guard: \S+ (?:looping|repeating) \((.*)\)$/.exec(text), le = /^(?:repeat|loop) guard: \S+ ending the attempt \((\w+)\)/.exec(text);
        var what = lg ? lg[1] : le ? le[1] + "; the attempt ends" : "";
        return { type: "looping", step: step, text: "step " + (step || "?") + " repeating (repeat guard)" + (what ? ": " + what : "") };
      }
      case "pitfall_learned": {
        var pl = /^pitfall learned: \S+ — (.*?)(?: \(\d+ confirmations?:.*)?$/.exec(text);
        return { type: "pitfall_learned", step: null, text: "pitfall learned: " + (pl ? pl[1] : "") };
      }
      case "stop":
        if (/^No unchecked steps and no queued program/.test(text)) return { type: "all_done", step: e.program || null, text: "all steps and queued phases are done" };
        return { type: "runner_stopped", step: e.program || null, text: text };
    }
    if (/^sign-in expiring: /.test(text)) return { type: "signin_expiring", step: null, text: text };
    for (var i = 0; i < TEXT_RE.length; i++) {
      var m = TEXT_RE[i][1].exec(text);
      if (m) return { type: TEXT_RE[i][0], step: m[1].replace(/[.,;:]+$/, ""), text: text };
    }
    return null;
  }

  function runningIds(s) {
    var r = Array.isArray(s.running) && s.running.length ? s.running : s.current ? [s.current] : [];
    return r.map(function (c) { return c && c.id; }).filter(Boolean);
  }
  function n(v) { return typeof v === "number" && isFinite(v) ? v : null; }
  // Events between two snapshots of one platform: steps finished (done count rose; the steps that stopped
  // running), the phase changed (the earlier one finished), owner-queue lines added. [] without a previous one.
  function snapAlerts(prev, cur) {
    var out = [];
    if (!prev || !cur || typeof prev !== "object" || typeof cur !== "object") return out;
    var sameProg = prev.program === cur.program;
    if (sameProg && n(prev.steps_done) !== null && n(cur.steps_done) !== null && cur.steps_done > prev.steps_done) {
      var now = runningIds(cur), gone = runningIds(prev).filter(function (id) { return now.indexOf(id) < 0; });
      gone.slice(0, cur.steps_done - prev.steps_done).forEach(function (id) {
        out.push({ type: "step_done", step: id, text: "step " + id + " finished" });
      });
      if (!gone.length) out.push({ type: "step_done", step: null, text: (cur.steps_done - prev.steps_done) + " step(s) finished" });
    }
    if (prev.program && cur.program && !sameProg) {
      out.push({ type: "program_done", step: prev.program, text: "phase " + prev.program + " finished" });
    }
    var a = n(prev.owner_queue_lines), b = n(cur.owner_queue_lines);
    if (a !== null && b !== null && b > a) {
      out.push({ type: "owner_queue", step: "#" + b, text: (b - a) + " new owner-queue line" + (b - a === 1 ? "" : "s") });
    }
    return out;
  }

  // One tab sounds an alert: a map {key: ms} shared through localStorage; a key seen within ttl is taken.
  function claim(map, key, nowMs, ttlMs) {
    var out = {}, ok = true;
    if (map && typeof map === "object") {
      for (var k in map) {
        if (Object.prototype.hasOwnProperty.call(map, k) && typeof map[k] === "number" && nowMs - map[k] < ttlMs) out[k] = map[k];
      }
    }
    if (Object.prototype.hasOwnProperty.call(out, key)) ok = false;
    else out[key] = nowMs;
    return { ok: ok, map: out };
  }

  // Tones for the Web Audio API: [{f: Hz, d: seconds, w: oscillator type}]. Urgent: falling two-tone, three times.
  function tone(urgent) {
    if (urgent) return [{ f: 880, d: 0.16, w: "square" }, { f: 587, d: 0.16, w: "square" }, { f: 880, d: 0.16, w: "square" },
      { f: 587, d: 0.16, w: "square" }, { f: 880, d: 0.16, w: "square" }, { f: 587, d: 0.3, w: "square" }];
    return [{ f: 660, d: 0.12, w: "sine" }, { f: 990, d: 0.2, w: "sine" }];
  }

  // ---- the Notifications tab (OWNER-UX § 6k.4 5, 4.5 S009x) ----
  // Outside channels in the order of kit/engine/notify.py CHANNELS; per channel the prompts of
  // `loopster notify setup <channel>` (notify.py SETUP_FIELDS: [prompt, typed hidden]). Names only: secrets never
  // reach the page.
  var NOTIFY_CHANNELS = [
    ["ntfy", "ntfy", [["ntfy topic or URL", false], ["access token (optional)", true]]],
    ["telegram", "Telegram", [["bot token", true], ["chat id", false]]],
    ["email", "E-mail", [["SMTP host", false], ["port (587 STARTTLS, 465 TLS)", false], ["user", false], ["password", true],
      ["from address", false], ["to address", false]]],
    ["desktop", "Desktop", []],
    ["webhook", "Webhook", [["webhook URL (https)", false], ["HMAC secret (optional)", true]]]];
  function setupInfo(channel) { // {command, asks: [prompt], text: the line under the copy button}; null = unknown
    for (var i = 0; i < NOTIFY_CHANNELS.length; i++) {
      var c = NOTIFY_CHANNELS[i];
      if (c[0] !== channel) continue;
      var asks = c[2].map(function (a) { return a[0]; });
      var text = asks.length ? "Asks for: " + c[2].map(function (a) { return a[0] + (a[1] ? " (typed hidden)" : ""); }).join(", ") + "."
        : "Asks nothing: it turns on desktop notifications of the machine that runs Loopster.";
      return { command: "loopster notify setup " + channel, asks: asks, text: text };
    }
    return null;
  }
  function plural(n, one) { return n + " " + one + (n === 1 ? "" : "s"); }
  // "Browser alerts: on, 3 events with pop-ups · Outside messages: off". cfg = parseCfg output (null = defaults);
  // notify = the /api/notify answer, {error} when unavailable, null/undefined before it arrived.
  function notifyStatus(cfg, notify) {
    var c = cfg && cfg.types ? cfg : parseCfg(null), pop = 0, snd = 0, b;
    TYPES.forEach(function (t) { var s = c.types[t[0]] || {}; if (s.popup) pop++; if (s.sound) snd++; });
    if (c.mute) b = "muted (the list still fills)";
    else {
      var parts = [];
      if (pop) parts.push(plural(pop, "event") + " with pop-ups" + (c.desktop ? "" : " (desktop pop-ups off)"));
      if (snd) parts.push((pop ? snd : plural(snd, "event")) + " with sound");
      b = "on, " + (parts.length ? parts.join(", ") : "list only");
    }
    var o;
    if (!notify) o = "not known yet";
    else if (notify.error) o = "not available";
    else if (!notify.on) o = "off";
    else {
      var ch = notify.channels || {}, n = 0;
      NOTIFY_CHANNELS.forEach(function (x) { if (ch[x[0]] === "configured") n++; });
      o = "on, " + (n ? plural(n, "channel") + " configured" : "no channel configured");
    }
    return "Browser alerts: " + b + " · Outside messages: " + o;
  }

  return { TYPES: TYPES, isUrgent: isUrgent, NOTIFY_CHANNELS: NOTIFY_CHANNELS, setupInfo: setupInfo, notifyStatus: notifyStatus, label: label, parseCfg: parseCfg, inQuiet: inQuiet, minuteOfDay: minuteOfDay,
    channels: channels, anySound: anySound, repeatDue: repeatDue, logAlert: logAlert, snapAlerts: snapAlerts,
    claim: claim, tone: tone, REPEAT_MIN: REPEAT_MIN, REPEAT_MAX: REPEAT_MAX };
});
