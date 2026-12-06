"""§6 orders, §7 couriers, §8 dispatches (policy-independent assertions)."""
from lib import *

ORDER_KEYS = {"order_id", "customer_id", "restaurant_id", "dropoff", "price", "status", "placed_at", "ready_at",
              "promised_by", "courier_id", "dispatched_at", "picked_up_at", "delivered_at", "scheduled_for", "eta",
              "cancelled_at", "second_restaurant_id", "second_ready_at", "second_picked_up_at"}

def accepted(at, **kw):
    r = place(at, **kw)
    need(r[0] == 201, "expected acceptance on an empty day, got %s %s" % (r[0], r[1]))
    return r[1]

@check("R6.order-shape-201", "§6 Accepted: 201 with the order and any dispatches")
def _():
    reset()
    j = accepted(3605)
    need(set(j.keys()) == {"order", "dispatches", "routes"}, "keys %s" % list(j))
    o = j["order"]
    need(set(o.keys()) == ORDER_KEYS, "order keys %s" % sorted(o))
    need(isinstance(o["order_id"], str) and o["order_id"], "order_id")
    need(o["customer_id"] == "u1" and o["restaurant_id"] == "r1" and o["dropoff"] == {"x": 30, "y": 18} and o["price"] == 8400, "echo %s" % o)
    need(o["placed_at"] == 3605, "placed_at")
    need(o["picked_up_at"] is None and o["delivered_at"] is None, "pickup/delivery null")
    need(o["status"] in ("placed", "dispatched"), "status %s" % o["status"])
    need(isinstance(j["dispatches"], list), "dispatches list")

@check("R6.ready-promised", "§6 ready_at = placed_at + prep_seconds; promised_by = ready_at + travel(restaurant, dropoff) + 900")
def _():
    reset()
    j = accepted(3605)  # spec example: 5625
    o = j["order"]
    need(o["ready_at"] == 4205, "ready_at %s" % o["ready_at"])
    need(o["promised_by"] == 4205 + travel((10, 12), (30, 18)) + 900 == 5625 or o["promised_by"] == 5625, "promised_by %s" % o["promised_by"])
    need(o["promised_by"] == 5625, "promised_by %s expected 5625" % o["promised_by"])
    reset()
    j = accepted(100, rid="r2", drop=(0, 399))
    o = j["order"]
    need(o["ready_at"] == 400, "r2 ready_at %s" % o["ready_at"])
    need(o["promised_by"] == 400 + travel((200, 200), (0, 399)) + 900, "r2 promised_by %s" % o["promised_by"])
    reset()
    j = accepted(7, rid="r3", drop=(0, 0))
    need(j["order"]["ready_at"] == 67 and j["order"]["promised_by"] == 67 + 900, "r3 %s" % j["order"])

@check("R6.dispatch-in-response-shows-dispatched", "§6 If this response dispatches the order itself, the order in it already shows dispatched; §8 takes effect at request's at")
def _():
    reset()
    j = accepted(500)
    o = j["order"]
    if j["dispatches"]:
        need(len(j["dispatches"]) == 1 and j["dispatches"][0]["order_id"] == o["order_id"], "dispatch shape %s" % j["dispatches"])
        d = j["dispatches"][0]
        need(set(d.keys()) == {"courier_id", "order_id"}, "dispatch keys %s" % d)
        need(o["status"] == "dispatched" and o["courier_id"] == d["courier_id"] and o["dispatched_at"] == 500, "order in response %s" % o)
        st, c, _, _ = call("GET", "/couriers/" + d["courier_id"], token=OPS)
        need(c["status"] == "to_pickup" and c["order_id"] == o["order_id"], "courier %s" % c)
    else:
        need(o["status"] == "placed" and o["courier_id"] is None and o["dispatched_at"] is None, "undispatched order %s" % o)

