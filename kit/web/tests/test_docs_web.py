"""Docs in the dashboard (OWNER-UX § 6g, 4.6 S004): /api/docs (the installed pages with their titles),
/api/docs/<page> (one page's Markdown) and /docs/images/<file>, read-only, no token, from the files installed in
<kit home>/docs/ only (LOOPSTER_WEB_DOCS in tests): no path traversal, nothing outside the allowlist, a missing page
answers 404 with "not installed with this kit version"."""
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import server as web_server  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 16


class DocsRoutesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="loopdocs."))
        docs = cls.tmp / "kit" / "docs"
        (docs / "images" / "windows").mkdir(parents=True)
        (docs / "README.md").write_text("# Loopster docs\n\nStart with [Install](install.md).\n", encoding="utf-8")
        (docs / "install.md").write_text("Intro line\n\n# Install\n\n## Windows\n\nwinget\n", encoding="utf-8")
        (docs / "notes.txt").write_text("not a page", encoding="utf-8")
        (docs / "images" / "web-tree.png").write_bytes(PNG)
        (docs / "images" / "windows" / "win-dashboard.png").write_bytes(PNG)
        (docs / "images" / "evil.html").write_text("<script>x</script>", encoding="utf-8")
        (cls.tmp / "kit" / "secret.md").write_text("# secret", encoding="utf-8")
        (cls.tmp / "home").mkdir()
        env = {"HOME": str(cls.tmp / "home"), "LOOPSTER_WEB_STATE": str(cls.tmp / "webstate"),
               "LOOPSTER_WEB_ROOTS": str(cls.tmp / "roots"), "LOOPSTER_WEB_DOCS": str(docs)}
        cls.envpatch = mock.patch.dict(os.environ, env)
        cls.envpatch.start()
        cls.httpd = web_server.make_server(0, roots=[], token="t" * 40)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.envpatch.stop()
        shutil.rmtree(cls.tmp, True)

    def ask(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request("GET", path, headers={"Host": "127.0.0.1:%d" % self.port})
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, r.getheader("Content-Type") or "", body

    def test_page_list_with_titles_no_token(self):
        st, ct, body = self.ask("/api/docs")
        self.assertEqual(st, 200)
        d = json.loads(body)
        self.assertEqual([(p["page"], p["title"]) for p in d["pages"]], [("README", "Loopster docs"), ("install", "Install")])
        self.assertTrue(d["installed"])
        self.assertTrue(d["online"].startswith("https://"))

    def test_page_text(self):
        st, ct, body = self.ask("/api/docs/install")
        self.assertEqual(st, 200)
        d = json.loads(body)
        self.assertEqual(d["page"], "install")
        self.assertEqual(d["title"], "Install")
        self.assertIn("## Windows", d["text"])

    def test_missing_page_message(self):
        st, ct, body = self.ask("/api/docs/sandbox")
        self.assertEqual(st, 404)
        d = json.loads(body)
        self.assertIn("not installed with this kit version", d["error"])
        self.assertTrue(d["online"].endswith("/sandbox.md"))

    def test_path_traversal_refused(self):
        for p in ("/api/docs/../secret", "/api/docs/..%2Fsecret", "/api/docs/%2e%2e/secret", "/api/docs/notes",
                  "/api/docs/notes.txt", "/api/docs/install.md", "/api/docs/images/web-tree", "/api/docs/",
                  "/docs/images/../install.md", "/docs/images/..%2F..%2Fsecret.md", "/docs/images/evil.html",
                  "/docs/images/windows/../../install.md", "/docs/images/", "/docs/images//etc/passwd",
                  "/docs/images/nope.png"):
            st, ct, body = self.ask(p)
            self.assertEqual(st, 404, p)
            self.assertNotIn(b"secret", body.replace(b"not found", b""), p)

    def test_images(self):
        st, ct, body = self.ask("/docs/images/web-tree.png")
        self.assertEqual((st, ct), (200, "image/png"))
        self.assertEqual(body, PNG)
        st, ct, body = self.ask("/docs/images/windows/win-dashboard.png")
        self.assertEqual(st, 200)

    def test_not_installed(self):
        with mock.patch.dict(os.environ, {"LOOPSTER_WEB_DOCS": str(self.tmp / "none")}):
            st, ct, body = self.ask("/api/docs")
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(body)["pages"], [])
            self.assertFalse(json.loads(body)["installed"])

    def test_routes_need_no_token(self):
        self.assertEqual(web_server.ROUTE_PERMS["GET /api/docs"], "none")
        self.assertEqual(web_server.ROUTE_PERMS["GET /api/docs/<page>"], "none")
        self.assertEqual(web_server.ROUTE_PERMS["GET /docs/images/<file>"], "none")
        self.assertEqual(web_server.STATIC["/docs.js"][0], "docs.js")


if __name__ == "__main__":
    unittest.main()
