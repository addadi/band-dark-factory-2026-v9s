"""Render every console state at 390, 820 and 1440 px in headless Chromium.
usage: python demo/screens.py BASE_URL EMPTY_BASE_URL TOKEN OUT_DIR [--offline-url URL]
needs playwright (PLAYWRIGHT_BROWSERS_PATH=/home/guy/.cache/ms-playwright). BASE_URL is a service or
demo/mock_server.py with a populated day; EMPTY_BASE_URL one with an empty day."""
import os
import sys
import urllib.request

from playwright.sync_api import sync_playwright

base, empty_base, token, out = sys.argv[1:5]
os.makedirs(out, exist_ok=True)
SIZES = [(390, 844), (820, 1100), (1440, 1000)]


def tid(page, name):
    return page.locator('[data-testid="%s"]' % name)


def shot(page, state, w):
    page.screenshot(path=os.path.join(out, "%s-%d.png" % (state, w)), full_page=False)


with sync_playwright() as pw:
    exe = os.environ.get("CHROMIUM_PATH")  # e.g. /usr/bin/chromium when no playwright browser is installed
    browser = pw.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if exe else pw.chromium.launch()
    for w, h in SIZES:
        ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)
        page = ctx.new_page()
        # locked
        page.goto(base + "/console")
        shot(page, "1-locked", w)
        # token error (no part of the day shown)
        tid(page, "console-token").fill("not-the-token")
        tid(page, "console-open").click()
        tid(page, "console-error").wait_for()
        shot(page, "2-token-error", w)
        # loading (delay the summary)
        def slow(route):
            import time
            time.sleep(1.2)
            route.continue_()
        page.route("**/summary", slow)
        tid(page, "console-token").fill(token)
        tid(page, "console-open").click()
        page.wait_for_timeout(400)
        shot(page, "3-loading", w)
        tid(page, "summary-at").wait_for(timeout=10000)
        page.unroute("**/summary")
        # ready
        shot(page, "4-ready", w)
        # filtered
        page.select_option('[data-testid="orders-status"]', "placed")
        page.wait_for_timeout(500)
        shot(page, "5-filtered-placed", w)
        # keyboard focus on a control
        tid(page, "console-token").focus()
        page.keyboard.press("Tab")
        shot(page, "6-focus", w)
        # unreachable after ready
        req = urllib.request.Request(base + "/_mock/offline?on=1", method="POST")
        try:
            urllib.request.urlopen(req)
            tid(page, "console-refresh").click()
            page.wait_for_timeout(600)
            shot(page, "7-unreachable", w)
            urllib.request.urlopen(urllib.request.Request(base + "/_mock/offline?on=0", method="POST"))
        except Exception:
            pass
        ctx.close()
        # empty day
        ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)
        page = ctx.new_page()
        page.goto(empty_base + "/console")
        tid(page, "console-token").fill(token)
        tid(page, "console-open").click()
        tid(page, "summary-at").wait_for(timeout=10000)
        shot(page, "8-empty", w)
        ctx.close()
    browser.close()
print("done", out)
