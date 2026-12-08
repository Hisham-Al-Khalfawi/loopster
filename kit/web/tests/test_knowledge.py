"""Project knowledge files kit/engine/knowledge.py (FEATURES § 16.1, 16.2, 16.4, 16.5; S036): parsing (areas,
entries, anchors, the Sources: grammar), per-source fingerprints (outline, folder, CRLF), every check error on its
own, stale text/JSON/exit codes, stamp, section, skeleton, brief.py pointer checks and inlining, the CLI."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent
sys.path.insert(0, str(KIT / "engine"))
import brief  # noqa: E402
import knowledge  # noqa: E402

MOD_PY = """import os


def alpha(x):
    return x + 1


class Beta:
    def gamma(self):
        return 2
"""

RULES = """# Loop worker rules — demo

## General

- Work on the branch that is checked out and never push anything to any remote at all.
- Stage explicit paths only and never use git add with a dot or the all flag here.
- Do not reformat files you did not change and do not run any repo-wide formatter.
"""


def fp(text):
    return brief.fingerprint(text)[:12]


class Repo:
    """A temporary project with a module, a doc, a RULES file and knowledge files written by the test."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "src").mkdir()
        (self.root / "docs").mkdir()
        (self.root / "loopster" / "knowledge").mkdir(parents=True)
        self.write("src/mod.py", MOD_PY)
        self.write("src/other.py", "def one():\n    pass\n")
        self.write("docs/spec.md", "# Spec\n\n## Part A\n\nText A.\n\n## Part B\n\nText B.\n")
        self.write("loopster/RULES.md", RULES)

    def write(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="")
        return p

    def kn(self, name, text):
        return self.write(f"loopster/knowledge/{name}", text)

    def outline_fp(self, rel):
        return fp(knowledge.source_text(self.root, knowledge.Src(rel, "outline", "0" * 12)))

    def std(self):
        """map.md with two areas, facts.md and contracts.md with one entry each; all fresh."""
        mod = self.outline_fp("src/mod.py")
        whole = fp((self.root / "src/other.py").read_text())
        sec = fp(brief.part_text((self.root / "docs/spec.md").read_text(), 'section "## Part A"'))
        folder = fp("src/mod.py\nsrc/other.py")
        self.kn("map.md", f"""{knowledge.MARKER}
# Knowledge map: demo

Built: 2026-12-06 12:00 UTC · kit 4.2.0

## Tree {{#k-tree}}

### Folders {{#k-tree-folders}}

Sources: `src/` @{folder}

- `src/`: the code.

## Source {{#k-src}}

The modules.

### `src/mod.py` — the module {{#k-mod-py}}

Sources: `src/mod.py` outline @{mod}

- For: adds one. See [other](map.md#k-other-py).

### `src/other.py` — the other {{#k-other-py}}

Sources: `src/other.py` @{whole} · `docs/spec.md` section "## Part A" @{sec}

- For: one thing.
""")
        self.kn("facts.md", f"""{knowledge.MARKER}
# Knowledge facts: demo

## Stack {{#k-stack}}

### Languages {{#k-languages}}

Sources: `src/mod.py` outline @{mod}

- Python 3. Rules: [General](../RULES.md) and [the module](map.md#k-mod-py).
""")
        self.kn("contracts.md", f"""{knowledge.MARKER}
# Knowledge contracts: demo

## CLI {{#k-cli}}

### The `one` command {{#k-cli-one}}

Sources: `src/other.py` whole @{whole}

- Exit 0.
""")
        return self

    def load(self):
        return knowledge.load(self.root)

    def check(self):
        return knowledge.check(self.root, self.load())

    def cli(self, *args):
        p = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "knowledge.py"), *args, "--repo", str(self.root)],
                           capture_output=True, text=True)
        return p.returncode, p.stdout, p.stderr

    def close(self):
        self.tmp.cleanup()


class Base(unittest.TestCase):
    def setUp(self):
        self.r = Repo().std()

    def tearDown(self):
        self.r.close()

    def errors_with(self, part):
        return [e for e in self.r.check().errors if part in e]


