"""Playwright checks of GET /console. Run with the kickoff venv python: console_check.py <base-url> <scenario>.
Prints one JSON object {check-name: "" (pass) | "message" (fail)}. Stdlib + playwright only. Chromium: PLAYWRIGHT_BROWSERS_PATH or /usr/bin/chromium."""
import json, os, re, sys, urllib.request
from playwright.sync_api import sync_playwright

BASE = sys.argv[1].rstrip("/")
OPS = "ops-tok"
RES = {}

def api(method, path, body=None, token=OPS, key=None):
    h = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    if key: h["Idempotency-Key"] = key
    rq = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        with urllib.request.urlopen(rq, timeout=5) as r: return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return json.loads(e.read() or b"null")

def check(name):
    def deco(fn):
        try:
            fn(); RES[name] = ""
        except AssertionError as e:
            RES[name] = str(e) or "assertion failed"
        except Exception as e:
            RES[name] = "%s: %s" % (type(e).__name__, str(e)[:300])
        return fn
    return deco

def tid(p, t): return p.locator('[data-testid="%s"]' % t)
def txt(p, t): return tid(p, t).first.inner_text().strip()
def visible(p, t):
    l = tid(p, t)
    return l.count() > 0 and l.first.is_visible()

def open_console(p, token=OPS):
    p.goto(BASE + "/console")
    tid(p, "console-token").fill(token)
    tid(p, "console-open").click()

def settle(p, ms=800):
    p.wait_for_timeout(ms)

def wait_summary(p, timeout=5000):
    p.wait_for_function("() => { const e = document.querySelector('[data-testid=\"summary-at\"]'); return e && e.innerText.trim() !== '' }", timeout=timeout)

def no_day(p):
    assert not visible(p, "summary-at") or txt(p, "summary-at") == "", "summary shown: %r" % txt(p, "summary-at")
    for t in ("summary-accepted", "summary-delivered", "summary-value"):
        assert not visible(p, t) or txt(p, t) == "", "%s shown" % t
    cont = tid(p, "couriers")
    assert cont.count() == 0 or cont.first.locator(":scope > *").count() == 0, "courier rows shown"
    cont = tid(p, "orders")
    assert cont.count() == 0 or cont.first.locator(":scope > *").count() == 0, "order rows shown"

def route_text(route): return " > ".join("%s %s" % (s["action"], s["order_id"]) for s in route)

def expected_orders(status=""):
    q = "/orders?limit=50" + ("&status=" + status if status else "")
    return api("GET", q)["orders"]

def check_day(p, label=""):
    s = api("GET", "/summary")
    for k in ("at", "accepted", "delivered", "value", "cancelled"):
        t = txt(p, "summary-" + k)
        assert re.fullmatch(r"-?\d+", t), "summary-%s %r is not a plain decimal integer" % (k, t)
        assert int(t) == s[k], "summary-%s shows %s expected %s" % (k, t, s[k])
    cs = api("GET", "/couriers")["couriers"]
    rows = tid(p, "couriers").first.locator(":scope > *")
    assert rows.count() == len(cs), "courier rows %d expected %d" % (rows.count(), len(cs))
    for i, c in enumerate(cs):
        cid = c["courier_id"]
        assert rows.nth(i).get_attribute("data-testid") == "courier-" + cid, "courier row %d is %s expected courier-%s" % (i, rows.nth(i).get_attribute("data-testid"), cid)
        assert txt(p, "courier-%s-status" % cid) == c["status"], "courier %s status %r vs %s" % (cid, txt(p, "courier-%s-status" % cid), c["status"])
        assert txt(p, "courier-%s-load" % cid) == "%d/%d" % (len(c["order_ids"]), c["capacity"]), "courier %s load %r vs %d/%d" % (cid, txt(p, "courier-%s-load" % cid), len(c["order_ids"]), c["capacity"])
        assert txt(p, "courier-%s-route" % cid) == route_text(c["route"]), "courier %s route %r vs %r" % (cid, txt(p, "courier-%s-route" % cid), route_text(c["route"]))
        want = "%d-%d" % (c["shift"]["start"], c["shift"]["end"]) if c.get("shift") else ""
        assert tid(p, "courier-%s-shift" % cid).count() == 1, "courier %s has no courier-%s-shift element" % (cid, cid)
        assert txt(p, "courier-%s-shift" % cid) == want, "courier %s shift %r vs %r (stage 3: shown as 3600-28800, empty without a shift)" % (cid, txt(p, "courier-%s-shift" % cid), want)
    sel = tid(p, "orders-status").first.input_value()
    eo = expected_orders(sel)
    orows = tid(p, "orders").first.locator(":scope > *")
    assert orows.count() == len(eo), "order rows %d expected %d (filter %r)" % (orows.count(), len(eo), sel)
    for i, o in enumerate(eo):
        assert orows.nth(i).get_attribute("data-testid") == "order-" + o["order_id"], "order row %d is %s expected order-%s" % (i, orows.nth(i).get_attribute("data-testid"), o["order_id"])
        assert txt(p, "order-%s-status" % o["order_id"]) == o["status"], "order %s status" % o["order_id"]
        assert txt(p, "order-%s-courier" % o["order_id"]) == (o["courier_id"] or ""), "order %s courier %r vs %r" % (o["order_id"], txt(p, "order-%s-courier" % o["order_id"]), o["courier_id"])