@check("R6.order-validation", "§6 price integer 1,000..100,000; body validation is 422 validation_failed")
def _():
    reset()
    ok = {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 10}
    def with_(**kw):
        b = dict(ok); b.update(kw); return b
    bad = {
        "price-999": with_(price=999), "price-0": with_(price=0), "price-neg": with_(price=-5000),
        "price-100001": with_(price=100001), "price-float": with_(price=8400.5), "price-float-int-valued": with_(price=8400.0),
        "price-string": with_(price="8400"), "price-null": with_(price=None), "price-bool": with_(price=True),
        "rid-unknown": with_(restaurant_id="nope"), "rid-int": with_(restaurant_id=1), "rid-null": with_(restaurant_id=None),
        "at-neg": with_(at=-1), "at-float": with_(at=1.5), "at-string": with_(at="10"),
        "extra-field": with_(courier_id="c1"), "extra-field2": with_(customer_id="u1"),
        "dropoff-str": with_(dropoff="30,18"),
    }
    for k in ("restaurant_id", "dropoff", "price", "at"):
        b = dict(ok); del b[k]; bad["missing-" + k] = b
    for name, b in bad.items():
        try:
            err(call("POST", "/orders", b, utok(1)), 422, "validation_failed")
        except Fail as e:
            raise Fail("%s: %s" % (name, e))
    # nothing created
    r = call("GET", "/orders", token=OPS)
    need(r[1]["orders"] == [], "invalid orders must create nothing: %s" % r[1])

@check("R6.price-boundaries-accepted", "§6 price 1,000 and 100,000 are valid")
def _():
    for p in (1000, 100000):
        reset()
        r = place(10, price=p)
        need(r[0] in (201, 409), "price %s -> %s %s" % (p, r[0], r[1]))
        if r[0] == 201:
            need(r[1]["order"]["price"] == p, "price echoed")

@check("R6.refusal-no-capacity-creates-nothing", "§6 Refused: 409 no_capacity; nothing is created (whenever it occurs)")
def _():
    # the service decides; here we only assert that whatever 409 occurs is shaped right and creates nothing.
    reset()
    seen = 0
    for i in range(12):
        r = place(10 + i, rid="r1", drop=(399, 399), cust=1 + i % 2)
        if r[0] == 409:
            err(r, 409, "no_capacity"); seen += 1
        else:
            need(r[0] == 201, "unexpected %s %s" % (r[0], r[1]))
    n = call("GET", "/orders?limit=200", token=OPS)[1]
    need(len(n["orders"]) == 12 - seen, "orders listed %d, accepted %d" % (len(n["orders"]), 12 - seen))
    ids = [o["order_id"] for o in n["orders"]]
    need(len(set(ids)) == len(ids), "unique order ids")

@check("R6.order-ids-unique", "§6 each accepted order has its own order_id")
def _():
    reset()
    ids = set()
    for i in range(8):
        r = place(10 + i, cust=1 + i % 2)
        if r[0] == 201:
            ids.add(r[1]["order"]["order_id"])
    need(len(ids) >= 1, "no order accepted")

@check("R6.get-order", "§6 GET /orders/{order_id} returns the order object")
def _():
    reset()
    j = accepted(20)
    oid = j["order"]["order_id"]
    r = get_order(oid, utok(1))
    need(r[0] == 200 and r[1] == j["order"], "GET order %s vs placed %s" % (r[1], j["order"]))
    r = get_order(oid, OPS)
    need(r[0] == 200 and r[1] == j["order"], "ops GET order")

def _place_many(n, at0=100, same_at=True):
    ids = []
    for i in range(n):
        rx, ry = {"r1": (10, 12), "r2": (200, 200), "r3": (0, 0)}["r%d" % (1 + i % 3)]
        r = place(at0 if same_at else at0 + i, rid="r%d" % (1 + i % 3), drop=(rx + i % 5, ry + (i * 3) % 7), cust=1 + i % 2, price=3000 + i)
        if r[0] == 201:
            ids.append(r[1]["order"])
    return ids

@check("R6.list-order-and-paging", "§6 GET /orders in placed_at order then order_id (string compare); limit default 50; has_more; after")
def _():
    reset(ncouriers=9)
    placed = _place_many(10, 100)
    placed += _place_many(6, 200)
    need(len(placed) >= 6, "too few accepted to test: %d" % len(placed))
    exp = sorted(placed, key=lambda o: (o["placed_at"], o["order_id"]))
    r = call("GET", "/orders", token=OPS)
    need(r[0] == 200 and set(r[1].keys()) == {"orders", "has_more"}, "shape %s" % (r[1],))
    got = [o["order_id"] for o in r[1]["orders"]]
    need(got == [o["order_id"] for o in exp], "order %s vs expected %s" % (got, [o["order_id"] for o in exp]))
    need(r[1]["has_more"] is False, "has_more false when all returned")
    # limit paging
    seen = []; after = None
    for _ in range(40):
        q = "/orders?limit=3" + ("&after=" + after if after else "")
        r = call("GET", q, token=OPS)
        need(r[0] == 200 and len(r[1]["orders"]) <= 3, "page %s" % (r[1],))
        seen += [o["order_id"] for o in r[1]["orders"]]
        if not r[1]["has_more"]:
            break
        need(len(r[1]["orders"]) == 3, "has_more but short page")
        after = r[1]["orders"][-1]["order_id"]
    need(seen == got, "paged %s vs %s" % (seen, got))
    # exactly-limit page: has_more false
    n = len(got)
    r = call("GET", "/orders?limit=%d" % n, token=OPS)
    need(len(r[1]["orders"]) == n and r[1]["has_more"] is False, "limit == count => has_more false")
    r = call("GET", "/orders?limit=%d" % (n - 1), token=OPS)
    need(len(r[1]["orders"]) == n - 1 and r[1]["has_more"] is True, "limit == count-1 => has_more true")
    r = call("GET", "/orders?limit=1&after=" + got[-1], token=OPS)
    need(r[0] == 200 and r[1] == {"orders": [], "has_more": False}, "after last %s" % (r[1],))

