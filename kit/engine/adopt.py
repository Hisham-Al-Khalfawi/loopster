"""Adopting older projects (FEATURES § 22; kit 4.10): what the runner does at a program start for a project or a
program that has no knowledge files or no brief.

    python3 -B loopster/engine/adopt.py plan       --repo <r> [--program-file <f>] [--json]
    python3 -B loopster/engine/adopt.py brief-step <slug> --repo <r> [--insert <program file>] [--json]
    python3 -B loopster/engine/adopt.py knowledge-program --repo <r> --out <file> [--json]

`plan` says whether the knowledge rule (§ 22.2) and the brief rule (§ 22.3) apply to the program about to start (the
file given, else the first queued program). `brief-step` prints the `S000b` step line (§ 22.3) and, with `--insert`,
writes it into a queued program file. `knowledge-program` renders the bootstrap program `knowledge-files` from the
template `adopt-knowledge.md` (§ 22.2) into the `--out` file. This module never writes `loopster/TASKS.md`, `loopster/PROGRESS.md`, the
knowledge files or briefs; settings are read through the controls layers (§ 22.4).

Exit codes (§ 0.2): 0 the answer / done, 2 usage error, 3 refused (not a Loopster project, an unreadable program file
or one without a `<!-- program: … -->` line, an invalid slug, a file without an open step, `loopster/TASKS.md`),
4 internal error."""
import argparse
import json
import math
import os
import re
import statistics
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common  # noqa: E402

BOOTSTRAP_SLUG = "knowledge-files"
KNOWLEDGE_FILES = ("map.md", "facts.md", "contracts.md")
CALIBRATE_MIN = 5
DEFAULT_EST, DEFAULT_TOK = "15m", "5M"
SETTINGS = (("LOOPSTER_ADOPT", "on"), ("LOOPSTER_ADOPT_BRIEF_MIN", "10"), ("LOOPSTER_ADOPT_TIER", "t5"),
            ("LOOPSTER_KNOWLEDGE", "1"), ("LOOPSTER_BRIEF", "1"))
KNOWLEDGE_TOPIC_RE = re.compile(r"^## (T[0-9]+[a-z0-9]*\s*[—:-]\s*)?Knowledge files(\s*\(.*\))?\s*$", re.I)
OPEN_RE = re.compile(r"^- \[ \] \*\*(S[0-9a-z]+)\*\*")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*\Z")
TIER_RE = re.compile(r"^t[1-6](?:-(none|low|medium|high|xhigh))?\Z")
BRIEF_LINE_RE = re.compile(r"^Brief:")
TEMPLATE = "adopt-knowledge.md"
STEP_TEXT = (
    "Brief for this program (Loopster adoption: it was started without a brief). Read the sources once: "
    "`loopster/RULES.md`; `CLAUDE.md` and `.claude/CLAUDE.md` when present; the `loopster` block of the user CLAUDE.md "
    "(`~/.claude/CLAUDE.md`); every file the header's `Spec / plan:` line names; and, when `loopster/knowledge/` exists, "
    "the knowledge sections of the files the steps name (`grep -n '{{#k-' loopster/knowledge/*.md`). Run "
    "`python3 -B loopster/engine/brief.py skeleton loopster/TASKS.md --out loopster/briefs/{slug}.md` and fill it: "
    "`## Shared` (owner decisions and rules copied verbatim, commands, safety and privacy); one `## Topic` section per "
    "topic (the exact file map, functions checked with `grep -n`, or `- knowledge: <file>#<anchor>` pointers where the "
    "knowledge covers a file; spec pointers; pitfalls); `## Not applicable` (every rule item left out, with its reason); "
    "no `TODO` and no secret values left. Run `python3 -B loopster/engine/brief.py check loopster/briefs/{slug}.md "
    "--steps loopster/TASKS.md` until it exits 0, then `python3 -B loopster/engine/brief.py stamp "
    "loopster/briefs/{slug}.md`. Add the line `` Brief: `loopster/briefs/{slug}.md` (compiled view; loopster/RULES.md, "
    "CLAUDE.md and the spec stay the source of truth) `` to the header of `loopster/TASKS.md`, directly after the "
    "`Spec / plan:` line (else after the `# ` title line): the only header change. Commit the brief with the step. "
    "Files: `loopster/briefs/{slug}.md`, `loopster/TASKS.md` header. Verify: `python3 -B loopster/engine/brief.py check "
    "loopster/briefs/{slug}.md --steps loopster/TASKS.md` exits 0; `grep -n '^Brief: ' loopster/TASKS.md` prints one "
    "line.")


