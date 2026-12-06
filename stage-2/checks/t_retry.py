"""§10 retries / idempotency."""
import json, threading
from lib import *

def K(s): return {"Idempotency-Key": s}

def count_orders():
    return len(call("GET", "/orders?limit=200", token=OPS)[1]["orders"])

@check("R10.key-required", "§10 POST /orders, /reports, /ticks require an Idempotency-Key of 1 to 200 characters; missing or invalid is 422 validation_failed")
def _():
    reset()
    ob = {"restaurant_id": "r1", "dropoff": {"x": 1, "y": 1}, "price": 5000, "at": 50}
    for bad in (None, "", "k" * 201, "k" * 500):
        hd = {} if bad is None else {"Idempotency-Key": bad}
        r = call("POST", "/orders", ob, utok(1), headers=hd, nokey=True)
        try:
            err(r, 422, "validation_failed")
            err(call("POST", "/ticks", {"at": 50}, OPS, headers=hd, nokey=True), 422, "validation_failed")
            err(call("POST", "/couriers/c1/reports", {"event": "delivered", "order_id": "x", "at": 50}, ctok(1), headers=hd, nokey=True), 422, "validation_failed")
        except Fail as e:
            raise Fail("key %r: %s" % (bad if bad is None else bad[:10] + "..(%d)" % len(bad), e))
    need(count_orders() == 0 and summ_at() == 0, "refused requests change nothing")
    for good in ("k", "k" * 200, "a b/c:d-e"):
        hd = {"Idempotency-Key": good}
        r = call("POST", "/ticks", {"at": 60}, OPS, headers=hd, nokey=True)
        need(r[0] == 200, "valid key %r length %d: %s" % (good[:5], len(good), r[1]))

def summ_at():
    return call("GET", "/summary", token=OPS)[1]["at"]

@check("R10.key-check-order", "§4/R1-3 missing key is checked in the body step: after token/permission/path ids, before stale_time and state")
def _():
    reset()
    need(tick(500)[0] == 200, "tick")
    ob = {"restaurant_id": "r1", "dropoff": {"x": 1, "y": 1}, "price": 5000, "at": 10}
    err(call("POST", "/orders", ob, utok(1), nokey=True), 422, "validation_failed")          # not 409 stale_time
    err(call("POST", "/orders", ob, token=None, nokey=True), 401, "unauthenticated")
    err(call("POST", "/orders", ob, OPS, nokey=True), 403, "forbidden")
    err(call("POST", "/couriers/c9/reports", {"event": "delivered", "order_id": "x", "at": 10}, ctok(1), nokey=True), 403, "forbidden")
    err(call("POST", "/couriers/c1/reports", {"event": "delivered", "order_id": "x", "at": 10}, ctok(1), nokey=True), 422, "validation_failed")
    err(call("POST", "/ticks", {"at": 10}, OPS, nokey=True), 422, "validation_failed")

@check("R10.repeat-returns-first-response", "§10 same key, same body: the first response again, status and body; no second order, dispatch")
def _():
    reset(ncouriers=2)
    ob = {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 100}
    r1 = call("POST", "/orders", ob, utok(1), headers=K("kk1"))
    need(r1[0] == 201, r1[1])
    n = count_orders()
    for _i in range(3):
        r2 = call("POST", "/orders", ob, utok(1), headers=K("kk1"))
        need(r2[0] == r1[0] and r2[1] == r1[1], "repeat differs: %s vs %s" % (r2[1], r1[1]))
    need(count_orders() == n == 1, "no second order")
    cs = [get_courier(i)[1] for i in (1, 2)]
    need(sum(1 for c in cs if c["status"] != "idle") <= 1, "no second dispatch")

