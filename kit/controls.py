#!/usr/bin/env python3
"""Loopster controls (kit 3.7): the catalogue of owner settings, their validators, the overlay and the CLI.

Design: CONTROLS §§ 1, 7. Precedence, lowest to highest:
kit default < environment < loopster/models.conf < overlay loopster/.state/controls.json.
The machine policy (§ 5, <kit home>/policy.json) is read by every 3.7 runner (`policy runner`).

Usage: python3 -B loopster/controls.py [--loop-dir DIR] get|set|unset|reset|undo|log|preset|show|env|window-next|request|apply|undo-plan|request-cancel|policy ...
Requests (one-off actions that change committed Loopster files) are queued in loopster/.state/requests/ and
applied by a single writer (CONTROLS § 1.4).
Stdlib only.
"""
import sys

sys.dont_write_bytecode = True

import argparse  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import os_compat  # noqa: E402  (OS seams: locks, pids, atomic replace; WINDOWS § 5)

DEFAULT_LADDER = "haiku-low sonnet-medium sonnet-high sonnet-xhigh opus-medium opus-high opus-xhigh fable-high"
TRIAL_PIN_RE_DEFAULT = ("(^|[^a-z])(recon|plan|design|expand|review|audit|verif|record|release|migrat|secur|"
                        "secret|credential|auth|permission|crypt|diagnos)")
OVERLAY_VERSION = 1
SOURCES = ("default", "config", "env", "models.conf", "overlay", "policy")
LOG_MAX = 1024 * 1024           # controls.log rotates past 1 MB (one generation kept)
LOG_TEXT_MAX = 200
OVERLAY_KINDS = ("set", "unset", "reset", "preset", "undo")
UNDOABLE = ("set", "unset", "reset", "preset")
PRESET_NAME_RE = re.compile(r"^[A-Za-z0-9 _-]{1,40}\Z")
# CONTROLS § 7.5; None = clear every overlay value (Balanced), a None value = remove that key
BUILTIN_PRESETS = {
    "Balanced": None,
    "Economy": {"LOOPSTER_CEILING_RUNG": "opus-high", "LOOPSTER_FABLE_FALLBACK": "opus-high", "LOOPSTER_DOWNGRADE_AT": "60",
                "LOOPSTER_STEP_TOKEN_CAP": "3", "LOOPSTER_ESCALATE_BY": "1"},
    "Quality": {"LOOPSTER_FLOOR_RUNG": "opus-medium", "LOOPSTER_CEILING_RUNG": None, "LOOPSTER_DOWNGRADE_AT": "0",
                "LOOPSTER_ESCALATE_BY": "2", "LOOPSTER_RUNG_TRIAL": "off"},
    "Night only": {"LOOPSTER_RUN_WINDOWS": "daily 22:00-07:00", "LOOPSTER_RUN_TZ": None},
    "Protect interactive": {"LOOPSTER_GUARD_WEEKLY": "85", "LOOPSTER_GUARD_5H": "80", "LOOPSTER_DOWNGRADE_AT": "70",
                            "LOOPSTER_CEILING_RUNG": "opus-high"},
}


class ControlError(ValueError):
    """A value, key or change the catalogue refuses. The message is shown to the owner."""


class ConflictError(ControlError):
    """A valid request the current state refuses (no step running, kit is current, nothing to undo …): exit 3,
    HTTP 409 on the web server (CONTROLS § 9)."""


def _k(group, typ, default, since, applies, read_by, **spec):
    return dict(group=group, type=typ, default=default, since=since, applies=applies, read_by=read_by, **spec)


H = 3600
# CONTROLS § 7.2, one entry per row. Ranges: lo/hi (seconds for durations), zero_ok = 0 allowed outside it.
CATALOGUE = {
    "SOFT_LIMIT": _k("Time", "duration", "15m", "≤3.0", "attempt start", "run_worker", lo=60, hi=24 * H),
    "ITERATION_TIMEOUT": _k("Time", "duration", "60m", "≤3.0", "attempt start", "run_worker", lo=300, hi=24 * H),
    # 4.12.1: the safety cap of an attempt whose tests level is `full`; empty = ITERATION_TIMEOUT (FULL-TEST-CAP.md)
    "LOOPSTER_FULL_TEST_TIMEOUT": _k("Time", "duration", "", "4.12.1", "attempt start", "attempt_cap", lo=300,
                                     hi=24 * H, label="Full test time limit"),
    "LOOPSTER_RELATIVE_CAP": _k("Time", "ratio", "0", "3.7", "attempt start", "attempt watchdog", lo=1.0, hi=20.0),
    "LOOPSTER_RELATIVE_CAP_FLOOR": _k("Time", "duration", "20m", "3.7", "attempt start", "attempt watchdog",
                                  lo=60, hi=24 * H),
    "PAUSE_SECONDS": _k("Time", "int", "2", "≤3.0", "next", "end of iteration", lo=0, hi=3600),
    "LOOPSTER_RUN_WINDOWS": _k("Time", "windows", "", "3.7", "wait", "pre_attempt_gate #3"),
    "LOOPSTER_RUN_TZ": _k("Time", "tz", "", "3.7", "wait", "pre_attempt_gate #3"),
    "MAX_ITERATIONS": _k("Runner", "int", "0", "≤3.0", "next", "pre_attempt_gate #1", lo=0, hi=100000),
    # OWNER-UX § 6f (4.5 S008): the step work view keeps each attempt's stream (engine/activity.py keep, after the attempt)
    "LOOPSTER_ACTIVITY_MAX_MB": _k("Runner", "int", "20", "4.5", "next", "activity_keep", lo=1, hi=500, help=dict(
        what="The most stream data kept for one attempt (megabytes before compression) for the step work view.",
        when="Raise it when long steps lose the end of their work feed; lower it to save disk space.",
        effect="From the next attempt on: a longer stream keeps its beginning and its final message, with a note "
               "of what was left out. Streams are kept compressed under loopster/.state/activity/ on this computer only.",
        default="20", range="1-500",
        example="LOOPSTER_ACTIVITY_MAX_MB=50",
        caution="")),
    "LOOPSTER_ACTIVITY_KEEP_DAYS": _k("Runner", "int", "30", "4.5", "next", "activity_keep", lo=0, hi=3650, help=dict(
        what="How many days the kept work stream of each attempt stays for the step work view and the Live screen; "
             "0 keeps every stream.",
        when="Lower it to save disk space; raise it, or set 0, to replay older steps.",
        effect="Checked after every attempt: older streams are removed, a short summary of each and the date it was "
               "removed stay. The running program's streams are always kept. 0 removes nothing.",
        default="30", range="0-3650 (0 = keep every stream)",
        example="LOOPSTER_ACTIVITY_KEEP_DAYS=7",
        caution="A removed stream cannot be replayed again; its summary and the step's commits stay. With 0 the "
                "streams grow without limit (each one capped by LOOPSTER_ACTIVITY_MAX_MB).")),
    # OWNER-UX § 6f.2 (4.5 S009e): the Live screen, watch-only; its routes are token only (view.live)
    "LOOPSTER_LIVE_VIEW": _k("Runner", "enum", "off", "4.5", "next", "server live_gate", choices=("off", "on"),
                             label="Live screen",
                         help=dict(
        what="Whether the web page offers the Live screen: the running step's session as it happens, and a screen "
             "button on every step that shows its whole session.",
        when="Turn it on to watch steps work in the browser; leave it off when nobody watches.",
        effect="At once, on the next page refresh: on shows the Live button and the screen buttons; off hides them "
               "and the Live screen's routes answer 404. It only shows; it never sends anything to a step.",
        default="off", range="off, on",
        example="LOOPSTER_LIVE_VIEW=on",
        caution="The screen needs a token that holds the Live screen permission; secrets in the stream are masked.")),
    # FEATURES § 23.7 (4.10 S022): a provider badge on each listed step; the runners never read it
    "LOOPSTER_PROVIDER_BADGES": _k("Runner", "enum", "auto", "4.10", "next", "web snapshot, status.py, dashboard.py",
                                   choices=("auto", "always", "never"), label="Provider badges",
                                   help=dict(
        what="A badge naming the AI provider that did each step, on the step tree, Finished steps, Timeline, Live "
             "screen, Work tab and the CLI step lines.",
        when="Set always to see the provider in a project that only uses one; never to hide the badges.",
        effect="On the next page refresh or CLI run: auto shows badges only when the project's steps (this program "
               "and archived ones) ran on more than one provider; always shows them in every project; never hides "
               "them.",
        default="auto", range="auto, always, never",
        example="LOOPSTER_PROVIDER_BADGES=always",
        caution="The provider totals (Providers panel, \"Done by provider\") show either way.")),
    "LOOPSTER_LIVE_PARTIAL": _k("Runner", "enum", "off", "4.5", "attempt start", "run_worker", choices=("off", "on"),
                            help=dict(
        what="Whether workers send their text word by word (partial messages), so the Live screen shows it as it is "
             "written.",
        when="Turn it on for a smoother Live screen; leave it off to keep the kept streams small.",
        effect="From the next attempt on, the runner starts Claude Code workers with --include-partial-messages. "
               "The streams grow, and the growth counts toward LOOPSTER_ACTIVITY_MAX_MB.",
        default="off", range="off, on",
        example="LOOPSTER_LIVE_PARTIAL=on",
        caution="Other agents ignore it.")),
    # OWNER-UX § 6.1 (4.7 S001): stage gates. LOOPSTER_QUESTIONS is read by the loopster-program skill at planning time;
    # the runner honours every gate step a program has, whatever it says now. engine/gates.py reads the other two
    # at every gate (a program's `Gate strategy:` / `Gate timeout:` header lines win). Defaults: no gates (3.x).
    "LOOPSTER_QUESTIONS": _k("Runner", "enum", "upfront", "4.7", "next program", "loopster-program skill",
                         choices=("upfront", "gates"), help=dict(
        what="When Claude asks you the planning questions of a new program: all before it starts, or the questions "
             "of each stage when Loopster reaches that stage.",
        when="Choose gates for long programs whose later stages depend on what the first ones show; keep upfront "
             "to answer everything once and let Loopster run alone.",
        effect="For the next program Claude plans. With gates it asks now only what the first stage needs and writes "
               "a stage gate step, with recommended answers, at the start of each later stage. Programs already "
               "planned keep their gates.",
        default="upfront", range="upfront, gates",
        example="LOOPSTER_QUESTIONS=gates",
        caution="")),
    "LOOPSTER_GATE_STRATEGY": _k("Runner", "enum", "wait-then-default", "4.7", "next", "gates.py reach",
                             choices=("wait-then-default", "wait", "continue"), help=dict(
        what="What Loopster does while a stage's questions are open: wait and then take the recommended answers, "
             "wait as long as it takes, or keep running the steps that do not depend on the answers.",
        when="Use wait when every answer matters; continue to keep Loopster busy; wait-then-default so Loopster "
             "never stands still for long.",
        effect="At the next stage gate Loopster reaches; a gate that is already open keeps its strategy. A "
               "program's `Gate strategy:` header line wins over this setting.",
        default="wait-then-default", range="wait-then-default, wait, continue",
        example="LOOPSTER_GATE_STRATEGY=continue",
        caution="With continue, the steps that need the answers wait; when nothing else is left Loopster takes "
                "the recommended answers after LOOPSTER_GATE_TIMEOUT.")),
    "LOOPSTER_GATE_TIMEOUT": _k("Runner", "duration", "12h", "4.7", "next", "gates.py reach", lo=60, hi=30 * 86400,
                            help=dict(
        what="How long Loopster waits for your answers before it takes the recommended ones (only with "
             "wait-then-default).",
        when="Shorten it when you rarely change the recommended answers; lengthen it when you are often away.",
        effect="At the next stage gate Loopster reaches; a gate that is already open keeps its time. A program's "
               "`Gate timeout:` header line wins over this setting.",
        default="12h", range="1m-30d",
        example="LOOPSTER_GATE_TIMEOUT=6h",
        caution="The recommended answer is used for real work; you can still change it before the affected steps "
                "start.")),
    # OWNER-UX § 6k.2 (4.5 S009j): thresholds of the Warnings list (engine/warns.py); shown only, never stop a loop.
    # The plan-usage level is one machine value since 4.5 S009t: the policy key warn_usage_pct (RETIRED below).
    "LOOPSTER_WARN_TIME_PCT": _k("Warnings", "int", "150", "4.5", "next", "warns", lo=100, hi=1000, help=dict(
        what="How long a running step may take, in percent of its expected time (`est:`), before the Warnings "
             "list says it is running long.",
        when="Raise it when steps often run a little over their estimate; lower it to notice slow steps sooner.",
        effect="A step without an expected time gets no such warning. Nothing is stopped.",
        default="150", range="100-1000",
        example="LOOPSTER_WARN_TIME_PCT=200",
        caution="")),
    "LOOPSTER_WARN_TOKENS_PCT": _k("Warnings", "int", "150", "4.5", "next", "warns", lo=100, hi=1000, help=dict(
        what="How many tokens a step may use, in percent of its expected tokens (`tok:`), before the Warnings "
             "list says it uses many tokens.",
        when="Raise it when steps often use a little more than expected; lower it to notice costly steps sooner.",
        effect="Checked for the running step and for the program's finished steps together. A step without "
               "expected tokens gets no such warning. Nothing is stopped.",
        default="150", range="100-1000",
        example="LOOPSTER_WARN_TOKENS_PCT=200",
        caution="")),
    "LOOPSTER_LADDER": _k("Models", "ladder", DEFAULT_LADDER, "≤3.0", "next", "choose_rung, top_rung"),
    "LOOPSTER_DEFAULT_RUNG": _k("Models", "rung", "opus-medium", "≤3.0", "next", "choose_rung 1"),
    "LOOPSTER_FLOOR_RUNG": _k("Models", "rung", "", "≤3.0", "next", "choose_rung 5", empty_ok=True),
    "LOOPSTER_CEILING_RUNG": _k("Models", "rung", "", "3.7", "next", "choose_rung 6, 8, 9, 10", empty_ok=True),
    "LOOPSTER_ALLOWED_RUNGS": _k("Models", "rungs", "", "3.7", "next", "choose_rung 4, 8"),
    "LOOPSTER_ESCALATE": _k("Models", "bool", "1", "≤3.0", "next", "choose_rung 8"),
    "LOOPSTER_ESCALATE_BY": _k("Models", "int", "1", "3.7", "next", "choose_rung 8", lo=1, hi=2),
    "LOOPSTER_FABLE_FALLBACK": _k("Models", "rung", "opus-xhigh", "≤3.0", "next", "choose_rung 10, FORCE_RUNG"),
    "LOOPSTER_MODEL_SELECTION": _k("Models", "bool", "1", "≤3.0", "next", "run_worker"),
    "LOOPSTER_RUNG_TRIAL": _k("Models", "enum", "off", "3.1", "next", "trial_arm, choose_rung 7",
                          choices=("off", "alternate", "all")),
    "LOOPSTER_RUNG_TRIAL_VENDORS": _k("Throughput", "bool", "0", "4.8", "next", "trial_arm"),
    "LOOPSTER_VENDOR_POLICY": _k("Throughput", "enum", "same-vendor-first", "4.8", "next", "choose_rung vendor_choose",
                             choices=("same-vendor-first", "switch-first", "pinned")),
    "LOOPSTER_RUNG_TRIAL_FLOOR": _k("Models", "rung", "sonnet-medium", "3.1", "next", "choose_rung 7"),
    "LOOPSTER_RUNG_TRIAL_PIN_RE": _k("Models", "ere", TRIAL_PIN_RE_DEFAULT, "3.1", "next", "trial_arm"),
    "LOOPSTER_DOWNGRADE_AT": _k("Models", "percent", "0", "3.7", "next", "choose_rung 3"),
    "STALL_LIMIT": _k("Retries", "int", "3", "≤3.0", "next", "stuck_reason", lo=1, hi=20),
    "LOOPSTER_DIAGNOSE": _k("Retries", "bool", "1", "3.7", "next", "step_stuck"),
    "LOOPSTER_TURN_BUDGET": _k("Budget", "int", "50", "3.1", "next", "worker_launch_prep", lo=10, hi=1000,
                           zero_ok=True),
    "LOOPSTER_MAX_CONTINUES": _k("Budget", "int", "4", "3.1", "next", "continue path", lo=0, hi=50),
    "LOOPSTER_STEP_TOKEN_CAP": _k("Budget", "ratio", "0", "3.7", "attempt start", "attempt watchdog", lo=1.0, hi=50.0),
    "LOOPSTER_PROGRAM_TOKEN_BUDGET": _k("Budget", "count", "0", "3.7", "wait", "pre_attempt_gate #4", hi=10 ** 10),
    "LOOPSTER_PROGRAM_COST_BUDGET": _k("Budget", "money", "0", "3.7", "wait", "pre_attempt_gate #4", hi=1000000),
    "LOOPSTER_DAY_TOKEN_CAP": _k("Budget", "count", "0", "3.7", "wait", "pre_attempt_gate #5", hi=10 ** 10),
    "LOOPSTER_DAY_COST_CAP": _k("Budget", "money", "0", "3.7", "wait", "pre_attempt_gate #5", hi=1000000),
    "LOOPSTER_GUARD_WEEKLY": _k("Budget", "percent", "0", "3.7", "wait", "pre_attempt_gate #6"),
    "LOOPSTER_GUARD_5H": _k("Budget", "percent", "0", "3.7", "wait", "pre_attempt_gate #6"),
    "LOOPSTER_GUARD_MAX_AGE": _k("Budget", "duration", "30m", "3.7", "wait", "pre_attempt_gate #6, choose_rung 3",
                             lo=60, hi=24 * H),
    "LIMIT_FALLBACK_WAIT": _k("Budget", "duration", "30m", "≤3.0", "next", "limit_wait_seconds",
                              lo=60, hi=12 * H),
    "LIMIT_MAX_WAITS": _k("Budget", "int", "0", "≤3.0", "next", "usage-limit path", lo=0, hi=1000),
    "FABLE_FALLBACK_WAIT": _k("Budget", "duration", "5h", "≤3.0", "next", "Fable path", lo=0, hi=48 * H),
    "ENV_BACKOFF_MAX": _k("Budget", "duration", "30m", "≤3.0", "next", "env_fault_wait", lo=60, hi=24 * H),
    "LOOPSTER_MIN_FREE_MB": _k("Budget", "int", "2048", "≤3.0", "next", "env_precheck", lo=0, hi=1048576),
    "LOOPSTER_WORKER_LEAN": _k("Worker", "bool", "0", "3.1", "next", "worker_launch_prep"),
    "LOOPSTER_WORKER_MCP": _k("Worker", "names", "", "3.1", "next", "worker_launch_prep"),
    "LOOPSTER_WORKER_CLAUDEAI": _k("Worker", "bool", "1", "3.1", "next", "worker_launch_prep"),
    "LOOPSTER_WORKER_MEMORY": _k("Worker", "bool", "1", "3.1", "next", "worker_launch_prep"),
    "LOOPSTER_WORKER_HOOKS": _k("Worker", "bool", "1", "3.1", "next", "worker_launch_prep"),
    "LOOPSTER_WORKER_PLUGINS_DROP": _k("Worker", "names", "", "3.1", "next", "worker_launch_prep"),
    # FEATURES § 15.5 (S032): brief mode for programs with a brief; 0 = workers read as in 4.1
    "LOOPSTER_BRIEF": _k("Worker", "bool", "1", "4.2", "next", "worker_launch_prep"),
    # FEATURES § 16.5 (S037): project knowledge files (loopster/knowledge/) used when present; 0 = left alone
    "LOOPSTER_KNOWLEDGE": _k("Worker", "bool", "1", "4.2", "next", "worker_launch_prep"),
    # FEATURES § 22.4 (4.10 S004): adopting older projects at a program start (engine/adopt.py); off = 4.9 behaviour
    "LOOPSTER_ADOPT": _k("Worker", "enum", "on", "4.10", "next program",
                         "both runners (advance_program), new_program, installers, doctor, adopt.py",
                         choices=("on", "off"), label="Set up older projects"),
    "LOOPSTER_ADOPT_BRIEF_MIN": _k("Worker", "int", "10", "4.10", "next program", "adopt.py (brief rule 8)",
                                   lo=0, hi=1000, label="Steps before a brief"),
    "LOOPSTER_ADOPT_TIER": _k("Worker", "rung", "t5", "4.10", "next program", "adopt.py brief-step",
                              no_max=True, label="Brief writer tier"),
    # OWNER-UX § 6n (4.7 S008): which tests workers run; engine/testlevel.py resolves a step's level (its
    # `{tests:…}` tag > LOOPSTER_TESTS_AT_REVIEW for review and release steps > LOOPSTER_TESTS), both runners pass it.
    "LOOPSTER_TESTS": _k("Worker", "enum", "smart", "4.7", "next", "tests_prepare",
                     choices=("full", "smart", "changed", "fast", "off"), help=dict(
        what="Which tests workers run in each step: every suite, the fast suites plus the slow ones the step's "
             "changes touch, only the tests for what the step changed, only the fast suites, or none.",
        when="Keep smart for most projects; choose full when every step must prove everything, fast or off to "
             "save time while you test yourself.",
        effect="From the next attempt on: the runner tells the worker the step's level in its prompt and in "
               "LOOPSTER_TESTS_LEVEL. An override (`controls.py override set … --tests`) and then a step's {tests:…} "
               "tag win; review and release steps use LOOPSTER_TESTS_AT_REVIEW.",
        default="smart", range="full, smart, changed, fast, off",
        example="LOOPSTER_TESTS=fast",
        caution="fast and off let defects through until a review or release step runs the tests; the status "
                "table and Settings show them in amber.")),
    "LOOPSTER_TESTS_AT_REVIEW": _k("Worker", "enum", "full", "4.7", "next", "tests_prepare",
                               choices=("full", "smart", "changed", "fast", "off"), help=dict(
        what="Which tests review and release steps run (steps that may insert follow-up steps, and the steps of "
             "a release section).",
        when="Keep full so each review and release proves the whole project; lower it only when you run the "
             "tests yourself.",
        effect="From the next attempt of a review or release step on. An override and then a step's {tests:…} "
               "tag win.",
        default="full", range="full, smart, changed, fast, off",
        example="LOOPSTER_TESTS_AT_REVIEW=full",
        caution="off means nothing in Loopster runs the full suites.")),
    # OWNER-UX § 6n.1 item 5 (4.7 S008b): new_program inserts a "Full test" step S<n>ft (engine/fulltest.py) before
    # a program's docs or release topic, else at the end; off = programs are installed as written.
    "LOOPSTER_TESTS_FINAL": _k("Worker", "enum", "off", "4.7", "next program", "new_program",
                           choices=("off", "program", "build"), help=dict(
        what="Whether new programs get a \"Full test\" step that runs every test suite in full before their docs "
             "or release steps (at the end when they have none): never, in every program, or only in a program "
             "handed to Loopster while no other program waits in the queue (the last of a build).",
        when="Turn it on with LOOPSTER_TESTS=changed: each step runs the tests for what it changed, and one full test "
             "at the end proves the whole project.",
        effect="For programs installed or queued from now on; a running program is not changed. A program that "
               "already has a full test step gets no second one.",
        default="off", range="off, program, build",
        example="LOOPSTER_TESTS_FINAL=program",
        caution="Adds one step per program (build: per build), which costs time and tokens; failures it finds "
                "become fix steps after it.")),
    "LOOPSTER_TESTS_FINAL_RUNG": _k("Worker", "rung", "opus-high", "4.7", "next program", "new_program", help=dict(
        what="The model and effort of the \"Full test\" step.",
        when="Keep it high: the step fixes small failures itself and plans fix steps for the rest.",
        effect="For programs installed or queued from now on.",
        example="LOOPSTER_TESTS_FINAL_RUNG=opus-medium")),
    # FEATURES § 18.1/18.3 (4.7 S016): learned pitfalls. The runner calls engine/pitfalls.py after every attempt
    # that ends (no model call); off = never called (no log line, no state file).
    "LOOPSTER_PITFALLS": _k("Worker", "enum", "on", "4.7", "next", "the runner, after each attempt",
                        choices=("on", "off"), help=dict(
        what="Whether Loopster learns pitfalls: a command that failed the same way in 3 attempts, paired with what "
             "worked instead, is written into loopster/knowledge/facts.md so later workers read it first.",
        when="Keep it on; turn it off when you do not want the runner to add entries to the knowledge files.",
        effect="From the next attempt that ends. A pitfall learned or dropped is committed by the runner, logged "
               "(`pitfall learned:` / `pitfall dropped:`) and added to the owner queue; `loopster pitfalls list` "
               "shows them, `loopster pitfalls drop <anchor>` removes one.",
        default="on", range="on, off",
        example="LOOPSTER_PITFALLS=off",
        caution="Rule-based, no model call. A contradiction (the failing command works later) removes a pitfall "
                "on its own.")),
    "LOOPSTER_PITFALLS_PROPOSE": _k("Worker", "bool", "0", "4.7", "next", "the review prompt line", help=dict(
        what="Whether review steps are asked to propose pitfalls the rules did not pair with a fix (at most 3 per "
             "review, through `loopster pitfalls propose`).",
        when="Turn it on when Loopster keeps repeating a mistake the miner does not catch.",
        effect="From the next review step. A proposal still needs 3 confirmations before it is written.",
        default="0", range="0, 1",
        example="LOOPSTER_PITFALLS_PROPOSE=1",
        caution="Costs tokens at each review step.")),
    # FEATURES § 18.2/18.3 (4.7 S017): the in-session loop guard, a worker hook beside the turn budget (0 = no hook,
    # no variable: the 4.6 worker argv, settings file and environment)
    "LOOPSTER_GUARD": _k("Worker", "bool", "1", "4.7", "next", "worker_launch_prep", help=dict(
        what="Whether each worker gets the in-session repeat guard: a hook that notices when the worker repeats the "
             "same failing command, edits a file back and forth, or fails call after call, and tells it once to "
             "stop and try another way.",
        when="Keep it on; turn it off when a worker must run without extra hooks.",
        effect="From the next attempt. A repeating attempt is logged (`repeat guard: <step> repeating`), shown as a "
               "problem and alert, and its retry is told to take a different approach.",
        default="1", range="0, 1",
        example="LOOPSTER_GUARD=0",
        caution="Rule-based, no model call; it stores only counts and short signatures, never commands or output.")),
    "LOOPSTER_GUARD_REPEATS": _k("Worker", "int", "3", "4.7", "next", "worker_launch_prep", lo=2, hi=20, help=dict(
        what="How many times the same thing must happen before the repeat guard speaks: the same command failing "
             "the same way, or the same file edited back and forth (twice this many failed calls in a row also count).",
        when="Raise it when the guard speaks too early for this project; lower it to catch repeats sooner.",
        effect="From the next attempt.",
        default="3", range="2 to 20",
        example="LOOPSTER_GUARD_REPEATS=4")),
    "LOOPSTER_GUARD_NUDGES": _k("Worker", "int", "1", "4.7", "next", "worker_launch_prep", lo=0, hi=5, help=dict(
        what="How many redirect notes the repeat guard gives in one attempt before it counts the attempt as repeating.",
        when="0 marks an attempt looping at the first sign, without telling the worker.",
        effect="From the next attempt.",
        default="1", range="0 to 5",
        example="LOOPSTER_GUARD_NUDGES=2")),
    "LOOPSTER_GUARD_STOP": _k("Worker", "enum", "off", "4.7", "next", "worker_launch_prep", choices=("off", "on"),
                          help=dict(
        what="Whether a looping attempt ends early: the worker is told to hand off, and the session ends 8 tool "
             "calls later, so the runner retries the step one rung stronger instead of waiting for the safety cap.",
        when="Turn it on when looping workers waste much time or tokens on this project.",
        effect="From the next attempt.",
        default="off", range="off, on",
        example="LOOPSTER_GUARD_STOP=on",
        caution="An ended attempt counts as unfinished, like any other.")),
    # FEATURES § 1.7 (S026): worker sandbox, read by engine/sandbox.py at attempt start; `off` = 3.x argv
    "LOOPSTER_SANDBOX": _k("Safety", "enum", "off", "4.0", "attempt start", "worker_launch_prep",
                       choices=("off", "repo", "strict", "process", "container")),
    "LOOPSTER_SANDBOX_NET": _k("Safety", "domains", "", "4.0", "attempt start", "worker_launch_prep"),
    "LOOPSTER_SANDBOX_READ": _k("Safety", "paths", "", "4.0", "attempt start", "worker_launch_prep"),
    "LOOPSTER_SANDBOX_WRITE": _k("Safety", "paths", "", "4.0", "attempt start", "worker_launch_prep"),
    "LOOPSTER_SANDBOX_DENY": _k("Safety", "paths", "", "4.0", "attempt start", "worker_launch_prep"),
    "LOOPSTER_SANDBOX_IMAGE": _k("Safety", "image", "loopster-worker:4", "4.0", "attempt start", "worker_launch_prep"),
    "LOOPSTER_SANDBOX_ENGINE": _k("Safety", "enum", "auto", "4.0", "attempt start", "worker_launch_prep",
                              choices=("auto", "docker", "podman")),
    "LOOPSTER_SANDBOX_FIREWALL": _k("Safety", "bool", "0", "4.0", "attempt start", "worker_launch_prep"),
    # FEATURES § 2.6 (S030): runner verification, read after each attempt by the outcome path; `off` = 3.x
    "LOOPSTER_VERIFY": _k("Safety", "enum", "off", "4.0", "next", "verify_after_done",
                      choices=("off", "commands", "full")),
    "LOOPSTER_VERIFY_RUNG": _k("Safety", "rung", "sonnet-medium", "4.0", "next", "verify_after_done"),
    "LOOPSTER_VERIFY_TIMEOUT": _k("Safety", "duration", "20m", "4.0", "next", "verify_after_done", lo=60, hi=4 * H),
    "LOOPSTER_VERIFY_SKIP_RE": _k("Safety", "ere", "", "4.0", "next", "verify_after_done"),
    # FEATURES § 3.6 (S032): plan review step S000r inserted by new_program into programs installed or queued later
    "LOOPSTER_PLAN_REVIEW": _k("Safety", "enum", "off", "4.0", "next program", "new_program", choices=("off", "on")),
    "LOOPSTER_PLAN_REVIEW_RUNG": _k("Safety", "rung", "opus-high", "4.0", "next program", "new_program"),
    # FEATURES § 5.8 (S003): parallel steps in worktrees; 1 = the 3.x serial order (`par` / `after:` ignored)
    # 4.13 (CAPACITY.md § 6): auto = as many as the computer has room for; a number is the most at once
    "LOOPSTER_PARALLEL": _k("Throughput", "auto_int", "auto", "4.1", "next", "par_run", lo=1, hi=64,
                            label="Steps at once"),
    "LOOPSTER_WORKTREE_KEEP": _k("Throughput", "bool", "0", "4.1", "next", "par_finish"),
    # FEATURES § 6.8 (S011): other agents; empty LOOPSTER_LIMIT_FALLBACK = a Claude usage limit is waited out (3.x)
    "LOOPSTER_LIMIT_FALLBACK": _k("Throughput", "agentrung", "", "4.1", "next", "fallback_ok, limit wait"),
    "LOOPSTER_LIMIT_FALLBACK_MAX_RUNG": _k("Throughput", "rung", "sonnet-high", "4.1", "next", "fallback_ok"),
    "LOOPSTER_AGENT_PRICES": _k("Throughput", "prices", "", "4.1", "next", "fallback.py price"),
    # FEATURES § 20.3 (4.8 S004): each agent's account; empty = every agent's default (today's environment)
    "LOOPSTER_ACCOUNTS": _k("Throughput", "accounts", "", "4.8", "attempt start", "account_prep (accounts.py launch-env)"),
    # FEATURES § 14.2 (S007): block clock; 0 = off (no blocked.py call, the 4.1 waits)
    "LOOPSTER_BLOCK_AFTER": _k("Throughput", "duration", "5m", "4.2", "next", "block clock (blocked.py tick)",
                           lo=5, hi=24 * H, zero_ok=True),
    # FEATURES § 7.9 (S015): read by engine/notify.py at the next event; LOOPSTER_NOTIFY=off = the runner never calls it
    "LOOPSTER_NOTIFY": _k("Notifications", "enum", "off", "4.1", "next", "notify_bg", choices=("off", "on")),
    "LOOPSTER_NOTIFY_CHANNELS": _k("Notifications", "names", "", "4.1", "next", "notify.py",
                               choices=("ntfy", "telegram", "email", "desktop", "webhook")),
    "LOOPSTER_NOTIFY_EVENTS": _k("Notifications", "names",
                             "program_done all_done stuck deferred owner_queue env_fault runner_stopped "
                             "blocked waiting_blocked gate_open gate_default owner_action signin_expiring looping "
                             "stopped_unexpectedly", "4.1",
                             "next",
                             "notify.py", choices=("step_done", "program_done", "all_done", "stuck", "deferred",
                                                   "owner_queue", "verify_failed", "usage_wait", "env_fault",
                                                   "runner_stopped", "merge_conflict", "limit_fallback",
                                                   "blocked", "skip_ahead", "unblocked", "waiting_blocked",
                                                   "gate_open", "gate_default", "owner_action",
                                                   "signin_expiring", "pitfall_learned", "pitfall_dropped",
                                                   "looping", "stopped_unexpectedly")),
    "LOOPSTER_NOTIFY_DETAIL": _k("Notifications", "enum", "ids", "4.1", "next", "notify.py", choices=("ids", "full")),
    "LOOPSTER_NOTIFY_RATE": _k("Notifications", "int", "6", "4.1", "next", "notify.py", lo=1, hi=60),
    "LOOPSTER_NOTIFY_DIGEST": _k("Notifications", "duration", "1h", "4.1", "next", "notify.py", lo=60, hi=24 * H),
    "LOOPSTER_NOTIFY_QUIET": _k("Notifications", "clockrange", "", "4.1", "next", "notify.py"),
    "LOOPSTER_NOTIFY_LABEL": _k("Notifications", "label", "", "4.1", "next", "notify.py"),
}
RUNG_KEYS = ("LOOPSTER_DEFAULT_RUNG", "LOOPSTER_FLOOR_RUNG", "LOOPSTER_CEILING_RUNG", "LOOPSTER_FABLE_FALLBACK",
             "LOOPSTER_RUNG_TRIAL_FLOOR")

# ---------------------------------------------------------------------------------------------- help records
# OWNER-UX § 6b (4.6 S001): one help record per catalogue key, the single source of the web ⓘ tips, `explain`,
# `show --hints` and the docs. Fields: what (never the label again), when, effect (what happens and when it
# applies), default and range (filled from the catalogue spec by _attach_help), example, caution ("" = none).
# Keys that carry an inline help=dict(...) above keep it.


def _h(what, when, effect, example, caution=""):
    return dict(what=what, when=when, effect=effect, example=example, caution=caution)


