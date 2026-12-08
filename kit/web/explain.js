/* Loopster web dashboard: chart explanations (OWNER-UX § 4, 4.4 S003). Plain script, no library, no build step.
   Every chart of the Charts panel has a one-line caption, a "How to read" disclosure and a "Right now"
   sentence computed from the data on screen. The texts live in one table, CHART_TEXT, keyed by the chart's
   slot in LoopCharts.CHART_GROUPS ("pg", "det-<id>", "ov-<id>"): {caption, howToRead: [lines],
   rightNow(view, data) → sentence}. `view` = {project, scope: {level, name}, zoom: [from, to] | null,
   series: [visible series names] | null, tz (minutes east of UTC), clock "24"|"12", level "off"|"short"|"full",
   hidden: [chips that are off], now (epoch seconds)}. rightNow is pure (no DOM, no clock: `now` comes in view).
   Browser: defines window.LoopExplain; attach(card, slot, get) renders into a chartCard and follows the View
   menu's Explanations setting (`loopster:view`). Node tests: module.exports.
   CSP rules: textContent only, no innerHTML, no style attribute. */
(function (root, factory) {
  var api = factory(root);
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root && root.document) root.LoopExplain = api;
})(typeof window !== "undefined" ? window : this, function (root) {
  "use strict";
  var LEVELS = ["off", "short", "full"], DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  var CHIP_NAMES = { time: "Time", tokens: "Tokens", models: "Models", quality: "Quality", trial: "Trial" };

  // ---------- small pure formatters ----------
  function num(v) { return typeof v === "number" && isFinite(v); }
  function p2(n) { return (n < 10 ? "0" : "") + n; }
  function level(v) { return LEVELS.indexOf(v) >= 0 ? v : "short"; }
  function tzName(min) {
    min = +min || 0;
    if (!min) return "UTC";
    var a = Math.abs(min), h = Math.floor(a / 60), m = a % 60;
    return "GMT" + (min < 0 ? "−" : "+") + h + (m ? ":" + p2(m) : "");
  }
  function hm(h, m, clock) {
    if (String(clock) === "12") return ((h % 12) || 12) + ":" + p2(m) + " " + (h < 12 ? "AM" : "PM");
    return p2(h) + ":" + p2(m);
  }
  function when(t, view) { // "14:05" today, "Mon 14:05" another day (in the view's zone and clock)
    if (!num(t)) return "–";
    view = view || {};
    var off = (+view.tz || 0) * 60, d = new Date((t + off) * 1000), n = new Date(((num(view.now) ? view.now : t) + off) * 1000);
    var s = hm(d.getUTCHours(), d.getUTCMinutes(), view.clock);
    return d.getUTCFullYear() === n.getUTCFullYear() && d.getUTCMonth() === n.getUTCMonth() && d.getUTCDate() === n.getUTCDate() ? s : DAYS[d.getUTCDay()] + " " + s;
  }
  function dur(s) {
    if (!num(s) || s < 0) return "–";
    if (s < 60) return Math.round(s) + "s";
    var m = Math.round(s / 60);
    if (m < 60) return m + "m";
    var h = Math.floor(m / 60);
    if (h < 48) return h + "h" + (m % 60 ? " " + (m % 60) + "m" : "");
    return Math.floor(h / 24) + "d" + (h % 24 ? " " + (h % 24) + "h" : "");
  }
  function ratio(v) { return num(v) ? v.toFixed(2) + "×" : "–"; }
  function pct(f) { return num(f) ? Math.round(100 * f) + " %" : "–"; }
  function tokens(v) {
    if (!num(v)) return "–";
    var a = Math.abs(v);
    return a >= 1e9 ? (v / 1e9).toFixed(1) + "B" : a >= 1e6 ? (v / 1e6).toFixed(1) + "M" : a >= 1e3 ? Math.round(v / 1e3) + "k" : String(Math.round(v));
  }
  function money(v) { return !num(v) ? "–" : "$" + (Math.abs(v) < 100 ? v.toFixed(2) : Math.round(v).toLocaleString("en-US")); }
  function rung(r) { var s = String(r || "unknown"), i = s.lastIndexOf("-"); return i > 0 ? s.slice(0, i) + " · " + s.slice(i + 1) : s; }
  function paceWord(v) { return !num(v) ? "" : v >= 1.05 ? "faster than expected" : v > 0.95 ? "on pace" : "slower than expected"; }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : many || one + "s"); }
  var WAIT_WORDS = { usage_wait: "usage limit", env_fault: "environment fault", stopped: "runner stopped", hold: "owner hold",
    window: "outside the run window", slot: "waiting for a slot", guard: "guard", blocked: "waiting on blocked steps" };
  function agentOf(r) { var s = String(r || ""), c = s.indexOf(":"); return c > 0 ? s.slice(0, c) : "claude"; } // charts.js rungAgent
  function inZoom(t, view) { var z = view && view.zoom; return !z || (t >= z[0] && t <= z[1]); }

  // ---------- the view in words ----------
  function scopeText(view) {
    var s = (view && view.scope) || {}, lv = s.level || "build";
    return lv === "build" || lv === "project" ? (lv === "project" ? "all projects" : "the whole build") : (lv + (s.name ? " " + s.name : ""));
  }
  function hiddenText(view, uses) { // "tokens hidden — turn on the Tokens view to compare"
    var off = (view && view.hidden) || [];
    return (uses || []).filter(function (c) { return off.indexOf(c) >= 0; }).map(function (c) {
      return c + " hidden — turn on the " + (CHIP_NAMES[c] || c) + " view to compare";
    });
  }
  function context(view, uses) { // one line naming project, scope, zoom, zone and clock, and what is hidden
    view = view || {};
    var parts = [];
    if (view.project) parts.push(view.project);
    parts.push(scopeText(view));
    if (view.zoom && num(view.zoom[0]) && num(view.zoom[1])) parts.push("zoomed to " + when(view.zoom[0], view) + "–" + when(view.zoom[1], view));
    parts.push("times in " + tzName(view.tz) + ", " + (String(view.clock) === "12" ? "12 h" : "24 h") + " clock");
    return parts.concat(hiddenText(view, uses)).join(" · ");
  }

  // ---------- the texts (one entry per chart slot, plus "timeline" and "activity") ----------
  var CHART_TEXT = {
    "pg": {
      caption: "How far each project, phase, topic or step has got over time, with the projected finish.",
      howToRead: [
        "Across: time in your time zone. Up: the unit chosen above (% of steps, % of expected time, or steps done).",
        "One line per series; the dashed part runs from now to the projected finish, the shaded triangle is its early–late band.",
        "Grey bands are waits (usage limits, environment faults, stops); hover for the step under the pointer.",
        "Drag across the chart to zoom, double-click to reset. Good: lines climbing steadily, finishes close together."
      ],
      rightNow: function (view, data) {
        var all = (data && data.series) || [];
        if (!all.length) return "No timed steps in " + scopeText(view) + " yet, so there is no line to draw.";
        var shown = view && view.series ? all.filter(function (s) { return view.series.indexOf(s.name) >= 0; }) : all;
        if (!shown.length) return "Every series is hidden: turn one on in the legend to see its line.";
        var lead = null, fin = null;
        shown.forEach(function (s) {
          if (num(s.last) && (!lead || s.last > lead.last)) lead = s;
          if (num(s.finish) && (!fin || s.finish > fin.finish)) fin = s;
        });
        var out = (shown.length < all.length ? "Showing " + shown.length + " of " + all.length + " series. " : "") +
          (lead ? lead.name + " is furthest at " + (data.fmt ? data.fmt(lead.last) : lead.last) : "No series has a value yet");
        if (view && view.zoom) out += " in the zoomed range";
        out += fin ? "; the last projected finish is " + fin.name + " at " + when(fin.finish, view) + "." : "; no projection yet.";
        return out;
      }
    },
    "ov-burndown": {
      caption: "Steps still left in the build over time, with a dashed projection to zero.",
      howToRead: [
        "Across: time; up: steps not yet done. The line drops by one for each finished step.",
        "A jump up means steps were added. The dashed line runs from now to the projected finish.",
        "Good: a steady fall that keeps close to the dashed line."
      ],
      rightNow: function (view, data) {
        data = data || {};
        if (!num(data.total) || !data.total) return "No finished steps in " + scopeText(view) + " yet.";
        var done = num(data.done) ? data.done : 0;
        return (data.total - done) + " of " + plural(data.total, "step") + " left" +
          (num(data.finish) ? "; at the current pace the last one finishes " + when(data.finish, view) : done >= data.total ? "; nothing left" : "; no projection yet") + ".";
      }
    },
    "ov-burnup": {
      caption: "Steps done and expected time done, as a share of the build written so far.",
      howToRead: [
        "Across: time; up: % of the build. Solid line: steps done; dashed line: expected time done.",
        "100 % is the build as written today, so adding steps lowers both lines.",
        "Expected time above steps means the long steps are done first. Dashed ends are projections; grey bands are waits."
      ],
      rightNow: function (view, data) {
        data = data || {};
        if (!num(data.steps) && !num(data.time)) return "No finished steps in " + scopeText(view) + " yet.";
        var s = num(data.steps) ? data.steps : 0, t = num(data.time) ? data.time : null;
        return Math.round(s) + " % of the steps done" + (t !== null ? " and " + Math.round(t) + " % of the expected time" : "") +
          (num(data.total) ? " (" + plural(data.total, "step") + " written so far)" : "") + ".";
      }
    },
    "ov-completion": {
      caption: "Steps done, left and deferred in each phase of the build; the active phase first.",
      howToRead: [
        "One bar per phase: done (first colour), left (second colour) and deferred (grey) steps.",
        "▶ marks the phase that is running. A phase is complete when its bar has no left or deferred part."
      ],
      rightNow: function (view, data) {
        var rows = (data && data.rows) || [];
        if (!rows.length) return "No phases in " + scopeText(view) + ".";
        var full = rows.filter(function (r) { return !r.left && !r.deferred; }).length, act = rows.filter(function (r) { return r.state === "active"; })[0];
        var def = rows.reduce(function (a, r) { return a + (r.deferred || 0); }, 0);
        return full + " of " + plural(rows.length, "phase") + " complete" + (act ? "; " + act.slug + " is running with " + plural(act.left || 0, "step") + " left" : "") +
          (def ? "; " + plural(def, "step") + " deferred" : "") + ".";
      }
    },
    "det-done": {
      caption: "Each done step's actual time against its expected time, and how step durations spread per model · effort.",
      howToRead: [
        "Scatter: across = expected time, up = actual time, both on log scales; one mark per done step, shaped and coloured by rung.",
        "Points above the diagonal took longer than expected, points below were faster. Click a point to open its step.",
        "Histogram: steps per duration bin in minutes, one colour per rung. Good: most points near or below the diagonal."
      ],
      rightNow: function (view, data) {
        var pts = ((data && data.points) || []).filter(function (p) { return num(p.secs) && num(p.est_secs) && p.secs > 0 && p.est_secs > 0; });
        if (!pts.length) return "No done step with both an actual and an expected time in " + scopeText(view) + " yet.";
        var over = pts.filter(function (p) { return p.secs > p.est_secs; }).length, by = {};
        pts.forEach(function (p) { var k = p.rung || "unknown"; by[k] = by[k] || [0, 0]; by[k][0] += p.est_secs; by[k][1] += p.secs; });
        var best = null;
        Object.keys(by).forEach(function (k) { var v = by[k][0] / by[k][1]; if (!best || v > best[1]) best = [k, v]; });
        return plural(pts.length, "done step") + ": " + over + " took longer than expected, " + (pts.length - over) + " on time or faster" +
          (Object.keys(by).length > 1 ? "; fastest rung against its estimates is " + rung(best[0]) + " at " + ratio(best[1]) : "") + ".";
      }
    },
    "det-avg": {
      caption: "Mean and median actual step time per topic and per model · effort of the running phase.",
      howToRead: [
        "One row per topic (first chart) or per rung (second chart); the two bars are the mean and the median actual time.",
        "The dark tick on each bar is the expected time: a bar past its tick took longer than planned.",
        "A mean far above the median means a few long steps pull the average up."
      ],
      rightNow: function (view, data) {
        var rows = ((data && data.rows) || []).filter(function (r) { return num(r.mean_secs); });
        if (!rows.length) return "No topic of " + (data && data.phase ? "phase " + data.phase : "the running phase") + " has finished steps yet.";
        var worst = null;
        rows.forEach(function (r) { if (num(r.mean_est_secs) && r.mean_est_secs > 0) { var v = r.mean_secs / r.mean_est_secs; if (!worst || v > worst[1]) worst = [r, v]; } });
        var over = rows.filter(function (r) { return num(r.mean_est_secs) && r.mean_secs > r.mean_est_secs; }).length;
        return plural(rows.length, "topic") + " timed, " + over + " with a mean over expected" +
          (worst ? "; furthest over: " + worst[0].name + " at " + dur(worst[0].mean_secs) + " against " + dur(worst[0].mean_est_secs) + " expected" : "") + ".";
      }
    },
    "det-remaining": {
      caption: "Expected work left per model · effort, and when each phase finishes at the build's pace.",
      howToRead: [
        "Stacked bar: the share of the remaining expected time and tokens that each rung will do.",
        "Timeline: the phases still to run, laid end to end from now; each bar's length is its expected time ÷ the build's pace.",
        "The grey band at the end is the projected wait for usage limits. Good: a short timeline and no wait band."
      ],
      rightNow: function (view, data) {
        data = data || {};
        if (!data.steps) return "Nothing left: every step in " + scopeText(view) + " is done.";
        var out = plural(data.steps, "step") + " left, about " + dur(data.expected_secs) + " of expected work";
        if (num(data.pace) && data.pace > 0) out += "; at the build's pace of " + ratio(data.pace) + " that is about " + dur(data.expected_secs / data.pace);
        if (num(data.finish)) out += ", finishing " + when(data.finish, view);
        var t = hiddenText(view, ["tokens"]);
        return out + (num(data.expected_tokens) && !t.length ? ", " + tokens(data.expected_tokens) + " tokens expected" : "") + ".";
      }
    },
    "det-current": {
      caption: "The running step's time and tokens so far against what it was expected to take.",
      howToRead: [
        "Each bar is the amount so far; the dark tick is the expected amount.",
        "The light bands mark 100 % and 150 % of expected: a bar in the last band is well over.",
        "Time includes earlier attempts of the same step."
      ],
      uses: ["tokens"],
      rightNow: function (view, data) {
        if (!data || !data.id) return "No step is running" + (data && data.wait ? " (waiting: " + data.wait + ")" : "") + ".";
        var out = data.id + " has run " + dur(data.secs);
        if (num(data.est_secs) && data.est_secs > 0) out += " of " + dur(data.est_secs) + " expected (" + pct(data.secs / data.est_secs) + ")";
        var t = hiddenText(view, ["tokens"]);
        if (!t.length && num(data.tokens)) out += "; " + tokens(data.tokens) + " tokens" + (num(data.est_tokens) && data.est_tokens > 0 ? " of " + tokens(data.est_tokens) + " expected" : "") + " so far";
        return out + "." + (t.length ? " Tokens are hidden — turn on the Tokens view to compare." : "");
      }
    },
    "ov-pace-time": {
      caption: "Rolling pace over the last 10 timed steps: expected ÷ actual time.",
      howToRead: [
        "Across: time; up: pace. The dashed line is 1× (as expected).",
        "Above 1× the steps finished faster than expected, below 1× slower.",
        "Each point averages the 10 timed steps up to it, so one odd step moves it only a little."
      ],
      rightNow: function (view, data) {
        var pts = ((data && data.points) || []).filter(function (p) { return num(p[1]) && inZoom(p[0], view); });
        if (!pts.length) return view && view.zoom ? "No pace point in the zoomed range." : "Fewer than 3 timed steps yet, so there is no rolling pace.";
        var last = pts[pts.length - 1][1], first = pts[0][1];
        return "Pace " + (view && view.zoom ? "at the end of the zoomed range" : "now") + " is " + ratio(last) + " — " + paceWord(last) +
          (pts.length > 1 ? "; " + (last > first ? "up" : last < first ? "down" : "unchanged") + " from " + ratio(first) + " at " + when(pts[0][0], view) : "") + ".";
      }
    },
    "ov-pace": {
      caption: "Pace of each phase in build order: expected ÷ actual time of its timed steps.",
      howToRead: [
        "One bar per phase; the dashed line is 1×. Bars are capped at 4×.",
        "Green: faster than expected or on pace. Amber: slower."
      ],
      rightNow: function (view, data) {
        var rows = ((data && data.rows) || []).filter(function (r) { return num(r.pace) && r.pace > 0; });
        if (!rows.length) return "No phase has timed steps yet.";
        var fast = rows.filter(function (r) { return r.pace >= 1; }).length, slow = rows.reduce(function (a, r) { return !a || r.pace < a.pace ? r : a; }, null);
        return fast + " of " + plural(rows.length, "phase") + " faster or on pace" + (rows.length > 1 ? "; slowest is " + slow.slug + " at " + ratio(slow.pace) : " (" + rows[0].slug + " at " + ratio(rows[0].pace) + ")") + ".";
      }
    },
    "ov-phases": {
      caption: "Expected against actual minutes per topic of the running phase.",
      howToRead: [
        "Two bars per topic: expected (first colour) and actual (second colour) minutes of its done steps.",
        "An actual bar taller than its expected bar means the topic ran over. Hover a bar for its step count."
      ],
      rightNow: function (view, data) {
        var rows = ((data && data.rows) || []).filter(function (r) { return r.n > 0; });
        if (!rows.length) return "No topic of " + (data && data.phase ? "phase " + data.phase : "the running phase") + " has timed steps yet.";
        var worst = rows.reduce(function (a, r) { var d = (r.actual_secs || 0) - (r.expected_secs || 0); return !a || d > a[1] ? [r, d] : a; }, null);
        return worst[1] > 0 ? "Biggest overrun: " + (worst[0].name || worst[0].key) + ", " + dur(worst[0].actual_secs) + " actual against " + dur(worst[0].expected_secs) + " expected." :
          "Every topic is within its expected time; closest to it is " + (worst[0].name || worst[0].key) + ".";
      }
    },

    // ---------- Tokens and usage (4.4 S004) ----------
    "det-tokens": {
      caption: "Plan usage, tokens used against what the step tags expected, and the recent burn rate.",
      howToRead: [
        "Gauges: % of the weekly and 5-hour plan limits used; the amber and red bands start at 80 % and 95 %.",
        "Line: cumulative tokens of done steps (solid) against the sum of their tags (dashed). Solid above dashed = steps used more than planned.",
        "Bars: tokens per hour over the last 6 hours; the last bar adds the running step's tokens so far."
      ],
      rightNow: function (view, data) {
        data = data || {};
        var plan = data.plan || {}, parts = [];
        [["week", "seven_day"], ["5-hour window", "five_hour"]].forEach(function (x) {
          var l = plan[x[1]];
          if (l && num(l.used_percentage)) parts.push(Math.round(l.used_percentage) + " % of the " + x[0] + " used" + (num(l.resets_at) ? " (resets " + when(l.resets_at, view) + ")" : ""));
        });
        var cum = ((data.cum) || []).filter(function (r) { return r && num(r[0]) && num(r[1]) && inZoom(r[0], view); });
        if (cum.length) {
          var last = cum[cum.length - 1];
          parts.push(tokens(last[1]) + " tokens used by done steps" + (view && view.zoom ? " up to the end of the zoomed range" : "") +
            (num(last[2]) && last[2] > 0 ? " against " + tokens(last[2]) + " expected (" + pct(last[1] / last[2]) + ")" : ""));
        }
        if (num(data.last_hour)) parts.push(tokens(data.last_hour) + " in the last hour" + (num(data.day_rate) ? " against a 24-hour average of " + tokens(data.day_rate) + "/h" : ""));
        if (!parts.length) return view && view.zoom ? "No token figures in the zoomed range." : "No plan figures and no tokens in " + scopeText(view) + " yet.";
        var s = parts.join("; ");
        return s.charAt(0).toUpperCase() + s.slice(1) + ".";
      }
    },
    "ov-tokens-hour": {
      caption: "Tokens of finished attempts per hour over the last 48 hours.",
      howToRead: [
        "One bar per hour, placed at the hour the attempt ended (your time zone); up: tokens.",
        "Gaps are hours with no finished attempt: a wait, a stop or one long step.",
        "Tall bars mean many short steps or a heavy step finished in that hour."
      ],
      rightNow: function (view, data) {
        var rows = ((data && data.rows) || []).filter(function (r) { return r && num(r[0]) && num(r[1]) && inZoom(r[0], view); });
        var sum = rows.reduce(function (a, r) { return a + r[1]; }, 0);
        if (!sum) return view && view.zoom ? "No tokens in the zoomed range." : "No tokens in the last 48 hours.";
        var peak = rows.reduce(function (a, r) { return !a || r[1] > a[1] ? r : a; }, null), busy = rows.filter(function (r) { return r[1] > 0; }).length;
        return tokens(sum) + " tokens in " + (view && view.zoom ? "the zoomed range" : "48 hours") + " over " + plural(busy, "busy hour") +
          "; peak " + tokens(peak[1]) + " in the hour ending " + when(peak[0], view) + ".";
      }
    },
    "ov-cost": {
      caption: "What the build's attempts would cost at API prices (cost-equivalent), split by model · effort.",
      howToRead: [
        "One slice per rung; its size is that rung's share of the total cost-equivalent shown in the middle.",
        "Cost-equivalent prices the tokens at list API rates: on a subscription plan nothing is billed per token.",
        "A large slice for a strong rung is normal when it does the hard steps; watch for it doing many easy ones."
      ],
      rightNow: function (view, data) {
        var rows = ((data && data.rows) || []).filter(function (r) { return r && num(r.cost) && r.cost > 0; });
        if (!rows.length) return "No cost recorded in " + scopeText(view) + " yet.";
        var total = rows.reduce(function (a, r) { return a + r.cost; }, 0), top = rows.reduce(function (a, r) { return !a || r.cost > a.cost ? r : a; }, null);
        return money(total) + " cost-equivalent over " + plural(rows.length, "rung") + (rows.length > 1 ? "; " + rung(top.rung) + " is the largest share at " + pct(top.cost / total) + " (" + money(top.cost) + ")" : " (" + rung(top.rung) + ")") + ".";
      }
    },

    // ---------- Providers, Models and People (4.8 S013, FEATURES § 19.3) ----------
    "det-providers": {
      caption: "Tokens and cost of this project's attempts over time, stacked by AI provider, and each provider's attempts by outcome.",
      howToRead: [
        "The first two charts have one bar per hour (ranges up to 2 days) or per day; each colour is one provider.",
        "The third chart has one bar per provider: attempts that finished, that failed, and that did not count (a usage-limit wait, an owner kill, a fault).",
        "Cost is the list-price equivalent: what the tokens cost at the provider's public prices; a subscription is not billed this way."
      ],
      uses: ["tokens"],
      rightNow: function (view, data) { return pgPanel(view, data, "provider"); }
    },
    "det-models": {
      caption: "Tokens and cost of this project's attempts over time, stacked by provider · model · effort, and each one's attempts by outcome.",
      howToRead: [
        "One colour per provider · model · effort; at most 8, the rest are summed as Other.",
        "The outcome bars show how often each model finished its attempts: a long failed part means retries.",
        "Cost is the list-price equivalent at the provider's public prices."
      ],
      uses: ["tokens"],
      rightNow: function (view, data) { return pgPanel(view, data, "model"); }
    },
    "det-people": {
      caption: "Tokens and cost of this project's attempts over time, stacked by the person who queued the program, and each person's attempts by outcome.",
      howToRead: [
        "A person is the computer user who queued or started a program, or a web token by its label.",
        "A program's steps count for the person who queued it.",
        "Cost is the list-price equivalent at the provider's public prices."
      ],
      uses: ["tokens"],
      rightNow: function (view, data) { return pgPanel(view, data, "person"); }
    },

    // ---------- Models (4.4 S004) ----------
    "det-rungs": {
      caption: "Time, tokens and cost-equivalent spent by each model · effort (rung), over all its attempts.",
      howToRead: [
        "Three small bar charts, one per measure, one bar per rung; each has its own axis.",
        "Compare the same rung across the three: a rung long on time but short on tokens spends its time waiting or reading.",
        "Retries count too, so a rung that inherits hard retries looks expensive."
      ],
      uses: ["tokens"],
      rightNow: function (view, data) {
        var rows = ((data && data.rows) || []).filter(function (r) { return r && (r.attempts || r.secs || r.tokens); });
        if (!rows.length) return "No attempts with metrics in " + scopeText(view) + " yet.";
        var top = function (k) { return rows.reduce(function (a, r) { return !a || (r[k] || 0) > (a[k] || 0) ? r : a; }, null); };
        var tSum = rows.reduce(function (a, r) { return a + (r.secs || 0); }, 0), t = top("secs");
        var out = plural(rows.length, "rung") + "; " + rung(t.rung) + " took the most time, " + dur(t.secs || 0) + (tSum > 0 ? " (" + pct((t.secs || 0) / tSum) + ")" : "");
        if (!hiddenText(view, ["tokens"]).length) {
          var k = top("tokens");
          if (num(k.tokens) && k.tokens > 0) out += "; " + rung(k.rung) + " used the most tokens, " + tokens(k.tokens);
          var c = top("cost");
          if (num(c.cost) && c.cost > 0) out += ", and the most cost-equivalent is " + rung(c.rung) + " at " + money(c.cost);
          return out + ".";
        }
        return out + ". Tokens are hidden — turn on the Tokens view to compare.";
      }
    },
    "ov-mix": {
      caption: "Which model · effort finished the done steps, as a share of the steps and of their tokens.",
      howToRead: [
        "Two 100 % bars: Steps (top) and Tokens (bottom), one colour per rung in the same order.",
        "A rung whose token share is bigger than its step share spends more tokens per step than the others.",
        "Good: the cheap rungs carry most steps and the strong rungs only the hard ones.",
        "Agent mix: when other agents ran (rungs named agent:model), Right now also splits the done steps by agent."
      ],
      uses: ["tokens"],
      rightNow: function (view, data) {
        var rows = ((data && data.rows) || []).filter(function (r) { return r && (r.steps || r.tokens); });
        if (!rows.length) return "No finished steps with metrics in " + scopeText(view) + " yet.";
        var sN = rows.reduce(function (a, r) { return a + (r.steps || 0); }, 0), tN = rows.reduce(function (a, r) { return a + (r.tokens || 0); }, 0);
        var top = rows.reduce(function (a, r) { return !a || (r.steps || 0) > (a.steps || 0) ? r : a; }, null);
        var out = rung(top.rung) + " finished " + (sN ? pct((top.steps || 0) / sN) : "–") + " of " + plural(sN, "done step");
        var ag = {}; rows.forEach(function (r) { var a = agentOf(r.rung); ag[a] = (ag[a] || 0) + (r.steps || 0); });
        var an = Object.keys(ag).sort(function (a, b) { return ag[b] - ag[a]; });
        if (an.length > 1 && sN) out += "; by agent: " + an.map(function (a) { return a + " " + pct(ag[a] / sN); }).join(", ");
        if (!hiddenText(view, ["tokens"]).length && tN > 0) {
          var tt = rows.reduce(function (a, r) { return !a || (r.tokens || 0) > (a.tokens || 0) ? r : a; }, null);
          out += "; " + rung(tt.rung) + " has the largest token share at " + pct((tt.tokens || 0) / tN);
          return out + ".";
        }
        return out + (tN > 0 ? ". Tokens are hidden — turn on the Tokens view to compare." : ".");
      }
    },
    "ov-mix-time": {
      caption: "Tokens per hour over the last 48 hours, stacked by the model · effort of each attempt.",
      howToRead: [
        "Across: time in your time zone; up: tokens per hour. Each coloured band is one rung, stacked on the others.",
        "The top edge is the total; a band that widens means that rung took over the work in those hours.",
        "Flat stretches at zero are hours with no finished attempt."
      ],
      rightNow: function (view, data) {
        data = data || {};
        var hours = data.hours || [], rs = data.rungs || {}, by = {}, sum = 0, lastI = -1;
        hours.forEach(function (t, i) {
          if (!num(t) || !inZoom(t, view)) return;
          Object.keys(rs).forEach(function (r) { var v = (rs[r] || [])[i] || 0; if (v > 0) { by[r] = (by[r] || 0) + v; sum += v; lastI = i; } });
        });
        if (!sum) return view && view.zoom ? "No tokens in the zoomed range." : "No tokens in the last 48 hours.";
        var top = Object.keys(by).reduce(function (a, r) { return !a || by[r] > by[a] ? r : a; }, null);
        var lastTop = Object.keys(rs).reduce(function (a, r) { var v = (rs[r] || [])[lastI] || 0; return v > 0 && (!a || v > a[1]) ? [r, v] : a; }, null);
        return tokens(sum) + " tokens in " + (view && view.zoom ? "the zoomed range" : "48 hours") + "; " + rung(top) + " used the most (" + pct(by[top] / sum) + ")" +
          (lastTop ? "; in the latest busy hour (" + when(hours[lastI], view) + ") it was " + rung(lastTop[0]) : "") + ".";
      }
    },

    // ---------- Quality (4.4 S004) ----------
    "det-quality": {
      caption: "How often each model · effort needed a retry, and how many review defects its steps left, per 10 done steps.",
      howToRead: [
        "Retry rate: the share of done steps that needed more than one attempt; amber bars have retries.",
        "Defects: critical and important findings that later review steps traced back to steps of that rung, per 10 done steps.",
        "Lower is better for both. A rung with few done steps can swing a lot from one retry."
      ],
      rightNow: function (view, data) {
        var rows = ((data && data.rows) || []).filter(function (r) { return r && r.done; });
        if (!rows.length) return "No finished steps in " + scopeText(view) + " yet.";
        var retry = rows.filter(function (r) { return num(r.retry_rate) && r.retry_rate > 0; });
        var worst = retry.reduce(function (a, r) { return !a || r.retry_rate > a.retry_rate ? r : a; }, null);
        var def = rows.reduce(function (a, r) { var v = (r.critical_per_10 || 0) + (r.important_per_10 || 0); return v > 0 && (!a || v > a[1]) ? [r, v] : a; }, null);
        var crit = rows.filter(function (r) { return r.critical_per_10 > 0; }).length;
        return (worst ? retry.length + " of " + plural(rows.length, "rung") + " needed retries; highest retry rate is " + rung(worst.rung) + " at " + worst.retry_rate.toFixed(1) + " %" :
          "No retries in " + plural(rows.length, "rung")) +
          (def ? "; most defects: " + rung(def[0].rung) + " with " + def[1].toFixed(1) + " per 10 done steps" + (crit ? " (" + plural(crit, "rung") + " with critical ones)" : "") : "; no review defects recorded") + ".";
      }
    },
    "det-trial": {
      caption: "The trial arms side by side on four measures where lower is better: retries, defects, tokens and cost per step.",
      howToRead: [
        "Four small bar charts, one per measure, one bar per trial arm.",
        "An arm that is lowest on most measures is doing best; a small sample (few done steps) can mislead.",
        "Median tokens and cost per step are less swayed by one huge step than the averages."
      ],
      rightNow: function (view, data) {
        var rows = ((data && data.rows) || []).filter(function (r) { return r && r.done; });
        if (!rows.length) return "No trial arm has finished steps in " + scopeText(view) + " yet.";
        if (rows.length === 1) return "Only arm “" + rows[0].arm + "” has finished steps (" + rows[0].done + "): nothing to compare yet.";
        var M = [["retry_rate", "retry rate"], ["defects_per_10", "defects"], ["median_tokens", "tokens per step"], ["median_cost", "cost per step"]], wins = {};
        var best = M.map(function (m) {
          var b = rows.filter(function (r) { return num(r[m[0]]); }).reduce(function (a, r) { return !a || r[m[0]] < a[m[0]] ? r : a; }, null);
          if (b) wins[b.arm] = (wins[b.arm] || 0) + 1;
          return b ? m[1] + ": “" + b.arm + "”" : null;
        }).filter(Boolean);
        var lead = Object.keys(wins).reduce(function (a, k) { return !a || wins[k] > wins[a] ? k : a; }, null);
        return plural(rows.length, "arm") + " compared over " + plural(rows.reduce(function (a, r) { return a + r.done; }, 0), "done step") +
          (lead ? "; arm “" + lead + "” is lowest on " + wins[lead] + " of " + best.length + " measures" : "") + " (lowest " + best.join(", ") + ").";
      }
    },
    "det-verify": {
      caption: "What the runner's own check of each attempt found, per model · effort: passed, reopened or unchecked.",
      howToRead: [
        "One stacked bar per rung; each attempt the runner verified adds one to passed, reopened (its check failed or errored) or unchecked.",
        "Reopened attempts went back to the queue even though the worker said it was done.",
        "Good: long passed parts and short reopened parts."
      ],
      rightNow: function (view, data) {
        var rows = ((data && data.rows) || []).filter(function (r) { return r && (r.passed || r.reopened || r.unchecked); });
        if (!rows.length) return "No attempt in " + scopeText(view) + " carries a verification result yet.";
        var t = rows.reduce(function (a, r) { a[0] += r.passed || 0; a[1] += r.reopened || 0; a[2] += r.unchecked || 0; return a; }, [0, 0, 0]);
        var worst = rows.reduce(function (a, r) { var n = (r.passed || 0) + (r.reopened || 0); var v = n ? (r.reopened || 0) / n : 0; return v > 0 && (!a || v > a[1]) ? [r, v] : a; }, null);
        return plural(t[0] + t[1] + t[2], "verified attempt") + ": " + t[0] + " passed, " + t[1] + " reopened, " + t[2] + " unchecked" +
          (worst ? "; most reopened: " + rung(worst[0].rung) + " at " + pct(worst[1]) + " of its checked attempts" : "") + ".";
      }
    },
    // Timeline (S005): data = the /api/timeline answer as drawn {lanes, attempts: [[lane, start, end|null, rung,
    // outcome, n, step id(, worker)]], waits: [{from, to, kind}], workers, now} plus key ("build" or a phase key).
    "timeline": {
      caption: "Every attempt at a step as a bar in time, one row per phase (or per topic of one phase), with the waits shaded.",
      howToRead: [
        "Each bar runs from an attempt's start to its end, coloured by model · effort; its glyph is the outcome: ✓ done, ↻ retried, ↑ escalated, ✕ failed, ⏸ waited, ▶ running.",
        "Shaded bands are waits (usage limit, environment fault, runner stopped, owner hold, outside the run window): nothing ran then.",
        "When steps run in parallel, each worker gets its own sub-row inside a lane, so overlapping bars are steps running side by side.",
        "Drag across the chart to zoom into a time range, double-click to reset; the lane menu switches between the phases of the build and the topics of one phase.",
        "Good: bars close together with few ↻ and ✕, and thin wait bands."
      ],
      rightNow: function (view, data) {
        var d = data || {}, lanes = d.lanes || [], all = d.attempts || [], t = num(view && view.now) ? view.now : d.now;
        var unit = d.key && d.key !== "build" ? "topic" : "phase";
        if (!all.length) return "No step attempts recorded for " + scopeText(view) + " yet.";
        var z = view && view.zoom, lo = z ? z[0] : -Infinity, hi = z ? z[1] : Infinity;
        var on = all.filter(function (a) { var e = num(a[2]) ? a[2] : t; return num(a[1]) && a[1] <= hi && (num(e) ? e : a[1]) >= lo; });
        var where = z ? " between " + when(z[0], view) + " and " + when(z[1], view) : "";
        if (!on.length) return "No attempt ran" + where + "; " + plural(all.length, "attempt") + " in all.";
        var steps = {}, used = {}, workers = {}, run = 0, retry = 0, bad = 0;
        on.forEach(function (a) {
          steps[a[6]] = 1; used[a[0]] = 1;
          if (a[7]) workers[a[7]] = 1;
          var o = String(a[4] || "");
          if (o === "running" || (!num(a[2]) && o !== "projected")) run++;
          else if (/^(failed|killed|stuck|blocked|deferred)$/.test(o)) bad++;
          if ((+a[5] || 1) > 1) retry++;
        });
        var nl = Object.keys(used).length;
        var out = plural(on.length, "attempt") + " at " + plural(Object.keys(steps).length, "step") + where + " in " + nl + " of " + plural(lanes.length, unit);
        out += retry ? "; " + plural(retry, "retry", "retries") : "; no retries";
        if (bad) out += ", " + bad + " failed or set aside";
        if (run) out += "; " + run + " running now";
        var nw = Object.keys(workers).length;
        if (nw > 1) out += "; " + nw + " workers ran in parallel lanes";
        var ws = (d.waits || []).map(function (w) {
          var a = Math.max(w.from, lo), b = Math.min(num(w.to) ? w.to : t, hi);
          return num(a) && num(b) && b > a ? [w.kind, b - a] : null;
        }).filter(Boolean);
        if (ws.length) {
          var tot = ws.reduce(function (a, w) { return a + w[1]; }, 0), by = {};
          ws.forEach(function (w) { by[w[0] || "wait"] = (by[w[0] || "wait"] || 0) + w[1]; });
          var top = Object.keys(by).sort(function (a, b) { return by[b] - by[a]; })[0];
          out += "; waited " + dur(tot) + " in " + plural(ws.length, "wait band") + ", mostly " + (WAIT_WORDS[top] || top);
        } else out += "; no waits";
        return out + ".";
      }
    },
    // Activity (S005): data = {cells: [[UTC day start, UTC hour, n]], days: 28}; hours shown in the view's zone.
    "activity": {
      caption: "When steps get finished: one square per hour of each day of the last 28 days, darker = more steps done.",
      howToRead: [
        "Rows are days (newest at the bottom), columns the 24 hours of the day in the chosen time zone.",
        "A dark band at the same hours every day is Loopster's busy time; empty columns are hours it rarely finishes a step (a run window, usage limits or nights).",
        "Change the time zone in the View menu to see the hours in another zone."
      ],
      rightNow: function (view, data) {
        var cells = (data && data.cells) || [], sh = Math.round((+(view && view.tz) || 0) / 60) * 3600, hours = [], days = {}, total = 0;
        for (var i = 0; i < 24; i++) hours.push(0);
        cells.forEach(function (c) {
          var n = +c[2] || 0;
          if (!n || !num(c[0])) return;
          var x = c[0] + (+c[1] || 0) * 3600 + sh, day = Math.floor(x / 86400) * 86400, hr = Math.round((x - day) / 3600) % 24;
          hours[hr] += n; days[day] = (days[day] || 0) + n; total += n;
        });
        if (!total) return "No steps finished in the last 28 days in " + scopeText(view) + ".";
        var bh = 0; hours.forEach(function (v, h) { if (v > hours[bh]) bh = h; });
        var bd = Object.keys(days).sort(function (a, b) { return days[b] - days[a] || b - a; })[0];
        var quiet = hours.filter(function (v) { return !v; }).length;
        return plural(total, "step") + " done on " + plural(Object.keys(days).length, "day") + "; busiest hour " + hm(bh, 0, view && view.clock) + "–" +
          hm((bh + 1) % 24, 0, view && view.clock) + " " + tzName(view && view.tz) + " (" + hours[bh] + "), busiest day " +
          DAYS[new Date(+bd * 1000).getUTCDay()] + " " + new Date(+bd * 1000).getUTCDate() + " (" + days[bd] + ")" +
          (quiet ? "; " + plural(quiet, "hour") + " of the day with no step done" : "") + ".";
      }
    },

    // ---------- Overview page graphs (4.8 S011, FEATURES § 19.1 item 5) ----------
    // data for tokens/cost/steps: {unit: hour|day, tz, by, buckets, series: [{name, values, total}]} (overview.js stackData)
    "ovw-tokens": {
      caption: "Tokens of the attempts in the range, per hour or per day, stacked by the breakdown you pick.",
      howToRead: [
        "One bar per hour (ranges up to 2 days) or per day, in the display time zone; up: tokens.",
        "Each colour is one project, provider, model, account or person (the Breakdown picker); at most 8, the rest are summed as Other.",
        "A label keeps its colour in the tokens, cost and steps charts. Click a legend entry to hide it."
      ],
      rightNow: function (view, data) { return ovStack(view, data, "tokens"); }
    },
    "ovw-cost": {
      caption: "What the attempts in the range cost at the providers' prices, per hour or per day, stacked by the breakdown.",
      howToRead: [
        "One bar per hour or per day; up: cost in US dollars of the priced attempts.",
        "Attempts without a price (an unknown model) are left out; the tables show how many were priced.",
        "On a subscription plan this is a cost-equivalent: nothing is billed per token."
      ],
      rightNow: function (view, data) { return ovStack(view, data, "cost"); }
    },
    "ovw-steps": {
      caption: "Steps finished in the range, per hour or per day, stacked by the breakdown.",
      howToRead: [
        "One bar per hour or per day; up: steps whose finishing attempt ended in that hour or day.",
        "A step counts once, for the project, provider, model, account or person of the attempt that finished it.",
        "Empty days are waits, stops or nights; compare with the tokens chart to see heavy steps."
      ],
      rightNow: function (view, data) { return ovStack(view, data, "steps"); }
    },
    "ovw-pace": {
      caption: "Pace per project: expected time ÷ actual time of the steps finished in each hour or day.",
      howToRead: [
        "One line per project; across: time, up: pace. 1.00× means as expected, above is faster, below is slower.",
        "A point appears only where the project finished timed steps; gaps are hours or days without one.",
        "Several low points in a row mean the steps are larger than their estimates."
      ],
      rightNow: function (view, data) {
        var lines = ((data && data.lines) || []).filter(function (l) { return l && (l.points || []).some(function (p) { return p && num(p[1]); }); });
        if (!lines.length) return "No project finished a timed step in the range.";
        var parts = lines.slice(0, 4).map(function (l) {
          var pts = l.points.filter(function (p) { return p && num(p[1]); }), last = pts[pts.length - 1];
          return l.name + " " + ratio(last[1]) + " (" + paceWord(last[1]) + ")";
        });
        return "Latest pace: " + parts.join("; ") + (lines.length > 4 ? "; and " + plural(lines.length - 4, "more project") : "") + ".";
      }
    },
    // data: overview.js planGraph → {mode: line|bar|none, lines: [{name, points}], current: [{account, five_hour, seven_day}]}
    "ovw-plan": {
      caption: "Plan usage of each account: the 5-hour and weekly limits in % over time, from samples the server keeps.",
      howToRead: [
        "Solid lines are the weekly %, dashed lines the 5-hour %; up to 100 % (the limit).",
        "The server samples each account at most every 10 minutes and keeps 90 days; with fewer than two samples the chart shows bars of the current values.",
        "Only providers that publish plan usage (Claude) have figures; other accounts are left out."
      ],
      rightNow: function (view, data) {
        var cur = ((data && data.current) || []).filter(function (c) { return c && (num(c.five_hour) || num(c.seven_day)); });
        if (!cur.length) return "No account with plan usage figures yet.";
        var top = cur.reduce(function (a, c) { return !a || (c.seven_day || 0) > (a.seven_day || 0) ? c : a; }, null);
        return plural(cur.length, "account") + " with plan usage; " + cur.slice(0, 3).map(function (c) {
          return c.account + ": weekly " + (num(c.seven_day) ? Math.round(c.seven_day) + " %" : "n/a") + ", 5-hour " + (num(c.five_hour) ? Math.round(c.five_hour) + " %" : "n/a");
        }).join("; ") + (cur.length > 1 ? "; highest weekly use: " + top.account : "") + ".";
      }
    }
  };
  // tokens/cost/steps over time: the total, the largest series and the busiest bucket
  var OV_BY = { provider: "provider", project: "project", model: "model", account: "account", person: "person" };
  // Project page panels (§ 19.3): data = {by, unit, tz, buckets, series (tokens), rows: [{name, attempts, finished, counted}]}
  function pgPanel(view, data, by) {
    var rows = ((data && data.rows) || []).filter(function (r) { return r && num(r.attempts) && r.attempts > 0; });
    if (!rows.length) return "No attempts in the range yet.";
    var att = rows.reduce(function (a, r) { return a + r.attempts; }, 0), cnt = rows.reduce(function (a, r) { return a + (r.counted || 0); }, 0);
    var fin = rows.reduce(function (a, r) { return a + (r.finished || 0); }, 0);
    var out = plural(att, "attempt") + " across " + plural(rows.length, OV_BY[by] || by) + (cnt ? "; " + pct(fin / cnt) + " of the counted ones finished" : "") + ".";
    return (data.series && data.series.length ? ovStack(view, data, "tokens") + " " : "") + out;
  }
  function ovStack(view, data, field) {
    var series = ((data && data.series) || []).filter(function (s) { return s && num(s.total) && s.total > 0; });
    var fmt = field === "cost" ? money : field === "tokens" ? tokens : function (v) { return String(Math.round(v)); };
    var noun = field === "cost" ? "No priced attempt" : field === "tokens" ? "No tokens" : "No step finished";
    if (!series.length) return noun + " in the range.";
    var total = series.reduce(function (a, s) { return a + s.total; }, 0), top = series[0];
    series.forEach(function (s) { if (s.total > top.total) top = s; });
    var b = (data.buckets || []), sums = b.map(function (t, i) { return series.reduce(function (a, s) { var v = (s.values || [])[i]; return a + (num(v) ? v : 0); }, 0); });
    var pk = -1; sums.forEach(function (v, i) { if (v > 0 && (pk < 0 || v > sums[pk])) pk = i; });
    var unit = data.unit === "hour" ? "hour" : "day", by = OV_BY[data.by] || "series";
    var out = (field === "cost" ? money(total) : field === "tokens" ? tokens(total) + " tokens" : plural(Math.round(total), "step") + " finished") +
      " over " + plural(b.length, unit) + " across " + plural(series.length, by === "series" ? "series" : by, by === "series" ? "series" : null);
    if (series.length > 1) out += "; " + top.name + " is the largest at " + pct(top.total / total) + " (" + fmt(top.total) + ")";
    if (pk >= 0 && num(b[pk])) {
      var d = new Date((b[pk] + (+(data.tz != null ? data.tz : view && view.tz) || 0) * 60) * 1000);
      var day = d.getUTCDate() + " " + ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][d.getUTCMonth()];
      out += "; busiest " + unit + " " + (unit === "hour" ? day + " " + hm(d.getUTCHours(), 0, view && view.clock) : day) + " (" + fmt(sums[pk]) + ")";
    }
    return out + ".";
  }

  // explain(slot, view, data) → what to show at the view's level; null when the slot has no texts.
  // Off: nothing (the chart keeps its aria-label). Short: caption + right now. Full: also How to read.
  function explain(slot, view, data) {
    var t = CHART_TEXT[slot];
    if (!t) return null;
    view = view || {};
    var lv = level(view.level), out = { slot: slot, level: lv, caption: "", howToRead: [], now: "", context: "" };
    if (lv === "off") return out;
    out.caption = t.caption;
    out.context = context(view, t.uses);
    var s;
    try { s = t.rightNow(view, data); } catch (e) { s = "No reading: " + e.message + "."; }
    out.now = String(s == null ? "" : s);
    if (lv === "full") out.howToRead = t.howToRead.slice();
    return out;
  }

  // ---------- browser: render into a chartCard and follow the View menu ----------
  var live = [];
  function viewLevel() {
    var d = root && root.document && root.document.documentElement;
    var v = d && d.getAttribute("data-explain");
    if (!v && root && root.LoopView && root.LoopView.get) { try { v = root.LoopView.get().explain; } catch (e) { v = null; } }
    return level(v);
  }
  function el(tag, cls, text) {
    var e = root.document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  // card: a LoopCharts.chartCard handle; get() → {view, data} (view.level defaults to the View setting).
  function attach(card, slot, get) {
    if (!card || !card.el || !CHART_TEXT[slot] || !root || !root.document) return null;
    var cap = card.el.querySelector(".lc-cap") || card.el, box = el("div", "lc-explain"), open = false;
    cap.appendChild(box);
    var h = { slot: slot, el: box, card: card };
    h.update = function () {
      var g = {};
      try { g = get() || {}; } catch (e) { g = {}; }
      var view = g.view || {};
      if (!view.level) view.level = viewLevel();
      var x = explain(slot, view, g.data);
      var det = box.querySelector("details");
      if (det) open = det.open;
      while (box.firstChild) box.removeChild(box.firstChild);
      box.hidden = !x || x.level === "off";
      box.setAttribute("data-level", x ? x.level : "off");
      if (box.hidden) return h;
      box.appendChild(el("p", "lc-capline", x.caption));
      if (x.howToRead.length) {
        var d = el("details", "lc-how"), ul = el("ul");
        d.appendChild(el("summary", null, "How to read"));
        x.howToRead.forEach(function (line) { ul.appendChild(el("li", null, line)); });
        d.appendChild(ul); d.open = open; box.appendChild(d);
      }
      var p = el("p", "lc-now");
      p.appendChild(el("strong", null, "Right now: "));
      p.appendChild(root.document.createTextNode(x.now));
      box.appendChild(p);
      box.appendChild(el("p", "lc-context", x.context));
      return h;
    };
    prune(); live.push(h);
    return h.update();
  }
  function prune() { live = live.filter(function (h) { return root.document.contains(h.el); }); } // cards rebuilt on each render
  function refreshAll() { // after a chip, zone or View change: every explanation still on the page
    prune();
    live.forEach(function (h) { h.update(); });
  }
  if (root && root.document && root.addEventListener) root.addEventListener("loopster:view", refreshAll);

  return {
    LEVELS: LEVELS, CHART_TEXT: CHART_TEXT, explain: explain, context: context, hiddenText: hiddenText,
    scopeText: scopeText, tzName: tzName, when: when, dur: dur, level: level, attach: attach, refreshAll: refreshAll
  };
});
