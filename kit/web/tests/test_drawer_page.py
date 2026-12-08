"""Controls drawer page skeleton (DRAWER §§ 2.7, 3.1, 3.5; S002).

The page served at "/" (web_server.STATIC) holds the drawer, its top-bar button and the drawer.js route, and still
has no inline script or style (CSP: default-src 'self'; style-src 'self')."""
import os
import re
import sys
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "..")
sys.path.insert(0, WEB)
import server as web_server  # noqa: E402


def read(name):
    with open(os.path.join(WEB, name), encoding="utf-8") as f:
        return f.read()


class DrawerPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(web_server.STATIC["/"][0])

    def test_drawer_and_parts(self):
        for part in ('id="ctl-drawer"', 'id="ctl-drawer-body"', 'id="ctl-backdrop"', 'id="ctl-close"',
                     'id="ctl-drawer-title"', 'id="ctl-drawer-lock"', 'id="ctl-drawer-quick"',
                     'class="drawer-handle"', 'role="separator"'):
            self.assertIn(part, self.html)
        self.assertRegex(self.html, r'<aside id="ctl-drawer"[^>]*aria-labelledby="ctl-drawer-title"')

    def test_top_bar_button(self):
        m = re.search(r'<button id="ctl-open"[^>]*>', self.html)
        self.assertIsNotNone(m)
        self.assertIn('aria-controls="ctl-drawer"', m.group(0))
        self.assertIn('aria-expanded="false"', m.group(0))
        # 4.5 S009q (OWNER-UX § 6k.3 4): the button moved from the top bar into the left panel's Page group
        page = self.html[self.html.index('<div id="lp-page"'):self.html.index("</nav>")]
        self.assertIn('id="ctl-open"', page)
        self.assertIn("🎛 Controls", page)  # 4.5 S009v (OWNER-UX § 6k.4 2): renamed; ⚙ is Settings now
        self.assertNotIn('id="ctl-open"', self.html[self.html.index('<header class="top">'):self.html.index("</header>")])

    def test_drawer_outside_main(self):
        self.assertGreater(self.html.index('id="ctl-drawer"'), self.html.index("</main>"))

    def test_drawer_js_route_and_order(self):
        self.assertEqual(web_server.STATIC["/drawer.js"][0], "drawer.js")
        self.assertTrue(os.path.isfile(os.path.join(WEB, "drawer.js")))
        self.assertLess(self.html.index('src="/drawer.js"'), self.html.index('src="/app.js"'))

    def test_alerts_js_route_and_top_bar(self):  # 4.1 S057: alert helpers before app.js; mute and sound chips
        self.assertEqual(web_server.STATIC["/alerts.js"][0], "alerts.js")
        self.assertTrue(os.path.isfile(os.path.join(WEB, "alerts.js")))
        self.assertLess(self.html.index('src="/alerts.js"'), self.html.index('src="/app.js"'))
        page = self.html[self.html.index('<div id="lp-page"'):self.html.index("</nav>")]  # 4.5 S009q: Page group
        self.assertRegex(page, r'<button id="alert-mute"[^>]*aria-pressed="false"')
        self.assertRegex(page, r'<button id="alert-sound"[^>]*hidden')
        self.assertNotIn("https:", web_server.CSP)  # tones are made in the page; nothing loaded from outside

    def test_editor_js_route_and_safe_dom(self):  # 4.1 S021: program editor script before app.js; textContent only
        self.assertEqual(web_server.STATIC["/editor.js"][0], "editor.js")
        self.assertLess(self.html.index('src="/editor.js"'), self.html.index('src="/app.js"'))
        js = read("editor.js")
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", ".style."):
            self.assertNotIn(bad, js)
        app = read("app.js")
        for label in ("New program…", "Edit queued…", "Running: notes and steps…"):
            self.assertIn(label, app)

    def test_no_inline_script_or_style(self):
        self.assertNotIn("style=", self.html)
        self.assertNotRegex(self.html, r"<style[\s>]")
        for tag in re.findall(r"<script\b[^>]*>", self.html):
            self.assertIn("src=", tag)
        self.assertNotRegex(self.html, r"<script\b[^>]*>[^<]+</script>")
        self.assertNotRegex(self.html, r"\son[a-z]+=")


class DrawerMoveTest(unittest.TestCase):
    """S003: the controls render into the drawer; the page-body Controls section and its chip are gone."""

    @classmethod
    def setUpClass(cls):
        cls.js = read("app.js")
        cls.css = read("app.css")

    def test_no_controls_section(self):
        self.assertNotIn('section("controls"', self.js)
        self.assertNotIn("g-controls", self.js)

    def test_no_controls_chip(self):
        m = re.search(r"var CHIPS = \[([^\]]*)\]", self.js)
        self.assertIsNotNone(m)
        self.assertNotIn('"controls"', m.group(1))
        self.assertNotIn("hide-controls", self.css)
        self.assertNotIn("g-controls", self.css)

    def test_render_controls_targets_drawer(self):
        i = self.js.index("function renderControls()")
        body = self.js[i:self.js.index("\n  }\n", i)]
        self.assertIn('$("ctl-drawer-body")', body)
        self.assertIn("renderDrawerHead", self.js)

    def test_all_settings_panel_and_lock_copies(self):
        self.assertRegex(self.js, r'ctlPanel\(root, "all", "All settings')
        self.assertIn('"ctl-p-" + id', self.js)
        self.assertIn('"ctl-drawer-lock"', self.js)
        self.assertIn('"dlock"', self.js)


if __name__ == "__main__":
    unittest.main()