_NEXT = "From the next attempt on."
_START = "From the next attempt's start; a running attempt keeps the value it started with."
_WAIT = "Checked before every attempt: while the limit is reached the runner waits and starts no new step."
HELP = {
    "SOFT_LIMIT": _h(
        "How long a step may run before the runner writes in its log that the step is running long.",
        "Match it to the size of your steps: raise it when your steps are planned longer than 15 minutes.",
        _START + " Only a log line and the status change; nothing is stopped.",
        "SOFT_LIMIT=25m"),
    "ITERATION_TIMEOUT": _h(
        "The safety cap of one attempt: a worker still running after this long is killed.",
        "Raise it when long but healthy steps get killed; lower it to stop hung sessions sooner.",
        _START + " A killed attempt counts as a failed attempt and the step is retried. Must be longer than "
        "SOFT_LIMIT.",
        "ITERATION_TIMEOUT=90m",
        "A killed attempt loses its unsaved work in progress and the tokens it used."),
    "LOOPSTER_FULL_TEST_TIMEOUT": _h(
        "The safety cap of an attempt that runs every test suite in full; empty uses ITERATION_TIMEOUT.",
        "Set it when your full test runs take longer than ITERATION_TIMEOUT, so those steps are not killed.",
        _START + " The relative cap and the token cap per step do not stop such an attempt. Must not be below "
        "ITERATION_TIMEOUT.",
        "LOOPSTER_FULL_TEST_TIMEOUT=8h",
        "A hung full-test session is only stopped at this limit."),
    "LOOPSTER_RELATIVE_CAP": _h(
        "Kills an attempt that runs this many times longer than its step's expected time (`est:`); 0 turns it off.",
        "Turn it on to stop runaway steps early instead of waiting for ITERATION_TIMEOUT.",
        _START + " The cap is at least LOOPSTER_RELATIVE_CAP_FLOOR and at most ITERATION_TIMEOUT; a step without "
        "`est:` is not affected.",
        "LOOPSTER_RELATIVE_CAP=3",
        "A killed attempt loses its unsaved work in progress."),
    "LOOPSTER_RELATIVE_CAP_FLOOR": _h(
        "The shortest run time the relative cap (LOOPSTER_RELATIVE_CAP) ever allows an attempt.",
        "Raise it when short steps are killed too soon by the relative cap.",
        _START + " Has no effect while LOOPSTER_RELATIVE_CAP is 0.",
        "LOOPSTER_RELATIVE_CAP_FLOOR=30m"),
    "PAUSE_SECONDS": _h(
        "Seconds the runner rests between the end of one attempt and the start of the next.",
        "Raise it to give the machine or the plan a breather between steps; the default suits most projects.",
        "After the current attempt ends.",
        "PAUSE_SECONDS=30"),
    "LOOPSTER_RUN_WINDOWS": _h(
        "The times of the week when new steps may start; empty means at any time.",
        "Use it to run Loopster only at night, on weekends or outside your working hours.",
        _WAIT + " A step that is already running is never cut off at the end of a window.",
        "LOOPSTER_RUN_WINDOWS=mon-fri 18:00-08:00; sat,sun 00:00-24:00"),
    "LOOPSTER_RUN_TZ": _h(
        "The time zone the run windows (LOOPSTER_RUN_WINDOWS) are read in; empty means the runner's local time.",
        "Set it when the computer's clock zone differs from the zone you think in.",
        _WAIT,
        "LOOPSTER_RUN_TZ=Europe/Berlin"),
    "MAX_ITERATIONS": _h(
        "Stops the runner after this many attempts (exit code 3); 0 means no cap.",
        "Use it for a trial run of a few steps, or to limit an unattended night.",
        "Counted from the runner's start; when the count is reached the runner stops after the attempt.",
        "MAX_ITERATIONS=5"),
    "LOOPSTER_LADDER": _h(
        "The list of model and effort pairs (rungs) this project's Loopster may use, cheapest first; retries climb it.",
        "Change it to remove models your account does not have, or to add another agent's rung.",
        _NEXT + " Every rung setting below must name a rung of this list.",
        "LOOPSTER_LADDER=sonnet-medium sonnet-high opus-medium opus-high opus-xhigh",
        "Higher rungs use more tokens and cost more."),
    "LOOPSTER_DEFAULT_RUNG": _h(
        "The rung a step runs on when its line has no `{rung:…}` tag.",
        "Change it when your untagged steps are usually easier or harder than the default.",
        _NEXT,
        "LOOPSTER_DEFAULT_RUNG=sonnet-high"),
    "LOOPSTER_FLOOR_RUNG": _h(
        "No step runs below this rung, whatever its tag says; empty means no floor.",
        "Set it when cheap rungs keep failing on your project.",
        _NEXT,
        "LOOPSTER_FLOOR_RUNG=sonnet-high",
        "Raises the cost of steps tagged lower."),
    "LOOPSTER_CEILING_RUNG": _h(
        "No step runs above this rung, retries included; empty means no ceiling.",
        "Set it to keep costs down or to save your strongest model for your own sessions.",
        _NEXT,
        "LOOPSTER_CEILING_RUNG=opus-high",
        "A hard step capped too low may fail and end up stuck."),
    "LOOPSTER_ALLOWED_RUNGS": _h(
        "Only these rungs are used; a step tagged with another rung runs on the next allowed rung up, else down.",
        "Use it to skip rungs your account lacks without editing the ladder.",
        _NEXT + " Empty means every rung of the ladder.",
        "LOOPSTER_ALLOWED_RUNGS=sonnet-high opus-high"),
    "LOOPSTER_ESCALATE": _h(
        "Whether an attempt that ends without finishing its step is retried one rung higher (1) or on the "
        "planned rung (0).",
        "Turn it off when you want every step to stay on its planned rung.",
        _NEXT,
        "LOOPSTER_ESCALATE=0"),
    "LOOPSTER_ESCALATE_BY": _h(
        "How many rungs one retry climbs when escalation is on.",
        "Set 2 to reach a strong rung faster on hard projects.",
        _NEXT,
        "LOOPSTER_ESCALATE_BY=2",
        "Climbing faster costs more tokens per retry."),
    "LOOPSTER_FABLE_FALLBACK": _h(
        "The rung used while Fable is at its usage limit; the work goes on there at once.",
        "Change it when you prefer a cheaper or stronger stand-in for Fable.",
        _NEXT,
        "LOOPSTER_FABLE_FALLBACK=opus-high"),
    "LOOPSTER_MODEL_SELECTION": _h(
        "Whether the runner passes a model and effort to Claude Code (1) or leaves Claude Code's own "
        "defaults (0).",
        "Set 0 on an account that cannot pick these models.",
        _NEXT + " With 0 every rung setting is ignored.",
        "LOOPSTER_MODEL_SELECTION=0"),
    "LOOPSTER_RUNG_TRIAL": _h(
        "Tests whether steps do as well one rung below their tag: `alternate` shifts every second eligible "
        "step, `all` every eligible one.",
        "Turn it on to find out whether your tags are higher than they need to be.",
        _NEXT + " A shifted step that fails retries on its own tag; the status table compares the results.",
        "LOOPSTER_RUNG_TRIAL=alternate",
        "Some shifted steps need a second attempt, which costs time."),
    "LOOPSTER_RUNG_TRIAL_VENDORS": _h(
        "Lets the rung trial compare vendors: an eligible step runs every second time on the next candidate of "
        "another vendor in its tier (loopster/tiers.conf) instead of one rung down.",
        "Turn it on when the tier map lists more than one vendor and you want to see which does a tier's steps "
        "better or cheaper.",
        _NEXT + " Only used while LOOPSTER_RUNG_TRIAL is on; the status table compares the results.",
        "LOOPSTER_RUNG_TRIAL_VENDORS=1",
        "A trial attempt on another vendor that fails retries on the tier's first candidate, which costs time."),
    "LOOPSTER_VENDOR_POLICY": _h(
        "Where a retry goes when the tier map (loopster/tiers.conf) lists more than one vendor: `same-vendor-first` "
        "climbs the same vendor's ladder, then the next tier's first allowed candidate; `switch-first` first tries "
        "another vendor in the same tier that the step has not failed on; `pinned` never leaves the first vendor "
        "and waits out its usage limit.",
        "Use `switch-first` when another vendor often succeeds where the first one fails; `pinned` when one step "
        "must never move between vendors (and the usage-limit chain and LOOPSTER_LIMIT_FALLBACK are ignored).",
        _NEXT + " With the default Claude-only tier map every policy gives the same rungs as before.",
        "LOOPSTER_VENDOR_POLICY=switch-first",
        "Switching vendors mid-step can change how a step is done; pinned steps wait out usage limits."),
    "LOOPSTER_RUNG_TRIAL_FLOOR": _h(
        "The rung trial never moves a step below this rung.",
        "Raise it when the trial shifts steps to rungs that are too weak.",
        _NEXT + " Only used while LOOPSTER_RUNG_TRIAL is on.",
        "LOOPSTER_RUNG_TRIAL_FLOOR=sonnet-high"),
    "LOOPSTER_RUNG_TRIAL_PIN_RE": _h(
        "A pattern: steps whose text matches it are never moved by the rung trial (case-insensitive).",
        "Add words for kinds of steps that must stay on their tag, such as security or release steps.",
        _NEXT + " Empty means no step is pinned.",
        "LOOPSTER_RUNG_TRIAL_PIN_RE=(review|release|secur)"),
    "LOOPSTER_DOWNGRADE_AT": _h(
        "When the plan's weekly usage reaches this percent, steps run one rung lower (not below the floor); "
        "0 turns it off.",
        "Set it to stretch the rest of the week's plan when usage runs high.",
        _NEXT + " Needs a recent plan-usage reading (see LOOPSTER_GUARD_MAX_AGE).",
        "LOOPSTER_DOWNGRADE_AT=70"),
    "STALL_LIMIT": _h(
        "How many failed attempts a step may have before it counts as stuck.",
        "Raise it for flaky steps; lower it to give up sooner and save tokens.",
        _NEXT + " A stuck step gets a diagnose step (LOOPSTER_DIAGNOSE) or is deferred to the owner queue.",
        "STALL_LIMIT=4",
        "Every extra attempt uses tokens."),
    "LOOPSTER_DIAGNOSE": _h(
        "Whether a stuck step first gets a diagnose-and-fix step `<id>dx` (1) or is deferred at once (0).",
        "Turn it off when you prefer to look at stuck steps yourself.",
        _NEXT,
        "LOOPSTER_DIAGNOSE=0"),
    "LOOPSTER_TURN_BUDGET": _h(
        "After this many turns a worker is told to hand off; the step goes on in a fresh session on the same "
        "rung. 0 turns it off.",
        "Lower it to keep sessions small and cheap; raise it when steps get cut too often.",
        _NEXT,
        "LOOPSTER_TURN_BUDGET=80"),
    "LOOPSTER_MAX_CONTINUES": _h(
        "How many turn-budget hand-offs one step may have before a further one counts as a failed attempt.",
        "Raise it for steps that legitimately need several sessions.",
        _NEXT,
        "LOOPSTER_MAX_CONTINUES=6"),
    "LOOPSTER_STEP_TOKEN_CAP": _h(
        "Kills an attempt that has used more than this many times its step's expected tokens (`tok:`); 0 turns "
        "it off.",
        "Turn it on to stop runaway steps before they burn a large share of the plan.",
        _START + " A step without `tok:` is not affected.",
        "LOOPSTER_STEP_TOKEN_CAP=3",
        "A killed attempt loses its unsaved work in progress."),
    "LOOPSTER_PROGRAM_TOKEN_BUDGET": _h(
        "The most tokens the whole program may use; above it no new step starts. 0 turns it off.",
        "Set it to cap what one program may spend.",
        _WAIT + " Raise or clear it to let the program go on.",
        "LOOPSTER_PROGRAM_TOKEN_BUDGET=500M"),
    "LOOPSTER_PROGRAM_COST_BUDGET": _h(
        "The most the whole program may cost, in US dollars as the status table prices it; 0 turns it off.",
        "Set it to cap what one program may spend in money terms.",
        _WAIT + " Raise or clear it to let the program go on.",
        "LOOPSTER_PROGRAM_COST_BUDGET=250"),
    "LOOPSTER_DAY_TOKEN_CAP": _h(
        "The most tokens per calendar day; above it no new step starts until the next day. 0 turns it off.",
        "Set it to spread a plan evenly over the days.",
        _WAIT,
        "LOOPSTER_DAY_TOKEN_CAP=200M"),
    "LOOPSTER_DAY_COST_CAP": _h(
        "The most cost per calendar day in US dollars; above it no new step starts until the next day. "
        "0 turns it off.",
        "Set it to limit daily spending.",
        _WAIT,
        "LOOPSTER_DAY_COST_CAP=40"),
    "LOOPSTER_GUARD_WEEKLY": _h(
        "No new step starts while the plan's weekly usage is at or above this percent; 0 turns it off.",
        "Set it to keep room in your plan for your own Claude sessions.",
        _WAIT + " The machine policy's plan guard may set a stricter value.",
        "LOOPSTER_GUARD_WEEKLY=85"),
    "LOOPSTER_GUARD_5H": _h(
        "No new step starts while the plan's 5-hour window is at or above this percent; 0 turns it off.",
        "Set it to keep room in the current session window for your own work.",
        _WAIT + " The machine policy's plan guard may set a stricter value.",
        "LOOPSTER_GUARD_5H=80"),
    "LOOPSTER_GUARD_MAX_AGE": _h(
        "Plan-usage readings older than this are ignored by the guards and the downgrade.",
        "Raise it when usage readings arrive rarely; lower it to act only on fresh readings.",
        _NEXT,
        "LOOPSTER_GUARD_MAX_AGE=1h"),
    "LIMIT_FALLBACK_WAIT": _h(
        "How long the runner waits after a usage-limit message that names no reset time.",
        "Lower it to retry sooner, raise it to waste fewer tries.",
        "At the next usage-limit wait.",
        "LIMIT_FALLBACK_WAIT=1h"),
    "LIMIT_MAX_WAITS": _h(
        "Stops the runner (exit code 6) after this many usage-limit waits in a row; 0 means no cap.",
        "Set it when you prefer Loopster to stop rather than wait out limits for long.",
        "Counted from the next usage-limit wait.",
        "LIMIT_MAX_WAITS=3"),
    "FABLE_FALLBACK_WAIT": _h(
        "How long Fable is skipped after it hit its limit, when no reset time is known.",
        "Lower it to try Fable again sooner.",
        "At the next Fable limit; meanwhile steps run on LOOPSTER_FABLE_FALLBACK.",
        "FABLE_FALLBACK_WAIT=2h"),
    "ENV_BACKOFF_MAX": _h(
        "The longest single wait between two retries of an environment fault (the waits double from 1 minute).",
        "Lower it to notice a fixed fault sooner; raise it to retry less often.",
        "At the next environment-fault wait.",
        "ENV_BACKOFF_MAX=10m"),
    "LOOPSTER_MIN_FREE_MB": _h(
        "Less free disk space than this, in megabytes, counts as an environment fault; 0 turns the check off.",
        "Lower it on a small disk; raise it when builds need much space.",
        "Checked before every attempt; Loopster waits until there is room again.",
        "LOOPSTER_MIN_FREE_MB=4096"),
    "LOOPSTER_WORKER_LEAN": _h(
        "Starts workers with less context: the next five settings choose what a lean worker keeps.",
        "Turn it on to save tokens when your Claude Code setup loads many tools, plugins or memory.",
        _NEXT,
        "LOOPSTER_WORKER_LEAN=1",
        "A lean worker cannot use what it does not load."),
    "LOOPSTER_WORKER_MCP": _h(
        "The MCP servers a lean worker keeps; empty means none.",
        "List the servers your steps really use.",
        _NEXT + " Only used while LOOPSTER_WORKER_LEAN is 1.",
        "LOOPSTER_WORKER_MCP=github playwright"),
    "LOOPSTER_WORKER_CLAUDEAI": _h(
        "Whether a lean worker gets your claude.ai connectors and account skills (1) or not (0).",
        "Set 0 when steps never need them.",
        _NEXT + " Only used while LOOPSTER_WORKER_LEAN is 1.",
        "LOOPSTER_WORKER_CLAUDEAI=0"),
    "LOOPSTER_WORKER_MEMORY": _h(
        "Whether a lean worker loads the auto-memory index (1) or not (0).",
        "Set 0 when the memory holds nothing the steps need.",
        _NEXT + " Only used while LOOPSTER_WORKER_LEAN is 1.",
        "LOOPSTER_WORKER_MEMORY=0"),
    "LOOPSTER_WORKER_HOOKS": _h(
        "Whether a lean worker runs your user and project hooks (1) or not (0); the kit's own turn-budget hook "
        "always runs.",
        "Set 0 when your hooks are meant for interactive sessions only.",
        _NEXT + " Only used while LOOPSTER_WORKER_LEAN is 1.",
        "LOOPSTER_WORKER_HOOKS=0",
        "Hooks that guard against unsafe commands are switched off too."),
    "LOOPSTER_WORKER_PLUGINS_DROP": _h(
        "Plugins (the name before `@`) that lean workers start without.",
        "List plugins that add context but do not help the steps.",
        _NEXT + " Only used while LOOPSTER_WORKER_LEAN is 1.",
        "LOOPSTER_WORKER_PLUGINS_DROP=superpowers"),
    "LOOPSTER_BRIEF": _h(
        "Whether workers read the program's brief (1) instead of the full rules and context files (0).",
        "Set 0 when a brief seems out of date and workers miss something.",
        _NEXT + " Programs without a brief are not affected.",
        "LOOPSTER_BRIEF=0",
        "With 0 every step reads more, which costs more tokens."),
    "LOOPSTER_KNOWLEDGE": _h(
        "Whether the project's knowledge files under loopster/knowledge/ are used and kept current (1) or left "
        "alone (0).",
        "Set 0 when you maintain those files yourself or do not want workers to edit them.",
        _NEXT + " A project without knowledge files is not affected.",
        "LOOPSTER_KNOWLEDGE=0"),
    "LOOPSTER_ADOPT": _h(
        "Build missing knowledge files and briefs for older projects and for programs written without them.",
        "At the next program start, never inside a running program. Keep it on unless you write knowledge "
        "files and briefs yourself.",
        "From the next program start on, `on` first runs the generated program `knowledge-files` when "
        "knowledge files are missing. It also gives a program of LOOPSTER_ADOPT_BRIEF_MIN or more open steps a "
        "first brief-writing step. `off` behaves as 4.9.",
        "LOOPSTER_ADOPT=off",
        "`off` leaves an older project without knowledge files and briefs; turning it on never changes the "
        "active program."),
    "LOOPSTER_ADOPT_BRIEF_MIN": _h(
        "The smallest program (counted in open steps) that gets a brief-writing step; 0 = every program.",
        "Lower it when even small programs should get a brief; raise it to keep briefs for large programs only.",
        "From the next program start on. Only used while LOOPSTER_ADOPT is on.",
        "LOOPSTER_ADOPT_BRIEF_MIN=0",
        "Below about 10 steps a brief costs about as much as it saves."),
    "LOOPSTER_ADOPT_TIER": _h(
        "The tier (or rung) the brief-writing step runs on.",
        "Raise it when briefs come out incomplete; lower it only for small, simple projects.",
        "From the next program start on: the brief-writing step gets this tier (or rung) in its tag. Only used while "
        "LOOPSTER_ADOPT is on.",
        "LOOPSTER_ADOPT_TIER=t5-xhigh",
        "Below t5 a brief is often incomplete, `brief check` fails, and the step retries one rung up. max and "
        "ultra are refused."),
    "LOOPSTER_SANDBOX": _h(
        "How tightly workers are confined: `off` none, `repo` writes only in the repository, `strict` reads "
        "limited too, `process` the whole worker, `container` a Docker or Podman container.",
        "Turn it on when steps run commands you do not fully trust, or on a machine with private files.",
        _START + " The status shows the mode each attempt ran in.",
        "LOOPSTER_SANDBOX=repo",
        "Stricter modes can block tools a step needs (network, caches outside the repository); add them with "
        "LOOPSTER_SANDBOX_NET, _READ and _WRITE."),
    "LOOPSTER_SANDBOX_NET": _h(
        "The hosts shell commands in the sandbox may reach; `*` means any host, empty means none.",
        "Add the package registries and services your steps download from.",
        _START + " Only used while LOOPSTER_SANDBOX is on.",
        "LOOPSTER_SANDBOX_NET=pypi.org *.github.com",
        "`*` lets commands send data anywhere."),
    "LOOPSTER_SANDBOX_READ": _h(
        "Extra folders a worker may read in the `strict` mode.",
        "Add folders outside the repository that steps must read, such as a shared data folder.",
        _START,
        "LOOPSTER_SANDBOX_READ=/data/shared"),
    "LOOPSTER_SANDBOX_WRITE": _h(
        "Extra folders a sandboxed worker may write to, besides the repository.",
        "Add cache or output folders that your build tools write outside the repository.",
        _START,
        "LOOPSTER_SANDBOX_WRITE=~/.cache/pip",
        "A writable folder can be changed or emptied by a step."),
    "LOOPSTER_SANDBOX_DENY": _h(
        "Extra folders a sandboxed worker may never read, added to the built-in list of private folders.",
        "Add folders that hold secrets or private files.",
        _START,
        "LOOPSTER_SANDBOX_DENY=~/private"),
    "LOOPSTER_SANDBOX_IMAGE": _h(
        "The container image workers run in when LOOPSTER_SANDBOX is `container`.",
        "Change it to an image with the tools your project builds with.",
        _START,
        "LOOPSTER_SANDBOX_IMAGE=my-worker:1"),
    "LOOPSTER_SANDBOX_ENGINE": _h(
        "The container program of the `container` mode: `auto` picks Docker or Podman, whichever is found.",
        "Set it when both are installed and you want a particular one.",
        _START,
        "LOOPSTER_SANDBOX_ENGINE=podman"),
    "LOOPSTER_SANDBOX_FIREWALL": _h(
        "Whether the container blocks every network address except LOOPSTER_SANDBOX_NET and the Claude API (1).",
        "Turn it on for the strongest network limit in the `container` mode.",
        _START,
        "LOOPSTER_SANDBOX_FIREWALL=1",
        "Steps that download from unlisted hosts fail."),
    "LOOPSTER_VERIFY": _h(
        "Whether the runner checks a finished step itself: `commands` reruns its Verify commands, `full` also "
        "asks a verifier session; `off` trusts the worker.",
        "Turn it on when you want proof that each step really passes its checks.",
        "After each step the worker marks done; a failed check reopens the step.",
        "LOOPSTER_VERIFY=commands",
        "`full` starts an extra session per step, which costs tokens."),
    "LOOPSTER_VERIFY_RUNG": _h(
        "The model and effort of the verifier session in the `full` mode.",
        "Raise it when the verifier misses problems; lower it to save tokens.",
        _NEXT,
        "LOOPSTER_VERIFY_RUNG=opus-medium"),
    "LOOPSTER_VERIFY_TIMEOUT": _h(
        "The time limit of each checked command and of the verifier session.",
        "Raise it when slow test suites time out during verification.",
        _NEXT,
        "LOOPSTER_VERIFY_TIMEOUT=40m"),
    "LOOPSTER_VERIFY_SKIP_RE": _h(
        "A pattern: steps whose text matches it are not verified; empty means every step is.",
        "Skip steps whose checks cannot run again, such as release or install steps.",
        _NEXT,
        "LOOPSTER_VERIFY_SKIP_RE=(release|install)"),
    "LOOPSTER_PLAN_REVIEW": _h(
        "Whether new programs start with a plan review step `S000r` that checks and fixes the plan first.",
        "Turn it on to catch unclear or oversized steps before the work starts.",
        "For programs installed or queued from now on; a running program is not changed.",
        "LOOPSTER_PLAN_REVIEW=on",
        "Adds one step per program, which costs time and tokens."),
    "LOOPSTER_PLAN_REVIEW_RUNG": _h(
        "The model and effort of the plan review step.",
        "Lower it for small programs; keep it high for large or risky ones.",
        "For programs installed or queued from now on.",
        "LOOPSTER_PLAN_REVIEW_RUNG=opus-medium"),
    "LOOPSTER_PARALLEL": _h(
        "How many steps may run at the same time. Automatic looks at the free memory, processors and disk before "
        "each step and starts as many as fit. A number is the most at once; the computer is still checked. 1 runs "
        "one step after the other.",
        "Set a number to use less of the computer or of your plan; set 1 to run the steps strictly in order.",
        _NEXT + " Steps that are running finish first. Steps that depend on each other still wait for each other, "
        "and the machine policy's worker limit still holds.",
        "LOOPSTER_PARALLEL=3",
        "More steps at once use the plan allowance faster."),
    "LOOPSTER_WORKTREE_KEEP": _h(
        "Whether a parallel step's working copy and branch are kept after it is merged (1).",
        "Turn it on only to look into a problem with parallel steps.",
        _NEXT,
        "LOOPSTER_WORKTREE_KEEP=1",
        "Kept copies take disk space until you remove them."),
    "LOOPSTER_LIMIT_FALLBACK": _h(
        "Another agent's rung that runs cheap, checkable steps while Claude waits out a usage limit; empty "
        "means wait.",
        "Set it when you have another agent set up and want Loopster to keep going during limits.",
        "At the next usage limit.",
        "LOOPSTER_LIMIT_FALLBACK=codex:gpt-6.2-sol-medium",
        "The other agent's usage may cost money."),
    "LOOPSTER_ACCOUNTS": _h(
        "Which account each agent uses: `<agent>=<label>` items from `loopster accounts list`; an agent not named "
        "uses its default account (the environment the runner started with).",
        "Set it when you have more than one account of an agent and want this project to use a certain one.",
        "From the next attempt. A label that is later removed stops the step with an environment fault; it never "
        "falls back to another account.",
        "LOOPSTER_ACCOUNTS=claude=work codex=codex-team",
        "Only names are stored: the folder and the key variable live in accounts.conf, the key in your environment."),
    "LOOPSTER_LIMIT_FALLBACK_MAX_RUNG": _h(
        "The highest planned rung a step may have to run on the limit fallback agent.",
        "Lower it to hand only easy steps to the other agent.",
        _NEXT,
        "LOOPSTER_LIMIT_FALLBACK_MAX_RUNG=sonnet-medium"),
    "LOOPSTER_AGENT_PRICES": _h(
        "Prices for agents that report no cost: `<agent>:<model>=<in>/<out>[/<cached>]` in $ per million "
        "tokens.",
        "Set it so the status table can price other agents' work.",
        "In the next status report.",
        "LOOPSTER_AGENT_PRICES=codex:gpt-6.2-sol=1.25/10"),
    "LOOPSTER_BLOCK_AFTER": _h(
        "How long Loopster waits on one step with a problem only it has before it sets the step aside and "
        "runs steps that do not depend on it; 0 means wait.",
        "Lower it to keep Loopster busy sooner; set 0 to always wait on the step.",
        _NEXT + " A set-aside step is checked again later and runs once its problem is gone.",
        "LOOPSTER_BLOCK_AFTER=15m"),
    "LOOPSTER_NOTIFY": _h(
        "Whether this project's events are sent to your notification channels.",
        "Turn it on to hear about stuck steps or a finished program away from the computer.",
        "At the next event. Channels are set up once per machine (`loopster notify setup <channel>`).",
        "LOOPSTER_NOTIFY=on",
        "Messages leave this computer; LOOPSTER_NOTIFY_DETAIL=full also sends step titles."),
    "LOOPSTER_NOTIFY_CHANNELS": _h(
        "Which notification channels to use; empty means every channel set up on this machine.",
        "List one channel when you want, say, only desktop messages from this project.",
        "At the next event.",
        "LOOPSTER_NOTIFY_CHANNELS=ntfy desktop"),
    "LOOPSTER_NOTIFY_EVENTS": _h(
        "Which events send a message.",
        "Add `step_done` to follow every step; remove events you do not need.",
        "At the next event.",
        "LOOPSTER_NOTIFY_EVENTS=program_done stuck env_fault"),
    "LOOPSTER_NOTIFY_DETAIL": _h(
        "How much a message says: `ids` only ids and counts, `full` also the step title and the reason.",
        "Use `full` when the channel is private to you.",
        "At the next event.",
        "LOOPSTER_NOTIFY_DETAIL=full",
        "`full` sends project text to the channel's service."),
    "LOOPSTER_NOTIFY_RATE": _h(
        "The most messages per hour per channel; events above it are sent later as one summary.",
        "Lower it when messages come too often.",
        "At the next event.",
        "LOOPSTER_NOTIFY_RATE=3"),
    "LOOPSTER_NOTIFY_DIGEST": _h(
        "The shortest gap between two summaries of held events.",
        "Raise it to get fewer summary messages.",
        "At the next summary.",
        "LOOPSTER_NOTIFY_DIGEST=3h"),
    "LOOPSTER_NOTIFY_QUIET": _h(
        "Quiet hours: events in this time are held and sent as one summary at its end; empty means none.",
        "Set it to sleep undisturbed.",
        "At the next event.",
        "LOOPSTER_NOTIFY_QUIET=22:00-07:00"),
    "LOOPSTER_NOTIFY_LABEL": _h(
        "The name messages use for this project; empty means the repository folder name.",
        "Set a short, clear name when several projects send messages.",
        "At the next event.",
        "LOOPSTER_NOTIFY_LABEL=shop site"),
}


def help_range(spec):
    """Plain allowed-values text of one catalogue spec (the `range` field of its help record)."""
    t = spec["type"]
    if t in ("enum", "names") and spec.get("choices"):
        return ", ".join(spec["choices"])
    if t == "bool":
        return "0 (off), 1 (on)"
    if t == "percent":
        return "0-100 (0 = off)"
    if t in ("count", "money"):
        return "0 (off) or up to " + ("10G" if spec.get("hi") == 10 ** 10 else str(spec.get("hi")))
    if t == "auto_int":
        return f"auto, or {spec['lo']}-{spec['hi']}"
    if spec.get("lo") is not None or spec.get("hi") is not None:
        return _range_text(spec).replace("–", "-")
    return {"rung": "a rung of LOOPSTER_LADDER or a tier t1-t6" + (", or empty" if spec.get("empty_ok") else "")
            + (" (not max or ultra)" if spec.get("no_max") else ""),
            "rungs": "rungs of LOOPSTER_LADDER, or empty", "ladder": "1-12 rungs, cheapest first",
            "windows": "<days> HH:MM-HH:MM entries separated by ;, or empty", "tz": "UTC or a zone name, or empty",
            "names": "names separated by spaces, or empty", "ere": "a regular expression, or empty",
            "domains": "host names, *.<domain> or *, or empty", "paths": "absolute folders, or empty",
            "image": "a container image name", "agentrung": "[<agent>:]<model>[-<effort>], or empty",
            "clockrange": "HH:MM-HH:MM, or empty", "label": "up to 40 characters, or empty",
            "prices": "<agent>:<model>=<in>/<out>[/<cached>] items, or empty",
            "accounts": "<agent>=<label> items, or empty"}.get(t, "")


def _attach_help():
    for key, spec in CATALOGUE.items():
        rec = dict(spec.get("help") or HELP[key])
        rec.setdefault("default", spec["default"])
        rec.setdefault("range", help_range(spec))
        rec.setdefault("caution", "")
        spec["help"] = rec


# ---------------------------------------------------------------------------------------------- validators

FORBIDDEN = re.compile(r'[\n\r\x00"`$\\]')
FORBIDDEN_ERE = re.compile(r"[\n\r\x00']")
ACCOUNTS_ITEM_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}=[a-z0-9][a-z0-9_-]{0,31}$")
PRICE_RE = re.compile(r"^[A-Za-z0-9._:/@+-]+=[0-9]+(\.[0-9]+)?/[0-9]+(\.[0-9]+)?(/[0-9]+(\.[0-9]+)?)?$")
DURATION_RE = re.compile(r"^([0-9]{1,6})([smhd]?)$")
INT_RE = re.compile(r"^[0-9]{1,9}$")
RATIO_RE = re.compile(r"^[0-9]{1,2}(\.[0-9])?$")
COUNT_RE = re.compile(r"^([0-9]{1,9})([kMG]?)$")
CLOCKRANGE_RE = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])-([01][0-9]|2[0-3]):([0-5][0-9])$")
LABEL_RE = re.compile(r"^[A-Za-z0-9 _.:@-]{1,40}$")
MONEY_RE = re.compile(r"^[0-9]{1,7}(\.[0-9]{1,2})?$")
# a Claude rung (3.x) or `<agent>:<model>[-<effort>]` of another agent (FEATURES § 6.4; engine/common.py split_rung)
RUNG_RE = re.compile(r"^(?:[a-z]+-(low|medium|high|xhigh)|[a-z][a-z0-9_-]{0,31}:[A-Za-z0-9._:/@+-]{1,100})\Z")
# a tier (FEATURES § 21.1): t1 … t6, optionally with an effort of the shared scale (§ 21.2); engine/tiers.py TIER_RE
TIER_RE = re.compile(r"^t[1-6](?:-(none|low|medium|high|xhigh))?\Z")
NAME_RE = re.compile(r"^[A-Za-z0-9_.:@-]{1,64}\Z")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
DOMAIN_RE = re.compile(rf"^(?:\*\.)?{LABEL}(?:\.{LABEL})*(?::([0-9]{{1,5}}))?\Z")
PATH_RE = re.compile(r"^(?:~|~/.*|/.*|[A-Za-z]:/.*)\Z")
IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:@-]{0,199}\Z")
WINDOW_RE = re.compile(r"^(\S+) ([0-9]{2}):([0-9]{2})-([0-9]{2}):([0-9]{2})$")
UNIT = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}


def duration_secs(value):
    m = DURATION_RE.match(value)
    if not m:
        raise ControlError(f"not a duration (e.g. 15m, 2h, 90): {value!r}")
    return int(m.group(1)) * UNIT[m.group(2)]


def _fmt_secs(s):
    for u, n in (("h", 3600), ("m", 60)):
        if s and s % n == 0:
            return f"{s // n}{u}"
    return f"{s}s"


def _range_check(num, spec, shown):
    lo, hi = spec.get("lo"), spec.get("hi")
    if num == 0 and spec.get("zero_ok"):
        return
    if (lo is not None and num < lo) or (hi is not None and num > hi):
        raise ControlError(f"out of range ({shown}): allowed {_range_text(spec)}")


def _range_text(spec):
    t = spec["type"]
    lo, hi = spec.get("lo"), spec.get("hi")
    if t == "duration":
        r = f"{_fmt_secs(lo) if lo else '0'}–{_fmt_secs(hi)}"
    else:
        r = f"{lo if lo is not None else 0}–{hi}"
    return ("0, " + r) if spec.get("zero_ok") or t == "ratio" else r


_attach_help()   # needs _range_text


def _days(spec):
    if spec == "daily":
        return set(range(7))
    out = set()
    for part in spec.split(","):
        if "-" in part:
            a, _, b = part.partition("-")
            if a not in DAYS or b not in DAYS:
                raise ControlError(f"bad day range {part!r}")
            i, j = DAYS.index(a), DAYS.index(b)
            out.update(range(i, j + 1) if i <= j else list(range(i, 7)) + list(range(0, j + 1)))
        elif part in DAYS:
            out.add(DAYS.index(part))
        else:
            raise ControlError(f"bad day {part!r} (daily, mon…sun, mon-fri, sat,sun)")
    return out


def parse_windows(value):
    """'mon-fri 09:00-17:00;daily 22:00-07:00' -> [(days set, start min, end min)]."""
    if value == "":
        return []
    entries = value.split(";")
    if len(entries) > 14:
        raise ControlError("at most 14 windows")
    out = []
    for e in entries:
        m = WINDOW_RE.match(e)
        if not m:
            raise ControlError(f"bad window {e!r} (format: <days> HH:MM-HH:MM)")
        days = _days(m.group(1))
        sh, sm, eh, em = (int(m.group(i)) for i in range(2, 6))
        if sh > 23 or sm > 59 or em > 59 or eh > 24 or (eh == 24 and em):
            raise ControlError(f"bad time in window {e!r}")
        start, end = sh * 60 + sm, eh * 60 + em
        if start == end:
            raise ControlError(f"empty window {e!r}")
        out.append((days, start, end))
    return out


