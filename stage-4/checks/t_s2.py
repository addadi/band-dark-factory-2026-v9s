"""Stage 2: capacity, routes, reports, courier record, GET /couriers, shared pay, as_of."""
import copy
from lib import *

RL = {"r1": (10, 12), "r2": (200, 200), "r3": (0, 0)}

def stop_loc(order, action):
    return RL[order["restaurant_id"]] if action == "pickup" else (order["dropoff"]["x"], order["dropoff"]["y"])

def all_couriers():
    r = call("GET", "/couriers", token=OPS)
    need(r[0] == 200 and isinstance(r[1], dict) and list(r[1].keys()) == ["couriers"], "GET /couriers %s %s" % (r[0], r[1]))
    return r[1]["couriers"]

def courier(i):
    return get_courier(i)[1]

def multi_world(cap=2, n=2, drops=((11, 12), (12, 12)), price=6000, at=100, ncouriers=3, caps=None):
    """c1 has capacity `cap`; n orders at r1 placed at once. Returns (orders, courier record of the holder) or Skip if the policy did not
    group them (the stage-2 starting policy groups them; an assumption, GAPS.md)."""
    reset_body_ = reset_body(ncouriers=ncouriers, caps=caps if caps is not None else [cap])
    need(call("POST", "/_test/reset", reset_body_)[0] == 204, "reset")
    orders = []
    for i in range(n):
        r = place(at, rid="r1", drop=drops[i % len(drops)], price=price + i, cust=1 + i % 2)
        need(r[0] == 201, "order %d refused on a quiet day: %s" % (i, r[1]))
        orders.append(r[1]["order"])
    cs = all_couriers()
    best = max(cs, key=lambda c: len(c["order_ids"]))
    if len(best["order_ids"]) < 2:
        raise Skip("the policy did not put two orders on one courier (starting-policy assumption)")
    return orders, best

# ---------------- capacity
@check("S2cap.reset-capacity-validation", "Capacity: a courier in the reset body may carry capacity, an integer 1 to 4; anything else is 422 validation_failed")
def _():
    base = reset_body(ncouriers=2)
    for bad in (0, 5, -1, 2.5, "2", True, None, [], 100):
        b = copy.deepcopy(base); b["couriers"][0]["capacity"] = bad
        try:
            err(call("POST", "/_test/reset", b), 422, "validation_failed")
        except Fail as e:
            raise Fail("capacity %r: %s" % (bad, e))
    for ok in (1, 2, 3, 4):
        b = copy.deepcopy(base); b["couriers"][0]["capacity"] = ok
        need(call("POST", "/_test/reset", b)[0] == 204, "capacity %d valid" % ok)
        need(courier(1)["capacity"] == ok, "capacity %d echoed" % ok)
    reset(ncouriers=2)
    need(courier(1)["capacity"] == 1 and courier(2)["capacity"] == 1, "a courier without capacity has capacity 1")

@check("S2cap.courier-record-and-list", "The courier record has capacity, order_ids and route; GET /couriers (ops) returns {couriers:[...]} in courier_id order")
def _():
    reset(ncouriers=12)
    cs = all_couriers()
    ids = [c["courier_id"] for c in cs]
    need(len(cs) == 12 and ids == sorted(ids), "courier_id order (string order): %s" % ids)
    for c in cs:
        need(set(c) == COURIER_KEYS and c["status"] == "idle" and c["order_id"] is None and c["order_ids"] == [] and c["route"] == [] and c["capacity"] == 1, "record %s" % c)
        need(courier(int(c["courier_id"][1:])) == c, "GET /couriers/{id} equals its list item")
    for t in (utok(1), ctok(1)): err(call("GET", "/couriers", token=t), 403, "forbidden")
    err(call("GET", "/couriers"), 401, "unauthenticated")

@check("S2cap.holds-at-most-capacity", "Invariants 2 and 3: a courier holds at most capacity orders; a dispatch names a courier holding fewer than its capacity (replayed on every response)")
def _():
    for cap in (1, 2, 3, 4):
        reset_ = reset_body(ncouriers=2, caps=[cap, cap])
        need(call("POST", "/_test/reset", reset_)[0] == 204, "reset")
        for i in range(cap * 2 + 3):
            r = place(100 + i, rid="r1", drop=(11 + i % 3, 12), price=3000 + i, cust=1 + i % 2)
            need(r[0] in (201, 409), r[1])
        for c in all_couriers():
            need(len(c["order_ids"]) <= c["capacity"], "holds %d of capacity %d" % (len(c["order_ids"]), c["capacity"]))