def main():
    scen = sys.argv[2]
    with sync_playwright() as pw:
        try:
            b = pw.chromium.launch()
        except Exception:
            b = pw.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
        ctx = b.new_context(viewport={"width": 1280, "height": 900})
        foreign = []
        ctx.on("request", lambda r: foreign.append(r.url) if not r.url.startswith(BASE) and not r.url.startswith("data:") and not r.url.startswith("blob:") else None)
        p = ctx.new_page()
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))

        if scen == "day":
            @check("page-served-and-self-contained")
            def _():
                r = p.goto(BASE + "/console")
                assert r.status == 200, "GET /console -> %s" % r.status
                assert "text/html" in (r.headers.get("content-type") or ""), "content-type %s" % r.headers.get("content-type")
                html = p.content()
                for m in re.findall(r'(?:src|href)=["\'](https?://[^"\']+)', html):
                    assert m.startswith(BASE), "page loads from another host: %s" % m
                for t in ("console-token", "console-open", "console-refresh", "orders-status"):
                    assert tid(p, t).count() == 1, "missing data-testid %s" % t
            @check("nothing-shown-before-open")
            def _():
                p.goto(BASE + "/console"); settle(p, 300); no_day(p)
                assert not visible(p, "console-error"), "error shown before anything was done"
            @check("wrong-token-error-and-no-day")
            def _():
                for tok in ("nope", "tk-c1", "tk-u1", ""):
                    open_console(p, tok); settle(p)
                    assert visible(p, "console-error") and txt(p, "console-error") != "", "token %r: no visible console-error message" % tok
                    no_day(p)
            @check("good-token-shows-day")
            def _():
                open_console(p, OPS); wait_summary(p); settle(p, 400)
                assert not visible(p, "console-error"), "console-error visible with the ops token"
                check_day(p)
            @check("bad-then-good-clears-error")
            def _():
                open_console(p, "nope"); settle(p)
                assert visible(p, "console-error")
                tid(p, "console-token").fill(OPS); tid(p, "console-open").click(); wait_summary(p); settle(p, 300)
                assert not visible(p, "console-error"), "console-error still visible after a successful open"
                check_day(p)
            @check("good-then-bad-hides-day")
            def _():
                open_console(p, OPS); wait_summary(p)
                tid(p, "console-token").fill("nope"); tid(p, "console-open").click(); settle(p)
                assert visible(p, "console-error"), "no error"
                no_day(p)
            @check("order-filter-select")
            def _():
                open_console(p, OPS); wait_summary(p)
                vals = tid(p, "orders-status").first.locator("option").evaluate_all("els => els.map(e => e.value)")
                assert vals == ["", "placed", "dispatched", "picked_up", "delivered", "cancelled"], "options %s (stage 4: a sixth option, cancelled)" % vals
                for v in ("dispatched", "picked_up", "delivered", "placed", "cancelled", ""):
                    tid(p, "orders-status").first.select_option(v); settle(p, 500)
                    check_day(p)
            @check("refresh-keeps-token-and-filter-and-updates")
            def _():
                open_console(p, OPS); wait_summary(p)
                tid(p, "orders-status").first.select_option("dispatched"); settle(p, 500)
                s0 = api("GET", "/summary")
                api("POST", "/ticks", {"at": s0["at"] + 777}, key="console-t1")
                tid(p, "console-refresh").click(); settle(p, 700)
                assert not visible(p, "console-error"), "refresh lost the token (console-error shown)"
                assert tid(p, "orders-status").first.input_value() == "dispatched", "refresh lost the filter"
                assert txt(p, "summary-at") == str(s0["at"] + 777), "summary-at %r after refresh, expected %d" % (txt(p, "summary-at"), s0["at"] + 777)
                check_day(p)
            @check("no-foreign-requests-no-page-errors")
            def _():
                assert not foreign, "requests to another host or scheme: %s" % foreign[:3]
                assert not errors, "page errors: %s" % errors[:2]
        elif scen == "empty":
            @check("empty-day")
            def _():
                open_console(p, OPS); wait_summary(p); settle(p, 300)
                assert not visible(p, "console-error")
                check_day(p)
                assert tid(p, "orders").first.locator(":scope > *").count() == 0, "no orders: no rows"
                assert txt(p, "summary-value") == "0" and txt(p, "summary-accepted") == "0"
        elif scen == "escape":
            @check("ids-are-text-not-html")
            def _():
                open_console(p, OPS); wait_summary(p); settle(p, 400)
                assert p.locator("couriers i, [data-testid=couriers] i, [data-testid=orders] i").count() == 0, "an id was rendered as HTML"
                assert "x<i>y</i>" in tid(p, "couriers").first.inner_text(), "courier id not shown literally: %r" % tid(p, "couriers").first.inner_text()[:80]
                check_day(p)
        elif scen == "mobile":
            @check("mobile-no-horizontal-scroll-and-usable")
            def _():
                p.set_viewport_size({"width": 375, "height": 800})
                open_console(p, OPS); wait_summary(p); settle(p, 400)
                sw = p.evaluate("document.documentElement.scrollWidth"); iw = p.evaluate("window.innerWidth")
                assert sw <= iw + 2, "horizontal overflow: scrollWidth %d > innerWidth %d" % (sw, iw)
                for t in ("console-token", "console-open", "console-refresh", "orders-status"):
                    bb = tid(p, t).first.bounding_box()
                    assert bb and bb["width"] > 0 and bb["x"] >= -1 and bb["x"] + bb["width"] <= iw + 2, "%s outside the viewport: %s" % (t, bb)
        b.close()
    print(json.dumps(RES))

main()