def window_next(windows, tz="", now=None):
    """0 when NOW (epoch, default the current time) lies inside a run window, or no window is set; else the
    epoch of the next window start. Days and times are read in TZ (an IANA name or UTC; empty = local time).
    A window whose end is before its start runs across midnight and belongs to its start day."""
    import datetime as dt
    entries = parse_windows(windows)
    if not entries:
        return 0
    _check_tz(tz)
    now = int(time.time() if now is None else now)
    zone = None
    if tz == "UTC":
        zone = dt.timezone.utc   # no zoneinfo data needed (Windows has no tzdata unless the package is installed)
    elif tz:
        from zoneinfo import ZoneInfo
        zone = ZoneInfo(tz)
    today = dt.datetime.fromtimestamp(now, zone).date()
    best = None
    for off in range(-1, 9):
        d = today + dt.timedelta(days=off)
        midnight = dt.datetime(d.year, d.month, d.day, tzinfo=zone)
        for days, start, end in entries:
            if d.weekday() not in days:
                continue
            s = int((midnight + dt.timedelta(minutes=start)).timestamp())
            e = int((midnight + dt.timedelta(minutes=end if end > start else end + 1440)).timestamp())
            if s <= now < e:
                return 0
            if s > now and (best is None or s < best):
                best = s
    return best


def _check_tz(value):
    if value in ("", "UTC"):
        return
    if not re.match(r"^[A-Za-z][A-Za-z0-9_+-]*(/[A-Za-z0-9_+-]+){0,2}$", value):
        raise ControlError(f"not a time zone: {value!r}")
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(value)
    except Exception:
        raise ControlError(f"unknown time zone: {value!r}") from None


_ERE_WARNED = False
POSIX_CLASSES = {"alpha": "a-zA-Z", "digit": "0-9", "alnum": "a-zA-Z0-9", "upper": "A-Z", "lower": "a-z",
                 "space": r" \t\n\r\f\v", "blank": r" \t", "punct": r"!-/:-@\[-`{-~", "xdigit": "0-9A-Fa-f",
                 "cntrl": r"\x00-\x1f\x7f", "print": r" -~", "graph": r"!-~", "word": r"\w"}


def _git_exec_path():
    """`git --exec-path` ('' when git cannot say). Tests replace it."""
    try:
        r = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, encoding="utf-8", timeout=10,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def _git_grep_exe():
    """Git for Windows' own grep.exe (<git root>/usr/bin/grep.exe; exec path <git root>/<mingw64>/libexec/git-core)."""
    ep = _git_exec_path()
    if not ep:
        return None
    for up in list(Path(ep).parents)[:4]:
        g = up / "usr" / "bin" / "grep.exe"
        if g.is_file():
            return str(g)
    return None


def _check_ere_python(value):
    """No grep on this machine: Python re on the pattern with the POSIX bracket classes translated."""
    global _ERE_WARNED
    if not _ERE_WARNED:
        _ERE_WARNED = True
        print("controls: warning: Git's grep.exe not found; extended regexes are checked with Python re "
              "(close to, not exactly, grep -E)", file=sys.stderr)

    def cls(m):
        if m.group(1) not in POSIX_CLASSES:
            raise ControlError(f"invalid extended regex: unknown character class [:{m.group(1)}:]")
        return POSIX_CLASSES[m.group(1)]
    try:
        re.compile(re.sub(r"\[:([A-Za-z]*):\]", cls, value))
    except re.error as e:
        raise ControlError(f"invalid extended regex: {e}") from None


def _check_ere(value):
    if len(value) > 400:
        raise ControlError("pattern longer than 400 characters")
    grep = "grep"
    if os_compat.IS_WINDOWS:
        grep = _git_grep_exe()
        if not grep:
            return _check_ere_python(value)
    try:
        r = subprocess.run([grep, "-E", "-e", value], input="", capture_output=True, text=True, encoding="utf-8", timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        raise ControlError(f"cannot check the pattern: {e}") from None
    if r.returncode == 2:
        raise ControlError(f"invalid extended regex: {r.stderr.strip()[:200]}")


# Settings that left the catalogue: an old overlay value is ignored without an error (the key says where it went).
RETIRED = {"LOOPSTER_WARN_USAGE_PCT": "machine policy warn_usage_pct (4.5 S009t)"}


def validate_value(key, value, ladder=None):
    """Return the normalised value of KEY or raise ControlError. LADDER is the platform's effective ladder."""
    spec = CATALOGUE.get(key)
    if spec is None:
        raise ControlError(f"unknown key {key!r} (not in the controls catalogue)")
    if not isinstance(value, str):
        raise ControlError(f"{key}: value must be a string")
    t = spec["type"]
    bad = FORBIDDEN_ERE if t == "ere" else FORBIDDEN
    if bad.search(value) or (t == "ere" and re.search(r"[\n\r\x00$`]", value)):
        raise ControlError(f"{key}: value holds a forbidden character")
    ladder = list(ladder) if ladder is not None else DEFAULT_LADDER.split()
    try:
        return _validate(spec, value, ladder)
    except ControlError as e:
        raise ControlError(f"{key}: {e}") from None


def _validate(spec, value, ladder):
    t = spec["type"]
    if t == "duration":
        if value == "" and spec.get("default") == "":   # 4.12.1: an empty default means "not set"
            return ""
        _range_check(duration_secs(value), spec, value)
        # normalised to what runner.sh `to_seconds` reads: no `d` suffix, no leading zero (bash octal)
        n, unit = DURATION_RE.match(value).groups()
        return f"{int(n) * 24}h" if unit == "d" else f"{int(n)}{unit}"
    elif t in ("int", "percent"):
        if not INT_RE.match(value):
            raise ControlError(f"not a whole number: {value!r}")
        if t == "percent":
            spec = dict(spec, lo=0, hi=100)
        _range_check(int(value), spec, value)
        return str(int(value))
    elif t == "auto_int":        # 4.13: `auto` (any case) or a whole number in its range
        if value.lower() == "auto":
            return "auto"
        if not INT_RE.match(value) or not spec["lo"] <= int(value) <= spec["hi"]:
            raise ControlError(f"must be auto or a whole number from {spec['lo']} to {spec['hi']}")
        return str(int(value))
    elif t == "ratio":
        if not (value == "0" or RATIO_RE.match(value)):
            raise ControlError(f"not a ratio (0, or e.g. 2.5): {value!r}")
        if float(value) != 0:
            _range_check(float(value), spec, value)
    elif t == "count":
        m = COUNT_RE.match(value)
        if not m:
            raise ControlError(f"not a token count (e.g. 200M): {value!r}")
        n = int(m.group(1)) * {"": 1, "k": 10 ** 3, "M": 10 ** 6, "G": 10 ** 9}[m.group(2)]
        if n > spec["hi"]:
            raise ControlError(f"above the maximum {spec['hi'] // 10 ** 9}G")
        return f"{int(m.group(1))}{m.group(2)}"
    elif t == "money":
        if not MONEY_RE.match(value):
            raise ControlError(f"not an amount in dollars (e.g. 12.50): {value!r}")
        if float(value) > spec["hi"]:
            raise ControlError(f"above the maximum {spec['hi']}")
    elif t == "bool":
        if value not in ("0", "1"):
            raise ControlError("must be 0 or 1")
    elif t == "enum":
        if value not in spec["choices"]:
            raise ControlError(f"must be one of {', '.join(spec['choices'])}")
    elif t == "rung":
        if value == "" and spec.get("empty_ok"):
            return value
        if spec.get("no_max") and re.search(r"(^|-)(max|ultra)\Z", value):   # § 22.4: plan_lint E5
            raise ControlError(f"rung {value!r}: max and ultra are not allowed here")
        if value not in ladder and not TIER_RE.match(value):   # § 21.1: every rung setting also takes a tier
            raise ControlError(f"rung {value!r} is not in the ladder ({' '.join(ladder)}) or a tier t1 … t6")
    elif t == "rungs":
        rungs = value.split()
        if value != "" and not rungs:
            raise ControlError("empty rung list")
        if len(set(rungs)) != len(rungs):
            raise ControlError("duplicate rung")
        for r in rungs:
            if r not in ladder:
                raise ControlError(f"rung {r!r} is not in the ladder")
        return " ".join(r for r in ladder if r in rungs)
    elif t == "ladder":
        rungs = value.split(" ")
        if not 1 <= len(rungs) <= 12 or any(not RUNG_RE.match(r) for r in rungs):
            raise ControlError("1–12 rungs like opus-high or codex:gpt-6.2-sol-medium, separated by one space")
        if len(set(rungs)) != len(rungs):
            raise ControlError("duplicate rung")
    elif t == "windows":
        parse_windows(value)
    elif t == "tz":
        _check_tz(value)
    elif t == "names":
        names = [n for n in re.split(r"[ ,]+", value) if n]
        if len(names) > 32:
            raise ControlError("at most 32 names")
        for n in names:
            if not NAME_RE.match(n):
                raise ControlError(f"bad name {n!r}")
            if spec.get("choices") and n not in spec["choices"]:
                raise ControlError(f"{n!r} is not one of {' '.join(spec['choices'])}")
        return " ".join(names)
    elif t == "ere":
        _check_ere(value)
    elif t == "domains":
        return check_domains(value)
    elif t == "paths":
        return check_paths(value)
    elif t == "agentrung":   # a rung of any agent, or empty (FEATURES § 6.4); the agent is checked at run time
        if value and not RUNG_RE.match(value):
            raise ControlError(f"not a rung like sonnet-high or codex:gpt-6.2-sol-medium: {value!r}")
    elif t == "prices":
        for item in value.split():
            if not PRICE_RE.match(item):
                raise ControlError(f"price {item!r}: <agent>:<model>=<in>/<out>[/<cached>] in $ per million tokens")
        return " ".join(value.split())
    elif t == "accounts":   # <agent>=<label> … (FEATURES § 20.3); that the labels exist is checked by set_value
        seen = set()
        for item in value.split():
            if not ACCOUNTS_ITEM_RE.match(item):
                raise ControlError(f"{item!r}: <agent>=<label> expected, e.g. claude=work codex=codex-team")
            agent = item.split("=", 1)[0]
            if agent in seen:
                raise ControlError(f"agent {agent} named twice")
            seen.add(agent)
        return " ".join(value.split())
    elif t == "clockrange":   # HH:MM-HH:MM or empty (FEATURES § 7.3 quiet hours)
        m = CLOCKRANGE_RE.match(value)
        if value and not (m and int(m.group(1)) < 24 and int(m.group(3)) < 24):
            raise ControlError(f"not a clock range like 22:00-07:00: {value!r}")
    elif t == "label":   # one short name (FEATURES § 7.6 LOOPSTER_NOTIFY_LABEL)
        if value and not LABEL_RE.match(value):
            raise ControlError("letters, digits, space and _ . : @ - only, at most 40 characters")
    elif t == "image":
        if not IMAGE_RE.match(value):
            raise ControlError(f"not a container image name (e.g. loopster-worker:4): {value!r}")
    else:  # pragma: no cover - catalogue bug
        raise ControlError(f"unknown type {t}")
    return value


def check_domains(value):
    """FEATURES § 0.3 `domains`: host names, `*.example.com`, `host:port`, or the single value `*`."""
    items = [d for d in re.split(r"[ ,]+", value) if d]
    if items == ["*"]:
        return "*"
    if len(items) > 64:
        raise ControlError("at most 64 hosts")
    for d in items:
        m = DOMAIN_RE.match(d)
        if not m:
            raise ControlError(f"not a host name (e.g. github.com, *.github.com, host:8080; * alone = any): {d!r}")
        if m.group(1) is not None and not 1 <= int(m.group(1)) <= 65535:
            raise ControlError(f"port out of range: {d!r}")
    return " ".join(items)


def check_paths(value):
    """FEATURES § 0.3 `paths`: absolute paths (`/…`, `C:/…`) or `~/…`, space-separated; no `.` or `..` part."""
    items = value.split()
    if len(items) > 64:
        raise ControlError("at most 64 paths")
    for p in items:
        if not PATH_RE.match(p):
            raise ControlError(f"not an absolute path or ~/…: {p!r}")
        if any(part in (".", "..") for part in p.split("/")):
            raise ControlError(f"no . or .. parts allowed: {p!r}")
    return " ".join(items)


def rule_violations(values):
    """Cross-key rules (§ 7.1) on a dict of effective values; returns a list of messages."""
    out = []
    ladder = values.get("LOOPSTER_LADDER", DEFAULT_LADDER).split()
    pos = {r: i for i, r in enumerate(ladder)}
    for k in RUNG_KEYS:
        v = values.get(k, "")
        if v and v not in pos:
            out.append(f"{k}={v} is not in the ladder")
    for r in values.get("LOOPSTER_ALLOWED_RUNGS", "").split():
        if r not in pos:
            out.append(f"LOOPSTER_ALLOWED_RUNGS names {r}, which is not in the ladder")
    floor, ceil = values.get("LOOPSTER_FLOOR_RUNG", ""), values.get("LOOPSTER_CEILING_RUNG", "")
    if floor in pos and ceil in pos and pos[ceil] < pos[floor]:
        out.append("ceiling below floor (LOOPSTER_CEILING_RUNG < LOOPSTER_FLOOR_RUNG)")
    allowed = [r for r in values.get("LOOPSTER_ALLOWED_RUNGS", "").split() if r in pos]
    if allowed:
        lo = pos.get(floor, 0)
        hi = pos.get(ceil, len(ladder) - 1)
        if not any(lo <= pos[r] <= hi for r in allowed):
            out.append("LOOPSTER_ALLOWED_RUNGS holds no rung between the floor and the ceiling")

    def secs(k):
        try:
            return duration_secs(values.get(k, CATALOGUE[k]["default"]))
        except ControlError:
            return None
    soft, cap, floor_s = secs("SOFT_LIMIT"), secs("ITERATION_TIMEOUT"), secs("LOOPSTER_RELATIVE_CAP_FLOOR")
    if soft is not None and cap is not None and soft >= cap:
        out.append("SOFT_LIMIT must be below ITERATION_TIMEOUT")
    if floor_s is not None and cap is not None and floor_s > cap:
        out.append("LOOPSTER_RELATIVE_CAP_FLOOR must not exceed ITERATION_TIMEOUT")
    full = values.get("LOOPSTER_FULL_TEST_TIMEOUT", "")
    full_s = secs("LOOPSTER_FULL_TEST_TIMEOUT") if full else None
    if full_s is not None and cap is not None and full_s < cap:
        out.append("LOOPSTER_FULL_TEST_TIMEOUT must not be below ITERATION_TIMEOUT")
    return out


# ---------------------------------------------------------------------------------------------- layers

def state_dir(loop_dir):
    return Path(loop_dir) / ".state"


def overlay_path(loop_dir):
    return state_dir(loop_dir) / "controls.json"


def runner_active(loop_dir):
    """True when a runner holds the loop lock (lib.sh `loop_lock_acquire`; on Windows `lib.ps1`, a lock on
    byte 0 of loopster/.lock). The .lock.d pid-directory fallback is POSIX only."""
    loop_dir = Path(loop_dir)
    lock = loop_dir / ".lock"
    if lock.exists() and os_compat.lock_probe(lock):
        return True
    if os_compat.IS_WINDOWS:
        return False
    pidf = loop_dir / ".lock.d" / "pid"
    try:
        return os_compat.pid_alive(int(pidf.read_text(encoding="utf-8").split()[0]))
    except (OSError, ValueError, IndexError):
        return False


def _aliases():
    """engine/aliases.py (loaded by os_compat on import), or None in an install without it."""
    return sys.modules.get("aliases")


def canonical_key(key):
    """(catalogue key, old key or None): an old LOOP_* name of a catalogue key is read as its LOOPSTER_* name
    (RENAME.md § 5) until 5.0."""
    if key in CATALOGUE or _aliases() is None:
        return key, None
    new = _aliases().setting_new(key)
    return (new, key) if new in CATALOGUE else (key, None)


class _Layer(dict):
    """A layer's {key: value}; `old` maps each key whose value came from an old LOOP_* name to that name."""
    old = None


def _layer(values, notice=False):
    """VALUES with old keys renamed (new wins when both are set), as a _Layer; NOTICE prints the rename notice."""
    mod = _aliases()
    if mod is None:
        out = _Layer({k: v for k, v in values.items() if k in CATALOGUE})
        out.old = {}
        return out
    vals, came = mod.map_keys(values, keys=CATALOGUE, warn=mod.notice if notice else None)
    out = _Layer(vals)
    out.old = came
    return out


def _old_names():
    mod = _aliases()
    return [mod.setting_old(k) for k in CATALOGUE if mod.setting_old(k)] if mod is not None else []


def _env_layer(loop_dir, environ):
    if environ is None:
        f = state_dir(loop_dir) / "env-defaults"
        if runner_active(loop_dir) and f.is_file():
            out = {}
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                k, sep, v = line.partition("=")
                if sep:
                    out[k] = v
            return _layer(out)
        environ = os.environ
    out = _layer({k: v for k, v in environ.items() if k in CATALOGUE or canonical_key(k)[1]})
    if environ is os.environ and _aliases() is not None:   # copied from an old name when this module loaded
        out.old.update({k: o for k, o in _aliases().ENV_COPIED.items() if k in out and environ.get(o) == out[k]})
    return out


MODELS_CONF_SCRIPT = (
    '. "$1" >/dev/null 2>&1\n'
    'for k in ' + " ".join(CATALOGUE) + ' ' + " ".join(_old_names()) + '; do\n'
    '  if [ -n "${!k+x}" ]; then v="${!k}"; printf "%s=%s\\n" "$k" "${v//$\'\\n\'/ }"; fi\n'
    'done\n'
)


def _use_bash():
    """POSIX sources models.conf in bash (3.x behaviour); Windows (or no bash) parses the subset (WINDOWS § 5.5)."""
    return not os_compat.IS_WINDOWS and shutil.which("bash") is not None


def _conf_warn(msg):
    print("controls: " + msg, file=sys.stderr)


def _models_conf_layer(loop_dir):
    conf = Path(loop_dir) / "models.conf"
    if not conf.is_file():
        return {}
    if not _use_bash():
        return _layer(os_compat.read_models_conf(conf, keys=set(CATALOGUE) | set(_old_names()), warn=_conf_warn),
                      notice=True)
    env = {k: v for k, v in os.environ.items() if k not in CATALOGUE and not canonical_key(k)[1]}
    r = subprocess.run(["bash", "-c", MODELS_CONF_SCRIPT, "controls-models-conf", str(conf)],
                       capture_output=True, text=True, encoding="utf-8", env=env, timeout=30, stdin=subprocess.DEVNULL)
    out = {}
    for line in r.stdout.splitlines():
        k, sep, v = line.partition("=")
        if sep and (k in CATALOGUE or canonical_key(k)[1]):
            out[k] = v.replace("\r", " ")
    return _layer(out, notice=True)


def read_overlay(loop_dir):
    """Return (overlay dict, error or None). An invalid overlay is returned empty with the error."""
    p = overlay_path(loop_dir)
    empty = {"version": OVERLAY_VERSION, "updated": 0, "values": {}, "overrides": {}, "tests_overrides": {}}
    if not p.exists():
        return empty, None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("version") != OVERLAY_VERSION:
            raise ValueError("unknown overlay version")
        values = data.get("values", {})
        overrides = data.get("overrides", {})
        if not isinstance(values, dict) or not all(isinstance(v, str) for v in values.values()):
            raise ValueError("values must map keys to strings")
        if not isinstance(overrides, dict):
            raise ValueError("overrides must be an object")
        tests_ov = data.get("tests_overrides", {})     # OWNER-UX § 6n.1 (4.7 S008a): {program: {target: level}}
        if not isinstance(tests_ov, dict):
            raise ValueError("tests_overrides must be an object")
    except (OSError, ValueError) as e:
        return empty, f"overlay {p} ignored: {e}"
    if _aliases() is not None:     # an overlay written before 4.9 holds old LOOP_* keys (RENAME.md § 5)
        values, _ = _aliases().map_keys(values)
    return {"version": OVERLAY_VERSION, "updated": data.get("updated", 0), "values": values,
            "overrides": overrides, "tests_overrides": tests_ov}, None


def kit_home():
    """<kit home> (GENERALIZE § 2.1): LOOPSTER_HOME, else ${CLAUDE_CONFIG_DIR:-~/.claude}/loopster."""
    try:
        import config
        return Path(config.kit_home())
    except ImportError:
        if os.environ.get("LOOPSTER_HOME"):
            return Path(os.path.expanduser(os.environ["LOOPSTER_HOME"]))
        return Path(os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude")) / "loopster"


def machine_value(key, fallback):
    """A machine key (GENERALIZE § 2.3) through config (env > config.env > built-in); FALLBACK without it."""
    try:
        import config
    except ImportError:
        return os.environ.get(key) or fallback
    v = config.get(key, warn=False)
    return v if v else fallback


def _config_layer():
    """Runner keys set in the machine config <kit home>/config.env (kit 4.0, GENERALIZE § 2.4): a machine-wide
    default just above the kit default. Without config.py (an older install) the layer is empty."""
    try:
        import config
    except ImportError:
        return {}
    vals = config.load(warn=False)
    out = _Layer({k: v for k, v in vals.items() if k in CATALOGUE})
    out.old = {k: o for k, o in (getattr(vals, "old", None) or {}).items() if k in out}
    return out


def _layers(loop_dir, environ):
    defaults = {k: s["default"] for k, s in CATALOGUE.items()}
    return [("default", defaults), ("config", _config_layer()), ("env", _env_layer(loop_dir, environ)),
            ("models.conf", _models_conf_layer(loop_dir))]


OLD_FROM = {}   # key -> the old LOOP_* name its effective value came from (the last effective() call)


def _merge(layers, overlay_values):
    """Merge the base layers, then the overlay values (validated against the would-be ladder)."""
    eff, errors = {}, []
    OLD_FROM.clear()
    for src, vals in layers:
        old = getattr(vals, "old", None) or {}
        for k, v in vals.items():
            eff[k] = (v, src)
            if k in old:
                OLD_FROM[k] = old[k]
            else:
                OLD_FROM.pop(k, None)
    ladder_val = overlay_values.get("LOOPSTER_LADDER")
    if ladder_val is not None:
        try:
            eff["LOOPSTER_LADDER"] = (validate_value("LOOPSTER_LADDER", ladder_val), "overlay")
            OLD_FROM.pop("LOOPSTER_LADDER", None)
        except ControlError as e:
            errors.append(f"overlay key dropped: {e}")
    ladder = eff["LOOPSTER_LADDER"][0].split()
    for k, v in overlay_values.items():
        if k == "LOOPSTER_LADDER" or k in RETIRED:
            continue
        try:
            eff[k] = (validate_value(k, v, ladder), "overlay")
            OLD_FROM.pop(k, None)
        except ControlError as e:
            errors.append(f"overlay key dropped: {e}")
    return eff, errors


def effective(loop_dir, environ=None, with_errors=False):
    """{key: (value, source)} for every catalogue key. ENVIRON=None: env-defaults of an active runner, else
    os.environ. With WITH_ERRORS, return (values, error messages)."""
    overlay, err = read_overlay(loop_dir)
    eff, errors = _merge(_layers(loop_dir, environ), overlay["values"])
    if err:
        errors.insert(0, err)
    return (eff, errors) if with_errors else eff


def get_value(loop_dir, key, environ=None):
    key = canonical_key(key)[0]
    if key not in CATALOGUE:
        raise ControlError(f"unknown key {key!r} (not in the controls catalogue)")
    return effective(loop_dir, environ)[key][0]


# ---------------------------------------------------------------------------------------------- overlay write

def _atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".controls.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            os_compat.private_file(f.fileno())
            json.dump(data, f, indent=1, sort_keys=True)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os_compat.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class _Locked:
    """flock on loopster/.state/controls.lock for a read-modify-write of the overlay."""

    def __init__(self, loop_dir, name="controls.lock"):
        self.path = state_dir(loop_dir) / name

    def __enter__(self):
        self.lk = os_compat.lock(self.path).__enter__()
        return self

    def __exit__(self, *exc):
        self.lk.__exit__(*exc)


def _actor():
    a = os.environ.get("LOOPSTER_CONTROLS_ACTOR")
    if a and NAME_RE.match(a):
        return a
    return os_compat.user_name()


def _cut(v):
    if isinstance(v, str) and len(v) > LOG_TEXT_MAX:
        return v[:LOG_TEXT_MAX] + "…"
    return v


def log_path(loop_dir):
    return state_dir(loop_dir) / "controls.log"


def audit(loop_dir, kind, key, old, new, result="ok", rid=None, src=None, **extra):
    """Append one JSON line to loopster/.state/controls.log (CONTROLS § 1.6); rotate past LOG_MAX."""
    p = log_path(loop_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    if kind not in OVERLAY_KINDS:            # overlay values are restored by undo: never cut them
        old, new = _cut(old), _cut(new)
    entry = {"t": round(time.time(), 6), "src": src or os.environ.get("LOOPSTER_CONTROLS_SRC", "cli"),
             "actor": _actor(), "kind": kind, "key": key, "old": old, "new": new,
             "result": _cut(result), "id": rid}
    entry.update(extra)
    line = json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n"
    with _Locked(loop_dir, "controls.log.lock"):
        try:
            if p.stat().st_size + len(line.encode()) > LOG_MAX:
                os_compat.replace(p, p.with_name("controls.log.1"))
        except FileNotFoundError:
            pass
        fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os_compat.O_BINARY, 0o600)
        try:
            os.write(fd, line.encode())
        finally:
            os.close(fd)
    return entry


def read_log(loop_dir, n=None):
    """Audit entries, oldest first (the rotated generation included); the last N when N is given."""
    out = []
    for p in (log_path(loop_dir).with_name("controls.log.1"), log_path(loop_dir)):
        try:
            text = p.read_text(encoding="utf-8")
        except FileNotFoundError:
            continue
        for line in text.splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict) and "kind" in e:
                out.append(e)
    return out[-n:] if n else out


def _change(loop_dir, mutate, environ=None, kind=None, key=None, log=None):
    """Apply MUTATE(values dict) to the overlay values under the lock; refuse new cross-key violations.
    KIND/KEY name the audit line; LOG(old values, new values) -> (old, new) gives its old/new fields."""
    with _Locked(loop_dir):
        try:
            overlay, err = read_overlay(loop_dir)
            if err:
                raise ControlError(f"{err}; fix or `reset` it first")
            layers = _layers(loop_dir, environ)
            old_values = dict(overlay["values"])
            new_values = dict(old_values)
            mutate(new_values)
            before, _ = _merge(layers, old_values)
            after, errors = _merge(layers, new_values)
            if errors:
                raise ControlError(errors[0].replace("overlay key dropped: ", ""))
            old_v = rule_violations({k: v for k, (v, _) in before.items()})
            new_v = [m for m in rule_violations({k: v for k, (v, _) in after.items()}) if m not in old_v]
            if new_v:
                raise ControlError("; ".join(new_v))
        except ControlError as e:
            if kind:
                audit(loop_dir, kind, key, None, None, result=f"rejected: {e}")
            raise
        overlay["values"] = {k: after[k][0] for k in new_values}
        overlay["updated"] = int(time.time())
        _atomic_write(overlay_path(loop_dir), overlay)
        if kind:
            lo, ln = log(old_values, overlay["values"]) if log else (old_values, overlay["values"])
            audit(loop_dir, kind, key, lo, ln)
        return old_values, overlay["values"]


def _check_accounts_exist(value):
    """LOOPSTER_ACCOUNTS (FEATURES § 20.3): every label is in accounts.conf and belongs to the agent it is named for.
    Read by `set` only: a label removed later is the runner's environment fault, never a silent fallback."""
    eng = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine")
    if not value.strip() or not os.path.isfile(os.path.join(eng, "accounts.py")):
        return
    if eng not in sys.path:
        sys.path.insert(0, eng)
    import accounts
    try:
        accounts.check_choice(value)
    except accounts.AccountsError as e:
        raise ControlError(f"LOOPSTER_ACCOUNTS: {e}") from None


def set_value(loop_dir, key, value, environ=None):
    key = canonical_key(key)[0]
    if key not in CATALOGUE:
        raise ControlError(f"unknown key {key!r} (not in the controls catalogue)")
    if key == "LOOPSTER_ACCOUNTS" and isinstance(value, str):
        _check_accounts_exist(validate_value(key, value))

    def m(vals):
        vals[key] = value
    return _change(loop_dir, m, environ, "set", key, lambda o, n: (o.get(key), n.get(key)))


def unset_value(loop_dir, key, environ=None):
    key = canonical_key(key)[0]
    if key not in CATALOGUE:
        raise ControlError(f"unknown key {key!r} (not in the controls catalogue)")

    def m(vals):
        if key not in vals:
            raise ControlError(f"{key} is not set in the overlay")
        del vals[key]
    return _change(loop_dir, m, environ, "unset", key, lambda o, n: (o.get(key), None))


def reset(loop_dir):
    """Clear the overlay values (Balanced); keep the overrides."""
    with _Locked(loop_dir):
        overlay, err = read_overlay(loop_dir)
        if err is None and not overlay["values"]:
            audit(loop_dir, "reset", "*", None, None, result="rejected: the overlay holds no values")
            raise ControlError("the overlay holds no values")
        old = dict(overlay["values"])
        overlay["values"] = {}
        overlay["updated"] = int(time.time())
        _atomic_write(overlay_path(loop_dir), overlay)
        audit(loop_dir, "reset", "*", old, {})
        return old, {}


def undo(loop_dir, environ=None):
    """Revert the last overlay change (set|unset|reset|preset) that no later undo reverted (§ 1.6)."""
    entries = read_log(loop_dir)
    done = {e.get("undoes") for e in entries if e.get("kind") == "undo" and e.get("result") == "ok"}
    target = next((e for e in reversed(entries)
                   if e.get("kind") in UNDOABLE and e.get("result") == "ok" and e.get("t") not in done), None)
    if target is None:
        audit(loop_dir, "undo", None, None, None, result="rejected: nothing to undo")
        raise ConflictError("nothing to undo")
    key, old = target.get("key"), target.get("old")

    def m(vals):
        if target["kind"] in ("set", "unset"):
            if old is None:
                vals.pop(key, None)
            else:
                vals[key] = old
        else:
            vals.clear()
            vals.update(old or {})
    try:
        res = _change(loop_dir, m, environ)
    except ControlError as e:
        audit(loop_dir, "undo", key, None, None, result=f"rejected: {e}", undoes=target["t"])
        raise ControlError(f"cannot undo {target['kind']} {key}: {e}")
    audit(loop_dir, "undo", key, res[0], res[1], undoes=target["t"])
    return target, res


# ---------------------------------------------------------------------------------------------- presets

def presets_path():
    return Path(machine_value("LOOPSTER_PRESETS", str(kit_home() / "web" / "presets.json")))


def _read_owner_presets():
    p = presets_path()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ControlError(f"presets file {p} unreadable: {e}")
    pr = data.get("presets") if isinstance(data, dict) else None
    if not isinstance(pr, dict):
        raise ControlError(f"presets file {p} has no presets object")
    return {n: v for n, v in pr.items() if isinstance(v, dict)}


def _builtin_name(name):
    return next((b for b in BUILTIN_PRESETS if b.lower() == name.strip().lower()), None)


def list_presets():
    """[(name, 'built-in'|'owner')], built-ins first."""
    out = [(n, "built-in") for n in BUILTIN_PRESETS]
    try:
        out += [(n, "owner") for n in sorted(_read_owner_presets())]
    except ControlError:
        pass
    return out


def get_preset(name):
    b = _builtin_name(name)
    if b:
        return b, BUILTIN_PRESETS[b]
    owner = _read_owner_presets()
    if name in owner:
        return name, owner[name]
    raise ControlError(f"no preset named {name!r}")


def apply_preset(loop_dir, name, environ=None):
    """Merge a preset into the overlay values (§ 7.5): value = set, None = remove, others kept."""
    try:
        pname, keys = get_preset(name)
        if keys is not None:
            for k, v in keys.items():
                if k not in CATALOGUE:
                    raise ControlError(f"preset {pname!r}: unknown key {k!r}")
                if v is not None and not isinstance(v, str):
                    raise ControlError(f"preset {pname!r}: {k} must be a string or null")
    except ControlError as e:
        audit(loop_dir, "preset", name, None, None, result=f"rejected: {e}")
        raise

    def m(vals):
        if keys is None:
            vals.clear()
            return
        for k, v in keys.items():
            if v is None:
                vals.pop(k, None)
            else:
                vals[k] = v
    return _change(loop_dir, m, environ, "preset", pname)


def _write_presets(presets):
    p = presets_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(p, {"version": 1, "presets": presets})


class _PresetsLocked(_Locked):
    def __init__(self):
        self.path = Path(str(presets_path()) + ".lock")


def save_preset(loop_dir, name):
    """Store the current overlay values as owner preset NAME."""
    if not isinstance(name, str) or not PRESET_NAME_RE.match(name):
        raise ControlError("preset name must match [A-Za-z0-9 _-], 1-40 characters")
    if _builtin_name(name):
        raise ControlError(f"{name!r} is a built-in preset")
    overlay, err = read_overlay(loop_dir)
    if err:
        raise ControlError(err)
    if not overlay["values"]:
        raise ControlError("the overlay holds no values to save")
    with _PresetsLocked():
        presets = _read_owner_presets()
        presets[name] = dict(overlay["values"])
        _write_presets(presets)
    return presets[name]


def delete_preset(name):
    if _builtin_name(name):
        raise ControlError(f"{name!r} is a built-in preset")
    with _PresetsLocked():
        presets = _read_owner_presets()
        if name not in presets:
            raise ControlError(f"no owner preset named {name!r}")
        del presets[name]
        _write_presets(presets)


# ---------------------------------------------------------------------------------------------- CLI

# ---- request queue (CONTROLS § 1.4, § 8.3) -----------------------------------------------------
# One-off owner actions that change committed loop files are written as request files and applied by a
# single writer: the runner between attempts (`apply --as-runner`, it holds the loop lock), or `apply`
# with no runner active (start lock, then the loop lock without blocking; a busy lock leaves them).

START_LOCK_WAIT = 10                  # seconds apply waits for loopster/.state/start.lock (start.sh waits 30)
TASK_ACTIONS = ("note", "append-step", "defer", "undefer", "undo-step", "gate-answer")  # loopster/TASKS.md, committed
QUEUE_ACTIONS = ("queue-reorder", "queue-hold", "queue-release", "queue-remove", "queue-restore")  # gitignored
PROBLEM_ACTIONS = ("retry-now", "resolve", "skip")  # FEATURES § 14.7: blocked steps; the runner applies them
REQUEST_ACTIONS = TASK_ACTIONS + QUEUE_ACTIONS + ("queue-program", "queue-edit", "save-defaults") + PROBLEM_ACTIONS
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}\Z")
PHASE_RE = re.compile(r"^T[0-9]{1,3}[a-z]?\Z")
PHASE_HEAD_RE = re.compile(r"^## (T[0-9]{1,3}[a-z]?) —")
ENTRY_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,199}\Z")
QUEUE_PROGRAM_MAX = 256 * 1024          # the editor submits drafts up to 256 KB (FEATURES § 9); /api/action keeps 16 KB
QUEUE_EDIT_MAX = 256 * 1024           # FEATURES § 9: a queued program replaced from a draft (draft size limit)
NEW_PROGRAM_MSG_MAX = 4096
STEP_ID_RE = re.compile(r"^S[0-9a-z]{1,16}\Z")
SOURCE_RE = re.compile(r"^(web|cli|hub)\Z")  # hub: a remote control request (FEATURES § 12.7)
STEP_LINE_RE = re.compile(r"^- \[( |x|~)\] \*\*(S[0-9a-z]+)\*\*")
PROGRAM_RE = re.compile(r"^<!-- program: ([a-z0-9][a-z0-9-]*) -->$")
NOTE_MAX = 1000
REASON_MAX = 200
STEP_TEXT_MAX = 4000
TAG_RE = re.compile(r"\{[^}]*\}")
OWNER_QUEUE_HEADER = ("# Owner queue\n"
                      "Items Loopster could not settle. Loopster only appends; delete or edit lines once handled.\n")


def requests_dir(loop_dir):
    return state_dir(loop_dir) / "requests"


def _repo_root_text(loop_dir):
    """The repository root as git prints it (`/` on every OS), the form lib.sh and lib.ps1 hash and store."""
    r = subprocess.run(["git", "-C", str(loop_dir), "rev-parse", "--show-toplevel"], capture_output=True,
                       text=True, encoding="utf-8", stdin=subprocess.DEVNULL)
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else str(Path(loop_dir).resolve().parent)