@check("S2cap.idle-iff-holds-nothing", "A courier is idle when it holds no order; status/order_id come from route[0]; order_ids in dispatch order")
def _():
    orders, c = multi_world(cap=3, n=3, drops=((11, 12), (12, 12), (13, 12)))
    need(c["status"] == "to_pickup" and c["order_id"] == c["route"][0]["order_id"], "status from first stop %s" % c)
    need(c["order_ids"] == [o["order_id"] for o in orders][:len(c["order_ids"])], "order_ids in dispatch order: %s vs placed %s" % (c["order_ids"], [o["order_id"] for o in orders]))
    held = set(c["order_ids"])
    need(sorted((s["order_id"], s["action"]) for s in c["route"]) == sorted([(o, "pickup") for o in held] + [(o, "dropoff") for o in held]), "route holds exactly the needed stops %s" % c["route"])
    pos = {(s["order_id"], s["action"]): i for i, s in enumerate(c["route"])}
    need(all(pos[(o, "pickup")] < pos[(o, "dropoff")] for o in held), "pickup before dropoff")

# ---------------- routes in responses
@check("S2route.responses-carry-routes", "Every 200/201 response to an order, a report or a tick carries a routes array (may be empty); dispatches add pickup+dropoff to the end of the route")
def _():
    reset(ncouriers=2)
    r = place(100, rid="r3", drop=(1, 1)); need(r[0] == 201 and isinstance(r[1]["routes"], list), r[1])
    t = tick(160); need(t[0] == 200 and isinstance(t[1]["routes"], list), t[1])
    o = r[1]["order"]; c = courier(int(get_order(o["order_id"])[1]["courier_id"][1:])) if get_order(o["order_id"])[1]["courier_id"] else None
    need(c is not None, "dispatched on a quiet day")
    need(c["route"] == [{"order_id": o["order_id"], "action": "pickup"}, {"order_id": o["order_id"], "action": "dropoff"}], "route of one order %s" % c["route"])
    rp = report(int(c["courier_id"][1:]), "picked_up", o["order_id"], o["ready_at"])
    need(rp[0] == 200 and isinstance(rp[1]["routes"], list), rp[1])

@check("S2route.dispatch-appends-route-then-route-replaces", "A dispatch adds the order's pickup and dropoff to the end of the route; a route in a response is applied after that response's dispatches (every response replayed in lib.replay)")
def _():
    orders, c = multi_world(cap=2, n=2)
    # the final route is validated by the replay on the placing responses; here read it back
    need(len(c["route"]) == 4, "two held orders -> four stops: %s" % c["route"])

@check("S2route.on-its-way-keeps-next-stop", "A courier on its way keeps its next stop: later responses never change route[0] of a courier with a route (until it reports)")
def _():
    reset_ = reset_body(ncouriers=2, caps=[3, 3])
    need(call("POST", "/_test/reset", reset_)[0] == 204, "reset")
    first = {}
    for i in range(8):
        r = place(100 + i * 5, rid="r%d" % (1 + i % 2), drop=(11 + i, 12 + i % 3), price=3000 + i)
        need(r[0] in (201, 409), r[1])
        for c in all_couriers():
            if c["route"]:
                f = (c["route"][0]["order_id"], c["route"][0]["action"])
                need(first.setdefault(c["courier_id"], f) == f, "courier %s was sent to %s, now first stop %s without reporting" % (c["courier_id"], first[c["courier_id"]], f))
    for t in (200, 260, 320):
        tick(t)
        for c in all_couriers():
            if c["route"]:
                f = (c["route"][0]["order_id"], c["route"][0]["action"])
                need(first.setdefault(c["courier_id"], f) == f, "courier %s first stop changed without a report: %s -> %s" % (c["courier_id"], first[c["courier_id"]], f))