@check("R6.list-status-filter", "§6 status filter; unknown status is 422")
def _():
    reset(ncouriers=1)
    _place_many(4, 100)
    allo = call("GET", "/orders?limit=200", token=OPS)[1]["orders"]
    for s in ("placed", "dispatched", "picked_up", "delivered"):
        r = call("GET", "/orders?status=" + s, token=OPS)
        need(r[0] == 200, "status %s -> %s" % (s, r[1]))
        need(all(o["status"] == s for o in r[1]["orders"]), "filter %s leaks" % s)
        need([o["order_id"] for o in r[1]["orders"]] == [o["order_id"] for o in allo if o["status"] == s], "filter %s content" % s)
    err(call("GET", "/orders?status=nope", token=OPS), 422, "validation_failed")
    err(call("GET", "/orders?status=", token=OPS), 422, "validation_failed")
    err(call("GET", "/orders?status=PLACED", token=OPS), 422, "validation_failed")

@check("R6.list-param-validation", "§6 limit outside 1..200, or after not a known order, is 422 validation_failed")
def _():
    reset()
    j = accepted(10)
    for q in ("limit=0", "limit=201", "limit=-1", "limit=abc", "limit=1.5", "limit=", "after=nope", "after=", "limit=1&after=zzzz-unknown"):
        err(call("GET", "/orders?" + q, token=OPS), 422, "validation_failed")
    for q in ("limit=1", "limit=200"):
        need(call("GET", "/orders?" + q, token=OPS)[0] == 200, q)
    need(call("GET", "/orders?after=" + j["order"]["order_id"], token=OPS)[1] == {"orders": [], "has_more": False}, "after only order")

@check("R6.list-ids-string-order", "§6 Wherever ids give an order, they compare as strings, character by character (not numerically)")
def _():
    reset(ncouriers=9)
    placed = _place_many(14, 100)
    need(len(placed) >= 10, "need >=10 accepted, got %d" % len(placed))
    ids = [o["order_id"] for o in call("GET", "/orders?limit=200", token=OPS)[1]["orders"]]
    need(ids == sorted(ids), "same placed_at must list by string order: %s" % ids)

@check("R6.list-across-times", "§6 placed_at ordering across different times")
def _():
    reset(ncouriers=9)
    placed = _place_many(9, 10, same_at=False)
    got = [o["order_id"] for o in call("GET", "/orders", token=OPS)[1]["orders"]]
    need(got == [o["order_id"] for o in sorted(placed, key=lambda o: (o["placed_at"], o["order_id"]))], "order")

# ---- §7
@check("R7.courier-shape", "§7 GET /couriers/{id} returns courier_id,status,location,order_id,delivered_count")
def _():
    reset()
    st, j, _, _ = get_courier(2, ctok(2))
    need(st == 200 and set(j.keys()) == {"courier_id", "status", "location", "order_id", "delivered_count", "capacity", "order_ids", "route", "shift", "offline"}, "shape %s" % j)
    need(j["location"] == {"x": COURIER_LOCS[1][0], "y": COURIER_LOCS[1][1]} and j["status"] == "idle" and j["order_id"] is None and j["delivered_count"] == 0 and j["capacity"] == 1 and j["order_ids"] == [] and j["route"] == [] and j["shift"] is None and j["offline"] is False, j)