class TestParse(Base):
    def test_areas_entries_anchors_sources(self):
        k = self.r.load()
        self.assertEqual(sorted(k.files), ["contracts.md", "facts.md", "map.md"])
        m = k.files["map.md"]
        self.assertEqual([a.anchor for a in m.areas], ["k-tree", "k-src"])
        self.assertEqual([e.anchor for e in m.areas[1].entries], ["k-mod-py", "k-other-py"])
        e = k.entry("k-other-py")
        self.assertEqual([(s.path, s.part) for s in e.sources], [("src/other.py", "whole"), ("docs/spec.md", 'section "## Part A"')])
        self.assertEqual(k.entry("k-tree-folders").sources[0].path, "src/")

    def test_source_grammar(self):
        ok = knowledge.parse_sources('`a.py` @0123456789ab · `b.md` section "## X · Y" @0123456789ab · `c/` @0123456789ab')
        self.assertEqual([(s.path, s.part) for s in ok], [("a.py", "whole"), ("b.md", 'section "## X · Y"'), ("c/", "whole")])
        for bad in ("`a.py` @0123", "a.py @0123456789ab", "`a.py` header @0123456789ab", "`a.py` @0123456789ab ·"):
            with self.assertRaises(ValueError, msg=bad):
                knowledge.parse_sources(bad)

    def test_clean_set_passes_check(self):
        r = self.r.check()
        self.assertEqual(r.errors, [])
        self.assertEqual(r.warnings, [])


class TestFingerprints(Base):
    def test_outline_ignores_body_edit_sees_new_function(self):
        before = self.r.outline_fp("src/mod.py")
        self.r.write("src/mod.py", MOD_PY.replace("return x + 1", "return x + 2  # edited"))
        self.assertEqual(self.r.outline_fp("src/mod.py"), before)
        self.r.write("src/mod.py", MOD_PY + "\n\ndef delta():\n    pass\n")
        self.assertNotEqual(self.r.outline_fp("src/mod.py"), before)

    def test_outline_per_language(self):
        cases = {"a.sh": ("run() {\n  echo hi\n}\nfunction other {\n :\n}\n", ["run() {"]),
                 "a.ps1": ("function Get-It {\n 1\n}\n$x = 1\n", ["function Get-It {"]),
                 "a.js": ("export async function go() {}\nconst f = (a) => a;\nlet n = 1;\nclass C {}\n",
                          ["export async function go() {}", "const f = (a) => a;", "class C {}"]),
                 "a.md": ("# T\n\n```\n# not\n```\n## S\n", ["# T", "## S"])}
        for name, (text, want) in cases.items():
            self.r.write(name, text)
            got = knowledge.source_text(self.r.root, knowledge.Src(name, "outline", "0" * 12))
            for w in want:
                self.assertIn(w, got, name)
            self.assertNotIn("# not", got)
        self.r.write("a.txt", "x\n")
        with self.assertRaises(ValueError):
            knowledge.source_text(self.r.root, knowledge.Src("a.txt", "outline", "0" * 12))

    def test_folder_sees_added_file_not_edit(self):
        src = knowledge.Src("src/", "whole", "0" * 12)
        before = knowledge.source_text(self.r.root, src)
        self.r.write("src/other.py", "def one():\n    return 5\n")
        self.assertEqual(knowledge.source_text(self.r.root, src), before)
        self.r.write("src/new.py", "x = 1\n")
        self.assertNotEqual(knowledge.source_text(self.r.root, src), before)

    def test_crlf_same_fingerprint(self):
        whole = knowledge.Src("src/other.py", "whole", "0" * 12)
        a = fp(knowledge.source_text(self.r.root, whole))
        self.r.write("src/other.py", "def one():\r\n    pass\r\n")
        self.assertEqual(fp(knowledge.source_text(self.r.root, whole)), a)