# ---------------- reports
@check("S2route.report-first-stop-and-refusals", "Reports: allowed when the stop is the first stop of the route; refusals wrong_order (not held) -> wrong_state (not first stop) -> not_ready; each changes nothing")
def _():
    orders, c = multi_world(cap=2, n=2, drops=((11, 12), (12, 12)))
    cid = int(c["courier_id"][1:]); route = c["route"]
    first = route[0]
    oid_first = first["order_id"]
    other = [o for o in c["order_ids"] if o != oid_first][0]
    snap = all_couriers(), call("GET", "/orders?limit=200", token=OPS)[1]
    now = max(o["ready_at"] for o in orders) + 1000
    # not held (unknown id / other courier / none) -> wrong_order, before wrong_state
    err(report(cid, "picked_up", "unknown", now), 409, "wrong_order")
    err(report(cid, "delivered", "unknown", now), 409, "wrong_order")
    # not the first stop -> wrong_state (even before ready_at: precedence over not_ready)
    bad_events = []
    for s in route[1:]:
        bad_events.append(("picked_up" if s["action"] == "pickup" else "delivered", s["order_id"]))
    wrong_event = ("delivered" if first["action"] == "pickup" else "picked_up", oid_first)   # right order, the other action
    for ev, oid in bad_events + [wrong_event]:
        err(report(cid, ev, oid, now), 409, "wrong_state")
    err(report(cid, "picked_up", other, 100), 409, "wrong_state") if route[0]["action"] == "pickup" and any(s == {"order_id": other, "action": "pickup"} for s in route[1:]) else None
    need((all_couriers(), call("GET", "/orders?limit=200", token=OPS)[1]) == snap, "refusals change nothing")
    if first["action"] == "pickup":
        ready = next(o["ready_at"] for o in orders if o["order_id"] == oid_first)
        err(report(cid, "picked_up", oid_first, ready - 1), 409, "not_ready")
        need((all_couriers(), call("GET", "/orders?limit=200", token=OPS)[1]) == snap, "not_ready changes nothing")
    # a courier that does not hold the order
    others = [i for i in (1, 2, 3) if i != cid]
    err(report(others[0], "picked_up", oid_first, now), 409, "wrong_order")

@check("S2route.report-effects-follow-route", "A successful report removes the stop; response is 200 {courier, dispatches, routes} with the courier shown as the response leaves it; location is the reported stop; delivered_count rises at delivery")
def _():
    orders, c = multi_world(cap=2, n=2, drops=((11, 12), (12, 12)))
    cid = int(c["courier_id"][1:])
    by = {o["order_id"]: o for o in orders}
    at = 100; delivered = 0; held = list(c["order_ids"])
    for _step in range(10):
        cur = courier(cid)
        if not cur["route"]: break
        s = cur["route"][0]; o = by[s["order_id"]]
        at = max(at, o["ready_at"]) if s["action"] == "pickup" else at + 20
        ev = "picked_up" if s["action"] == "pickup" else "delivered"
        r = report(cid, ev, s["order_id"], at)
        need(r[0] == 200 and set(r[1]) == {"courier", "dispatches", "routes"}, "report response %s" % (r[1],))
        shown = r[1]["courier"]
        after = courier(cid)
        need(shown == after, "courier shown as the response leaves it: %s vs GET %s" % (shown, after))
        loc = stop_loc(o, s["action"])
        need((after["location"]["x"], after["location"]["y"]) == loc, "location is the reported stop %s: %s" % (loc, after["location"]))
        od = get_order(s["order_id"])[1]
        if s["action"] == "pickup":
            need(od["status"] == "picked_up" and od["picked_up_at"] == at, "order picked_up %s" % od)
        else:
            delivered += 1
            need(od["status"] == "delivered" and od["delivered_at"] == at and after["delivered_count"] == delivered, "delivered %s %s" % (od, after))
            need(s["order_id"] not in after["order_ids"], "delivered order is no longer held")
    need(courier(cid)["status"] == "idle" and delivered == 2, "all delivered, courier idle")

@check("S2route.report-reorders-own-route-allowed", "The response to a courier's own report may reorder all of its remaining stops (route must stay valid)")
def _():
    # observable only through the replay: whatever routes come back after a report are validated by lib.replay (exact stop set, pickup<dropoff, own-report exemption)
    orders, c = multi_world(cap=3, n=3, drops=((11, 12), (12, 12), (13, 12)))
    cid = int(c["courier_id"][1:]); by = {o["order_id"]: o for o in orders}
    at = 100
    for _step in range(12):
        cur = courier(cid)
        if not cur["route"]: break
        s = cur["route"][0]
        at = max(at, by[s["order_id"]]["ready_at"]) if s["action"] == "pickup" else at + 25
        need(report(cid, "picked_up" if s["action"] == "pickup" else "delivered", s["order_id"], at)[0] == 200, "report")

