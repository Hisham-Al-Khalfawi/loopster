"""Templates library (FEATURES § 8.4): ready-made steps files with {{PLACEHOLDERS}}.

    python3 <kit>/engine/templates.py list [--json]
    python3 <kit>/engine/templates.py show <name> [--json]
    python3 <kit>/engine/templates.py new [--template <name>] [--set KEY=VALUE]… [--out <file>] [--force]
                                          [--queue [--slug <slug>] [--repo <path>] [--no-start]]
    python3 <kit>/engine/templates.py check [<name>…]

`loopster new` and `loopster templates` call this. Templates live in `<kit>/templates/` (`<name>.md` and
`index.json`); LOOPSTER_TEMPLATES_DIR overrides the folder (tests). `new` fills every placeholder from --set or the
index default (an unfilled one is an error that lists them), runs the plan checker (errors exit 65, warnings
print) and writes the steps file to stdout or --out; --queue hands it to the repository's `loopster/new_program.sh`
(`new_program.ps1` on Windows). `check` fills each template with its sample values and runs the plan checker.
Exit 0 ok, 2 usage (unknown template, unfilled or unknown placeholder), 65 plan checker errors.
Python 3 standard library only."""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import plan_lint  # noqa: E402

PH_RE = re.compile(r"\{\{([A-Z][A-Z0-9_]*)\}\}")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")
USAGE, LINT_ERRORS = 2, 65


class TemplateError(Exception):
    def __init__(self, msg, code=USAGE):
        super().__init__(msg)
        self.code = code


def templates_dir():
    env = os.environ.get("LOOPSTER_TEMPLATES_DIR")
    return Path(env) if env else Path(_HERE).parent / "templates"


def load_index(tdir=None):
    tdir = Path(tdir or templates_dir())
    p = tdir / "index.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise TemplateError(f"cannot read the templates index {p}: {e}", 1)
    return data.get("templates", [])


def find(name, tdir=None):
    """(index entry, template text)."""
    tdir = Path(tdir or templates_dir())
    if not NAME_RE.match(name or ""):
        raise TemplateError(f"bad template name: {name!r}")
    idx = load_index(tdir)
    entry = next((t for t in idx if t.get("name") == name), None)
    if entry is None:
        raise TemplateError(f"no template '{name}' (have: {', '.join(t['name'] for t in idx)})")
    try:
        text = (tdir / f"{name}.md").read_text(encoding="utf-8")
    except OSError as e:
        raise TemplateError(f"template '{name}' is listed but its file is missing: {e}", 1)
    return entry, text


def placeholders(text):
    """Placeholder names in order of first use."""
    out = []
    for m in PH_RE.finditer(text):
        if m.group(1) not in out:
            out.append(m.group(1))
    return out


def fill(text, entry, values):
    """TEXT with every placeholder replaced; VALUES (from --set) win over the index defaults."""
    known = {p["name"]: p for p in entry.get("placeholders", [])}
    used = placeholders(text)
    unknown = sorted(k for k in values if k not in used)
    if unknown:
        raise TemplateError(f"unknown placeholder(s) for '{entry['name']}': {', '.join(unknown)} "
                            f"(this template uses: {', '.join(used)})")
    vals = {}
    for k in used:
        if k in values:
            vals[k] = values[k]
        elif known.get(k, {}).get("default") is not None:
            vals[k] = known[k]["default"]
    if "TITLE" in used and "TITLE" not in vals and vals.get("GOAL"):
        vals["TITLE"] = vals["GOAL"].strip().rstrip(".")[:60]
    missing = [k for k in used if k not in vals]
    if missing:
        lines = [f"unfilled placeholder(s) for '{entry['name']}': {', '.join(missing)}"]
        for k in missing:
            lines.append(f"  --set {k}=…   {known.get(k, {}).get('description', '')}".rstrip())
        raise TemplateError("\n".join(lines))
    for k, v in vals.items():
        if "\n" in v or "\r" in v:
            raise TemplateError(f"{k}: a value must be one line")
        if "{{" in v:
            raise TemplateError(f"{k}: a value must not contain '{{{{'")
    return PH_RE.sub(lambda m: vals[m.group(1)], text)


def samples(entry, text):
    """Sample values: the default, else the placeholder's `example`, else a plain word."""
    known = {p["name"]: p for p in entry.get("placeholders", [])}
    out = {}
    for k in placeholders(text):
        p = known.get(k, {})
        out[k] = p.get("default") if p.get("default") is not None else p.get("example", f"sample {k.lower()}")
    return out


def parse_sets(pairs):
    vals = {}
    for s in pairs:
        k, sep, v = s.partition("=")
        if not sep or not re.match(r"^[A-Z][A-Z0-9_]*$", k):
            raise TemplateError(f"--set wants KEY=VALUE with an UPPER_CASE key, got {s!r}")
        vals[k] = v
    return vals


def lint_text(text):
    return plan_lint.lint(text)


