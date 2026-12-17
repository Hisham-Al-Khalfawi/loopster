"use strict";
/* ⓘ information tips on every control (OWNER-UX § 6b, 4.6 S002), shared by the dashboard, the hub and the
   sessions page. One popover for the page: a click, tap or Enter on an ⓘ button opens it with the control's help
   record (Short: what + effect; "More" shows when, default, range, example and caution); Escape or a click outside
   closes it and returns focus to the button; one open at a time; it stays inside the viewport (375 px too);
   the button carries aria-expanded, aria-controls and aria-describedby; text only (textContent, never HTML). Inside a
   dialog the popover opens in that dialog and in the top layer, else under a modal dialog.
   Records: the settings come with the catalogue (`catalogue[].help` of the controls data), the runner actions,
   requests, presets and policy keys with /api/config `action_help` (kit/controls.py ACTION_HELP, set with
   setActionHelp), the page-only controls from PAGE below (keyed by control id). A disabled control's tip says why.
   Plain script, no library; browser: window.LoopTips (loaded before view.js), Node tests: module.exports. */
(function (root, factory) {
  var api = factory(typeof document !== "undefined" ? document : null, typeof window !== "undefined" ? window : null);
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.LoopTips = api;
})(typeof window !== "undefined" ? window : this, function (doc, win) {
  var FIELDS = ["what", "when", "effect", "default", "range", "example", "caution"];
  var MORE = [["when", "When to use"], ["default", "Default"], ["range", "Range"], ["example", "Example"], ["caution", "Caution"]];
  function r(what, effect, when, caution) { return { what: what, effect: effect || "", when: when || "", caution: caution || "" }; }

  // Page-only controls (§ 6b "Page-only controls … get the same record in a JS table beside their code").
  // Keys: the control's element id, "action:<runner action>" for drawer buttons without a kit record,
  // "panel:<id>" for the drawer and Settings sections, "field:<name>" for the program editor, "hub:<name>".
  var PAGE = {
    "tz": r("Chooses the time zone every time on this page is shown in.", "At once, in this browser only; Loopster keeps its own zone.",
      "When you read the page from another zone than the machine's."),
    "lock": r("Unlocks the page with the write token so its buttons can change Loopster.", "At once; the token stays in this browser tab until you lock it again.",
      "When you want to stop, pause, resume or change settings from the page.", "Anyone with the token can change every project on this machine: do not share it."),
    "ctl-open": r("Opens the Controls drawer: actions on Loopster in this project now (stop, pause, resume, queue, requests).", "Opens a side panel; nothing changes until you press a button in it."),
    "settings-open": r("Opens the Settings dialog: display, time, logo, notifications, warnings, this project, this machine and access.", "Opens a dialog; each setting says where it is stored and when it applies."),
    "pb-command": r("The command that clears this problem: run it in a terminal on Loopster's machine (for an owner action, after doing what the line says).",
      "Nothing happens until you run it; Loopster then picks the step up again by itself.",
      "When the red banner names something only you can do: install a package, sign in, provide a file, or renew the Claude Code sign-in (`claude setup-token` makes a long-lived sign-in for unattended machines)."),
    "lp-open": r("Opens the left panel with the page links and the sections.", "Opens a side panel."),
    "alert-mute": r("Mutes or unmutes the alert sounds and pop-ups of this page.", "At once, in this browser only.", "When the sounds disturb you; the alerts still show in the list."),
    "live-open": r("Opens the live screen of the running step: its session as in a terminal, watch only.", "Opens a dialog; nothing in Loopster changes."),
    "chips": r("Switches between the views of this page.", "At once; the choice is kept in this browser."),
    "action:stop": r("Asks the runner to stop after the step that is running now.", "The running step finishes; no new step starts until you press Resume.",
      "When you want Loopster to rest without losing the step in progress."),
    "action:autostart": r("Turns starting Loopster in this project when the computer starts on or off.", "From the next start of the computer.",
      "When Loopster should come back by itself after a restart."),
    "action:schedule-add": r("Plans an action (pause, stop, resume or start, retry, resolve or skip) for a later time.", "The action runs at the chosen time, even with this page closed.",
      "When the machine or your plan is needed at a known time."),
    "action:schedule-cancel": r("Removes a planned action before it runs.", "At once; nothing else changes."),
    "action:scheduler-start": r("Starts the machine scheduler that runs planned actions at their time.", "At once; it keeps running in the background."),
    "action:notify-test": r("Sends a test message on this channel.", "At once; you should get the message within a minute.", "After you set up a channel, to check that it works."),
    "panel:runner": r("The runner's state and the actions that start, stop, pause or kill it.", "Each button acts at once and says what happened."),
    "panel:schedule": r("Actions planned for a later time.", "Each one runs at its time; Cancel removes it."),
    "panel:overrides": r("Model and effort, or the tests level, chosen for a phase, topic or step instead of the plan's own.", "From the next step that matches."),
    "panel:tasks": r("The steps of the phase and the requests that change them: note, defer, undo, add a step.", "Each request is carried out by the runner before the next step."),
    "panel:requests": r("Requests sent to the runner and not carried out yet, and those that failed.", "The runner carries them out before its next step; a failed one says why."),
    "panel:presets": r("Named sets of settings you can apply at once, or save the current values as a preset.", "From the next step after applying.",
      "When you switch between ways of working, for example night only or economy.", "Applying a preset replaces the values it names."),
    "panel:history": r("Every setting change with who made it; Undo a change, Reset the overlay or Save as defaults.", "At once; the values return to what they were."),
    "panel:all": r("Every setting key with its value, where the value comes from and the version that added it.", "Read only: change values in the forms."),
    "panel:policy": r("Machine rules for every project: how many projects run at once, plan guards, priority order and chat into sessions.", "From each project's next attempt.",
      "When several projects share one plan or one computer.", "A low plan guard can hold every project on this machine."),
    // 4.13 (CAPACITY.md § 7.3): the two lines of the Runner card
    "cap:steps": r("How many steps Loopster runs side by side. Before each new step it looks at free memory, processors and disk on this computer. " +
      "Steps that depend on each other still wait for each other.", "Read again about every 30 seconds; nothing is changed."),
    "cap:heavy": r("Big jobs such as tests and builds. They start one by one as the computer has room, so they do not push each other out of memory.",
      "Read again about every 30 seconds; nothing is changed."),
    // 4.11 S015 (HEALTH.md § 5–6): the Overview's Machine line and the five machine-load warning levels.
    "ov:machine": r("How busy this computer is. Load per processor: how many tasks wait for each processor (1 means fully used). " +
      "CPU pressure: the share of time tasks waited for a processor. Memory and disk: how much is still free. " +
      "When a figure passes its warning level, the Warnings list says so. Only figures this system provides are shown.",
      "Read again about every 30 seconds; nothing is changed."),
    "policy:warn_load_per_cpu": r("Warn when the load per processor passes this level.", "The Warnings list shows Machine very busy; nothing is stopped.", "", "Default 1.5, from 0.5 to 10."),
    "policy:warn_cpu_pressure_pct": r("Warn when the CPU pressure passes this percentage.", "The Warnings list shows Machine very busy; nothing is stopped.", "", "Default 40, from 5 to 95."),
    "policy:warn_cpu_busy_pct": r("Warn when the processors are busier than this percentage (Windows).", "The Warnings list shows Machine very busy; nothing is stopped.", "", "Default 90, from 50 to 100."),
    "policy:warn_free_memory_pct": r("Warn when free memory drops below this percentage.", "The Warnings list shows Machine very busy; nothing is stopped.", "", "Default 10, from 1 to 50."),
    "policy:warn_free_disk_gb": r("Warn when free disk space on a project's disk drops below this many GB.", "The Warnings list shows Machine very busy; nothing is stopped.", "", "Default 5, from 1 to 1000."),
    "panel:warn-level": r("The plan usage at which the logo turns amber and the Warnings list warns.", "At the next page refresh; nothing is stopped."),
    "panel:token": r("Shows how the page is unlocked and lets you rotate the write token.", "Rotating makes the old token stop working at once.",
      "When the token may have been seen by someone else.", "Every open page must be unlocked again after a rotation."),
    "panel:tokens": r("Tokens with chosen permissions for other people or tabs: create, list and revoke them.", "A revoked token stops working at once.",
      "When someone should see or do only part of what you can.", "A token's secret is shown once; keep it safe."),
    "panel:alerts": r("Browser alerts: which events pop up or sound, quiet hours, repeats, volume and the desktop pop-up permission.", "At once, in this browser only."),
    "panel:alert-grid": r("For each event: List keeps it in the Alerts list, Pop-up shows a desktop pop-up, Sound plays a tone.", "At once, in this browser only.",
      "When an event matters to you enough to interrupt you.", "Pop-ups need desktop pop-ups enabled; Mute and quiet hours silence pop-ups and sounds."),
    "panel:warn-filters": r("Narrows the Warnings list by project, kind and severity; Show seen lists the warnings you marked as seen too.", "At once, on this page only; the warnings themselves do not change.",
      "When the list is long and you look for one project or one kind."),
    "panel:warn-actions": r("The buttons of one warning: open what it is about, or mark it as seen.", "Seen hides the warning in this browser until its reason changes; Unsee lists it again.",
      "When you have read a warning and do not need it listed now."),
    "panel:notify": r("Messages outside the page (ntfy, Telegram, e-mail, desktop, webhook): which are set up, and a test.", "Set up in a terminal with loopster notify setup; Send test checks one."),
    "panel:questions": r("Questions Loopster asks you, and your answers.", "A stage gate waits for the answers; the runner goes on after you answer.",
      "When Loopster says it waits for your answers."),
    "field:title": r("The phase's name as it is shown in the list and on the dashboard.", "Saved in the draft; used when you submit it."),
    "field:slug": r("The phase's short file name: lower-case letters, digits and dashes.", "Names the queue entry and the archive folder when you submit."),
    "field:section": r("The name of a topic: a group of steps about one subject.", "Saved in the draft; shown as a heading in the phase."),
    "field:context": r("What every step of this topic must read or know first.", "Saved in the draft; each worker of the topic reads it."),
    "field:est": r("The minutes this step is expected to take; empty means the plan checker's estimate.", "Used for the expected times and the pace on the dashboard."),
    "field:tok": r("The tokens this step is expected to use; empty means the plan checker's estimate.", "Used for the expected tokens on the dashboard."),
    "field:files": r("The files the step starts from.", "Saved in the draft; the worker opens these first."),
    "field:note": r("A note for the worker of this step, kept under the step.", "Read by the session that runs the step."),
    "field:par": r("Lets this step run at the same time as other steps marked par.", "Used only when parallel steps are turned on.",
      "", "Steps that run together must not change the same files."),
    "field:tests": r("Which tests this step runs: full, smart, changed (only what the step changed), fast or off; empty means the project's setting.",
      "Written into the step's tag; an override from the Controls drawer or Step details wins over it.", "", "fast and off skip tests: use them only for steps that change no code."),
    "field:step": r("One step: what a fresh session does and checks in about 15 minutes.", "Saved in the draft; checked before you submit."),
    "field:rung": r("The model and effort that run this step: the cheapest that does it reliably.", "Used when the step runs; a retry runs one rung stronger.",
      "", "A stronger rung costs more tokens."),
    "field:verify": r("Commands that prove the step is done.", "The worker runs them before it ticks the step."),
    "field:after": r("The steps that must be done before this one starts.", "Loopster skips ahead only to steps that do not depend on a blocked one."),
    "hub:host": r("Another machine whose projects this page reads over SSH.", "Read only; nothing is changed there."),
    "hub:refresh": r("Reads every host again now.", "At once; the page also refreshes by itself."),
    "docs-open": r("Opens the Loopster documentation inside this page: every page, search, and the commands for your system.", "Opens a viewer over the page; nothing in Loopster changes. Escape closes it.",
      "When you want to know how something works or what to do when it does not.")
  };
  // "Learn more →" (OWNER-UX § 6g): the docs page (and section) a tip points to: the record's own `doc`, else by
  // the control's id. A target page that is not installed yet opens the viewer's "not installed" message.
  function docFor(id) {
    id = str(id);
    if (/^[A-Z][A-Z0-9_]+$/.test(id)) return "controls";
    if (id === "lock" || id === "panel:token" || id === "panel:tokens") return "web-dashboard#the-write-token";
    if (id === "tz") return "web-dashboard#time-zone";
    if (id === "alert-mute" || /^panel:alert/.test(id)) return "web-dashboard#alerts";
    if (id === "docs-open") return "README";
    if (/^field:/.test(id)) return "program-editor";
    if (/^hub:/.test(id)) return "hub";
    if (/^(action:|panel:(runner|schedule|overrides|tasks|requests|presets|history|all|policy))/.test(id) || /^[a-z][a-z-]*$/.test(id)) return "web-dashboard#the-controls-drawer";
    return "web-dashboard";
  }
  var ACTIONS = {}; // /api/config action_help and setting_help: {name: record}

  function str(v) { return v === null || v === undefined ? "" : String(v); }
  // A record from anything the page holds: a help dict, a plain string (old one-line help), or nothing.
  function normalize(rec) {
    if (!rec) return null;
    if (typeof rec === "string") return rec.trim() ? { what: rec.trim() } : null;
    if (typeof rec !== "object") return null;
    var out = {}, any = false;
    FIELDS.forEach(function (f) { var v = str(rec[f]).trim(); if (v) { out[f] = v; any = true; } });
    var d = str(rec.doc).trim(); if (any && d) out.doc = d; // the docs page of "Learn more →" (§ 6g)
    return any ? out : null;
  }
  function shortText(rec) { var n = normalize(rec); return n ? [n.what, n.effect].filter(Boolean).join(" ") : ""; }
  function moreRows(rec) {
    var n = normalize(rec) || {};
    return MORE.filter(function (m) { return !!n[m[0]]; }).map(function (m) { return [m[1], n[m[0]]]; });
  }
  // The record shown for a control: its own (or the table's) plus, when disabled, why (§ 6b last sentence).
  function withWhy(rec, why) {
    var n = normalize(rec) || {};
    var w = str(why).trim();
    if (w) n.why = "Not available now: " + w + ".";
    return n.what || n.why ? n : null;
  }
  function lookup(id) {
    if (!id) return null;
    return normalize(ACTIONS[id]) || normalize(PAGE[id]) || normalize(PAGE["action:" + id]) || null;
  }
  function setActionHelp(map, settings) { // settings: the kit catalogue's records (/api/config setting_help)
    ACTIONS = {};
    [settings, map].forEach(function (m) {
      if (m && typeof m === "object") Object.keys(m).forEach(function (k) { var n = normalize(m[k]); if (n) ACTIONS[k] = n; });
    });
    return Object.keys(ACTIONS).length;
  }
  // Where the popover goes: below the button, else above it; always inside the viewport with an 8 px margin.
  // b = the button's rect {left, top, bottom}; w, h = the popover's size; vw, vh = the viewport's.
  function place(b, w, h, vw, vh) {
    var m = 8, width = Math.min(w, Math.max(0, vw - 2 * m));
    var left = Math.max(m, Math.min(b.left, vw - m - width));
    var top = b.bottom + 4;
    if (top + h > vh - m && b.top - 4 - h >= m) top = b.top - 4 - h;
    top = Math.max(m, Math.min(top, Math.max(m, vh - m - h)));
    return { left: Math.round(left), top: Math.round(top), width: Math.round(width) };
  }

  // ---------- DOM (browser only) ----------
  var pop = null, openBtn = null, seq = 0, openDoc = "";
  function mk(tag, cls, text) { var e = doc.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }
  function ensurePop() {
    if (pop) return pop;
    pop = mk("div", "tip-pop"); pop.id = "tip-pop"; pop.setAttribute("role", "dialog"); pop.hidden = true;
    if (typeof pop.showPopover === "function") pop.setAttribute("popover", "manual"); // the top layer (see show)
    doc.body.appendChild(pop);
    doc.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && openBtn) { e.preventDefault(); e.stopPropagation(); close(true); }
    }, true);
    doc.addEventListener("click", function (e) {
      if (!openBtn) return;
      if (pop.contains(e.target) || openBtn.contains(e.target)) return;
      close(false);
    }, true);
    win.addEventListener("resize", position);
    win.addEventListener("scroll", position, true);
    return pop;
  }
  function position() {
    if (!openBtn || !pop || pop.hidden) return;
    if (!openBtn.isConnected) { close(false); return; } // the control was drawn again
    var b = openBtn.getBoundingClientRect(), vw = doc.documentElement.clientWidth || win.innerWidth, vh = win.innerHeight;
    pop.style.maxWidth = Math.min(360, Math.max(120, vw - 16)) + "px"; // the CSS cap, narrower on a phone
    var p = place(b, pop.offsetWidth, pop.offsetHeight, vw, vh);
    pop.style.left = p.left + "px"; pop.style.top = p.top + "px";
  }
  // A setting's tip title: its human name (label) first and the key small after it; key null when the title
  // already is the key (a setting without a label) or the tip is not a setting's.
  function titleParts(label, key) {
    var l = String(label == null ? "" : label), k = key == null ? "" : String(key);
    return { label: l, key: k && k !== l ? k : null };
  }
  function fill(label, rec, key) {
    while (pop.firstChild) pop.removeChild(pop.firstChild);
    var tp = titleParts(label, key), title = mk("p", "tip-title", tp.label);
    pop.setAttribute("aria-label", "About: " + tp.label + (tp.key ? " (" + tp.key + ")" : ""));
    if (tp.key) title.appendChild(mk("span", "sub muted", tp.key));
    pop.appendChild(title);
    if (rec.why) pop.appendChild(mk("p", "tip-why", rec.why));
    var s = shortText(rec); if (s) pop.appendChild(mk("p", "tip-short", s));
    var rows = moreRows(rec);
    if (rows.length) {
      var more = mk("button", "tip-more linkish", "More"), dl = mk("dl", "tip-rows");
      more.type = "button"; more.setAttribute("aria-expanded", "false"); dl.hidden = true; dl.id = "tip-pop-more"; more.setAttribute("aria-controls", dl.id);
      rows.forEach(function (x) { dl.appendChild(mk("dt", null, x[0])); dl.appendChild(mk("dd", x[0] === "Caution" ? "tip-caution" : null, x[1])); });
      more.addEventListener("click", function () {
        dl.hidden = !dl.hidden; more.setAttribute("aria-expanded", dl.hidden ? "false" : "true");
        more.textContent = dl.hidden ? "More" : "Less"; position();
      });
      pop.appendChild(more); pop.appendChild(dl);
    }
    var LD = win.LoopDocs, target = rec.doc || openDoc; // § 6g: "Learn more →" opens the docs viewer at that page
    var learn = LD && LD.learnLink && target ? LD.learnLink(target, function () { close(false); }) : null;
    if (learn) { var lp = mk("p", "tip-learn"); lp.appendChild(learn); pop.appendChild(lp); }
  }
  // Where the popover lives while open (tips in the Settings dialog once showed nothing): inside the
  // button's open <dialog> when it has one, else the body. A modal dialog sits in the browser's top layer and makes
  // the rest of the page inert, so a popover outside it is drawn under it and cannot be clicked.
  function hostFor(b) {
    var d = b && b.closest ? b.closest("dialog[open]") : null;
    return d || (doc && doc.body) || null;
  }
  function show(b) { // into the button's dialog, then into the top layer above it (Popover API) where the browser has it
    var host = hostFor(b);
    if (host && pop.parentNode !== host) host.appendChild(pop);
    pop.hidden = false;
    if (pop.showPopover) {
      try { if (pop.matches(":popover-open")) pop.hidePopover(); pop.showPopover(); } catch (e) { /* drawn in its dialog */ }
    }
  }
  function hide() {
    if (!pop) return;
    pop.hidden = true;
    if (pop.hidePopover) { try { if (pop.matches(":popover-open")) pop.hidePopover(); } catch (e) { /* already hidden */ } }
  }
  function close(focus) {
    if (!openBtn) return;
    var b = openBtn; openBtn = null;
    b.setAttribute("aria-expanded", "false"); b.removeAttribute("aria-describedby");
    hide();
    if (focus && b.isConnected) b.focus();
  }
  function open(b) {
    ensurePop();
    if (openBtn === b) { close(true); return; }
    close(false);
    var rec = b._tipRec && b._tipRec();
    if (!rec) return;
    openDoc = b._tipDoc || "";
    fill(b._tipLabel, rec, b._tipKey);
    openBtn = b; b.setAttribute("aria-expanded", "true"); b.setAttribute("aria-describedby", pop.id);
    show(b); position();
  }
  // An ⓘ button for one control. rec: a record, a string, or a function returning one (read at open time, so a
  // drawer redrawn with new data shows the current text). opts: {why, into (parent to append to; default after
  // `target`), id, key (a setting's key: shown small after the label in the title)}. Returns the button, or null
  // when there is nothing to say.
  function attach(target, label, rec, opts) {
    if (!doc) return null;
    opts = opts || {};
    var get = typeof rec === "function" ? rec : function () { return rec; };
    if (!withWhy(get(), opts.why)) return null;
    var b = mk("button", "tip-btn", "i"); // drawn as ⓘ by app.css (no font needs the ⓘ glyph)
    b.type = "button"; seq += 1; if (opts.id) b.setAttribute("data-tip", opts.id);
    b.setAttribute("aria-label", "About: " + label); b.setAttribute("aria-expanded", "false");
    b.setAttribute("aria-haspopup", "dialog"); b.setAttribute("aria-controls", "tip-pop");
    b._tipLabel = label; b._tipKey = opts.key || null; b._tipRec = function () { return withWhy(get(), opts.why); };
    b._tipDoc = opts.doc || docFor(opts.id || opts.docId);
    b.addEventListener("click", function (e) { e.preventDefault(); e.stopPropagation(); open(b); });
    if (opts.into) opts.into.appendChild(b);
    else if (target && target.parentNode) target.parentNode.insertBefore(b, target.nextSibling);
    else return null;
    return b;
  }
  function has(node) { return !!(node && node.querySelector && node.querySelector(".tip-btn")); }
  // Every element under root with data-tipkey="<PAGE key>" (and no ⓘ yet) gets its tip; label = aria-label,
  // title or text. For the static HTML controls (time zone, lock, top-bar buttons).
  function decorate(rootEl) {
    if (!doc || !rootEl || !rootEl.querySelectorAll) return 0;
    var n = 0;
    Array.prototype.forEach.call(rootEl.querySelectorAll("[data-tipkey]"), function (c) {
      if (c._tipDone) return;
      var id = c.getAttribute("data-tipkey"), rec = lookup(id);
      if (!rec) return;
      c._tipDone = true;
      var label = c.getAttribute("aria-label") || (c.textContent || "").trim() || id;
      if (attach(c, label, function () { return lookup(id); }, { id: id })) n += 1;
    });
    return n;
  }

  if (doc && win) { // the static controls of every page (time zone, lock, top-bar buttons)
    if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", function () { decorate(doc.body); });
    else win.setTimeout(function () { decorate(doc.body); }, 0);
  }

  return { PAGE: PAGE, FIELDS: FIELDS, normalize: normalize, shortText: shortText, moreRows: moreRows, withWhy: withWhy,
    lookup: lookup, setActionHelp: setActionHelp, docFor: docFor, place: place, attach: attach, has: has, decorate: decorate, close: close,
    hostFor: hostFor, titleParts: titleParts,
    isOpen: function () { return !!openBtn; } };
});
