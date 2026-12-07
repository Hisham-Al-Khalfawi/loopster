/* Loopster web dashboard: the card details dialog (OWNER-UX § 6e, 4.4 S006). Plain script, no library, no build step.
   Every status card and detail card is a control: a click on it (not on a link, button, ⓘ tip or chart control
   inside it), Enter or Space opens ONE shared modal <dialog> with everything the card summarises. The dialog is
   about 720 px wide and up to 85 % of the viewport high (full screen at 480 px and narrower, app.css .card-dlg),
   its title names the card, the project and the scope, its body scrolls inside, ✕ and Escape close it and focus
   returns to the card (found again by its key, since live updates rebuild the cards), Tab stays inside while it
   is open, and refresh() re-renders it on a live update without moving its scroll position; "as of <time>".
   Pure helpers (opens, inner, trapNext, title, asOf, runnerRows, currentRows, stepLog, cardInfo, phaseRows,
   buildRows, tokensRows, usageRows) are exported for the
   node tests; open/refresh/close/isOpen drive the DOM. CSP rules: textContent only, no innerHTML, no style
   attribute. Browser: window.LoopCardDialog. Node tests: module.exports. */
(function (root, factory) {
  var api = factory(root);
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.LoopCardDialog = api;
})(typeof window !== "undefined" ? window : null, function (root) {
  "use strict";

  var INNER_TAGS = { A: 1, BUTTON: 1, INPUT: 1, SELECT: 1, TEXTAREA: 1, SUMMARY: 1, LABEL: 1, OPTION: 1 };
  var INNER_ROLES = /^(button|link|slider|checkbox|switch|menuitem|tab|option|textbox|combobox|spinbutton)$/;
  var INNER_CLS = /(^|\s)(tip|info-tip|lc-brush|lc-tools|lc-zoom|see-chart)(\s|$)/;

  function attr(n, k) { return n && typeof n.getAttribute === "function" ? n.getAttribute(k) : null; }
  function cls(n) { return typeof n.className === "string" ? n.className : attr(n, "class") || ""; }
  function num(v) { return typeof v === "number" && isFinite(v); }

  // true when `target` sits in a control of its own inside `card` (it keeps its action; the card does not open)
  function inner(target, card) {
    for (var n = target; n && n !== card; n = n.parentNode) {
      if (INNER_TAGS[String(n.tagName || "").toUpperCase()]) return true;
      var role = attr(n, "role");
      if (role && INNER_ROLES.test(role)) return true;
      if (attr(n, "data-no-card") !== null || attr(n, "contenteditable") === "true") return true;
      if (INNER_CLS.test(cls(n))) return true;
    }
    return false;
  }
  // does this click or key event on `card` open its dialog? `selected` = the page's selected text (a drag to copy
  // text is not a click on the card)
  function opens(ev, card, selected) {
    if (!ev || !card) return false;
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return false;
    if (ev.type === "click") return (ev.button === undefined || ev.button === 0) && !selected && !inner(ev.target, card);
    if (ev.type === "keydown") return (ev.key === "Enter" || ev.key === " " || ev.key === "Spacebar") && ev.target === card;
    return false;
  }
  // the focus trap: index of the element Tab (back = Shift+Tab) moves to among n focusable ones; -1 = none
  function trapNext(n, cur, back) {
    if (!(n > 0)) return -1;
    if (cur < 0 || cur >= n) return back ? n - 1 : 0;
    return back ? (cur === 0 ? n - 1 : cur - 1) : (cur === n - 1 ? 0 : cur + 1);
  }
  function title(name, ctx) {
    ctx = ctx || {};
    return [name, ctx.project, ctx.scope].filter(function (x) { return x; }).join(" · ");
  }
  function asOf(t, at) { return num(t) ? "as of " + at(t) : ""; }
  function words(k) { return String(k || "wait").replace(/_/g, " "); }

  // The Runner dialog (OWNER-UX § 6e): [label, value, class] rows. snap = /api/snapshot, waits = the progress
  // graph's wait intervals [{from, to, kind, text, open}] (may be null), f = formatters {at, span, clock, now}.
  function runnerRows(snap, waits, f) {
    var s = snap || {}, ctl = s.controls || {}, w = ctl.wait || null, cur = s.current || null, t = f.now;
    var ws = (Array.isArray(waits) ? waits : []).filter(function (x) { return x && num(x.from); });
    var waiting = num(s.waiting_until) && s.waiting_until > t;
    var state = s.runner_active ? (waiting ? "◐ waiting" : cur ? "● running " + (cur.id || "") : "● between steps") : "○ stopped";
    var since = null;
    if (s.runner_active && waiting) since = w && num(w.since) ? w.since : null;
    else if (s.runner_active && cur && num(cur.started)) since = cur.started;
    else if (!s.runner_active) {
      var st = ws.filter(function (x) { return x.kind === "stopped"; }).pop();
      since = st ? st.from : null;
    } else if (ws.length) since = num(ws[ws.length - 1].to) ? ws[ws.length - 1].to : null;
    var rows = [["State", state.trim(), s.runner_active ? (waiting ? "st-warn" : "st-ok") : "st-muted"],
      ["Since", num(since) ? f.at(since) : "–"]];
    if (waiting) {
      var until = w && num(w.until) ? w.until : s.waiting_until;
      rows.push(["Current wait", [words(w ? w.kind : s.wait), w && w.reason ? w.reason : null,
        "until " + f.at(until) + " (in " + f.clock(until - t) + ")"].filter(Boolean).join(" · "), "st-warn"]);
    } else rows.push(["Current wait", "none"]);
    if (ctl.hold && ctl.hold.text) rows.push(["Owner hold", String(ctl.hold.text), "st-warn"]);
    ws.slice(-5).reverse().forEach(function (x) {
      var open = x.open || !num(x.to);
      rows.push(["Recent wait", [words(x.kind), f.at(x.from) + " – " + (open ? "still waiting" : f.at(x.to)) +
        " (" + f.span(Math.max(0, (open ? t : x.to) - x.from)) + ")", x.text ? String(x.text) : null].filter(Boolean).join(" · ")]);
    });
    rows.push(["Stop flag", (s.stop_flag ? "⚑ stop requested (ends after this step)" : "none") +
      (ctl.stop_after_program ? " · stops after phase " + ctl.stop_after_program : ""), s.stop_flag ? "st-warn" : ""]);
    rows.push(["Autostart", String(s.autostart || "unknown")]);
    rows.push(["Deferred", (s.deferred_count || 0) + (s.deferred_ids && s.deferred_ids.length ? ": " + s.deferred_ids.join(", ") : ""),
      s.deferred_count ? "st-warn" : ""]);
    if (s.interrupted) rows.push(["Interrupted", "↺ step " + s.interrupted, "st-warn"]);
    var nx = (s.next_steps || [])[0] || null, next;
    if (!s.runner_active) next = "nothing runs until the runner starts" + (nx ? " (then " + nx.id + ")" : "");
    else if (waiting) next = "resumes at " + f.at(num(w && w.until) ? w.until : s.waiting_until) + (nx ? " with " + nx.id : "");
    else if (cur) next = s.stop_flag ? "stops after " + cur.id : "after " + cur.id + ": " + (nx ? nx.id : "the phase ends");
    else next = nx ? "starts " + nx.id : "nothing left in this phase";
    rows.push(["Next action", next]);
    if (nx) rows.push(["Next step", [nx.id, nx.title || null, nx.rung ? (f.rung ? f.rung(nx.rung) : nx.rung) : null,
      num(nx.est_secs) ? f.span(nx.est_secs) + " expected" : null].filter(Boolean).join(" · ")]);
    return rows;
  }

  // The Current step dialog: [label, value, class] rows of one running step (snapshot `current` or a `running` row).
  function currentRows(cur, f) {
    if (!cur) return [];
    var t = f.now, rows = [["Step", String(cur.id || "–")]];
    var name = cur.name || cur.title;
    if (name) rows.push(["Title", String(name)]);
    rows.push(["Model · effort", f.rung ? f.rung(cur.rung) : String(cur.rung || "–")]);
    rows.push(["Attempt", String(cur.attempt || 1) + (cur.rungs_tried && cur.rungs_tried.length > 1 ? " · tried " + cur.rungs_tried.join(", ") : "")]);
    if (cur.worker) rows.push(["Worker", String(cur.worker)]);
    rows.push(["Started", num(cur.started) ? f.at(cur.started) : "–"]);
    if (num(cur.started)) {
      var secs = (cur.prior_secs || 0) + Math.max(0, t - cur.started), est = num(cur.est_secs) ? cur.est_secs : 0;
      var over = est && secs > est;
      rows.push(["Elapsed", f.clock(secs) + " of " + (est ? f.span(est) : "–") + " expected" +
        (est ? " (" + Math.round(secs / est * 100) + " %)" : "") + (over ? " · over expected" : ""), over ? "st-warn" : ""]);
    }
    var tp = num(cur.pct_expected_tokens) ? cur.pct_expected_tokens : num(cur.tokens_so_far) && cur.est_tokens ? cur.tokens_so_far / cur.est_tokens : null;
    rows.push(["Tokens so far", (num(cur.tokens_so_far) ? f.tok(cur.tokens_so_far) : "–") + " of " +
      (num(cur.est_tokens) ? f.tok(cur.est_tokens) : "–") + " expected" + (num(tp) ? " (" + Math.round(tp * 100) + " %)" : "")]);
    return rows;
  }

  // the last n loop.log events about one step (its `step` field, or its id as a whole word in the text), oldest first
  // 4.4 S007: per card, its chart group in the Charts panel (charts.js CHART_GROUPS id), the slot whose
  // explanation (explain.js) the dialog repeats, its ⓘ tip, and whether it links to Step details / Controls.
  var CARDS = {
    runner: { group: "timeline", slot: "timeline", controls: 1, tip: "Whether the loop's runner is working, waiting or stopped, and what it does next. Stop, pause and resume it in Controls." },
    phase: { group: "progress", slot: "pg", controls: 1, tip: "The phase (program) the runner works on now: how many of its steps are done and when it should finish at the current pace." },
    current: { group: "time", slot: "det-current", step: 1, controls: 1, tip: "The step a worker session is doing now: its time against the expected time and the tokens it has used so far." },
    build: { group: "progress", slot: "ov-completion", tip: "The whole build: the active phase plus every queued phase. The finish time is a projection at the pace so far." },
    avg: { group: "time", slot: "det-avg", tip: "How long finished steps took on average against the time they were expected to take. Pace above 1× is faster than expected." },
    tokens: { group: "tokens", slot: "det-tokens", tip: "Tokens the steps have used against what was expected, and what is left. Cost-equivalent is the API price of those tokens." },
    usage: { group: "tokens", slot: "ov-tokens-hour", controls: 1, tip: "How much of the Claude plan's weekly and 5-hour limits is used. The plan guard pauses the loop before a limit is reached." },
    "det-build": { group: "progress", slot: "ov-phases", tip: "Every phase of the build with its steps done and left and the expected time and tokens left." },
    "det-done": { group: "time", slot: "det-done", tip: "Everything about the finished steps of this phase: time, tokens, retries, waits and flags." },
    "det-rungs": { group: "models", slot: "det-rungs", tip: "Which model and effort level did the work, with the time, tokens and cost of each." },
    "det-avg": { group: "time", slot: "det-avg", tip: "Average and median step time against the expected time, overall, per topic and per model · effort." },
    "det-donesteps": { group: "time", slot: "det-done", step: 1, tip: "Every finished step with its time, tokens, pace and outcome. Open a step for its PROGRESS entries and commits." },
    "det-current": { group: "time", slot: "det-current", step: 1, tip: "The running step: started when, how long so far against the expected time, and the tokens it is expected to use." },
    "det-remaining": { group: "time", slot: "det-remaining", tip: "The steps still to do, with their expected time and tokens." },
    "det-remrungs": { group: "models", slot: "det-rungs", tip: "The remaining steps grouped by the model and effort level they are planned to run on." },
    "det-tokens": { group: "tokens", slot: "det-tokens", tip: "Token use: spent, expected, by model and by kind of token, and the plan limits." },
    "det-quality": { group: "quality", slot: "det-quality", tip: "How often each model · effort level finished a step on the first try, needed a retry or failed." },
    "det-trial": { group: "quality", slot: "det-trial", tip: "A trial compares two ways of running steps (arms) on the same phase. The table shows each arm's results." }
  };
  function cardInfo(key) {
    var k = String(key || ""); if (k.indexOf("run-") === 0) k = "current";
    var c = CARDS[k] || {};
    return { group: c.group || "", slot: c.slot || "", tip: c.tip || "", step: !!c.step, controls: !!c.controls };
  }
  function pctTxt(f) { return num(f) ? Math.round(f * 100) + " %" : "–"; }
  function ratioTxt(r) { return num(r) ? r.toFixed(2) + "× " + (r >= 1 ? "faster than expected" : "slower than expected") : "no finished step with metrics yet"; }
  function phaseRows(snap, avg, f) {
    var s = snap || {}, b = s.build || {}, cur = s.current || {}, rows = [];
    var total = b.programs_total || 1, n = Math.min(total, (b.programs_done || 0) + (s.archived ? 0 : 1)) || 1;
    rows.push(["Phase", (s.program || "–") + " (#" + n + " of " + total + ")"]);
    if (cur.topic) rows.push(["Topic", String(cur.topic)]);
    var done = num(s.steps_done) ? s.steps_done : 0, tot = num(s.steps_total) ? s.steps_total : 0;
    rows.push(["Steps done", done + " / " + tot + " (" + pctTxt(tot ? done / tot : null) + ")"]);
    rows.push(["Steps left", String(Math.max(0, tot - done))]);
    rows.push(["Pace", ratioTxt(avg && avg.ratio)]);
    rows.push(["Projected finish", num(s.eta_wall) ? f.at(s.eta_wall) : "no projection yet"]);
    var dids = Array.isArray(s.deferred_ids) ? s.deferred_ids : [];
    rows.push(["Deferred", (s.deferred_count || dids.length || 0) + (dids.length ? ": " + dids.join(", ") : ""), dids.length ? "st-warn" : ""]);
    var bl = (Array.isArray(s.blocked_ids) ? s.blocked_ids : []).concat(Array.isArray(s.parked_ids) ? s.parked_ids : []);
    rows.push(["Blocked or parked", bl.length ? bl.join(", ") : "none", bl.length ? "st-warn" : ""]);
    return rows;
  }
  function buildRows(snap, f) {
    var s = snap || {}, b = s.build || {}, rows = [];
    var done = num(b.steps_total) ? b.steps_done || 0 : s.steps_done || 0, tot = num(b.steps_total) ? b.steps_total : s.steps_total || 0;
    rows.push(["Steps done", done + " / " + tot + " (" + pctTxt(tot ? done / tot : null) + ")"]);
    if (b.programs_total) rows.push(["Phases", (b.programs_done || 0) + " done of " + b.programs_total]);
    var fin = num(b.projected_finish) ? b.projected_finish : s.eta_wall;
    rows.push(["Projected finish", num(fin) ? f.at(fin) : "no projection yet"]);
    if (num(fin)) rows.push(["Finishes in", f.clock(Math.max(0, fin - f.now))]);
    if (num(b.expected_secs_left)) rows.push(["Time left", f.span(b.expected_secs_left) + " expected" + (num(b.projected_secs_left) ? " · " + f.span(b.projected_secs_left) + " at pace" : "")]);
    if (num(b.pace)) rows.push(["Pace", ratioTxt(b.pace)]);
    return rows;
  }
  function tokensRows(snap, status, models, f) {
    var s = snap || {}, st = status || {}, run = (s.current && s.current.tokens_so_far) || 0, rows = [];
    if (num(st.done_tokens)) {
      rows.push(["Spent", f.tok(st.done_tokens + run) + " (done " + f.tok(st.done_tokens) + (run ? " + running step " + f.tok(run) : "") + ")"]);
      if (num(st.done_tokens_expected)) rows.push(["Expected (done steps)", f.tok(st.done_tokens_expected)]);
    } else rows.push(["Spent", "no token data yet"]);
    if (s.tokens_text) rows.push(["vs expected", String(s.tokens_text), num(s.token_ratio) ? (s.token_ratio <= 1 ? "st-ok" : "st-warn") : ""]);
    if (num(s.remaining_projected_tokens)) rows.push(["Left", f.tok(s.remaining_projected_tokens) + " at pace · " + f.tok(s.remaining_expected_tokens || 0) + " expected"]);
    if (num(st.done_tokens) && num(s.done_actual_secs) && s.done_actual_secs > 0)
      rows.push(["Burn rate", f.tok(st.done_tokens / s.done_actual_secs * 3600) + " per working hour"]);
    if (num(st.done_cost)) rows.push(["Cost-equivalent", "$" + st.done_cost.toFixed(2)]);
    var ms = Array.isArray(models) ? models : [], mt = 0;
    ms.forEach(function (m) { mt += m[1] || 0; });
    ms.forEach(function (m) { rows.push(["Tokens · " + m[0], f.tok(m[1] || 0) + " (" + pctTxt(mt ? (m[1] || 0) / mt : null) + ")"]); });
    return rows;
  }
  var WINDOWS = [["seven_day", "This week"], ["five_hour", "5-hour session"]];
  function usageRows(plan, guard, f) {
    var p = plan || {}, rows = [];
    WINDOWS.forEach(function (w) {
      var l = p[w[0]] || {};
      if (!num(l.used_percentage)) { rows.push([w[1], "not available yet (needs the status-line hook)"]); return; }
      var used = l.used_percentage, left = Math.max(0, 100 - used);
      rows.push([w[1], left.toFixed(0) + " % left (" + used.toFixed(0) + " % used)" + (num(l.resets_at) ? " · resets " + f.at(l.resets_at) : ""),
        left < 10 ? "st-bad" : left < 25 ? "st-warn" : ""]);
    });
    if (guard) {
      var g = [];
      if (guard.weekly) g.push(guard.weekly + " % weekly");
      if (guard.five_hour) g.push(guard.five_hour + " % 5-hour");
      rows.push(["Guard", g.length ? "pause at " + g.join(" · ") : "off"]);
    } else rows.push(["Guard", "set in Controls → Machine policy (and per project)"]);
    if (num(p.updated)) rows.push(["Updated", f.at(p.updated)]);
    return rows;
  }
  function stepLog(events, id, n) {
    if (!id || !Array.isArray(events)) return [];
    var re = new RegExp("(^|[^A-Za-z0-9_])" + String(id).replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "(?![A-Za-z0-9_])");
    return events.filter(function (e) { return e && (e.step === id || re.test(String(e.text || ""))); }).slice(-(n || 10));
  }

  // ---------- 4.4 S008 (OWNER-UX § 6j): the Step, Finished steps and Logs dialogs ----------
  // Deep link: #dlg=step&prog=<program key>&step=<id>&tab=<tab> | #dlg=finished | #dlg=logs, next to the other
  // hash items (token, deps=…, controls), which stay as they are.
  // 4.4 S009: the dialog's filters ride along (filters.js SETS finished, logs, step), so changing dialog drops them
  var DLGS = { step: 1, finished: 1, logs: 1 }, DLG_KEYS = ["dlg", "prog", "step", "tab",
    "phase", "topic", "rung", "outcome", "from", "to", "dmin", "dmax", "pace", "tmin", "tmax", "q", "kind", "sid", "st", "att", "path"];
  function hashItems(h) { return String(h || "").replace(/^#/, "").split("&").filter(function (x) { return x; }); }
  function dec(v) { try { return decodeURIComponent(v); } catch (e) { return v; } }
  function dlgHash(h) {
    var o = { dlg: null, prog: null, step: null, tab: null };
    hashItems(h).forEach(function (x) {
      var i = x.indexOf("="), k = i < 0 ? x : x.slice(0, i);
      if (DLG_KEYS.indexOf(k) >= 0 && i >= 0) o[k] = dec(x.slice(i + 1)) || null;
    });
    if (!o.dlg || !DLGS[o.dlg] || (o.dlg === "step" && !o.step)) return null;
    return o;
  }
  function withDlg(h, st) {
    var rest = hashItems(h).filter(function (x) { var i = x.indexOf("="); return DLG_KEYS.indexOf(i < 0 ? x : x.slice(0, i)) < 0; });
    if (st && st.dlg) DLG_KEYS.forEach(function (k) { if (st[k]) rest.push(k + "=" + encodeURIComponent(st[k])); });
    return rest.length ? "#" + rest.join("&") : "";
  }
  // index of the tab an arrow key (or Home/End) moves to among n tabs; -1 = not a tab key
  function tabNext(n, cur, k) {
    if (!(n > 0)) return -1;
    if (k === "ArrowRight") return (cur + 1) % n;
    if (k === "ArrowLeft") return (cur - 1 + n) % n;
    if (k === "Home") return 0;
    if (k === "End") return n - 1;
    return -1;
  }
  // the Logs button's badge: problem events newer than the last time the Logs dialog was opened
  var PROBLEM_KINDS = ["stuck", "env_fault", "blocked", "waiting_blocked", "park_failed", "deferred", "no_progress", "same_fault", "error"];
  function newProblems(events, since) {
    return (Array.isArray(events) ? events : []).filter(function (e) {
      return e && PROBLEM_KINDS.indexOf(e.type) >= 0 && num(e.t) && e.t > (since || 0);
    }).length;
  }
  function logStep(e) { // the step a log line names: its step field, else the first step id in its text
    if (!e) return null;
    if (e.step) return String(e.step);
    var m = /(?:^|[^A-Za-z0-9_])(S\d+[a-z0-9]*)(?![A-Za-z0-9_])/.exec(String(e.text || ""));
    return m ? m[1] : null;
  }
  // the back stack: opening a dialog inside another one keeps the old one (← Back), the same key replaces it
  var NAV_MAX = 20;
  function navPush(stack, cur, next) {
    if (!cur || !next || cur.key === next.key) return false;
    stack.push(cur);
    while (stack.length > NAV_MAX) stack.shift();
    return true;
  }

  // ---------- the DOM component ----------
  var D = { dl: null, o: null, body: null, head: null, stamp: null, stack: [], back: null, onNav: null, pin: null, onPin: null, tabSeq: 0 };
  function mk(tag, c, text) {
    var e = root.document.createElement(tag);
    if (c) e.className = c;
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }
  function focusables() {
    return Array.prototype.slice.call(D.dl.querySelectorAll(
      "button, [href], input, select, textarea, summary, [tabindex]:not([tabindex='-1'])")).filter(function (e) {
      return !e.disabled && !e.hidden && e.getClientRects().length > 0;
    });
  }
  function ensure() {
    if (D.dl) return D.dl;
    var doc = root.document, dl = doc.getElementById("card-dlg");
    if (!dl) { dl = mk("dialog"); dl.id = "card-dlg"; doc.body.appendChild(dl); }
    dl.className = "card-dlg";
    dl.setAttribute("aria-labelledby", "card-dlg-title");
    var head = mk("header", "card-dlg-head"), h = mk("h2", "card-dlg-title"); h.id = "card-dlg-title";
    var x = mk("button", "chip card-dlg-close", "✕"); x.type = "button"; x.setAttribute("aria-label", "Close");
    x.addEventListener("click", close);
    var stamp = mk("p", "card-dlg-asof muted");
    var bk = mk("button", "chip card-dlg-back", "← Back"); bk.type = "button"; bk.hidden = true;
    bk.addEventListener("click", back);
    // 4.4 S011 (OWNER-UX § 6k): 📌 pins the dialog's content on the home page (panel.js through onPin)
    var pn = mk("button", "chip card-dlg-pin", "📌"); pn.type = "button"; pn.hidden = true;
    pn.addEventListener("click", function () { if (D.onPin && D.o) D.onPin(D.o); });
    head.appendChild(bk); head.appendChild(h); head.appendChild(pn); head.appendChild(x);
    var body = mk("div", "card-dlg-body"); body.tabIndex = -1;
    while (dl.firstChild) dl.removeChild(dl.firstChild);
    dl.appendChild(head); dl.appendChild(stamp); dl.appendChild(body);
    dl.addEventListener("keydown", function (e) {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); return; }
      if (e.key !== "Tab") return;
      var list = focusables(), i = trapNext(list.length, list.indexOf(doc.activeElement), e.shiftKey);
      e.preventDefault();
      if (i >= 0) list[i].focus(); else body.focus();
    });
    dl.addEventListener("cancel", function (e) { e.preventDefault(); close(); });
    dl.addEventListener("click", function (e) { if (e.target === dl) close(); }); // a click on the backdrop
    D.dl = dl; D.head = h; D.body = body; D.stamp = stamp; D.back = bk; D.pin = pn;
    return dl;
  }
  function fill(keep) {
    var o = D.o, body = D.body, top = body.scrollTop, left = body.scrollLeft;
    D.head.textContent = typeof o.title === "function" ? o.title() : String(o.title || "");
    D.stamp.textContent = o.stamp ? o.stamp() : "";
    var prev = D.stack[D.stack.length - 1];
    D.back.hidden = !prev;
    if (prev) D.back.setAttribute("aria-label", "Back to " + (typeof prev.title === "function" ? prev.title() : String(prev.title || "")));
    D.pin.hidden = !D.onPin || o.pin === false;
    D.pin.setAttribute("aria-label", "Pin " + D.head.textContent + " to the home page");
    D.pin.title = "Pin: show this on the home page below the Charts panel (remembered in this browser)";
    while (body.firstChild) body.removeChild(body.firstChild);
    try { o.render(body); } catch (e) { body.appendChild(mk("p", "st-bad", "Could not show this card: " + e.message)); }
    if (keep) { body.scrollTop = top; body.scrollLeft = left; }
  }
  // o = {key, title: text | () → text, render(body), stamp() → "as of …", refocus() → the element to focus after close}
  // A dialog opened while another one is open replaces its content and keeps it on the back stack (§ 6j).
  function open(o) {
    if (!root || !root.document || !o || typeof o.render !== "function") return;
    var dl = ensure(), was = isOpen();
    if (!was) D.stack = [];
    else if (!navPush(D.stack, D.o, o) && D.o && D.o.key === o.key && !o.refocus) o.refocus = D.o.refocus;
    show(o);
  }
  function show(o) {
    var dl = D.dl;
    D.o = o; D.body.scrollTop = 0;
    fill(false);
    dl.setAttribute("data-card", o.key || "");
    if (!dl.open) { if (typeof dl.showModal === "function") dl.showModal(); else dl.setAttribute("open", ""); }
    var x = dl.querySelector(D.back.hidden ? ".card-dlg-close" : ".card-dlg-back"); if (x) x.focus();
    if (D.onNav) D.onNav(o);
  }
  function back() {
    if (!isOpen() || !D.stack.length) return;
    show(D.stack.pop());
  }
  function refresh() { if (isOpen()) fill(true); }
  function isOpen() { return !!(D.dl && D.o && (D.dl.open || D.dl.hasAttribute("open"))); }
  function key() { return isOpen() ? D.o.key : null; }
  function close() {
    if (!D.dl) return;
    var o = D.stack.length ? D.stack[0] : D.o; D.o = null; D.stack = [];
    if (D.dl.open && typeof D.dl.close === "function") D.dl.close(); else D.dl.removeAttribute("open");
    if (D.onNav) D.onNav(null); // before the focus moves: the page may re-render the opener
    var t = o && o.refocus ? o.refocus() : null;
    if (t && t.isConnected && typeof t.focus === "function") t.focus();
  }
  // the content's tabs: list = [[id, label]]; arrow keys, Home and End move between them (WAI-ARIA tabs)
  function tabs(body, list, sel, onSel) {
    var bar = mk("div", "card-dlg-tabs"), panel = mk("div", "card-dlg-panel"), btns = [];
    var pre = body === D.body ? "card-dlg-tab-" : "pin-tab-" + (++D.tabSeq) + "-"; // a pinned section's tabs get ids of their own (4.4 S012)
    bar.setAttribute("role", "tablist");
    list.forEach(function (t, i) {
      var b = mk("button", "chip card-dlg-tab" + (t[0] === sel ? " on" : ""), t[1]); b.type = "button";
      b.id = pre + t[0]; b.setAttribute("role", "tab");
      b.setAttribute("aria-selected", t[0] === sel ? "true" : "false"); b.tabIndex = t[0] === sel ? 0 : -1;
      b.setAttribute("data-tab", t[0]);
      b.addEventListener("click", function () { onSel(t[0]); });
      b.addEventListener("keydown", function (e) {
        var j = tabNext(list.length, i, e.key); if (j < 0) return;
        e.preventDefault(); onSel(list[j][0]);
        var n = body.querySelector('[data-tab="' + list[j][0] + '"]'); if (n) n.focus();
      });
      btns.push(b); bar.appendChild(b);
    });
    panel.setAttribute("role", "tabpanel"); panel.setAttribute("aria-labelledby", pre + sel);
    body.appendChild(bar); body.appendChild(panel);
    return panel;
  }
  function onNav(f) { D.onNav = f; }
  function onPin(f) { D.onPin = f; } // f(o): the 📌 in the header; o.pin === false hides it
  function current() { return isOpen() ? D.o : null; }

  return { opens: opens, inner: inner, trapNext: trapNext, title: title, asOf: asOf, runnerRows: runnerRows,
    currentRows: currentRows, stepLog: stepLog, cardInfo: cardInfo, phaseRows: phaseRows, buildRows: buildRows,
    tokensRows: tokensRows, usageRows: usageRows, open: open, refresh: refresh, close: close, isOpen: isOpen, key: key,
    dlgHash: dlgHash, withDlg: withDlg, tabNext: tabNext, PROBLEM_KINDS: PROBLEM_KINDS, newProblems: newProblems, logStep: logStep,
    navPush: navPush, back: back, tabs: tabs, onNav: onNav, onPin: onPin, current: current };
});