@check("R10.repeat-tick-and-report", "§10 repeated tick and report return the first response and change nothing")
def _():
    reset(ncouriers=2)
    r = place(100, rid="r3", drop=(1, 1)); need(r[0] == 201, r[1])
    o = r[1]["order"]
    t1 = call("POST", "/ticks", {"at": 200}, OPS, headers=K("t1"))
    need(t1[0] == 200, t1[1])
    t2 = call("POST", "/ticks", {"at": 200}, OPS, headers=K("t1"))
    need(t2[0] == 200 and t2[1] == t1[1], "tick repeat %s vs %s" % (t2[1], t1[1]))
    od = get_order(o["order_id"])[1]
    c = int(od["courier_id"][1:])
    need(od["status"] == "dispatched", "dispatched")
    body = {"event": "picked_up", "order_id": o["order_id"], "at": 1000}
    p1 = call("POST", "/couriers/c%d/reports" % c, body, ctok(c), headers=K("p1"))
    need(p1[0] == 200, p1[1])
    # repeat after the clock moved on: recognised before stale_time
    need(tick(5000)[0] == 200, "tick 5000")
    p2 = call("POST", "/couriers/c%d/reports" % c, body, ctok(c), headers=K("p1"))
    need(p2[0] == 200 and p2[1] == p1[1], "report repeat after later tick: %s vs %s" % (p2[1], p1[1]))
    d1 = call("POST", "/couriers/c%d/reports" % c, {"event": "delivered", "order_id": o["order_id"], "at": 5100}, ctok(c), headers=K("d1"))
    need(d1[0] == 200, d1[1])
    d2 = call("POST", "/couriers/c%d/reports" % c, {"event": "delivered", "order_id": o["order_id"], "at": 5100}, ctok(c), headers=K("d1"))
    need(d2[0] == 200 and d2[1] == d1[1], "delivered repeat")
    need(call("GET", "/ledger", token=OPS)[1]["entries"].__len__() == 1, "no second ledger entry")
    need(call("GET", "/couriers/c%d" % c, token=OPS)[1]["delivered_count"] == 1, "delivered_count once")

@check("R10.repeat-before-stale-time", "§10 A repeat is recognised before the stale_time check, so a retry of an earlier request still returns its response")
def _():
    reset()
    ob = {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 100}
    r1 = call("POST", "/orders", ob, utok(1), headers=K("e1"))
    need(r1[0] == 201, r1[1])
    need(tick(9000)[0] == 200, "tick")
    r2 = call("POST", "/orders", ob, utok(1), headers=K("e1"))
    need(r2[0] == 201 and r2[1] == r1[1], "retry after clock moved: %s %s" % (r2[0], r2[1]))
    # a new key with the same stale body is stale
    err(call("POST", "/orders", ob, utok(1), headers=K("e2")), 409, "stale_time")

@check("R10.repeat-of-refusal", "§10 A repeat of a first response that was a refusal returns that refusal")
def _():
    reset(ncouriers=1)
    r = place(100, rid="r3", drop=(1, 1)); need(r[0] == 201, r[1])
    o = r[1]["order"]
    body = {"event": "delivered", "order_id": o["order_id"], "at": 200}
    r1 = call("POST", "/couriers/c1/reports", body, ctok(1), headers=K("w1"))
    # either wrong_state (dispatched, to_pickup) 
    need(r1[0] == 409, r1[1])
    code = r1[1]["error"]["code"]
    need(code in ("wrong_state", "wrong_order"), code)
    # now make the same request legitimate: pick up, then repeat the earlier refused key
    if not r[1]["dispatches"]:
        tick(210)
    need(report(1, "picked_up", o["order_id"], 400)[0] == 200, "pickup")
    r2 = call("POST", "/couriers/c1/reports", dict(body, at=200), ctok(1), headers=K("w1"))
    need(r2[0] == r1[0] and r2[1] == r1[1], "repeat of refusal must return the stored refusal, got %s %s" % (r2[0], r2[1]))
    need(get_order(o["order_id"])[1]["status"] == "picked_up", "refusal repeat changes nothing")