class TestCheck(Base):
    def edit(self, name, old, new):
        p = self.r.root / "loopster" / "knowledge" / name
        t = p.read_text(encoding="utf-8")
        self.assertIn(old, t)
        p.write_text(t.replace(old, new, 1), encoding="utf-8")

    def test_missing_marker(self):
        self.edit("facts.md", knowledge.MARKER + "\n", "")
        self.assertTrue(self.errors_with("facts.md: marker line missing"))

    def test_duplicate_anchor_across_files(self):
        self.edit("contracts.md", "{#k-cli-one}", "{#k-mod-py}")
        self.assertTrue(self.errors_with("duplicate anchor k-mod-py"))

    def test_heading_without_anchor_and_malformed(self):
        self.edit("contracts.md", " {#k-cli-one}", "")
        self.assertTrue(self.errors_with("contracts.md line"))
        self.assertTrue(self.errors_with("without an anchor"))
        self.edit("facts.md", "{#k-languages}", "{#k-Bad_Id}")
        self.assertTrue(self.errors_with("malformed anchor"))

    def test_missing_sources_line_and_unparseable(self):
        self.edit("contracts.md", "Sources: `src/other.py` whole", "Origin: `src/other.py` whole")
        self.assertTrue(self.errors_with("k-cli-one: no Sources: line"))
        self.edit("contracts.md", "Origin: `src/other.py` whole @", "Sources: `src/other.py` sideways @")
        self.assertTrue(self.errors_with("k-cli-one: Sources:"))

    def test_missing_absolute_outside_source(self):
        self.edit("contracts.md", "`src/other.py` whole", "`src/gone.py` whole")
        self.assertTrue(self.errors_with("src/gone.py does not exist"))
        self.edit("contracts.md", "`src/gone.py` whole", "`/etc/hosts` whole")
        self.assertTrue(self.errors_with("relative to the repository"))
        self.edit("contracts.md", "`/etc/hosts` whole", "`../x.py` whole")
        self.assertTrue(self.errors_with("relative to the repository"))

    def test_outline_on_unsupported_type(self):
        self.r.write("data.txt", "x\n")
        self.edit("contracts.md", "`src/other.py` whole", "`data.txt` outline")
        self.assertTrue(self.errors_with("no outline for .txt"))

    def test_broken_link(self):
        self.edit("map.md", "(map.md#k-other-py)", "(map.md#k-nothing)")
        self.assertTrue(self.errors_with("link to map.md#k-nothing"))
        self.edit("map.md", "(map.md#k-nothing)", "(facts.md#k-other-py)")
        self.assertTrue(self.errors_with("link to facts.md#k-other-py"))

    def test_todo_left(self):
        self.edit("map.md", "- For: one thing.", "- For: TODO")
        self.assertTrue(self.errors_with("TODO left"))

    def test_oversize_entry(self):
        self.edit("map.md", "- For: one thing.", "- For: " + "word " * 500)
        self.assertTrue([w for w in self.r.check().warnings if "k-other-py" in w and "tokens" in w])
        self.assertFalse(self.errors_with("tokens"))
        self.edit("map.md", "- For: word", "- For: " + "word " * 400 + "word")
        self.assertTrue(self.errors_with("k-other-py is about"))

    def test_secret_by_line_without_value(self):
        value = "Zq8" + "x" * 20
        self.edit("facts.md", "- Python 3.", f"- Python 3.\n- api_key = {value}")
        errs = self.errors_with("secret-looking value")
        self.assertTrue(errs)
        self.assertIn("facts.md line", errs[0])
        self.assertNotIn(value, "\n".join(self.r.check().errors))

    def test_secret_header_and_kit_token_shapes(self):
        # S039: a token in an Authorization header and the kit's own web token shape fail the check, by line only.
        value = "EI1QHISbhtIy0zokgcBosG05RUnr1camldnS9qlXyZw"
        for bad in (f'- `curl -H "Authorization: Bearer {value}" /api/x`', f"- Authorization: Basic {value}",
                    f"- the owner token lt1.t1a2b3c4.{value}"):
            self.edit("facts.md", "- Python 3.", f"- Python 3.\n{bad}")
            errs = self.errors_with("secret-looking value")
            self.assertTrue(errs, bad)
            self.assertNotIn(value, "\n".join(self.r.check().errors))
            self.edit("facts.md", f"\n{bad}", "")
        for fine in ('curl -H "Authorization: Bearer $LOOPSTER_WEB_TOKEN"', "Authorization: Bearer <token>",
                     "a token looks like `lt1.<id>.<43 characters>`"):
            self.assertEqual(brief.secret_findings(fine), [], fine)

    def test_email_and_home_path(self):
        self.edit("facts.md", "- Python 3.", "- Mail maintainer@realmail.io; docs at someone@example.com.")
        errs = self.errors_with("e-mail address")
        self.assertEqual(len(errs), 1)
        self.assertNotIn("realmail", errs[0])
        for path in ("/home/alice/x", "/Users/bob/y", "C:\\Users\\carol\\z", "c:/users/dave/w"):
            self.r.std()
            self.edit("facts.md", "- Python 3.", f"- Lives at {path}.")
            self.assertTrue(self.errors_with("home path"), path)
        self.r.std()
        self.edit("facts.md", "- Python 3.", "- Lives at <home>/projects and /home/<name>/.")
        self.assertFalse(self.errors_with("home path"))

    def test_copied_rules_lines(self):
        lines = [ln for ln in RULES.split("\n") if ln.startswith("- ")]
        self.edit("facts.md", "- Python 3.", "- Python 3.\n" + "\n".join(lines))
        self.assertTrue(self.errors_with("copied from loopster/RULES.md"))

    def test_stale_is_only_a_warning(self):
        self.r.write("src/mod.py", MOD_PY + "\ndef delta():\n    pass\n")
        r = self.r.check()
        self.assertEqual(r.errors, [])
        self.assertTrue([w for w in r.warnings if "knowledge stale" in w])