# ---------------------------------------------------------------------------------------------- pure functions

def _lines(text):
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def open_steps(text):
    """The program's unchecked step lines (`- [ ]`, as `unchecked_in` counts them)."""
    return sum(1 for ln in _lines(text) if ln.startswith("- [ ]"))


def has_knowledge_topic(text):
    """True when a `## ` heading of TEXT is a Knowledge files topic (§ 22 words)."""
    return any(KNOWLEDGE_TOPIC_RE.match(ln) for ln in _lines(text))


def header_lines(text):
    out = []
    for ln in _lines(text):
        if ln.startswith("## "):
            break
        out.append(ln)
    return out


def has_brief_line(text):
    return any(BRIEF_LINE_RE.match(ln) for ln in header_lines(text))


def has_step(text, sid):
    return any((m := common.STEP_LINE_RE.match(ln)) and m.group(2) == sid for ln in _lines(text))


def knowledge_decision(adopt, knowledge, missing, own_topic, slug, ran_before, mappable):
    """(needed, reason) of the knowledge rule (§ 22.2), conditions in order. SLUG None = no program."""
    if adopt != "on":
        return False, "adopt-off"
    if knowledge == "0":
        return False, "knowledge-off"
    if not missing:
        return False, "present"
    if own_topic:
        return False, "own-topic"
    if slug == BOOTSTRAP_SLUG:
        return False, "bootstrap"
    if ran_before:
        return False, "ran-before"
    if not mappable:
        return False, "nothing-to-map"
    return True, "missing"


def brief_decision(adopt, brief, has_program, knowledge_first, brief_line, brief_file, queued_brief, own_topic,
                   has_s000b, n_open, minimum):
    """(needed, reason) of the brief rule (§ 22.3), conditions in order."""
    if adopt != "on":
        return False, "adopt-off"
    if brief == "0":
        return False, "brief-off"
    if not has_program:
        return False, "no-program"
    if knowledge_first:
        return False, "knowledge-first"
    if brief_line:
        return False, "brief-line"
    if brief_file:
        return False, "brief-file"
    if queued_brief:
        return False, "queued-brief"
    if own_topic:
        return False, "own-topic"
    if has_s000b:
        return False, "has-s000b"
    if n_open < minimum:
        return False, "below-min"
    return True, "open-steps"


def tag_key(tier):
    """`tier:<v>` for a tier or `t<n>-<effort>`, else `rung:<v>` (§ 22.3)."""
    return ("tier:" if TIER_RE.match(tier) else "rung:") + tier


def brief_step_line(slug, tier, est=DEFAULT_EST, tok=DEFAULT_TOK):
    return f"- [ ] **S000b** {{{tag_key(tier)} est:{est} tok:{tok}}} " + STEP_TEXT.format(slug=slug)


def insert_brief_step(text, line):
    """TEXT with LINE inserted before the first open step that is not S000 or S000r; the file's own line ends kept.
    Unchanged when TEXT has S000b in any state. ValueError when there is no open step."""
    if has_step(text, "S000b"):
        return text
    nl = "\r\n" if "\r\n" in text else "\n"
    parts = text.split(nl)
    for i, ln in enumerate(parts):
        m = OPEN_RE.match(ln.rstrip("\r"))
        if m and m.group(1) not in ("S000", "S000r"):
            return nl.join(parts[:i] + [line] + parts[i:])
    raise ValueError("no open step to put S000b before")


def _fmt_tok(tokens):
    m = round(tokens / 1e6, 1)
    if m <= 0:
        m = 0.1
    return (f"{m:.1f}".rstrip("0").rstrip(".")) + "M"


def calibrate(rows):
    """(est, tok, calibrated, samples) from metrics rows: the finished S000b steps (last attempt `done`), with at
    least CALIBRATE_MIN of them the median total secs (rounded up to minutes) and tokens (0.1M); else the default."""
    by = {}
    for r in rows or []:
        if not isinstance(r, dict) or r.get("kind") or r.get("step") != "S000b":
            continue
        key = (r.get("program"), r.get("_src"))
        by.setdefault(key, []).append(r)
    done = []
    for rs in by.values():
        rs = sorted(rs, key=lambda r: (r.get("attempt") or 0, r.get("ended") or 0))
        if rs[-1].get("outcome") == "done":
            secs = sum(r.get("secs") or 0 for r in rs if isinstance(r.get("secs"), (int, float)))
            toks = sum(r.get("tokens_total") or 0 for r in rs if isinstance(r.get("tokens_total"), (int, float)))
            done.append((secs, toks))
    if len(done) < CALIBRATE_MIN:
        return DEFAULT_EST, DEFAULT_TOK, False, len(done)
    est = max(1, math.ceil(statistics.median(s for s, _ in done) / 60.0))
    return f"{est}m", _fmt_tok(statistics.median(t for _, t in done)), True, len(done)


