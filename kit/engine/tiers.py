"""Tiers: the vendor-neutral step mapping (FEATURES § 21.1, 21.3; S021). Python 3 standard library only.

A step tag may name a tier (`tier:t4`, `tier:t5-xhigh`) instead of a rung. The platform's tier map
`loopster/tiers.conf` (parsed, never sourced; template `kit/tiers.conf.template`) lists per tier its candidates in
order, `<agent>:<model>[-<effort>]`; no file = the built-in Claude-only map, which reproduces the 4.7 ladder
exactly. Claude rung tags stay valid as aliases of their position. The tiers only say where a step starts:
Claude still climbs `LOOPSTER_LADDER`; another agent's ladder is its rungs on `LOOPSTER_LADDER`, else its candidates in
tier order.

  load(loop_dir, agent_conf=None, ladder=None) -> TierMap (default merged with the file, plus problems)
  TierMap.resolve(tag) -> {tier, effort, candidates, start}      (a tier, t<n>-<effort> or a rung alias)
  TierMap.tier_of(rung), TierMap.ladder(agent)

  choose(tmap, tag, why, …) -> {rung, tier, switch, from} | {defer, tier} | {wait}   (§ 21.4, S022)

CLI: python3 -B loopster/engine/tiers.py show [--json] | check | resolve <tag> [--json]   [--loop <dir>]
     (exit 0 ok; check: 1 when the file has problems; resolve: 2 for a tag that does not resolve).
     next --step <id> --why start|retry|limit|unavailable|trial [--program P --planned R --last R --counted N
          --diagnosed 0|1 --policy P --limited a,b --sandbox M]   key=value lines for the runners (§ 21.4):
          agent=, rung=, tier=, switch= and from= (a vendor switch), or defer=<keys>, or wait=<why>, or error=;
          --why trial (LOOPSTER_RUNG_TRIAL_VENDORS=1, § 21.5): the rung trial's candidate of another vendor, or nothing.
     can-run <id>   exit 0 = a candidate at or above the step's tier passes its keys (the probe of a deferred step).
The runners call `next` only when the step has a tier tag or a step key, tiers.conf names another vendor, or
LOOPSTER_VENDOR_POLICY is not the default; otherwise they keep their 4.7 path."""
import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import common  # noqa: E402

TIERS = ("t1", "t2", "t3", "t4", "t5", "t6")
SCALE = common.EFFORT_SCALE
FORBIDDEN_EFFORTS = ("max", "ultra")
TIER_RE = re.compile(r"^(t[1-6])(?:-(none|low|medium|high|xhigh))?\Z")
DEFAULT_LADDER = ("haiku-low", "sonnet-medium", "sonnet-high", "sonnet-xhigh", "opus-medium", "opus-high",
                  "opus-xhigh", "fable-high")
DEFAULT_MAP = {"t1": ("haiku-low",), "t2": ("sonnet-medium",), "t3": ("sonnet-high",), "t4": ("opus-medium",),
               "t5": ("opus-high", "opus-xhigh"), "t6": ("fable-high",)}
LINE_RE = re.compile(r"^(\S+)\s*=\s*(.*?)\s*$")
FILE = "tiers.conf"
POLICIES = ("same-vendor-first", "switch-first", "pinned")
DEFAULT_POLICY = "same-vendor-first"
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
# attempt outcomes that are not a failure on the attempt's vendor (switch-first skips only vendors that failed)
NOT_FAILED = ("done", "done_orphan", "limit", "limit_fable", "env_fault", "waiting", "continue", "interrupted")


class TierError(ValueError):
    pass


def _agents():
    import agents  # engine/agents beside this file
    return agents


def _ladder_of(loop_dir):
    """The platform's effective LOOPSTER_LADDER (controls.py beside the engine folder), else the 4.7 default."""
    try:
        sys.path.insert(0, os.path.dirname(HERE))
        import controls
        if loop_dir:
            return controls.effective(loop_dir)["LOOPSTER_LADDER"][0].split()
        return (os.environ.get("LOOPSTER_LADDER") or controls.DEFAULT_LADDER).split()
    except Exception:  # noqa: BLE001 - an older or partial install: the 4.7 ladder
        return list(DEFAULT_LADDER)


