"""§9 money, ledger, summary, value."""
from lib import *

RLOC = {"r1": (10, 12), "r2": (200, 200), "r3": (0, 0)}

def run_order(at, rid="r1", drop=(30, 18), price=8400, cust=1, pickup_delay=0, deliver_at=None, deliver_after=None, n=3):
    """Place one order on the current state, get it dispatched, pick up, deliver. Returns (order, courier idx, delivered_at)."""
    r = place(at, rid=rid, drop=drop, price=price, cust=cust)
    need(r[0] == 201, "need acceptance, got %s %s" % (r[0], r[1]))
    o = r[1]["order"]; now = at
    ds = r[1]["dispatches"]
    while not ds:
        now += 60
        t = tick(now); need(t[0] == 200, t[1]); ds = t[1]["dispatches"]
        need(now < o["promised_by"] + 3600, "order never dispatched")
    d = [x for x in ds if x["order_id"] == o["order_id"]]
    need(d, "dispatches %s do not name the order" % ds)
    c = int(d[0]["courier_id"][1:])
    pat = max(now, o["ready_at"]) + pickup_delay
    need(report(c, "picked_up", o["order_id"], pat)[0] == 200, "picked_up")
    dat = deliver_at if deliver_at is not None else pat + travel(RLOC[rid], drop) + (deliver_after or 0)
    r = report(c, "delivered", o["order_id"], dat)
    need(r[0] == 200, "delivered %s" % (r[1],))
    return o, c, dat

def summ():
    r = call("GET", "/summary", token=OPS)
    need(r[0] == 200, "summary %s %s" % (r[0], r[1]))
    return r[1]

def ledger(q=""):
    r = call("GET", "/ledger" + q, token=OPS)
    return r

@check("R9.split-formula", "§9 restaurant=floor(price*70/100); courier=min(600+10*blocks, price-restaurant); platform=rest; spec example 8400 -> 5880/860/1660")
def _():
    cases = [  # price, rid, drop
        (8400, "r1", (30, 18)), (1000, "r1", (30, 18)), (1001, "r3", (0, 0)), (1999, "r3", (1, 0)), (2000, "r3", (0, 5)),
        (3333, "r2", (399, 399)), (100000, "r2", (399, 399)), (99999, "r1", (399, 0)), (1429, "r3", (10, 10)), (4500, "r3", (0, 0)),
        (1000, "r2", (200, 200)),
    ]
    for price, rid, drop in cases:
        reset(ncouriers=3)
        at = 100
        o, c, dat = run_order(at, rid=rid, drop=drop, price=price)
        rx, ry = RLOC[rid]
        rest = price * 70 // 100
        blocks = abs(rx - drop[0]) + abs(ry - drop[1])
        cour = min(600 + 10 * blocks, price - rest)
        plat = price - rest - cour
        e = ledger("?limit=200")[1]["entries"][-1]
        need(e == {"order_id": o["order_id"], "courier_id": "c%d" % c, "restaurant_id": rid, "second_restaurant_id": None, "price": price, "second_restaurant": 0,
                   "restaurant": rest, "courier": cour, "platform": plat},
             "price %s %s->%s: ledger %s expected rest=%s cour=%s plat=%s" % (price, rid, drop, e, rest, cour, plat))
        s = summ()
        L = ledger("?limit=200")[1]["entries"]
        need(s["restaurant_total"] == rest and s["courier_total"] == cour and s["platform_total"] == plat and len(L) == 1, "totals are sums over the ledger %s" % s)

