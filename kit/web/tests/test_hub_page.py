"""Hub page (4.1 S023, FEATURES § 10.4): `/hub` and `/hub.js` are static routes; the page states it is read-only,
sends no POST, renders remote strings with textContent only; `/api/config` says whether this server is a hub,
and the dashboard's top bar links the hub page only then."""
import http.client
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "..")
sys.path.insert(0, WEB)
import server as web_server  # noqa: E402

RO = "Hosts are read-only unless both this hub and the remote machine allow control; each card shows its level."


def read(name):
    with open(os.path.join(WEB, name), encoding="utf-8") as f:
        return f.read()


class HubPageTest(unittest.TestCase):
    def test_static_routes(self):
        self.assertNotIn("/hub", web_server.STATIC)  # 4.8 S009: the hub page moved into the Overview
        self.assertEqual(web_server.STATIC["/overview"][0], "overview.html")
        self.assertEqual(web_server.STATIC["/overview.js"][0], "overview.js")
        self.assertEqual(web_server.STATIC["/hub.js"][0], "hub.js")

    def test_hub_redirect_target(self):
        """FEATURES § 19.1: /hub → /overview, host → server, p → project (with a host), other keys dropped."""
        R = web_server.hub_redirect
        self.assertEqual(R(""), "/overview")
        self.assertEqual(R("host=web1"), "/overview?server=web1")
        self.assertEqual(R("host=web1&p=abc"), "/overview?server=web1&project=abc")
        self.assertEqual(R("p=abc"), "/overview")
        self.assertEqual(R("x=1&host=a%20b"), "/overview?server=a+b")
        self.assertEqual(R("host=%0d%0aSet-Cookie:x"), "/overview?server=%0D%0ASet-Cookie%3Ax")

    def test_page_writes_only_through_the_hub_action_route(self):
        """S037: the data routes stay GET; the one write is POST /api/hub/action with the token header."""
        html, js = read("overview.html"), read("hub.js")
        self.assertIn(RO, html)
        self.assertIn(RO, js)
        self.assertIn('<script src="/hub.js" defer></script>', html)
        self.assertIn('<script src="/drawer.js" defer></script>', html)
        self.assertFalse(re.search(r"<script(?![^>]*\ssrc=)", html), "inline script")
        self.assertNotIn("style=", html)
        self.assertNotIn("<style", html)
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                    ".style.", "href =", ".href", "setAttribute(\"href", "src =", "localStorage", "location.hash = t"):
            self.assertNotIn(bad, js, bad)
        # the program editor's local routes (S037c) are only names mapped to hub verbs (editorVerb), never fetched
        self.assertEqual(sorted(set(re.findall(r'"(/api/[a-z/]+)', js))),
                         ["/api/config", "/api/draft", "/api/draft/base", "/api/draft/check", "/api/draft/submit", "/api/drafts",
                          "/api/hub/action", "/api/hub/hosts", "/api/hub/machines", "/api/hub/platform", "/api/template", "/api/templates",
                          "/api/token/me", "/api/warnings", "/api/whatif"])  # /api/warnings: the Warnings list (4.5 S009l), GET only
        # 4.12: the found machines' buttons post to /api/hub/machines; /api/token/me says whether the level choice shows
        self.assertEqual(sorted(re.findall(r'fetch\((\S+?)[,)]', js)), ["path", "url"])
        self.assertIn('var url = machines ? "/api/hub/machines" : "/api/hub/action";', js)
        self.assertIn('<script src="/editor.js" defer></script>', html)
        self.assertIn("get: function (path)", js)  # every editor read goes through the hub too
        self.assertIn("confirmSubmit:", js)
        self.assertEqual(js.count('method: "POST"'), 1)
        self.assertIn('win.fetch(url, { method: "POST"', js)
        self.assertIn('hd["X-Loop-Token"] = t', js)
        # the verbs the page sends are all `actions` verbs (the full drawer is S037b)
        sys.path.insert(0, os.path.join(HERE, "..", "..", "engine"))
        import hub as H  # noqa: E402
        for verb in ("controls-show", "schedule-show", "schedule-cancel", "kill"):
            self.assertIn('"%s"' % verb, js)
            self.assertEqual(H.verb_level(verb), "actions", verb)

    def test_dashboard_link_hidden_by_default(self):
        html = read("index.html")
        self.assertRegex(html, r'<a id="hub-link" class="chip" href="/hub" hidden[ >]')  # 4.5 S009q: in the Page group
        self.assertIn('cfg.hub === true', read("app.js"))


class HubServeTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="hubpage-")
        self.addCleanup(shutil.rmtree, self.d, True)

    def serve(self, **kw):
        httpd = web_server.make_server(0, roots=[], **kw)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        port = httpd.server_address[1]

        def get(path, loc=False):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            c.request("GET", path, headers={"Host": "127.0.0.1:%d" % port})
            r = c.getresponse()
            body, ctype, csp = r.read(), r.getheader("Content-Type"), r.getheader("Content-Security-Policy")
            c.close()
            return (r.status, body, ctype, csp, r.getheader("Location")) if loc else (r.status, body, ctype, csp)
        return get

    def test_hub_server(self):
        conf = os.path.join(self.d, "hosts.conf")
        with open(conf, "w") as f:
            f.write("")
        if os.name != "nt":
            os.chmod(conf, 0o600)
        get = self.serve(hosts=conf, ssh=["/bin/false"])
        st, body, ctype, csp = get("/overview")
        self.assertEqual((st, ctype), (200, "text/html; charset=utf-8"))
        self.assertIn(RO.encode(), body)
        self.assertIn("script-src 'self'", csp)
        st, body, ctype, _ = get("/hub.js")
        self.assertEqual((st, ctype), (200, "text/javascript; charset=utf-8"))
        self.assertTrue(json.loads(get("/api/config")[1])["hub"])
        st, body, _, _ = get("/api/hub/hosts")
        data = json.loads(body)
        self.assertEqual((st, data["read_only"], [h["name"] for h in data["hosts"]]), (200, True, ["local"]))

    def test_plain_server(self):
        get = self.serve()
        self.assertFalse(json.loads(get("/api/config")[1])["hub"])
        self.assertEqual(get("/overview")[0], 200)  # the Overview works without the hub (its hub API answers 404)
        st, _b, _c, _p, loc = get("/hub?host=local&p=x", True)
        self.assertEqual((st, loc), (302, "/overview?server=local&project=x"))
        self.assertEqual(get("/api/hub/hosts")[0], 404)


if __name__ == "__main__":
    unittest.main()