# ---------------------------------------------------------------------------------------------- project reads

def platform_dir(root):
    """<root>/loopster; a 4.x project that install has not moved yet still has <root>/loop."""
    new, old = Path(root) / "loopster", Path(root) / "loop"  # names: old
    return old if old.is_dir() and not new.is_dir() else new


def _conf_value(conf, key):
    try:
        text = conf.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    val = None
    for ln in _lines(text):
        m = re.match(r"^\s*(?:export\s+)?" + key + r"=(.*)$", ln)
        if m:
            val = m.group(1).strip().split(" #")[0].strip().strip("'\"")
    return val


def read_settings(loop_dir, environ=None):
    """The five settings adoption reads, through the controls layers (§ 22.4). A key the catalogue does not know yet
    (an older controls.py): models.conf, then the environment, then its default."""
    env = os.environ if environ is None else environ
    eff = {}
    try:
        sys.path.insert(0, os.path.dirname(HERE))
        import controls
        eff = controls.effective(str(loop_dir), environ)
    except Exception:  # noqa: BLE001 - no or partial controls layer: the fallbacks below
        eff = {}
    out = {}
    for key, default in SETTINGS:
        if key in eff:
            out[key] = str(eff[key][0])
            continue
        v = _conf_value(Path(loop_dir) / "models.conf", key)
        if v is None:
            v = env.get(key)
        out[key] = v if v not in (None, "") else default
    return out


def missing_knowledge(loop_dir):
    return [n for n in KNOWLEDGE_FILES if not (Path(loop_dir) / "knowledge" / n).is_file()]


def mappable(root):
    """Rule 6: the skeleton `knowledge.py skeleton` would write (in a temporary folder) has an entry besides Tree."""
    import knowledge
    with tempfile.TemporaryDirectory() as tmp:
        knowledge.skeleton(root, out_dir=tmp)
        text = (Path(tmp) / "map.md").read_text(encoding="utf-8")
    area = None
    for ln in _lines(text):
        if ln.startswith("## "):
            area = ln
        elif ln.startswith("### ") and area is not None and "{#k-tree}" not in area:
            return True
    return False


def ran_before(loop_dir):
    arch = Path(loop_dir) / "archive"
    return arch.is_dir() and any(p.is_dir() for p in arch.glob("*-" + BOOTSTRAP_SLUG))


def first_queued(loop_dir):
    q = Path(loop_dir) / "queue"
    files = sorted(p for p in q.glob("*.md") if p.is_file()) if q.is_dir() else []
    return files[0] if files else None


def metrics_rows(loop_dir):
    rows = []
    paths = [Path(loop_dir) / "metrics.jsonl"] + sorted((Path(loop_dir) / "archive").glob("*/metrics.jsonl"))
    for p in paths:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for ln in text.splitlines():
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if isinstance(r, dict):
                r["_src"] = str(p)
                rows.append(r)
    return rows


def _rel(root, path):
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return Path(path).as_posix()


def plan(root, program_file=None, environ=None):
    """The § 22.8 plan dict. _Refused for a program file that is unreadable or has no program line."""
    root = Path(root)
    ld = platform_dir(root)
    s = read_settings(ld, environ)
    pf = Path(program_file) if program_file else first_queued(ld)
    text = slug = None
    if pf is not None:
        try:
            text = pf.read_bytes().decode("utf-8", "replace")
        except OSError as e:
            raise _Refused(f"cannot read the program file {pf}: {e.strerror or e}")
        if not text or not common.PROGRAM_RE.match(_lines(text)[0]):
            raise _Refused(f"{pf} has no `<!-- program: … -->` first line")
        slug = common.program_slug(text)
    missing = missing_knowledge(ld)
    own = bool(text) and has_knowledge_topic(text)
    n_open = open_steps(text) if text is not None else None
    adopt = s["LOOPSTER_ADOPT"]
    kneed, kreason = knowledge_decision(adopt, s["LOOPSTER_KNOWLEDGE"], missing, own, slug,
                                        ran_before(ld) if missing else False, True)
    if kreason == "missing":
        kneed, kreason = knowledge_decision(adopt, s["LOOPSTER_KNOWLEDGE"], missing, own, slug, False, mappable(root))
    try:
        minimum = int(s["LOOPSTER_ADOPT_BRIEF_MIN"])
    except ValueError:
        minimum = 10
    has_prog = text is not None
    bneed, breason = brief_decision(
        adopt, s["LOOPSTER_BRIEF"], has_prog, kneed,
        has_prog and has_brief_line(text),
        has_prog and (ld / "briefs" / f"{slug}.md").is_file(),
        has_prog and (ld / "queue" / "briefs" / f"{slug}.md").is_file(),
        own, has_prog and has_step(text, "S000b"), n_open or 0, minimum)
    brief = {"needed": bneed, "reason": breason}
    if has_prog:
        brief.update({"open_steps": n_open, "min": minimum})
    return {"version": 1, "adopt": adopt, "program": slug, "file": _rel(root, pf) if pf is not None else None,
            "open_steps": n_open,
            "knowledge": {"needed": kneed, "reason": kreason, "missing": missing},
            "brief": brief, "settings": s}