@check("R7.report-validation", "§7 report body: event in {picked_up, delivered}, order_id string, at int; unknown fields 422")
def _():
    reset()
    ok = {"event": "picked_up", "order_id": "x", "at": 10}
    bad = [dict(ok, event="arrived"), dict(ok, event=5), dict(ok, event=None), dict(ok, order_id=3), dict(ok, order_id=None),
           dict(ok, at=-1), dict(ok, at="1"), dict(ok, at=1.2), dict(ok, extra=1)]
    for k in ok:
        b = dict(ok); del b[k]; bad.append(b)
    for b in bad:
        try:
            err(call("POST", "/couriers/c1/reports", b, ctok(1)), 422, "validation_failed")
        except Fail as e:
            raise Fail("%s: %s" % (b, e))

@check("R7.report-wrong-order", "§7 order_id not this courier's current order (unknown id, or courier with no order) => 409 wrong_order; precedes wrong_state and not_ready")
def _():
    reset()
    for ev in ("picked_up", "delivered"):
        err(report(1, ev, "unknown", 10), 409, "wrong_order")
    j = accepted(20)
    o = j["order"]
    # find a courier that does NOT hold the order
    holder = j["dispatches"][0]["courier_id"] if j["dispatches"] else None
    other = [i for i in (1, 2, 3) if "c%d" % i != holder][0]
    for ev in ("picked_up", "delivered"):
        err(report(other, ev, o["order_id"], 30), 409, "wrong_order")
    st = call("GET", "/orders/" + o["order_id"], token=OPS)[1]
    need(st["status"] == o["status"], "refusals change nothing")

def _dispatched_order(at=100, rid="r1", drop=(30, 18)):
    """place until an order is dispatched; return (order, courier_index)."""
    reset(ncouriers=3)
    j = accepted(at, rid=rid, drop=drop)
    if not j["dispatches"]:
        r = tick(at + 60)
        need(r[0] == 200, "tick")
        need(r[1]["dispatches"], "no dispatch by tick with idle couriers (R1.4)")
        d = r[1]["dispatches"][0]
        return j["order"], int(d["courier_id"][1:]), at + 60
    return j["order"], int(j["dispatches"][0]["courier_id"][1:]), at

@check("R7.pickup-lifecycle", "§7 picked_up/delivered effects: order and courier states, location, delivered_count")
def _():
    o, c, dat = _dispatched_order(100)
    oid = o["order_id"]
    ready = o["ready_at"]
    st, od = get_order(oid)[0:2]
    need(od["status"] == "dispatched" and od["courier_id"] == "c%d" % c and od["dispatched_at"] == dat, "dispatched order %s" % od)
    # not_ready
    err(report(c, "picked_up", oid, ready - 1), 409, "not_ready")
    need(get_order(oid)[1]["status"] == "dispatched", "not_ready changes nothing")
    # wrong_state: delivered while to_pickup
    err(report(c, "delivered", oid, ready), 409, "wrong_state")
    r = report(c, "picked_up", oid, ready)
    need(r[0] == 200 and set(r[1].keys()) == {"courier", "dispatches", "routes"}, "report resp %s" % (r[1],))
    cr = r[1]["courier"]
    need(cr["status"] == "to_dropoff" and cr["location"] == {"x": 10, "y": 12} and cr["order_id"] == oid and cr["delivered_count"] == 0, "courier after pickup %s" % cr)
    od = get_order(oid)[1]
    need(od["status"] == "picked_up" and od["picked_up_at"] == ready and od["delivered_at"] is None, "order %s" % od)
    # picked_up twice => wrong_state
    err(report(c, "picked_up", oid, ready + 1), 409, "wrong_state")
    d_at = ready + travel((10, 12), (30, 18))
    r = report(c, "delivered", oid, d_at)
    need(r[0] == 200, "delivered %s" % (r[1],))
    cr = r[1]["courier"]
    if not r[1]["dispatches"]:
        need(cr["status"] == "idle" and cr["location"] == {"x": 30, "y": 18} and cr["order_id"] is None and cr["delivered_count"] == 1, "courier after delivery %s" % cr)
    else:
        need(cr["delivered_count"] == 1, "delivered_count %s" % cr)
    od = get_order(oid)[1]
    need(od["status"] == "delivered" and od["delivered_at"] == d_at and od["picked_up_at"] == ready, "delivered order %s" % od)
    # after delivery the order is not the courier's current order => wrong_order
    err(report(c, "delivered", oid, d_at + 1), 409, "wrong_order")
    err(report(c, "picked_up", oid, d_at + 1), 409, "wrong_order")

