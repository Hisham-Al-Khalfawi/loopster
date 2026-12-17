/* Loopster web dashboard: Controls drawer helpers (DRAWER § 2.3). Plain script, no library, no build step.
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
  // localStorage "loopster.drawer" value → {open, w}; junk, missing or wrong types → closed 460.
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
  // the Safety group's LOOPSTER_SANDBOX* keys, which apply at attempt start like the worker keys.
  // The pseudo group "Vendors" (FEATURES § 21.3–21.5, 4.8 S024: ⚙ Settings › Tiers and vendors) holds the
  // Throughput keys about vendors; its permission is the keys' own group's (settings.throughput).
  var VENDOR_KEYS = ["LOOPSTER_VENDOR_POLICY", "LOOPSTER_RUNG_TRIAL_VENDORS", "LOOPSTER_LIMIT_FALLBACK", "LOOPSTER_LIMIT_FALLBACK_MAX_RUNG"];
  // The pseudo group "Parallel" (4.13) is that group's LOOPSTER_PARALLEL alone, shown in the drawer.
  function formKeys(catalogue, group) {
    var cat = Array.isArray(catalogue) ? catalogue : [];
    return cat.filter(function (k) {
      if (!k || typeof k.key !== "string" || !k.key || k.key === "MAX_ITERATIONS") return false;
      if (group === "Parallel") return k.key === "LOOPSTER_PARALLEL";
      if (group === "Vendors") return VENDOR_KEYS.indexOf(k.key) >= 0;
      if (k.group === group) return true;
      return group === "Worker" && k.group === "Safety" && k.key.indexOf("LOOPSTER_SANDBOX") === 0;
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

  // The runner panel's "next scheduled" line (FEATURES § 12.6, S033) from controls.py show's state.next_scheduled:
  // a time rule's time is shown by fmt(epoch) (the page's zone); "" while no rule is pending or the value is junk.
  function schedText(ns, fmt) {
    if (!ns || typeof ns !== "object" || typeof ns.text !== "string" || !ns.text) return "";
    var t = ns.text;
    if (typeof ns.at === "number" && ns.at > 0 && typeof ns.args === "string" && ns.args && typeof fmt === "function")
      t = t.replace(ns.args, String(fmt(ns.at)));
    return "next scheduled: " + t;
  }

  // ---------- Schedule panel (FEATURES § 12.6, S035): owner picks → one POST /api/action body ----------
  var STEP_RE = /^S[0-9a-z]{1,16}$/, SLUG_RE = /^[a-z0-9][a-z0-9-]{0,63}$/, PLAT_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$/;
  var HOURS_RE = /^\d{1,3}(\.\d{1,2})?$/, MAX_AHEAD = 30 * DAY;
  var VERBS = { "pause-at": "pause at", "resume-at": "resume at", "start-at": "start at", "pause-after-step": "pause after",
    "stop-after-step": "stop after", "resume-after": "resume after", "retry-now": "retry now", "resolve": "resolve", "skip": "skip" };
  // Scheduled problem actions (FEATURES § 14.7, S023b): retry-now [step], resolve <step> [reason], skip <step> <reason>.
  var PROBLEM_KINDS = { "retry-now": true, "resolve": true, "skip": true }, REASON_MAX = 200;
  function problemArgs(f, a) {
    var what = f.what, step = typeof f.step === "string" ? f.step.trim() : "";
    var reason = typeof f.reason === "string" ? f.reason.replace(/\s+/g, " ").trim() : "";
    if (step) { if (!STEP_RE.test(step)) return "Step: pick a step from the list"; a.step = step; }
    else if (what !== "retry-now") return "Step: pick a step from the list";
    if (what === "skip" && !reason) return "Reason: say why the step is set aside";
    if (reason.length > REASON_MAX) return "Reason: at most " + REASON_MAX + " characters";
    if (reason && what !== "retry-now") a.reason = reason;
    return null;
  }
  function list_(a) { return Array.isArray(a) ? a : []; }
  function programs_(tree) { return list_(tree && typeof tree === "object" ? tree.programs : null).filter(function (p) { return p && typeof p === "object"; }); }
  // The step picker: running and pending steps of the active program (a done or deferred step is refused).
  // /api/tree sends each step as an array keyed by tree.step_fields; objects are read as they are.
  function schedSteps(tree) {
    var out = [], fields = list_(tree && tree.step_fields);
    function obj(r) {
      if (!Array.isArray(r)) return r;
      var o = {}; fields.forEach(function (f, i) { o[f] = r[i]; }); return o;
    }
    programs_(tree).filter(function (p) { return p.state === "active"; }).forEach(function (p) {
      list_(p.phases).forEach(function (ph) {
        list_(ph && ph.steps).forEach(function (r) {
          var st = obj(r);
          if (st && STEP_RE.test(String(st.id)) && (st.state === "pending" || st.state === "running"))
            out.push({ id: String(st.id), title: String(st.title || st.name || ""), state: st.state });
        });
      });
    });
    return out;
  }
  // The other project's program picker: its active and queued programs.
  function schedPrograms(tree) {
    return programs_(tree).filter(function (p) { return (p.state === "active" || p.state === "queued") && SLUG_RE.test(String(p.slug)); })
      .map(function (p) { return { slug: String(p.slug), state: p.state }; });
  }
  function timeArg(t, nowEpoch, what) {
    if (typeof t !== "number" || !isFinite(t)) return { error: what + ": pick a date and time" };
    if (t <= nowEpoch) return { error: what + ": pick a time in the future" };
    if (t > nowEpoch + MAX_AHEAD) return { error: what + ": pick a time at most 30 days ahead" };
    return { value: String(Math.round(t)) };
  }
  // How long a pause lasts: hours "0.25"–"720", until an epoch, else until released.
  function pauseFor(f, nowEpoch, args) {
    if (f.hours !== undefined && f.hours !== null && f.hours !== "") {
      var h = String(f.hours).trim();
      if (!HOURS_RE.test(h) || +h < 0.25 || +h > 720) return "Hours: a number from 0.25 to 720";
      args.hours = h;
    } else if (f.until !== undefined && f.until !== null && f.until !== "") {
      var u = timeArg(f.until, nowEpoch, "Pause until");
      if (u.error) return u.error;
      args.until = u.value;
    } else args.indefinite = true;
    return null;
  }
  // f = {what: pause|stop|resume|start, when: now|time|step|program|other, at, step, platform, target, hours, until,
  // note} → {action, args} for POST /api/action, or {error} in plain words.
  function schedRequest(f, nowEpoch) {
    if (!f || typeof f !== "object") return { error: "Pick what to do and when" };
    var what = f.what, when = f.when, args = {}, err, t;
    var ok = { pause: ["now", "time", "step", "program"], stop: ["step"], resume: ["now", "time", "other"], start: ["now", "time", "other"],
      "retry-now": ["time"], resolve: ["time"], skip: ["time"] };
    if (!ok[what] || ok[what].indexOf(when) < 0) return { error: "Pick what to do and when" };
    if (what === "pause" && when === "now") {
      err = pauseFor(f, nowEpoch, args);
      return err ? { error: err } : { action: "pause", args: args };
    }
    if (what === "pause" && when === "program") return { action: "stop-after-program", args: { program: "current", stay: true } };
    if (when === "now") return { action: "resume", args: {} };
    var a = { kind: null, args: [] };
    if (when === "time") {
      t = timeArg(f.at, nowEpoch, "Time");
      if (t.error) return { error: t.error };
      a.kind = PROBLEM_KINDS[what] ? what : what + "-at"; a.args = [t.value];
      if (PROBLEM_KINDS[what]) { err = problemArgs(f, a); if (err) return { error: err }; }
    } else if (when === "step") {
      if (typeof f.step !== "string" || !STEP_RE.test(f.step)) return { error: "Step: pick a step from the list" };
      a.kind = what + "-after-step"; a.args = [f.step];
    } else {
      if (typeof f.platform !== "string" || !PLAT_RE.test(f.platform)) return { error: "Project: pick another project" };
      if (typeof f.target !== "string" || !(STEP_RE.test(f.target) || SLUG_RE.test(f.target))) return { error: "Pick a step or a phase of that project" };
      a.kind = "resume-after"; a.args = [f.platform, f.target];
    }
    if (what === "pause") { err = pauseFor(f, nowEpoch, a); if (err) return { error: err }; }
    var note = typeof f.note === "string" ? f.note.trim() : "";
    if (note.length > 120) return { error: "Note: at most 120 characters" };
    if (note) a.note = note;
    return { action: "schedule-add", args: a };
  }
  // The confirm dialog's sentence for one schedRequest result; fmt(epoch) shows a time in the page zone.
  function schedSummary(req, fmt) {
    var f = typeof fmt === "function" ? fmt : String;
    var a = (req && req.args) || {}, v = list_(a.args), act = req && req.action;
    function when() {
      if (act === "pause") return "now";
      if (a.kind === "pause-at") return "at " + f(+v[0]);
      return "right after step " + v[0] + " is done";
    }
    function pause() {
      if (a.hours) return "Pause the runner for " + a.hours + " h " + when() + ".";
      if (a.until) return "Pause the runner " + when() + ", until " + f(+a.until) + ".";
      return "Pause the runner " + when() + ", until released.";
    }
    if (act === "pause" || a.kind === "pause-at" || a.kind === "pause-after-step") return pause();
    if (a.kind === "retry-now") return "At " + f(+v[0]) + (a.step ? ", check blocked step " + a.step + " again (retry now)."
      : ", check every blocked step again and end the current wait (retry now).");
    if (a.kind === "resolve") return "At " + f(+v[0]) + ", mark blocked step " + a.step + " resolved: it runs next without a check."
      + (a.reason ? " Reason: " + a.reason.replace(/\.$/, "") + "." : "");
    if (a.kind === "skip") return "At " + f(+v[0]) + ", set step " + a.step + " aside (skip): the steps that do not depend on it run first. Reason: "
      + String(a.reason || "").replace(/\.$/, "") + ".";
    if (act === "stop-after-program") return "Stop the runner when the current phase is finished; it stays stopped until you resume it.";
    if (act === "resume") return "Resume or start the runner now.";
    if (a.kind === "stop-after-step") return "Stop the runner right after step " + v[0] + " is done; it stays stopped until you resume it.";
    if (a.kind === "resume-at") return "Resume or start the runner at " + f(+v[0]) + ".";
    if (a.kind === "start-at") return "Start the runner at " + f(+v[0]) + " (a pause stays until you release it).";
    if (a.kind === "resume-after") return "Resume or start the runner when " + v[1] + " is done in project " + v[0] + ".";
    return "";
  }
  // The scheduled actions list (`schedule list --all --json` rows): pending ones first (with Cancel), then the
  // five newest finished, cancelled, expired or missed ones with their result.
  function schedRows(rules, fmt) {
    var f = typeof fmt === "function" ? fmt : String;
    var rs = list_(rules).filter(function (r) { return r && typeof r === "object" && VERBS[r.kind]; });
    function when(r) { return +(r.fired || r.created || r.at || 0); }
    var pend = rs.filter(function (r) { return r.state === "pending"; });
    var rest = rs.filter(function (r) { return r.state !== "pending"; }).sort(function (x, y) { return when(y) - when(x); }).slice(0, 5);
    return pend.concat(rest).map(function (r) {
      var p = r.state === "pending";
      return { id: String(r.id || ""), state: String(r.state || ""), cancel: p,
        text: VERBS[r.kind] + " " + (PROBLEM_KINDS[r.kind] && r.step ? r.step + " " : "") + (PROBLEM_KINDS[r.kind] ? "at " : "")
          + (typeof r.at === "number" && r.at > 0 ? f(r.at) : String(r.args || "")) + (PROBLEM_KINDS[r.kind] && r.reason ? " (" + r.reason + ")" : "")
          + (r.note ? " — " + r.note : ""),
        result: p ? "" : String(r.result || r.state || "") };
    });
  }

  // ---------- problems (FEATURES § 14.6, § 14.8): banner lines, step-row badges, action buttons ----------
  function pbItems(items) {
    return list_(items).filter(function (p) { return p && typeof p === "object" && typeof p.id === "string" && p.id; });
  }
  function problemsAlarming(items) {
    return pbItems(items).filter(function (p) { return p.severity === "red" || p.severity === "amber"; });
  }
  // The red and amber problem ids, sorted: the banner's "Hide" lasts until this set changes.
  function problemsKey(items) { return problemsAlarming(items).map(function (p) { return p.id; }).sort().join("|"); }
  // Changes when a problem starts, ends or changes its reason, since or next check: the page then refetches details.
  function problemsSig(items) {
    return pbItems(items).map(function (p) {
      return [p.id, p.since || "", p.reason || "", p.next_check || "", (p.held_up || []).join(",")].join("\u0001");
    }).join("\u0002");
  }
  function cutText(s, n) { s = String(s == null ? "" : s); return s.length > n ? s.slice(0, n - 1) + "…" : s; }
  // OWNER-UX § 6n (4.7 S008): the amber note when LOOPSTER_TESTS or LOOPSTER_TESTS_AT_REVIEW is fast or off (as status.py
  // tests_reduced); VALS = the controls snapshot's values ({key: {value}} or {key: value}). null otherwise.
  function testsReduced(vals) {
    function v(k, d) { var x = vals && vals[k]; x = x && typeof x === "object" ? x.value : x; return String(x || d).trim().toLowerCase(); }
    var lv = v("LOOPSTER_TESTS", "smart"), ar = v("LOOPSTER_TESTS_AT_REVIEW", "full"), red = { fast: 1, off: 1 };
    if (red[lv]) return "tests reduced: " + lv + " (LOOPSTER_TESTS; review and release steps: " + ar + ")";
    if (red[ar]) return "tests reduced: " + ar + " at review and release steps (LOOPSTER_TESTS_AT_REVIEW)";
    return null;
  }
  // OWNER-UX § 6n.1 (4.7 S008c): the tests level per step. The server resolves it (engine/testlevel.py through
  // status.annotate_tests: tests, tests_from, tests_default); these helpers only say it.
  var TESTS_LEVELS = ["full", "smart", "changed", "fast", "off"];
  var STEP_ID_RE = /^S[0-9a-z]{1,16}$/, TOPIC_ID_RE = /^T[0-9]{1,3}[a-z]?$/;
  function testsAmber(level) { return level === "fast" || level === "off"; }
  // The tree badge: null when the step has no level or runs the platform default; else {text, amber, title}.
  function testsBadge(level, from, dflt) {
    if (!level || TESTS_LEVELS.indexOf(level) < 0 || level === dflt) return null;
    return { text: "tests " + level, amber: testsAmber(level),
      title: "Tests level " + level + " (" + testsSource(from) + "); the project default for this step is " + (dflt || "smart") };
  }
  // A source string (override:<target>, tag, LOOPSTER_TESTS_AT_REVIEW, LOOPSTER_TESTS) in words.
  function testsSource(from) {
    var f = String(from || ""), t = f.indexOf("override:") === 0 ? f.slice(9) : null;
    if (t !== null) return STEP_ID_RE.test(t) ? "override of step " + t : TOPIC_ID_RE.test(t) ? "override of topic " + t
      : "override of the whole phase " + t;
    if (f === "tag") return "the step's {tests:…} tag";
    if (f === "LOOPSTER_TESTS_AT_REVIEW") return "LOOPSTER_TESTS_AT_REVIEW, the setting for review and release steps";
    if (f === "LOOPSTER_TESTS") return "LOOPSTER_TESTS, the project setting";
    return f || "unknown";
  }
  // The overrides of the controls snapshot (tests_overrides {program: {target: level}}) as sorted [slug, target, level].
  function testsOverrideRows(ov) {
    var rows = [];
    Object.keys(ov || {}).sort().forEach(function (slug) {
      var o = ov[slug];
      if (!o || typeof o !== "object") return;
      Object.keys(o).sort().forEach(function (t) { if (typeof o[t] === "string") rows.push([slug, t, o[t]]); });
    });
    return rows;
  }
  // A target the Tests field accepts: a step id, a topic id or the phase's own slug.
  function testsTargetOk(target, slug) {
    var t = String(target || "").trim();
    return STEP_ID_RE.test(t) || TOPIC_ID_RE.test(t) || (!!slug && t === slug);
  }
  // The POST /api/control body: LEVEL set, or "" / null clears only the tests override of TARGET.
  function testsRequest(slug, target, level) {
    var t = String(target || "").trim();
    if (!level) return { op: "override", verb: "clear", kind: "tests", program: slug, target: t };
    return { op: "override", verb: "set", program: slug, target: t, tests: level };
  }
  // The banner: null without a red or amber problem; else its colour, at most `max` (3) lines
  // `<label> · <step> <title, 60> · <age> · <now>`, the rest counted, and whether "Hide" collapsed it.
  function bannerView(items, opts) {
    var o = opts || {}, al = problemsAlarming(items), max = o.max || 3;
    if (!al.length) return null;
    var age = typeof o.age === "function" ? o.age : null, key = problemsKey(items);
    var lines = al.slice(0, max).map(function (p) {
      // OWNER-UX § 6d.3 (4.7 S007): an owner action or the sign-in expiry names what to do and the command to run
      var act = typeof p.action === "string" && p.action ? p.action : "";
      var parts = [act && p.kind === "blocked" ? "Owner action" : String(p.label || p.kind || "Problem")];
      if (p.step) parts.push(String(p.step) + (p.title ? " " + cutText(p.title, 60) : ""));
      if (act) parts.push(act);
      else {
        if (age && typeof p.since === "number" && p.since > 0) parts.push(age(p.since));
        if (p.now) parts.push(String(p.now));
      }
      return { id: p.id, step: p.step || null, severity: p.severity, text: parts.join(" · "),
        command: act && typeof p.command === "string" && p.command ? p.command : null };
    });
    return { severity: al.some(function (p) { return p.severity === "red"; }) ? "red" : "amber", lines: lines,
      more: al.length - lines.length, key: key, collapsed: !!o.hidden && o.hidden === key,
      summary: al.length + (al.length === 1 ? " problem" : " problems") };
  }
  var BADGE = { // kind → [text, class, rank]; rank: lower = more severe
    blocked: ["blocked", "pb-red", 0], stuck: ["stuck", "pb-red", 0], env_fault: ["env fault", "pb-red", 0],
    diagnosing: ["diagnosing", "pb-amber", 2], killed: ["killed", "pb-amber", 2], merge_conflict: ["conflict", "pb-amber", 2],
    deferred: ["deferred", "pb-grey", 3], escalation: ["escalated", "pb-info", 4], gate: ["questions", "pb-amber", 1],
    looping: ["looping", "pb-amber", 2] }; // FEATURES § 18.3 (4.7 S018): the repeat guard
  // {step id: {badges: [at most 2, most severe first], tip: every label}} for the steps list.
  // opts.skipAhead = {running id: [blocked ids]} (the running step picked past blocked ones).
  function stepBadges(items, opts) {
    var all = {}, holders = {}, order = [];
    function put(sid, text, cls, rank, tip) {
      if (!sid) return;
      if (!all[sid]) { all[sid] = []; order.push(sid); }
      if (all[sid].some(function (b) { return b.text === text; })) return;
      all[sid].push({ text: text, cls: cls, rank: rank, tip: tip || "", n: all[sid].length });
    }
    pbItems(items).forEach(function (p) {
      var b = BADGE[p.kind];
      // a stage gate's badges carry the time left before the recommended answers are taken (OWNER-UX § 6.5)
      var gl = p.kind === "gate" && p.detail ? gateLeft(p.detail.seconds_left) : "", gt = gl ? " · recommended answers taken in " + gl : "";
      // 4.7 S005 (OWNER-UX § 6d.1): a step set aside until the owner acts shows the action, not just "blocked"
      var oa = p.kind === "blocked" && p.detail && p.detail.block_kind === "owner_action";
      // 4.7 S006 (OWNER-UX § 6d.2): a step whose `needs:` prerequisites are missing, found before any session
      var nd = p.kind === "blocked" && p.detail && p.detail.block_kind === "needs";
      if (oa) put(p.step, "owner action", "pb-red", 0, "waits for the owner: " + (p.detail.owner_action || p.reason || ""));
      else if (nd) put(p.step, "needs", "pb-red", 0, "a prerequisite is missing: " + (p.detail.needs || p.reason || ""));
      else if (b) put(p.step, b[0], b[1], b[2], (p.reason || "") + gt);
      if (p.kind === "blocked" && p.detail && p.detail.parked) {
        put(p.step, "parked", "pb-red-outline", 1, "work parked on " + (p.detail.parked.ref || "loopster/parked/" + p.step));
      }
      if (p.kind === "gate" && p.step) { // OWNER-UX § 6.5: the steps an open stage gate holds
        list_(p.held_up).forEach(function (h) { put(h, "held", "pb-amber", 2, "waits for the answers at stage gate " + p.step + gt); });
      }
      if ((p.kind === "blocked" || p.kind === "deferred") && p.step) {
        list_(p.held_up).forEach(function (h) {
          if (!holders[h]) holders[h] = [];
          if (holders[h].indexOf(p.step) < 0) holders[h].push(p.step);
        });
      }
    });
    Object.keys(holders).forEach(function (h) {
      if ((all[h] || []).some(function (b) { return b.text === "blocked" || b.text === "owner action" || b.text === "needs"; })) return;
      put(h, "held up", "pb-amber", 2, "held up by " + holders[h].join(", "));
    });
    var sa = (opts && opts.skipAhead) || {};
    Object.keys(sa).forEach(function (sid) {
      var ids = list_(sa[sid]);
      put(sid, "skip ahead", "pb-blue", 3, "picked past blocked " + (ids.length ? ids.join(", ") : "steps"));
    });
    var out = {};
    order.forEach(function (sid) {
      var bs = all[sid].slice().sort(function (a, b) { return a.rank - b.rank || a.n - b.n; });
      out[sid] = { badges: bs.slice(0, 2).map(function (b) { return { text: b.text, cls: b.cls, tip: b.tip }; }),
        tip: bs.map(function (b) { return b.text + (b.tip ? ": " + b.tip : ""); }).join("; ") };
    });
    return out;
  }
  var PB_ACTIONS = [["answer", "Answer…"], ["retry-now", "Retry now"], ["resolve", "Mark resolved"], ["skip", "Set aside (skip)"], ["defer", "Defer"],
    ["undefer", "Un-defer"], ["note", "Add note"]];
  // The buttons of one problem card, in a fixed order, from its `actions` list (unknown verbs dropped).
  function problemActions(actions) {
    var have = list_(actions);
    return PB_ACTIONS.filter(function (a) { return have.indexOf(a[0]) >= 0; })
      .map(function (a) { return { verb: a[0], label: a[1], perm: "request." + (a[0] === "answer" ? "gate-answer" : a[0]) }; });
  }

  // ---------- stage gates (OWNER-UX § 6.7): the Questions panel ----------
  // "4 h 12 min" / "12 min" / "under a minute" for SECS seconds; "" for a non-number.
  function gateLeft(secs) {
    if (typeof secs !== "number" || !isFinite(secs)) return "";
    secs = Math.max(0, Math.floor(secs));
    if (secs < 60) return "under a minute";
    if (secs < 3600) return Math.floor(secs / 60) + " min";
    if (secs < 86400) return Math.floor(secs / 3600) + " h " + Math.floor(secs % 3600 / 60) + " min";
    return Math.floor(secs / 86400) + " d " + Math.floor(secs % 86400 / 3600) + " h";
  }
  // One /api/gates gate → what the panel shows: the open and upcoming ones only (done and answered → null).
  // Options: the recommended one first, each with its 1-based number in the steps file (n) for the answer.
  // nowEpoch: the time left is recomputed from default_at so a re-render counts down.
  function gateView(g, nowEpoch) {
    if (!g || typeof g !== "object" || !g.step) return null;
    var st = String(g.status || "");
    if (st !== "open" && st !== "pending" && st !== "upcoming") return null;
    var left = null;
    if (st === "open" && typeof g.default_at === "number" && g.default_at > 0) {
      left = typeof nowEpoch === "number" ? Math.max(0, g.default_at - nowEpoch) : (typeof g.seconds_left === "number" ? g.seconds_left : null);
    }
    var answers = g.answers && typeof g.answers === "object" ? g.answers : {};
    var qs = list_(g.questions).filter(function (q) { return q && q.id; }).map(function (q) {
      var opts = list_(q.options).map(function (o, i) { return { n: i + 1, text: String(o), recommended: i === q.recommended }; });
      opts.sort(function (a, b) { return (b.recommended ? 1 : 0) - (a.recommended ? 1 : 0) || a.n - b.n; });
      var a = answers[q.id];
      return { id: String(q.id), text: String(q.text || ""), affects: list_(q.affects).map(String), options: opts,
        answer: a && a.value !== undefined ? { value: String(a.value), by: String(a.by || a.source || "") } : null };
    });
    var open = qs.filter(function (q) { return !q.answer; }).length;
    return { step: String(g.step), section: g.section ? String(g.section) : "", status: st, strategy: g.strategy || null,
      left: left, leftText: left === null ? "" : gateLeft(left), questions: qs, unanswered: open,
      holds: list_(g.holds).map(String) };
  }
  // The gate-answer request args from PICKS {Q1: {n: 2} | {other: "free text"}} for the question ids IDS
  // (one question, or every question for "Answer all"); null when one of them has no usable pick.
  function gateRequest(step, picks, ids) {
    var answers = {}, other = [], p = picks || {};
    var want = list_(ids);
    if (!want.length) return null;
    for (var i = 0; i < want.length; i++) {
      var q = want[i], v = p[q];
      if (!v) return null;
      if (typeof v.other === "string") {
        var t = v.other.replace(/\s+/g, " ").trim();
        if (!t || t.length > 300) return null;
        answers[q] = t; other.push(q);
      } else if (typeof v.n === "number" && v.n >= 1) answers[q] = String(v.n);
      else return null;
    }
    var out = { step: step, answers: answers };
    if (other.length) out.other = other;
    return out;
  }
  function heldList(ids, max) {
    var l = list_(ids).map(String), n = max || 8;
    return { shown: l.slice(0, n), more: Math.max(0, l.length - n) };
  }
  var PB_SRC = { progress: "from PROGRESS.md", log: "from loopster.log", tasks: "from TASKS.md", wait: "from the runner's wait",
    owner: "from the owner", "blocked.json": "from blocked.json" };
  function problemSource(p) {
    if (!p || !p.reason_source) return "";
    if (p.reason_source === "blocked.json" && p.detail && p.detail.block_kind === "probe") return "from the probe";
    return PB_SRC[p.reason_source] || "from " + p.reason_source;
  }

  // ---------- where each panel renders (OWNER-UX § 6k.4 5–6, 4.5 S009w) ----------
  // The 🎛 Controls drawer keeps the actions; the settings render into the ⚙ Settings tabs (view.js, BUILT_TABS).
  // Browser alerts, outside channels and the Notifications form group share the Notifications tab (4.5 S009x).
  // forms = the catalogue groups whose form a place shows; gated = the panels an old-kit project shows there
  // closed and disabled (CONTROLS § 1.7).
  var GATED = [["form-Time", "Time settings"], ["form-Models", "Models settings"], ["form-Budget", "Budget settings"],
    ["form-Retries", "Retries settings"], ["form-Worker", "Worker settings"], ["form-Runner", "Runner settings"],
    ["overrides", "Overrides (rung and tests)"],
    ["tasks", "Tasks and queue"], ["requests", "Requests"], ["presets", "Presets"], ["history", "History"]];
  var LAYOUT = {
    drawer: { panels: ["runner", "form-Parallel", "questions", "schedule", "tasks", "requests", "overrides"],
      forms: ["Parallel"] }, // 4.13: how many steps run at once
    notifications: { panels: ["alerts", "notify", "form-Notifications"], forms: ["Notifications"] },
    warnings: { panels: ["warn-level", "form-Warnings"], forms: ["Warnings"] },
    project: { panels: ["form-Time", "form-Models", "form-Budget", "form-Retries", "form-Worker", "form-Runner", "presets",
      "history", "all"], forms: ["Time", "Models", "Budget", "Retries", "Worker", "Runner"] }, // Runner: the Live screen and gates
    tiers: { panels: ["tiers", "form-Vendors"], forms: ["Vendors"] },
    machine: { panels: ["policy"], forms: [] },
    access: { panels: ["access-lock", "token", "tokens"], forms: [] } };
  function layout(where) {
    var l = Object.prototype.hasOwnProperty.call(LAYOUT, where) ? LAYOUT[where] : null;
    return l ? { panels: l.panels.slice(), forms: l.forms.slice() } : null;
  }
  function panelPlace(panel) { // "drawer", a Settings tab slug, or null for an unknown panel
    for (var w in LAYOUT) if (Object.prototype.hasOwnProperty.call(LAYOUT, w) && LAYOUT[w].panels.indexOf(panel) >= 0) return w;
    return null;
  }
  function gatedPanels(where) {
    return GATED.filter(function (g) { return panelPlace(g[0]) === where; }).map(function (g) { return g.slice(); });
  }

  // ---------- the tier map (FEATURES § 21.3, 4.8 S024) ----------
  // tierRows: `tiers` of `controls.py show --json --full` -> one row per tier: its candidates in order with a
  // state (ok = installed and usable now, off = installed but not usable now, missing = not installed), the text
  // to edit, the source (tiers.conf or default) and whether no candidate can run now.
  function tierRows(view) {
    var v = view && typeof view === "object" ? view : {};
    return list_(v.tiers).filter(function (t) { return t && typeof t.tier === "string"; }).map(function (t) {
      var cands = list_(t.candidates).filter(function (c) { return c && typeof c.rung === "string"; }).map(function (c) {
        var st = c.usable ? "ok" : c.installed ? "off" : "missing";
        return { rung: c.rung, agent: String(c.agent || ""), state: st, reason: String(c.reason || "") };
      });
      return { tier: t.tier, candidates: cands, custom: !!t.custom, source: t.custom ? "tiers.conf" : "default",
        defaultText: list_(t["default"]).join(" "),
        text: cands.map(function (c) { return c.rung.indexOf(":") >= 0 ? c.rung : "claude:" + c.rung; }).join(" "),
        none: !cands.some(function (c) { return c.state === "ok"; }) };
    });
  }
  // tierRequest: the edit box's text -> the POST /api/control body, or {error} (the server and controls.py check
  // the agents, the efforts and LOOPSTER_LADDER; this catches the shape before a round trip).
  var CAND_RE = /^(?:[a-z][a-z0-9_-]{0,31}:[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}|[a-z][a-z0-9.-]{0,63})$/;
  function tierRequest(tier, text) {
    if (!/^t[1-6]$/.test(String(tier || ""))) return { error: "unknown tier" };
    var items = String(text || "").trim().split(/\s+/).filter(Boolean);
    if (!items.length || items.length > 6) return { error: "give 1 to 6 candidates, separated by spaces" };
    for (var i = 0; i < items.length; i++) {
      if (!CAND_RE.test(items[i])) return { error: "not <agent>:<model>-<effort>: " + items[i] };
      if (/-(max|ultra)$/.test(items[i])) return { error: "effort max is never used: " + items[i] };
    }
    return { op: "tiers", verb: "set", tier: tier, candidates: items };
  }

  // An automatic-or-number setting (type auto_int): which of the two choices is on, and the number.
  function autoNumber(value) {
    var v = String(value === undefined || value === null ? "" : value).trim(), auto = v.toLowerCase() === "auto";
    return { auto: auto, n: auto ? "" : v };
  }
  // A policy number box with one decimal: null = empty (back to the default), NaN = not a number from lo to hi.
  function decimalIn(text, lo, hi) {
    var v = String(text === undefined || text === null ? "" : text).trim();
    if (!v) return null;
    if (!/^\d+(?:\.\d)?$/.test(v)) return NaN;
    return Number(v) >= lo && Number(v) <= hi ? Number(v) : NaN;
  }
  // The machine policy's levels for starting more work (kit/controls.py CAPACITY_LEVELS; a test compares them).
  var CAPACITY_ROWS = [
    { key: "keep_free_memory_gb", label: "Memory to keep free", unit: " GB", lo: 1, hi: 512, dflt: "20 % of the memory, 1 to 8 GB" },
    { key: "start_max_load_per_cpu", label: "Load that stops new starts", unit: "", lo: 0.5, hi: 10, dflt: "1.25" }];
  function capacityPolicy(pol) {
    return CAPACITY_ROWS.map(function (r) {
      var v = pol && typeof pol[r.key] === "number" ? String(pol[r.key]) : "";
      return { key: r.key, label: r.label, unit: r.unit, lo: r.lo, hi: r.hi, dflt: r.dflt, value: v,
        text: v ? v + r.unit : r.dflt + " (default)" };
    });
  }

  return { BREAK: BREAK, W_DEF: W_DEF, layout: layout, panelPlace: panelPlace, gatedPanels: gatedPanels, drawerMode: drawerMode, clampWidth: clampWidth, parseState: parseState,
    serializeState: serializeState, parseHash: parseHash, stripControlsHash: stripControlsHash,
    badgeCount: badgeCount, formKeys: formKeys, undoView: undoView, undoCanSubmit: undoCanSubmit,
    schedText: schedText, schedSteps: schedSteps, schedPrograms: schedPrograms, schedRequest: schedRequest,
    schedSummary: schedSummary, schedRows: schedRows, W_MIN: W_MIN, W_MAX: W_MAX,
    problemsAlarming: problemsAlarming, problemsKey: problemsKey, problemsSig: problemsSig, bannerView: bannerView,
    stepBadges: stepBadges, problemActions: problemActions, heldList: heldList, problemSource: problemSource,
    gateLeft: gateLeft, gateView: gateView, gateRequest: gateRequest, testsReduced: testsReduced,
    TESTS_LEVELS: TESTS_LEVELS, testsAmber: testsAmber, testsBadge: testsBadge, testsSource: testsSource,
    testsOverrideRows: testsOverrideRows, testsTargetOk: testsTargetOk, testsRequest: testsRequest,
    autoNumber: autoNumber, decimalIn: decimalIn, capacityPolicy: capacityPolicy,
    tierRows: tierRows, tierRequest: tierRequest, VENDOR_KEYS: VENDOR_KEYS };
});