def notice_lines(res):
    """The install and upgrade notice of § 22.7 for a plan() dict: [] when nothing applies (adoption off, or no
    rule would apply at the next program start). Only the lines that apply."""
    if res.get("adopt") != "on":
        return []
    k, b = res["knowledge"], res["brief"]
    body = []
    if k["needed"]:
        body.append("- knowledge files: missing " + ", ".join(k["missing"])
                    + f'; a generated program "{BOOTSTRAP_SLUG}" runs first')
    if b["needed"]:
        body.append(f"- brief: {res['program']} ({b['open_steps']} open steps) gets a first step S000b that writes "
                    "its brief")
    elif body and b["reason"] == "no-program" and res["settings"].get("LOOPSTER_BRIEF") != "0":
        try:
            minimum = int(res["settings"].get("LOOPSTER_ADOPT_BRIEF_MIN", "10"))
        except ValueError:
            minimum = 10
        body.append(f"- brief: a program of {minimum} or more open steps without a brief gets a first step S000b")
    if not body:
        return []
    return ([f"Adoption (Loopster 4.10, LOOPSTER_ADOPT={res['adopt']}): at the next program start"] + body
            + ["The active program is not changed. Details: loopster adopt plan. "
               "Turn it off: loopster controls set LOOPSTER_ADOPT off"])


def brief_step(root, slug, insert=None, environ=None):
    """The § 22.8 brief-step dict; with INSERT, writes the line into that queued file."""
    if not SLUG_RE.match(slug or ""):
        raise _Refused(f"not a valid program slug: {slug!r}")
    root = Path(root)
    ld = platform_dir(root)
    s = read_settings(ld, environ)
    tier = s["LOOPSTER_ADOPT_TIER"]
    est, tok, calibrated, samples = calibrate(metrics_rows(ld))
    line = brief_step_line(slug, tier, est, tok)
    out = {"step": "S000b", "line": line, "tag": tag_key(tier), "est": est, "tok": tok, "calibrated": calibrated,
           "samples": samples}
    if insert is not None:
        p = Path(insert)
        if p.resolve() == (ld / "TASKS.md").resolve():
            raise _Refused(f"{p}: never the active program file (insert into a queued program file)")
        try:
            data = p.read_bytes()
        except OSError as e:
            raise _Refused(f"cannot read {p}: {e.strerror or e}")
        text = data.decode("utf-8")
        try:
            new = insert_brief_step(text, line)
        except ValueError as e:
            raise _Refused(f"{p}: {e}")
        out["inserted"] = new != text
        if out["inserted"]:
            p.write_bytes(new.encode("utf-8"))
    return out


def template_paths():
    """Where the bootstrap template is looked for, first match wins: LOOPSTER_TEMPLATES_DIR; the kit source tree
    (`kit/templates/`, next to `kit/engine/`) or a `loopster/templates/` beside the installed engine; the kit home's
    `templates/` (setup.sh copies `kit/templates/` there, FEATURES § 22.2)."""
    dirs = []
    env = os.environ.get("LOOPSTER_TEMPLATES_DIR")
    if env:
        dirs.append(Path(env))
    dirs.append(Path(HERE).parent / "templates")
    try:
        import aliases
        dirs.append(aliases.kit_home() / "templates")
    except Exception:   # noqa: BLE001 — an engine copy without aliases.py: the first two places only
        pass
    return [d / TEMPLATE for d in dirs]


