"""Program editor API (S020, FEATURES § 9): drafts, /api/draft/check, /api/draft/submit, queue-edit, the
running program's notes and appended steps, body limits, token, Origin and --read-only. Fixture platforms only
(test_controls_api's: temp folders, stub start.sh, a free port); the draft renderer round-trips every template
and this repository's archived programs."""
import glob
import hashlib
import http.client
import json
import os
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_controls_api as T  # noqa: E402

KIT = Path(HERE).resolve().parents[1]
REPO = KIT.parent
OWN_DIR = REPO / "loopster"
if not OWN_DIR.is_dir():
    OWN_DIR = REPO / "loop"  # names: old (this checkout before the 4.9 move)
sys.path.append(str(KIT / "engine"))
import common  # noqa: E402

PROGRAM = """# Loop tasks — {title}

## Context loading

- `cat loopster/RULES.md`.

## T1 — work

- [ ] **S001** {{rung:sonnet-high est:5m tok:1M}} one. Files: `f`. Verify: true
- [ ] **S002** {{rung:opus-medium est:5m tok:1M}} write the record. Verify: true
"""


def draft_of(text, **kw):
    d = common.draft_parse(text)
    d.update(kw)
    return d


class EditorApi(T.ControlsApiBase):
    def save(self, draft, rev=None, token=T.TOKEN):
        body = {"p": self.pid_new, "op": "save", "draft": draft}
        if rev is not None:
            body["rev"] = rev
        return self.request("POST", "/api/draft", body, token=token)

    def submit(self, did, rev, target, token=T.TOKEN):
        return self.request("POST", "/api/draft/submit", {"p": self.pid_new, "d": did, "rev": rev, "target": target},
                            token=token)

    def raw_post(self, path, data, origin=True):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        h = {"Host": "127.0.0.1:%d" % self.port, "Content-Type": "application/json", "Content-Length": str(len(data)),
             "X-Loop-Token": T.TOKEN}
        if origin:
            h["Origin"] = "http://127.0.0.1:%d" % self.port
        c.request("POST", path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, json.loads(raw) if raw else None

    def test_save_get_list_delete_round_trip(self):
        code, r = self.save(draft_of(PROGRAM.format(title="round trip"), slug="round-trip"))
        self.assertEqual(code, 200, r)
        did, rev = r["id"], r["rev"]
        self.assertRegex(did, r"^d-[0-9a-f]{12}$")
        self.assertEqual(rev, 1)
        code, d = self.request("GET", "/api/draft?p=%s&d=%s" % (self.pid_new, did))
        self.assertEqual(code, 200)
        self.assertEqual(common.draft_render(d), PROGRAM.format(title="round trip").replace(
            "# Loop tasks", "<!-- program: round-trip -->\n# Loop tasks", 1))
        code, lst = self.request("GET", "/api/drafts?p=" + self.pid_new)
        row = next(x for x in lst["drafts"] if x["id"] == did)
        self.assertEqual((row["steps"], row["base"], row["lint"]["errors"]), (2, "new", 0))
        d["title"] = "renamed"
        code, r = self.save(d)
        self.assertEqual((code, r["rev"]), (200, 2))
        code, r = self.save(d)                        # the same rev again: another tab saved first
        self.assertEqual(code, 409, r)
        self.assertIn("another tab", r["error"])
        code, r = self.request("POST", "/api/draft", {"p": self.pid_new, "op": "delete", "d": did, "rev": 1})
        self.assertEqual(code, 409, r)
        code, r = self.request("POST", "/api/draft", {"p": self.pid_new, "op": "delete", "d": did, "rev": 2})
        self.assertEqual(code, 200, r)
        self.assertEqual(self.request("GET", "/api/draft?p=%s&d=%s" % (self.pid_new, did))[0], 404)
        self.assertTrue(any(e.get("kind") == "draft" and e.get("actor") == T.ACTOR for e in self.audit()))

    def test_body_limits(self):
        big = json.dumps({"p": self.pid_new, "text": "x" * (20 * 1024)}).encode()
        code, r = self.raw_post("/api/draft/check", big)
        self.assertEqual(code, 200, r)                # 20 KB passes on a draft route
        code, r = self.raw_post("/api/action", json.dumps({"p": self.pid_new, "action": "note",
                                                          "args": {"text": "x" * 20000}}).encode())
        self.assertEqual(code, 413, r)                # 16 KB stays everywhere else
        code, r = self.raw_post("/api/draft", b"{" + b" " * (256 * 1024) + b"}")
        self.assertEqual(code, 413, r)

    def test_check_needs_origin_not_token(self):
        body = json.dumps({"p": self.pid_new, "text": PROGRAM.format(title="t")}).encode()
        self.assertEqual(self.raw_post("/api/draft/check", body, origin=False)[0], 403)
        code, r = self.request("POST", "/api/draft/check", {"p": self.pid_new, "text": PROGRAM.format(title="t")},
                               token=None)
        self.assertEqual(code, 200, r)
        self.assertEqual(r["text"], PROGRAM.format(title="t"))      # import: the parsed draft renders the same
        self.assertEqual([s["id"] for s in r["draft"]["sections"][1]["steps"]], ["S001", "S002"])
        self.assertEqual(r["draft"]["sections"][1]["steps"][0]["files"], "`f`.")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["estimate"]["total"]["steps"], 2)
        self.assertEqual(r["estimate"]["total"]["minutes"], 10.0)
        self.assertEqual(r["estimate"]["total"]["tokens"], 2000000)
        d = r["draft"]
        d["sections"][1]["steps"][0]["rung"] = ""
        d["sections"][1]["steps"][0]["est"] = ""
        code, r = self.request("POST", "/api/draft/check", {"p": self.pid_new, "draft": d}, token=None)
        self.assertEqual(code, 200, r)
        self.assertTrue(r["errors"], r)                # an untagged step is a lint error

    def test_no_token_refused(self):
        code, _ = self.save(draft_of(PROGRAM.format(title="t")), token=None)
        self.assertEqual(code, 401)
        code, _ = self.submit("d-000000000000", 1, "queue", token=None)
        self.assertEqual(code, 401)

    def test_submit_to_queue_and_lint_blocks(self):
        bad = draft_of(PROGRAM.format(title="bad").replace("{rung:sonnet-high est:5m tok:1M}", "{rung:nope est:5m tok:1M}"),
                       slug="editor-bad")
        code, r = self.save(bad)
        self.assertEqual(code, 200, r)
        code, r = self.submit(r["id"], r["rev"], "queue")
        self.assertEqual(code, 409, r)
        self.assertTrue(r["errors"])
        self.assertFalse(list((self.new / "loopster" / "queue").glob("*editor-bad*")))
        code, r = self.save(draft_of(PROGRAM.format(title="good"), slug="editor-good"))
        code, r = self.submit(r["id"], r["rev"], "running")
        self.assertEqual(code, 409, r)                 # a new draft goes to the queue only
        code, lst = self.request("GET", "/api/drafts?p=" + self.pid_new)
        did = next(x["id"] for x in lst["drafts"] if x["title"] == "good")
        code, r = self.submit(did, 1, "queue")
        self.assertEqual(code, 200, r)
        self.assertEqual(r["result"], "applied")
        q = list((self.new / "loopster" / "queue").glob("*-editor-good.md"))
        self.assertEqual(len(q), 1)
        self.assertIn("one. Files: `f`. Verify: true", q[0].read_text(encoding="utf-8"))

    def test_queue_edit(self):
        code, r = self.save(draft_of(PROGRAM.format(title="to edit"), slug="editor-edit"))
        self.assertEqual(self.submit(r["id"], r["rev"], "queue")[0], 200)
        entry = next((self.new / "loopster" / "queue").glob("*-editor-edit.md")).name
        code, b = self.request("GET", "/api/draft/base?p=%s&base=queued:%s" % (self.pid_new, entry))
        self.assertEqual(code, 200, b)
        raw = (self.new / "loopster" / "queue" / entry).read_bytes()
        self.assertEqual(b["base_sha256"], hashlib.sha256(raw).hexdigest())
        d = b["draft"]
        d["sections"][1]["steps"][0]["text"] = "one, edited."
        code, r = self.save(d)
        self.assertEqual(code, 200, r)
        code, res = self.submit(r["id"], r["rev"], "queued:" + entry)
        self.assertEqual(code, 200, res)
        text = (self.new / "loopster" / "queue" / entry).read_text(encoding="utf-8")
        self.assertIn("one, edited. Files: `f`.", text)
        self.assertTrue(text.startswith("<!-- program: editor-edit -->\n"))
        # the same draft again: the file changed since the draft was opened
        code, res = self.submit(r["id"], r["rev"], "queued:" + entry)
        self.assertEqual(code, 409, res)
        self.assertIn("changed since", res["error"])
        # the runner started it (the file left loopster/queue/)
        code, b = self.request("GET", "/api/draft/base?p=%s&base=queued:%s" % (self.pid_new, entry))
        code, r = self.save(b["draft"])
        os.rename(self.new / "loopster" / "queue" / entry, self.tmp / entry)
        try:
            code, res = self.submit(r["id"], r["rev"], "queued:" + entry)
            self.assertEqual(code, 409, res)
            self.assertIn("no longer queued", res["error"])
        finally:
            os.rename(self.tmp / entry, self.new / "loopster" / "queue" / entry)

    def test_running_program_notes_and_appended_steps_only(self):
        code, b = self.request("GET", "/api/draft/base?p=%s&base=running" % self.pid_new)
        self.assertEqual(code, 200, b)
        self.assertTrue(b["read_only"])
        d = b["draft"]
        steps = d["sections"][-1]["steps"]
        reworded = json.loads(json.dumps(d))
        reworded["sections"][-1]["steps"][0]["text"] = "reworded"
        code, r = self.save(reworded)
        code, res = self.submit(r["id"], r["rev"], "running")
        self.assertEqual(code, 409, res)
        self.assertIn("only takes notes", res["error"])
        steps[0]["notes"] = steps[0]["notes"] + ["  - Note from owner (2026-12-06): check the editor"]
        new = dict(steps[-1], id="S099", text="appended by the editor.", notes=[], verify="true")
        steps.append(new)
        code, r = self.save(d)
        code, res = self.submit(r["id"], r["rev"], "running")
        self.assertEqual(code, 200, res)
        self.assertEqual([x["action"] for x in res["results"]], ["note", "append-step"])
        tasks = (self.new / "loopster" / "TASKS.md").read_text(encoding="utf-8")
        self.assertIn("check the editor", tasks)
        self.assertRegex(tasks, r"- \[ \] \*\*S\d+\*\* \{rung:opus-medium est:5m tok:1M\} appended by the editor\.")