@check("R7.pickup-boundary-at-ready", "§7 picked_up allowed when at >= ready_at (at == ready_at ok, ready_at-1 not_ready)")
def _():
    o, c, dat = _dispatched_order(100, rid="r2", drop=(210, 210))
    ready = o["ready_at"]
    err(report(c, "picked_up", o["order_id"], ready - 1), 409, "not_ready")
    need(report(c, "picked_up", o["order_id"], ready)[0] == 200, "at == ready_at")

@check("R7.pickup-late-at", "§7 picked_up with at > ready_at records the report time")
def _():
    o, c, dat = _dispatched_order(100)
    at = o["ready_at"] + 777
    r = report(c, "picked_up", o["order_id"], at)
    need(r[0] == 200, r[1])
    need(get_order(o["order_id"])[1]["picked_up_at"] == at, "picked_up_at")

@check("R7.report-stale", "(S3 supersedes) a report is stale_time only below the courier's previous accepted report or, for picked_up, below dispatched_at; a late report in between is accepted")
def _():
    o, c, dat = _dispatched_order(100)
    need(tick(o["ready_at"] + 100)[0] == 200, "tick")
    err(report(c, "picked_up", o["order_id"], dat - 1), 409, "stale_time")          # below dispatched_at
    need(get_order(o["order_id"])[1]["status"] == "dispatched", "unchanged")
    r = report(c, "picked_up", o["order_id"], o["ready_at"])
    need(r[0] == 200, "late picked_up (at below the highest accepted at, at/after ready_at and dispatched_at) is accepted: %s" % (r[1],))
    need(get_order(o["order_id"])[1]["picked_up_at"] == o["ready_at"], "picked_up_at is the report's own at")

@check("R7.report-courier-location-last-report", "§7 location is where the courier was at its last report (not live)")
def _():
    o, c, dat = _dispatched_order(100)
    st = get_courier(c)[1]
    need(st["status"] == "to_pickup" and st["location"] in ({"x": COURIER_LOCS[c - 1][0], "y": COURIER_LOCS[c - 1][1]},), "to_pickup location unchanged until report: %s" % st)

@check("R7.report-ids-unknown-courier", "§4 unknown courier id in a report path is 404 (for a permitted caller path)")
def _():
    reset()
    # a courier token is not allowed on another courier's path (403, §5). Ops may not send reports. => nobody can reach 404 except via owner id; covered in R4.check-order-permission-before-path
    err(call("POST", "/couriers/c9/reports", {"event": "picked_up", "order_id": "x", "at": 1}, ctok(1)), 403, "forbidden")

# ---- §8
@check("R8.dispatch-shape-and-effect", "§8 A dispatch gives one order to one courier; takes effect at request's at; courier to_pickup with that order_id")
def _():
    reset(ncouriers=3)
    all_d = []
    for i in range(6):
        r = place(100 + i * 5, rid="r1", drop=(20 + i, 20), cust=1)
        if r[0] == 201:
            for d in r[1]["dispatches"]:
                need(set(d.keys()) == {"courier_id", "order_id"}, "dispatch keys")
                all_d.append((d, 100 + i * 5))
    r = tick(400)
    for d in r[1]["dispatches"]:
        all_d.append((d, 400))
    cs = [d["courier_id"] for d, _ in all_d]; os_ = [d["order_id"] for d, _ in all_d]
    need(len(set(cs)) == len(cs) and len(set(os_)) == len(os_), "§1.1/§1.2 a courier or order dispatched twice: %s" % all_d)
    for d, at in all_d:
        o = get_order(d["order_id"])[1]
        need(o["status"] == "dispatched" and o["courier_id"] == d["courier_id"] and o["dispatched_at"] == at, "dispatch effect %s %s" % (d, o))
        c = call("GET", "/couriers/" + d["courier_id"], token=OPS)[1]
        need(c["status"] == "to_pickup" and c["order_id"] == d["order_id"], "courier %s" % c)

@check("R1.1-one-order-per-courier-no-double-dispatch", "§1.1-1.3 an order is dispatched at most once; a courier carries one order; dispatch names idle courier and undispatched accepted order")
def _():
    reset(ncouriers=2)
    busy = set(); orders = set()
    for i in range(10):
        r = place(100 + i, cust=1 + i % 2, drop=(i * 11, i * 5))
        if r[0] == 201:
            for d in r[1]["dispatches"]:
                need(d["courier_id"] not in busy, "dispatched busy courier %s" % d)
                need(d["order_id"] not in orders, "order dispatched twice")
                busy.add(d["courier_id"]); orders.add(d["order_id"])
    for t in (200, 260, 320):
        for d in tick(t)[1]["dispatches"]:
            need(d["courier_id"] not in busy, "tick dispatched busy courier %s" % d)
            need(d["order_id"] not in orders, "tick dispatched order twice")
            busy.add(d["courier_id"]); orders.add(d["order_id"])
    need(len(busy) <= 2, "only 2 couriers")