@check("R10.key-reuse-different-body", "§10 same key with a different body is 409 idempotency_key_reuse, even if at is also stale")
def _():
    reset()
    ob = {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 100}
    need(call("POST", "/orders", ob, utok(1), headers=K("x1"))[0] == 201, "first")
    n = count_orders()
    for mod in ({"price": 8401}, {"at": 101}, {"dropoff": {"x": 31, "y": 18}}, {"restaurant_id": "r2"}):
        err(call("POST", "/orders", dict(ob, **mod), utok(1), headers=K("x1")), 409, "idempotency_key_reuse")
    need(tick(5000)[0] == 200, "tick")
    err(call("POST", "/orders", dict(ob, price=1111, at=5), utok(1), headers=K("x1")), 409, "idempotency_key_reuse")
    need(count_orders() == n, "nothing changed")
    # ticks
    need(call("POST", "/ticks", {"at": 6000}, OPS, headers=K("x2"))[0] == 200, "tick key")
    err(call("POST", "/ticks", {"at": 6001}, OPS, headers=K("x2")), 409, "idempotency_key_reuse")
    need(summ_at() == 6000, "at unchanged by reuse")

@check("R10.key-reuse-vs-validation", "§4 order: body (422) before repeated key (409)")
def _():
    reset()
    need(call("POST", "/ticks", {"at": 10}, OPS, headers=K("v1"))[0] == 200, "first")
    err(call("POST", "/ticks", {"at": "x"}, OPS, headers=K("v1")), 422, "validation_failed")

@check("R10.key-scoped-to-caller", "§10 Keys are scoped to the caller: two callers may use the same key independently")
def _():
    reset(ncouriers=6)
    ob = {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 100}
    a = call("POST", "/orders", ob, utok(1), headers=K("same"))
    b = call("POST", "/orders", ob, utok(2), headers=K("same"))
    need(a[0] == 201 and b[0] == 201, "both accepted: %s %s" % (a[1], b[1]))
    need(a[1]["order"]["order_id"] != b[1]["order"]["order_id"], "distinct orders")
    need(a[1]["order"]["customer_id"] == "u1" and b[1]["order"]["customer_id"] == "u2", "owners")
    # different bodies for the same key by different callers: no conflict
    c = call("POST", "/orders", dict(ob, price=2000), utok(1), headers=K("other1"))
    d = call("POST", "/orders", dict(ob, price=3000), utok(2), headers=K("other1"))
    for x in (c, d):
        need(not (x[0] == 409 and x[1]["error"]["code"] == "idempotency_key_reuse"), "no cross-caller conflict: %s" % (x[1],))
    # a key a customer used is free for a courier / ops
    e = call("POST", "/ticks", {"at": 200}, OPS, headers=K("same"))
    need(e[0] == 200, "ops same key: %s" % (e[1],))

@check("R10.key-body-equality-parsed", "§10/R1-2 same body = same parsed JSON (field order and whitespace do not matter)")
def _():
    reset()
    raw1 = '{"restaurant_id":"r1","dropoff":{"x":30,"y":18},"price":8400,"at":100}'
    raw2 = '{ "at": 100, "price": 8400, "dropoff": {"y": 18, "x": 30}, "restaurant_id": "r1" }'
    a = call("POST", "/orders", raw=raw1, token=utok(1), headers=K("pj"))
    b = call("POST", "/orders", raw=raw2, token=utok(1), headers=K("pj"))
    need(a[0] == 201 and b[0] == 201 and a[1] == b[1], "equal parsed body is a repeat: %s / %s" % (a[1], b[1]))
    need(count_orders() == 1, "one order")

@check("R10.concurrent-same-key", "§1/§10 concurrent repeats of one key create exactly one order and all get the same response")
def _():
    reset(ncouriers=5); loose().__enter__()
    ob = {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 100}
    res = [None] * 24
    def w(i):
        res[i] = call("POST", "/orders", ob, utok(1), headers=K("conc"))
    ts = [threading.Thread(target=w, args=(i,)) for i in range(24)]
    [t.start() for t in ts]; [t.join() for t in ts]
    need(all(r[0] == 201 and r[1] == res[0][1] for r in res), "all responses identical: %s" % sorted({(r[0], json.dumps(r[1])[:80]) for r in res}))
    need(count_orders() == 1, "exactly one order, got %d" % count_orders())
    busy = [i for i in range(1, 6) if get_courier(i)[1]["status"] != "idle"]
    need(len(busy) <= 1, "at most one courier dispatched: %s" % busy)