# ---------------- pay
def expected_pay(orders, route, start_loc):
    """spec 'Shared travel': follow the route; leg = location -> stop; the n orders on board when the courier leaves each get floor(10*blocks/n)."""
    by = {o["order_id"]: o for o in orders}
    loc = start_loc; board = []; pay = {o: 0 for o in by}
    for s in route:
        o = by[s["order_id"]]; nxt = stop_loc(o, s["action"])
        blocks = abs(loc[0] - nxt[0]) + abs(loc[1] - nxt[1])
        if board:
            for b in board: pay[b] += 10 * blocks // len(board)
        if s["action"] == "pickup": board.append(s["order_id"])
        else: board.remove(s["order_id"])
        loc = nxt
    return pay

def play_route(cid, orders, at0=100):
    """follow the courier's route as the courier app does; returns the ledger entries"""
    by = {o["order_id"]: o for o in orders}
    at = at0
    for _step in range(20):
        cur = courier(cid)
        if not cur["route"]: break
        s = cur["route"][0]
        at = max(at, by[s["order_id"]]["ready_at"]) if s["action"] == "pickup" else at + 40
        r = report(cid, "picked_up" if s["action"] == "pickup" else "delivered", s["order_id"], at)
        need(r[0] == 200, r[1])
    return call("GET", "/ledger?limit=200", token=OPS)[1]["entries"]

@check("S2pay.shared-travel", "Shared travel: courier = min(600 + pay, price - restaurant) with pay = sum of floor(10*blocks/n) over the legs the order was on board")
def _():
    for drops, prices in ((((11, 12), (30, 40)), (6000, 9000)), (((15, 12), (12, 20), (40, 40)), (20000, 30000, 40000))):
        n = len(drops)
        orders, c = multi_world(cap=n, n=n, drops=drops, price=prices[0])
        for o, p in zip(orders, prices): pass
        cid = int(c["courier_id"][1:])
        held = [o for o in orders if o["order_id"] in c["order_ids"]]
        start = COURIER_LOCS[cid - 1]
        pay = expected_pay(held, c["route"], start)
        ledger = play_route(cid, held)
        need(len(ledger) == len(held), "all held orders delivered: %d vs %d" % (len(ledger), len(held)))
        for e in ledger:
            o = next(x for x in held if x["order_id"] == e["order_id"])
            rest = o["price"] * 70 // 100
            cour = min(600 + pay[o["order_id"]], o["price"] - rest)
            need(e["restaurant"] == rest and e["courier"] == cour and e["platform"] == o["price"] - rest - cour,
                 "order %s: ledger %s expected courier %d (600 + pay %d) rest %d" % (o["order_id"], e, cour, pay[o["order_id"]], rest))

@check("S2pay.single-order-as-stage-1", "A trip with no order on board pays nothing; one order on board pays 10*blocks of its dropoff leg (stage-1 amount)")
def _():
    for price, drop in ((8400, (30, 18)), (1000, (30, 18)), (50000, (399, 399))):
        reset(ncouriers=2)
        r = place(100, rid="r1", drop=drop, price=price)
        need(r[0] == 201, r[1]); o = r[1]["order"]
        cid = int(get_order(o["order_id"])[1]["courier_id"][1:])
        led = play_route(cid, [o])
        rest = price * 70 // 100; blocks = abs(10 - drop[0]) + abs(12 - drop[1])
        cour = min(600 + 10 * blocks, price - rest)
        need(led[0]["courier"] == cour and led[0]["platform"] == price - rest - cour, "ledger %s expected courier %d" % (led[0], cour))

# ---------------- as_of
def lifecycle_one():
    reset(ncouriers=2)
    r = place(100, rid="r1", drop=(30, 18), price=8400)
    need(r[0] == 201, r[1]); o = r[1]["order"]
    cid = int(get_order(o["order_id"])[1]["courier_id"][1:])
    tick(200)
    need(report(cid, "picked_up", o["order_id"], 700)[0] == 200, "pickup")
    need(report(cid, "delivered", o["order_id"], 1000)[0] == 200, "deliver")
    tick(3000)
    return o, cid