def kit_version():
    for p in (Path(HERE).parent / "KIT_VERSION", Path(HERE).parent.parent / "VERSION"):
        try:
            v = p.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if v:
            return v
    return "unknown"


def render_knowledge_program(template, missing, version, date):
    """Pure: the template with its three placeholders filled (§ 22.2)."""
    return (template.replace("{{MISSING}}", ", ".join(missing) or "none")
            .replace("{{KIT_VERSION}}", version).replace("{{DATE}}", date))


def knowledge_program(root, out, today=None):
    """The § 22.8 knowledge-program dict; writes the rendered bootstrap to OUT. _Refused when the template is missing."""
    import datetime
    ld = platform_dir(Path(root))
    for t in template_paths():
        if t.is_file():
            template = t.read_text(encoding="utf-8")
            break
    else:
        raise _Refused(f"the template {TEMPLATE} is missing (looked in: "
                       + ", ".join(str(t.parent) for t in template_paths()) + ")")
    missing = missing_knowledge(ld)
    date = today or datetime.date.today().isoformat()
    text = render_knowledge_program(template, missing, kit_version(), date)
    outp = Path(out)
    if outp.parent and not outp.parent.is_dir():
        outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(text, encoding="utf-8", newline="\n")
    return {"slug": BOOTSTRAP_SLUG, "file": _rel(root, outp), "steps": open_steps(text), "missing": missing}


# ---------------------------------------------------------------------------------------------- CLI

class _Usage(Exception):
    pass


class _Refused(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _Usage(message)


def _need_repo(repo):
    root = Path(repo)
    if not root.is_dir() or not platform_dir(root).is_dir():
        raise _Refused(f"{repo} is not a Loopster project (no loopster/ folder)")
    return root


def cmd_plan(a):
    root = _need_repo(a.repo)
    res = plan(root, a.program_file)
    if a.notice:
        lines = notice_lines(res)
        if lines:
            print("\n".join(lines))
        return common.OK
    k, b = res["knowledge"], res["brief"]
    text = (f"knowledge: {'needed' if k['needed'] else 'not needed'} ({k['reason']})\n"
            f"brief: {'needed' if b['needed'] else 'not needed'} ({b['reason']})")
    common.emit(res, a.json, text)
    return common.OK


def cmd_brief_step(a):
    if not SLUG_RE.match(a.slug or ""):
        raise _Refused(f"not a valid program slug: {a.slug!r}")
    root = _need_repo(a.repo)
    res = brief_step(root, a.slug, a.insert)
    common.emit(res, a.json, res["line"])
    return common.OK


def cmd_knowledge_program(a):
    root = _need_repo(a.repo)
    res = knowledge_program(root, a.out)
    common.emit(res, a.json, f"{res['file']}: {res['slug']}, {res['steps']} steps (missing: "
                + (", ".join(res["missing"]) or "none") + ")")
    return common.OK


def main(argv=None):
    p = _Parser(prog="adopt.py", description="Adopting older projects (FEATURES § 22).")
    sub = p.add_subparsers(dest="cmd")
    pl = sub.add_parser("plan", help="what adoption would do for the program about to start")
    pl.add_argument("--program-file")
    pl.add_argument("--notice", action="store_true", help="print the install and upgrade notice (§ 22.7) or nothing")
    bs = sub.add_parser("brief-step", help="the S000b step line; --insert writes it into a queued program file")
    bs.add_argument("slug")
    bs.add_argument("--insert")
    kp = sub.add_parser("knowledge-program", help="render the bootstrap program knowledge-files into --out")
    kp.add_argument("--out", required=True)
    for x in (pl, bs, kp):
        x.add_argument("--repo", default=".")
        x.add_argument("--json", action="store_true")
    try:
        a = p.parse_args(argv)
        if a.cmd is None:
            raise _Usage("subcommand: plan | brief-step | knowledge-program")
        return {"plan": cmd_plan, "brief-step": cmd_brief_step, "knowledge-program": cmd_knowledge_program}[a.cmd](a)
    except _Usage as e:
        sys.stderr.write(f"adopt.py: {e}\n")
        return common.USAGE
    except _Refused as e:
        sys.stderr.write(f"adopt.py: {e}\n")
        return common.REFUSED
    except Exception as e:   # noqa: BLE001 — § 0.2: a crash is exit 4, never a traceback
        sys.stderr.write(f"adopt.py: internal error: {e}\n")
        return common.INTERNAL


if __name__ == "__main__":
    common.utf8_stdio()
    sys.exit(main())
