"""Capture the shipped console (real service, demo/seed.py day) at 390, 820 and 1440 px in every state:
before open, error token, opened, each order filter, refresh keeping token and filter.
usage: python demo/real_screens.py BASE_URL OUT_DIR [TOKEN]   (CHROMIUM_PATH=/usr/bin/chromium if no playwright browser)"""
import os
import sys

from playwright.sync_api import sync_playwright

base, out = sys.argv[1:3]
token = sys.argv[3] if len(sys.argv) > 3 else "ops-secret"
os.makedirs(out, exist_ok=True)


def T(page, name):
    return page.locator('[data-testid="%s"]' % name)


with sync_playwright() as pw:
    exe = os.environ.get("CHROMIUM_PATH")
    browser = pw.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if exe else pw.chromium.launch()
    for w, h in [(390, 844), (820, 1100), (1440, 1000)]:
        page = browser.new_context(viewport={"width": w, "height": h}).new_page()
        shot = lambda name: page.screenshot(path=os.path.join(out, "%s-%d.png" % (name, w)))

        def orders_in_view():
            if w < 1100:
                page.evaluate("document.getElementById('h-orders').scrollIntoView()")
                page.wait_for_timeout(150)

        page.goto(base + "/console")
        shot("1-before-open")
        T(page, "console-token").fill("wrong-token")
        T(page, "console-open").click()
        T(page, "console-error").wait_for(state="visible")
        shot("2-error-token")
        T(page, "console-token").fill(token)
        T(page, "console-open").click()
        T(page, "summary-at").wait_for()
        page.wait_for_function("document.querySelector('[data-testid=summary-at]').textContent.length>0")
        page.wait_for_timeout(500)
        shot("3-opened")
        for st in ["placed", "dispatched", "picked_up", "delivered", "cancelled", ""]:
            T(page, "orders-status").select_option(st)
            page.wait_for_timeout(500)
            orders_in_view()
            shot("4-filter-%s" % (st or "all"))
        T(page, "orders-status").select_option("picked_up")
        page.wait_for_timeout(400)
        T(page, "console-refresh").click()
        page.wait_for_timeout(600)
        assert T(page, "console-token").input_value() == token
        assert T(page, "orders-status").input_value() == "picked_up"
        orders_in_view()
        shot("5-refresh-keeps-filter")
    browser.close()
print("done", out)