class TestStaleStampSection(Base):
    def test_stale_text_json_exit(self):
        rc, out, _ = self.r.cli("stale")
        self.assertEqual(rc, 0, out)
        self.r.write("src/mod.py", MOD_PY + "\ndef delta():\n    pass\n")
        (self.r.root / "docs/spec.md").unlink()
        rc, out, _ = self.r.cli("stale")
        self.assertEqual(rc, 1)
        self.assertIn("Knowledge stale: 3 of 5 entries.", out)
        self.assertIn("- map.md#k-mod-py: src/mod.py (outline) changed", out)
        self.assertIn("- map.md#k-other-py: docs/spec.md missing", out)
        rc, out, _ = self.r.cli("stale", "--json")
        obj = json.loads(out)
        self.assertEqual(obj["state"], "stale")
        row = next(e for e in obj["entries"] if e["anchor"] == "k-mod-py")
        self.assertEqual(row, {"anchor": "k-mod-py", "file": "map.md", "changed": ["src/mod.py (outline)"], "missing": []})
        rc, out, _ = self.r.cli("stale", "k-cli")
        self.assertEqual(rc, 0, out)
        rc, out, _ = self.r.cli("stale", "k-src")
        self.assertEqual(rc, 1)
        self.assertNotIn("k-languages", out)
        rc, _o, err = self.r.cli("stale", "k-nope")
        self.assertEqual(rc, 3)

    def test_no_knowledge_files_exit_3(self):
        for n in ("map.md", "facts.md", "contracts.md"):
            (self.r.root / "loopster" / "knowledge" / n).unlink()
        self.assertEqual(self.r.cli("stale")[0], 3)
        self.assertEqual(self.r.cli("check")[0], 3)

    def test_stamp_only_named_entries(self):
        self.r.write("src/mod.py", MOD_PY + "\ndef delta():\n    pass\n")
        before = {n: (self.r.root / "loopster/knowledge" / n).read_text() for n in ("map.md", "facts.md")}
        rc, out, err = self.r.cli("stamp", "k-mod-py")
        self.assertEqual(rc, 0, err)
        after = {n: (self.r.root / "loopster/knowledge" / n).read_text() for n in ("map.md", "facts.md")}
        self.assertEqual(after["facts.md"], before["facts.md"])
        changed = [(a, b) for a, b in zip(before["map.md"].split("\n"), after["map.md"].split("\n")) if a != b]
        self.assertEqual(len(changed), 1)
        self.assertTrue(changed[0][1].startswith("Sources: `src/mod.py` outline @"))
        self.assertEqual(self.r.cli("stale", "k-mod-py")[0], 0)
        self.assertEqual(self.r.cli("stale", "k-languages")[0], 1)
        self.assertEqual(self.r.cli("stamp", "--all")[0], 0)
        self.assertEqual(self.r.cli("stale")[0], 0)

    def test_stamp_refuses(self):
        self.assertEqual(self.r.cli("stamp", "k-nope")[0], 3)
        (self.r.root / "docs/spec.md").unlink()
        rc, _o, err = self.r.cli("stamp", "k-other-py")
        self.assertEqual(rc, 3)
        self.assertIn("docs/spec.md", err)
        self.assertEqual(self.r.cli("stamp")[0], 2)

    def test_section(self):
        rc, out, _ = self.r.cli("section", "k-mod-py")
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("### `src/mod.py` — the module {#k-mod-py}\n"))
        self.assertNotIn("k-other-py}", out)
        rc, out, _ = self.r.cli("section", "k-src")
        self.assertIn("{#k-mod-py}", out)
        self.assertIn("{#k-other-py}", out)
        rc, out, _ = self.r.cli("section", "k-mod-py", "--json")
        obj = json.loads(out)
        self.assertEqual((obj["anchor"], obj["file"], obj["stale"]), ("k-mod-py", "map.md", []))
        self.assertEqual(self.r.cli("section", "k-nope")[0], 3)


