"""Stage 4: cancellations, couriers going offline, undone reports, two-restaurant orders. Every test quotes its clause; where the text is silent
nothing is tested (factory/stage-4/GAPS.md). Replay (lib.replay) switches itself off once these events appear (first batch); the day driver
t_sim4 models them."""
from lib import *

D1 = (14, 12)            # 4 blocks from r1 (10,12)

def rst(**kw):
    b = reset_body(**kw)
    st, j, _, _ = call("POST", "/_test/reset", b)
    need(st == 204, "reset expected 204 got %s %s" % (st, j))
    return b

def cancel(oid, at, token=None, headers=None, body=None):
    return call("POST", "/orders/%s/cancel" % oid, body if body is not None else {"at": at}, token or utok(1), headers=headers)

def rep(c, body, headers=None):
    return call("POST", "/couriers/c%d/reports" % c, body, ctok(c), headers=headers)

def offline(c, at, **extra):
    return rep(c, dict({"event": "offline", "at": at}, **extra))

def undo(c, oid, at):
    return rep(c, {"event": "undo", "order_id": oid, "at": at})

def summ(q=""):
    return call("GET", "/summary" + q, token=OPS)

def placed_far(at=100, sched=20000, drop=D1, cust=1, price=8400, rid="r1"):
    """an order that stays `placed`: scheduled far ahead (the starting policy dispatches no earlier than 1,800 s before ready_at)"""
    r = place(at, rid=rid, drop=drop, cust=cust, price=price, extra={"scheduled_for": sched})
    if r[0] == 409: raise Skip("scheduled order refused by the policy under test")
    o = ok_order(r)["order"]
    if o["status"] != "placed": raise Skip("order not left placed (policy dispatched early)")
    return o

# ---------------------------------------------------------------- Cancellations
@check("S4cancel.placed-order-cancelled", "Cancellations: while the order is placed it becomes cancelled with cancelled_at = at; 200 {order, dispatches, routes}; the order object gains cancelled_at (null unless cancelled)")
def _():
    rst(ncouriers=2)
    o = placed_far()
    need(o["cancelled_at"] is None, "cancelled_at null unless cancelled: %s" % o)
    r = cancel(o["order_id"], 300)
    need(r[0] == 200 and set(r[1]) == {"order", "dispatches", "routes"}, "cancel response %s %s" % (r[0], r[1]))
    c = r[1]["order"]
    need(c["status"] == "cancelled" and c["cancelled_at"] == 300 and c["order_id"] == o["order_id"] and c["courier_id"] is None, "cancelled order %s" % c)
    need(isinstance(r[1]["dispatches"], list) and isinstance(r[1]["routes"], list), "dispatches/routes arrays")
    g = get_order(o["order_id"])[1]
    need(g["status"] == "cancelled" and g["cancelled_at"] == 300, "GET /orders/{id} %s" % g)
    need(get_order(o["order_id"], token=utok(1))[1]["status"] == "cancelled", "customer's own read")

@check("S4cancel.too-late-in-any-other-status", "Cancellations: in any other status than placed: 409 too_late, changing nothing (dispatched, picked_up, delivered, cancelled)")
def _():
    rst(ncouriers=1)
    j = ok_order(place(100, drop=D1))
    if not j["dispatches"]: raise Skip("not dispatched at once")
    o = j["order"]
    err(cancel(o["order_id"], 150), 409, "too_late")
    need(get_order(o["order_id"])[1]["status"] == "dispatched", "unchanged")
    need(report(1, "picked_up", o["order_id"], o["ready_at"])[0] == 200, "pickup")
    err(cancel(o["order_id"], o["ready_at"]), 409, "too_late")
    need(report(1, "delivered", o["order_id"], o["ready_at"] + 80)[0] == 200, "delivered")
    err(cancel(o["order_id"], o["ready_at"] + 80), 409, "too_late")
    p = placed_far(at=o["ready_at"] + 100)
    need(cancel(p["order_id"], o["ready_at"] + 100)[0] == 200, "cancel")
    err(cancel(p["order_id"], o["ready_at"] + 101, headers={"Idempotency-Key": "second-cancel"}), 409, "too_late")           # cancelled is not placed
    need(get_order(p["order_id"])[1]["cancelled_at"] == o["ready_at"] + 100, "the first cancellation stays")

@check("S4cancel.callers-and-ids", "Cancellations: customer only (others 403 forbidden); another customer's order and an unknown id are 404 not_found; no token 401; checked before the body")
def _():
    rst(ncouriers=2)
    o = placed_far()
    err(cancel(o["order_id"], 200, token=utok(2)), 404, "not_found")
    err(cancel("nope", 200), 404, "not_found")
    err(cancel(o["order_id"], 200, token=OPS), 403, "forbidden")
    err(cancel(o["order_id"], 200, token=ctok(1)), 403, "forbidden")
    err(call("POST", "/orders/%s/cancel" % o["order_id"], {"at": 200}), 401, "unauthenticated")
    err(cancel(o["order_id"], 200, token=utok(2), body={"bad": 1}), 404, "not_found")                  # the path id before the body
    need(get_order(o["order_id"])[1]["status"] == "placed", "nothing changed")

@check("S4cancel.body-key-stale", "Cancellations: body {at} (extra/missing/wrong type 422), Idempotency-Key required (422), at below the highest accepted at is 409 stale_time, checked in the §4 order")
def _():
    rst(ncouriers=2)
    o = placed_far()
    for bad in ({}, {"at": "300"}, {"at": 3.5}, {"at": -1}, {"at": True}, {"at": 300, "x": 1}, {"at": None}):
        err(cancel(o["order_id"], 0, body=bad), 422, "validation_failed")
    err(call("POST", "/orders/%s/cancel" % o["order_id"], {"at": 300}, utok(1), nokey=True), 422, "validation_failed")
    need(tick(500)[0] == 200, "tick")
    err(cancel(o["order_id"], 499), 409, "stale_time")
    err(cancel(o["order_id"], 499, body={"at": 499, "x": 1}), 422, "validation_failed")            # body before stale_time
    need(get_order(o["order_id"])[1]["status"] == "placed", "nothing changed")
    need(cancel(o["order_id"], 500)[0] == 200, "at equal to the highest accepted at is fine")