class TierMap:
    def __init__(self, tiers, problems, ladder, agent_conf):
        self.tiers = tiers
        self.problems = problems
        self._ladder = list(ladder)
        self.conf = agent_conf

    # -- rungs -------------------------------------------------------------------------------------------
    def split(self, rung):
        """(agent, model, effort) of RUNG; raises TierError."""
        ag = _agents()
        try:
            return ag.parse_rung(rung, self.conf)
        except ag.AgentError as e:
            raise TierError(str(e))

    def ladder(self, agent):
        """AGENT's escalation path: Claude = the Claude rungs of LOOPSTER_LADDER; another agent = its rungs on
        LOOPSTER_LADDER when it has any, else its candidates in tier order (duplicates dropped)."""
        on = [r for r in self._ladder if common.rung_agent(r) == agent]
        if on or agent == "claude":
            return on
        out = []
        for t in TIERS:
            for r in self.tiers[t]:
                if common.rung_agent(r) == agent and r not in out:
                    out.append(r)
        return out

    def tier_of(self, rung):
        """The tier listing RUNG, else the tier of the nearest lower rung of its agent's ladder that a tier lists,
        else t1."""
        for t in TIERS:
            if rung in self.tiers[t]:
                return t
        lad = self.ladder(common.rung_agent(rung))
        if rung in lad:
            for r in reversed(lad[:lad.index(rung)]):
                for t in TIERS:
                    if r in self.tiers[t]:
                        return t
        return "t1"

    def _with_effort(self, rung, effort):
        agent, model, _ = self.split(rung)
        if agent != "claude":
            ag = _agents()
            try:
                applied = ag.get(agent, self.conf).translate_effort(effort, model)[0]
            except (ag.AgentError, ValueError):
                applied = None
            if applied is None or effort not in (ag.efforts_of(agent, self.conf) or ()):
                return rung                  # an agent without efforts (a local model) runs the candidate as it is
        return common.join_rung(agent, model, effort)

    # -- tags --------------------------------------------------------------------------------------------
    def resolve(self, tag):
        """TAG = `t4`, `t5-xhigh` or a rung -> {tier, effort, candidates, start}. Raises TierError."""
        tag = str(tag or "").strip()
        m = TIER_RE.match(tag)
        if m:
            tier, effort = m.group(1), m.group(2)
            cands = list(self.tiers[tier])
            if effort:
                out = []
                for r in cands:
                    r2 = self._with_effort(r, effort)
                    if common.rung_agent(r2) == "claude" and r2 not in self._ladder:
                        continue             # a Claude candidate made this way must be on LOOPSTER_LADDER (E10)
                    if r2 not in out:
                        out.append(r2)
                if not out:
                    raise TierError(f"{tag}: no candidate of {tier} with effort {effort} (a Claude one must be "
                                    f"on LOOPSTER_LADDER)")
                cands = out
            return {"tier": tier, "effort": effort, "candidates": cands, "start": cands[0]}
        if re.match(r"^t[0-9]", tag) and ":" not in tag:
            raise TierError(f"{tag!r}: not a tier (t1 … t6, optionally -none|low|medium|high|xhigh)")
        if not tag:
            raise TierError("empty tag")
        _, _, effort = self.split(tag)
        if effort in FORBIDDEN_EFFORTS:
            raise TierError(f"{tag!r}: effort {effort} is never used")
        tier = self.tier_of(tag)
        cands = [tag] + [r for r in self.tiers[tier] if r != tag]
        return {"tier": tier, "effort": effort or None, "candidates": cands, "start": tag}

    def claude_start(self, tag):
        """The Claude rung on LOOPSTER_LADDER where TAG starts for the 4.7 rung policy (S022): the first Claude
        candidate of its tier, else the default map's start of that tier; None when neither is on the ladder."""
        try:
            r = self.resolve(tag)
        except TierError:
            return None
        for c in r["candidates"]:
            if common.rung_agent(c) == "claude" and c in self._ladder:
                return c
        d = DEFAULT_MAP[r["tier"]][0]
        if r["effort"]:
            d = common.join_rung("claude", d.split("-")[0], r["effort"])
        return d if d in self._ladder else None

    def as_dict(self):
        return {"tiers": {t: list(self.tiers[t]) for t in TIERS},
                "problems": [{"line": n, "problem": p} for n, p in self.problems],
                "ladders": {a: self.ladder(a) for a in self.agents()}}

    def agents(self):
        out = []
        for t in TIERS:
            for r in self.tiers[t]:
                a = common.rung_agent(r)
                if a not in out:
                    out.append(a)
        return out


