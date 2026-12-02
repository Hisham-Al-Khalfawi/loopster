#!/usr/bin/env python3
"""Loopster demo: fictional platforms for trying the dashboards without Claude (FEATURES § 8.1, PUBLISH § 4).

  python3 make_demo.py [--out DIR] [--state mid] [--now T]       build the demo platforms, print where they are
  python3 make_demo.py run --loop DIR/acme-shop/loop [--interval S] [--steps N]
                                                                  stand-in runner: finishes a step every S seconds
  python3 make_demo.py serve [--out DIR] [--port 8799] [--interval S]
                                                                  build, start the stand-in runner and open
                                                                  `loop web --read-only` on the demo (Ctrl+C ends both)

The demo builds two platforms in DIR (default: a new temporary folder):
- `acme-shop`: running program `checkout-v2` at step 14 of 30, steps on several rungs, a retry, an escalation,
  a deferral in the owner queue, a usage-limit wait, runner verification on (passes, one verify failure that
  reopened a step), a sandbox mode line, an undo, and an archived program.
- `acme-api`: idle, one archived program and one queued program whose plan check prints warnings.

Nothing here calls Claude, the network or a real platform. Every timestamp is relative to --now (default:
$LOOP_DEMO_NOW as epoch seconds or ISO 8601 UTC, else the current time). Standard library only; Linux, macOS
and Windows.
"""
import argparse
import datetime as dt
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATES = ("mid",)  # 4.1 adds `editor` and `hub` (program editor, multi-server hub)
MODEL_IDS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5",
             "fable": "claude-fable-5-2"}
PRICE = {"haiku": 1.0, "sonnet": 3.0, "opus": 5.0, "fable": 15.0}  # demo cost per million input-equivalent tokens


def kit_dir():
    """The kit folder: the installed kit home (<kit home>/demo/make_demo.py) or the source tree (kit/demo/)."""
    for d in (HERE.parent, HERE.parent.parent / "kit"):
        if (d / "status.py").is_file() and (d / "loop_metrics.py").is_file():
            return d
    sys.exit("make_demo: cannot find the kit (status.py) next to %s" % HERE)


def parse_now(text):
    if not text:
        return int(time.time())
    if text.isdigit():
        return int(text)
    t = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.timezone.utc)
    return int(t.timestamp())


def stamp(epoch, fmt="%Y-%m-%d %H:%M:%S UTC"):
    return time.strftime(fmt, time.gmtime(epoch))


def write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def append(path, text):
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(text)


# ------------------------------------------------------------------------------------------------ the plans