class EditorReadOnly(T.ControlsApiBase):
    read_only = True

    def test_read_only_registers_no_post(self):
        code, _ = self.request("POST", "/api/draft", {"p": self.pid_new, "op": "save", "draft": {}})
        self.assertEqual(code, 405)
        code, _ = self.request("POST", "/api/draft/check", {"p": self.pid_new, "text": "x"}, token=None)
        self.assertEqual(code, 405)
        code, r = self.request("GET", "/api/drafts?p=" + self.pid_new)
        self.assertEqual((code, r["drafts"]), (200, []))
        code, r = self.request("GET", "/api/templates")
        self.assertEqual(code, 200)
        self.assertIn("feature", [t["name"] for t in r["templates"]])


class RenderRoundTrip(unittest.TestCase):
    def test_templates_and_archived_programs(self):
        files = sorted(glob.glob(str(KIT / "templates" / "*.md"))) + \
            sorted(glob.glob(str(OWN_DIR / "archive" / "*" / "TASKS.md")))
        self.assertGreaterEqual(len(files), 8)
        for f in files:
            text = Path(f).read_text(encoding="utf-8")
            d = common.draft_parse(text)
            try:
                d = common.draft_check(d)
            except ValueError as e:
                # an archived program may hold a step longer than the editor lets a draft save (written by
                # workers, not the editor): the editor refuses to save it but must still render it back unchanged
                if "templates" in Path(f).parts or "longer than" not in str(e):
                    raise
            self.assertEqual(common.draft_render(d), text.rstrip("\n") + "\n", f)

    def test_limits_and_cleaning(self):
        d = common.draft_check({"title": "a\x00b\r\nc", "sections": [{"title": "T1", "steps": [
            {"id": "S001", "text": "x\x07y", "rung": "opus-high"}]}]})
        self.assertEqual(d["title"], "abc")
        self.assertEqual(d["sections"][0]["steps"][0]["text"], "xy")
        with self.assertRaises(ValueError):
            common.draft_check({"sections": [{"steps": [{"id": "S%d" % i} for i in range(301)]}]})
        with self.assertRaises(ValueError):
            common.draft_check({"sections": [{"steps": [{"id": "S1", "text": "x" * 5000}]}]})
        with self.assertRaises(ValueError):
            common.draft_check({"base": "queued:../x"})


if __name__ == "__main__":
    unittest.main()