def _check_candidate(item, conf, ladder):
    """'claude:opus-high' -> 'opus-high' (the 4.7 form); raises TierError with the reason."""
    ag = _agents()
    try:
        agent, model, effort = ag.parse_rung(item, conf)
    except ag.AgentError as e:
        raise TierError(str(e))
    if effort in FORBIDDEN_EFFORTS or model.endswith(tuple("-" + e for e in FORBIDDEN_EFFORTS)):
        raise TierError(f"{item}: effort max/ultra is never used")
    if effort and effort not in SCALE:
        raise TierError(f"{item}: effort {effort!r} is not one of {' '.join(SCALE)}")
    rung = common.join_rung(agent, model, effort)
    if agent == "claude" and rung not in ladder:
        raise TierError(f"{item}: a Claude candidate that is not on LOOPSTER_LADDER")
    return rung


def parse(text, agent_conf=None, ladder=None):
    """tiers.conf TEXT -> (tiers, problems): the default map with the file's valid lines over it."""
    ladder = list(ladder) if ladder is not None else list(DEFAULT_LADDER)
    conf = agent_conf if agent_conf is not None else _agents().load_conf()
    tiers = {t: list(DEFAULT_MAP[t]) for t in TIERS}
    problems = []
    for n, raw in enumerate((text or "").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = LINE_RE.match(line)
        if not m:
            problems.append((n, "expected <tier> = <candidate> …"))
            continue
        tier, items = m.group(1), re.sub(r"\s+#.*$", "", m.group(2)).split()
        if tier not in TIERS:
            problems.append((n, f"unknown tier {tier!r} (t1 … t6)"))
            continue
        if not 1 <= len(items) <= 6:
            problems.append((n, f"{tier}: 1 to 6 candidates"))
            continue
        good = []
        for it in items:
            try:
                r = _check_candidate(it, conf, ladder)
            except TierError as e:
                problems.append((n, str(e)))
                continue
            if r not in good:
                good.append(r)
        if good:
            tiers[tier] = good
        else:
            problems.append((n, f"{tier}: no valid candidate; the default {' '.join(DEFAULT_MAP[tier])} stays"))
    return tiers, problems


def load(loop_dir, agent_conf=None, ladder=None):
    """The tier map of the platform whose loop folder is LOOPSTER_DIR (None = the built-in map)."""
    ladder = list(ladder) if ladder is not None else _ladder_of(loop_dir)
    conf = agent_conf if agent_conf is not None else _agents().load_conf()
    text = ""
    if loop_dir:
        try:
            with open(os.path.join(loop_dir, FILE), encoding="utf-8") as f:
                text = f.read()
        except OSError:
            text = ""
    tiers, problems = parse(text, conf, ladder)
    return TierMap(tiers, problems, ladder, conf)


def tier_of_record(rec, tmap=None):
    """The tier of metrics line REC: its own `tier`, else the alias tier of its rung (default map)."""
    if rec.get("tier") in TIERS:
        return rec["tier"]
    rung = rec.get("rung")
    if not rung:
        return None
    try:
        return (tmap or _default_map()).tier_of(str(rung))
    except Exception:  # noqa: BLE001 - never fail a reader on an odd line
        return None


_DEFAULT = []


def _ladder_default(loop_dir):
    """LOOPSTER_DEFAULT_RUNG of the platform (a tier value resolved to its start), else opus-medium."""
    try:
        sys.path.insert(0, os.path.dirname(HERE))
        import controls
        v = controls.effective(loop_dir)["LOOPSTER_DEFAULT_RUNG"][0]
    except Exception:  # noqa: BLE001
        v = "opus-medium"
    return v


def _default_map():
    if not _DEFAULT:
        _DEFAULT.append(TierMap({t: list(DEFAULT_MAP[t]) for t in TIERS}, [], DEFAULT_LADDER, {}))
    return _DEFAULT[0]


# ---- § 21.4: escalation, fallback and the step keys (S022) ------------------------------------------------

def is_local(agent, conf):
    """True when AGENT never leaves this machine (§ 20.1 provider `local`, or a qwen-type section whose base_url
    host is localhost, 127.0.0.1 or ::1)."""
    import attempts
    if attempts.provider_of(agent, conf) == "local":
        return True
    sec = (conf or {}).get(agent) or {}
    url = str(sec.get("base_url") or "")
    if url and (sec.get("type") or agent) == "qwen":
        from urllib.parse import urlsplit
        try:
            host = urlsplit(url).hostname or ""
        except ValueError:
            host = ""
        return host in LOCAL_HOSTS
    return False


def keys_of(tag):
    """The step keys of a parsed tag: {vendors, local_only, caps}, absent keys left out."""
    tag = tag or {}
    return {k: tag[k] for k in ("vendors", "local_only", "caps") if tag.get(k)}


def keys_text(keys):
    parts = []
    if keys.get("vendors"):
        parts.append("vendors:" + ",".join(keys["vendors"]))
    if keys.get("local_only"):
        parts.append("local-only")
    if keys.get("caps"):
        parts.append("caps:" + ",".join(keys["caps"]))
    return " ".join(parts) or "no step keys"


class Chooser:
    """The step keys and the usable-now check of one decision. USABLE(rung) -> '' or why it cannot run now."""

    def __init__(self, tmap, keys, usable=None):
        self.m, self.keys = tmap, keys
        self._usable, self._seen = usable or (lambda r: ""), {}

    def refused(self, rung):
        """'' when the keys allow RUNG, else the key that refuses it (vendors, local-only, caps)."""
        agent, k = common.rung_agent(rung), self.keys
        if k.get("vendors") and agent not in k["vendors"]:
            return "vendors"
        if k.get("local_only") and not is_local(agent, self.m.conf):
            return "local-only"
        if k.get("caps"):
            ag = _agents()
            try:
                have = set(ag.get(agent, self.m.conf).caps)
            except ag.AgentError:
                return "caps"
            if not set(k["caps"]) <= have:
                return "caps"
        return ""

    def unusable(self, rung):
        if rung not in self._seen:
            self._seen[rung] = self._usable(rung)
        return self._seen[rung]

    def ok(self, rung):
        return not self.refused(rung) and not self.unusable(rung)

    def why_not(self, rung):
        k = self.refused(rung)
        return f"not allowed: {k}" if k else f"unavailable: {self.unusable(rung)}"


def _next_on(lad, rung):
    if rung in lad and lad.index(rung) + 1 < len(lad):
        return lad[lad.index(rung) + 1]
    return rung


def choose(tmap, tag, why="start", planned=None, last=None, counted=0, diagnosed=False, policy=DEFAULT_POLICY,
           failed=(), first_agent=None, usable=None, escalate=True):
    """Where the step's attempt runs (§ 21.4). TAG = the parsed step tag (common.parse_tag; None = no tag);
    PLANNED = the 4.7 rung choice (it carries the floor, ceiling, trial and escalation size for Claude); LAST = the
    last counted attempt's rung; FAILED = rungs this step failed on; FIRST_AGENT = its first attempt's agent.
    -> {rung, tier, switch, from} | {defer: <keys>, tier} | {wait: <why>} (limit: no other vendor can take it).
    WHY trial (§ 21.5): the tier's next allowed, usable candidate of another vendor than the step's start, or {}.
    Claude's climb stays the 4.7 policy's: a Claude candidate is never chosen by tier order above PLANNED."""
    tag = tag or {}
    keys = keys_of(tag)
    ch = Chooser(tmap, keys, usable)
    is_tier = bool(tag.get("tier"))
    res = tmap.resolve(tag.get("tier") or tag.get("rung") or planned)
    tier, own = res["tier"], res["candidates"]
    policy = policy if policy in POLICIES else DEFAULT_POLICY

    def pool(t0, first=None, above=False):
        out = []
        for t in TIERS[TIERS.index(t0) + (1 if above else 0):]:
            for r in (first if (t == t0 and first and not above) else tmap.tiers[t]):
                if r not in out:
                    out.append(r)
        return out

    def tier_here(r):
        return tier if r in own else tmap.tier_of(r)

    def done(r, sw="", frm=""):
        out = {"rung": r, "tier": tier_here(r), "switch": sw, "from": frm if sw else ""}
        return out

    if why == "trial":                       # § 21.5: LOOPSTER_RUNG_TRIAL_VENDORS=1, the shifted arm's candidate
        if policy == "pinned":
            return {}
        start = planned if planned and (not is_tier or common.rung_agent(own[0]) == "claude") else own[0]
        a, i = common.rung_agent(start), (own.index(start) + 1 if start in own else 0)
        for r in own[i:] + own[:i]:
            if common.rung_agent(r) != a and ch.ok(r):
                return done(r, "rung trial", start)
        return {}
    fits = [r for r in pool(tier, own) if not ch.refused(r)]
    if not fits:
        return {"defer": keys_text(keys), "tier": tier}
    claude_planned = bool(planned) and common.rung_agent(planned) == "claude"
    base = planned if planned and (not is_tier or common.rung_agent(own[0]) == "claude") else own[0]
    if why == "limit":
        if policy == "pinned":
            return {"wait": "pinned"}
        cur = planned or base
        a = common.rung_agent(cur)
        row = own if tier_here(cur) == tier else tmap.tiers[tier_here(cur)]
        later = row[row.index(cur) + 1:] if cur in row else row
        for r in later:
            if common.rung_agent(r) != a and ch.ok(r):
                return done(r, "usage limit", cur)
        return {"wait": f"no other allowed vendor at {tier_here(cur)}"}
    if counted <= 0 or why in ("start", "unavailable") or not escalate or not last:
        if ch.ok(base):
            return done(base)
        for r in pool(tier, own):
            if r != base and ch.ok(r):
                return done(r, ch.why_not(base), base)
        # candidates fit but none is usable now: the first fitting one runs into 4.7's own unavailability handling
        return done(fits[0], ch.why_not(base) if fits[0] != base else "", base)
    a = common.rung_agent(last)
    if diagnosed:
        if planned and ch.ok(planned):
            return done(planned)
        for r in reversed(pool("t1")):
            if ch.ok(r):
                return done(r, ch.why_not(planned or last), planned or last)
        return done(fits[-1])
    if policy == "pinned":
        a0 = first_agent or a
        if a0 == "claude" and claude_planned:
            return done(planned)
        return done(_next_on(tmap.ladder(a0), last))
    if policy == "switch-first":
        row = own if tier_here(last) == tier else tmap.tiers[tier_here(last)]
        for r in row:
            if common.rung_agent(r) != a and r not in failed and ch.ok(r):
                return done(r, "retry, switch-first", last)
    up = planned if a == "claude" and claude_planned else _next_on(tmap.ladder(a), last)
    if up != last and ch.ok(up):
        return done(up)
    for r in pool(tier_here(last), above=True):
        if a == "claude" and common.rung_agent(r) == "claude":
            continue                         # Claude climbs only by the 4.7 policy (ceiling, escalation size)
        if ch.ok(r):
            return done(r, f"top of {a}" if up == last else ch.why_not(up), last)
    return done(last)


def _step_attempts(loop_dir, program, step):
    """(failed rungs, first agent) of STEP's attempts in loopster/metrics.jsonl (program PROGRAM when given)."""
    import json
    failed, first = [], None
    try:
        with open(os.path.join(loop_dir, "metrics.jsonl"), encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("step") != step or r.get("kind", "attempt") != "attempt" or not r.get("rung"):
                    continue
                if program and r.get("program") not in (None, program):
                    continue
                if first is None:
                    first = common.rung_agent(r["rung"])
                if r.get("outcome") not in NOT_FAILED and r["rung"] not in failed:
                    failed.append(r["rung"])
    except OSError:
        pass
    return failed, first


def usable_check(loop_dir, conf, sandbox="off", limited=(), now=None):
    """USABLE(rung) for choose(): '' or why the candidate cannot run now (§ 21.3 "Usable now")."""
    import time
    now = time.time() if now is None else now

    def f(rung):
        agent = common.rung_agent(rung)
        if agent in limited:
            return "usage limit"
        if agent == "claude":
            return ""
        if (sandbox or "off") != "off":
            return f"LOOPSTER_SANDBOX={sandbox} runs only Claude"
        try:
            with open(os.path.join(loop_dir, ".state", "agents", f"{agent}.limit"), encoding="utf-8") as fh:
                if int(fh.read().split()[0]) > now:
                    return "usage limit"
        except (OSError, ValueError, IndexError):
            pass
        ag = _agents()
        try:
            c = ag.get(agent, conf).check()
        except ag.AgentError as e:
            return str(e)
        if not c.get("installed") or c.get("reason"):
            return c.get("reason") or f"{agent} not installed"
        return ""
    return f


def _step_tag(loop_dir, step):
    with open(os.path.join(loop_dir, "TASKS.md"), encoding="utf-8") as f:
        s = common.find_step(common.parse_tasks(f.read()), step)
    if s is None:
        raise TierError(f"step {step} not found in TASKS.md")
    return s.tag or {}


def main(argv=None):
    common.utf8_stdio()
    p = argparse.ArgumentParser(prog="tiers.py", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("show", "check", "resolve"):
        s = sub.add_parser(name)
        s.add_argument("--loop", default="loopster")
        s.add_argument("--json", action="store_true")
        if name == "resolve":
            s.add_argument("tag")
    n = sub.add_parser("next")
    n.add_argument("--loop", default="loopster")
    n.add_argument("--step", required=True)
    n.add_argument("--why", default="start", choices=("start", "retry", "limit", "unavailable", "trial"))
    n.add_argument("--program", default="")
    n.add_argument("--planned", default="")
    n.add_argument("--last", default="")
    n.add_argument("--counted", type=int, default=0)
    n.add_argument("--diagnosed", default="0")
    n.add_argument("--escalate", default="1")
    n.add_argument("--policy", default=os.environ.get("LOOPSTER_VENDOR_POLICY") or DEFAULT_POLICY)
    n.add_argument("--limited", default="")
    n.add_argument("--sandbox", default=os.environ.get("LOOPSTER_SANDBOX") or "off")
    c = sub.add_parser("can-run")
    c.add_argument("step")
    c.add_argument("--loop", default="loopster")
    a = p.parse_args(argv)
    m = load(a.loop)
    if a.cmd in ("next", "can-run"):
        try:
            tag = _step_tag(a.loop, a.step)
            if a.cmd == "can-run":
                r = choose(m, tag, "start", planned=None if (tag.get("tier") or tag.get("rung")) else
                           _ladder_default(a.loop))
                print(f"defer={r['defer']}" if "defer" in r else f"fits={r['rung']}")
                return 1 if "defer" in r else 0
            failed, first = _step_attempts(a.loop, a.program, a.step)
            last = a.last if a.last not in ("", "-") else ""
            r = choose(m, tag, a.why, planned=a.planned or None, last=last or None, counted=a.counted,
                       diagnosed=a.diagnosed == "1", policy=a.policy, failed=failed, first_agent=first,
                       escalate=a.escalate == "1",
                       usable=usable_check(a.loop, m.conf, a.sandbox, [x for x in a.limited.split(",") if x]))
        except (TierError, OSError) as e:
            print(f"error={str(e).replace(chr(10), ' ')}")
            return 2
        if not r:
            return 0                         # --why trial: no candidate of another vendor (the 4.7 shift runs)
        if "defer" in r:
            print(f"defer={r['defer']}\ntier={r['tier']}")
        elif "wait" in r:
            print(f"wait={r['wait']}")
        else:
            print(f"agent={common.rung_agent(r['rung'])}\nrung={r['rung']}\ntier={r['tier']}")
            if r["switch"]:
                print(f"switch={r['switch']}\nfrom={r['from']}")
        return 0
    if a.cmd == "show":
        lines = [f"{t} = {' '.join(m.tiers[t])}" for t in TIERS]
        lines += [f"problem: line {n}: {msg}" for n, msg in m.problems]
        common.emit(m.as_dict(), a.json, "\n".join(lines))
        return 0
    if a.cmd == "check":
        rows = [{"line": n, "problem": msg} for n, msg in m.problems]
        common.emit({"ok": not rows, "problems": rows}, a.json,
                    "\n".join(f"FAIL tiers.conf line {n}: {msg}" for n, msg in m.problems) or "tiers.conf: ok")
        return 1 if rows else 0
    try:
        r = m.resolve(a.tag)
    except TierError as e:
        common.emit({"error": str(e)}, a.json, f"error: {e}")
        return 2
    r = dict(r, claude=m.claude_start(a.tag) or "")
    common.emit(r, a.json, f"tier={r['tier']}\neffort={r['effort'] or ''}\nstart={r['start']}\n"
                           f"candidates={' '.join(r['candidates'])}\nclaude={r['claude']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