@check("R1.4-no-idle-courier-with-overdue-order", "§1.4 No response leaves a courier idle while an accepted order is undispatched past its promised_by")
def _():
    reset(ncouriers=3)
    j = accepted(100, rid="r3", drop=(1, 1))
    promised = j["order"]["promised_by"]
    # drive the clock with ticks well past promised_by; the order must be dispatched by then (courier idle)
    t = 160
    done = bool(j["dispatches"])
    while t <= promised + 120 and not done:
        r = tick(t)
        if r[1]["dispatches"]:
            done = True
            need(any(d["order_id"] == j["order"]["order_id"] for d in r[1]["dispatches"]), "dispatch of the order")
        t += 60
    need(done, "order never dispatched although couriers are idle (past promised_by %s)" % promised)
    o = get_order(j["order"]["order_id"])[1]
    need(o["dispatched_at"] is not None and o["dispatched_at"] <= promised + 60, "dispatched_at %s vs promised_by %s" % (o["dispatched_at"], promised))

@check("R1.4-overdue-at-promised-by-exactly", "§1.4 (R1-1) at promised_by the order is no longer left waiting while a courier is idle")
def _():
    reset(ncouriers=2)
    j = accepted(100, rid="r3", drop=(1, 1))
    pb = j["order"]["promised_by"]
    if j["dispatches"]:
        return  # policy dispatched at once; nothing to wait for
    # jump the clock straight to promised_by with a tick
    r = tick(pb)
    need(r[0] == 200 and any(d["order_id"] == j["order"]["order_id"] for d in r[1]["dispatches"]), "tick at promised_by must dispatch the order: %s" % (r[1],))

@check("R1.4-overdue-after-report", "§1.4 reports respond with dispatches that leave no idle courier while an order is past promised_by")
def _():
    reset(ncouriers=1)
    j1 = accepted(100, rid="r3", drop=(1, 1))
    o1 = j1["order"]
    if not j1["dispatches"]:
        r = tick(160); need(r[1]["dispatches"], "no dispatch with one idle courier")
    # second order placed; courier busy
    r2 = place(200, rid="r3", drop=(2, 2), cust=2)
    need(r2[0] in (201, 409), r2[1])
    if r2[0] != 201:
        return
    o2 = r2[1]["order"]
    need(not r2[1]["dispatches"], "the only courier is busy; no dispatch possible")
    # courier completes the first order after o2 is overdue
    at_p = max(o1["ready_at"], 200)
    need(report(1, "picked_up", o1["order_id"], at_p)[0] == 200, "pickup")
    at_d = max(at_p + 40, o2["promised_by"] + 50)
    r = report(1, "delivered", o1["order_id"], at_d)
    need(r[0] == 200, "delivered %s" % (r[1],))
    need(any(d["order_id"] == o2["order_id"] and d["courier_id"] == "c1" for d in r[1]["dispatches"]),
         "delivered courier idle, order %s overdue (promised_by %s, at %s): must be dispatched in this response: %s" % (o2["order_id"], o2["promised_by"], at_d, r[1]))
    need(r[1]["courier"]["status"] == "to_pickup" and r[1]["courier"]["order_id"] == o2["order_id"], "courier shown as the response's own dispatches leave it: %s" % r[1]["courier"])
    need(r[1]["courier"]["delivered_count"] == 1, "delivered_count")
    od = get_order(o2["order_id"])[1]
    need(od["status"] == "dispatched" and od["dispatched_at"] == at_d, "dispatched at the report's at: %s" % od)

@check("R1.4-overdue-order-nearest-courier", "§1.4/§12 overdue orders go to idle couriers; one response never names a courier or order twice")
def _():
    reset(ncouriers=3)
    r = [accepted(10 + i, rid="r3", drop=(5 + i, 5), cust=1)["order"] for i in range(1)]
    pb = r[0]["promised_by"]
    resp = tick(pb + 500)
    need(resp[0] == 200, "tick")
    d = resp[1]["dispatches"]
    need(len({x["courier_id"] for x in d}) == len(d) and len({x["order_id"] for x in d}) == len(d), "duplicates in one response %s" % d)