@check("S4cancel.idempotent", "Cancellations follow §10: a repeat returns the first response again (also a too_late refusal); same key with another body is 409 idempotency_key_reuse")
def _():
    rst(ncouriers=2)
    o = placed_far()
    k = {"Idempotency-Key": "can-1"}
    a = cancel(o["order_id"], 300, headers=k)
    need(a[0] == 200, a[1])
    need(tick(900)[0] == 200, "tick")
    b = cancel(o["order_id"], 300, headers=k)
    need(b[0] == 200 and b[1] == a[1], "repeat differs %s vs %s" % (b[1], a[1]))
    err(cancel(o["order_id"], 301, headers=k), 409, "idempotency_key_reuse")
    k2 = {"Idempotency-Key": "can-2"}
    r1 = cancel(o["order_id"], 900, headers=k2); err(r1, 409, "too_late")
    need(tick(1000)[0] == 200, "tick")
    r2 = cancel(o["order_id"], 900, headers=k2); need(r2[0] == 409 and r2[1] == r1[1], "stored refusal repeated")
    need(summ()[1]["cancelled"] == 1, "no second cancellation")

@check("S4cancel.list-and-summary", "Cancellations: GET /orders accepts status=cancelled; GET /summary gains cancelled (accepted still counts cancelled orders); a cancelled order has value 0")
def _():
    rst(ncouriers=2)
    a = placed_far(at=100); b = placed_far(at=110, sched=20100); c = placed_far(at=120, sched=20200)
    need(cancel(b["order_id"], 200)[0] == 200, "cancel b")
    s = summ()[1]
    need(s["cancelled"] == 1 and s["accepted"] == 3 and s["delivered"] == 0 and s["value"] == 0, "summary %s" % s)
    l = call("GET", "/orders?status=cancelled", token=OPS)[1]["orders"]
    need([x["order_id"] for x in l] == [b["order_id"]], "status=cancelled lists only the cancelled order: %s" % [x["order_id"] for x in l])
    l = call("GET", "/orders?status=placed", token=OPS)[1]["orders"]
    need([x["order_id"] for x in l] == [a["order_id"], c["order_id"]], "status=placed excludes it")
    need(len(call("GET", "/orders", token=OPS)[1]["orders"]) == 3, "all three listed")
    need(cancel(c["order_id"], 210)[0] == 200 and summ()[1]["cancelled"] == 2, "two cancelled")

@check("S4cancel.never-dispatched", "Cancellations: a cancelled order is never dispatched (not by ticks, orders or reports, even when overdue and a courier is idle), and does not count for invariant 4")
def _():
    rst(ncouriers=2)
    o = placed_far(sched=1000)
    need(cancel(o["order_id"], 150)[0] == 200, "cancel")
    for t in list(range(200, 6000, 250)):
        r = tick(t)
        need(r[0] == 200 and all(d["order_id"] != o["order_id"] for d in r[1]["dispatches"]), "tick %d dispatched the cancelled order: %s" % (t, r[1]))
    g = get_order(o["order_id"])[1]
    need(g["status"] == "cancelled" and g["courier_id"] is None and g["dispatched_at"] is None, "still cancelled, undispatched: %s" % g)