SHOP_TOPICS = [
    ("T1 — Cart model", "the cart service in `services/cart/`; tests with `make test-cart`.", [
        ("sonnet-medium", 10, "1.2M", "Cart line items: quantity limits and merge of equal SKUs"),
        ("sonnet-medium", 8, "1.0M", "Cart totals with tax rules per region"),
        ("opus-medium", 14, "2.0M", "Discount codes: stacking rules and expiry"),
        ("haiku-low", 5, "400k", "Rename `cart_v1` fixtures to `cart`"),
        ("sonnet-high", 12, "1.6M", "Saved carts for signed-in users"),
        ("opus-high", 14, "2.8M", "Review T1: read the topic's diff, fix defects, insert follow-up steps"),
    ]),
    ("T2 — Payments", "the payment adapter in `services/pay/`; sandbox keys only.", [
        ("opus-medium", 12, "2.0M", "Payment intent API with idempotency keys"),
        ("sonnet-medium", 10, "1.4M", "Webhook receiver with signature check"),
        ("sonnet-medium", 9, "1.2M", "Refunds: partial and full, with audit lines"),
        ("sonnet-high", 12, "1.8M", "Retry queue for failed captures"),
        ("haiku-low", 4, "300k", "Move payment constants to `config/pay.toml`"),
        ("opus-high", 14, "2.8M", "Review T2: read the topic's diff, fix defects, insert follow-up steps"),
    ]),
    ("T3 — Checkout flow", "the web app in `web/checkout/`; e2e with `npm run e2e`.", [
        ("sonnet-medium", 12, "1.5M", "Address step with postcode lookup stub"),
        ("opus-medium", 14, "2.2M", "Shipping options from the rates table"),
        ("sonnet-medium", 10, "1.3M", "Order summary page"),
        ("sonnet-high", 13, "1.8M", "Guest checkout with e-mail confirmation (fixture mailer)"),
        ("haiku-low", 5, "400k", "Copy edits on the checkout pages"),
        ("sonnet-medium", 11, "1.4M", "Accessibility pass: labels, focus order, contrast"),
        ("opus-high", 14, "2.8M", "Review T3: read the topic's diff, fix defects, insert follow-up steps"),
    ]),
    ("T4 — Orders and release", "the order service and the release notes.", [
        ("sonnet-medium", 10, "1.3M", "Order records and status history"),
        ("opus-medium", 13, "2.0M", "Inventory reservation with timeout release"),
        ("sonnet-medium", 9, "1.1M", "Order e-mails from templates"),
        ("sonnet-high", 12, "1.7M", "Admin order search"),
        ("sonnet-medium", 10, "1.2M", "Load test script for checkout (local only)"),
        ("haiku-low", 5, "500k", "Changelog entry and version bump"),
        ("sonnet-medium", 8, "1.0M", "Docs: checkout-v2 runbook"),
        ("opus-high", 14, "2.8M", "Review T4: read the topic's diff, fix defects, insert follow-up steps"),
        ("opus-medium", 10, "1.5M", "Final verification: full test suite and e2e on a clean checkout"),
        ("sonnet-medium", 6, "800k", "Program record: summary, decisions, open items"),
        ("haiku-low", 4, "300k", "Tidy: remove feature flags that checkout-v2 retired"),
    ]),
]
SHOP_DONE = 13          # S001–S013 done (S011 deferred counts as not done), S014 running
SHOP_DEFERRED = "S011"
SHOP_RETRY = "S003"     # attempt 1 handed off, attempt 2 done on the same rung
SHOP_ESCALATED = "S007"  # no progress on opus-medium, escalated to opus-high and done
SHOP_VERIFY_FAIL = "S009"  # verify failed after attempt 1: reopened, attempt 2 passed
SHOP_UNDO = "S004"      # undone once and redone

API_TOPICS = [
    ("T1 — Rate limits", "the API gateway in `gateway/`.", [
        ("sonnet-medium", 10, "1.2M", "Token bucket per API key"),
        ("sonnet-medium", 8, "1.0M", "429 responses with Retry-After"),
        ("opus-high", 14, "2.6M", "Review T1: read the diff, fix defects"),
    ]),
]

API_QUEUED = [
    ("T1 — Pagination", "list endpoints in `api/v2/`.", [
        ("sonnet-medium", 10, "1.2M", "Cursor pagination for /orders"),
        ("sonnet-medium", 45, "1.4M", "Cursor pagination for /customers and /products with docs"),
        (None, None, None, "Update the SDK examples"),
    ]),
]

ARCHIVED_SHOP = [
    ("T1 — Catalogue", "the catalogue service.", [
        ("sonnet-medium", 10, "1.2M", "Product variants"),
        ("sonnet-medium", 9, "1.1M", "Category tree"),
        ("haiku-low", 4, "300k", "Seed data for local runs"),
        ("opus-high", 14, "2.6M", "Review T1: read the diff, fix defects"),
    ]),
]


def step_list(topics):
    out, n = [], 0
    for _title, _ctx, steps in topics:
        for rung, est, tok, text in steps:
            n += 1
            out.append({"id": "S%03d" % n, "rung": rung, "est": est, "tok": tok, "text": text})
    return out