@check("S2asof.order-views", "as_of on GET /orders/{id}: 404 before placement; fields recording later events are null; courier_id null before dispatch; status from the fields")
def _():
    o, cid = lifecycle_one()
    oid = o["order_id"]
    def at(t, token=OPS): return call("GET", "/orders/%s?as_of=%s" % (oid, t), token=token)
    err(at(99), 404, "not_found")
    r = at(100); need(r[0] == 200, r[1])
    need(r[1]["placed_at"] == 100 and r[1]["status"] == "dispatched" and r[1]["courier_id"] == "c%d" % cid and r[1]["dispatched_at"] == 100 and r[1]["picked_up_at"] is None and r[1]["delivered_at"] is None, "as_of 100 %s" % r[1])
    r = at(699); need(r[1]["status"] == "dispatched" and r[1]["picked_up_at"] is None, "as_of 699 %s" % r[1])
    r = at(700); need(r[1]["status"] == "picked_up" and r[1]["picked_up_at"] == 700 and r[1]["delivered_at"] is None, "as_of 700 (at or before) %s" % r[1])
    r = at(999); need(r[1]["status"] == "picked_up" and r[1]["delivered_at"] is None, "as_of 999")
    r = at(1000); need(r[1]["status"] == "delivered" and r[1]["delivered_at"] == 1000 and r[1]["picked_up_at"] == 700, "as_of 1000 %s" % r[1])
    now = get_order(oid)[1]
    need(at(3000)[1] == now, "as_of = highest at equals the plain order")
    need(at(1500)[1] == now, "as_of after delivery equals the plain order")
    need(get_order(oid, utok(1))[0] == 200 and call("GET", "/orders/%s?as_of=700" % oid, token=utok(1))[0] == 200, "customer reads own order as_of")
    err(call("GET", "/orders/%s?as_of=700" % oid, token=utok(2)), 404, "not_found")

@check("S2asof.order-courier-null-before-dispatch", "as_of: courier_id of an order not dispatched to a courier at that time is null (order placed, dispatched later)")
def _():
    reset(ncouriers=1)
    far = reset_body(ncouriers=1); far["couriers"][0]["location"] = {"x": 399, "y": 399}
    # one courier, first order takes it; second is placed and held by the policy for later (or refused): find an order that is placed but not dispatched at placement
    r1 = place(100, rid="r3", drop=(1, 1)); need(r1[0] == 201, r1[1])
    o1 = r1[1]["order"]; c = int(get_order(o1["order_id"])[1]["courier_id"][1:])
    r2 = place(110, rid="r3", drop=(2, 2), cust=2)
    if r2[0] != 201 or r2[1]["order"]["status"] != "placed":
        raise Skip("starting policy dispatched/refused the second order at once")
    o2 = r2[1]["order"]
    # let the courier finish; then the second order gets dispatched later
    at = max(o1["ready_at"], 300)
    need(report(c, "picked_up", o1["order_id"], at)[0] == 200, "pickup"); at += 20
    r = report(c, "delivered", o1["order_id"], at); need(r[0] == 200, r[1])
    now = get_order(o2["order_id"])[1]
    v = call("GET", "/orders/%s?as_of=110" % o2["order_id"], token=OPS)[1]
    need(v["status"] == "placed" and v["courier_id"] is None and v["dispatched_at"] is None, "as_of 110: not yet dispatched %s" % v)