@check("R9.ledger-order-and-paging", "§9 ledger: one entry per delivered order, in the order delivered reports were accepted; limit/after")
def _():
    reset(ncouriers=3)
    # place A,B,C; deliver in order C, A, B
    os_ = []
    for i, (rid, drop) in enumerate([("r1", (11, 12)), ("r2", (201, 200)), ("r3", (1, 1))]):
        r = place(100 + i, rid=rid, drop=drop, price=3000 + i)
        need(r[0] == 201, r[1]); os_.append(r[1]["order"])
    t = tick(110); need(t[0] == 200, "tick")
    disp = {}
    for r in (t,):
        for d in r[1]["dispatches"]: disp[d["order_id"]] = d["courier_id"]
    # collect earlier dispatches too
    for o in os_:
        od = get_order(o["order_id"])[1]
        need(od["status"] == "dispatched", "3 couriers, 3 orders: all dispatched, got %s" % od["status"])
        disp[o["order_id"]] = od["courier_id"]
    need(ledger()[1] == {"entries": [], "has_more": False}, "empty ledger %s" % (ledger()[1],))
    order = [2, 0, 1]
    at = 1000
    for k in order:
        o = os_[k]; c = int(disp[o["order_id"]][1:])
        need(report(c, "picked_up", o["order_id"], at)[0] == 200, "pickup")
        at += 5
        need(report(c, "delivered", o["order_id"], at)[0] == 200, "deliver")
        at += 5
    L = ledger()[1]
    need([e["order_id"] for e in L["entries"]] == [os_[k]["order_id"] for k in order] and L["has_more"] is False, "ledger order %s" % L)
    ids = [e["order_id"] for e in L["entries"]]
    r = ledger("?limit=2")[1]
    need([e["order_id"] for e in r["entries"]] == ids[:2] and r["has_more"] is True, "limit 2 %s" % r)
    r = ledger("?limit=2&after=" + ids[1])[1]
    need([e["order_id"] for e in r["entries"]] == ids[2:] and r["has_more"] is False, "after second %s" % r)
    r = ledger("?limit=3")[1]
    need(len(r["entries"]) == 3 and r["has_more"] is False, "limit == count: has_more false")
    r = ledger("?after=" + ids[2])[1]
    need(r == {"entries": [], "has_more": False}, "after last %s" % r)
    for q in ("?limit=0", "?limit=201", "?limit=x", "?limit=-3", "?after=nope", "?after=", "?after=" + os_[0]["order_id"] + "zz"):
        err(ledger(q), 422, "validation_failed")

@check("R9.ledger-after-undelivered-order", "§9/R1-4 ledger after must name an order with a ledger entry; an undelivered or unknown order is 422")
def _():
    reset(ncouriers=2)
    o1, c, _d = run_order(100, rid="r3", drop=(1, 1))
    r = place(_d + 1, rid="r3", drop=(2, 2)); need(r[0] == 201, r[1])
    err(ledger("?after=" + r[1]["order"]["order_id"]), 422, "validation_failed")

@check("R9.ledger-default-limit-50", "§9 ledger limit default 50, max 200")
def _():
    reset(ncouriers=2)
    at = 100
    for i in range(53):
        o, c, at = run_order(at, rid="r3", drop=(i % 7, 1), price=1000 + i, cust=1 + i % 2)
        at += 1
    r = ledger()[1]
    need(len(r["entries"]) == 50 and r["has_more"] is True, "default limit 50: got %d has_more %s" % (len(r["entries"]), r["has_more"]))
    r2 = ledger("?limit=200")[1]
    need(len(r2["entries"]) == 53 and r2["has_more"] is False, "limit 200: %d" % len(r2["entries"]))
    r3 = ledger("?after=" + r["entries"][-1]["order_id"])[1]
    need(len(r3["entries"]) == 3 and r3 == {"entries": r2["entries"][50:], "has_more": False}, "tail page")

@check("R9.split-exactly-once", "§1.5 split exactly once: a repeated delivered report adds no second ledger entry")
def _():
    reset(ncouriers=2)
    o, c, dat = run_order(100, rid="r3", drop=(1, 1))
    err(report(c, "delivered", o["order_id"], dat + 1), 409, "wrong_order")
    L = ledger("?limit=200")[1]["entries"]
    need(len(L) == 1 and L[0]["order_id"] == o["order_id"], "one entry: %s" % L)
    need(summ()["delivered"] == 1, "delivered count")

@check("R9.summary-empty", "§9 GET /summary after reset: at 0 and zeros")
def _():
    reset()
    need(summ() == {"at": 0, "accepted": 0, "delivered": 0, "value": 0, "cancelled": 0, "restaurant_total": 0, "courier_total": 0, "platform_total": 0}, "summary %s" % summ())

@check("R9.summary-at-and-accepted", "§9 summary is as of the highest accepted at; accepted counts accepted orders (refusals excluded)")
def _():
    reset()
    r = place(500)
    s = summ()
    need(s["at"] == 500, "at after order: %s" % s)
    need(s["accepted"] == (1 if r[0] == 201 else 0), "accepted %s" % s)
    tick(900)
    need(summ()["at"] == 900, "at after tick")
    err(tick(10), 409, "stale_time")
    need(summ()["at"] == 900, "stale refusal changes nothing")
    err(call("POST", "/orders", {"restaurant_id": "x", "dropoff": {"x": 1, "y": 1}, "price": 2000, "at": 5000}, utok(1)), 422, "validation_failed")
    need(summ()["at"] == 900, "422 does not raise at")