def tasks_text(slug, title, topics, marks):
    """loop/TASKS.md: program marker, header, topics; MARKS maps a step id to 'x' or '~'."""
    lines = ["<!-- program: %s -->" % slug, "# Loop tasks — %s" % title, "",
             "Program: %s (demo data: a fictional project, nothing here is real)." % title, "",
             "## Context loading", "", "- `cat loop/RULES.md`; read the files your step names.", ""]
    n = 0
    for name, ctx, steps in topics:
        lines += ["## %s" % name, "", "Context: %s" % ctx, ""]
        for rung, est, tok, text in steps:
            n += 1
            sid = "S%03d" % n
            tag = " {rung:%s est:%dm tok:%s}" % (rung, est, tok) if rung else ""
            lines.append("- [%s] **%s**%s %s. Verify: `make test`." % (marks.get(sid, " "), sid, tag, text))
        lines.append("")
    return "\n".join(lines)


def tok_number(tok):
    tok = tok.strip()
    mult = {"k": 1e3, "M": 1e6}.get(tok[-1], 1)
    return int(float(tok.rstrip("kM")) * mult)


def record(program, s, rung, attempt, started, secs, outcome, tokens, base_rung=None, verify=None, cont=0):
    model, effort = rung.split("-", 1)
    out = int(tokens * 0.006)
    cw = int(tokens * 0.03)
    inp = 60 + attempt * 9
    think = int(tokens * 0.002)
    cr = tokens - out - cw - inp - think
    cost = round(tokens / 1e6 * PRICE[model] * 0.12, 6)
    toks = {"input": inp, "output": out, "cache_write": cw, "cache_read": cr, "thinking": think, "total": tokens}
    r = {"program": program, "step": s["id"], "rung": rung, "base_rung": base_rung or s["rung"], "model": model,
         "effort": effort, "attempt": attempt, "resumed": "0", "rc": 0, "started": started, "ended": started + secs,
         "secs": secs, "est_secs": s["est"] * 60, "est_tokens": tok_number(s["tok"]), "est_source": "tag",
         "outcome": outcome, "continues": cont, "tag_rung": s["rung"], "trial_arm": "off",
         "session_id": "demo-%s-%s-%d" % (program, s["id"], attempt), "num_turns": 20 + secs // 40,
         "tokens_total": tokens, "tokens_source": "result", "cost_usd": cost, "tokens": toks,
         "per_model": {MODEL_IDS[model]: dict(toks, cost_usd=cost)}, "base_context": 21000 + attempt * 300}
    if verify:
        r.update({"verify": verify, "verify_secs": 6, "verify_checks": 2})
    return r


def progress_entry(sid, status, t, did, verified="`make test` → ok", handoff="none"):
    return ("\n### %s — %s — %s\n- Did: %s\n- Verified: %s\n- Commit: see git log ([%s])\n- Handoff: %s\n"
            % (sid, status, stamp(t, "%Y-%m-%d %H:%M UTC"), did, verified, sid, handoff))


PROGRESS_HEAD = ("# Loop progress log\n\nAppend-only. One entry per worker session, newest at the bottom.\n"
                 "(Demo data: a fictional project.)\n\n---\n")