class TestSkeleton(unittest.TestCase):
    def test_skips_and_filled_passes(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for rel, text in {"app/main.py": "def main():\n    pass\n", "app/sub/util.sh": "u() {\n :\n}\n",
                              "app/package-lock.json": "{}\n", "dist/out.js": "function x() {}\n",
                              "vendor/lib.py": "def v():\n pass\n", "node_modules/m/i.js": "x\n",
                              "loopster/runner.sh": "r() {\n :\n}\n", ".hidden/h.py": "x=1\n",
                              "setup.sh": "s() {\n :\n}\n", "README.md": "# Demo\n"}.items():
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text, encoding="utf-8")
            (root / "loopster" / "knowledge").mkdir()
            rc = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "knowledge.py"), "skeleton", "--repo", d],
                                capture_output=True, text=True)
            self.assertEqual(rc.returncode, 0, rc.stderr)
            m = (root / "loopster/knowledge/map.md").read_text()
            self.assertTrue(m.startswith(knowledge.MARKER + "\n# Knowledge map: "))
            self.assertIn("`app/main.py` outline @", m)
            self.assertIn("`app/sub/util.sh` outline @", m)
            self.assertIn("`setup.sh` outline @", m)
            for skipped in ("package-lock", "dist/", "vendor/", "node_modules", "loopster/", ".hidden"):
                self.assertNotIn(skipped, m, skipped)
            self.assertIn("## Tree {#k-tree}", m)
            again = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "knowledge.py"), "skeleton", "--repo", d],
                                   capture_output=True, text=True)
            self.assertEqual(again.returncode, 3)
            k = knowledge.load(root)
            self.assertTrue([e for e in knowledge.check(root, k).errors if "TODO left" in e])
            # fill: replace TODO text and give the TODO entries a real source, then stamp
            for n in ("map.md", "facts.md", "contracts.md"):
                p = root / "loopster/knowledge" / n
                t = p.read_text().replace("Sources: TODO", "Sources: `setup.sh` @000000000000").replace("TODO", "filled")
                p.write_text(t)
            k = knowledge.load(root)
            self.assertEqual(knowledge.stamp(root, k, all_entries=True) is not None, True)
            r = knowledge.check(root, knowledge.load(root))
            self.assertEqual(r.errors, [])
            self.assertEqual(knowledge.stale(root, knowledge.load(root))["state"], "fresh")

    def test_out_dir(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as o:
            (Path(d) / "a.py").write_text("def a():\n pass\n")
            knowledge.skeleton(Path(d), out_dir=Path(o))
            self.assertTrue((Path(o) / "facts.md").is_file())
            self.assertFalse((Path(d) / "loopster" / "knowledge").exists())


BRIEF_TOPIC = """## Topic T1 — demo

### Files

- knowledge: map.md#k-mod-py — the module
- knowledge: map.md#k-src — the area
- `src/new.py` (new) — new file

### Spec

- knowledge: contracts.md#k-cli-one — its contract

### Pitfalls

- none

### Skills

- none
"""


class TestBriefPointers(Base):
    def setUp(self):
        super().setUp()
        self.r.write("loopster/TASKS.md", "<!-- program: demo -->\n# Loop tasks\n\n## T1 — demo\n\n- [ ] **S001** do it\n")

    def test_pointers_parsed(self):
        ptrs = knowledge.pointers("x\n- knowledge: map.md#k-a — why\n- knowledge: facts.md#k-b\n- `knowledge: no`\n")
        self.assertEqual(ptrs, [("map.md", "k-a"), ("facts.md", "k-b")])

    def test_inline_order_once_missing(self):
        shared = "## Shared\n\n### Commands\n\n- knowledge: facts.md#k-languages — stack\n- knowledge: map.md#k-mod-py\n"
        topic = BRIEF_TOPIC + "\n- knowledge: map.md#k-gone — removed\n"
        block = knowledge.inline_block(self.r.root, [shared, topic])
        self.assertTrue(block.startswith("## Knowledge (inlined from loopster/knowledge/)\n"))
        order = [ln for ln in block.split("\n") if ln.startswith("<!-- ")]
        self.assertEqual(order, ["<!-- facts.md#k-languages -->", "<!-- map.md#k-mod-py -->", "<!-- map.md#k-src -->",
                                 "<!-- contracts.md#k-cli-one -->"])
        self.assertEqual(block.count("{#k-mod-py}"), 2)   # once on its own, once inside the area k-src
        self.assertIn("knowledge: map.md#k-gone not found: search the code for this part", block)

    def test_topic_inlines_and_switch(self):
        text = self.r.root / "loopster" / "briefs" / "demo.md"
        text.parent.mkdir(parents=True)
        text.write_text("x")
        b = brief.Brief()
        b.shared = "## Shared\n\n- knowledge: facts.md#k-languages — stack\n"
        b.topics = [brief.Topic("T1", "demo", BRIEF_TOPIC)]
        ctx = brief.Ctx(self.r.root)
        out = brief.topic_text(ctx, b, "S001")
        self.assertIn("## Knowledge (inlined from loopster/knowledge/)", out)
        self.assertIn("### Languages {#k-languages}", out)
        os.environ["LOOPSTER_KNOWLEDGE"] = "0"
        try:
            out = brief.topic_text(ctx, b, "S001")
        finally:
            del os.environ["LOOPSTER_KNOWLEDGE"]
        self.assertNotIn("## Knowledge (inlined", out)
        self.assertIn("- knowledge: facts.md#k-languages — stack", out)

    def test_brief_check_pointer_errors(self):
        errs = brief.knowledge_pointer_problems(self.r.root, "- knowledge: map.md#k-nope — x\n- knowledge: map.md#k-mod-py\n")
        self.assertEqual(errs[0], ["knowledge pointer: map.md#k-nope not found"])
        self.r.write("src/mod.py", MOD_PY + "\ndef delta():\n    pass\n")
        errs, warns = brief.knowledge_pointer_problems(self.r.root, "- knowledge: map.md#k-mod-py\n")
        self.assertEqual(errs, [])
        self.assertTrue([w for w in warns if "stale" in w])
        import shutil
        shutil.rmtree(self.r.root / "loopster" / "knowledge")
        errs, _w = brief.knowledge_pointer_problems(self.r.root, "- knowledge: map.md#k-mod-py\n")
        self.assertTrue(errs and "no loopster/knowledge/" in errs[0])

    def test_stale_report_block(self):
        b = brief.Brief()
        b.shared = "## Shared\n\n- knowledge: facts.md#k-languages\n"
        b.topics = [brief.Topic("T1", "demo", BRIEF_TOPIC)]
        ctx = brief.Ctx(self.r.root)
        self.assertEqual(brief.stale(ctx, b, step="S001", knowledge=True)["state"], "fresh")
        self.r.write("src/other.py", "def one():\n    return 9\n")
        res = brief.stale(ctx, b, step="S001", knowledge=True)
        self.assertEqual(res["state"], "stale")
        self.assertEqual([k["anchor"] for k in res["knowledge"]], ["k-other-py", "k-cli-one"])
        self.assertIn("Knowledge stale: 2 of 4 sections this step reads have changed sources.", res["report"])
        self.assertIn("the files win over the knowledge.", res["report"])
        self.assertEqual(brief.stale(ctx, b, step="S001", knowledge=False)["state"], "fresh")
        os.environ["LOOPSTER_KNOWLEDGE"] = "0"
        try:
            self.assertEqual(brief.stale(ctx, b, step="S001", knowledge=True)["state"], "fresh")
        finally:
            del os.environ["LOOPSTER_KNOWLEDGE"]


class TestCli(Base):
    def test_check_cli_and_loop_kit(self):
        rc, out, _ = self.r.cli("check")
        self.assertEqual(rc, 0, out)
        rc, out, _ = self.r.cli("check", "--json")
        self.assertTrue(json.loads(out)["ok"])
        p = subprocess.run([sys.executable, "-B", str(KIT / "engine" / "knowledge.py")], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)


if __name__ == "__main__":
    unittest.main()