@check("R10.concurrent-tick-same-key", "§1.1 concurrent repeats of one tick key dispatch each order once")
def _():
    reset(ncouriers=3)
    for i in range(3):
        need(place(100 + i, rid="r3", drop=(i, 1))[0] == 201, "place")
    loose().__enter__()
    res = [None] * 20
    def w(i):
        res[i] = call("POST", "/ticks", {"at": 300}, OPS, headers=K("ct"))
    ts = [threading.Thread(target=w, args=(i,)) for i in range(20)]
    [t.start() for t in ts]; [t.join() for t in ts]
    need(all(r[0] == 200 and r[1] == res[0][1] for r in res), "identical tick responses")
    ods = call("GET", "/orders", token=OPS)[1]["orders"]
    cs = [o["courier_id"] for o in ods if o["courier_id"]]
    need(len(cs) == len(set(cs)), "a courier carries one order: %s" % cs)

def far_world():
    b = reset_body(ncouriers=1)
    b["couriers"][0]["location"] = {"x": 399, "y": 399}      # 15,500+ s from r1: any order at r1 is undeliverable on time
    need(call("POST", "/_test/reset", b)[0] == 204, "reset")

@check("R6.no-capacity-refusal", "§6 Refused: 409 no_capacity, nothing is created, the clock does not rise (only the starting policy's reading: an undeliverable order is refused; if accepted this check notes nothing)")
def _():
    far_world()
    ob = {"restaurant_id": "r1", "dropoff": {"x": 11, "y": 12}, "price": 2000, "at": 500}
    r = call("POST", "/orders", ob, utok(1), headers=K("nc1"))
    if r[0] == 201:
        return   # service chose to accept; its own decision
    err(r, 409, "no_capacity")
    need(count_orders() == 0, "refusal created an order")
    s = call("GET", "/summary", token=OPS)[1]
    need(s["accepted"] == 0 and s["at"] == 0 and s["value"] == 0, "refusal changes nothing: %s" % s)
    need(tick(100)[0] == 200, "clock did not rise with a 409 (tick at 100 < 500 is still valid)")

@check("R10.repeat-of-no-capacity", "§10 That includes a first response that was a refusal (409 no_capacity)")
def _():
    far_world()
    ob = {"restaurant_id": "r1", "dropoff": {"x": 11, "y": 12}, "price": 2000, "at": 500}
    r = call("POST", "/orders", ob, utok(1), headers=K("nc2"))
    if r[0] == 201:
        return
    err(r, 409, "no_capacity")
    r2 = call("POST", "/orders", ob, utok(1), headers=K("nc2"))
    need(r2[0] == 409 and r2[1] == r[1], "repeat of a refusal must return it again: %s %s" % (r2[0], r2[1]))
    need(tick(900)[0] == 200, "tick")
    r3 = call("POST", "/orders", ob, utok(1), headers=K("nc2"))      # stale at, but a repeat is recognised first
    need(r3[0] == 409 and r3[1] == r[1], "repeat after the clock moved: %s %s" % (r3[0], r3[1]))
    err(call("POST", "/orders", dict(ob, price=2001), utok(1), headers=K("nc2")), 409, "idempotency_key_reuse")
    need(count_orders() == 0, "no order created by repeats")

@check("R4.reset-clears-keys", "§4 reset replaces all state, including completed responses of §10: a key used before the reset is new after it")
def _():
    reset()
    need(call("POST", "/ticks", {"at": 500}, OPS, headers=K("rk"))[0] == 200, "first")
    reset()
    r = call("POST", "/ticks", {"at": 20}, OPS, headers=K("rk"))
    need(r[0] == 200, "after reset the old key is free (got %s %s)" % (r[0], r[1]))