class Loop:
    """One demo platform's loop folder: the files a real runner would have written."""

    def __init__(self, repo, kit):
        self.repo = Path(repo)
        self.dir = self.repo / "loop"
        self.kit = kit
        self.log_lines, self.metrics, self.progress = [], [], [PROGRESS_HEAD]

    def install(self, version):
        """The kit's loop scripts as install.sh would place them (copied, so status.py and the web find them)."""
        self.dir.mkdir(parents=True, exist_ok=True)
        for f in self.kit.iterdir():
            if f.is_file() and f.suffix in (".py", ".sh") and f.name not in ("selftest.sh", "install.sh", "make_bootstrap.sh"):
                shutil.copy2(f, self.dir / f.name)
        eng = self.kit / "engine"
        if eng.is_dir():
            (self.dir / "engine").mkdir(exist_ok=True)
            for f in eng.glob("*.py"):
                shutil.copy2(f, self.dir / "engine" / f.name)
        tpl = self.kit / "models.conf.template"
        conf = tpl.read_text(encoding="utf-8") if tpl.is_file() else ""
        write(self.dir / "models.conf", conf + "\n# demo settings\nLOOP_VERIFY=commands\nLOOP_SANDBOX=off\n")
        write(self.dir / "KIT_VERSION", version + "\n")
        write(self.dir / "RULES.md", "# Loop worker rules — demo platform\n\n- Demo data: a fictional project.\n")
        write(self.repo / ".gitignore", "loop/.state/\nloop/.lock*\nloop/*.log\n")

    def log(self, t, text):
        self.log_lines.append("[%s] %s" % (stamp(t), text))

    def flush(self):
        write(self.dir / "loop.log", "\n".join(self.log_lines) + "\n")
        write(self.dir / "metrics.jsonl", "".join(json.dumps(r, separators=(",", ":"), ensure_ascii=False) + "\n"
                                                  for r in self.metrics))
        write(self.dir / "PROGRESS.md", "".join(self.progress))


def worker_output(t, sid, secs, it, line):
    return ["----- worker output (iteration %d, exit 0, %ds) -----" % (it, secs), line, "", "STEP_DONE %s" % sid,
            "----- end worker output -----"]