def _repo_root(loop_dir):
    return Path(_repo_root_text(loop_dir))


def _rel(loop_dir, path):
    # git pathspecs and the loop-file set use "/" on every OS (Windows relpath gives backslashes)
    return os.path.relpath(Path(path).resolve(), _repo_root(loop_dir).resolve()).replace(os.sep, "/")


def _git(loop_dir, *args, check=True):
    r = subprocess.run(["git", "-C", str(_repo_root(loop_dir)), *args], capture_output=True, text=True, encoding="utf-8",
                       stdin=subprocess.DEVNULL)
    if check and r.returncode != 0:
        raise ControlError(f"git {args[0]} failed: {(r.stderr or r.stdout).strip()[:300]}")
    return r


def _tasks_lines(loop_dir):
    p = Path(loop_dir) / "TASKS.md"
    if not p.is_file():
        raise ControlError("no loopster/TASKS.md (no active program)")
    return p.read_text(encoding="utf-8").splitlines(keepends=True)


def active_program(lines):
    m = PROGRAM_RE.match(lines[0].rstrip("\n")) if lines else None
    return m.group(1) if m else "program"   # lib.sh program_slug falls back to "program"


def _steps(lines):
    """[(index, id, mark)] of every step line."""
    out = []
    for i, line in enumerate(lines):
        m = STEP_LINE_RE.match(line)
        if m:
            out.append((i, m.group(2), m.group(1)))
    return out


def _find_step(lines, sid):
    for i, s, mark in _steps(lines):
        if s == sid:
            return i, mark
    raise ControlError(f"no step {sid} in the active program")


def _block_end(lines, i):
    """Index just after step line i and its indented lines (its notes)."""
    j = i + 1
    while j < len(lines) and re.match(r"^[ \t]+\S", lines[j]):
        j += 1
    return j


def _one_line(text, what, limit):
    if not isinstance(text, str):
        raise ControlError(f"{what} must be text")
    t = " ".join(text.split())
    if not t:
        raise ControlError(f"{what} is empty")
    if len(t) > limit:
        raise ControlError(f"{what} is longer than {limit} characters")
    if "<!--" in t:
        raise ControlError(f"{what} must not hold '<!--'")
    return t


def _note_text(text):
    t = _one_line(text, "note", NOTE_MAX)
    if t.startswith("- [") or t.startswith("#"):
        raise ControlError("note must not start with '- [' or '#'")
    return t


def _step_id(sid):
    if not isinstance(sid, str) or not STEP_ID_RE.match(sid):
        raise ControlError(f"bad step id {sid!r} (want S followed by 1-16 of 0-9 a-z)")
    return sid


def _running_kvs(loop_dir):
    """The running attempts' k=v dicts, oldest first: one `.state/workers/w<n>` each in parallel mode (FEATURES
    § 5.7, `worker=` set), else `.state/current` alone; status.running_kvs's twin. The caller checks the runner."""
    wdir = state_dir(loop_dir) / "workers"
    out = []
    try:
        names = sorted(p.name for p in wdir.iterdir() if re.fullmatch(r"w[0-9]+", p.name))
    except OSError:
        names = []
    for name in names:
        kv = _read_kv(wdir / name) or {}
        if kv.get("step"):
            kv["worker"] = kv.get("worker") or name
            out.append(((_num(kv.get("started")) or 0, int(name[1:])), kv))
    if out:
        return [kv for _, kv in sorted(out, key=lambda t: t[0])]
    kv = _read_kv(state_dir(loop_dir) / "current") or {}
    return [kv] if kv.get("step") else []


def _running_step(loop_dir, program):
    cur = state_dir(loop_dir) / "current"
    try:
        kv = dict(line.partition("=")[::2] for line in cur.read_text(encoding="utf-8").splitlines() if "=" in line)
    except OSError:
        return None
    return kv.get("step") if kv.get("program") == program else None


def _next_step_id(lines):
    nums = [s for _, s, _ in _steps(lines) if re.fullmatch(r"S[0-9]+", s)]
    if not nums:
        return "S001"
    top = max(nums, key=lambda s: int(s[1:]))
    return "S" + str(int(top[1:]) + 1).zfill(max(3, len(top) - 1))


def _new_program_script(loop_dir):
    """loopster/new_program.sh, or on Windows loopster/new_program.ps1 (WINDOWS § 5.5); ControlError when missing."""
    name = "new_program.ps1" if os_compat.IS_WINDOWS else "new_program.sh"
    script = Path(loop_dir) / name
    if not script.is_file():
        raise ControlError(f"loopster/{name} is missing")
    return script


def _new_program_argv(script, *args):
    """Fixed argv for new_program (bash spellings in ARGS; on Windows pwsh with -Check / -NoStart)."""
    if not os_compat.IS_WINDOWS:
        return ["bash", str(script), *args]
    ps = {"--check": "-Check", "--no-start": "-NoStart"}
    pwsh = shutil.which("pwsh") or "pwsh"
    return [pwsh, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script),
            *(ps.get(a, a) for a in args)]


def _check_step_line(loop_dir, line):
    """new_program.sh's own validator (--check) on a one-step file, plus the stricter tag rule of § 8.3."""
    tag = next((t for t in TAG_RE.findall(line) if "rung:" in t or "tier:" in t), None)
    if not tag or not re.search(r"\b(rung|tier):\s*\S", tag) or \
            not all(re.search(rf"\b{k}:\s*\S", tag) for k in ("est", "tok")):
        raise ControlError("step needs a {rung:<rung> est:<minutes>m tok:<tokens>} (or tier:<t1-t6>) tag")
    script = _new_program_script(loop_dir)
    fd, tmp = tempfile.mkstemp(prefix=".append-step.", suffix=".md", dir=state_dir(loop_dir))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            # `after:` names steps of the active program, not of this one-step file: _lint_appended checks it
            one = re.sub(r"(\{[^}]*?)\s*\bafter:[^\s}]*(?:\s+S[0-9a-z]+,?)*", r"\1", line, count=1)
            f.write("# append-step check\n\n## Context loading\n\n" + one + "\n")
        r = subprocess.run(_new_program_argv(script, "--check", tmp), capture_output=True, text=True,
                           encoding="utf-8", stdin=subprocess.DEVNULL, timeout=60, cwd=str(_repo_root(loop_dir)))
    finally:
        os.unlink(tmp)
    if r.returncode != 0:
        msg = (r.stderr or r.stdout).strip().replace(tmp, "step")
        raise ControlError(f"{script.name} refused the step: {msg[:500]}")


def _lint_appended(lines, line, sid):
    """Plan checker (FEATURES § 3.2) on the active program plus the new step: the rules that need the program
    (E2 duplicate id, E6 `after:` to a missing or later step) for the new step only. Missing engine: skipped."""
    eng = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine")
    if not os.path.isfile(os.path.join(eng, "plan_lint.py")):
        return
    if eng not in sys.path:
        sys.path.insert(0, eng)
    import plan_lint
    text = "".join(lines)
    res = plan_lint.lint(text + ("" if text.endswith("\n") or not text else "\n") + line + "\n", allow_untagged=True)
    errs = [e for e in res["errors"] if e["step"] == sid and e["id"] in ("E2", "E6")]
    if errs:
        raise ControlError("plan_lint refused the step: " + "; ".join(f"{e['id']} {e['msg']}" for e in errs))


# ---- undo step (FEATURES § 4): revert a done step's code commits as one new commit ------------------------

UNDO_TAG_RE = re.compile(r"\[(S[0-9a-z]{1,16})\]\s*\Z")
UNDO_LOOP_RE = re.compile(r"^chore\((?:loopster|loop)\): (?:handoff|continue) (S[0-9a-z]{1,16})\s*\Z")  # names: old
UNDO_DONE_RE = re.compile(r"^chore\((?:loopster|loop)\): owner undo (S[0-9a-z]{1,16}) via ")  # names: old
UNDO_INSERT_RE = re.compile(r"^([+-])- \[[ x~]\] \*\*(S[0-9a-z]+)\*\*")


def _subject_step(subject):
    """The step a commit belongs to: subject ends with [<id>], or a worker's handoff/continue commit."""
    m = UNDO_TAG_RE.search(subject) or UNDO_LOOP_RE.match(subject)
    return m.group(1) if m else None


def _program_start(loop_dir, program, tasks_rel):
    """The program's start commit (`chore(loopster): start program <slug>`), else the commit that installed it."""
    log = _git(loop_dir, "log", "--first-parent", "--format=%H%x09%s", "HEAD").stdout.splitlines()
    for line in log:
        sha, _, subj = line.partition("\t")
        if subj == f"chore(loopster): start program {program}":
            return sha
    r = _git(loop_dir, "log", "--first-parent", "--format=%H", "-S", f"<!-- program: {program} -->", "HEAD",
             "--", tasks_rel, check=False)
    shas = r.stdout.split()
    return shas[0] if shas else None


def _workers_running(loop_dir, sid):
    d = state_dir(loop_dir) / "workers"
    for p in sorted(d.iterdir()) if d.is_dir() else []:
        if p.name == sid or p.stem == sid:
            return True
        try:
            if any(line.strip() == f"step={sid}" for line in p.read_text(encoding="utf-8").splitlines()):
                return True
        except OSError:
            pass
    return False


def undo_plan(loop_dir, sid, lines=None, running_check=True):
    """Dry run of undo-step (FEATURES § 4.2–4.3). refusals = hard (exit 3); warnings = --force overrides them."""
    loop_dir = Path(loop_dir)
    sid = _step_id(sid)
    lines = _tasks_lines(loop_dir) if lines is None else lines
    program = active_program(lines)
    plan = {"step": sid, "program": program, "start": None, "commits": [], "files": [], "inserted": [],
            "later": [], "refusals": [], "warnings": []}

    def refuse(n, text, force=False):
        plan["warnings" if force else "refusals"].append({"n": n, "text": text})

    marks = {s: m for _, s, m in _steps(lines)}
    if sid not in marks:
        refuse(1, f"no step {sid} in the active program")
        return plan
    if marks[sid] != "x":
        refuse(1, f"step {sid} is {'deferred' if marks[sid] == '~' else 'unticked'}, not done")
    if running_check and (_running_step(loop_dir, program) == sid or _workers_running(loop_dir, sid)):
        refuse(2, f"step {sid} is running")
    gate = _gate_of(lines, sid)
    if gate is not None:                             # OWNER-UX § 6.4.5: a stage gate has no commits of its own
        plan["gate"] = True
        keep, drop = _gate_note_steps(loop_dir, lines, sid, program)
        plan["notes_removed"], plan["notes_kept"] = drop, keep
        return plan
    dirty = _git(loop_dir, "status", "--porcelain").stdout.splitlines()
    if dirty:
        refuse(3, "the working tree has uncommitted changes: " + ", ".join(x[3:] for x in dirty[:5])
               + (" …" if len(dirty) > 5 else ""))
    tasks_rel = _rel(loop_dir, loop_dir / "TASKS.md")
    loop_rel = _rel(loop_dir, loop_dir)
    try:
        oq = _owner_queue_rel(loop_dir)
    except ControlError:
        oq = "loopster/OWNER_QUEUE.md"
    loop_files = {tasks_rel, _rel(loop_dir, loop_dir / "PROGRESS.md"), oq}
    archive = loop_rel + "/archive/"

    def is_loop(path):
        return path in loop_files or path.startswith(archive)

    start = _program_start(loop_dir, program, tasks_rel)
    plan["start"] = start[:12] if start else None
    rows = _git(loop_dir, "log", "--first-parent", "--format=%H%x09%P%x09%s",
                f"{start}..HEAD" if start else "HEAD").stdout.splitlines()
    mine, others = [], []                            # newest first
    for row in rows:
        sha, parents, subj = (row.split("\t", 2) + ["", ""])[:3]
        if UNDO_DONE_RE.match(subj) and UNDO_DONE_RE.match(subj).group(1) == sid:
            break                                    # an earlier undo of this step: only newer commits count
        owner = _subject_step(subj)
        if owner is None:
            continue
        nparents = len(parents.split())
        paths = _git(loop_dir, "diff", "--name-only", "--no-renames", f"{sha}^", sha).stdout.splitlines() \
            if nparents else _git(loop_dir, "show", "--name-only", "--format=", sha).stdout.splitlines()
        c = {"sha": sha[:12], "full": sha, "subject": subj, "merge": nparents > 1,
             "files": sorted(p for p in paths if p and not is_loop(p)),
             "loop_files": sorted(p for p in paths if p and is_loop(p))}
        (mine if owner == sid else others).append((owner, c))
    commits = [c for _, c in mine]
    plan["commits"] = [{k: c[k] for k in ("sha", "subject", "files", "loop_files")} for c in commits]
    plan["_commits"] = commits
    code = sorted({p for c in commits for p in c["files"]})
    plan["files"] = code
    if not commits:
        refuse(4, f"no commit of the active program belongs to {sid}")
        return plan
    if not code:
        refuse(4, f"no commit of {sid} changed code (only Loopster files: use a note or defer instead)")
    merges = [c["sha"][:7] for c in commits if c["merge"]]
    if merges:
        refuse(5, f"step commit(s) {', '.join(merges)} are merge commits")
    shas = [r.split("\t", 1)[0] for r in rows]
    oldest = max(shas.index(c["full"]) for c in commits)
    later = {}
    for owner, c in others:
        if owner == sid or marks.get(owner) != "x" or shas.index(c["full"]) >= oldest:
            continue
        hit = sorted(set(c["files"]) & set(code))
        if hit:
            later.setdefault(owner, set()).update(hit)
    plan["later"] = [{"step": s, "files": sorted(f)} for s, f in later.items()]
    if later:
        refuse(6, "later done steps changed the same files: "
               + ", ".join(f"{s} ({', '.join(sorted(f))})" for s, f in later.items()) + "; --force overrides",
               force=True)
    inserted = []
    for c in commits:
        if tasks_rel not in c["loop_files"] or c["merge"]:
            continue
        diff = _git(loop_dir, "diff", "--no-renames", f"{c['full']}^", c["full"], "--", tasks_rel).stdout
        plus, minus = set(), set()
        for line in diff.splitlines():
            m = UNDO_INSERT_RE.match(line)
            if m:
                (plus if m.group(1) == "+" else minus).add(m.group(2))
        inserted += [s for s in sorted(plus - minus) if s != sid and s not in inserted]
    plan["inserted"] = inserted
    done_ins = [s for s in inserted if marks.get(s) == "x"]
    if done_ins:
        refuse(7, f"steps it inserted are done: {', '.join(done_ins)}; --force overrides", force=True)
    return plan


def _gitb(cwd, *args, data=None):
    return subprocess.run(["git", "-C", str(cwd), *args], input=data, capture_output=True)


def _drop_worktree(loop_dir, wt):
    _git(loop_dir, "worktree", "remove", "--force", str(wt), check=False)
    if Path(wt).exists():
        shutil.rmtree(wt, ignore_errors=True)
    _git(loop_dir, "worktree", "prune", check=False)


def _apply_undo(loop_dir, req, program):
    """FEATURES § 4.4: build the undo commit in a temporary worktree, then fast-forward the main tree."""
    loop_dir = Path(loop_dir)
    args = req["args"]
    sid, reason, src = args["step"], args["reason"], req.get("source") or "cli"
    plan = undo_plan(loop_dir, sid, running_check=False)
    blocking = plan["refusals"] + ([] if args.get("force") else plan["warnings"])
    if blocking:
        raise ConflictError(f"undo {sid} refused: " + "; ".join(r["text"] for r in blocking))
    commits = plan["_commits"]
    root = _repo_root(loop_dir)
    tasks_rel = _rel(loop_dir, loop_dir / "TASKS.md")
    prog_rel = _rel(loop_dir, loop_dir / "PROGRESS.md")
    base = _git(loop_dir, "rev-parse", "HEAD").stdout.strip()
    wt = state_dir(loop_dir) / "undo-wt"
    wt.parent.mkdir(parents=True, exist_ok=True)
    if wt.exists():
        _drop_worktree(loop_dir, wt)
    _git(loop_dir, "worktree", "add", "-q", "--detach", str(wt), base)
    today = time.strftime("%Y-%m-%d", time.gmtime())
    short = [c["sha"][:7] for c in commits]
    try:
        for c in commits:                            # newest first
            if not c["files"]:
                continue
            patch = _gitb(root, "diff", "--binary", "--full-index", "--no-renames", f"{c['full']}^", c["full"],
                          "--", *c["files"])
            if patch.returncode != 0:
                raise ConflictError(f"undo {sid}: git diff of {c['sha'][:7]} failed")
            r = _gitb(wt, "apply", "-R", "--3way", "--index", data=patch.stdout)
            if r.returncode != 0:
                msg = (r.stderr or r.stdout).decode("utf-8", "replace").strip().splitlines()
                raise ConflictError(f"undo {sid} refused: the revert of {c['sha'][:7]} conflicts"
                                    + (f" ({msg[-1][:200]})" if msg else ""))
        tl = (wt / tasks_rel).read_text(encoding="utf-8").splitlines(keepends=True)
        if tl and not tl[-1].endswith("\n"):
            tl[-1] += "\n"
        i, mark = _find_step(tl, sid)
        if mark != "x":
            raise ConflictError(f"undo {sid} refused: step is not done")
        tl[i] = "- [ ]" + tl[i][5:]
        note = f"  - Note from undo ({today}, {src}): {reason}; reverted {' '.join(short)}"
        if plan["inserted"]:
            note += f"; steps it inserted stay: {', '.join(plan['inserted'])}"
        tl.insert(_block_end(tl, i), note + "\n")
        os_compat.write_text(wt / tasks_rel, "".join(tl))
        pp = wt / prog_rel
        old = pp.read_text(encoding="utf-8") if pp.is_file() else ""
        if old and not old.endswith("\n"):
            old += "\n"
        entry = (f"\n### {sid} — UNDONE — {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}\n"
                 f"- Did: owner undo via {src}: reverted {len(commits)} commit(s) {' '.join(short)}; files "
                 f"{', '.join(plan['files'])}\n- Handoff: {reason}\n")
        os_compat.write_text(pp, old + entry)
        _gitb(wt, "add", "--", tasks_rel, prog_rel)
        body = (f"step {sid}: {reason}\n" + "".join(f"Reverted {c['sha']} {c['subject']}\n" for c in commits)
                + f"Request {req.get('id')} by {req.get('actor')}.")
        r = _gitb(wt, "commit", "-q", "-m", f"chore(loopster): owner undo {sid} via {src}\n\n{body}")
        if r.returncode != 0:
            raise ControlError(f"undo {sid}: commit failed: {r.stderr.decode('utf-8', 'replace').strip()[:300]}")
        new = _gitb(wt, "rev-parse", "HEAD").stdout.decode().strip()
        if _git(loop_dir, "rev-parse", "HEAD").stdout.strip() != base:
            raise ControlError(f"undo {sid}: HEAD moved while the undo was built")
        _git(loop_dir, "merge", "--ff-only", "-q", new)
    finally:
        _drop_worktree(loop_dir, wt)
    _drop_state_rows(loop_dir, program, sid)
    rn = state_dir(loop_dir) / "resume-note"
    try:
        if any(x.strip() == f"step={sid}" for x in rn.read_text(encoding="utf-8").splitlines()):
            rn.unlink()
    except OSError:
        pass
    with open(loop_dir / "loopster.log", "a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}] undo: {sid} reverted {len(commits)} "
                f"commits ({new[:7]}) via {src}\n")
    with open(loop_dir / "metrics.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"kind": "undo", "program": program, "step": sid, "commits": len(commits),
                            "sha": new[:12], "source": src, "t": int(time.time())}) + "\n")
    return "ok", new[:7]


def queue_dir(loop_dir):
    return Path(loop_dir) / "queue"


def _queue_entries(loop_dir, sub=None):
    d = queue_dir(loop_dir) / sub if sub else queue_dir(loop_dir)
    return sorted(p.name for p in d.glob("*.md") if p.is_file()) if d.is_dir() else []


def _entry(name):
    if not isinstance(name, str) or not ENTRY_RE.match(name) or name.startswith(("-", ".")):
        raise ControlError(f"bad queue entry {name!r} (a file name in loopster/queue/, no '/', no leading '.' or '-')")
    return name


def _check_queue(loop_dir, action, args):
    """§ 8.4 queue actions; validated against the queue folders as they are now."""
    if action == "queue-reorder":
        order = args.get("order")
        if not isinstance(order, list) or not order:
            raise ControlError("queue-reorder needs --order <entry> …")
        order = [_entry(e) for e in order]
        current = _queue_entries(loop_dir)
        if len(set(order)) != len(order) or sorted(order) != current:
            raise ControlError("queue changed: --order must list exactly the queued programs "
                               f"({', '.join(current) or 'none'})")
        return {"order": order}
    e = _entry(args.get("entry"))
    where = {"queue-hold": [None], "queue-release": ["held"], "queue-remove": [None, "held"],
             "queue-restore": ["removed"]}[action]
    found = next((sub for sub in where if e in _queue_entries(loop_dir, sub)), "missing")
    if found == "missing":
        places = " or ".join("loopster/queue/" + (sub + "/" if sub else "") for sub in where)
        raise ControlError(f"no queued program {e} in {places}")
    if action == "queue-restore" and (e in _queue_entries(loop_dir) or e in _queue_entries(loop_dir, "held")):
        raise ControlError(f"cannot restore {e}: the name is taken in loopster/queue/")
    return {"entry": e, "from": found}


def _archived_slugs(loop_dir):
    d = Path(loop_dir) / "archive"
    out = set()
    for p in d.iterdir() if d.is_dir() else []:
        m = re.match(r"^[0-9]{8}-[0-9]{4}-(.+)$", p.name)
        if m:
            out.add(m.group(1))
    return out


def _queued_slugs(loop_dir):
    out = set()
    for sub in (None, "held", "removed"):
        for name in _queue_entries(loop_dir, sub):
            out.add(re.sub(r"^[0-9]+-", "", name)[:-3])
    return out


def _run_new_program(loop_dir, slug, text, check_only):
    """The platform's own loopster/new_program.sh (Windows: new_program.ps1; fixed argv) on TEXT.
    Returns (rc, message ≤ 4 KB)."""
    script = _new_program_script(loop_dir)
    state_dir(loop_dir).mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".queue-program.", suffix=".md", dir=state_dir(loop_dir))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        argv = _new_program_argv(script, "--check", tmp) if check_only else \
            _new_program_argv(script, slug, tmp, "--no-start")
        r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=120,
                           cwd=str(_repo_root(loop_dir)))
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
    msg = ((r.stdout or "") + (r.stderr or "")).strip().replace(tmp, "steps")
    return r.returncode, msg[:NEW_PROGRAM_MSG_MAX]


def _check_queue_program(loop_dir, args, lines):
    slug = args.get("slug")
    if not isinstance(slug, str) or not SLUG_RE.match(slug):
        raise ControlError(f"bad slug {slug!r} (kebab-case: a-z, 0-9, -)")
    text = args.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ControlError("queue-program needs the steps text")
    if len(text.encode()) > QUEUE_PROGRAM_MAX:
        raise ControlError(f"steps text is larger than {QUEUE_PROGRAM_MAX // 1024} KB")
    if lines is not None and active_program(lines) == slug:
        raise ControlError(f"program {slug} is the active program")
    if slug in _queued_slugs(loop_dir):
        raise ControlError(f"program {slug} is already queued, held or removed")
    if slug in _archived_slugs(loop_dir):
        raise ControlError(f"program {slug} is already archived")
    rc, msg = _run_new_program(loop_dir, slug, text, check_only=True)
    if rc != 0:
        raise ControlError(f"new_program.sh refused the program: {msg}")
    return {"slug": slug, "text": text}


def _sha256(data):
    import hashlib
    return hashlib.sha256(data).hexdigest()


def _queued_file(loop_dir, entry):
    """(path, sub) of a queued program not yet started: loopster/queue/<entry> or loopster/queue/held/<entry>."""
    e = _entry(entry)
    for sub in (None, "held"):
        if e in _queue_entries(loop_dir, sub):
            return (queue_dir(loop_dir) / sub / e if sub else queue_dir(loop_dir) / e), sub
    raise ConflictError(f"{e} is no longer queued (the runner started it, or it was removed)")


def _check_queue_edit(loop_dir, args):
    """FEATURES § 9.1: replace a queued program from a draft; refused when the file changed since the draft
    was opened (SHA-256) or the runner has started it (the file left loopster/queue/)."""
    text = args.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ControlError("queue-edit needs the steps text")
    if len(text.encode()) > QUEUE_EDIT_MAX:
        raise ControlError(f"steps text is larger than {QUEUE_EDIT_MAX // 1024} KB")
    sha = args.get("sha256")
    if not isinstance(sha, str) or not re.match(r"^[0-9a-f]{64}\Z", sha):
        raise ControlError("queue-edit needs --sha256 of the file the draft was based on")
    path, _ = _queued_file(loop_dir, args.get("entry"))
    old = path.read_bytes()
    if _sha256(old) != sha:
        raise ConflictError(f"{path.name} changed since the draft was opened")
    m = PROGRAM_RE.match(old.decode("utf-8", "replace").split("\n", 1)[0])
    slug = m.group(1) if m else re.sub(r"^[0-9]+-", "", path.name)[:-3]
    rc, msg = _run_new_program(loop_dir, slug, text, check_only=True)
    if rc != 0:
        raise ControlError(f"new_program.sh refused the program: {msg}")
    return {"entry": path.name, "sha256": sha, "text": text, "slug": slug}


# ---- program editor drafts (FEATURES § 9.2): loopster/.state/drafts/<id>.json, written only here ------------
def _engine_common():
    eng = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine")
    if eng not in sys.path:
        sys.path.insert(0, eng)
    try:
        import common
    except ImportError:
        raise ControlError("this project's Loopster has no engine/common.py (drafts need kit 4.1 or later)")
    if not hasattr(common, "draft_check"):
        raise ControlError("this project's Loopster: its engine/common.py has no drafts (kit 4.1 or later)")
    return common


def _scheduled():
    """engine/scheduled.py (FEATURES § 12.6) of this project's Loopster."""
    eng = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine")
    if not os.path.isfile(os.path.join(eng, "scheduled.py")):
        raise ControlError("this project's Loopster has no engine/scheduled.py (scheduled controls need kit 4.1 or later)")
    if eng not in sys.path:
        sys.path.insert(0, eng)
    import scheduled
    return scheduled


def _next_scheduled(loop_dir):
    """The next pending scheduled control for the page (S033), or None (no rule, no module, unreadable file)."""
    try:
        return _scheduled().next_info(loop_dir)
    except ControlError:
        return None


def drafts_dir(loop_dir):
    return state_dir(loop_dir) / "drafts"


def _draft_path(loop_dir, did):
    if not isinstance(did, str) or not _engine_common().DRAFT_ID_RE.match(did):
        raise ControlError(f"bad draft id {str(did)[:20]!r} (d-<12 hex>)")
    return drafts_dir(loop_dir) / (did + ".json")


def draft_list(loop_dir):
    out = []
    d = drafts_dir(loop_dir)
    for p in sorted(d.glob("d-*.json")) if d.is_dir() else []:
        try:
            x = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(x, dict):
            out.append({"id": x.get("id"), "rev": x.get("rev"), "title": x.get("title"), "base": x.get("base"),
                        "updated": x.get("updated"),
                        "steps": sum(len(s.get("steps") or []) for s in x.get("sections") or [])})
    return out


def draft_get(loop_dir, did):
    p = _draft_path(loop_dir, did)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ControlError(f"no draft {did}")


def draft_save(loop_dir, draft):
    """Create (no id) or replace (id and the stored rev) a draft; returns it with its new rev."""
    C = _engine_common()
    try:
        d = C.draft_check(draft)
    except ValueError as e:
        raise ControlError(str(e))
    now = round(time.time(), 3)
    with _Locked(loop_dir, "drafts.lock"):
        if d["id"]:
            p = _draft_path(loop_dir, d["id"])
            try:
                cur = json.loads(p.read_text(encoding="utf-8"))
            except FileNotFoundError:
                raise ConflictError(f"draft {d['id']} was deleted")
            if d["rev"] != cur.get("rev"):
                raise ConflictError(f"draft {d['id']} changed in another tab (rev {cur.get('rev')}, "
                                    f"this one {d['rev']}): reload it")
            d["created"], d["base"], d["base_sha256"] = cur.get("created") or now, cur.get("base") or d["base"], \
                cur.get("base_sha256") or d["base_sha256"]
        else:
            if len(list(drafts_dir(loop_dir).glob("d-*.json"))) >= C.DRAFTS_MAX:
                raise ControlError(f"at most {C.DRAFTS_MAX} drafts per platform: delete one first")
            d["id"], d["created"], d["rev"] = "d-" + os.urandom(6).hex(), now, 0
            p = _draft_path(loop_dir, d["id"])
        d["rev"] += 1
        d["updated"] = now
        _atomic_write(p, d)
    audit(loop_dir, "draft", "save", None, f"{d['id']} rev {d['rev']} ({d['base']})")
    return d


def draft_delete(loop_dir, did, rev=None):
    with _Locked(loop_dir, "drafts.lock"):
        cur = draft_get(loop_dir, did)
        if rev is not None and rev != cur.get("rev"):
            raise ConflictError(f"draft {did} changed in another tab (rev {cur.get('rev')}, this one {rev})")
        _draft_path(loop_dir, did).unlink()
    audit(loop_dir, "draft", "delete", f"{did} rev {cur.get('rev')}", None)


def _check_save_defaults(loop_dir, args):
    overlay, err = read_overlay(loop_dir)
    if err:
        raise ControlError(err)
    vals = overlay["values"]
    if not vals:
        raise ControlError("the overlay has no values to save")
    keys = args.get("keys")
    if keys is None:
        keys = sorted(vals)
    if not isinstance(keys, list) or not keys:
        raise ControlError("--keys needs at least one key")
    eff = effective(loop_dir)
    ladder = eff["LOOPSTER_LADDER"][0].split()
    for k in keys:
        if k not in CATALOGUE:
            raise ControlError(f"unknown key {k!r}")
        if k not in vals:
            raise ControlError(f"{k} is not in the overlay")
        validate_value(k, vals[k], ladder)
    return {"keys": list(dict.fromkeys(keys))}


def _check(loop_dir, action, args, lines, running_check=True):
    """Validate ACTION's ARGS against LINES (the current TASKS.md); return normalised args."""
    args = dict(args or {})
    if action == "note":
        out = {"text": _note_text(args.get("text"))}
        if args.get("context"):
            if args.get("step"):
                raise ControlError("note takes --step or --context, not both")
            if not any(line.rstrip("\n") == "## Context loading" for line in lines):
                raise ControlError("loopster/TASKS.md has no '## Context loading' section")
            out["context"] = True
        else:
            sid = _step_id(args.get("step"))
            _, mark = _find_step(lines, sid)
            if mark != " ":
                raise ControlError(f"step {sid} is {'done' if mark == 'x' else 'deferred'}; notes go under "
                                   "pending steps only")
            out["step"] = sid
        return out
    if action == "append-step":
        raw = args.get("text")
        if not isinstance(raw, str) or "\n" in raw.strip("\n") or "\r" in raw:
            raise ControlError("the step must be one line")
        t = _one_line(raw, "step", STEP_TEXT_MAX)
        nxt = _next_step_id(lines)
        m = re.match(r"^(?:- \[ \] )?\*\*(S[0-9a-z]+)\*\*\s*", t)
        if m:
            if m.group(1) != nxt:
                raise ControlError(f"step id {m.group(1)} is not the next free id {nxt}")
            t = t[m.end():]
        if not t or t.startswith("#") or t.startswith("- ["):
            raise ControlError("step text must not be empty or start with '#' or '- ['")
        if not _steps(lines):
            raise ControlError("loopster/TASKS.md has no steps to append after")
        line = f"- [ ] **{nxt}** {t}"
        _check_step_line(loop_dir, line)
        _lint_appended(lines, line, nxt)
        return {"text": t, "id": nxt}
    if action in ("defer", "undefer"):
        sid = _step_id(args.get("step"))
        _, mark = _find_step(lines, sid)
        out = {"step": sid}
        if action == "defer":
            if mark != " ":
                raise ControlError(f"step {sid} is {'done' if mark == 'x' else 'already deferred'}")
            if _gate_of(lines, sid) is not None:
                raise ControlError(f"{sid} is a stage gate and cannot be deferred: answer it, or remove it with "
                                   "the program editor")
            if running_check and _running_step(loop_dir, active_program(lines)) == sid:
                raise ControlError(f"step {sid} is running: use kill with mode defer")
            reason = args.get("reason") or "deferred by owner"
            out["reason"] = _one_line(reason, "reason", REASON_MAX)
        elif mark != "~":
            raise ControlError(f"step {sid} is not deferred")
        return out
    if action == "undo-step":
        sid = _step_id(args.get("step"))
        reason = _one_line(args.get("reason") or "undone by owner", "reason", REASON_MAX)
        force = args.get("force") is True
        plan = undo_plan(loop_dir, sid, lines=lines, running_check=running_check)
        blocking = plan["refusals"] + ([] if force else plan["warnings"])
        if blocking:
            raise ConflictError(f"undo {sid} refused: " + "; ".join(r["text"] for r in blocking))
        return dict({"step": sid, "reason": reason, "force": force}, **({"gate": True} if plan.get("gate") else {}))
    if action == "gate-answer":
        return _check_gate_answer(args, lines)
    if action in QUEUE_ACTIONS:
        return _check_queue(loop_dir, action, args)
    if action == "queue-program":
        return _check_queue_program(loop_dir, args, lines)
    if action == "queue-edit":
        return _check_queue_edit(loop_dir, args)
    if action == "save-defaults":
        return _check_save_defaults(loop_dir, args)
    if action in PROBLEM_ACTIONS:
        return _check_problem(loop_dir, action, args, lines, running_check)
    raise ControlError(f"unknown request action {action!r} (one of {', '.join(REQUEST_ACTIONS)})")


# ---- problem actions (FEATURES § 14.4, § 14.7): retry-now, resolve, skip of blocked steps --------------------