def report(result, out=None):
    out = out or sys.stderr
    for it in result["errors"]:
        print(f"plan_lint: error {it['id']} {it['step'] or '-'}: {it['msg']}", file=out)
    for it in result["warnings"]:
        print(f"plan_lint: warning {it['id']} {it['step'] or '-'}: {it['msg']}", file=out)


def slugify(s):
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40].strip("-")
    return s if SLUG_RE.match(s) else ""


def git_top(path):
    try:
        r = subprocess.run(["git", "-C", str(path), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    except OSError:
        return None
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def queue(text, slug, repo, no_start):
    top = git_top(repo or os.getcwd())
    if top is None:
        raise TemplateError("--queue: not inside a git repository (pass --repo <path>)")
    loop = Path(top) / "loopster"
    if os.name == "nt":
        script = loop / "new_program.ps1"
        cmd = ["pwsh", "-NoProfile", "-File", str(script)]
    else:
        script = loop / "new_program.sh"
        cmd = ["bash", str(script)]
    if not script.is_file():
        raise TemplateError(f"--queue: {top} has no Loopster (install it with: loopster init {top})", 1)
    fd, tmp = tempfile.mkstemp(prefix="loop-template-", suffix=".md")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        cmd += [slug, tmp] + (["--no-start"] if no_start else [])
        return subprocess.run(cmd, cwd=top).returncode
    finally:
        os.unlink(tmp)


# --- subcommands -----------------------------------------------------------------------------------------
def cmd_list(a):
    idx = load_index()
    if a.json:
        print(json.dumps(idx, indent=2))
        return 0
    w = max((len(t["name"]) for t in idx), default=4)
    for t in idx:
        print(f"{t['name']:<{w}}  {t.get('steps', '?'):>2} steps  {t.get('title', '')}: {t.get('description', '')}")
    print("\nUse: loopster templates show <name>   ·   loopster new --template <name> --set GOAL=\"…\"")
    return 0


def cmd_show(a):
    entry, text = find(a.name)
    if a.json:
        print(json.dumps(dict(entry, text=text), indent=2))
        return 0
    print(f"# {entry['name']}: {entry.get('title', '')}\n# {entry.get('description', '')}\n# placeholders:")
    for p in entry.get("placeholders", []):
        d = f" (default: {p['default']})" if p.get("default") is not None else \
            " (optional)" if p["name"] == "TITLE" else " (required)"
        print(f"#   {p['name']}{d}: {p.get('description', '')}")
    print()
    sys.stdout.write(text)
    return 0


def cmd_new(a):
    entry, text = find(a.template)
    filled = fill(text, entry, parse_sets(a.set))
    result = lint_text(filled)
    report(result)
    if result["errors"]:
        print(f"templates: the plan checker found {len(result['errors'])} error(s); nothing written", file=sys.stderr)
        return LINT_ERRORS
    if a.out:
        out = Path(a.out)
        if out.exists() and not a.force:
            raise TemplateError(f"{out} exists (pass --force to overwrite)")
        out.write_bytes(filled.encode("utf-8"))
        print(f"wrote {out} ({len(plan_lint.common.parse_tasks(filled))} steps)", file=sys.stderr)
    elif not a.queue:
        sys.stdout.write(filled)
    if a.queue:
        vals = parse_sets(a.set)
        slug = a.slug or slugify(vals.get("GOAL", "")) or f"{a.template}-{datetime.date.today():%Y%m%d}"
        if not SLUG_RE.match(slug):
            raise TemplateError(f"--slug must be kebab-case (a-z, 0-9, -), got {slug!r}")
        return queue(filled, slug, a.repo, a.no_start)
    return 0


def cmd_check(a):
    idx = load_index()
    names = a.names or [t["name"] for t in idx]
    bad = 0
    for n in names:
        entry, text = find(n)
        result = lint_text(fill(text, entry, samples(entry, text)))
        report(result, sys.stdout)
        print(f"{n}: {len(result['errors'])} errors, {len(result['warnings'])} warnings")
        bad += bool(result["errors"])
    return LINT_ERRORS if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="loopster templates", description="Templates library (FEATURES § 8.4).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list", help="list the templates")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("show", help="print one template and its placeholders")
    p.add_argument("name")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("new", help="write a steps file from a template")
    p.add_argument("--template", default="feature")
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    p.add_argument("--out")
    p.add_argument("--force", action="store_true")
    p.add_argument("--queue", action="store_true", help="hand the file to loopster/new_program")
    p.add_argument("--slug")
    p.add_argument("--repo")
    p.add_argument("--no-start", action="store_true")
    p = sub.add_parser("check", help="fill each template with sample values and run the plan checker")
    p.add_argument("names", nargs="*")
    a = ap.parse_args(argv)
    try:
        return {"list": cmd_list, "show": cmd_show, "new": cmd_new, "check": cmd_check}[a.cmd](a)
    except TemplateError as e:
        print(f"templates: {e}", file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