def _value_case(price, late_offset, rid="r3", drop=(1, 1)):
    """Deliver exactly late_offset seconds after promised_by; return (summary_value)."""
    reset(ncouriers=2)
    r = place(100, rid=rid, drop=drop, price=price)
    need(r[0] == 201, r[1]); o = r[1]["order"]
    ds = r[1]["dispatches"]
    if not ds:
        t = tick(160); need(t[0] == 200 and t[1]["dispatches"], "dispatch by tick"); ds = t[1]["dispatches"]
    c = int(ds[0]["courier_id"][1:])
    at = o["promised_by"] + late_offset
    pat = max(o["ready_at"], 160)
    pat = min(pat, at)  # pick up before delivering
    need(pat >= o["ready_at"], "case needs delivery after ready_at")
    need(report(c, "picked_up", o["order_id"], pat)[0] == 200, "pickup")
    need(report(c, "delivered", o["order_id"], at)[0] == 200, "delivered")
    return summ(), o

@check("R9.value-table-delivered", "§9 value of delivered: late<=0 price; 0<late<=1800 floor(price*(1800-late)/1800); late>1800 -floor(price/2)")
def _():
    for price in (1000, 8400, 99999):
        for late in (-500, -1, 0, 1, 2, 900, 1799, 1800, 1801, 5000):
            s, o = _value_case(price, late)
            if late <= 0: exp = price
            elif late <= 1800: exp = price * (1800 - late) // 1800
            else: exp = -(price // 2)
            need(s["value"] == exp and s["delivered"] == 1 and s["accepted"] == 1, "price %s late %s: value %s expected %s (%s)" % (price, late, s["value"], exp, s))

@check("R9.value-undelivered-past-grace", "§9 accepted and undelivered when the latest at is past promised_by+1800: -floor(price/2); not before")
def _():
    for price in (1000, 8401, 99999):
        reset(ncouriers=1)
        r = place(100, rid="r3", drop=(1, 1), price=price); need(r[0] == 201, r[1])
        o = r[1]["order"]
        pb = o["promised_by"]
        if not r[1]["dispatches"]:
            need(tick(160)[1]["dispatches"], "dispatch")
        need(summ()["value"] == 0, "no value yet")
        need(tick(pb + 1800)[0] == 200, "tick")
        s = summ(); need(s["value"] == 0 and s["at"] == pb + 1800, "at promised_by+1800 is not past: %s" % s)
        need(tick(pb + 1801)[0] == 200, "tick")
        s = summ(); need(s["value"] == -(price // 2) and s["delivered"] == 0 and s["accepted"] == 1, "past: expected %s got %s" % (-(price // 2), s))
        # delivering afterwards does not change that value
        pat = pb + 1900
        need(report(1, "picked_up", o["order_id"], pat)[0] == 200, "pickup")
        need(report(1, "delivered", o["order_id"], pat + 20)[0] == 200, "deliver")
        s = summ(); need(s["value"] == -(price // 2) and s["delivered"] == 1, "late delivery after: %s" % s)

@check("R9.value-undelivered-value-fixed-sum", "§9 the value is summed over several orders, refusals contribute 0")
def _():
    reset(ncouriers=3)
    tot = 0
    at = 100
    o1, c1, d1 = run_order(at, rid="r3", drop=(1, 1), price=4000)       # on time
    tot += 4000
    need(summ()["value"] == tot, "after one")
    o2, c2, d2 = run_order(d1 + 5, rid="r3", drop=(2, 2), price=5000, deliver_after=0)
    tot += 5000
    need(summ()["value"] == tot and summ()["accepted"] == 2 and summ()["delivered"] == 2, "sum %s" % summ())

@check("R9.summary-forbidden-callers", "§5 summary and ledger are ops-only")
def _():
    reset()
    for p in ("/summary", "/ledger"):
        for t in (utok(1), ctok(1)):
            err(call("GET", p, token=t), 403, "forbidden")
        err(call("GET", p), 401, "unauthenticated")