def blocked_entries(loop_dir, program=None):
    """loopster/.state/blocked.json as {step: entry}; a file of another program counts as empty."""
    try:
        d = json.loads((state_dir(loop_dir) / "blocked.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict) or (program and d.get("program") and d.get("program") != program):
        return {}
    return {e["step"]: e for e in d.get("blocked") or [] if isinstance(e, dict) and isinstance(e.get("step"), str)}


def _block_after_off(loop_dir):
    try:
        return duration_secs(str(get_value(loop_dir, "LOOPSTER_BLOCK_AFTER") or "0")) == 0
    except (ControlError, ValueError, TypeError):
        return False


def _check_problem(loop_dir, action, args, lines, running_check=True):
    program = active_program(lines) if lines is not None else None
    blocked = blocked_entries(loop_dir, program)
    wait = _read_kv(state_dir(loop_dir) / "wait") or {}
    if action == "retry-now":
        if not args.get("step"):
            if not blocked and not wait.get("kind"):
                raise ControlError("nothing to retry: no step is blocked and the runner does not wait")
            return {}
        sid = _step_id(args.get("step"))
        waits_on = wait.get("kind") in ("env", "blocked") and _running_step(loop_dir, program) in (None, sid)
        if sid not in blocked and not (waits_on and wait.get("kind") == "env"):
            raise ControlError(f"{sid} is not blocked")
        return {"step": sid}
    sid = _step_id(args.get("step"))
    if action == "resolve":
        if sid not in blocked:
            raise ControlError(f"{sid} is not blocked")
        return {"step": sid, "reason": _one_line(args.get("reason") or "owner resolved", "reason", REASON_MAX)}
    # skip
    if not args.get("reason"):
        raise ControlError("skip needs --reason (why the step is set aside)")
    reason = _one_line(args.get("reason"), "reason", REASON_MAX)
    if lines is None:
        raise ControlError("loopster/TASKS.md is missing")
    _, mark = _find_step(lines, sid)
    if mark != " ":
        raise ControlError(f"{sid} is {'done' if mark == 'x' else 'deferred'}")
    if sid in blocked:
        raise ControlError(f"{sid} is already blocked")
    if running_check and runner_active(loop_dir) and any(
            k.get("step") == sid and k.get("started") for k in _running_kvs(loop_dir)):
        raise ControlError(f"{sid} is running: kill it first (mode retry), then skip")
    if _block_after_off(loop_dir):
        raise ControlError("skip-ahead is off (LOOPSTER_BLOCK_AFTER=0)")
    return {"step": sid, "reason": reason}


def problem_actions_path(loop_dir):
    """The runner's hand-over file: one `<action>\t<step|->\t<actor>\t<reason>` line per applied request."""
    return state_dir(loop_dir) / "problem-actions"


def _blocked_py(loop_dir):
    for eng in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine"), str(Path(loop_dir) / "engine")):
        if os.path.isfile(os.path.join(eng, "blocked.py")):
            return os.path.join(eng, "blocked.py")
    raise ControlError("this project's Loopster has no engine/blocked.py (kit 4.2 or later)")


def _apply_problem(loop_dir, req, applier, args, lines):
    """retry-now and skip: the runner only (written to its hand-over file); resolve: the runner, or here with no
    runner (blocked.py clear, the UNBLOCKED PROGRESS entry, committed; the next start runs the step)."""
    a = req["action"]
    clean = lambda t: " ".join(str(t or "").split())
    if applier == "runner":
        p = problem_actions_path(loop_dir)
        old = p.read_text(encoding="utf-8") if p.is_file() else ""
        os_compat.write_text(p.with_name("problem-actions.tmp"), old + "\t".join(
            (a, args.get("step") or "-", clean(req.get("actor")) or "owner", clean(args.get("reason")))) + "\n")
        os_compat.replace(p.with_name("problem-actions.tmp"), p)
        return "ok", f"{a} {args.get('step') or 'all'}: handed to the runner"
    if a != "resolve":
        return "pending", f"waiting: the runner applies {a} (none is active; its next start does)"
    program = active_program(lines) if lines is not None else ""
    sid = args["step"]
    prog = Path(loop_dir) / "PROGRESS.md"
    prog_rel = _rel(loop_dir, prog)
    if prog.exists() and _git(loop_dir, "diff", "--quiet", "HEAD", "--", prog_rel, check=False).returncode != 0:
        return "pending", f"waiting: {prog_rel} has uncommitted changes"
    since = (blocked_entries(loop_dir, program).get(sid) or {}).get("since")
    secs = max(0, int(time.time() - since)) if isinstance(since, (int, float)) else 0
    r = subprocess.run([sys.executable, "-B", _blocked_py(loop_dir), "clear", "--state",
                        str(state_dir(loop_dir) / "blocked.json"), "--program", program or "", "--step", sid],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return "failed", f"blocked.py clear: {(r.stderr or r.stdout).strip()[:200]}"
    ret = state_dir(loop_dir) / "returning"
    rows = [x for x in (ret.read_text(encoding="utf-8").splitlines() if ret.is_file() else [])
            if not x.startswith(f"{program} {sid} ")]
    os_compat.write_text(ret, "".join(x + "\n" for x in rows + [f"{program} {sid} {secs}"]))
    stamp = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    msg = f"chore(loopster): unblocked {sid}"
    _commit_marker(loop_dir, msg, [prog_rel])
    old = prog.read_text(encoding="utf-8") if prog.is_file() else ""
    did = "owner resolved" if args["reason"] == "owner resolved" else f"owner resolved: {args['reason']}"
    os_compat.write_text(prog, old + f"\n### {sid} — UNBLOCKED — {stamp}\n- Did: {did}\n"
                       "- Handoff: runs next; parked files come back first\n")
    return _commit_paths(loop_dir, req, applier, msg, f"step {sid}: {args['reason']}", [prog_rel])


# ---- rung and tests overrides (CONTROLS § 7.3, § 8.2; OWNER-UX § 6n.1): overlay data, no request, no commit ----
# "overrides" → {program: {step or phase id: rung}}; "tests_overrides" → {program: {step, topic id or the program
# slug: tests level}}, read by engine/testlevel.py (override > {tests:…} tag > LOOPSTER_TESTS_AT_REVIEW > LOOPSTER_TESTS).
OVERRIDE_FIELDS = {"rung": "overrides", "tests": "tests_overrides"}
TEST_LEVELS = ("full", "smart", "changed", "fast", "off")     # engine/testlevel.py LEVELS


def _check_override(loop_dir, program, target, rung=None, tests=None):
    lines = _tasks_lines(loop_dir)
    active = active_program(lines)
    setting = rung is not None or tests is not None
    if not isinstance(program, str) or not SLUG_RE.match(program):
        raise ControlError(f"bad program slug {program!r}")
    if program != active:
        raise ControlError(f"program {program} is not the active program ({active})")
    if target == program:
        if rung is not None:
            raise ControlError("a program target takes --tests only (rung overrides name a step or a phase)")
        if setting and not any(m == " " for _, _, m in _steps(lines)):
            raise ControlError(f"program {program} has no pending step")
    elif isinstance(target, str) and PHASE_RE.match(target):
        start = next((i for i, line in enumerate(lines)
                      if (m := PHASE_HEAD_RE.match(line)) and m.group(1) == target), None)
        if start is None:
            raise ControlError(f"no phase {target} ('## {target} — …') in the active program")
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
        if setting and not any(i in range(start, end) and m == " " for i, _, m in _steps(lines)):
            raise ControlError(f"phase {target} has no pending step")
    else:
        sid = _step_id(target)
        _, mark = _find_step(lines, sid)
        if setting and mark == "x":
            raise ControlError(f"step is done: {sid}")
    if rung is not None:
        ladder = effective(loop_dir)["LOOPSTER_LADDER"][0].split()
        if not isinstance(rung, str) or rung not in ladder:
            raise ControlError(f"rung {rung!r} is not on the ladder ({' '.join(ladder)})")
    if tests is not None and tests not in TEST_LEVELS:
        raise ControlError(f"tests level {tests!r} is not one of {', '.join(TEST_LEVELS)}")
    return target


def _write_overrides(loop_dir, mutate, key, new, field="overrides"):
    """MUTATE({program: {target: value}}) of overlay FIELD (one of OVERRIDE_FIELDS' values), under the lock."""
    with _Locked(loop_dir):
        overlay, err = read_overlay(loop_dir)
        if err:
            raise ControlError(f"{err}; fix or `reset` it first")
        ov = {p: dict(t) for p, t in overlay[field].items() if isinstance(t, dict)}
        old = json.loads(json.dumps(ov))
        mutate(ov)
        overlay[field] = {p: t for p, t in ov.items() if t}
        overlay["updated"] = int(time.time())
        _atomic_write(overlay_path(loop_dir), overlay)
    audit(loop_dir, "override" if field == "overrides" else "override-tests", key, old, new)
    return overlay[field]


def override_set(loop_dir, program, target, rung=None, tests=None):
    """Rung and/or tests override for a pending step, a phase (topic) or, tests only, the whole active program
    (next attempt; § 7.3, OWNER-UX § 6n.1)."""
    key = f"{program}/{target}"
    try:
        if rung is None and tests is None:
            raise ControlError("override set needs --rung or --tests")
        _check_override(loop_dir, program, target, rung, tests)
    except ControlError as e:
        audit(loop_dir, "override", key, None, rung or tests, result=f"rejected: {e}")
        raise
    out = None
    for kind, val in (("rung", rung), ("tests", tests)):
        if val is not None:
            def m(ov, val=val):
                ov.setdefault(program, {})[target] = val
            out = _write_overrides(loop_dir, m, key, val, OVERRIDE_FIELDS[kind])
    return out


def override_clear(loop_dir, program=None, target=None, clear_all=False, kind=None):
    """Remove one override (PROGRAM, TARGET) or, with CLEAR_ALL, every override; KIND "rung" or "tests" limits it
    to that kind (None = both)."""
    key = "all" if clear_all else f"{program}/{target}"
    overlay, _ = read_overlay(loop_dir)
    fields = [OVERRIDE_FIELDS[kind]] if kind else list(OVERRIDE_FIELDS.values())
    what = f"{kind} overrides" if kind else "rung or tests overrides"
    if clear_all:
        hit = [f for f in fields if overlay[f]]
        if not hit:
            audit(loop_dir, "override", key, None, None, result=f"rejected: no {what}")
            raise ControlError(f"there are no {what}")
        for f in hit:
            _write_overrides(loop_dir, lambda ov: ov.clear(), key, None, f)
        return
    hit = [f for f in fields if target in (overlay[f].get(program) or {})]
    if not hit:
        audit(loop_dir, "override", key, None, None, result="rejected: no such override")
        raise ControlError(f"no {what} for {program} {target}")
    for f in hit:
        def m(ov):
            ov[program].pop(target, None)
        _write_overrides(loop_dir, m, key, None, f)


def override_list(loop_dir):
    """{"rung": {program: {target: rung}}, "tests": {program: {target: level}}} of the overlay."""
    overlay, err = read_overlay(loop_dir)
    if err:
        raise ControlError(err)
    return {k: overlay[f] for k, f in OVERRIDE_FIELDS.items()}


def _request_id():
    now = time.time()
    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime(now)) + f".{int(now * 1e6) % 1000000:06d}"
    return f"{stamp}-{os.urandom(3).hex()}"


def _write_json(path, data):
    _atomic_write(Path(path), data)


def make_request(loop_dir, action, args, source="cli", actor=None):
    """Validate and queue a request (loopster/.state/requests/<id>.json). Refusals raise and are audited."""
    loop_dir = Path(loop_dir)
    src = source if isinstance(source, str) and SOURCE_RE.match(source) else None
    try:
        if src is None:
            raise ControlError(f"bad source {source!r} (web, cli or hub)")
        lines = _tasks_lines(loop_dir) if action in TASK_ACTIONS or (Path(loop_dir) / "TASKS.md").is_file() \
            else None
        norm = _check(loop_dir, action, args, lines)
    except ControlError as e:
        audit(loop_dir, "request", action, None, _cut(json.dumps(args, ensure_ascii=False, sort_keys=True)),
              result=f"rejected: {e}", src=src or "cli", actor=actor or _actor())
        raise
    req = {"id": _request_id(), "action": action, "args": norm, "source": src, "actor": actor or _actor(),
           "created": round(time.time(), 6), "program": active_program(lines) if lines is not None else None}
    _write_json(requests_dir(loop_dir) / (req["id"] + ".json"), req)
    audit(loop_dir, "request", action, None, _cut_args(norm), result="ok", rid=req["id"], src=src, actor=req["actor"])
    return req


def pending_requests(loop_dir):
    d = requests_dir(loop_dir)
    out = []
    for p in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            out.append({"id": p.stem, "action": None, "args": {}, "broken": True})
    return out


def _finish(loop_dir, req, folder, **fields):
    req = dict(req, **fields)
    d = requests_dir(loop_dir)
    _write_json(d / folder / (req["id"] + ".json"), req)
    try:
        (d / (req["id"] + ".json")).unlink()
    except FileNotFoundError:
        pass
    return req


def cancel_request(loop_dir, rid, source="cli"):
    """Immediate (§ 8.4): move a still-pending request to requests/failed/ with reason 'cancelled by owner'."""
    if not isinstance(rid, str) or not re.fullmatch(r"[0-9]{8}T[0-9]{6}\.[0-9]{6}-[0-9a-f]{6}", rid):
        raise ControlError(f"bad request id {rid!r}")
    with _Locked(loop_dir, "requests.lock"):
        p = requests_dir(loop_dir) / (rid + ".json")
        try:
            req = json.loads(p.read_text(encoding="utf-8"))
        except FileNotFoundError:
            audit(loop_dir, "action", "request-cancel", rid, None, result="rejected: not pending", src=source)
            raise ControlError(f"request {rid} is not pending") from None
        except ValueError:
            req = {"id": rid}
        _finish(loop_dir, req, "failed", reason="cancelled by owner", finished=round(time.time(), 6))
    audit(loop_dir, "action", "request-cancel", rid, None, result="ok", rid=rid, src=source)
    return req


def _owner_queue_rel(loop_dir):
    env = {k: v for k, v in os.environ.items() if k != "LOOPSTER_OWNER_QUEUE"}
    conf = Path(loop_dir) / "models.conf"
    if _use_bash():
        r = subprocess.run(["bash", "-c", '[ -f "$1" ] && . "$1" >/dev/null 2>&1; printf %s "${LOOPSTER_OWNER_QUEUE:-}"',
                            "controls-owner-queue", str(conf)], capture_output=True, text=True, encoding="utf-8",
                           env=env, timeout=30, stdin=subprocess.DEVNULL)
        q = r.stdout.strip()
    else:
        q = os_compat.read_models_conf(conf, keys=("LOOPSTER_OWNER_QUEUE",)).get("LOOPSTER_OWNER_QUEUE", "").strip()
    q = q or os.environ.get("LOOPSTER_OWNER_QUEUE") or "loopster/OWNER_QUEUE.md"
    if q.startswith("/") or ".." in Path(q).parts or FORBIDDEN.search(q):
        raise ControlError(f"owner-queue path {q!r} is not a plain repository path")
    return q


def _step_text(line):
    """lib.sh step_text: the text without id and tags, whitespace collapsed, first 80 bytes."""
    t = STEP_LINE_RE.sub("", line.rstrip("\n"), count=1)
    t = " ".join(TAG_RE.sub("", t).split())
    return t.encode()[:80].decode(errors="ignore").rstrip(" ")


def _drop_state_rows(loop_dir, program, sid):
    """attempt_put/interrupts_put with 0: forget the step's attempts and interrupts."""
    for name in ("attempts", "interrupts"):
        p = state_dir(loop_dir) / name
        if not p.is_file():
            continue
        keep = [line for line in p.read_text(encoding="utf-8").splitlines(keepends=True)
                if not line.startswith(f"{program} {sid} ")]
        tmp = p.with_name(name + ".tmp")
        os_compat.write_text(tmp, "".join(keep))
        os_compat.replace(tmp, p)


def _deps_module():
    """engine/deps.py (kit 4.2, FEATURES § 14.1) next to this controls.py, or None (an older Loopster)."""
    eng = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine")
    if not os.path.isfile(os.path.join(eng, "deps.py")):
        return None
    if eng not in sys.path:
        sys.path.insert(0, eng)
    try:
        import deps
    except Exception:
        return None
    return deps if hasattr(deps, "Graph") else None


def _dependents_line(lines, sid):
    """lib.sh step_dependents: the ids on the old `  - Dependents:` lines under SID, in order, once each."""
    i, _ = _find_step(lines, sid)
    out = []
    for line in lines[i + 1:_block_end(lines, i)]:
        if line.startswith("  - Dependents:"):
            for d in re.findall(r"S[0-9]+[a-z0-9]*", line[len("  - Dependents:"):]):
                if d not in out:
                    out.append(d)
    return out


def _defer_set(loop_dir, lines, sid):
    """runner.sh defer_step's set: (own, dependents). own = SID and its open SIDdx; dependents = the open steps
    of the dependency graph that depend on SID (the old Dependents line adds edges there), or, without
    engine/deps.py, the open ids on that line (4.1)."""
    marks = {s: m for _, s, m in _steps(lines)}
    deps = _deps_module()
    deps_ids = None
    if deps is not None:
        try:
            sdir = state_dir(loop_dir) / "serial"
            serial = {n for n in os.listdir(sdir) if re.match(r"^S[0-9a-z]+$", n)} if sdir.is_dir() else set()
            deps_ids = deps.Graph("".join(lines), serial=serial).dependents(sid)
        except Exception:
            deps_ids = None
    if deps_ids is None:
        deps_ids = _dependents_line(lines, sid)
    own = [x for x in (sid, f"{sid}dx") if marks.get(x) == " "]
    return own, [d for d in deps_ids if d != f"{sid}dx" and d not in own and marks.get(d) == " "]


def _newest_deferred(lines, i):
    """The reason of the newest `  - Deferred <date>: <reason>` line under step line I, or None."""
    got = None
    for line in lines[i + 1:_block_end(lines, i)]:
        m = re.match(r"^  - Deferred [^:]*: (.*)$", line.rstrip("\n"))
        if m:
            got = m.group(1)
    return got


def _undefer_set(lines, sid):
    """SID, its deferred SIDdx and every `- [~]` step whose newest Deferred line says `depends on deferred SID`."""
    out = []
    for i, s, m in _steps(lines):
        if m != "~":
            continue
        if s in (sid, f"{sid}dx") or _newest_deferred(lines, i) == f"depends on deferred {sid}":
            out.append(s)
    return out


def _edit(loop_dir, req, lines):
    """Make REQ's change to LINES. Returns (new lines, extra paths {rel: new text}, commit body)."""
    a, args = req["action"], req["args"]
    today = time.strftime("%Y-%m-%d", time.gmtime())
    lines = list(lines)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    extra = {}
    if a == "note" and args.get("context"):
        start = next(i for i, line in enumerate(lines) if line.rstrip("\n") == "## Context loading")
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
        while end > start + 1 and not lines[end - 1].strip():
            end -= 1
        lines.insert(end, f"- Note from owner ({today}): {args['text']}\n")
        body = "Context loading note"
    elif a == "note":
        i, _ = _find_step(lines, args["step"])
        lines.insert(_block_end(lines, i), f"  - Note from owner ({today}): {args['text']}\n")
        body = f"step {args['step']}"
    elif a == "append-step":
        i = _steps(lines)[-1][0]
        lines.insert(_block_end(lines, i), f"- [ ] **{args['id']}** {args['text']}\n")
        body = f"step {args['id']}"
    elif a == "defer":
        sid = args["step"]
        i, _ = _find_step(lines, sid)
        program = active_program(lines)
        text = _step_text(lines[i])
        own, deps = _defer_set(loop_dir, lines, sid)
        for ids, why in ((own, args["reason"]), (deps, f"depends on deferred {sid}")):
            for x in ids:
                j, _ = _find_step(lines, x)
                lines[j] = "- [~]" + lines[j][5:]
                lines.insert(_block_end(lines, j), f"  - Deferred {today}: {why}\n")
        req["args"]["_cascade"] = own + deps
        parked = ""
        if _git(loop_dir, "show-ref", "--verify", "--quiet", f"refs/heads/loopster/parked/{sid}",
                check=False).returncode == 0:
            parked = f"; its parked work is on branch loopster/parked/{sid}"
        done_n = sum(1 for _, _, m in _steps(lines) if m == "x")
        total = len(_steps(lines))
        q = _owner_queue_rel(loop_dir)
        qp = _repo_root(loop_dir) / q
        old = qp.read_text(encoding="utf-8") if qp.is_file() else OWNER_QUEUE_HEADER
        if old and not old.endswith("\n"):
            old += "\n"
        extra[q] = old + (f"- {today} · {text or sid} · {program} {sid} · owner: review the deferred step, its "
                          f"diagnosis {sid}dx and dependents {' '.join(deps) or 'none'}{parked} · meanwhile: {done_n}/{total} steps of "
                          f"{program} completed; the runner moved on\n")
        body = f"step {sid}: {args['reason']}"
    elif a == "undo-step":                           # only a stage gate comes here (§ 6.4.5)
        sid = args["step"]
        keep, drop = _gate_note_steps(loop_dir, lines, sid, active_program(lines))
        rx = re.compile(r"^  - Note from owner \(gate " + re.escape(sid) + r"[,)]")
        for x in drop:
            j, _ = _find_step(lines, x)
            end = _block_end(lines, j)
            lines[j:end] = [line for line in lines[j:end] if not rx.match(line)]
        i, _ = _find_step(lines, sid)
        lines[i] = "- [ ]" + lines[i][5:]
        note = f"  - Note from undo ({today}, {req.get('source') or 'cli'}): {args['reason']}; answers removed from " \
               f"{', '.join(drop) or 'no step'}"
        if keep:
            note += f"; {', '.join(keep)} already started and keep{'s' if len(keep) == 1 else ''} them"
        lines.insert(_block_end(lines, i), note + "\n")
        prog_rel = _rel(loop_dir, Path(loop_dir) / "PROGRESS.md")
        pp = _repo_root(loop_dir) / prog_rel
        old = pp.read_text(encoding="utf-8") if pp.is_file() else ""
        if old and not old.endswith("\n"):
            old += "\n"
        extra[prog_rel] = old + (f"\n### {sid} — UNDONE — {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}\n"
                                 f"- Did: owner undo of stage gate {sid} via {req.get('source') or 'cli'}: answers "
                                 f"removed from {', '.join(drop) or 'no step'}; the gate opens again\n"
                                 f"- Handoff: {args['reason']}\n")
        body = f"stage gate {sid}: {args['reason']}"
    elif a == "undefer":
        sid = args["step"]
        ids = _undefer_set(lines, sid)
        for x in ids:
            j, _ = _find_step(lines, x)
            lines[j] = "- [ ]" + lines[j][5:]
            lines.insert(_block_end(lines, j), f"  - Undeferred {today} by owner\n")
        req["args"]["_cascade"] = ids
        body = f"step {sid}" + (f" (with {' '.join(x for x in ids if x != sid)})" if len(ids) > 1 else "")
    else:
        raise ControlError(f"unknown request action {a!r}")
    return lines, extra, body


# ---- stage gates (OWNER-UX § 6.7): gate-answer requests, gate list|show|answer, defer/undo of a gate -------

def _termcolor():
    """engine/termcolor.py of this project's Loopster (kit 4.9, OWNER-UX § 6l Terminal), else None."""
    eng = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine")
    if eng not in sys.path:
        sys.path.insert(0, eng)
    try:
        import termcolor
        return termcolor
    except ImportError:
        return None


def _step_line(text, key, tc, paint):
    """A step listing line with its state mark, the whole line in the state colour when PAINT is on."""
    if tc is None:
        return text
    text += " " + tc.mark(key)
    return paint.line(text, key) if paint is not None else text


def _gates():
    """engine/gates.py of this project's Loopster (kit 4.7)."""
    eng = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine")
    if not os.path.isfile(os.path.join(eng, "gates.py")):
        raise ControlError("this project's Loopster has no engine/gates.py (stage gates need kit 4.7 or later)")
    if eng not in sys.path:
        sys.path.insert(0, eng)
    import gates
    return gates


def _gate_of(lines, sid):
    """The parsed stage gate SID of LINES, or None (not a gate, or a Loopster without gates.py)."""
    try:
        return _gates().find("".join(lines or []), sid)
    except ControlError:
        return None


def _gate_note_steps(loop_dir, lines, sid, program):
    """(kept, removed): the steps gate SID's questions affect, split into started (done, deferred or running:
    their notes stay) and not started (an undo removes the gate's notes there)."""
    g = _gate_of(lines, sid) or {"questions": []}
    marks = {s: m for _, s, m in _steps(lines)}
    run = _running_step(loop_dir, program)
    keep, drop = [], []
    for q in g["questions"]:
        for t in q["affects"]:
            if t in keep or t in drop:
                continue
            (drop if marks.get(t) == " " and t != run and not _workers_running(loop_dir, t) else keep).append(t)
    return keep, drop


GATE_VIA = ("web", "cli", "chat")


def _check_gate_answer(args, lines):
    """gate-answer args: step, answers {Q1: option number | option text | free text}, other [Q ids], amend,
    via (web|cli|chat). The values are checked against the gate's questions; gates.py checks the state."""
    gates = _gates()
    sid = _step_id(args.get("step"))
    g = gates.find("".join(lines), sid)
    if g is None:
        raise ControlError(f"{sid} is not a stage gate in the active program")
    if g["errors"]:
        raise ControlError(f"stage gate {sid} does not parse: {g['errors'][0][1]}")
    amend = args.get("amend") is True
    if g["mark"] != " " and not amend:
        raise ControlError(f"stage gate {sid} is already answered; use --amend to change an answer")
    answers = args.get("answers")
    if not isinstance(answers, dict) or not answers:
        raise ControlError("no answer given (Q1=<option number or text>)")
    other = args.get("other") or []
    if not isinstance(other, list) or not all(isinstance(x, str) for x in other):
        raise ControlError("other must be a list of question ids")
    qs = {q["id"]: q for q in g["questions"]}
    out = {}
    for qid, raw in answers.items():
        q = qs.get(qid)
        if q is None:
            raise ControlError(f"stage gate {sid} has no question {qid} ({', '.join(qs)})")
        if not isinstance(raw, (str, int)) or isinstance(raw, bool):
            raise ControlError(f"{qid}: the answer must be an option number or text")
        try:
            out[qid] = gates._value(q, raw, qid in other)
        except gates.GateError as e:
            raise ControlError(str(e))
    bad = [x for x in other if x not in out]
    if bad:
        raise ControlError(f"--other {', '.join(bad)}: no answer given for it")
    via = args.get("via") or "cli"
    if via not in GATE_VIA:
        raise ControlError(f"via: one of {', '.join(GATE_VIA)}")
    res = {"step": sid, "answers": out, "other": [x for x in other if x in out], "via": via}
    if amend:
        res["amend"] = True
    return res


def _apply_gate_answer(loop_dir, req, program, applier):
    """Record the answers (gates.py answer). The runner applies a complete gate at its next check point; with no
    runner active (`apply`) an open gate whose answers are complete is applied and committed here."""
    gates = _gates()
    args = req["args"]
    sid = args["step"]
    tasks = Path(loop_dir) / "TASKS.md"
    sd = str(state_dir(loop_dir))
    run = _running_step(loop_dir, program)
    src = req.get("source") or "cli"
    by = f"{args.get('via') or src}:{req.get('actor') or ''}".rstrip(":")
    try:
        st = gates.answer(sd, sid, args["answers"], other=args.get("other") or [], by=by,
                          source=args.get("via") if args.get("via") in gates.SOURCES else "cli",
                          amend=bool(args.get("amend")), tasks=tasks.read_text(encoding="utf-8"),
                          running=[run] if run else [], now=None)
    except gates.GateError as e:
        return "failed", str(e)
    got = f"{sid}: {len(st['answers'])} of {len(st['questions'])} answered ({st['status']})"
    text = tasks.read_text(encoding="utf-8")
    if applier == "runner" or sid not in gates.answered(text, sd):
        why = "the runner applies them when it reaches the gate" if st["status"] == "pending" else \
            "the answers are recorded"
        return "ok", f"{got}; {why}; handed to the runner"
    try:
        q_rel = _owner_queue_rel(loop_dir)
    except ControlError:
        q_rel = None
    root = _repo_root(loop_dir)
    try:
        paths = gates.apply(str(tasks), sid, sd, queue=str(root / q_rel) if q_rel else None,
                            progress=str(Path(loop_dir) / "PROGRESS.md"),
                            metrics=str(Path(loop_dir) / "metrics.jsonl"))
    except gates.GateError as e:
        return "failed", str(e)
    rels = [_rel(loop_dir, Path(x)) for x in paths]
    msg = f"chore(loopster): gate {sid} answered"
    _commit_marker(loop_dir, msg, rels)
    pairs = "; ".join(f"{k}={v['value']}" for k, v in st["answers"].items())
    with open(Path(loop_dir) / "loopster.log", "a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}] gate answered: {sid} — {pairs} "
                f"(by {args.get('via') or src})\n")
    return _commit_paths(loop_dir, req, applier, msg, f"stage gate {sid}: {pairs}", rels)


def _gate_pairs(pairs, other, amend):
    """CLI Q1=<n|text> pairs and --other lists → gate-answer args."""
    answers = {}
    for p in pairs or []:
        qid, sep, val = p.partition("=")
        if not sep or not re.match(r"^Q[0-9]+\Z", qid.strip()):
            raise ControlError(f"not an answer: {p!r} (Q1=<option number or text>)")
        answers[qid.strip()] = val
    out = {"answers": answers, "other": [x.strip() for o in other or [] for x in o.split(",") if x.strip()]}
    if amend:
        out["amend"] = True
    return out


def gate_list(loop_dir, step=None):
    """gates.summary of the active program (one gate with STEP)."""
    gates = _gates()
    text = "".join(_tasks_lines(loop_dir))
    gs = gates.summary(text, str(state_dir(loop_dir)))
    if step is None:
        return gs
    d = next((g for g in gs if g["step"] == step), None)
    if d is None:
        raise ControlError(f"{step} is not a stage gate in the active program")
    return d


def _commit_marker(loop_dir, msg, paths):
    """runner_commit_begin: msg= and path= lines; paths of an earlier marker are kept."""
    p = state_dir(loop_dir) / "runner-commit"
    old = []
    if p.is_file():
        old = [line[5:] for line in p.read_text(encoding="utf-8").splitlines() if line.startswith("path=")]
    seen = []
    for x in old + list(paths):
        if x and x not in seen:
            seen.append(x)
    tmp = p.with_name("runner-commit.tmp")
    os_compat.write_text(tmp, f"msg={msg}\n" + "".join(f"path={x}\n" for x in seen))
    os_compat.replace(tmp, p)


def _apply_one(loop_dir, req, applier):
    """Apply one request. Returns ('ok', sha) | ('failed', reason) | ('pending', reason)."""
    if req.get("broken") or req.get("action") not in REQUEST_ACTIONS:
        return "failed", "unreadable request or unknown action"
    if req["action"] not in TASK_ACTIONS:
        return _apply_other(loop_dir, req, applier)
    tasks_rel = _rel(loop_dir, Path(loop_dir) / "TASKS.md")
    try:
        lines = _tasks_lines(loop_dir)
        program = active_program(lines)
        if req.get("program") and req["program"] != program:
            raise ControlError(f"program changed (request for {req['program']}, active {program})")
        # re-validate against the files as they are now; the running-step rule is checked again too
        req = dict(req, args=_check(loop_dir, req["action"], req.get("args"), lines))
    except ControlError as e:
        return "failed", str(e)
    if req["action"] == "undo-step" and not req["args"].get("gate"):
        try:
            return _apply_undo(loop_dir, req, program)
        except ControlError as e:
            return "failed", str(e)
    if _git(loop_dir, "diff", "--quiet", "HEAD", "--", tasks_rel, check=False).returncode != 0:
        return "pending", f"waiting: {tasks_rel} has uncommitted changes"
    if req["action"] == "gate-answer":
        return _apply_gate_answer(loop_dir, req, program, applier)
    try:
        new_lines, extra, body = _edit(loop_dir, req, lines)
    except ControlError as e:
        return "failed", str(e)
    msg = f"chore(loopster): owner {req['action']} via {req.get('source') or 'cli'}"
    paths = [tasks_rel] + list(extra)
    _commit_marker(loop_dir, msg, paths)
    root = _repo_root(loop_dir)
    tasks = Path(loop_dir) / "TASKS.md"
    tmp = tasks.with_name("TASKS.md.tmp")
    os_compat.write_text(tmp, "".join(new_lines))
    os_compat.replace(tmp, tasks)
    for rel, text in extra.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        t = p.with_name(p.name + ".tmp")
        os_compat.write_text(t, text)
        os_compat.replace(t, p)
    cascade = req["args"].get("_cascade") or []
    if req["action"] in ("defer", "undefer"):
        for x in cascade or [req["args"]["step"]]:
            _drop_state_rows(loop_dir, program, x)
    if req["action"] == "undo-step":                 # a stage gate (§ 6.4.5): it opens again from the steps file
        try:
            os.unlink(_gates().state_path(str(state_dir(loop_dir)), req["args"]["step"]))
        except (OSError, ControlError):
            pass
    # on a failed commit the marker stays: the runner's next start commits exactly these paths
    res = _commit_paths(loop_dir, req, applier, msg, body, paths)
    if req["action"] == "defer" and cascade:
        _clear_blocked(loop_dir, program, cascade)   # § 14.4: deferral wins over blocked
    return res


def _clear_blocked(loop_dir, program, ids):
    """blocked.py clear of IDS (deferred steps leave loopster/.state/blocked.json); a missing file or module: nothing."""
    bj = state_dir(loop_dir) / "blocked.json"
    if not bj.is_file():
        return
    try:
        bpy = _blocked_py(loop_dir)
    except ControlError:
        return
    r = subprocess.run([sys.executable, "-B", bpy, "clear", "--state", str(bj), "--program", program or "",
                        "--step", ",".join(ids)], capture_output=True, text=True)
    if r.returncode != 0:
        audit(loop_dir, "apply", "defer", "", "", result=f"blocked.py clear failed: "
              f"{(r.stderr or r.stdout).strip()[:200]}")


def _commit_paths(loop_dir, req, applier, msg, body, paths):
    """git add + commit -- PATHS (marker already written). Returns ('ok', sha) | ('failed', reason)."""
    full = f"{msg}\n\n{body}\nRequest {req['id']} by {req.get('actor')} ({applier})."
    _git(loop_dir, "add", "--", *paths)
    r = _git(loop_dir, "commit", "-q", "-m", full, "--", *paths, check=False)
    if r.returncode != 0:
        return "failed", f"edit made but the commit failed: {(r.stderr or r.stdout).strip()[:300]}"
    (state_dir(loop_dir) / "runner-commit").unlink()
    return "ok", _git(loop_dir, "rev-parse", "--short", "HEAD").stdout.strip()


def _reorder(loop_dir, order):
    """Rename the queued programs so `ls loopster/queue/*.md | sort` gives ORDER. New prefix = the smallest
    14-digit stamp now in the queue + a 3-digit position, so programs queued later still sort after them."""
    q = queue_dir(loop_dir)
    stamps = [m.group(1) for m in (re.match(r"^([0-9]{14})[0-9]*-", n) for n in order) if m]
    base = min(stamps) if stamps else "00000000000000"
    targets = [f"{base}{i:03d}-{re.sub(r'^[0-9]+-', '', n)}" for i, n in enumerate(order)]
    if len(set(targets)) != len(targets):
        raise ControlError("queue entries would get the same name")
    tmp = []
    for i, n in enumerate(order):                     # two passes: a target may be another entry's name
        t = q / f".reorder-{i}.tmp"
        os_compat.replace(q / n, t)
        tmp.append(t)
    for t, name in zip(tmp, targets):
        os_compat.replace(t, q / name)
    return targets


def _conf_line(key, value):
    """A models.conf assignment. An `ere` value may hold `"` and `\\` (never `'`): single quotes keep it
    byte for byte (CONTROLS § 7); every other value is free of `"`, `$`, `` ` `` and `\\`."""
    if CATALOGUE[key]["type"] == "ere":
        return f"{key}='{value}'\n"
    return f'{key}="{value}"\n'


def _apply_other(loop_dir, req, applier):
    """Queue actions (gitignored, no commit), queue-program (new_program.sh) and save-defaults."""
    a = req["action"]
    lines = _tasks_lines(loop_dir) if (Path(loop_dir) / "TASKS.md").is_file() else None
    try:
        args = _check(loop_dir, a, req.get("args"), lines)
    except ControlError as e:
        return "failed", str(e)
    if a in PROBLEM_ACTIONS:
        try:
            return _apply_problem(loop_dir, req, applier, args, lines)
        except (ControlError, OSError) as e:
            return "failed", str(e)
    q = queue_dir(loop_dir)
    if a == "queue-reorder":
        try:
            names = _reorder(loop_dir, args["order"])
        except (ControlError, OSError) as e:
            return "failed", str(e)
        return "ok", "queue order: " + ", ".join(names)
    if a in QUEUE_ACTIONS:
        e, src = args["entry"], q / args["from"] if args["from"] else q
        dest = {"queue-hold": q / "held", "queue-release": q, "queue-remove": q / "removed",
                "queue-restore": q}[a]
        dest.mkdir(parents=True, exist_ok=True)
        if (dest / e).exists():
            return "failed", f"{_rel(loop_dir, dest / e)} already exists"
        os_compat.replace(src / e, dest / e)
        return "ok", f"moved {e} to {_rel(loop_dir, dest)}"
    if a == "queue-program":
        try:
            rc, msg = _run_new_program(loop_dir, args["slug"], args["text"], check_only=False)
        except (ControlError, OSError, subprocess.SubprocessError) as e:
            return "failed", str(e)
        return ("ok", msg) if rc == 0 else ("failed", f"new_program.sh: {msg}")
    if a == "queue-edit":
        path, _ = _queued_file(loop_dir, args["entry"])
        body = "".join(x + "\n" for x in args["text"].replace("\r\n", "\n").rstrip("\n").split("\n")
                       if not re.match(r"^<!-- program: .* -->$", x))
        tmp = path.with_name("." + path.name + ".edit")
        os_compat.write_text(tmp, f"<!-- program: {args['slug']} -->\n" + body)
        os_compat.replace(tmp, path)
        return "ok", f"replaced {path.name}"
    # save-defaults
    conf = Path(loop_dir) / "models.conf"
    conf_rel = _rel(loop_dir, conf)
    if conf.exists() and _git(loop_dir, "ls-files", "--error-unmatch", "--", conf_rel, check=False).returncode == 0 \
            and _git(loop_dir, "diff", "--quiet", "HEAD", "--", conf_rel, check=False).returncode != 0:
        return "pending", f"waiting: {conf_rel} has uncommitted changes"
    overlay, _ = read_overlay(loop_dir)
    vals = {k: overlay["values"][k] for k in args["keys"]}
    text = conf.read_text(encoding="utf-8") if conf.is_file() else ""
    out, done = [], set()
    for line in text.splitlines(keepends=True):
        m = re.match(r"^\s*(?:export\s+)?([A-Z_][A-Z0-9_]*)=", line)
        if m and m.group(1) in vals:
            out.append(_conf_line(m.group(1), vals[m.group(1)]))
            done.add(m.group(1))
        else:
            out.append(line)
    rest = [k for k in vals if k not in done]
    if rest:
        if out and not out[-1].endswith("\n"):
            out[-1] += "\n"
        out.append(f"\n# --- saved by owner {time.strftime('%Y-%m-%d', time.gmtime())} ---\n")
        out += [_conf_line(k, vals[k]) for k in rest]
    msg = f"chore(loopster): owner save-defaults via {req.get('source') or 'cli'}"
    _commit_marker(loop_dir, msg, [conf_rel])
    tmp = conf.with_name("models.conf.tmp")
    os_compat.write_text(tmp, "".join(out))
    os_compat.replace(tmp, conf)
    status, info = _commit_paths(loop_dir, req, applier, msg, "keys " + " ".join(vals), [conf_rel])
    if status != "ok":
        return status, info
    with _Locked(loop_dir):                           # those keys now live in models.conf
        overlay, err = read_overlay(loop_dir)
        if not err:
            for k, v in vals.items():
                if overlay["values"].get(k) == v:
                    del overlay["values"][k]
            overlay["updated"] = int(time.time())
            _atomic_write(overlay_path(loop_dir), overlay)
    audit(loop_dir, "save-defaults", None, vals, None, rid=req.get("id"),
          src="runner" if applier == "runner" else req.get("source"))
    return "ok", info


class _TryLock:
    """flock on PATH: wait up to WAIT seconds (0 = do not block). .ok tells whether it was taken."""

    def __init__(self, path, wait):
        self.path, self.wait, self.fd, self.ok = Path(path), wait, None, False

    def __enter__(self):
        self.lk = os_compat.lock(self.path, wait=self.wait, mode=0o644).__enter__()
        self.fd, self.ok = self.lk.fd, self.lk.ok
        return self

    def __exit__(self, *exc):
        self.lk.__exit__(*exc)


def _pid_dir_busy(d):
    """lib.sh pid_dir_lock fallback (hosts without flock): a live pid in <d>/pid holds it."""
    try:
        return os_compat.pid_alive(int((Path(d) / "pid").read_text(encoding="utf-8").split()[0]))
    except (OSError, ValueError, IndexError):
        return False


def _cut_args(args):
    """Audit form of request args: long texts (queue-program steps) are cut."""
    if not isinstance(args, dict):
        return args
    return {k: (_cut(v) if isinstance(v, str) else v) for k, v in args.items()}


def _run_pending(loop_dir, applier):
    res = {"applied": 0, "failed": 0, "pending": 0, "busy": False, "reasons": [], "results": []}
    with _Locked(loop_dir, "requests.lock"):
        reqs = pending_requests(loop_dir)
        for n, req in enumerate(reqs):
            status, info = _apply_one(loop_dir, req, applier)
            src = "runner" if applier == "runner" else (req.get("source") or "cli")
            now = round(time.time(), 6)
            if status == "pending":
                res["pending"] = len(reqs) - n          # keep the order: later requests wait behind it
                res["reasons"].append(info)
                if req.get("waiting") != info:
                    _write_json(requests_dir(loop_dir) / (req["id"] + ".json"), dict(req, waiting=info))
                    audit(loop_dir, "apply", req.get("action"), None, _cut_args(req.get("args")), result="pending",
                          rid=req.get("id"), src=src, reason=info)
                break
            if status == "ok":
                res["applied"] += 1
                done = {k: v for k, v in req.items() if k != "waiting"}
                key = "commit" if req.get("action") in TASK_ACTIONS + ("save-defaults", "resolve") and \
                    not str(info).endswith("handed to the runner") else "info"
                _finish(loop_dir, done, "done", result="ok", applied_by=applier, finished=now, **{key: info})
                audit(loop_dir, "apply", req.get("action"), None, _cut_args(req.get("args")), result="ok",
                      rid=req.get("id"), src=src, **{key: _cut(info)})
            else:
                res["failed"] += 1
                res["reasons"].append(info)
                _finish(loop_dir, req, "failed", reason=info, applied_by=applier, finished=now)
                audit(loop_dir, "apply", req.get("action"), None, _cut_args(req.get("args")), result=f"failed: {info}",
                      rid=req.get("id"), src=src)
            res["results"].append({"id": req.get("id"), "status": status, "info": info})
    return res


def apply_requests(loop_dir, as_runner=False, start_wait=None):
    """Apply the pending requests in name order (§ 1.4). Never blocks on a busy loop lock."""
    loop_dir = Path(loop_dir)
    if as_runner:
        return _run_pending(loop_dir, "runner")
    wait = START_LOCK_WAIT if start_wait is None else start_wait
    busy = {"applied": 0, "failed": 0, "pending": len(pending_requests(loop_dir)), "busy": True,
            "reasons": ["a runner is active; it applies the requests between attempts"], "results": []}
    if busy["pending"] == 0:
        return dict(busy, busy=False, reasons=[])
    with _TryLock(state_dir(loop_dir) / "start.lock", wait) as start:
        if not start.ok or _pid_dir_busy(state_dir(loop_dir) / "start.lock.d"):
            return busy
        with _TryLock(loop_dir / ".lock", 0) as lock:
            if not lock.ok or _pid_dir_busy(loop_dir / ".lock.d"):
                return busy
            return _run_pending(loop_dir, "apply")


# ---------------------------------------------------------------------------------------------- rung policy
# CONTROLS § 2.3: the model policy of choose_rung, kept here once (the runner calls `controls.py rung`, the
# what-if reuses rung_policy). Rule 1 (tag, else LOOPSTER_DEFAULT_RUNG) stays in runner.sh; this applies 2–10.

def plan_usage_path():
    return machine_value("LOOPSTER_PLAN_USAGE", str(kit_home() / "plan-usage.json"))


def read_plan_usage(path=None):
    """The plan-usage record (statusline.py writes it), or None."""
    try:
        with open(path or plan_usage_path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def step_phase(lines, sid):
    """Phase id (the `## Tn —` heading above step SID), or ''."""
    phase = ""
    for line in lines:
        m = PHASE_HEAD_RE.match(line)
        if m:
            phase = m.group(1)
        elif line.startswith("## "):
            phase = ""
        sm = STEP_LINE_RE.match(line)
        if sm and sm.group(2) == sid:
            return phase
    return ""


TIER_SETTING_KEYS = ("LOOPSTER_DEFAULT_RUNG", "LOOPSTER_FLOOR_RUNG", "LOOPSTER_CEILING_RUNG", "LOOPSTER_FABLE_FALLBACK",
                     "LOOPSTER_LIMIT_FALLBACK_MAX_RUNG", "LOOPSTER_RUNG_TRIAL_FLOOR", "LOOPSTER_VERIFY_RUNG")


def tier_settings(vals, ladder):
    """FEATURES § 21.1 (S022): rung settings given as a tier (LOOPSTER_DEFAULT_RUNG=t4) -> the tier's Claude start on
    LADDER (engine/tiers.py, built-in map), so the 4.7 rules below index the ladder as before. Other values stay."""
    keys = [k for k in TIER_SETTING_KEYS if TIER_RE.match(str(vals.get(k) or ""))]
    if not keys:
        return vals
    try:
        eng = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine")
        if eng not in sys.path:
            sys.path.insert(0, eng)
        import tiers
        m = tiers.load(None, agent_conf={}, ladder=ladder)
    except Exception:  # noqa: BLE001 - no engine beside controls.py: leave the values (the 4.7 rules skip them)
        return vals
    out = dict(vals)
    for k in keys:
        r = m.claude_start(vals[k])
        if r:
            out[k] = r
    return out


# ---- the tier map loopster/tiers.conf (FEATURES § 21.3–21.4, S024) ---------------------------------------------
# `controls.py tiers show|set <tier> <candidates>|reset [<tier>]`: edits the platform's tiers.conf with the engine's
# own validation (engine/tiers.py), one audit line (kind `tiers`) per change; the runner reads the file at the next
# attempt. The web's ⚙ Settings › Tiers and vendors tab reads `tiers` of `show --json --full` and writes through
# POST /api/control {op: "tiers"} (permission settings.throughput, the group of LOOPSTER_VENDOR_POLICY).

def _engine_tiers():
    eng = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine")
    if eng not in sys.path:
        sys.path.insert(0, eng)
    try:
        import tiers
    except ImportError:
        raise ControlError("this project's Loopster has no engine/tiers.py (the tier map needs kit 4.8 or later)") from None
    return tiers


def _tiers_ctx(loop_dir):
    """(tiers module, effective values, ladder, agents.conf sections)."""
    T = _engine_tiers()
    vals = {k: v[0] for k, v in effective(loop_dir).items()}
    ladder = str(vals.get("LOOPSTER_LADDER") or DEFAULT_LADDER).split()
    return T, vals, ladder, T._agents().load_conf()


def _tiers_file(loop_dir):
    return Path(loop_dir) / "tiers.conf"


def _tiers_lines(loop_dir):
    try:
        return _tiers_file(loop_dir).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []


def _tier_of_line(T, line):
    m = T.LINE_RE.match(line.strip())
    return m.group(1) if m and not line.strip().startswith("#") else None


def _candidate_state(T, rung, conf, vals, loop_dir):
    """{rung, agent, installed, usable, reason}: installed = its CLI is on PATH (no `--version` run, no tokens);
    usable = installed, the sandbox mode runs it and its agent is not waiting out a usage limit (§ 21.3)."""
    agent = T.common.rung_agent(rung)
    ag = T._agents()
    try:
        a = ag.get(agent, conf)
        exe = a.default_bin[0] if a.default_bin else agent
    except ag.AgentError:
        exe = agent
    installed = bool(shutil.which(exe))
    reason = "" if installed else f"{exe} not found on PATH"
    sandbox = str(vals.get("LOOPSTER_SANDBOX") or "off")
    if not reason and agent != "claude":
        if sandbox != "off":
            reason = f"LOOPSTER_SANDBOX={sandbox} runs only Claude"
        else:
            try:
                txt = (Path(loop_dir) / ".state" / "agents" / f"{agent}.limit").read_text(encoding="utf-8")
                if int(txt.split()[0]) > time.time():
                    reason = "usage limit"
            except (OSError, ValueError, IndexError):
                pass
    return {"rung": rung, "agent": agent, "installed": installed, "usable": not reason, "reason": reason}


def tiers_view(loop_dir):
    """The ⚙ Settings › Tiers and vendors data: per tier its candidates in order with installed / usable now,
    the default line, whether the file sets it; the file's problems; LOOPSTER_VENDOR_POLICY, LOOPSTER_RUNG_TRIAL_VENDORS."""
    T, vals, ladder, conf = _tiers_ctx(loop_dir)
    m = T.load(str(loop_dir), agent_conf=conf, ladder=ladder)
    set_in_file = {_tier_of_line(T, ln) for ln in _tiers_lines(loop_dir)}
    return {"file": _tiers_file(loop_dir).is_file(),
            "tiers": [{"tier": t, "default": list(T.DEFAULT_MAP[t]), "custom": t in set_in_file,
                       "candidates": [_candidate_state(T, r, conf, vals, loop_dir) for r in m.tiers[t]]}
                      for t in T.TIERS],
            "problems": [{"line": n, "problem": p} for n, p in m.problems],
            "policy": vals.get("LOOPSTER_VENDOR_POLICY") or "same-vendor-first",
            "trial_vendors": str(vals.get("LOOPSTER_RUNG_TRIAL_VENDORS") or "0")}


def _write_tiers(loop_dir, lines):
    p = _tiers_file(loop_dir)
    fd, tmp = tempfile.mkstemp(prefix=".tiers.", suffix=".tmp", dir=p.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + ("\n" if lines else ""))
        os_compat.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


TIERS_HEADER = ["# Loopster tier map: per tier, the candidates in order, <agent>:<model>[-<effort>].",
                "# Efforts: none low medium high xhigh (never max). A missing tier keeps its default line.",
                "# Edit with `loopster controls tiers set <tier> <candidates>` or ⚙ Settings › Tiers and vendors."]


def tiers_set(loop_dir, tier, candidates):
    """Validate TIER's CANDIDATES (engine/tiers.py rules: 1–6, known agent, an effort of the shared scale, never
    max, a Claude candidate on LOOPSTER_LADDER) and write its line; refused = ControlError, audited either way."""
    T, vals, ladder, conf = _tiers_ctx(loop_dir)
    new_txt = " ".join(candidates)
    try:
        if tier not in T.TIERS:
            raise ControlError(f"unknown tier {tier!r} (t1 … t6)")
        if not 1 <= len(candidates) <= 6:
            raise ControlError(f"{tier}: give 1 to 6 candidates")
        good = []
        for it in candidates:
            try:
                r = T._check_candidate(it, conf, ladder)
            except T.TierError as e:
                raise ControlError(str(e)) from None
            if r not in good:
                good.append(r)
    except ControlError as e:
        audit(loop_dir, "tiers", tier, None, new_txt, result=f"rejected: {e}")
        raise
    with _Locked(loop_dir, "tiers.lock"):
        old = T.load(str(loop_dir), agent_conf=conf, ladder=ladder).tiers.get(tier, [])
        items = [r if ":" in r else "claude:" + r for r in good]
        line = f"{tier} = {' '.join(items)}"
        lines, done = _tiers_lines(loop_dir) or list(TIERS_HEADER), False
        out = []
        for ln in lines:
            if _tier_of_line(T, ln) == tier:
                if not done:
                    out.append(line)
                    done = True
                continue
            out.append(ln)
        if not done:
            out.append(line)
        _write_tiers(loop_dir, out)
    audit(loop_dir, "tiers", tier, " ".join(old), " ".join(good))
    return good


def tiers_reset(loop_dir, tier=None):
    """Remove TIER's line (None = every tier line) so the built-in default applies; comments stay."""
    T, vals, ladder, conf = _tiers_ctx(loop_dir)
    if tier is not None and tier not in T.TIERS:
        audit(loop_dir, "tiers", tier, None, None, result="rejected: unknown tier")
        raise ControlError(f"unknown tier {tier!r} (t1 … t6)")
    with _Locked(loop_dir, "tiers.lock"):
        before = T.load(str(loop_dir), agent_conf=conf, ladder=ladder).tiers
        lines = _tiers_lines(loop_dir)
        keep = [ln for ln in lines if not (_tier_of_line(T, ln) and (tier is None or _tier_of_line(T, ln) == tier))]
        if lines:
            _write_tiers(loop_dir, keep)
    old = " ".join(before[tier]) if tier else "; ".join(f"{t} = {' '.join(before[t])}" for t in T.TIERS)
    audit(loop_dir, "tiers", tier or "all", old, "default")


def rung_policy(vals, tag, step="", phase="", overrides=None, usage=None, now=None, trial="off", counted=0,
                last="", diagnosed=False, fable_blocked=False):
    """Apply rules 2–10 of CONTROLS § 2.3 to TAG (rule 1's result, a ladder rung). VALS: {key: value} of the
    effective controls; OVERRIDES: {step or phase id: rung} of the active program; USAGE: the plan-usage record.
    Returns {base, planned, rung, top, fallback, log}: base = rules 2–6 (the step's policy rung), planned =
    after the trial shift, escalation and diagnosis, rung = after the Fable fallback, top = the effective top
    (highest allowed rung at or below the ceiling; the floor wins), fallback = the mapped Fable fallback, log =
    one line per rule that changed the rung, with its reason."""
    ladder = vals["LOOPSTER_LADDER"].split()
    vals = tier_settings(vals, ladder)
    idx = {r: i for i, r in enumerate(ladder)}
    allowed_set = set(vals.get("LOOPSTER_ALLOWED_RUNGS", "").split()) & set(ladder) or set(ladder)
    log = []

    def note(rule, a, b, why):
        if a != b:
            log.append(f"{step} {rule} {a} -> {b} ({why})")

    def amap(r):
        i = idx[r]
        return next((x for x in ladder[i:] if x in allowed_set), None) or \
            next((x for x in reversed(ladder[:i]) if x in allowed_set), r)

    floor = vals.get("LOOPSTER_FLOOR_RUNG", "")
    floor = floor if floor in idx else ""
    ceiling = vals.get("LOOPSTER_CEILING_RUNG", "")
    ceiling = ceiling if ceiling in idx else ""
    top = effective_top(vals)

    def clamp(r):
        return top if idx[r] > idx[top] else r

    r = tag if tag in idx else vals["LOOPSTER_DEFAULT_RUNG"]
    is_dx = step.endswith("dx")
    # 2. override: step, else phase (not for diagnose steps); both win over the tag
    ov = overrides or {}
    for key, what in ((step, "step override"), ("" if is_dx else phase, f"phase {phase} override")):
        if key and isinstance(ov.get(key), str):
            if ov[key] in idx:
                note("override", r, ov[key], what)
                r = ov[key]
            else:
                log.append(f"{step} {what} {ov[key]!r} ignored: not on the ladder")
            break
    # 3. auto-downgrade under weekly plan usage (fresh data only; never for diagnose steps)
    try:
        at = float(vals.get("LOOPSTER_DOWNGRADE_AT", "0") or 0)
    except ValueError:
        at = 0.0
    if at > 0 and not is_dx and not diagnosed:
        now = int(time.time()) if now is None else now
        week = (usage or {}).get("seven_day") if isinstance(usage, dict) else None
        pct = week.get("used_percentage") if isinstance(week, dict) else None
        max_age = duration_secs(vals.get("LOOPSTER_GUARD_MAX_AGE", "30m")) or 1800
        try:
            age = now - int((usage or {}).get("updated", 0))
            pct = float(pct) if pct is not None else None
        except (TypeError, ValueError):
            age, pct = None, None
        if pct is None or age is None:
            log.append(f"{step} no plan-usage data: downgrade ignored")
        elif age > max_age:
            log.append(f"{step} plan-usage data is {age // 60} min old: downgrade ignored")
        elif pct >= at and idx[r] > 0:
            d = ladder[idx[r] - 1]
            note("downgraded", r, d, f"weekly plan usage {pct:g}% >= {at:g}%")
            r = d
    # 4. allowed rungs; 5. floor (then allowed again); 6. ceiling
    m = amap(r)
    note("allowed", r, m, "not in LOOPSTER_ALLOWED_RUNGS")
    r = m
    if floor and idx[r] < idx[floor]:
        m = amap(floor)
        note("floor", r, m, f"LOOPSTER_FLOOR_RUNG {floor}")
        r = m
    m = clamp(r)
    note("ceiling", r, m, f"LOOPSTER_CEILING_RUNG {ceiling}")
    r = base = m
    # 7. trial shift: the next allowed rung below, never below the floor
    if trial == "shifted" and counted == 0:
        d = next((x for x in reversed(ladder[:idx[r]]) if x in allowed_set), None)
        if d and not (floor and idx[d] < idx[floor]):
            r = d
    # 8. escalation after a counted failure
    if counted > 0 and vals.get("LOOPSTER_ESCALATE", "1") == "1" and last in idx:
        e = escalate_from(vals, last)
        plain = ladder[min(idx[last] + 1, len(ladder) - 1)]
        if idx[base] > idx[e]:
            e = base
        if idx[base] > idx[plain]:
            plain = base
        note("escalation", plain, e, f"by {vals.get('LOOPSTER_ESCALATE_BY', '1')}, allowed rungs, ceiling {top}")
        r = e
    # 9. a diagnosed step runs on the effective top
    if diagnosed:
        note("diagnosed", ladder[-1], top, "effective top: allowed rungs at or below the ceiling")
        r = top
    planned = r
    # 10. Fable fallback, mapped to allowed and clamped to the ceiling
    fb = vals.get("LOOPSTER_FABLE_FALLBACK", "opus-xhigh")
    fallback = clamp(amap(fb)) if fb in idx else fb
    if r.split("-")[0] == "fable" and fable_blocked:
        note("fable fallback", fb, fallback, "allowed rungs, ceiling")
        r = fallback
    return {"base": base, "planned": planned, "rung": r, "top": top, "fallback": fallback, "log": log}


def effective_top(vals):
    """The highest allowed rung at or below LOOPSTER_CEILING_RUNG; the floor wins if floor and ceiling cross."""
    ladder = vals["LOOPSTER_LADDER"].split()
    idx = {r: i for i, r in enumerate(ladder)}
    allowed = [r for r in ladder if r in (set(vals.get("LOOPSTER_ALLOWED_RUNGS", "").split()) & set(ladder) or idx)]
    floor, ceiling = vals.get("LOOPSTER_FLOOR_RUNG", ""), vals.get("LOOPSTER_CEILING_RUNG", "")
    below = [r for r in allowed if ceiling not in idx or idx[r] <= idx[ceiling]]
    top = below[-1] if below else allowed[0]
    if floor in idx and idx[top] < idx[floor]:
        top = next((r for r in allowed if idx[r] >= idx[floor]), allowed[-1])
    return top


def escalate_from(vals, rung):
    """The rung an escalation from RUNG reaches: LOOPSTER_ESCALATE_BY allowed rungs up, never above the top."""
    ladder = vals["LOOPSTER_LADDER"].split()
    if rung not in ladder:
        return rung
    top = effective_top(vals)
    allowed_set = set(vals.get("LOOPSTER_ALLOWED_RUNGS", "").split()) & set(ladder) or set(ladder)
    try:
        by = max(1, min(2, int(vals.get("LOOPSTER_ESCALATE_BY", "1") or 1)))
    except ValueError:
        by = 1
    e = rung
    for _ in range(by):
        nxt = next((x for x in ladder[ladder.index(e) + 1:] if x in allowed_set), None)
        if nxt is None:
            break
        e = nxt
    if ladder.index(e) > ladder.index(top):
        e = top if ladder.index(top) >= ladder.index(rung) else rung
    return e


def rung_cli(loop_dir, program, step, tag, **kw):
    vals = {k: v for k, (v, _) in effective(loop_dir).items()}
    overlay, _ = read_overlay(loop_dir)
    ov = overlay["overrides"].get(program) if program else None
    phase = ""
    try:
        phase = step_phase(_tasks_lines(loop_dir), step) if step else ""
    except ControlError:
        pass
    usage = read_plan_usage() if (vals.get("LOOPSTER_DOWNGRADE_AT", "0") or "0") not in ("0", "") else None
    return vals, rung_policy(vals, tag, step=step, phase=phase, overrides=ov if isinstance(ov, dict) else None,
                             usage=usage, **kw)



# ---------------------------------------------------------------------------------------------- what-if
# CONTROLS § 9.5: the projected effect of proposed settings and rung overrides on the active program's pending
# steps. Same rung code as the runner (rung_policy), the calibration of metrics; nothing is written.

WHATIF_COST_PER_MTOK = {"haiku": 0.2, "sonnet": 0.6, "opus": 1.0, "fable": 2.0}  # cost-eq. per million tokens
WHATIF_TARGET_RE = re.compile(r"^(S[0-9a-z]{1,16}|T[0-9]{1,3}[a-z]?)\Z")


def _metrics():
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import metrics
    return metrics


def _cost_rates(records):
    """Cost-eq. per token by model (claude, opus, …) from finished attempts, else WHATIF_COST_PER_MTOK."""
    sums = {}
    for r in records:
        tok, cost = r.get("tokens_total"), r.get("cost_usd")
        if isinstance(tok, int) and tok > 0 and isinstance(cost, (int, float)) and cost > 0 and r.get("rung"):
            t = sums.setdefault(str(r["rung"]).split("-")[0], [0, 0.0])
            t[0] += tok
            t[1] += float(cost)
    rates = {m: v / 1e6 for m, v in WHATIF_COST_PER_MTOK.items()}
    rates.update({m: c / t for m, (t, c) in sums.items() if t})
    return rates


def _whatif_values(loop_dir, proposal, errors):
    """The overlay values with PROPOSAL merged in (preset, then values, then unset); bad entries go to ERRORS."""
    overlay, err = read_overlay(loop_dir)
    vals = dict(overlay["values"])
    name = proposal.get("preset")
    if name:
        try:
            _, keys = get_preset(name)
            if keys is None:
                vals.clear()
            else:
                for k, v in keys.items():
                    if k in CATALOGUE:
                        vals.pop(k, None) if v is None else vals.__setitem__(k, v)
        except ControlError as e:
            errors["preset"] = str(e)
    layers = _layers(loop_dir, None)
    ladder = (vals.get("LOOPSTER_LADDER") or _merge(layers, {})[0]["LOOPSTER_LADDER"][0]).split()
    for k, v in (proposal.get("values") or {}).items():
        if k not in CATALOGUE:
            errors[k] = f"unknown key {k!r}"
            continue
        try:
            vals[k] = validate_value(k, v if isinstance(v, str) else str(v), ladder)
        except ControlError as e:
            errors[k] = str(e)
    for k in proposal.get("unset") or []:
        if k not in CATALOGUE:
            errors[k] = f"unknown key {k!r}"
        else:
            vals.pop(k, None)
    eff, _ = _merge(layers, vals)
    flat = {k: v for k, (v, _) in eff.items()}
    for msg in rule_violations(flat):
        errors.setdefault("rules", msg)
    return overlay, flat, err


def _project(steps, start, pause, windows, tz):
    """(finish epoch, first wait) when STEPS' seconds run one after another from START, a new step starting
    only inside a run window (the running one finishes), PAUSE seconds between steps."""
    t, wait = start, None
    for i, secs in enumerate(steps):
        if windows:
            n = window_next(windows, tz, t)
            if n:
                wait = wait or {"kind": "window", "next_start": n}
                t = n
        t += secs + (pause if i < len(steps) - 1 else 0)
    return t, wait


def whatif(loop_dir, proposal, now=None):
    """CONTROLS § 9.5: before/after projection for PROPOSAL {values, unset, preset, overrides}. Read only."""
    lm = _metrics()
    now = int(time.time()) if now is None else int(now)
    errors, warnings = {}, []
    overlay, after_vals, err = _whatif_values(loop_dir, proposal, errors)
    if err:
        warnings.append(err)
    before_vals = {k: v for k, (v, _) in effective(loop_dir).items()}
    lines = _tasks_lines(loop_dir)
    program = active_program(lines)
    ov_before = overlay["overrides"].get(program)
    ov_before = dict(ov_before) if isinstance(ov_before, dict) else {}
    ov_after = dict(ov_before)
    ladder_after = after_vals["LOOPSTER_LADDER"].split()
    for target, rung in (proposal.get("overrides") or {}).items():
        if not isinstance(target, str) or not WHATIF_TARGET_RE.match(target):
            errors[str(target)[:40]] = "bad step or phase id"
        elif rung is None:
            ov_after.pop(target, None)
        elif not isinstance(rung, str) or rung not in ladder_after:
            errors[target] = f"{rung!r} is not on the ladder"
        else:
            ov_after[target] = rung
    usage = None
    if any((v.get("LOOPSTER_DOWNGRADE_AT", "0") or "0") not in ("0", "") for v in (before_vals, after_vals)):
        usage = read_plan_usage()
    records = lm.load_records(lm.history_files(str(loop_dir)))
    cal = lm.calibration(str(loop_dir), records)
    rates = _cost_rates(records)
    rows, sides = [], {"before": [], "after": []}
    for i, sid, mark in _steps(lines):
        if mark != " ":
            continue
        tag = lm.parse_tag(lines[i])
        phase = step_phase(lines, sid)
        trung = tag.get("rung") or before_vals["LOOPSTER_DEFAULT_RUNG"]
        secs0, tok0, _ = lm.estimate(str(loop_dir), trung, tag, cal)
        c0 = cal.get(trung) or (secs0, tok0, "")
        got = {}
        for side, vals, ov in (("before", before_vals, ov_before), ("after", after_vals, ov_after)):
            res = rung_policy(vals, tag.get("rung") or vals["LOOPSTER_DEFAULT_RUNG"], step=sid, phase=phase,
                              overrides=ov, usage=usage, now=now)
            r = res["planned"]
            for line in res["log"]:
                if "ignored" in line and side == "after":
                    w = line.split(" ", 1)[1] if line.startswith(sid + " ") else line
                    if w not in warnings:
                        warnings.append(w)
            cr = cal.get(r) or c0
            secs = int(round(secs0 * cr[0] / c0[0])) if c0[0] else secs0
            tok = int(round(tok0 * cr[1] / c0[1])) if c0[1] else tok0
            cost = tok * rates.get(r.split("-")[0], rates["opus"])
            got[side] = r
            sides[side].append((secs, tok, cost))
        if got["before"] != got["after"]:
            rows.append({"id": sid, "before": got["before"], "after": got["after"]})
    out = {"ok": True, "errors": errors, "warnings": warnings, "steps": rows, "waits": []}
    hold = _read_kv(state_dir(loop_dir) / "owner_hold")
    for side, vals in (("before", before_vals), ("after", after_vals)):
        start, waits = now, []
        if hold is not None:
            until = _num(hold.get("until")) or 0
            waits.append({"kind": "hold", "until": until or None})
            start = max(now, until)
        try:
            pause = int(vals.get("PAUSE_SECONDS", "0") or 0)
        except ValueError:
            pause = 0
        try:
            parse_windows(vals.get("LOOPSTER_RUN_WINDOWS", ""))
            windows = vals.get("LOOPSTER_RUN_WINDOWS", "")
        except ControlError:
            windows = ""
        steps = sides[side]
        finish, wait = _project([s for s, _, _ in steps], start, pause, windows, vals.get("LOOPSTER_RUN_TZ", ""))
        if wait:
            waits.append(wait)
        if hold is not None and not (_num(hold.get("until")) or 0):
            finish = None  # held until released: no finish to project
        out[side] = {"remaining_secs": sum(s for s, _, _ in steps), "tokens": sum(t for _, t, _ in steps),
                     "cost": round(sum(c for _, _, c in steps), 4), "finish": finish if steps else now,
                     "steps": len(steps)}
        if side == "after":
            out["waits"] = waits
    return out

# ---------------------------------------------------------------------------------------------- machine policy
# CONTROLS §§ 5, 7.4: ~/.claude/loopster/policy.json (LOOPSTER_POLICY overrides the path), written only here
# (atomic, flock on policy.json.lock), audited to policy.log. Every 3.7 runner reads it before an attempt
# (`controls.py policy runner`): max_active_workers (slots next to the policy file), priority, plan_guard.

POLICY_VERSION = 1
POLICY_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}\Z")    # server.py ID_RE
POLICY_MAX_WORKERS = 32
POLICY_MAX_PRIORITY = 64
POLICY_GUARD_KEYS = ("weekly", "five_hour")
# FEATURES § 12.7: this machine's cap on remote control from a hub (set only here, never by a remote action)
POLICY_REMOTE_CONTROL = ("off", "view", "actions", "full")
POLICY_CHANNEL = ("off", "on")    # FEATURES § 12.9: the preview channel into terminal sessions (default off)
# 4.5 S009t (OWNER-UX § 6c, § 6k.2): the plan-usage % at which the logo turns amber and the Warnings section warns.
# Plan usage belongs to the account, so this is one machine value (it replaced the per-project LOOPSTER_WARN_USAGE_PCT).
WARN_USAGE_DEFAULT = 90
WARN_USAGE_RANGE = (50, 99)
# 4.11: the machine-load warning levels; key -> (label, default, lowest, highest).
# kit/engine/health.py LEVELS holds the same numbers (a test keeps them equal). warn_load_per_cpu takes one decimal.
HEALTH_LEVELS = {
    "warn_load_per_cpu": ("Busy load level", 1.5, 0.5, 10),
    "warn_cpu_pressure_pct": ("CPU pressure level", 40, 5, 95),
    "warn_cpu_busy_pct": ("Processor busy level", 90, 50, 100),
    "warn_free_memory_pct": ("Low memory level", 10, 1, 50),
    "warn_free_disk_gb": ("Low disk level", 5, 1, 1000),
}
# 4.13 (CAPACITY.md § 6): what engine/capacity.py leaves free; key -> (label, default, lowest, highest), one decimal each.
# Default None: a share of the memory (20 %, at least 1 and at most 8 GB).
CAPACITY_LEVELS = {
    "keep_free_memory_gb": ("Memory to keep free", None, 1, 512),
    "start_max_load_per_cpu": ("Load that stops new starts", 1.25, 0.5, 10),
}
DECIMAL_LEVELS = ("warn_load_per_cpu",) + tuple(CAPACITY_LEVELS)
POLICY_KEYS = ("max_active_workers", "priority", "plan_guard", "remote_control", "channel",
               "warn_usage_pct") + tuple(HEALTH_LEVELS) + tuple(CAPACITY_LEVELS)
POLICY_KEY_NAMES = "max_active_workers, priority, plan_guard, remote_control, channel, warn_usage_pct, " + \
    ", ".join((*HEALTH_LEVELS, *CAPACITY_LEVELS))


def policy_path():
    return Path(machine_value("LOOPSTER_POLICY", str(kit_home() / "policy.json")))


def slots_dir():
    """slot-<i>.lock and waiting/ heartbeats live next to the policy file (a test policy gets its own)."""
    return policy_path().parent / "slots"


def policy_log_path():
    if os.environ.get("LOOPSTER_WEB_STATE"):
        return Path(os.environ["LOOPSTER_WEB_STATE"]) / "policy.log"
    if os.environ.get("LOOPSTER_POLICY"):       # a test policy never logs into the real ~/.claude
        return policy_path().parent / "policy.log"
    return kit_home() / "web" / "state" / "policy.log"


def platform_id(root):
    """<basename>-<first 6 hex of sha1(root)>, as server.py platform_id and runner.sh PLATFORM_ID."""
    import hashlib
    root = str(root)
    return "%s-%s" % (os.path.basename(root.rstrip("/")) or "root", hashlib.sha1(root.encode()).hexdigest()[:6])


def _policy_int(v, what, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, str)) or (isinstance(v, str) and not INT_RE.match(v)):
        raise ControlError(f"{what}: not a whole number: {v!r}")
    n = int(v)
    if not lo <= n <= hi:
        raise ControlError(f"{what}: {n} outside {lo}-{hi}")
    return n


def _policy_level(v, what):
    """A machine level (HEALTH_LEVELS, CAPACITY_LEVELS): a whole number in its range; DECIMAL_LEVELS also one
    decimal (2.5). Raw JSON values or CLI strings."""
    _label, _default, lo, hi = HEALTH_LEVELS.get(what) or CAPACITY_LEVELS[what]
    if what not in DECIMAL_LEVELS:
        return _policy_int(v, what, lo, hi)
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise ControlError(f"{what}: not a number: {v!r}")
    text = repr(v) if isinstance(v, float) else str(v)
    if not re.match(r"^[0-9]{1,3}(\.[0-9])?$", text.strip()):
        raise ControlError(f"{what}: not a number with at most one decimal: {v!r}")
    n = float(text)
    if not lo <= n <= hi:
        raise ControlError(f"{what}: {text} outside {lo}-{hi}")
    return int(n) if n == int(n) else n


def validate_policy(data):
    """The normalised policy (only set keys), or ControlError. Raw JSON values or CLI strings."""
    if not isinstance(data, dict):
        raise ControlError("the policy is not a JSON object")
    out = {}
    for k, v in data.items():
        if k == "version":
            if v != POLICY_VERSION:
                raise ControlError(f"unsupported policy version {v!r}")
        elif k == "max_active_workers":
            out[k] = _policy_int(v, k, 0, POLICY_MAX_WORKERS)
        elif k == "priority":
            if not isinstance(v, list):
                raise ControlError("priority: not a list of platform ids")
            if len(v) > POLICY_MAX_PRIORITY:
                raise ControlError(f"priority: more than {POLICY_MAX_PRIORITY} platforms")
            for pid in v:
                if not isinstance(pid, str) or not POLICY_ID_RE.match(pid):
                    raise ControlError(f"priority: not a platform id: {pid!r}")
            if len(set(v)) != len(v):
                raise ControlError("priority: a platform is listed twice")
            out[k] = list(v)
        elif k == "plan_guard":
            if not isinstance(v, dict):
                raise ControlError("plan_guard: not an object")
            g = {}
            for gk, gv in v.items():
                if gk not in POLICY_GUARD_KEYS:
                    raise ControlError(f"plan_guard: unknown key {gk!r} (weekly, five_hour)")
                g[gk] = _policy_int(gv, f"plan_guard.{gk}", 0, 100)
            out[k] = g
        elif k == "remote_control":
            if v not in POLICY_REMOTE_CONTROL:
                raise ControlError("remote_control: one of " + ", ".join(POLICY_REMOTE_CONTROL))
            out[k] = v
        elif k == "channel":
            if v not in POLICY_CHANNEL:
                raise ControlError("channel: one of " + ", ".join(POLICY_CHANNEL))
            out[k] = v
        elif k == "warn_usage_pct":
            out[k] = _policy_int(v, k, *WARN_USAGE_RANGE)
        elif k in HEALTH_LEVELS or k in CAPACITY_LEVELS:
            out[k] = _policy_level(v, k)
        else:
            raise ControlError(f"unknown policy key {k!r} ({POLICY_KEY_NAMES})")
    return out


def read_policy(path=None):
    """(policy, error, exists): a missing file = ({}, None, False); unreadable or invalid = ({}, error, True)."""
    p = Path(path) if path else policy_path()
    try:
        text = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}, None, False
    except OSError as e:
        return {}, f"unreadable: {e}", True
    try:
        return validate_policy(json.loads(text)), None, True
    except ValueError as e:      # ControlError is a ValueError, as is a JSON error
        return {}, f"invalid: {e}", True