@check("S4cancel.value-0-and-as-of", "Cancellations: a cancelled order has value 0 even if it had already been counted as lost; as of a time before the cancellation it is valued as it stood then, is not cancelled (cancelled_at null, status placed) and cancelled counts only orders cancelled by then")
def _():
    rst(ncouriers=1, caps=[2])
    a = ok_order(place(100, drop=D1))
    if not a["dispatches"]: raise Skip("a not dispatched at once")
    b = place(100, drop=(14, 13))
    if b[0] == 409: raise Skip("b refused")
    ob = b[1]["order"]
    if b[1]["dispatches"] or ob["status"] != "placed":
        pass
    oa = a["order"]
    if len(get_courier(1)[1]["order_ids"]) < 2: raise Skip("the policy did not put both orders on the courier")
    need(report(1, "picked_up", oa["order_id"], oa["ready_at"])[0] == 200, "pickup a")
    r = offline(1, oa["ready_at"])
    need(r[0] == 200, "offline after a stop: %s" % (r[1],))
    g = get_order(ob["order_id"])[1]
    if g["status"] != "placed": raise Skip("b did not go back to placed")
    need(report(1, "delivered", oa["order_id"], oa["ready_at"] + 80)[0] == 200, "deliver a")
    P = ob["promised_by"]; t1 = P + 1801
    need(tick(t1)[0] == 200, "tick past promised_by + 1800")
    pa, pb = oa["price"], ob["price"]
    s1 = summ()[1]
    need(s1["value"] == pa - pb // 2 and s1["cancelled"] == 0, "b counted as lost: %s (expected value %d)" % (s1, pa - pb // 2))
    t2 = t1 + 10
    need(cancel(ob["order_id"], t2)[0] == 200, "cancel b")
    s2 = summ()[1]
    need(s2["value"] == pa and s2["cancelled"] == 1 and s2["accepted"] == 2 and s2["at"] == t2, "value 0 for the cancelled order even though it had been counted as lost: %s" % s2)
    h = summ("?as_of=%d" % t1)[1]
    need(h["value"] == pa - pb // 2 and h["cancelled"] == 0 and h["accepted"] == 2, "as_of before the cancellation: valued as it stood then: %s" % h)
    h2 = summ("?as_of=%d" % t2)[1]
    need(h2["value"] == pa and h2["cancelled"] == 1, "as_of the cancellation: %s" % h2)
    o1 = call("GET", "/orders/%s?as_of=%d" % (ob["order_id"], t1), token=OPS)[1]
    need(o1["status"] == "placed" and o1["cancelled_at"] is None, "order as of before its cancellation: %s" % o1)
    o2 = call("GET", "/orders/%s?as_of=%d" % (ob["order_id"], t2), token=OPS)[1]
    need(o2["status"] == "cancelled" and o2["cancelled_at"] == t2, "order as of its cancellation: %s" % o2)

# ---------------------------------------------------------------- Couriers going offline
@check("S4offline.idle-courier", "Offline: an offline report (no order_id) takes the courier offline for the rest of the day; 200 {courier, dispatches, routes}; the courier record gains offline (false by default); a second offline report is 409 wrong_state")
def _():
    rst(ncouriers=2)
    need(get_courier(1)[1]["offline"] is False and all(c["offline"] is False for c in call("GET", "/couriers", token=OPS)[1]["couriers"]), "offline false by default")
    r = offline(1, 100)
    need(r[0] == 200 and set(r[1]) == {"courier", "dispatches", "routes"} and r[1]["courier"]["offline"] is True and r[1]["courier"]["status"] == "idle", "offline response %s" % (r[1],))
    need(get_courier(1)[1]["offline"] is True and get_courier(2)[1]["offline"] is False, "record")
    need(call("GET", "/couriers/c1", token=ctok(1))[1]["offline"] is True, "own read")
    err(offline(1, 101), 409, "wrong_state")
    need(get_courier(1)[1]["offline"] is True, "still offline")

@check("S4offline.validation-and-stale", "Offline: an order_id on it is 422 validation_failed (R4-1: before stale_time); it is never late: at below the highest accepted at is 409 stale_time, before wrong_state; an unknown courier is 404")
def _():
    rst(ncouriers=2)
    need(tick(1000)[0] == 200, "tick")
    for bad in ({"event": "offline", "at": 1000, "order_id": "x"}, {"event": "offline", "at": 1000, "order_id": None}, {"event": "offline", "at": 1000, "order_id": ""}, {"event": "offline"},
                {"event": "offline", "at": "1000"}, {"event": "offline", "at": 1000, "extra": 1}):
        err(rep(1, bad), 422, "validation_failed")
    err(rep(1, {"event": "offline", "at": 999, "order_id": "x"}), 422, "validation_failed")            # body before stale_time
    err(offline(1, 999), 409, "stale_time")
    need(get_courier(1)[1]["offline"] is False, "nothing changed")
    need(offline(1, 1000)[0] == 200, "at equal to the highest accepted at")
    err(offline(1, 999), 409, "stale_time")                                                           # stale before wrong_state
    err(call("POST", "/couriers/c1/reports", {"event": "offline", "at": 2000}, ctok(2)), 403, "forbidden")
    err(call("POST", "/couriers/c1/reports", {"event": "offline", "at": 2000}, ctok(1), nokey=True), 422, "validation_failed")

@check("S4offline.never-dispatched-and-not-counted", "Offline: no dispatch names an offline courier and invariant 4 does not count one (an order waits when the only courier is offline)")
def _():
    rst(ncouriers=2, locs=[(10, 12), (399, 399)])
    need(offline(1, 50)[0] == 200, "c1 offline")
    for t in (100, 200):
        r = place(t, rid="r1", drop=D1)
        if r[0] == 201:
            need(all(d["courier_id"] != "c1" for d in r[1]["dispatches"]), "dispatch to the offline courier: %s" % (r[1],))
    for t in range(300, 9000, 300):
        r = tick(t)
        need(r[0] == 200 and all(d["courier_id"] != "c1" for d in r[1]["dispatches"]), "tick %d dispatched to the offline courier: %s" % (t, r[1]))
    need(get_courier(1)[1]["status"] == "idle" and get_courier(1)[1]["order_ids"] == [], "the offline courier holds nothing")

@check("S4offline.unpicked-orders-go-back-to-placed", "Offline: every order the courier holds and has picked nothing up for goes back to placed (courier_id and dispatched_at null, its stops leave the route); the courier keeps the other orders and finishes its route")
def _():
    rst(ncouriers=1, caps=[2])
    a = ok_order(place(100, drop=D1))
    if not a["dispatches"]: raise Skip("a not dispatched at once")
    b = place(100, drop=(14, 13))
    if b[0] == 409: raise Skip("b refused")
    oa, ob = a["order"], b[1]["order"]
    c = get_courier(1)[1]
    if len(c["order_ids"]) < 2: raise Skip("the policy did not put both orders on the courier")
    first = c["route"][0]
    need(report(1, "picked_up" if first["action"] == "pickup" else "delivered", first["order_id"], 700)[0] == 200, "first stop")
    kept = first["order_id"]; gone = ob["order_id"] if kept == oa["order_id"] else oa["order_id"]
    r = offline(1, 700)
    need(r[0] == 200, "offline %s" % (r[1],))
    cr = r[1]["courier"]
    need(cr["offline"] is True and cr["order_ids"] == [kept] and all(s["order_id"] == kept for s in cr["route"]) and [s["action"] for s in cr["route"]] == ["dropoff"],
         "the courier keeps the picked-up order and its route: %s" % cr)
    g = get_order(gone)[1]
    need(g["status"] == "placed" and g["courier_id"] is None and g["dispatched_at"] is None, "the other order is placed again: %s" % g)
    need(all(d["courier_id"] != "c1" for d in r[1]["dispatches"]), "not re-dispatched to the offline courier")
    need(report(1, "delivered", kept, 800)[0] == 200, "the offline courier finishes its route")
    need(get_courier(1)[1]["delivered_count"] == 1 and get_courier(1)[1]["status"] == "idle", "delivered")
    need(cancel(gone, 801, token=utok(1 if get_order(gone)[1]["customer_id"] == "u1" else 2))[0] == 200, "the placed-again order can be cancelled")

@check("S4offline.back-to-placed-redispatched-elsewhere", "Offline: an order that goes back to placed may be dispatched again, to another courier (never the offline one); invariant 1: at most one courier at a time")
def _():
    rst(ncouriers=2, caps=[2, 2], locs=[(10, 12), (10, 12)])
    a = ok_order(place(100, drop=D1))
    b = place(100, drop=(14, 13))
    if b[0] == 409 or not a["dispatches"]: raise Skip("not both dispatched")
    holder = {}
    for c in call("GET", "/couriers", token=OPS)[1]["couriers"]:
        for o in c["order_ids"]: holder[o] = c["courier_id"]
    ids = [a["order"]["order_id"], b[1]["order"]["order_id"]]
    cid = holder[ids[0]]
    if list(holder.values()).count(cid) < 2: raise Skip("the policy did not put both orders on one courier")
    c = int(cid[1:]); other = "c2" if c == 1 else "c1"
    first = get_courier(c)[1]["route"][0]
    need(report(c, "picked_up", first["order_id"], 700)[0] == 200, "first pickup")
    r = offline(c, 700)
    need(r[0] == 200, r[1])
    gone = ids[1] if first["order_id"] == ids[0] else ids[0]
    g = get_order(gone)[1]
    if g["status"] == "dispatched":
        need(g["courier_id"] == other and g["dispatched_at"] == 700, "re-dispatched to the other courier at 700: %s" % g)
        need([d["order_id"] for d in r[1]["dispatches"]] == [gone] and r[1]["dispatches"][0]["courier_id"] == other, "the dispatch is in the response: %s" % (r[1],))
    else:
        need(g["status"] == "placed" and g["courier_id"] is None, "placed again: %s" % g)
        need(tick(760)[0] == 200, "tick")
        g = get_order(gone)[1]
        need(g["courier_id"] in (None, other), "never the offline courier: %s" % g)
    holders = [x["courier_id"] for x in call("GET", "/couriers", token=OPS)[1]["couriers"] if gone in x["order_ids"]]
    need(len(holders) <= 1 and cid not in holders, "at most one courier holds it, not the offline one: %s" % holders)

# ---------------------------------------------------------------- Two-restaurant orders
def two(at=100, rid="r1", second="r3", drop=(14, 12), extra=None, ncouriers=1, locs=None, price=8400, caps=None, traffic=None, shifts=None):
    rst(ncouriers=ncouriers, locs=locs, caps=caps, traffic=traffic, shifts=shifts)
    r = place(at, rid=rid, drop=drop, price=price, extra=dict({"second_restaurant_id": second}, **(extra or {})))
    if r[0] == 409: raise Skip("two-restaurant order refused by the policy under test")
    return ok_order(r)

PREP = {"r1": 600, "r2": 300, "r3": 60}
LOC = {"r1": (10, 12), "r2": (200, 200), "r3": (0, 0)}
def d(a, b): return abs(a[0] - b[0]) + abs(a[1] - b[1])

@check("S4two.validation", "Two-restaurant orders: second_restaurant_id must name a known restaurant other than restaurant_id; anything else is 422 validation_failed (changes nothing)")
def _():
    rst(ncouriers=1)
    for bad in ("r1", "nope", "", 1, True, [], {}, ["r3"], 2.5):
        err(place(100, extra={"second_restaurant_id": bad}), 422, "validation_failed")
    need(summ()[1]["accepted"] == 0, "refused orders create nothing")
    r = place(100, rid="r3", extra={"second_restaurant_id": "r1"})
    need(r[0] in (201, 409), "r3 + r1 valid: %s %s" % (r[0], r[1]))

@check("S4two.fields-and-promise", "Two-restaurant orders: second_restaurant_id, second_ready_at = placed_at + prep_seconds of the second restaurant (null for one-restaurant orders); promised_by = ready + travel(restaurant, second restaurant, ready) + travel(second, dropoff, ready) + 900, ready = max(ready_at, second_ready_at); second_picked_up_at null")
def _():
    drop = (14, 12)
    for first, second, tab in (("r1", "r3", None), ("r3", "r1", None), ("r1", "r3", [(0, 20), (800, 33), (3000, 20)]), ("r3", "r1", [(0, 20), (650, 7)])):
        for at in (100, 300):
            j = two(at=at, rid=first, second=second, drop=drop, traffic=tab, locs=[LOC[first]])
            o = j["order"]
            r1, r2 = at + PREP[first], at + PREP[second]
            ready = max(r1, r2)
            need(o["ready_at"] == r1 and o["second_restaurant_id"] == second and o["second_ready_at"] == r2 and o["second_picked_up_at"] is None, "fields %s" % o)
            rt = rate(tab, ready)
            want = ready + rt * d(LOC[first], LOC[second]) + rt * d(LOC[second], drop) + 900
            need(o["promised_by"] == want, "%s+%s at %d traffic %s: promised_by %s expected %d" % (first, second, at, tab, o["promised_by"], want))
    rst(ncouriers=1)
    j = ok_order(place(100, drop=drop))
    o = j["order"]
    need(o["second_restaurant_id"] is None and o["second_ready_at"] is None and o["second_picked_up_at"] is None and o["cancelled_at"] is None, "null for a one-restaurant order: %s" % o)

@check("S4two.scheduled", "Two-restaurant orders: second_ready_at = scheduled_for for a scheduled order; the earliest scheduled_for allowed follows from the FIRST restaurant's prep_seconds alone")
def _():
    rst(ncouriers=1)
    err(place(100, rid="r1", extra={"second_restaurant_id": "r3", "scheduled_for": 699}), 422, "validation_failed")
    r = place(100, rid="r3", extra={"second_restaurant_id": "r1", "scheduled_for": 160})                 # first = r3 (60 s), second r1 needs 600: still allowed
    need(r[0] in (201, 409), "scheduled_for = at + first prep is valid: %s %s" % (r[0], r[1]))
    rst(ncouriers=1)
    r = place(100, rid="r1", drop=D1, extra={"second_restaurant_id": "r3", "scheduled_for": 5000})
    if r[0] == 409: raise Skip("refused")
    o = ok_order(r)["order"]
    need(o["ready_at"] == 5000 and o["second_ready_at"] == 5000 and o["scheduled_for"] == 5000, "ready times follow scheduled_for: %s" % o)
    need(o["promised_by"] == 5000 + 20 * d(LOC["r1"], LOC["r3"]) + 20 * d(LOC["r3"], D1) + 900, "promised_by %s" % o["promised_by"])

def route_of(c): return get_courier(c)[1]["route"]

@check("S4two.stops-order", "Two-restaurant orders: three stops (pickup, second_pickup, dropoff): the two pickups in either order, the dropoff after both; a courier is to_pickup while its first stop is either pickup")
def _():
    j = two()
    if not j["dispatches"]: raise Skip("not dispatched at once")
    o = j["order"]; r = route_of(1)
    need(sorted(s["action"] for s in r) == ["dropoff", "pickup", "second_pickup"] and all(s["order_id"] == o["order_id"] for s in r) and r[-1]["action"] == "dropoff",
         "route %s" % r)
    need(get_courier(1)[1]["status"] == "to_pickup" and get_courier(1)[1]["order_id"] == o["order_id"], "to_pickup")
    need(o["status"] == "dispatched", "status dispatched")

def play_two(first="r1", second="r3", drop=(14, 12), price=8400, loc=None, at=100):
    """one courier, one two-restaurant order, reports made exactly as the app does; returns (order, steps) with steps = [(action, report_at, location)]"""
    j = two(at=at, rid=first, second=second, drop=drop, price=price, locs=[loc or LOC[first]])
    if not j["dispatches"]: raise Skip("not dispatched at once")
    o = j["order"]; oid = o["order_id"]
    pos = loc or LOC[first]; t = at; steps = []
    for _ in range(3):
        st = route_of(1)[0]
        tgt = {"pickup": LOC[first], "second_pickup": LOC[second], "dropoff": drop}[st["action"]]
        arr = t + 20 * d(pos, tgt)
        ready = {"pickup": o["ready_at"], "second_pickup": o["second_ready_at"], "dropoff": 0}[st["action"]]
        t = max(arr, ready); pos = tgt
        ev = {"pickup": "picked_up", "second_pickup": "second_picked_up", "dropoff": "delivered"}[st["action"]]
        r = rep(1, {"event": ev, "order_id": oid, "at": t})
        need(r[0] == 200, "%s at %d: %s %s" % (ev, t, r[0], r[1]))
        steps.append((st["action"], t, tgt))
    return o, steps

@check("S4two.reports-and-status", "Two-restaurant orders: picked_up (first restaurant, at >= ready_at) and second_picked_up (second restaurant, at >= second_ready_at) in the order of the route; the order stays dispatched until BOTH pickups are reported, then picked_up; the courier is located at that restaurant; refusals wrong_order > wrong_state > not_ready apply to both")
def _():
    j = two()
    if not j["dispatches"]: raise Skip("not dispatched at once")
    o = j["order"]; oid = o["order_id"]
    r = route_of(1); a = r[0]["action"]
    other_ev = "second_picked_up" if a == "pickup" else "picked_up"
    this_ev = "picked_up" if a == "pickup" else "second_picked_up"
    ready_this = o["ready_at"] if a == "pickup" else o["second_ready_at"]
    err(rep(1, {"event": other_ev, "order_id": oid, "at": 5000}), 409, "wrong_state")                  # not the first stop
    err(rep(1, {"event": "delivered", "order_id": oid, "at": 5000}), 409, "wrong_state")
    err(rep(1, {"event": this_ev, "order_id": "zz", "at": 5000}), 409, "wrong_order")
    if ready_this > 100:
        err(rep(1, {"event": this_ev, "order_id": oid, "at": ready_this - 1}), 409, "not_ready")
    need(get_order(oid)[1]["status"] == "dispatched", "refusals change nothing")
    t1 = ready_this
    x = rep(1, {"event": this_ev, "order_id": oid, "at": t1})
    need(x[0] == 200, "first pickup %s" % (x[1],))
    g = get_order(oid)[1]
    key = "picked_up_at" if a == "pickup" else "second_picked_up_at"; okey = "second_picked_up_at" if a == "pickup" else "picked_up_at"
    need(g[key] == t1 and g[okey] is None and g["status"] == "dispatched", "one pickup reported: the order stays dispatched: %s" % g)
    c = x[1]["courier"]
    need(c["location"] == {"x": LOC["r1" if a == "pickup" else "r3"][0], "y": LOC["r1" if a == "pickup" else "r3"][1]} and c["status"] == "to_pickup", "courier at that restaurant, still to_pickup: %s" % c)
    err(cancel(oid, t1 + 1), 409, "too_late")                                                          # one pickup reported counts as picked up for a cancellation
    ready2 = o["second_ready_at"] if a == "pickup" else o["ready_at"]
    err(rep(1, {"event": this_ev, "order_id": oid, "at": t1 + 5}), 409, "wrong_state")                # already reported
    if ready2 > t1 + 1:
        err(rep(1, {"event": other_ev, "order_id": oid, "at": ready2 - 1}), 409, "not_ready")
    t2 = max(ready2, t1 + 20 * d(LOC["r1"], LOC["r3"]))
    x = rep(1, {"event": other_ev, "order_id": oid, "at": t2})
    need(x[0] == 200, "second pickup %s" % (x[1],))
    g = get_order(oid)[1]
    need(g["status"] == "picked_up" and g["picked_up_at"] is not None and g["second_picked_up_at"] is not None, "both pickups reported: picked_up: %s" % g)
    need(x[1]["courier"]["status"] == "to_dropoff", "to_dropoff")
    need(isinstance(g["eta"], int), "picked_up order has an eta")

@check("S4two.money-and-ledger", "Two-restaurant orders: restaurants = floor(price*70/100), second_restaurant = floor(restaurants/2), restaurant = restaurants - second_restaurant, courier = min(600 + pay, price - restaurants), platform = rest; pay = the legs travelled from the first pickup (either) until delivered; the ledger entry gains second_restaurant_id and second_restaurant; restaurant_total sums both parts")
def _():
    for price in (8400, 8401, 1000, 100000):
        for first, second, drop in (("r1", "r3", (14, 12)), ("r3", "r1", (40, 30))):
            o, steps = play_two(first, second, drop, price=price)
            # legs with the order on board: from the first pickup stop to the second, then to the dropoff
            pay = 10 * d(steps[0][2], steps[1][2]) + 10 * d(steps[1][2], steps[2][2])
            rests = price * 70 // 100; sec = rests // 2
            e = call("GET", "/ledger", token=OPS)[1]["entries"][-1]
            want = {"order_id": o["order_id"], "courier_id": "c1", "restaurant_id": first, "second_restaurant_id": second, "price": price, "restaurant": rests - sec,
                    "second_restaurant": sec, "courier": min(600 + pay, price - rests), "platform": price - rests - min(600 + pay, price - rests)}
            need(e == want, "price %d %s+%s: ledger %s expected %s" % (price, first, second, e, want))
            s = summ()[1]
            need(s["restaurant_total"] == rests and s["courier_total"] == want["courier"] and s["platform_total"] == want["platform"] and s["delivered"] == 1,
                 "summary totals sum both restaurants' parts: %s" % s)
    rst(ncouriers=1)
    o = ok_order(place(100, drop=D1))
    if o["dispatches"]:
        need(report(1, "picked_up", o["order"]["order_id"], o["order"]["ready_at"])[0] == 200 and report(1, "delivered", o["order"]["order_id"], o["order"]["ready_at"] + 80)[0] == 200, "single order")
        e = call("GET", "/ledger", token=OPS)[1]["entries"][-1]
        need(e["second_restaurant_id"] is None and e["second_restaurant"] == 0, "null and 0 for a one-restaurant order: %s" % e)

@check("S4two.eta-two-pickups", "Two-restaurant orders / eta: at each pickup the courier waits for THAT restaurant's ready time; eta = the dropoff time along the route, unreported stops no earlier than the highest accepted at")
def _():
    for first, second in (("r1", "r3"), ("r3", "r1")):
        for at in (100, 4000):
            j = two(at=at, rid=first, second=second, drop=(14, 12), locs=[LOC[first]])
            if not j["dispatches"]: continue
            o = j["order"]; r = route_of(1)
            t = at; pos = LOC[first]
            for st in r:
                tgt = {"pickup": LOC[first], "second_pickup": LOC[second], "dropoff": (14, 12)}[st["action"]]
                t = max(t + 20 * d(pos, tgt), at)
                if st["action"] == "pickup": t = max(t, o["ready_at"])
                if st["action"] == "second_pickup": t = max(t, o["second_ready_at"])
                pos = tgt
            need(o["eta"] == t, "%s+%s at %d: eta %s expected %d (route %s)" % (first, second, at, o["eta"], t, [s["action"] for s in r]))
            need(tick(at + 3)[0] == 200, "tick")
            need(get_order(o["order_id"])[1]["eta"] == t or at + 3 > t, "eta after a tick")

@check("S4two.cancel-and-offline-with-second-restaurant", "Two-restaurant orders: a dispatched order cannot be cancelled; a placed one can; an order with one pickup reported stays with a courier that goes offline")
def _():
    rst(ncouriers=1)
    o = placed_far(sched=20000)
    need(cancel(o["order_id"], 200)[0] == 200, "cancel placed")
    r = place(210, rid="r1", drop=D1, extra={"second_restaurant_id": "r3", "scheduled_for": 30000})
    if r[0] == 201 and r[1]["order"]["status"] == "placed":
        oo = r[1]["order"]
        need(cancel(oo["order_id"], 300)[0] == 200 and get_order(oo["order_id"])[1]["second_picked_up_at"] is None, "a placed two-restaurant order can be cancelled")
    j = two(at=400, locs=[LOC["r1"]])
    if not j["dispatches"]: raise Skip("not dispatched at once")
    o = j["order"]; a = route_of(1)[0]["action"]
    ready = o["ready_at"] if a == "pickup" else o["second_ready_at"]
    ev = "picked_up" if a == "pickup" else "second_picked_up"
    need(rep(1, {"event": ev, "order_id": o["order_id"], "at": ready})[0] == 200, "one pickup")
    r = offline(1, ready)
    need(r[0] == 200 and r[1]["courier"]["order_ids"] == [o["order_id"]], "the courier keeps an order with one pickup reported: %s" % (r[1],))
    need(get_order(o["order_id"])[1]["status"] == "dispatched" and get_order(o["order_id"])[1]["courier_id"] == "c1", "still dispatched to it")

# ---------------------------------------------------------------- Undoing a report
def undo_world(loc=(13, 12), drop=D1, at=100, caps=None, ncouriers=1):
    rst(ncouriers=ncouriers, locs=[loc], caps=caps)
    j = ok_order(place(at, drop=drop))
    if not j["dispatches"]: raise Skip("not dispatched at once")
    return j["order"]

@check("S4undo.refusals-and-order", "Undo: refusals, each changing nothing, in this order (after validation and stale_time, R4-1): last accepted report is not picked_up/second_picked_up/delivered (none, offline, undo) 409 wrong_state; order_id not that report's order 409 wrong_order; an undo is never late (stale_time)")
def _():
    o = undo_world(); oid = o["order_id"]
    err(undo(1, oid, 200), 409, "wrong_state")                                   # a courier with no report
    err(rep(1, {"event": "undo", "at": 200}), 422, "validation_failed")          # order_id missing
    err(rep(1, {"event": "undo", "order_id": 5, "at": 200}), 422, "validation_failed")
    err(rep(1, {"event": "undo", "order_id": oid, "at": 200, "x": 1}), 422, "validation_failed")
    need(report(1, "picked_up", oid, o["ready_at"])[0] == 200, "pickup")
    err(undo(1, "zz", o["ready_at"] + 5), 409, "wrong_order")
    need(tick(o["ready_at"] + 100)[0] == 200, "tick")
    err(undo(1, oid, o["ready_at"] + 99), 409, "stale_time")
    err(undo(1, "zz", o["ready_at"] + 99), 409, "stale_time")                      # stale before wrong_order
    need(get_order(oid)[1]["picked_up_at"] == o["ready_at"], "refusals change nothing")
    r = undo(1, oid, o["ready_at"] + 100)
    need(r[0] == 200 and set(r[1]) == {"courier", "dispatches", "routes"}, "undo %s" % (r[1],))
    err(undo(1, oid, o["ready_at"] + 101), 409, "wrong_state")                    # last report was an undo
    need(offline(1, o["ready_at"] + 102)[0] == 200, "offline")
    err(undo(1, oid, o["ready_at"] + 103), 409, "wrong_state")                    # last report was offline

@check("S4undo.pickup-taken-back", "Undo of picked_up: the stop is the first stop again; picked_up_at null with the status that follows; the courier is located where it was before that report; it sets out for the stop at the undo's at from there (eta); the stop can be reported again")
def _():
    o = undo_world(loc=(13, 12)); oid = o["order_id"]
    t = o["ready_at"]
    need(report(1, "picked_up", oid, t)[0] == 200, "pickup")
    need(get_courier(1)[1]["location"] == {"x": 10, "y": 12}, "at the restaurant after the report")
    tu = t + 10
    r = undo(1, oid, tu)
    need(r[0] == 200, r[1])
    c = r[1]["courier"]
    need(c["location"] == {"x": 13, "y": 12} and c["status"] == "to_pickup" and c["route"][0] == {"order_id": oid, "action": "pickup"} and c["order_ids"] == [oid], "courier after the undo: %s" % c)
    g = get_order(oid)[1]
    need(g["picked_up_at"] is None and g["status"] == "dispatched" and g["courier_id"] == "c1", "order after the undo: %s" % g)
    need(g["eta"] == tu + 20 * 3 + 20 * 4 if tu + 60 >= o["ready_at"] else True, "eta: the courier sets out at the undo's at (%d) from (13,12): %s" % (tu, g["eta"]))
    need(report(1, "picked_up", oid, tu + 60)[0] == 200, "the stop can be reported again")
    need(get_order(oid)[1]["picked_up_at"] == tu + 60, "picked_up_at")
    need(report(1, "delivered", oid, tu + 140)[0] == 200, "delivered")

@check("S4undo.delivery-taken-back", "Undo of delivered: the order is held again (in its place in order_ids), its ledger entry is removed, delivered_count goes back down, it is valued as one not delivered, the courier is back where it was; the pay the report added is taken off (a re-delivery pays the same, not double)")
def _():
    o = undo_world(loc=(10, 12)); oid = o["order_id"]; price = o["price"]
    need(report(1, "picked_up", oid, o["ready_at"])[0] == 200, "pickup")
    td = o["ready_at"] + 80
    need(report(1, "delivered", oid, td)[0] == 200, "delivered")
    e = call("GET", "/ledger", token=OPS)[1]["entries"]
    rests = price * 70 // 100
    need(len(e) == 1 and e[0]["courier"] == min(600 + 40, price - rests), "ledger before: %s" % e)
    tu = td + 10
    r = undo(1, oid, tu)
    need(r[0] == 200, r[1])
    c = r[1]["courier"]
    need(c["order_ids"] == [oid] and c["delivered_count"] == 0 and c["status"] == "to_dropoff" and c["route"] == [{"order_id": oid, "action": "dropoff"}] and c["location"] == {"x": 10, "y": 12}, "courier %s" % c)
    g = get_order(oid)[1]
    need(g["status"] == "picked_up" and g["delivered_at"] is None and g["picked_up_at"] == o["ready_at"], "order %s" % g)
    need(call("GET", "/ledger", token=OPS)[1]["entries"] == [], "ledger entry removed")
    s = summ()[1]
    need(s["delivered"] == 0 and s["restaurant_total"] == 0 and s["courier_total"] == 0 and s["platform_total"] == 0 and s["value"] == 0, "summary as not delivered: %s" % s)
    t2 = tu + 80
    need(report(1, "delivered", oid, t2)[0] == 200, "delivered again")
    e = call("GET", "/ledger", token=OPS)[1]["entries"]
    need(len(e) == 1 and e[0]["courier"] == min(600 + 40, price - rests) and e[0]["order_id"] == oid, "re-delivery pays the same, the undone report's pay was taken off: %s" % e)
    need(get_courier(1)[1]["delivered_count"] == 1, "delivered_count")

@check("S4undo.as-of", "Undo (as_of): in a read of the past the stop was never made (even between the report and the undo); everything else the undo changes, it changes at its own at")
def _():
    o = undo_world(loc=(10, 12)); oid = o["order_id"]
    need(report(1, "picked_up", oid, o["ready_at"])[0] == 200, "pickup")
    td = o["ready_at"] + 80
    need(report(1, "delivered", oid, td)[0] == 200, "delivered")
    tu = td + 10
    need(undo(1, oid, tu)[0] == 200, "undo")
    t2 = tu + 100
    need(report(1, "delivered", oid, t2)[0] == 200, "delivered again")
    def at_(t): return call("GET", "/orders/%s?as_of=%d" % (oid, t), token=OPS)[1]
    for t in (td, td + 5, tu - 1, tu, tu + 50, t2 - 1):
        x = at_(t)
        need(x["delivered_at"] is None and x["status"] == "picked_up", "as_of=%d: the delivery was never made: %s" % (t, x))
        sm = summ("?as_of=%d" % t)[1]
        need(sm["delivered"] == 0 and sm["courier_total"] == 0, "summary as_of=%d: %s" % (t, sm))
    x = at_(t2)
    need(x["delivered_at"] == t2 and x["status"] == "delivered", "as_of the second delivery: %s" % x)
    need(summ("?as_of=%d" % t2)[1]["delivered"] == 1, "summary as_of the second delivery")
    # the undone pickup: undo it as well
    o2 = undo_world(loc=(13, 12)); oid2 = o2["order_id"]
    need(report(1, "picked_up", oid2, o2["ready_at"])[0] == 200, "pickup")
    need(undo(1, oid2, o2["ready_at"] + 10)[0] == 200, "undo")
    for t in (o2["ready_at"], o2["ready_at"] + 5, o2["ready_at"] + 10):
        x = call("GET", "/orders/%s?as_of=%d" % (oid2, t), token=OPS)[1]
        need(x["picked_up_at"] is None and x["status"] == "dispatched", "as_of=%d: the pickup was never made: %s" % (t, x))

@check("S4undo.orders-dispatched-since-go-back-to-placed", "Undo: every order dispatched to the courier in the response to the report taken back or since goes back to placed (courier_id and dispatched_at null again), as when a courier goes offline; it may be dispatched again, at the undo's at")
def _():
    rst(ncouriers=1, caps=[3], locs=[(10, 12)])
    a = ok_order(place(100, drop=D1))
    if not a["dispatches"]: raise Skip("a not dispatched")
    oa = a["order"]
    need(report(1, "picked_up", oa["order_id"], oa["ready_at"])[0] == 200, "pickup a")
    b = place(oa["ready_at"] + 5, drop=(14, 13))
    if b[0] == 409 or not b[1]["dispatches"]: raise Skip("b not dispatched to the courier after the stop")
    ob = b[1]["order"]
    need(get_order(ob["order_id"])[1]["dispatched_at"] == oa["ready_at"] + 5, "b dispatched")
    tu = oa["ready_at"] + 20
    r = undo(1, oa["order_id"], tu)
    need(r[0] == 200, r[1])
    g = get_order(ob["order_id"])[1]
    if g["status"] == "placed":
        need(g["courier_id"] is None and g["dispatched_at"] is None, "b back to placed: %s" % g)
    else:
        need(g["dispatched_at"] == tu and any(d["order_id"] == ob["order_id"] for d in r[1]["dispatches"]), "b dispatched again at the undo's at, in its response: %s %s" % (g, r[1]["dispatches"]))
    c = get_courier(1)[1]
    need(c["route"][0] == {"order_id": oa["order_id"], "action": "pickup"}, "the taken-back stop is first: %s" % c["route"])

@check("S4undo.must-start-until-reported", "Undo: the courier is on its way to the stop again: no response routes it with another first stop until the stop is reported (route items in every response after the undo)")
def _():
    rst(ncouriers=1, caps=[3], locs=[(10, 12)])
    a = ok_order(place(100, drop=D1))
    if not a["dispatches"]: raise Skip("a not dispatched")
    oa = a["order"]; oid = oa["order_id"]
    need(report(1, "picked_up", oid, oa["ready_at"])[0] == 200, "pickup")
    r = undo(1, oid, oa["ready_at"] + 20)
    need(r[0] == 200, r[1])
    first = {"order_id": oid, "action": "pickup"}
    for it in r[1]["routes"]:
        need(it["courier_id"] != "c1" or it["stops"][0] == first, "undo response routes c1 with another first stop: %s" % it)
    for k in range(6):
        t = oa["ready_at"] + 40 + 30 * k
        x = place(t, drop=(14, 12 + k)) if k % 2 == 0 else tick(t)
        if x[0] in (200, 201):
            for it in x[1]["routes"]:
                need(it["courier_id"] != "c1" or it["stops"][0] == first, "response %d routes c1 with another first stop than the taken-back stop: %s" % (k, it))
            need(get_courier(1)[1]["route"][0] == first, "the first stop stays %s" % get_courier(1)[1]["route"])

@check("S4undo.second-pickup-taken-back", "Undo of second_picked_up (two-restaurant order): second_picked_up_at null again, the order stays dispatched, the courier is located where it was before that report and the stop is first again")
def _():
    j = two(at=100, locs=[(10, 12)])
    if not j["dispatches"]: raise Skip("not dispatched at once")
    o = j["order"]; oid = o["order_id"]
    # make the second pickup the first report: only if the route starts with it; otherwise report the first pickup, then undo the second afterwards
    t = 100
    r0 = route_of(1)
    pos = (10, 12); done = []
    for st in r0[:2]:
        tgt = LOC["r1"] if st["action"] == "pickup" else LOC["r3"]
        t = max(t + 20 * d(pos, tgt), o["ready_at"] if st["action"] == "pickup" else o["second_ready_at"]); before = pos; pos = tgt
        ev = "picked_up" if st["action"] == "pickup" else "second_picked_up"
        need(rep(1, {"event": ev, "order_id": oid, "at": t})[0] == 200, "%s" % ev)
        done.append((st["action"], ev, t, before))
    act, ev, tt, before = done[-1]
    need(get_order(oid)[1]["status"] == "picked_up", "both pickups made")
    tu = tt + 5
    r = undo(1, oid, tu)
    need(r[0] == 200, r[1])
    c = r[1]["courier"]
    need(c["location"] == {"x": before[0], "y": before[1]} and c["route"][0] == {"order_id": oid, "action": act}, "courier after the undo: %s (before %s)" % (c, before))
    g = get_order(oid)[1]
    key = "picked_up_at" if act == "pickup" else "second_picked_up_at"
    need(g[key] is None and g["status"] == "dispatched", "order %s" % g)