def run_history(lp, program, steps, upto, t0, specials):
    """Attempts of steps[0:upto] from t0: metrics, PROGRESS entries and loop.log lines. Returns the end time."""
    t, it = t0, 0
    total = len(steps)
    done = 0
    lp.log(t, "=== loop start: repo=<demo>/%s soft limit=15m, safety cap=60m (timeout) push disabled while running;"
              " model ladder on; metrics on ===" % lp.repo.name)
    lp.log(t, "sandbox: off")
    lp.log(t, "active program: %s" % program)
    for i, s in enumerate(steps[:upto]):
        sp = specials.get(s["id"], {})
        attempts = sp.get("attempts") or [(s["rung"], "done", None)]
        for a, (rung, outcome, verify) in enumerate(attempts, 1):
            it += 1
            secs = int(s["est"] * 60 * (0.7 + ((i * 37 + a * 11) % 9) / 10.0))
            tok = int(tok_number(s["tok"]) * (0.6 + ((i * 53 + a * 7) % 10) / 10.0))
            left = total - done
            lp.log(t, "--- iteration %d [%s]: step %s (%d unchecked) on %s, attempt %d ---"
                   % (it, program, s["id"], left, rung, a))
            if sp.get("limit") and a == 1:
                lp.log(t, "usage limit reached; waiting until %s (resets at the limit window)" % stamp(t + 1800, "%H:%M UTC"))
                lp.metrics.append(record(program, s, rung, a, t, 40, "limit", 60000))
                t += 1800
                lp.log(t, "usage limit wait over; retrying %s on %s" % (s["id"], rung))
            lp.metrics.append(record(program, s, rung, a, t, secs, outcome, tok, verify=verify))
            t += secs
            if outcome == "done":
                if verify:
                    lp.log(t, "verify passed: %s — 2 checks, 6s" % s["id"])
                done += 1
                nxt = steps[i + 1]["id"] if i + 1 < total else "none"
                lp.log_lines += worker_output(t, s["id"], secs, it, "Done: %s." % s["text"])
                lp.log(t, "iteration %d finished in %ds." % (it, secs))
                lp.log(t, "step done: %s [%s] — %d/%d steps (%d%%), %ds; next: %s"
                       % (s["id"], program, done, total, 100 * done // total, secs, nxt))
                lp.progress.append(progress_entry(s["id"], "DONE", t, s["text"] + " (demo)."))
            elif outcome == "verify_failed":
                lp.log(t, "verify failed: %s — `make test` exited 1 (2 tests failed); reopened" % s["id"])
                lp.progress.append(progress_entry(s["id"], "DONE", t, s["text"] + " (demo; reopened by the "
                                                  "runner's verification)."))
            elif outcome == "handoff":
                lp.log(t, "iteration %d finished in %ds." % (it, secs))
                lp.log(t, "step %s not finished (handoff); retrying on %s." % (s["id"], rung))
                lp.progress.append(progress_entry(s["id"], "INCOMPLETE", t, "half of: " + s["text"],
                                                  "`make test` → 2 failures", "finish the remaining cases"))
            elif outcome == "no_progress":
                up = attempts[a][0] if a < len(attempts) else rung
                lp.log(t, "step %s not finished on %s; next attempt escalates to %s." % (s["id"], rung, up))
                lp.progress.append(progress_entry(s["id"], "FAILED", t, "tried: " + s["text"],
                                                  "`make test` → fails", "needs a stronger rung"))
            t += 3
        if sp.get("deferred"):
            lp.log(t, "step %s stuck (3 failed attempts): deferred to the owner queue" % s["id"])
            lp.log(t, "deferred: %s" % s["id"])
            lp.progress.append(progress_entry(s["id"], "STUCK", t, "three attempts failed on the sandbox payment"
                                              " provider's test card set", "n/a", "owner: provide a test card"))
        if sp.get("undo"):
            lp.log(t, "undo: %s reverted 1 commits (d3m0c0d) via web" % s["id"])
            lp.metrics.append({"kind": "undo", "program": program, "step": s["id"], "commits": 1,
                               "sha": "d3m0c0d3m0c0", "source": "web", "t": t})
            t += 60
    return t


def build_shop(out, kit, now, version):
    lp = Loop(out / "acme-shop", kit)
    lp.install(version)
    steps = step_list(SHOP_TOPICS)
    # The archived program, three days ago
    arch_steps = step_list(ARCHIVED_SHOP)
    alp = Loop(out / "acme-shop", kit)
    t_end = run_history(alp, "catalogue", arch_steps, len(arch_steps), now - 3 * 86400,
                        {"S002": {"attempts": [("sonnet-medium", "done", None)]}})
    adir = lp.dir / "archive" / ("%s-catalogue" % stamp(now - 3 * 86400, "%Y%m%d-%H%M"))
    write(adir / "TASKS.md", tasks_text("catalogue", "Catalogue", ARCHIVED_SHOP, {s["id"]: "x" for s in arch_steps}))
    write(adir / "PROGRESS.md", "".join(alp.progress))
    write(adir / "metrics.jsonl", "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in alp.metrics))
    lp.log_lines += alp.log_lines
    lp.log(t_end, "program catalogue complete: archived to loop/archive/%s" % adir.name)
    lp.log(t_end, "=== loop end ===")
    # The active program: S001–S013 settled, S014 running
    specials = {
        SHOP_RETRY: {"attempts": [("sonnet-medium", "handoff", "pass"), ("sonnet-medium", "done", "pass")]},
        SHOP_ESCALATED: {"attempts": [("opus-medium", "no_progress", "pass"), ("opus-high", "done", "pass")]},
        SHOP_VERIFY_FAIL: {"attempts": [("sonnet-medium", "verify_failed", "fail"), ("sonnet-medium", "done", "pass")]},
        SHOP_DEFERRED: {"attempts": [("haiku-low", "no_progress", None), ("sonnet-medium", "no_progress", None),
                                     ("sonnet-high", "no_progress", None)], "deferred": True},
        SHOP_UNDO: {"undo": True},
        "S012": {"limit": True},
    }
    for s in steps:
        specials.setdefault(s["id"], {}).setdefault("attempts", [(s["rung"], "done", "pass")])
    start = now - 6 * 3600
    t = run_history(lp, "checkout-v2", steps, SHOP_DONE, start, specials)
    marks = {s["id"]: "x" for s in steps[:SHOP_DONE]}
    marks[SHOP_DEFERRED] = "~"
    write(lp.dir / "TASKS.md", tasks_text("checkout-v2", "Checkout v2", SHOP_TOPICS, marks))
    write(lp.dir / "OWNER_QUEUE.md", "# Owner queue\n\n- %s · %s stuck: the payment sandbox has no 3-D Secure test "
          "card · checkout-v2 %s · owner: add a test card to `config/pay.toml` · meanwhile: later steps run\n"
          % (stamp(t, "%Y-%m-%d"), SHOP_DEFERRED, SHOP_DEFERRED))
    cur = steps[SHOP_DONE]
    started = max(t + 5, now - 4 * 60)
    lp.log(started, "--- iteration 18 [checkout-v2]: step %s (16 unchecked) on %s, attempt 1 ---" % (cur["id"], cur["rung"]))
    st = lp.dir / ".state"
    write(st / "current", "program=checkout-v2\nstep=%s\nrung=%s\nbase_rung=%s\nattempt=1\nresumed=0\nstarted=%d\n"
          "est_secs=%d\nest_tokens=%d\nest_source=tag\nboot_id=demo\nplanned_rung=%s\ntrial_arm=off\n"
          % (cur["id"], cur["rung"], cur["rung"], started, cur["est"] * 60, tok_number(cur["tok"]), cur["rung"]))
    lp.flush()
    return lp


def build_api(out, kit, now, version):
    lp = Loop(out / "acme-api", kit)
    lp.install(version)
    steps = step_list(API_TOPICS)
    alp = Loop(out / "acme-api", kit)
    t_end = run_history(alp, "rate-limits", steps, len(steps), now - 2 * 86400,
                        {"S002": {"attempts": [("sonnet-medium", "handoff", "pass"), ("sonnet-high", "done", "pass")]}})
    adir = lp.dir / "archive" / ("%s-rate-limits" % stamp(now - 2 * 86400, "%Y%m%d-%H%M"))
    write(adir / "TASKS.md", tasks_text("rate-limits", "Rate limits", API_TOPICS, {s["id"]: "x" for s in steps}))
    write(adir / "PROGRESS.md", "".join(alp.progress))
    write(adir / "metrics.jsonl", "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in alp.metrics))
    lp.log_lines += alp.log_lines
    lp.log(t_end, "program rate-limits complete: archived to loop/archive/%s" % adir.name)
    lp.log(t_end, "no program in loop/TASKS.md and nothing queued; runner stops.")
    lp.log(t_end, "=== loop end ===")
    write(lp.dir / "TASKS.md", "# Loop tasks\n\nNo active program. The next one waits in loop/queue/.\n")
    write(lp.dir / "queue" / ("%s-pagination.md" % stamp(now - 3600, "%Y%m%d%H%M%S")),
          tasks_text("pagination", "Pagination", API_QUEUED, {}))
    lp.flush()
    return lp


def plan_check(kit, qfile):
    lint = kit / "engine" / "plan_lint.py"
    if not lint.is_file():
        return ""
    r = subprocess.run([sys.executable, "-B", str(lint), "check", str(qfile), "--allow-untagged"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return (r.stdout + r.stderr).strip()


def build(out, state="mid", now=None):
    if state not in STATES:
        sys.exit("make_demo: state %r is not in this version (states: %s)" % (state, ", ".join(STATES)))
    kit = kit_dir()
    vf = kit / "VERSION" if (kit / "VERSION").is_file() else kit.parent / "VERSION"
    version = vf.read_text(encoding="utf-8").strip() if vf.is_file() else "4.0.0"
    now = parse_now(now if now is not None else os.environ.get("LOOP_DEMO_NOW", ""))
    out = Path(out)
    for name in ("acme-shop", "acme-api"):
        if (out / name).exists():
            shutil.rmtree(out / name)
    out.mkdir(parents=True, exist_ok=True)
    shop = build_shop(out, kit, now, version)
    api = build_api(out, kit, now, version)
    q = next((api.dir / "queue").glob("*.md"))
    write(out / "README.txt", "Loopster demo (fictional platforms acme-shop and acme-api; no real data).\n\n"
          "Plan check of the queued acme-api program:\n%s\n" % (plan_check(kit, q) or "(plan checker not found)"))
    return shop, api


# --------------------------------------------------------------------------------------- stand-in runner

def stand_in_runner(loop_dir, interval=5.0, max_steps=None):
    """Hold the loop's lock and finish the first unchecked step every INTERVAL seconds, as a runner would write
    it (loop.log, .state/current, metrics.jsonl, PROGRESS.md, the tick). Never calls Claude."""
    loop_dir = Path(loop_dir)
    sys.path.insert(0, str(loop_dir))
    import loop_os  # the copy install() placed in the demo loop
    stop = {"now": False}

    def on_signal(*_):
        stop["now"] = True
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, on_signal)
        except (ValueError, OSError):
            pass
    fd = os.open(loop_dir / ".lock", os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    if not loop_os.try_lock_fd(fd):
        os.close(fd)
        print("make_demo run: another runner holds %s" % (loop_dir / ".lock"), file=sys.stderr)
        return 1
    pid_file = loop_dir / ".state" / "runner.pid"
    if loop_os.IS_WINDOWS:  # loop web on Windows reads runner.pid (as run_loop.ps1 writes it), not the lock
        write(pid_file, "pid=%d\n" % os.getpid())
    log = loop_dir / "loop.log"
    tasks = loop_dir / "TASKS.md"
    n = 0
    try:
        while not stop["now"] and (max_steps is None or n < max_steps):
            lines = tasks.read_text(encoding="utf-8").splitlines(keepends=True)
            idx = next((i for i, l in enumerate(lines) if l.startswith("- [ ] **")), None)
            if idx is None:
                append(log, "[%s] all steps done; runner stops.\n[%s] === loop end ===\n" % ((stamp(time.time()),) * 2))
                break
            program = lines[0].split("program:")[1].split("-->")[0].strip() if "program:" in lines[0] else "demo"
            sid = lines[idx].split("**")[1]
            tag = lines[idx].split("{rung:")[1].split("}")[0].split() if "{rung:" in lines[idx] else ["sonnet-medium"]
            s = {"id": sid, "rung": tag[0], "est": int(tag[1][4:-1]) if len(tag) > 1 else 10,
                 "tok": tag[2][4:] if len(tag) > 2 else "1.0M", "text": lines[idx].split("** ", 1)[-1].strip()}
            started = int(time.time())
            write(loop_dir / ".state" / "current",
                  "program=%s\nstep=%s\nrung=%s\nbase_rung=%s\nattempt=1\nresumed=0\nstarted=%d\nest_secs=%d\n"
                  "est_tokens=%d\nest_source=tag\nboot_id=demo\nplanned_rung=%s\ntrial_arm=off\n"
                  % (program, sid, s["rung"], s["rung"], started, s["est"] * 60, tok_number(s["tok"]), s["rung"]))
            left = sum(1 for l in lines if l.startswith("- [ ] **"))
            append(log, "[%s] --- iteration [%s]: step %s (%d unchecked) on %s, attempt 1 (demo stand-in) ---\n"
                   % (stamp(started), program, sid, left, s["rung"]))
            end = time.monotonic() + interval
            while not stop["now"] and time.monotonic() < end:
                time.sleep(min(0.2, max(0.0, end - time.monotonic())))
            if stop["now"]:
                break
            secs = max(1, int(time.time()) - started)
            lines[idx] = lines[idx].replace("- [ ]", "- [x]", 1)
            with open(tasks, "w", encoding="utf-8", newline="\n") as f:
                f.writelines(lines)
            tok = int(tok_number(s["tok"]) * 0.9)
            append(loop_dir / "metrics.jsonl", json.dumps(record(program, s, s["rung"], 1, started, secs, "done", tok,
                                                                 verify="pass"), separators=(",", ":")) + "\n")
            append(loop_dir / "PROGRESS.md", progress_entry(sid, "DONE", time.time(), s["text"] + " (demo stand-in)."))
            done = sum(1 for l in lines if l.startswith("- [x] **"))
            total = sum(1 for l in lines if l.startswith("- [") and "] **" in l)
            append(log, "[%s] verify passed: %s — 2 checks, 0s\n[%s] step done: %s [%s] — %d/%d steps (%d%%), %ds\n"
                   % (stamp(time.time()), sid, stamp(time.time()), sid, program, done, total, 100 * done // total, secs))
            n += 1
        if stop["now"]:
            append(log, "[%s] stop requested by signal: stopping (demo stand-in).\n[%s] === loop end ===\n"
                   % (stamp(time.time()), stamp(time.time())))
    finally:
        try:
            (loop_dir / ".state" / "current").unlink()
        except OSError:
            pass
        if loop_os.IS_WINDOWS:
            try:
                pid_file.unlink()
            except OSError:
                pass
        loop_os.unlock_fd(fd)
        os.close(fd)
    return 0


def serve(out, port, interval):
    shop, api = build(out)
    kit = kit_dir()
    web = kit / "web" / "loop_web.py"
    env = dict(os.environ, LOOP_WEB_STATE=str(Path(out) / ".web-state"))
    runner = subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "run", "--loop", str(shop.dir),
                               "--interval", str(interval)])
    print("Loopster demo in %s: acme-shop runs a stand-in runner (no Claude); open http://127.0.0.1:%d/ "
          "(read-only). Ctrl+C ends the demo." % (out, port), flush=True)
    try:
        return subprocess.call([sys.executable, "-B", str(web), "--read-only", "--port", str(port),
                                "--root", str(shop.repo), "--root", str(api.repo)], env=env)
    except KeyboardInterrupt:
        return 0
    finally:
        runner.terminate()
        try:
            runner.wait(10)
        except subprocess.TimeoutExpired:
            runner.kill()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv.pop(0) if argv and argv[0] in ("build", "run", "serve") else "build"
    ap = argparse.ArgumentParser(prog="make_demo.py " + cmd, description=__doc__.split("\n\n")[0])
    if cmd == "run":
        ap.add_argument("--loop", required=True, help="the demo platform's loop folder")
        ap.add_argument("--interval", type=float, default=5.0, help="seconds per step (default 5)")
        ap.add_argument("--steps", type=int, help="stop after this many steps")
        a = ap.parse_args(argv)
        return stand_in_runner(a.loop, a.interval, a.steps)
    ap.add_argument("--out", help="folder for the demo platforms (default: a new temporary folder)")
    if cmd == "serve":
        ap.add_argument("--port", type=int, default=8799)
        ap.add_argument("--interval", type=float, default=5.0)
        a = ap.parse_args(argv)
        return serve(a.out or tempfile.mkdtemp(prefix="loopster-demo-"), a.port, a.interval)
    ap.add_argument("--state", default="mid", help="demo state (this version: mid)")
    ap.add_argument("--now", help="the demo's clock: epoch seconds or ISO 8601 UTC (default $LOOP_DEMO_NOW, else now)")
    a = ap.parse_args(argv)
    out = a.out or tempfile.mkdtemp(prefix="loopster-demo-")
    shop, api = build(out, a.state, a.now)
    print("demo platforms built in %s:\n  %s (running program checkout-v2; stand-in runner: python3 %s run --loop %s)\n"
          "  %s (idle, one queued program)\nstatus: python3 %s --loop %s" % (
              out, shop.repo, Path(__file__).resolve(), shop.dir, api.repo, shop.dir / "status.py", shop.dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
