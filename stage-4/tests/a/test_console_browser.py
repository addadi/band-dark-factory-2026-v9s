"""Console in a real browser (skipped without playwright): innerText of a route is exactly
'pickup o4 > dropoff o4'; ids with markup stay text; no outside host. Uses demo/mock_server.py.
Run: PLAYWRIGHT_BROWSERS_PATH=... CHROMIUM_PATH=/usr/bin/chromium <kickoff-venv>/bin/python -m unittest tests.a.test_console_browser"""
import os
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "demo"))
import mock_server  # noqa: E402

PORT = 19263


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class Console(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        mock_server.H.couriers, mock_server.H.orders, mock_server.H.summary = mock_server.build(False)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", PORT), mock_server.H)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.pw = sync_playwright().start()
        exe = os.environ.get("CHROMIUM_PATH")
        cls.browser = cls.pw.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if exe else cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.httpd.shutdown()

    def open(self, token="demo-ops"):
        page = self.browser.new_page()
        self.requests = []
        page.on("request", lambda r: self.requests.append(r.url))
        page.goto("http://127.0.0.1:%d/console" % PORT)
        page.fill('[data-testid="console-token"]', token)
        page.click('[data-testid="console-open"]')
        return page

    def test_route_text_exact_and_outline(self):
        page = self.open()
        page.wait_for_selector('[data-testid="summary-at"]')
        c03 = [c for c in mock_server.H.couriers if c["courier_id"] == "c03"][0]
        text = " > ".join("%s %s" % (s["action"], s["order_id"]) for s in c03["route"])
        self.assertTrue(text.startswith("pickup ord-") and text.count(" > ") >= 1, text)
        self.assertEqual(page.inner_text('[data-testid="courier-c03-route"]'), text)
        self.assertEqual(page.text_content('[data-testid="courier-c03-route"]'), text)
        idle = [c for c in mock_server.H.couriers if not c["route"]][0]
        self.assertEqual(page.inner_text('[data-testid="courier-%s-route"]' % idle["courier_id"]), "")
        self.assertEqual(page.inner_text('[data-testid="courier-c03-load"]'), "2/4")
        for cid, want in (("c03", "3600-28800"), ("c05", "0-5400"), ("c02", ""), ("c12", "")):
            self.assertEqual(page.inner_text('[data-testid="courier-%s-shift"]' % cid), want, cid)
            self.assertEqual(page.text_content('[data-testid="courier-%s-shift"]' % cid), want, cid)
        self.assertEqual(page.inner_text('[data-testid="summary-value"]'), "21877340")
        self.assertEqual(page.inner_text('[data-testid="summary-cancelled"]'), "6")
        self.assertEqual(page.text_content('[data-testid="summary-cancelled"]'), "6")
        self.assertEqual(page.eval_on_selector_all('[data-testid="orders-status"] option', "e => e.map(o => o.value)"),
                         ["", "placed", "dispatched", "picked_up", "delivered", "cancelled"])
        two = [c for c in mock_server.H.couriers if any(s["action"] == "second_pickup" for s in c["route"])][0]
        want = " > ".join("%s %s" % (s["action"], s["order_id"]) for s in two["route"])
        self.assertIn("second_pickup ord-", want)
        self.assertEqual(page.inner_text('[data-testid="courier-%s-route"]' % two["courier_id"]), want)
        self.assertEqual(page.text_content('[data-testid="courier-%s-route"]' % two["courier_id"]), want)
        self.assertEqual(page.inner_text('[data-testid="order-ord-0000040-courier"]'), "")
        self.assertEqual(page.eval_on_selector_all('[data-testid="orders"] > *', "e => e.length"), 50)
        self.assertEqual(page.eval_on_selector_all('[data-testid="couriers"] > *', "e => e.length"), 12)
        self.assertEqual(page.eval_on_selector_all("b,i,img,script[src],link", "e => e.length"), 0)
        self.assertTrue(all(u.startswith("http://127.0.0.1:%d/" % PORT) for u in self.requests), self.requests)

    def test_cancelled_filter_shows_the_cancelled_orders(self):
        page = self.open()
        page.wait_for_selector('[data-testid="summary-at"]')
        page.select_option('[data-testid="orders-status"]', "cancelled")
        page.wait_for_function("document.querySelectorAll('[data-testid=orders] > *').length === 6")
        self.assertEqual(page.eval_on_selector_all('[data-testid="orders"] > *', "e => e.length"), 6)
        self.assertEqual(page.inner_text('[data-testid="order-ord-0000061-status"]'), "cancelled")

    def test_courier_token_is_an_error_with_no_day(self):
        page = self.open("demo-courier")
        page.wait_for_selector('[data-testid="console-error"]')
        self.assertEqual(page.eval_on_selector_all('[data-testid="couriers"] > *', "e => e.length"), 0)
        self.assertFalse(page.is_visible('[data-testid="summary-at"]'))


if __name__ == "__main__":
    unittest.main()