def known_platform_ids():
    """Platform ids found under the machine's LOOPSTER_WEB_ROOTS (default ~/projects), as server.py scans them."""
    ids = set()
    try:
        import config
        bases = config.web_roots()
    except ImportError:
        dirs = os.environ.get("LOOPSTER_WEB_ROOTS") or os.path.expanduser("~/projects")
        bases = [d for d in dirs.split(os.pathsep) if d]
    for base in bases:
        for pat in ("*", os.path.join("*", "*")):
            for rl in Path(base).glob(os.path.join(pat, "loopster", "runner.sh")):
                ids.add(platform_id(os.path.dirname(os.path.dirname(str(rl)))))
    return ids


def policy_audit(key, old, new, result="ok", src=None):
    p = policy_log_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    entry = {"t": round(time.time(), 6), "src": src or os.environ.get("LOOPSTER_CONTROLS_SRC", "cli"),
             "actor": _actor(), "kind": "policy", "key": key, "old": old, "new": new, "result": _cut(result),
             "path": str(policy_path())}
    fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os_compat.O_BINARY, 0o600)
    try:
        os.write(fd, (json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n").encode())
    finally:
        os.close(fd)
    return entry


def read_policy_log(n=20):
    try:
        lines = policy_log_path().read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    out = []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict):
            out.append(e)
    return out[-n:] if n else out


def policy_set(changes, src=None, result="ok"):
    """Apply a partial change ({key: value}; None removes; plan_guard merges per key, None removes one)
    under flock policy.json.lock; validate the whole result, write atomically, audit each changed key.
    Returns (old policy, new policy, warnings)."""
    if not isinstance(changes, dict) or not changes:
        raise ControlError("nothing to set")
    p = policy_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    lk = os_compat.lock(p.with_name(p.name + ".lock")).__enter__()
    try:
        old, err, _ = read_policy(p)          # an invalid file is replaced by the owner's change
        new = json.loads(json.dumps(old))
        for k, v in changes.items():
            if k == "plan_guard" and isinstance(v, dict):
                g = dict(new.get("plan_guard") or {})
                for gk, gv in v.items():
                    if gv is None:
                        g.pop(gk, None)
                    else:
                        g[gk] = gv
                if g:
                    new["plan_guard"] = g
                else:
                    new.pop("plan_guard", None)
            elif v is None:
                new.pop(k, None)
            else:
                new[k] = v
        new = validate_policy(new)
        warnings = []
        if "priority" in changes and new.get("priority"):
            known = known_platform_ids()
            unknown = [i for i in new["priority"] if i not in known]
            if unknown:
                warnings.append("priority: unknown platform id(s) kept: " + ", ".join(unknown))
        if new != old or err:
            _atomic_write(p, dict(new, version=POLICY_VERSION))
            for k in sorted(set(old) | set(new)):
                if old.get(k) != new.get(k):
                    policy_audit(k, old.get(k), new.get(k), result=result, src=src)
            if err and new == old:
                policy_audit("*", err, new, result="invalid file replaced", src=src)
        if old.get("channel") == "on" and new.get("channel") != "on":
            _drop_channel_queues()
        return old, new, warnings
    finally:
        lk.__exit__(None, None, None)


def _drop_channel_queues():
    """Turning the channel key off drops every queued channel message (FEATURES § 12.9)."""
    d = Path(os.environ.get("LOOPSTER_WEB_STATE") or (kit_home() / "web" / "state")) / "channels"
    for p in (d.glob("*.queue.json") if d.is_dir() else ()):
        try:
            p.unlink()
        except OSError:
            pass


def policy_cli_changes(key, values):
    """`policy set KEY VALUE…` → a changes dict (CLI strings, validated by policy_set)."""
    if key == "max_active_workers":
        if len(values) != 1:
            raise ControlError("max_active_workers takes one value")
        return {key: _policy_int(values[0], key, 0, POLICY_MAX_WORKERS)}
    if key == "priority":
        return {key: list(values)}
    if key.startswith("plan_guard.") and key.split(".", 1)[1] in POLICY_GUARD_KEYS:
        if len(values) != 1:
            raise ControlError(f"{key} takes one value")
        return {"plan_guard": {key.split(".", 1)[1]: _policy_int(values[0], key, 0, 100)}}
    if key == "remote_control":
        if len(values) != 1 or values[0] not in POLICY_REMOTE_CONTROL:
            raise ControlError("remote_control takes one of " + ", ".join(POLICY_REMOTE_CONTROL))
        return {key: values[0]}
    if key == "channel":
        if len(values) != 1 or values[0] not in POLICY_CHANNEL:
            raise ControlError("channel takes one of " + ", ".join(POLICY_CHANNEL))
        return {key: values[0]}
    if key == "warn_usage_pct":
        if len(values) != 1:
            raise ControlError("warn_usage_pct takes one value")
        return {key: _policy_int(values[0], key, *WARN_USAGE_RANGE)}
    if key in HEALTH_LEVELS or key in CAPACITY_LEVELS:
        if len(values) != 1:
            raise ControlError(f"{key} takes one value")
        return {key: _policy_level(values[0], key)}
    raise ControlError(f"unknown policy key {key!r} (max_active_workers, priority, plan_guard.weekly, "
                       "plan_guard.five_hour, remote_control, channel, warn_usage_pct, "
                       + ", ".join((*HEALTH_LEVELS, *CAPACITY_LEVELS)) + ")")


def warn_usage_pct(pol=None):
    """The machine's plan-usage warning level: the policy's warn_usage_pct, else WARN_USAGE_DEFAULT (also when the
    policy file is unreadable or invalid)."""
    if pol is None:
        pol = read_policy()[0]
    v = pol.get("warn_usage_pct") if isinstance(pol, dict) else None
    lo, hi = WARN_USAGE_RANGE
    return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else WARN_USAGE_DEFAULT


def _warn_usage_marker():
    return policy_path().parent / "warn_usage_pct.migrated"


def _legacy_warn_usage(loop_dir=None):
    """(value, where) of a LOOPSTER_WARN_USAGE_PCT set before 4.5 S009t, first found: the loop's controls overlay, its
    models.conf, the machine config.env; (None, None) when none is set."""
    key = "LOOPSTER_WARN_USAGE_PCT"
    if loop_dir:
        ov, _ = read_overlay(loop_dir)
        v = (ov.get("values") or {}).get(key)
        if v not in (None, ""):
            return str(v), "controls overlay of " + str(Path(loop_dir).resolve().parent.name)
        conf = Path(loop_dir) / "models.conf"
        if conf.is_file():
            v = os_compat.read_models_conf(conf, keys={key}).get(key)
            if v not in (None, ""):
                return str(v), "models.conf of " + str(Path(loop_dir).resolve().parent.name)
    try:
        import config
        v = config.load(warn=False).get(key)
    except ImportError:
        v = None
    if v not in (None, ""):
        return str(v), "machine config.env"
    return None, None


def migrate_warn_usage(loop_dir=None):
    """Once per machine (4.5 S009t): a LOOPSTER_WARN_USAGE_PCT set before becomes the policy's warn_usage_pct, only
    while the policy is valid and has none. The policy log gets the line (src "migrate", where it came from); a
    marker next to the policy file keeps it from running again. Returns the line, or None when nothing moved."""
    try:
        if _warn_usage_marker().exists():
            return None
        pol, err, _ = read_policy()
        if err:
            return None
        if "warn_usage_pct" in pol:
            _mark_warn_usage("policy already set")
            return None
        raw, where = _legacy_warn_usage(loop_dir)
        if raw is None:
            return None
        lo, hi = WARN_USAGE_RANGE
        try:
            n = int(raw.strip())
        except ValueError:
            return None
        n = min(max(n, lo), hi)          # the old range was 50-100: 100 becomes the highest level, 99
        line = f"warn_usage_pct={n} read once from LOOPSTER_WARN_USAGE_PCT={raw.strip()} ({where})"
        policy_set({"warn_usage_pct": n}, src="migrate", result=line)
        _mark_warn_usage(line)
        return line
    except (OSError, ControlError):
        return None


def _mark_warn_usage(text):
    p = _warn_usage_marker()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n", encoding="utf-8")
    except OSError:
        pass


def policy_runner_lines(pid):
    """key=value lines for runner.sh (validated numbers only): valid=1|0|none, max, rank, weekly, five_hour,
    error. rank = index in priority; unlisted platforms rank after every listed one."""
    pol, err, exists = read_policy()
    pr = pol.get("priority") or []
    g = pol.get("plan_guard") or {}
    lines = [f"valid={'none' if not exists else ('0' if err else '1')}",
             f"max={pol.get('max_active_workers', 0)}",
             f"rank={pr.index(pid) if pid in pr else len(pr)}",
             f"weekly={g.get('weekly', 0)}", f"five_hour={g.get('five_hour', 0)}"]
    if err:
        lines.append("error=" + err.replace("\n", " ")[:200])
    return lines


# ---------------------------------------------------------------------------------------------- runner actions
# CONTROLS § 8.1, immediate state files under loopster/.state/ that the runner polls (kit/runner.sh, kit/lib.sh).
UPGRADE_FRESH = 900                 # lib.sh upgrade_pending_fresh: 15 min
PAUSE_MAX_AHEAD = 30 * 86400
HOURS_RE = re.compile(r"^[0-9]{1,3}(\.[0-9]{1,2})?\Z")
KILL_MODES = ("retry", "escalate", "defer", "stop")
RUNNER_ACTIONS = ("resume", "stop-after-program", "pause", "release", "kill", "upgrade")


def _read_kv(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return None
    out = {}
    for line in text.splitlines():
        k, sep, v = line.partition("=")
        if sep:
            out[k.strip()] = v
    return out


def _write_kv(loop_dir, name, pairs):
    """Atomic replace of loopster/.state/<name> with k=v lines (the runner wakes on the inode change)."""
    d = state_dir(loop_dir)
    d.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{name}.", dir=str(d))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            for k, v in pairs:
                f.write(f"{k}={v}\n")
        os_compat.replace(tmp, d / name)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _one_line_text(text, what, limit):
    text = " ".join(str(text or "").split())
    if len(text) > limit or any(ord(c) < 32 for c in text):
        raise ControlError(f"{what}: at most {limit} characters on one line")
    return text


def _version_tuple(v):
    try:
        return tuple(int(x) for x in str(v).strip().split("."))
    except ValueError:
        return None


def installed_kit_version():
    p = kit_home() / "VERSION"
    try:
        return p.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def platform_kit_version(loop_dir):
    try:
        return (Path(loop_dir) / "KIT_VERSION").read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def upgrade_pending_fresh(loop_dir, now=None):
    kv = _read_kv(state_dir(loop_dir) / "upgrade-pending")
    if kv is None:
        return False
    try:
        t = int(kv.get("t", "0"))
    except ValueError:
        t = 0
    return (now or time.time()) - t < UPGRADE_FRESH


def _action_audit(loop_dir, key, old, new, result="ok"):
    return audit(loop_dir, "action", key, old, new, result=result)


def _refuse(loop_dir, key, exc):
    _action_audit(loop_dir, key, None, None, result=f"rejected: {exc}")
    raise exc


def action_resume(loop_dir):
    """3.7 half of resume (§ 8.1): refused during a kit upgrade; drops a stop-after-program request. The
    caller then runs loopster/start.sh."""
    if upgrade_pending_fresh(loop_dir):
        _refuse(loop_dir, "resume", ConflictError("kit upgrade in progress"))
    f = state_dir(loop_dir) / "owner_stop_after_program"
    old = _read_kv(f)
    if old is not None:
        f.unlink()
    _action_audit(loop_dir, "resume", old, None)


def action_stop_after_program(loop_dir, program="current", cancel=False, stay=False):
    f = state_dir(loop_dir) / "owner_stop_after_program"
    old = _read_kv(f)
    if cancel:
        if old is None:
            _refuse(loop_dir, "stop-after-program", ConflictError("no stop after program is set"))
        f.unlink()
        _action_audit(loop_dir, "stop-after-program", old, None)
        return None
    active = active_program(_tasks_lines(loop_dir)) if (Path(loop_dir) / "TASKS.md").is_file() else None
    if program != "current" and (not isinstance(program, str) or not SLUG_RE.match(program) or program != active):
        _refuse(loop_dir, "stop-after-program",
                ControlError(f"program must be the active program ({active or 'none'}) or current"))
    pairs = [("program", program), ("by", _actor()), ("t", int(time.time()))]
    if stay:  # the runner sets the stop flag when it stops after the program (no watchdog restart)
        pairs.append(("stay", 1))
    _write_kv(loop_dir, "owner_stop_after_program", pairs)
    _action_audit(loop_dir, "stop-after-program", old, dict((k, str(v)) for k, v in pairs))
    return dict(pairs)


def _parse_until(value, now):
    v = str(value).strip()
    if re.match(r"^[0-9]{9,11}$", v):
        return int(v)
    import datetime
    try:
        dt = datetime.datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        raise ControlError(f"bad --until {value!r} (ISO 8601 with a zone, or an epoch)")
    if dt.tzinfo is None:
        raise ControlError("--until needs a time zone (e.g. +03:00 or Z)")
    return int(dt.timestamp())


def action_pause(loop_dir, until=None, hours=None, indefinite=False, reason="", now=None):
    now = int(now or time.time())
    try:
        if sum(x is not None and x is not False for x in (until, hours, indefinite or None)) != 1:
            raise ControlError("pause needs exactly one of --until, --hours or --indefinite")
        if until is not None:
            t = _parse_until(until, now)
            if t <= now or t > now + PAUSE_MAX_AHEAD:
                raise ControlError("--until must be in the future and at most 30 days ahead")
        elif hours is not None:
            if not HOURS_RE.match(str(hours)) or not 0.25 <= float(hours) <= 720:
                raise ControlError("--hours must be 0.25-720 (up to 2 decimals)")
            t = now + int(round(float(hours) * 3600))
        else:
            t = 0
        reason = _one_line_text(reason, "reason", 120)
    except ControlError as e:
        _refuse(loop_dir, "pause", e)
    f = state_dir(loop_dir) / "owner_hold"
    old = _read_kv(f)
    pairs = [("until", t), ("reason", reason), ("by", _actor()), ("t", now)]
    _write_kv(loop_dir, "owner_hold", pairs)
    _action_audit(loop_dir, "pause", old, dict((k, str(v)) for k, v in pairs))
    return dict(pairs)


def action_release(loop_dir):
    f = state_dir(loop_dir) / "owner_hold"
    old = _read_kv(f)
    if old is None:
        _refuse(loop_dir, "release", ConflictError("not paused"))
    f.unlink()
    _action_audit(loop_dir, "release", old, None)


def action_kill(loop_dir, mode, step):
    try:
        if mode not in KILL_MODES:
            raise ControlError(f"bad mode {mode!r} (one of {', '.join(KILL_MODES)})")
        _step_id(step)
        # parallel mode (FEATURES § 5.6): "Kill now…" targets one step; each worker's watchdog matches its own
        running = [k for k in _running_kvs(loop_dir) if k.get("started")] if runner_active(loop_dir) else []
        cur = next((k for k in running if k["step"] == step), None)
        if cur is None and step in blocked_entries(loop_dir):
            raise ConflictError(f"{step} is not running; use skip, resolve or defer")
        if not running:
            raise ConflictError("no step is running")
        if cur is None:
            raise ConflictError(f"step {step} is not running (running: {', '.join(k['step'] for k in running)})")
        old = _read_kv(state_dir(loop_dir) / "owner_kill")
        if old and (old.get("program"), old.get("step"), old.get("started")) == \
                (cur.get("program"), cur["step"], cur["started"]):
            raise ConflictError("a kill for this attempt is already pending")
        # one owner_kill file serves every worker: never overwrite a kill another running attempt has not seen
        if old and any((old.get("program"), old.get("step"), old.get("started")) ==
                       (k.get("program"), k["step"], k["started"]) for k in running):
            raise ConflictError(f"a kill for step {old.get('step')} is still pending; try again in a few seconds")
    except ControlError as e:
        _refuse(loop_dir, "kill", e)
    pairs = [("program", cur.get("program", "")), ("step", step), ("started", cur["started"]), ("mode", mode),
             ("by", _actor()), ("t", int(time.time()))]
    _write_kv(loop_dir, "owner_kill", pairs)
    _action_audit(loop_dir, "kill", None, dict((k, str(v)) for k, v in pairs))
    return dict(pairs)


def action_upgrade(loop_dir, at=None, cancel=False):
    f = state_dir(loop_dir) / "owner_upgrade"
    old = _read_kv(f)
    if cancel:
        if old is None:
            _refuse(loop_dir, "upgrade", ConflictError("no upgrade is pending"))
        f.unlink()
        _action_audit(loop_dir, "upgrade", old, None)
        return None
    try:
        if at not in ("step", "program"):
            raise ControlError("--at must be step or program")
        have, new = _version_tuple(platform_kit_version(loop_dir) or "0"), _version_tuple(installed_kit_version() or "")
        if new is None or (have is not None and new <= have):
            raise ConflictError("kit is current")
    except ControlError as e:
        _refuse(loop_dir, "upgrade", e)
    pairs = [("at", at), ("by", _actor()), ("t", int(time.time()))]
    _write_kv(loop_dir, "owner_upgrade", pairs)
    _action_audit(loop_dir, "upgrade", old, dict((k, str(v)) for k, v in pairs))
    return dict(pairs)


def _num(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _autostart_enabled(loop_dir):
    """Autostart fact: the crontab line (POSIX) or the Task Scheduler task (Windows; LOOPSTER_SCHTASKS_FAKE).
    The root keeps git's `/` form: str(Path) gives backslashes on Windows, so the task never matched."""
    root = _repo_root_text(loop_dir)
    if os_compat.IS_WINDOWS:
        return os_compat.autostart_task_enabled(root)
    try:
        cron = subprocess.run([os.environ.get("LOOPSTER_CRONTAB_BIN", "crontab"), "-l"], capture_output=True,
                              text=True, encoding="utf-8", timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        cron = ""
    # 4.9 tag `# loopster <hash> <root>`; the 4.x tag `# loop-kit …` counts until 5.0 (autostart.sh reads both; names: old)
    return any(re.search(r"#\s*(?:loopster|loop-kit) [0-9a-f]{6} ", line) and line.rstrip().endswith(root)  # names: old
               for line in cron.splitlines())


def full_view(loop_dir):
    """`show --json --full` (CONTROLS § 9.1): catalogue, values with source and fallback, overrides, state,
    requests, the last 50 audit lines and the presets. Read only."""
    loop_dir = Path(loop_dir)
    overlay, err = read_overlay(loop_dir)
    layers = _layers(loop_dir, None)
    eff, errors = _merge(layers, overlay["values"])
    base, _ = _merge(layers, {})
    if err:
        errors.insert(0, err)
    cat = [dict({"key": k}, **{a: b for a, b in spec.items()}) for k, spec in CATALOGUE.items()]
    values = {}
    for k, (v, src) in eff.items():
        values[k] = {"value": v, "source": src}
        if src == "overlay":
            values[k]["below"] = {"value": base[k][0], "source": base[k][1]}
    sd = state_dir(loop_dir)
    hold = _read_kv(sd / "owner_hold")
    if hold is not None:
        hold = {"until": _num(hold.get("until")), "reason": hold.get("reason", ""), "by": hold.get("by", "")}
    sap = _read_kv(sd / "owner_stop_after_program")
    kill = _read_kv(sd / "owner_kill")
    upg = _read_kv(sd / "owner_upgrade")
    wait = _read_kv(sd / "wait")
    cur = _read_kv(sd / "current")
    active = runner_active(loop_dir)
    have, inst = platform_kit_version(loop_dir), installed_kit_version()
    newer = _version_tuple(inst or "") is not None and \
        _version_tuple(inst) > (_version_tuple(have or "0") or (0,))
    try:
        gd = subprocess.run(["git", "-C", str(_repo_root(loop_dir)), "rev-parse", "--absolute-git-dir"],
                            capture_output=True, text=True, encoding="utf-8", timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        gd = ""
    stop_flag = Path(gd or str(loop_dir), "loop-stop").exists()  # names: old
    autostart = _autostart_enabled(loop_dir)
    failed = []
    fd = requests_dir(loop_dir) / "failed"
    for p in sorted(fd.glob("*.json"))[-10:] if fd.is_dir() else []:
        try:
            failed.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    return {
        "kit_version": have, "kit_installed": inst,
        "catalogue": cat, "values": values, "errors": errors,
        "overrides": overlay.get("overrides", {}), "tests_overrides": overlay.get("tests_overrides", {}),
        "overlay_error": err,
        "state": {"runner_active": active, "stop_flag": stop_flag,
                  "stop_after_program": sap, "hold": hold, "kill": kill, "upgrade": upg,
                  "upgrade_available": {"from": have, "to": inst} if newer else None,
                  "autostart": autostart,
                  "next_scheduled": _next_scheduled(loop_dir),
                  "wait": wait if active else None,
                  "current": ({"program": cur.get("program"), "step": cur.get("step"),
                               "started": _num(cur.get("started")), "rung": cur.get("rung")}
                              if active and cur else None),
                  "running": [{"program": k.get("program"), "step": k.get("step"), "worker": k.get("worker"),
                               "started": _num(k.get("started")), "rung": k.get("rung")}
                              for k in (_running_kvs(loop_dir) if active else [])]},
        "requests": {"pending": pending_requests(loop_dir), "failed": failed},
        "queue": {"queued": _queue_entries(loop_dir), "held": _queue_entries(loop_dir, "held"),
                  "removed": _queue_entries(loop_dir, "removed")},
        "audit": read_log(loop_dir, 50),
        "tiers": _tiers_view_or_none(loop_dir),
        "presets": {"builtin": [n for n, k in list_presets() if k == "built-in"],
                    "owner": [n for n, k in list_presets() if k == "owner"]},
    }


def _tiers_view_or_none(loop_dir):
    try:
        return tiers_view(loop_dir)
    except Exception:  # noqa: BLE001 - an older engine or a broken agents.conf: the tab says unavailable
        return None


def default_loop_dir():
    if os.environ.get("LOOPSTER_DIR"):
        return Path(os.environ["LOOPSTER_DIR"])
    here = Path(__file__).resolve().parent
    return here if here.name == "loopster" else Path.cwd() / "loopster"


# ---------------------------------------------------------------------------------------------- action help
# OWNER-UX § 6b (4.6 S001): help records of the runner actions, requests, presets, machine policy keys and the
# overlay commands, same fields as the catalogue records (`kind` says which list a name belongs to).


def _a(kind, what, when, effect, example, caution="", default="", range_=""):
    return dict(kind=kind, what=what, when=when, effect=effect, default=default, range=range_, example=example,
                caution=caution)


ACTION_HELP = {
    # runner actions (CONTROLS § 8.1)
    "resume": _a("runner action", "Lets the runner start again: clears a stop request so `loopster/start.sh` may run.",
                 "After you stopped Loopster and want it to go on.",
                 "At once; refused while a kit upgrade is being installed.", "controls.py resume"),
    "stop-after-program": _a("runner action",
                             "Stops the runner once the current program is finished and archived.",
                             "When you want Loopster to finish what it is doing and then rest.",
                             "When the program ends; `--stay` keeps it stopped after a restart, `--cancel` undoes it.",
                             "controls.py stop-after-program --stay"),
    "pause": _a("runner action", "Holds the runner: no new step starts until a time, for some hours or until "
                "released.",
                "When you need the machine, the plan or the repository for a while.",
                "At once for new steps; a running step finishes first.", "controls.py pause --hours 2",
                range_="0.25-720 hours, or a time at most 30 days ahead, or --indefinite"),
    "release": _a("runner action", "Ends a pause, so the runner starts the next step.",
                  "When you are done with what the pause was for.", "At once.", "controls.py release"),
    "kill": _a("runner action", "Kills the running step now, then retries it, retries one rung higher, defers it "
               "or stops the runner.",
               "When a step is clearly going wrong and should not use more time or tokens.",
               "At once; you confirm with the running step's id.", "controls.py kill --mode retry --step S004",
               "The step's unsaved work in progress is lost.", range_="retry, escalate, defer, stop"),
    "upgrade": _a("runner action", "Installs the newer kit of this machine into this project's Loopster at the next "
                  "step or program boundary.",
                  "After you installed a new kit version on this machine.",
                  "At the chosen boundary, between two steps; `--cancel` undoes it.",
                  "controls.py upgrade --at program", range_="step, program"),
    "schedule": _a("runner action", "Plans a pause, stop, resume or start of the runner, or a retry, resolve or "
                   "skip of a blocked step, at a time or after a step.",
                   "When something should happen while you are away.",
                   "At the planned time or step.", "controls.py schedule add pause-at 22:00 --hours 8"),
    # overlay commands
    "reset": _a("command", "Clears every setting changed here, back to the kit and project defaults; rung "
                "overrides stay.", "When the settings got muddled and you want a clean start.",
                "From the next attempt on; `undo` brings the values back.", "controls.py reset"),
    "undo": _a("command", "Reverts the last settings change that was not undone yet.",
               "Right after a change you did not mean.", "From the next attempt on.", "controls.py undo"),
    "override": _a("command", "Pins the rung or the tests level of one step, topic or whole program, whatever its tags say; "
                   "`list` shows the pins, `clear` removes them.",
                   "When you know a step needs a stronger or cheaper model, or more or fewer tests, than planned.",
                   "From that step's next attempt on.", "controls.py override set --target S004 --rung opus-high"),
    # requests (CONTROLS § 1.4): applied by the runner between attempts, or at once when no runner runs
    "note": _a("request", "Adds a note from you under a pending step, or for every remaining step.",
               "When a step must know something its text does not say.",
               "Applied between attempts and committed; the step reads it when it runs.",
               "controls.py request note --step S005 --text \"use the staging database\""),
    "append-step": _a("request", "Adds a new step after the last one, with the next free id.",
                      "When the program misses a piece of work.",
                      "Applied between attempts, checked like a planned step and committed.",
                      "controls.py request append-step --text \"Fix the login typo. Verify: npm test\""),
    "defer": _a("request", "Skips a pending step and lists it in the owner queue for you.",
                "When a step should not run now (it waits for you or is no longer wanted).",
                "Applied between attempts; steps after it go on.",
                "controls.py request defer --step S006 --reason \"needs the new API key\""),
    "undefer": _a("request", "Makes a skipped (deferred) step pending again, with fresh attempt counts.",
                  "When what the step waited for is ready.", "Applied between attempts; the step runs in order.",
                  "controls.py request undefer --step S006"),
    "undo-step": _a("request", "Reverts a done step's commits and makes it pending again.",
                    "When a finished step did the wrong thing.",
                    "Applied between attempts; refused if later commits depend on it, unless forced.",
                    "controls.py request undo-step --step S004",
                    "The step's changes are reverted; `--force` may also revert work later steps built on."),
    "queue-reorder": _a("request", "Puts the queued programs in a new order.", "When another program should run first.",
                        "At once; the next program to start follows the new order.",
                        "controls.py request queue-reorder --order b-docs a-api"),
    "queue-hold": _a("request", "Holds a queued program: the runner skips it until you release it.",
                     "When a program is not ready to start.", "At once.",
                     "controls.py request queue-hold --entry 002-docs"),
    "queue-release": _a("request", "Releases a held program, so it starts in its turn.", "When it is ready.",
                        "At once.", "controls.py request queue-release --entry 002-docs"),
    "queue-remove": _a("request", "Removes a queued program; it is kept aside and can be restored.",
                       "When a program is no longer wanted.", "At once.",
                       "controls.py request queue-remove --entry 002-docs"),
    "queue-restore": _a("request", "Puts a removed program back into the queue.", "When you removed it by mistake.",
                        "At once.", "controls.py request queue-restore --entry 002-docs"),
    "queue-program": _a("request", "Checks a steps file and queues it as a new program (or installs it at once "
                        "when Loopster has nothing to do).", "When you wrote a new program.",
                        "At once after the check; a failed check changes nothing.",
                        "controls.py request queue-program --slug docs --text-file steps.md"),
    "queue-edit": _a("request", "Replaces a queued program that has not started with new steps.",
                     "When you edited a queued program in the program editor.",
                     "At once; refused if the file changed since you opened it or the program has started.",
                     "controls.py request queue-edit --entry 002-docs --sha256 <hash> --text-file steps.md"),
    "save-defaults": _a("request", "Writes the settings changed here into the project file loopster/models.conf.",
                        "When the changed settings should become this project's defaults.",
                        "Applied between attempts and committed; the values leave the changes list.",
                        "controls.py request save-defaults"),
    "retry-now": _a("request", "Checks a set-aside (blocked) step now instead of at its next check.",
                    "After you fixed what blocked the step.", "Applied by the runner, also during its waits.",
                    "controls.py request retry-now --step S007"),
    "resolve": _a("request", "Marks a blocked step's problem as fixed, so it runs again next.",
                  "When you fixed the problem and the step should not wait for its next check.",
                  "Applied by the runner; with no runner, at once (a progress entry, committed).",
                  "controls.py request resolve --step S007"),
    "skip": _a("request", "Sets a pending step aside now, as if it had been blocked: Loopster goes on with the "
               "steps that do not depend on it.", "When a step cannot run yet and you do not want to wait.",
               "Applied between attempts; refused when skip-ahead is off (LOOPSTER_BLOCK_AFTER=0) or the step runs.",
               "controls.py request skip --step S007 --reason \"server down\""),
    "gate-answer": _a("request", "Answers the questions of a stage gate; each answer becomes a note under the steps "
                      "it affects.", "When Loopster asks you a stage's questions (it waits, or runs other steps).",
                      "At once when no runner is active; otherwise the runner writes the notes at its next check.",
                      "controls.py gate answer S020 Q1=1 Q2=No",
                      "`--amend` changes an answer only while the steps it affects have not started."),
    # built-in presets (CONTROLS § 7.5)
    "Balanced": _a("preset", "Goes back to the kit defaults: clears every changed setting (like reset).",
                   "When you want the standard behaviour back.", "From the next attempt on.",
                   "controls.py preset apply Balanced"),
    "Economy": _a("preset", "Uses fewer tokens: strong rungs only where a step's tag asks for them, a token cap "
                  "per step and a downgrade at 60 % weekly usage.", "When the plan is running low.",
                  "From the next attempt on.", "controls.py preset apply Economy",
                  "Hard steps may need more attempts."),
    "Quality": _a("preset", "Uses no cheap rungs and climbs two rungs per retry.",
                  "For important or difficult programs.", "From the next attempt on.",
                  "controls.py preset apply Quality", "Uses more tokens."),
    "Night only": _a("preset", "Starts steps only between 22:00 and 07:00, the runner's local time.",
                     "When the computer or the plan is yours during the day.", "Checked before every attempt.",
                     "controls.py preset apply \"Night only\""),
    "Protect interactive": _a("preset", "Leaves plan room for your own Claude sessions: guards at 85 % weekly "
                              "and 80 % of the 5-hour window, a downgrade at 70 %, no rung above opus-high.",
                              "When you work in Claude yourself while Loopster runs.", "Checked before every attempt.",
                              "controls.py preset apply \"Protect interactive\""),
    # machine policy (CONTROLS § 5): one file per machine, for every loop on it
    "max_active_workers": _a("machine policy", "The most workers that may run at once on this machine, over "
                             "every project; a project over the limit waits for a free slot.",
                             "When several projects together slow the machine or use the plan too fast.",
                             "Checked by every runner before each attempt.", "controls.py policy set "
                             "max_active_workers 2", default="0 (no limit)", range_="0-%d" % POLICY_MAX_WORKERS),
    "priority": _a("machine policy", "Which projects get a free worker slot first; projects not listed come last.",
                   "When one project matters more than the others.", "At the next free slot.",
                   "controls.py policy set priority shop-1a2b docs-3c4d", default="empty",
                   range_="at most %d project ids" % POLICY_MAX_PRIORITY),
    "plan_guard.weekly": _a("machine policy", "Like LOOPSTER_GUARD_WEEKLY for every project on this machine; the "
                            "stricter of the two wins.", "To protect your plan on every project at once.",
                            "Checked by every runner before each attempt.",
                            "controls.py policy set plan_guard.weekly 85", default="0 (off)", range_="0-100"),
    "plan_guard.five_hour": _a("machine policy", "Like LOOPSTER_GUARD_5H for every project on this machine; the "
                               "stricter of the two wins.", "To protect the current window on every project.",
                               "Checked by every runner before each attempt.",
                               "controls.py policy set plan_guard.five_hour 80", default="0 (off)", range_="0-100"),
    "remote_control": _a("machine policy", "How much another computer's hub may see and do here. `off`: only the projects' "
                         "progress. `view`: see everything, change nothing. `actions`: also the runner buttons and "
                         "the schedule. `full`: settings, requests and messages to Claude too.",
                         "When you watch this machine from a hub and want to act from there.",
                         "At the next request from a hub; only set on this machine, never remotely.",
                         "controls.py policy set remote_control actions",
                         "Anyone with access to the hub gets that control.", default="off",
                         range_=", ".join(POLICY_REMOTE_CONTROL)),
    "channel": _a("machine policy", "Whether the web page may send preview messages into terminal sessions on "
                  "this machine.", "Turn it on only when you use that preview channel.", "At once.",
                  "controls.py policy set channel on", "Text typed into a session is acted on by it.",
                  default="off", range_=", ".join(POLICY_CHANNEL)),
    "warn_usage_pct": _a("machine policy", "The plan usage (percent of a window) at which the logo and the Usage "
                         "rows turn amber and the Warnings list warns; shown only, nothing is stopped.",
                         "Lower it to be warned earlier, raise it for fewer warnings.", "At the next page refresh.",
                         "controls.py policy set warn_usage_pct 80", default=str(WARN_USAGE_DEFAULT),
                         range_="%d-%d" % WARN_USAGE_RANGE),
}
# 4.11 S010: the machine-load warning levels (HEALTH.md § 5-6); each record also carries its plain label.
_HEALTH_FIGURE = {"warn_load_per_cpu": "the load per processor", "warn_cpu_pressure_pct": "the CPU pressure",
                  "warn_cpu_busy_pct": "the share of time the processors are busy",
                  "warn_free_memory_pct": "the share of free memory", "warn_free_disk_gb": "the free disk space"}
_HEALTH_EXAMPLE = {"warn_load_per_cpu": "2.5", "warn_cpu_pressure_pct": "60", "warn_cpu_busy_pct": "95",
                   "warn_free_memory_pct": "5", "warn_free_disk_gb": "20"}
for _k, (_label, _default, _lo, _hi) in HEALTH_LEVELS.items():
    _past = "drops below" if _k.startswith("warn_free") else "passes"
    ACTION_HELP[_k] = dict(_a("machine policy", f"Warn when {_HEALTH_FIGURE[_k]} {_past} this level. The warning "
                              "shows on the web page, in the doctor and in the status lines; nothing is stopped.",
                              "Change it when the warning comes too often or too late for this computer.",
                              "At the next reading of the machine's figures (about every 30 seconds).",
                              f"controls.py policy set {_k} {_HEALTH_EXAMPLE[_k]}", default=str(_default),
                              range_=f"{_lo}-{_hi}" + (", one decimal" if _k == "warn_load_per_cpu" else "")),
                           label=_label)
# 4.13 S004: the room left free before a step or a heavy job starts (CAPACITY.md § 6)
for _k, _what, _when, _example, _default, _caution in (
        ("keep_free_memory_gb", "How much memory (GB) always stays free. Loopster starts another step or heavy job "
         "only when this much is still left.", "Raise it when other programs need more room; lower it to run more "
         "at once.", "4", "not set (20 % of the memory, at least 1 and at most 8 GB)",
         "With too little kept free, the computer can run out of memory."),
        ("start_max_load_per_cpu", "How busy the processors may be (load per processor) before Loopster stops "
         "starting more steps and heavy jobs. Running work goes on.", "Lower it to keep the computer quicker for "
         "you; raise it to run more at once.", "1.5", str(CAPACITY_LEVELS["start_max_load_per_cpu"][1]), "")):
    ACTION_HELP[_k] = dict(_a("machine policy", _what, _when, "Before the next step or heavy job starts, in every "
                              "project on this computer.", f"controls.py policy set {_k} {_example}", _caution,
                              default=_default, range_="%s-%s, one decimal" % CAPACITY_LEVELS[_k][2:]),
                           label=CAPACITY_LEVELS[_k][0])
HELP_FIELDS = ("what", "when", "effect", "default", "range", "example", "caution")


def help_record(name):
    """(name, kind, record) for a catalogue key, action, request, preset or policy key; ControlError if unknown.
    Keys match exactly first, then without regard to case."""
    for n in (name, name.upper()):
        n = canonical_key(n)[0]      # an old LOOP_* name finds its LOOPSTER_* key (RENAME.md § 5)
        if n in CATALOGUE:
            return n, "setting (" + CATALOGUE[n]["group"] + ")", CATALOGUE[n]["help"]
    low = {k.lower(): k for k in ACTION_HELP}
    n = name if name in ACTION_HELP else low.get(name.lower())
    if n is None:
        raise ControlError(f"no help for {name!r}: a setting key, runner action, request, preset or policy key")
    rec = ACTION_HELP[n]
    return n, rec["kind"], {f: rec[f] for f in HELP_FIELDS}


def display_name(key, value=None):
    """A setting as the terminal names it: its catalogue `label` first and the key after it in brackets
    ("Live screen (LOOPSTER_LIVE_VIEW)", with a value "Live screen (LOOPSTER_LIVE_VIEW=on)"); a key without a
    label (or not in the catalogue) prints as before: "KEY" or "KEY=value"."""
    kv = key if value is None else f"{key}={value}"
    label = (CATALOGUE.get(key) or {}).get("label")
    return f"{label} ({kv})" if label and label != key else kv


def explain_text(name):
    n, kind, rec = help_record(name)
    out = [f"{display_name(n)} — {kind}"]
    for f in HELP_FIELDS:
        v = rec.get(f, "")
        out.append(f"  {f + ':':<9} {v if v != '' else ('empty' if f == 'default' and n in CATALOGUE else '-')}")
    return "\n".join(out)


def show_data(loop_dir):
    eff, errors = effective(loop_dir, with_errors=True)
    values = {k: {"value": v, "source": s} for k, (v, s) in eff.items()}
    for k, old in OLD_FROM.items():          # RENAME.md § 5: the value came from an old LOOP_* name
        values[k]["old_key"] = old
    return {"values": values, "errors": errors}


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="controls.py",
        description="Loopster controls: owner settings in loopster/.state/controls.json (overlay). "
                    "Precedence: default < env < models.conf < overlay.")
    ap.add_argument("--loop-dir", type=Path, default=None, help="the platform's loopster/ directory")
    ap.add_argument("--source", dest="g_source", choices=("web", "cli", "hub"), default=None,
                    help="audit source of every change this call makes (default cli; hub = a remote control "
                         "request from the hub)")
    ap.add_argument("--actor", dest="g_actor", default=None,
                    help="audit actor (default the OS user; the web server passes web:<6 hex>)")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="get|set|unset|reset|undo|log|preset|show|explain|env|rung|window-next|override|request|apply|undo-plan|request-cancel|whatif|policy|resume|stop-after-program|pause|release|kill|upgrade|schedule")
    sub.add_parser("resume", help="before loopster/start.sh: refused during a kit upgrade; drops stop-after-program")
    p = sub.add_parser("stop-after-program", help="stop the runner once this program is archived")
    p.add_argument("--program", default="current", help="the active program's slug, or current")
    p.add_argument("--cancel", action="store_true")
    p.add_argument("--stay", action="store_true",
                   help="stay stopped: set the stop flag when the program ends, so the watchdog does not restart it")
    p = sub.add_parser("pause", help="hold the runner (no new step starts) until a time, for N hours or until released")
    p.add_argument("--until", help="ISO 8601 with a zone, or an epoch (at most 30 days ahead)")
    p.add_argument("--hours", help="0.25-720")
    p.add_argument("--indefinite", action="store_true")
    p.add_argument("--reason", default="")
    sub.add_parser("release", help="end a pause")
    p = sub.add_parser("kill", help="kill the running step now")
    p.add_argument("--mode", required=True, choices=KILL_MODES)
    p.add_argument("--step", required=True, help="the running step's id (confirmation)")
    p = sub.add_parser("upgrade", help="install the newer machine kit at the next step or program boundary")
    p.add_argument("--at", choices=("step", "program"))
    p.add_argument("--cancel", action="store_true")
    p = sub.add_parser("schedule", add_help=False,
                       help="pause, stop, resume or start the runner at a time or after a step, or retry, "
                            "resolve or skip a blocked step at a time: add|list|cancel|due (schedule --help)")
    p.add_argument("-h", "--help", dest="s_help", action="store_true", help="the kinds and options")
    p.add_argument("rest", nargs=argparse.REMAINDER)   # parsed by engine/scheduled.py
    p = sub.add_parser("get", help="print the effective value of KEY")
    p.add_argument("key")
    p = sub.add_parser("set", help="set KEY to VALUE in the overlay (validated)")
    p.add_argument("key")
    p.add_argument("value")
    p = sub.add_parser("unset", help="remove KEY from the overlay")
    p.add_argument("key")
    sub.add_parser("reset", help="clear every overlay value (rung overrides are kept)")
    p = sub.add_parser("show", help="every key with its effective value and source")
    p.add_argument("--json", action="store_true")
    p.add_argument("--full", action="store_true", help="with --json: catalogue, state, requests, audit, presets")
    p.add_argument("--hints", action="store_true", help="a one-line explanation under each setting")
    p = sub.add_parser("explain", help="the help record of a setting key, runner action, request, preset or "
                                       "policy key")
    p.add_argument("name")
    sub.add_parser("undo", help="revert the last overlay change not yet undone")
    p = sub.add_parser("log", help="the last audit lines of loopster/.state/controls.log")
    p.add_argument("--n", type=int, default=20)
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("preset", help="list|apply NAME|save NAME|delete NAME")
    p.add_argument("op", choices=("list", "apply", "save", "delete"))
    p.add_argument("name", nargs="?")
    p.add_argument("--json", action="store_true")
    sub.add_parser("env", help="KEY=VALUE lines for the runner (raw values, catalogue keys only)")
    p = sub.add_parser("request", help="queue an owner action on loopster/TASKS.md, then apply it unless a runner "
                                       "is active (it applies it between attempts)")
    p.add_argument("action", choices=REQUEST_ACTIONS)
    p.add_argument("--step", help="step id (note, defer, undefer, retry-now, resolve, skip)")
    p.add_argument("--order", nargs="+", help="queue-reorder: every queued entry, in the new order")
    p.add_argument("--entry", help="queue-hold|release|remove|restore: the queue file name")
    p.add_argument("--slug", help="queue-program: the new program's slug (steps via --text/--text-file/stdin)")
    p.add_argument("--keys", nargs="+", help="save-defaults: only these overlay keys (default: all)")
    p.add_argument("--sha256", help="queue-edit: SHA-256 of the queued file the new text was based on")
    p.add_argument("--context", action="store_true", help="note: at the end of '## Context loading'")
    p.add_argument("--text", help="note or step text (else --text-file, else stdin)")
    p.add_argument("--text-file", type=Path)
    p.add_argument("--reason", help="defer, undo-step, resolve, skip: why (at most 200 characters)")
    p.add_argument("--force", action="store_true",
                   help="undo-step: override the refusals for later steps on the same files and done inserted steps")
    p.add_argument("--answer", action="append", default=[], metavar="Q1=<n|text>",
                   help="gate-answer: one answer (repeat for more questions)")
    p.add_argument("--other", action="append", default=[], metavar="Q1",
                   help="gate-answer: this question's answer is your own text, not an option")
    p.add_argument("--amend", action="store_true", help="gate-answer: change an answer already applied")
    p.add_argument("--via", choices=GATE_VIA, help="gate-answer: where the answer came from (default: the source)")
    p.add_argument("--source", default="cli", choices=("web", "cli"))
    p.add_argument("--actor")
    p.add_argument("--no-apply", action="store_true", help="only queue it")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("gate", help="stage gates (questions asked when a stage starts): list | show <id> | answer <id> Q1=<n|text> …")
    p.add_argument("op", choices=("list", "show", "answer"))
    p.add_argument("id", nargs="?", help="show/answer: the gate's step id")
    p.add_argument("pairs", nargs="*", metavar="Q1=<n|text>", help="answer: option number, option text, or with "
                                                                   "--other your own text")
    p.add_argument("--other", action="append", default=[], metavar="Q1",
                   help="answer: this question's answer is your own text (comma list or repeat)")
    p.add_argument("--amend", action="store_true", help="answer: change an answer already applied (before the "
                                                       "affected steps start)")
    p.add_argument("--source", default="cli", choices=GATE_VIA, help="answer: web, cli or chat (default cli)")
    p.add_argument("--actor")
    p.add_argument("--no-apply", action="store_true", help="answer: only queue the request")
    p.add_argument("--json", action="store_true")
    p.add_argument("--color", "--colour", dest="color", choices=("auto", "always", "never"), default="auto",
                   help="list: colour the gate lines by state (auto: only on a terminal; NO_COLOR, FORCE_COLOR)")
    p.add_argument("--theme", choices=("auto", "dark", "light"), default="auto",
                   help="list: light darkens green and yellow for white backgrounds")
    p = sub.add_parser("draft", help="program editor drafts in loopster/.state/drafts/: list | get ID | "
                                     "save FILE (JSON; no id = new) | delete ID")
    p.add_argument("op", choices=("list", "get", "save", "delete"))
    p.add_argument("arg", nargs="?", help="get/delete: the draft id; save: a JSON file (- = stdin)")
    p.add_argument("--rev", type=int, help="delete: refuse unless the draft is still at this rev")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("override", help="rung or tests override for a pending step, phase or program: "
                                         "set|list|clear")
    p.add_argument("op", choices=("set", "list", "clear"))
    p.add_argument("--program")
    p.add_argument("--target", help="step id (S012), phase/topic id (T3) or, --tests only, the program slug")
    p.add_argument("--rung", help="set: the rung; clear: a bare --rung clears only the rung override",
                   nargs="?", const="")
    p.add_argument("--tests", help="set: the tests level (full, smart, changed, fast, off); clear: a bare --tests "
                                   "clears only the tests override", nargs="?", const="")
    p.add_argument("--all", action="store_true", help="clear: every override (of --rung or --tests only)")
    p.add_argument("--json", action="store_true", help="list: JSON {rung, tests}")
    p = sub.add_parser("tiers", help="the tier map loopster/tiers.conf: show | set <tier> "
                                      "<candidate>… | reset [<tier>] (validated, audited, next attempt)")
    p.add_argument("op", choices=("show", "set", "reset"))
    p.add_argument("tier", nargs="?", help="t1 … t6")
    p.add_argument("candidates", nargs="*", metavar="<agent>:<model>[-<effort>]")
    p.add_argument("--json", action="store_true", help="show: JSON")
    p = sub.add_parser("apply", help="apply pending requests (needs the Loopster lock; busy = left for the runner)")
    p.add_argument("--as-runner", action="store_true", help="called by runner.sh, which holds the Loopster lock")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("window-next", help="0 when now is inside a run window (or none is set), else the epoch "
                                           "of the next window start (effective LOOPSTER_RUN_WINDOWS / LOOPSTER_RUN_TZ)")
    p.add_argument("--windows", default=None, help="windows to read instead of the effective LOOPSTER_RUN_WINDOWS")
    p.add_argument("--tz", default=None, help="zone to read instead of the effective LOOPSTER_RUN_TZ")
    p.add_argument("--now", type=int, default=None, help="epoch to evaluate (default: now)")
    p = sub.add_parser("rung", help="the model policy for one attempt: base=, planned=, rung=, "
                                    "top=, fallback=, up= and log= lines for runner.sh choose_rung")
    p.add_argument("--program", default="")
    p.add_argument("--step", default="")
    p.add_argument("--tag", default="", help="rule 1: the step's tag rung, else LOOPSTER_DEFAULT_RUNG")
    p.add_argument("--trial", default="off", help="the step's trial arm (shifted shifts one allowed rung down)")
    p.add_argument("--counted", type=int, default=0)
    p.add_argument("--last", default="")
    p.add_argument("--diagnosed", type=int, default=0)
    p.add_argument("--fable-blocked", type=int, default=0)
    p.add_argument("--up", default=None, help="also print up=: where an escalation from this rung goes")
    p = sub.add_parser("whatif", help="projected remaining time, tokens, cost and finish with proposed settings "
                                      "(JSON file: values, unset, preset, overrides); writes nothing")
    p.add_argument("--json", dest="file", required=True, help="the proposal file ('-' = stdin)")
    p = sub.add_parser("undo-plan", help="dry run of request undo-step: the commits and files it reverts, refusals "
                                         "and the warnings --force overrides")
    p.add_argument("--step", required=True)
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("request-cancel", help="cancel a pending request")
    p.add_argument("--id", required=True)
    p.add_argument("--source", default="cli", choices=("web", "cli"))
    p = sub.add_parser("policy", help="machine policy (LOOPSTER_POLICY, default <kit home>/policy.json): "
                                      "show | set KEY VALUE… | set --object JSON | unset KEY | log | runner")
    p.add_argument("op", choices=("show", "set", "unset", "log", "runner"))
    p.add_argument("key", nargs="?", help="max_active_workers | priority | plan_guard.weekly | plan_guard.five_hour | "
                                          "remote_control (off|view|actions|full) | channel (off|on) | "
                                          "warn_usage_pct (50-99, default 90) | "
                                          "warn_load_per_cpu | warn_cpu_pressure_pct | warn_cpu_busy_pct | "
                                          "warn_free_memory_pct | warn_free_disk_gb | "
                                          "keep_free_memory_gb | start_max_load_per_cpu")
    p.add_argument("values", nargs="*", help="set: the value (priority: platform ids, best first; none = empty)")
    p.add_argument("--object", help="set: a partial policy object; null removes a key")
    p.add_argument("--platform", default="", help="runner: this platform's id (<basename>-<path hash>)")
    p.add_argument("--n", type=int, default=20)
    p.add_argument("--source", default="cli", choices=("web", "cli"))
    p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    loop_dir = a.loop_dir or default_loop_dir()
    if a.g_actor is not None:
        if not NAME_RE.match(a.g_actor):
            print("controls: bad --actor (1-64 of A-Z a-z 0-9 _ . : @ -)", file=sys.stderr)
            return 2
        os.environ["LOOPSTER_CONTROLS_ACTOR"] = a.g_actor
    if a.g_source is not None:
        os.environ["LOOPSTER_CONTROLS_SRC"] = a.g_source
    try:
        if a.cmd in RUNNER_ACTIONS:
            res = None
            if a.cmd == "resume":
                action_resume(loop_dir)
            elif a.cmd == "stop-after-program":
                res = action_stop_after_program(loop_dir, a.program, cancel=a.cancel, stay=a.stay)
            elif a.cmd == "pause":
                res = action_pause(loop_dir, until=a.until, hours=a.hours, indefinite=a.indefinite,
                                   reason=a.reason)
            elif a.cmd == "release":
                action_release(loop_dir)
            elif a.cmd == "kill":
                res = action_kill(loop_dir, a.mode, a.step)
            else:
                if not a.cancel and not a.at:
                    raise ControlError("upgrade needs --at step|program or --cancel")
                res = action_upgrade(loop_dir, a.at, cancel=a.cancel)
            print(f"{a.cmd}: " + ("cancelled" if getattr(a, "cancel", False) else "ok")
                  + ("" if not res else " (" + ", ".join(f"{k}={v}" for k, v in res.items()) + ")"))
            return 0
        if a.cmd == "schedule":
            return _scheduled().main((["--help"] if a.s_help else []) + a.rest, loop_dir)
        if a.cmd in ("get", "set", "unset"):
            key, old_key = canonical_key(a.key)
            if old_key:   # RENAME.md § 5: an old LOOP_* name works until 5.0 and means its LOOPSTER_* name
                print(f'Loopster: "{old_key}" is now "{key}"; the old name works until Loopster 5.0.', file=sys.stderr)
                a.key = key
        if a.cmd == "get":
            print(get_value(loop_dir, a.key))
        elif a.cmd == "set":
            old, new = set_value(loop_dir, a.key, a.value)
            print(f"{a.key}={new[a.key]} (overlay; was {old.get(a.key, '<unset>')})"
                  + (f"; set as the new name of {old_key}" if old_key else ""))
        elif a.cmd == "unset":
            unset_value(loop_dir, a.key)
            print(f"{a.key} removed from the overlay")
        elif a.cmd == "reset":
            old, _ = reset(loop_dir)
            print(f"overlay reset ({len(old)} value(s) cleared)")
        elif a.cmd == "undo":
            target, (old, new) = undo(loop_dir)
            print(f"undone: {target['kind']} {target.get('key')} (overlay now {len(new)} value(s))")
        elif a.cmd == "log":
            rows = read_log(loop_dir, max(a.n, 1))
            if a.json:
                print(json.dumps(rows, indent=1, ensure_ascii=False))
            else:
                for e in rows:
                    when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(e.get("t", 0)))
                    print(f"{when}  {e.get('src')}/{e.get('actor')}  {e.get('kind')} {e.get('key')}  "
                          f"{json.dumps(e.get('old'), ensure_ascii=False)} -> "
                          f"{json.dumps(e.get('new'), ensure_ascii=False)}  {e.get('result')}")
        elif a.cmd == "preset":
            if a.op != "list" and not a.name:
                raise ControlError(f"preset {a.op} needs a NAME")
            if a.op == "list":
                rows = [{"name": n, "kind": k, "keys": get_preset(n)[1]} for n, k in list_presets()]
                if a.json:
                    print(json.dumps(rows, indent=1))
                else:
                    for r in rows:
                        keys = "clears the overlay" if r["keys"] is None else ", ".join(
                            f"{k}={'<unset>' if v is None else v}" for k, v in r["keys"].items())
                        print(f"{r['name']} ({r['kind']}): {keys}")
            elif a.op == "apply":
                _, new = apply_preset(loop_dir, a.name)
                print(f"preset {a.name!r} applied (overlay now {len(new)} value(s))")
            elif a.op == "save":
                vals = save_preset(loop_dir, a.name)
                print(f"preset {a.name!r} saved ({len(vals)} value(s)) in {presets_path()}")
            else:
                delete_preset(a.name)
                print(f"preset {a.name!r} deleted")
        elif a.cmd == "explain":
            print(explain_text(a.name))
        elif a.cmd == "show":
            if a.full:
                print(json.dumps(full_view(loop_dir), ensure_ascii=False))
                return 0
            data = show_data(loop_dir)
            if a.json:
                print(json.dumps(data, indent=1))
            else:
                w = max(len(k) for k in CATALOGUE)
                for k, d in data["values"].items():
                    old = f"  (from old key {d['old_key']})" if d.get("old_key") else ""
                    print(f"{display_name(k):<{w}}  {d['source']:<11}  {d['value']}{old}")
                    if a.hints:
                        print(f"{'':<{w}}  {CATALOGUE[k]['help']['what']}")
                for e in data["errors"]:
                    print(f"error: {e}")
        elif a.cmd == "env":
            eff, errors = effective(loop_dir, with_errors=True)
            for e in errors:
                print(f"controls: {e}", file=sys.stderr)
            for k, (v, _) in eff.items():
                print(f"{k}={v}")
        elif a.cmd == "request":
            args = {}
            if a.step:
                args["step"] = a.step
            if a.context:
                args["context"] = True
            for k in ("order", "entry", "slug", "keys", "sha256"):
                if getattr(a, k) is not None:
                    args[k] = getattr(a, k)
            if a.action in ("note", "append-step", "queue-program", "queue-edit"):
                if a.text is not None:
                    args["text"] = a.text
                elif a.text_file is not None:
                    args["text"] = a.text_file.read_text(encoding="utf-8")
                else:
                    args["text"] = sys.stdin.read()
                if a.action == "append-step":
                    args["text"] = args["text"].strip("\n")
            if a.reason is not None:
                args["reason"] = a.reason
            if a.force:
                args["force"] = True
            if a.action == "gate-answer":
                args.update(_gate_pairs(a.answer, a.other, a.amend))
                if a.via:
                    args["via"] = a.via
            src = a.g_source if a.g_source and a.source == "cli" else a.source
            req = make_request(loop_dir, a.action, args, source=src, actor=a.actor or a.g_actor)
            res = None if a.no_apply else apply_requests(loop_dir)
            if a.json:
                print(json.dumps({"request": req, "apply": res}, indent=1, ensure_ascii=False))
            else:
                print(f"queued {req['id']} ({req['action']})")
                if res is not None:
                    _print_apply(res)
            if res and res["failed"]:
                return 3 if a.action == "undo-step" else 1
        elif a.cmd == "gate":
            if a.op != "list" and not a.id:
                raise ControlError(f"gate {a.op} needs the gate's step id")
            if a.op == "list":
                gs = gate_list(loop_dir)
                tc = _termcolor()
                paint = tc.painter(sys.stdout, a.color, a.theme) if tc is not None and not a.json else None
                print(json.dumps({"gates": gs}, indent=1, ensure_ascii=False) if a.json else "\n".join(
                    _step_line(f"{g['step']}  {g['status']}  {len(g['questions'])} questions"
                               + (f"  default in {_gates().fmt_duration(g['seconds_left'])}"
                                  if g["seconds_left"] is not None else "")
                               + (f"  {g['section']}" if g["section"] else ""),
                               tc.gate_key(g) if tc is not None else "todo", tc, paint) for g in gs)
                      or "no stage gates")
            elif a.op == "show":
                d = gate_list(loop_dir, _step_id(a.id))
                print(json.dumps(d, indent=1, ensure_ascii=False) if a.json else _gates().show_text(d))
            else:
                args = dict(_gate_pairs(a.pairs, a.other, a.amend), step=a.id, via=a.source)
                src = "web" if a.source == "web" else (a.g_source or "cli")
                req = make_request(loop_dir, "gate-answer", args, source=src, actor=a.actor or a.g_actor)
                res = None if a.no_apply else apply_requests(loop_dir)
                if a.json:
                    print(json.dumps({"request": req, "apply": res}, indent=1, ensure_ascii=False))
                else:
                    print(f"queued {req['id']} (gate-answer {a.id})")
                    if res is not None:
                        _print_apply(res)
                if res and res["failed"]:
                    return 1
        elif a.cmd == "draft":
            if a.op != "list" and not a.arg:
                raise ControlError(f"draft {a.op} needs " + ("a JSON file" if a.op == "save" else "a draft id"))
            if a.op == "list":
                rows = draft_list(loop_dir)
                print(json.dumps(rows, indent=1, ensure_ascii=False) if a.json else
                      "\n".join(f"{r['id']}  rev {r['rev']}  {r['steps']} steps  {r['base']}  {r['title']}"
                                for r in rows) or "no drafts")
            elif a.op == "get":
                print(json.dumps(draft_get(loop_dir, a.arg), indent=1, ensure_ascii=False))
            elif a.op == "save":
                raw = sys.stdin.read() if a.arg == "-" else Path(a.arg).read_text(encoding="utf-8")
                try:
                    data = json.loads(raw)
                except ValueError:
                    raise ControlError("the draft file is not valid JSON")
                d = draft_save(loop_dir, data)
                print(json.dumps({"id": d["id"], "rev": d["rev"], "updated": d["updated"]}) if a.json else
                      f"saved {d['id']} rev {d['rev']}")
            else:
                draft_delete(loop_dir, a.arg, a.rev)
                print(json.dumps({"id": a.arg, "deleted": True}) if a.json else f"deleted {a.arg}")
        elif a.cmd == "undo-plan":
            plan = undo_plan(loop_dir, a.step)
            plan.pop("_commits", None)
            if a.json:
                print(json.dumps(plan, indent=1, ensure_ascii=False))
            else:
                print(f"undo {plan['step']} ({plan['program']}): {len(plan['commits'])} commit(s), newest first")
                for c in plan["commits"]:
                    print(f"  {c['sha'][:7]} {c['subject']}" + (f"  [{', '.join(c['files'])}]" if c["files"] else ""))
                print("files: " + (", ".join(plan["files"]) or "none"))
                if plan["inserted"]:
                    print("inserted steps (they stay): " + ", ".join(plan["inserted"]))
                for r in plan["refusals"]:
                    print(f"refused ({r['n']}): {r['text']}")
                for r in plan["warnings"]:
                    print(f"needs --force ({r['n']}): {r['text']}")
        elif a.cmd == "apply":
            res = apply_requests(loop_dir, as_runner=a.as_runner)
            if a.json:
                print(json.dumps(res, indent=1, ensure_ascii=False))
            else:
                _print_apply(res)
            if res["failed"]:
                return 1
        elif a.cmd == "override":
            if a.op == "set":
                if not (a.program and a.target and (a.rung or a.tests)):
                    raise ControlError("override set needs --program, --target and --rung and/or --tests")
                override_set(loop_dir, a.program, a.target, a.rung or None, a.tests or None)
                got = " ".join(f"{k}={v}" for k, v in (("rung", a.rung), ("tests", a.tests)) if v)
                print(f"override {a.program} {a.target} -> {got} (overlay; next attempt)")
            elif a.op == "list":
                lst = override_list(loop_dir)
                if a.json:
                    print(json.dumps(lst, ensure_ascii=False))
                else:
                    rows = {}
                    for kind, per in lst.items():
                        for prog, t in sorted(per.items()):
                            for target, v in (t.items() if isinstance(t, dict) else ()):
                                rows.setdefault((prog, target), []).append(f"{kind}={v}")
                    for (prog, target), vals in sorted(rows.items()):
                        print(f"{prog} {target} {' '.join(vals)}")
                    if not rows:
                        print("no overrides")
            else:
                kind = ("rung" if a.rung is not None else None) if a.tests is None else \
                    (None if a.rung is not None else "tests")
                if not a.all and not (a.program and a.target):
                    raise ControlError("override clear needs --program and --target, or --all")
                override_clear(loop_dir, a.program, a.target, clear_all=a.all, kind=kind)
                print("override(s) cleared")
        elif a.cmd == "tiers":
            if a.op == "show":
                v = tiers_view(loop_dir)
                if a.json:
                    print(json.dumps(v, ensure_ascii=False))
                else:
                    for t in v["tiers"]:
                        cs = " ".join(c["rung"] + ("" if c["usable"] else " (" + (c["reason"] or "not usable") + ")")
                                      for c in t["candidates"])
                        print(f"{t['tier']} = {cs}" + ("" if t["custom"] else "   (default)"))
                    for pr in v["problems"]:
                        print(f"problem: tiers.conf line {pr['line']}: {pr['problem']}")
                    print(f"LOOPSTER_VENDOR_POLICY={v['policy']}  LOOPSTER_RUNG_TRIAL_VENDORS={v['trial_vendors']}")
            elif a.op == "set":
                if not a.tier:
                    raise ControlError("tiers set needs <tier> <candidate>…")
                good = tiers_set(loop_dir, a.tier, a.candidates)
                print(f"tiers {a.tier} = {' '.join(good)} (tiers.conf; next attempt)")
            else:
                if a.candidates:
                    raise ControlError("tiers reset takes at most one <tier>")
                tiers_reset(loop_dir, a.tier)
                print(f"tiers {a.tier or 'all'} back to the default (tiers.conf; next attempt)")
        elif a.cmd == "window-next":
            if a.windows is None or a.tz is None:
                eff = effective(loop_dir)
            win = eff["LOOPSTER_RUN_WINDOWS"][0] if a.windows is None else a.windows
            tz = eff["LOOPSTER_RUN_TZ"][0] if a.tz is None else a.tz
            print(window_next(win, tz, a.now))
        elif a.cmd == "rung":
            vals, res = rung_cli(loop_dir, a.program, a.step, a.tag, trial=a.trial, counted=a.counted,
                                 last=a.last, diagnosed=bool(a.diagnosed), fable_blocked=bool(a.fable_blocked))
            for k in ("base", "planned", "rung", "top", "fallback"):
                print(f"{k}={res[k]}")
            if a.up is not None:
                print(f"up={escalate_from(vals, a.up)}")
            for line in res["log"]:
                print("log=" + line.replace("\n", " "))
        elif a.cmd == "whatif":
            try:
                raw = sys.stdin.read() if a.file == "-" else Path(a.file).read_text(encoding="utf-8")
                proposal = json.loads(raw)
            except ValueError as e:
                raise ControlError(f"proposal is not JSON: {e}")
            if not isinstance(proposal, dict):
                raise ControlError("proposal must be a JSON object")
            print(json.dumps(whatif(loop_dir, proposal), indent=1))
        elif a.cmd == "request-cancel":
            cancel_request(loop_dir, a.id, source=a.g_source if a.g_source and a.source == "cli" else a.source)
            print(f"cancelled {a.id}")
        elif a.cmd == "policy":
            return _policy_main(a)
    except ConflictError as e:
        print(f"controls: {e}", file=sys.stderr)
        return 3
    except ControlError as e:
        print(f"controls: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"controls: {e}", file=sys.stderr)
        return 2
    return 0


def _policy_main(a):
    if a.op == "runner":
        moved = migrate_warn_usage(getattr(a, "loop_dir", None) or default_loop_dir())   # once (4.5 S009t)
        print("\n".join(policy_runner_lines(a.platform)))
        if moved:   # the runners read only their whitelisted keys; the policy log has the line
            print("migrated=" + moved.replace("\n", " ")[:200])
        return 0
    if a.op == "log":
        rows = read_policy_log(max(a.n, 1))
        if a.json:
            print(json.dumps(rows, indent=1, ensure_ascii=False))
        else:
            for e in rows:
                when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(e.get("t", 0)))
                print(f"{when}  {e.get('src')}/{e.get('actor')}  {e.get('key')}  "
                      f"{json.dumps(e.get('old'))} -> {json.dumps(e.get('new'))}  {e.get('result')}")
        return 0
    if a.op == "show":
        pol, err, exists = read_policy()
        if a.json:
            print(json.dumps({"policy": pol, "valid": err is None, "error": err, "exists": exists,
                              "path": str(policy_path()), "slots": str(slots_dir()),
                              "warn_usage_pct": warn_usage_pct(pol)}, indent=1))
        else:
            print(f"policy: {policy_path()} ({'invalid: no limits' if err else 'set' if exists else 'none: no limits'})")
            if err:
                print(f"error: {err}")
            print(f"max_active_workers={pol.get('max_active_workers', 0)}")
            print("priority=" + " ".join(pol.get("priority") or []))
            for gk in POLICY_GUARD_KEYS:
                print(f"plan_guard.{gk}={(pol.get('plan_guard') or {}).get(gk, 0)}")
            print(f"warn_usage_pct={warn_usage_pct(pol)}" + ("" if "warn_usage_pct" in pol else " (default)"))
        return 0
    if a.op == "set":
        if a.object is not None:
            if a.key:
                raise ControlError("policy set takes KEY VALUE… or --object, not both")
            try:
                changes = json.loads(a.object)
            except ValueError as e:
                raise ControlError(f"--object is not JSON: {e}")
            if not isinstance(changes, dict):
                raise ControlError("--object is not a JSON object")
        elif a.key:
            changes = policy_cli_changes(a.key, a.values)
        else:
            raise ControlError("policy set needs KEY VALUE… or --object JSON")
    else:
        if not a.key or a.values:
            raise ControlError("policy unset takes one KEY")
        if a.key.startswith("plan_guard.") and a.key.split(".", 1)[1] in POLICY_GUARD_KEYS:
            changes = {"plan_guard": {a.key.split(".", 1)[1]: None}}
        elif a.key in POLICY_KEYS:
            changes = {a.key: None}
        else:
            raise ControlError(f"unknown policy key {a.key!r}")
    old, new, warnings = policy_set(changes, src=a.source)
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    print(json.dumps(new, sort_keys=True) if a.json else
          f"policy {'unchanged' if new == old else 'saved'}: {json.dumps(new, sort_keys=True)} ({policy_path()})")
    return 0


def _print_apply(res):
    print(f"applied {res['applied']}, failed {res['failed']}, pending {res['pending']}"
          + (" (a runner is active: it applies them between attempts)" if res.get("busy") else ""))
    for r in res["results"]:
        print(f"  {r['id']}: {r['status']} {r['info']}")
    for why in res["reasons"]:
        if not any(why == r["info"] for r in res["results"]):
            print(f"  {why}")


if __name__ == "__main__":
    sys.exit(main())