@check("S2asof.order-validation", "as_of is an integer 0..highest accepted at; anything else is 422 validation_failed, checked after the order id in the path")
def _():
    o, cid = lifecycle_one()     # highest at = 3000
    oid = o["order_id"]
    for bad in ("-1", "3001", "abc", "1.5", "", "1e3", "0x10", "9999999999", "null", "%20", "1,2"):
        try:
            err(call("GET", "/orders/%s?as_of=%s" % (oid, bad), token=OPS), 422, "validation_failed")
        except Fail as e:
            raise Fail("as_of=%r: %s" % (bad, e))
    need(call("GET", "/orders/%s?as_of=0" % oid, token=OPS)[0] == 404, "as_of 0: order placed later -> 404")
    need(call("GET", "/orders/%s?as_of=3000" % oid, token=OPS)[0] == 200, "as_of = highest at is valid")
    err(call("GET", "/orders/nope?as_of=abc", token=OPS), 404, "not_found")          # path id before as_of
    err(call("GET", "/orders/nope?as_of=3001", token=OPS), 404, "not_found")
    err(call("GET", "/orders/%s?as_of=abc" % oid, token=utok(2)), 404, "not_found")  # other customer's order: 404 first
    err(call("GET", "/orders/%s?as_of=abc" % oid, token=ctok(1)), 403, "forbidden")  # permission first
    err(call("GET", "/orders/%s?as_of=1" % oid), 401, "unauthenticated")

@check("S2asof.summary", "as_of on GET /summary: at = as_of; accepted = orders placed by then; delivered and the totals = delivered by then; value worked out as of as_of")
def _():
    o, cid = lifecycle_one()      # placed 100, delivered 1000, highest 3000
    def sm(t): return call("GET", "/summary?as_of=%s" % t, token=OPS)
    full = call("GET", "/summary", token=OPS)[1]
    need(sm(3000)[1] == full, "as_of = highest equals plain summary")
    r = sm(99)[1]; need(r == {"at": 99, "accepted": 0, "delivered": 0, "value": 0, "cancelled": 0, "restaurant_total": 0, "courier_total": 0, "platform_total": 0}, "as_of 99 %s" % r)
    r = sm(100)[1]; need(r["at"] == 100 and r["accepted"] == 1 and r["delivered"] == 0 and r["value"] == 0 and r["restaurant_total"] == 0, "as_of 100 %s" % r)
    r = sm(999)[1]; need(r["delivered"] == 0 and r["value"] == 0, "as_of 999 %s" % r)
    r = sm(1000)[1]; need(r["delivered"] == 1 and r["restaurant_total"] == full["restaurant_total"] and r["value"] == full["value"] and r["at"] == 1000, "as_of 1000 %s vs %s" % (r, full))
    for bad in ("-1", "3001", "x", "1.5", ""):
        err(sm(bad), 422, "validation_failed")
    err(call("GET", "/summary?as_of=1", token=utok(1)), 403, "forbidden")

@check("S2asof.summary-value-undelivered", "as_of value: an order counts as undelivered past its promise if as_of is past promised_by + 1800 and it was not delivered by then")
def _():
    reset(ncouriers=1)
    r = place(100, rid="r3", drop=(1, 1), price=5000); need(r[0] == 201, r[1])
    o = r[1]["order"]; pb = o["promised_by"]
    c = int(get_order(o["order_id"])[1]["courier_id"][1:])
    tick(pb + 1800); tick(pb + 1801)
    late = pb + 2500
    need(report(c, "picked_up", o["order_id"], late - 100)[0] == 200, "pickup")
    need(report(c, "delivered", o["order_id"], late)[0] == 200, "deliver")
    def sm(t): return call("GET", "/summary?as_of=%s" % t, token=OPS)[1]
    need(sm(pb + 1800)["value"] == 0, "not yet past: %s" % sm(pb + 1800))
    need(sm(pb + 1801)["value"] == -2500 and sm(pb + 1801)["delivered"] == 0, "undelivered past promise: %s" % sm(pb + 1801))
    need(sm(late - 1)["value"] == -2500, "just before delivery still undelivered")
    need(sm(late)["value"] == -2500 and sm(late)["delivered"] == 1, "delivered (late>1800): -floor(price/2) %s" % sm(late))
    # delivered on time as of its own delivery time
    reset(ncouriers=1)
    r = place(100, rid="r3", drop=(1, 1), price=5000); o = r[1]["order"]; c = int(get_order(o["order_id"])[1]["courier_id"][1:])
    need(report(c, "picked_up", o["order_id"], o["ready_at"])[0] == 200, "pickup")
    need(report(c, "delivered", o["order_id"], o["promised_by"] + 900)[0] == 200, "deliver late 900")
    need(sm(o["promised_by"] + 899)["value"] == 0 and sm(o["promised_by"] + 900)["value"] == 5000 * 900 // 1800, "late 900 -> floor(5000*900/1800)")
