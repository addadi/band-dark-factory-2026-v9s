"""Console (GET /console) through headless Chromium (Playwright from the kickoff venv). Skipped when no browser/venv is available."""
import json, os, subprocess
from lib import *

HERE = os.path.dirname(os.path.abspath(__file__))
VENV_PY = os.environ.get("CONSOLE_PY") or "/home/guy/src/tlv-buildathon-2026/.venv/bin/python"
_CACHE = {}

def base_url():
    return "http://%s:%d" % BASE

def run_scenario(name):
    if not os.path.exists(VENV_PY):
        raise Skip("no python with playwright at %s (CONSOLE_PY)" % VENV_PY)
    if name in _CACHE: return _CACHE[name]
    env = dict(os.environ, PLAYWRIGHT_BROWSERS_PATH=os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/home/guy/.cache/ms-playwright"))
    p = subprocess.run([VENV_PY, "-I", os.path.join(HERE, "console_check.py"), base_url(), name], capture_output=True, text=True, timeout=240, env=env)
    try:
        res = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:
        raise Fail("console driver failed: %s %s" % (p.stdout[-300:], p.stderr[-500:]))
    _CACHE[name] = res
    return res

def day_world():
    """12 couriers (capacities 1..4), many orders: every order status, multi-stop routes, > 50 orders"""
    b = reset_body(ncouriers=12, caps=[1, 2, 3, 4, 2, 1, 4, 3, 2, 1, 4, 2], shifts=[None, (3600, 28800), None, None, (0, 99999), None, (1200, 3000), None, None, (0, 1), None, (5, 100000)])
    need(call("POST", "/_test/reset", b)[0] == 204, "reset")
    placed = []
    for i in range(70):
        r = place(100 + i * 3, rid="r%d" % (1 + i % 3), drop=(10 + i % 7, 12 + (i * 3) % 9) if i % 3 == 0 else ((200 + i % 5, 200 + i % 4) if i % 3 == 1 else (i % 6, i % 5)), price=2500 + 37 * i, cust=1 + i % 2)
        if r[0] == 201: placed.append(r[1]["order"])
    # stage 4: some cancelled orders, one two-restaurant order (second_pickup in a route), one courier offline
    for i in range(3):
        r = place(100 + 70 * 3 + 10 + i, rid="r1", drop=(12, 13 + i), cust=1, price=3000 + i, extra={"scheduled_for": 90000 + i})
        if r[0] == 201 and r[1]["order"]["status"] == "placed":
            call("POST", "/orders/%s/cancel" % r[1]["order"]["order_id"], {"at": 100 + 70 * 3 + 20 + i}, utok(1))
    r = place(100 + 70 * 3 + 30, rid="r1", drop=(12, 12), cust=2, price=5000, extra={"second_restaurant_id": "r3"})
    if r[0] == 201: placed.append(r[1]["order"])
    # finish some orders so every status exists
    cs = call("GET", "/couriers", token=OPS)[1]["couriers"]
    at = 100 + 70 * 3 + 2000
    done = 0
    for c in cs:
        if done >= 3 or not c["route"]: continue
        s = c["route"][0]; o = next(x for x in placed if x["order_id"] == s["order_id"])
        if s["action"] != "pickup": continue
        i = int(c["courier_id"][1:])
        at = max(at, o["ready_at"]) + 1
        if report(i, "picked_up", s["order_id"], at)[0] != 200: continue
        nxt = call("GET", "/couriers/%s" % c["courier_id"], token=OPS)[1]["route"]
        if nxt and nxt[0]["action"] == "dropoff":
            at += 400
            report(i, "delivered", nxt[0]["order_id"], at); done += 1
    return placed

def console_check(scen, name, world=None):
    if world: world()
    res = run_scenario(scen)
    need(name in res, "console check %s did not run: %s" % (name, res))
    need(res[name] == "", "console: %s" % res[name])

@check("S2con.page-served-and-self-contained", "Console: GET /console serves a page from the service itself, loading nothing from another host; exposes the data-testid controls")
def _():
    console_check("day", "page-served-and-self-contained", day_world)

for _n, _c in (("nothing-shown-before-open", "Before console-open succeeds the page shows no summary, courier or order"),
               ("wrong-token-error-and-no-day", "console-error is visible, with a message, when the token is not the ops token; no part of the day is shown with it"),
               ("good-token-shows-day", "console-open reads the day: summary fields as plain decimal integers, courier rows in courier_id order with status/load/route text, first 50 orders"),
               ("bad-then-good-clears-error", "console-error is absent or hidden after a successful open"),
               ("good-then-bad-hides-day", "A failed open after a good one shows console-error and no part of the day"),
               ("order-filter-select", "orders-status has five options (empty + four statuses); choosing one shows the matching orders (first 50, in GET /orders order)"),
               ("refresh-keeps-token-and-filter-and-updates", "console-refresh reads the day again keeping the token and the order filter"),
               ("no-foreign-requests-no-page-errors", "Console loads nothing from any other host; no page errors")):
    def _mk(n=_n, c=_c):
        @check("S2con." + n, "Console: " + c)
        def _f(): console_check("day", n, day_world)
    _mk()

@check("S3con.shift-column", "Console (stage 3): courier-{courier_id}-shift shows the courier's shift as 3600-28800 and is empty for a courier without one (every courier row, every refresh)")
def _():
    console_check("day", "good-token-shows-day", day_world)
    b = reset_body(ncouriers=3, shifts=[(3600, 28800), None, (0, 1)])
    need(call("POST", "/_test/reset", b)[0] == 204, "reset")
    console_check("empty", "empty-day")

@check("S4con.cancelled-option-second-pickup-summary-cancelled", "Console (stage 4): orders-status has a sixth option cancelled (choosing it shows the cancelled orders); a second pickup appears in courier-{id}-route as `second_pickup o4`; summary-cancelled shows the summary's cancelled as a plain decimal integer")
def _():
    day_world()
    s = call("GET", "/summary", token=OPS)[1]
    cs = call("GET", "/couriers", token=OPS)[1]["couriers"]
    if s["cancelled"] < 1: raise Skip("no cancelled order in the world (policy dependent)")
    if not any(x["action"] == "second_pickup" for c in cs for x in c["route"]): raise Skip("no courier route with a second pickup in the world (policy dependent)")
    for n in ("order-filter-select", "good-token-shows-day", "refresh-keeps-token-and-filter-and-updates"):
        console_check("day", n)

@check("S2con.empty-day", "Console: an empty day shows zero summary, idle courier rows and no order rows")
def _():
    reset(ncouriers=3)
    console_check("empty", "empty-day")

@check("S2con.ids-are-text-not-html", "Console: ids are shown as text (a courier id containing markup is not rendered as HTML)")
def _():
    b = reset_body(ncouriers=2)
    b["couriers"][0]["courier_id"] = "x<i>y</i>"
    need(call("POST", "/_test/reset", b)[0] == 204, "reset")
    console_check("escape", "ids-are-text-not-html")

@check("S2con.mobile-viewport", "Console: usable on a 375 px wide viewport (no horizontal overflow, controls inside the viewport)")
def _():
    day_world()
    console_check("mobile", "mobile-no-horizontal-scroll-and-usable")
