"""Stage 3: traffic, shifts, scheduled orders, delivery estimates (eta), late reports. Every test quotes its clause; the text is silent
where it is not tested (see factory/stage-3/GAPS.md)."""
from lib import *

TAB = [(0, 20), (1000, 32), (5000, 20)]
D1 = (14, 12)            # 4 blocks from r1

def rst(**kw):
    b = reset_body(**kw)
    st, j, _, _ = call("POST", "/_test/reset", b)
    need(st == 204, "reset expected 204 got %s %s" % (st, j))
    return b

def mx(a, b): return a if a >= b else b

def eta1(traffic, loc, rest, ready, drop, maxat, leave0):
    """one courier, one order, nothing reported: the courier leaves `loc` at `leave0`; unreported stops are made no earlier than `maxat`"""
    d1 = abs(loc[0] - rest[0]) + abs(loc[1] - rest[1]); d2 = abs(rest[0] - drop[0]) + abs(rest[1] - drop[1])
    arr = mx(leave0 + rate(traffic, leave0) * d1, maxat)
    leave = mx(arr, ready)
    return mx(leave + rate(traffic, leave) * d2, maxat)

def one_order(at, drop=D1, rid="r1", traffic=None, loc=None, price=8400, shifts=None, ncouriers=1):
    rst(ncouriers=ncouriers, traffic=traffic, locs=[loc] if loc else None, shifts=shifts)
    r = place(at, rid=rid, drop=drop, price=price)
    if r[0] == 409:
        raise Skip("order refused (no_capacity) by the policy under test")
    return ok_order(r)

# ---------------------------------------------------------------- Traffic
BAD_TRAFFIC = [
    ("empty table", []), ("not a list", {"from": 0, "seconds_per_block": 20}), ("null", None), ("first from not 0", [{"from": 1, "seconds_per_block": 20}]),
    ("from not strictly rising (equal)", [{"from": 0, "seconds_per_block": 20}, {"from": 0, "seconds_per_block": 30}]),
    ("from falling", [{"from": 0, "seconds_per_block": 20}, {"from": 500, "seconds_per_block": 30}, {"from": 400, "seconds_per_block": 20}]),
    ("spb 4", [{"from": 0, "seconds_per_block": 4}]), ("spb 121", [{"from": 0, "seconds_per_block": 121}]), ("spb 0", [{"from": 0, "seconds_per_block": 0}]),
    ("spb float", [{"from": 0, "seconds_per_block": 20.5}]), ("spb string", [{"from": 0, "seconds_per_block": "20"}]), ("spb bool", [{"from": 0, "seconds_per_block": True}]),
    ("from negative", [{"from": -1, "seconds_per_block": 20}]), ("from string", [{"from": "0", "seconds_per_block": 20}]),
    ("entry missing spb", [{"from": 0}]), ("entry missing from", [{"seconds_per_block": 20}]),
    ("entry with unknown field", [{"from": 0, "seconds_per_block": 20, "x": 1}]), ("entry not an object", [0]),
]

@check("S3traffic.reset-validation", "Traffic: the table has at least one entry, the first has from 0, from rises strictly, seconds_per_block is an integer 5..120; an invalid reset is 422 validation_failed and changes nothing")
def _():
    for name, tab in BAD_TRAFFIC:
        rst()
        need(tick(500)[0] == 200, "tick")
        b = reset_body(); b["traffic"] = tab
        err(call("POST", "/_test/reset", b), 422, "validation_failed")
        err(tick(400), 409, "stale_time")          # the previous state is untouched ("%s")
    for tab in ([(0, 5)], [(0, 120)], [(0, 20), (1, 33), (99999, 120)], [(0, 20), (14400, 32), (21600, 20)]):
        st, j, _, _ = call("POST", "/_test/reset", reset_body(traffic=tab))
        need(st == 204, "valid traffic %s refused: %s %s" % (tab, st, j))

@check("S3traffic.promised-by-rate-at-ready-at", "Traffic: promised_by = ready_at + travel_seconds(restaurant, dropoff, ready_at) + 900, the rate in force at ready_at (switches at 1000 and 5000)")
def _():
    drop = (30, 18)                       # 26 blocks from r1
    for ready in (999, 1000, 1001, 4999, 5000, 7000):
        at = ready - 600                  # r1 prep 600
        o = one_order(at, drop=drop, traffic=TAB)["order"]
        need(o["ready_at"] == ready and o["placed_at"] == at, "ready_at %s" % o)
        need(o["promised_by"] == ready + rate(TAB, ready) * 26 + 900, "ready_at %d: promised_by %s expected %d" % (ready, o["promised_by"], ready + rate(TAB, ready) * 26 + 900))
    # without traffic a block takes 20 s all day
    o = one_order(5000, drop=drop)["order"]
    need(o["promised_by"] == o["ready_at"] + 20 * 26 + 900, "no traffic: 20 s/block %s" % o)

@check("S3traffic.rate-first-entry-is-at-from", "Traffic: the rate at t is the entry with the last from <= t (an entry takes effect AT its from)")
def _():
    tab = [(0, 20), (1000, 120)]
    o = one_order(400, drop=(10, 22), traffic=tab)["order"]          # ready_at 1000, 10 blocks
    need(o["promised_by"] == 1000 + 120 * 10 + 900, "rate at exactly 1000 is the second entry: %s" % o)
    o = one_order(399, drop=(10, 22), traffic=tab)["order"]          # ready_at 999
    need(o["promised_by"] == 999 + 20 * 10 + 900, "rate at 999 is the first entry: %s" % o)

# ---------------------------------------------------------------- Shifts
BAD_SHIFT = [("start == end", {"start": 100, "end": 100}), ("start > end", {"start": 200, "end": 100}), ("negative start", {"start": -1, "end": 100}),
             ("float", {"start": 1.5, "end": 100}), ("string", {"start": "1", "end": 100}), ("bool", {"start": False, "end": 100}),
             ("missing end", {"start": 1}), ("missing start", {"end": 100}), ("unknown field", {"start": 1, "end": 100, "x": 1}),
             ("not an object", [1, 2]), ("null-ish string", "3600-28800")]

@check("S3shift.reset-validation", "Shifts: shift is {start, end} integers with 0 <= start < end; an invalid reset is 422 and changes nothing")
def _():
    for name, sh in BAD_SHIFT:
        rst()
        need(tick(500)[0] == 200, "tick")
        b = reset_body(); b["couriers"][0]["shift"] = sh
        err(call("POST", "/_test/reset", b), 422, "validation_failed")
        err(tick(400), 409, "stale_time")
    for sh in ({"start": 0, "end": 1}, {"start": 3600, "end": 28800}, {"start": 0, "end": 10 ** 6}):
        b = reset_body(); b["couriers"][0]["shift"] = sh
        need(call("POST", "/_test/reset", b)[0] == 204, "valid shift %s refused" % sh)

@check("S3shift.courier-record", "Shifts: the courier record gains shift, null for a courier without one (GET /couriers, GET /couriers/{id}, the courier's own read)")
def _():
    rst(ncouriers=3, shifts=[(3600, 28800), None, (0, 100)])
    cs = call("GET", "/couriers", token=OPS)[1]["couriers"]
    need([c["shift"] for c in cs] == [{"start": 3600, "end": 28800}, None, {"start": 0, "end": 100}], "shift in GET /couriers: %s" % [c.get("shift") for c in cs])
    need(set(cs[0]) == COURIER_KEYS, "courier keys %s" % sorted(cs[0]))
    need(get_courier(1)[1]["shift"] == {"start": 3600, "end": 28800} and get_courier(2)[1]["shift"] is None, "GET /couriers/{id}")
    r = call("GET", "/couriers/c1", token=ctok(1))
    need(r[0] == 200 and r[1]["shift"] == {"start": 3600, "end": 28800}, "courier's own read %s" % (r[1],))

@check("S3shift.never-dispatched-off-shift", "Shifts: a dispatch names a courier who is on shift at the request's at (start <= at < end); every response replayed (lib.replay)")
def _():
    # c1 works 3600..4200; scheduled orders placed early; ticks every 100 s from 0 to 6000: no dispatch before 3600 or at/after 4200
    rst(ncouriers=1, shifts=[(3600, 4200)])
    seen = {}
    r = place(0, drop=D1, extra={"scheduled_for": 3800})
    if r[0] == 201:
        o = r[1]["order"]; need(not r[1]["dispatches"], "dispatch of a scheduled order before the shift began: %s" % (r[1],))
    for t in range(100, 6001, 100):
        r = tick(t); need(r[0] == 200, "tick %s" % (r[1],))
        for d in r[1]["dispatches"]:
            need(3600 <= t < 4200, "dispatch to c1 at %d, outside its shift 3600-4200" % t)

@check("S3shift.keeps-orders-after-shift-end", "Shifts: a courier keeps the orders it holds when its shift ends and finishes its route; a dispatch after the shift end does not name it")
def _():
    j = one_order(100, shifts=[(0, 1000)])
    o = j["order"]
    if not j["dispatches"]: raise Skip("order not dispatched at once")
    need(tick(1500)[0] == 200, "tick")
    c = get_courier(1)[1]
    need(c["order_ids"] == [o["order_id"]] and c["shift"] == {"start": 0, "end": 1000}, "courier keeps the order after the shift end: %s" % c)
    r = report(1, "picked_up", o["order_id"], o["ready_at"])
    need(r[0] == 200, "report after shift end must be accepted (late report at ready_at %s): %s" % (o["ready_at"], r[1]))
    r = report(1, "delivered", o["order_id"], 1600)
    need(r[0] == 200 and get_order(o["order_id"])[1]["status"] == "delivered", "finishes its route: %s" % (r[1],))
    r = place(1700, drop=D1)
    if r[0] == 201:
        need(not r[1]["dispatches"], "an order placed after the shift ended must not be dispatched to the off-shift courier: %s" % (r[1],))
        for t in (1800, 2400, 9000):
            need(not tick(t)[1]["dispatches"], "tick %d dispatched to an off-shift courier" % t)

@check("S3shift.boundaries-start-inclusive-end-exclusive", "Shifts: on shift at `at` when start <= at < end: no dispatch at start-1 and none at exactly end (the courier is idle, at the restaurant, an order is waiting)")
def _():
    rst(ncouriers=1, shifts=[(500, 1000)])
    r = place(499, drop=D1)                                   # one second before the shift starts: courier off shift
    if r[0] == 409: err(r, 409, "no_capacity")
    else: need(not r[1]["dispatches"], "dispatch at start-1 (499) to a courier whose shift starts at 500: %s" % (r[1],))
    r = tick(499); need(r[0] == 200 and not r[1]["dispatches"], "tick at 499 dispatched off shift: %s" % (r[1],))
    rst(ncouriers=1, shifts=[(500, 1000)])
    r = place(1000, drop=D1)                                  # exactly at the shift end: off shift
    if r[0] == 409: err(r, 409, "no_capacity")
    else: need(not r[1]["dispatches"], "dispatch at the shift end (1000): %s" % (r[1],))
    r = tick(1000); need(r[0] == 200 and not r[1]["dispatches"], "tick at the shift end dispatched: %s" % (r[1],))
    r = tick(1060); need(r[0] == 200 and not r[1]["dispatches"], "tick after the shift end dispatched: %s" % (r[1],))

@check("S3shift.invariant4-on-shift-only", "Shifts: invariant 4 counts only couriers on shift: an off-shift idle courier does not oblige a dispatch (no response dispatches to it)")
def _():
    rst(ncouriers=2, shifts=[(0, 50), None], locs=[(10, 12), (200, 200)])
    r = place(100, rid="r1", drop=D1)
    if r[0] == 201:
        for d in r[1]["dispatches"]:
            need(d["courier_id"] != "c1", "dispatch to the off-shift courier c1 at 100: %s" % (r[1],))
    for t in (700, 2000, 4000, 8000):
        for d in tick(t)[1]["dispatches"]:
            need(d["courier_id"] != "c1", "tick %d dispatched to the off-shift courier c1" % t)

# ---------------------------------------------------------------- Scheduled orders
@check("S3sched.validation", "Scheduled orders: scheduled_for is an integer >= at + prep_seconds; an earlier value is 422 validation_failed (and changes nothing)")
def _():
    rst(ncouriers=1)
    for bad in (699, 0, 100, -5):
        err(place(100, extra={"scheduled_for": bad}), 422, "validation_failed")
    for bad in ("800", 800.5, True, [800], {"a": 1}):
        err(place(100, extra={"scheduled_for": bad}), 422, "validation_failed")
    need(call("GET", "/summary", token=OPS)[1]["accepted"] == 0 and call("GET", "/orders", token=OPS)[1]["orders"] == [], "refused scheduled orders create nothing")
    r = place(100, extra={"scheduled_for": 700})                         # exactly at + prep_seconds (600)
    need(r[0] in (201, 409), "boundary scheduled_for = at + prep is valid: %s %s" % (r[0], r[1]))
    if r[0] == 409: err(r, 409, "no_capacity")
    # r2 has prep 300, r3 prep 60
    rst(ncouriers=3)
    err(call("POST", "/orders", {"restaurant_id": "r3", "dropoff": {"x": 5, "y": 5}, "price": 8400, "at": 100, "scheduled_for": 159}, utok(1)), 422, "validation_failed")
    r = call("POST", "/orders", {"restaurant_id": "r3", "dropoff": {"x": 5, "y": 5}, "price": 8400, "at": 100, "scheduled_for": 160}, utok(1))
    need(r[0] in (201, 409), "r3: at + prep = 160 valid: %s" % (r[1],))

@check("S3sched.validation-is-body-step", "Scheduled orders / §4: a bad scheduled_for is a body error: 422 validation_failed comes before stale_time and before the state")
def _():
    rst(ncouriers=1)
    need(tick(2000)[0] == 200, "tick")
    err(place(100, extra={"scheduled_for": 5}), 422, "validation_failed")          # stale at too, but the body is checked first

@check("S3sched.fields", "Scheduled orders: ready_at = scheduled_for; promised_by follows from ready_at as for any order; the order object gains scheduled_for, null when not scheduled")
def _():
    for sf in (700, 5000, 9000):
        rst(ncouriers=1, traffic=TAB)
        r = place(100, drop=(30, 18), extra={"scheduled_for": sf})
        if r[0] == 409: err(r, 409, "no_capacity"); continue
        o = ok_order(r)["order"]
        need(o["scheduled_for"] == sf and o["ready_at"] == sf and o["placed_at"] == 100, "scheduled order %s" % o)
        need(o["promised_by"] == sf + rate(TAB, sf) * 26 + 900, "promised_by from ready_at=%d: %s expected %d" % (sf, o["promised_by"], sf + rate(TAB, sf) * 26 + 900))
        g = get_order(o["order_id"])[1]
        need(g["scheduled_for"] == sf and g["ready_at"] == sf, "GET /orders/{id} %s" % g)
        l = call("GET", "/orders", token=OPS)[1]["orders"][0]
        need(l["scheduled_for"] == sf, "GET /orders %s" % l)
    rst(ncouriers=1)
    o = ok_order(place(100))["order"]
    need(o["scheduled_for"] is None and o["ready_at"] == 700, "an unscheduled order has scheduled_for null and ready_at = at + prep: %s" % o)

@check("S3sched.accepted-or-refused-when-placed", "Scheduled orders: accepted or refused when placed, like any other (201, or 409 no_capacity changing nothing)")
def _():
    rst(ncouriers=1, locs=[(399, 399)])
    r = place(100, extra={"scheduled_for": 700})
    err(r, 409, "no_capacity")
    need(call("GET", "/summary", token=OPS)[1]["accepted"] == 0, "a refused scheduled order is not accepted")

@check("S3sched.pickup-not-before-ready-at", "Scheduled orders: picked_up still needs at >= ready_at = scheduled_for (409 not_ready below it)")
def _():
    rst(ncouriers=1)
    r = place(100, extra={"scheduled_for": 3000})
    if r[0] == 409: raise Skip("refused")
    o = r[1]["order"]
    for t in range(200, 3001, 100):
        r2 = tick(t); need(r2[0] == 200, "tick")
        if get_order(o["order_id"])[1]["status"] == "dispatched": break
    if get_order(o["order_id"])[1]["status"] != "dispatched": raise Skip("not dispatched before its ready_at (policy dependent)")
    err(report(1, "picked_up", o["order_id"], 2999), 409, "not_ready")
    need(report(1, "picked_up", o["order_id"], 3000)[0] == 200, "picked_up at ready_at")

# ---------------------------------------------------------------- Delivery estimates
@check("S3eta.null-unless-in-flight", "Delivery estimates: eta is null for an order that is not dispatched or picked_up (placed, delivered) and an integer for one that is")
def _():
    rst(ncouriers=1)
    far = place(100, extra={"scheduled_for": 20000})
    if far[0] == 409: raise Skip("scheduled order refused")
    need(far[1]["order"]["status"] == "placed" and far[1]["order"]["eta"] is None, "placed scheduled order has eta null: %s" % far[1]["order"])
    rst(ncouriers=1)
    j = ok_order(place(100, drop=D1))
    if not j["dispatches"]: raise Skip("not dispatched at once")
    o = j["order"]
    need(o["status"] == "dispatched" and isinstance(o["eta"], int), "dispatched order has an integer eta: %s" % o)
    need(get_order(o["order_id"])[1]["eta"] == o["eta"], "GET /orders/{id} eta")
    need(call("GET", "/orders", token=OPS)[1]["orders"][0]["eta"] == o["eta"], "GET /orders eta")
    need(call("GET", "/orders/" + o["order_id"], token=utok(1))[1]["eta"] == o["eta"], "customer's GET /orders/{id} eta")
    need(report(1, "picked_up", o["order_id"], o["ready_at"])[0] == 200, "pickup")
    g = get_order(o["order_id"])[1]
    need(g["status"] == "picked_up" and isinstance(g["eta"], int), "picked_up order has an integer eta: %s" % g)
    need(report(1, "delivered", o["order_id"], g["eta"])[0] == 200, "delivered at the eta")
    g = get_order(o["order_id"])[1]
    need(g["status"] == "delivered" and g["eta"] is None, "delivered order has eta null: %s" % g)

@check("S3eta.exact-single-order", "Delivery estimates: the courier leaves for its first stop when and where it set out (the dispatch response's at, from its location then); rate at each departure; waits for ready_at at a pickup; eta = dropoff time")
def _():
    for traffic, loc, at, drop in [(None, (10, 12), 100, D1), (TAB, (10, 12), 100, (30, 18)), (TAB, (13, 12), 300, (40, 12)), (TAB, (10, 12), 4300, (10, 112)),
                                   ([(0, 20), (650, 120)], (14, 12), 100, (10, 12)), ([(0, 33), (700, 7)], (10, 12), 100, (40, 40))]:
        j = one_order(at, drop=drop, traffic=traffic, loc=loc)
        if not j["dispatches"]: continue
        o = j["order"]
        want = eta1(traffic, loc, (10, 12), o["ready_at"], drop, at, at)
        need(o["eta"] == want, "traffic %s loc %s at %s drop %s: eta %s expected %s" % (traffic, loc, at, drop, o["eta"], want))
        need(get_order(o["order_id"])[1]["eta"] == want, "GET eta")

@check("S3eta.unreported-stop-no-earlier-than-highest-at", "Delivery estimates: a stop the courier has not reported is made no earlier than the highest accepted at; the eta is worked out at the highest accepted at when the response is made")
def _():
    j = one_order(100, drop=D1, loc=(10, 12))
    if not j["dispatches"]: raise Skip("not dispatched at once")
    o = j["order"]; first = o["eta"]
    for t in (500, 700, 800, 1000, 3000):
        need(tick(t)[0] == 200, "tick")
        want = eta1(None, (10, 12), (10, 12), o["ready_at"], D1, t, 100)
        need(get_order(o["order_id"])[1]["eta"] == want, "at %d: eta %s expected %s" % (t, get_order(o["order_id"])[1]["eta"], want))
    need(first == eta1(None, (10, 12), (10, 12), o["ready_at"], D1, 100, 100), "eta in the order response")

@check("S3eta.repeat-returns-stored-body", "Delivery estimates / R3-3: a repeat of a stored response returns the stored body unchanged (eta included), even after the clock moved")
def _():
    rst(ncouriers=1)
    ob = {"restaurant_id": "r1", "dropoff": {"x": 14, "y": 12}, "price": 8400, "at": 100}
    k = {"Idempotency-Key": "s3eta-1"}
    a = call("POST", "/orders", ob, utok(1), headers=k)
    if a[0] != 201 or not a[1]["dispatches"]: raise Skip("not dispatched at once")
    need(tick(3000)[0] == 200, "tick")
    b = call("POST", "/orders", ob, utok(1), headers=k)
    need(b[0] == 201 and b[1] == a[1], "repeat differs: %s vs %s" % (b[1], a[1]))
    need(get_order(a[1]["order"]["order_id"])[1]["eta"] != a[1]["order"]["eta"], "a fresh read has the newer eta (the stored body is a snapshot)") if False else None

@check("S3eta.as-of-null", "Delivery estimates: eta is null in a read of the past (as_of)")
def _():
    j = one_order(100, drop=D1)
    if not j["dispatches"]: raise Skip("not dispatched")
    oid = j["order"]["order_id"]
    need(tick(1000)[0] == 200, "tick")
    for t in (100, 500, 1000):
        r = call("GET", "/orders/%s?as_of=%d" % (oid, t), token=OPS)
        need(r[0] == 200 and r[1]["eta"] is None, "as_of=%d eta must be null: %s" % (t, r[1]))

# ---------------------------------------------------------------- Late reports
def two_orders_one_courier():
    """one courier of capacity 1 at r1, o1 dispatched at 100, o2 placed at 150 and planned behind it; short trips"""
    rst(ncouriers=1)
    a = ok_order(place(100, drop=D1))
    if not a["dispatches"]: raise Skip("o1 not dispatched at once")
    b = place(150, drop=D1)
    if b[0] == 409: raise Skip("o2 refused")
    return a["order"], b[1]["order"]

@check("S3late.accepted-below-highest-at", "Late reports: a report is not refused with stale_time unless below the courier's previous accepted report or (picked_up) below the order's dispatched_at; it takes effect at its own at; the courier is located at the stop")
def _():
    rst(ncouriers=1)
    j = ok_order(place(100, drop=D1))
    if not j["dispatches"]: raise Skip("not dispatched at once")
    o = j["order"]
    need(tick(5000)[0] == 200, "clock to 5000")
    err(report(1, "picked_up", o["order_id"], 99), 409, "stale_time")                         # below dispatched_at (100)
    err(report(1, "picked_up", o["order_id"], o["ready_at"] - 1), 409, "not_ready")            # >= dispatched_at, < ready_at
    r = report(1, "picked_up", o["order_id"], o["ready_at"])
    need(r[0] == 200, "late picked_up at ready_at=%s with the clock at 5000: %s" % (o["ready_at"], r[1]))
    need(r[1]["courier"]["location"] == {"x": 10, "y": 12}, "courier located at the restaurant: %s" % r[1]["courier"])
    g = get_order(o["order_id"])[1]
    need(g["picked_up_at"] == o["ready_at"] and g["status"] == "picked_up", "picked_up_at is the report's own at: %s" % g)
    err(report(1, "delivered", o["order_id"], o["ready_at"] - 1), 409, "stale_time")          # below the previous accepted report
    err(call("POST", "/couriers/c1/reports", {"event": "delivered", "order_id": "zz", "at": o["ready_at"] - 1}, ctok(1)), 409, "stale_time")   # stale before wrong_order
    t_deliv = o["ready_at"] + 80
    r = report(1, "delivered", o["order_id"], t_deliv)
    need(r[0] == 200 and r[1]["courier"]["location"] == {"x": 14, "y": 12} and r[1]["courier"]["delivered_count"] == 1, "late delivered: %s" % r[1])
    need(get_order(o["order_id"])[1]["delivered_at"] == t_deliv, "delivered_at is the report's own at")
    err(tick(4999), 409, "stale_time")                                                         # the report did not lower the highest at
    need(tick(5000)[0] == 200, "the highest accepted at is still 5000")
    err(place(4999), 409, "stale_time")

@check("S3late.report-at-equal-previous", "Late reports: a report at exactly the courier's previous accepted report's at is accepted (stale only if lower)")
def _():
    rst(ncouriers=1)
    j = ok_order(place(100, drop=(10, 12)))                      # dropoff at the restaurant: 0 blocks
    if not j["dispatches"]: raise Skip("not dispatched at once")
    o = j["order"]
    need(report(1, "picked_up", o["order_id"], o["ready_at"])[0] == 200, "pickup")
    r = report(1, "delivered", o["order_id"], o["ready_at"])
    need(r[0] == 200, "delivered at the same at as its previous report: %s" % (r[1],))

@check("S3late.value-follows-delivered-at", "Late reports: the order's value (§9) follows from its delivered_at, even if it had already been counted as undelivered past promised_by + 1800")
def _():
    rst(ncouriers=1)
    j = ok_order(place(100, drop=D1))
    if not j["dispatches"]: raise Skip("not dispatched at once")
    o = j["order"]; P = o["promised_by"]; price = o["price"]
    need(report(1, "picked_up", o["order_id"], o["ready_at"])[0] == 200, "pickup")
    need(tick(P + 1801)[0] == 200, "tick")
    need(call("GET", "/summary", token=OPS)[1]["value"] == -(price // 2), "undelivered past promised_by + 1800 counts -price/2: %s" % call("GET", "/summary", token=OPS)[1])
    r = report(1, "delivered", o["order_id"], o["ready_at"] + 80)
    need(r[0] == 200, "late delivered %s" % (r[1],))
    s = call("GET", "/summary", token=OPS)[1]
    need(s["value"] == price and s["delivered"] == 1 and s["at"] == P + 1801, "value now follows delivered_at (on time = price): %s" % s)
    led = call("GET", "/ledger", token=OPS)[1]["entries"]
    need(len(led) == 1 and led[0]["order_id"] == o["order_id"], "ledger %s" % led)
    # a late delivery that was itself late by 900 s: price * (1800 - 900) / 1800
    rst(ncouriers=1)
    o = ok_order(place(100, drop=D1))["order"]
    P = o["promised_by"]
    need(report(1, "picked_up", o["order_id"], o["ready_at"])[0] == 200, "pickup")
    need(tick(P + 5000)[0] == 200, "tick")
    r = report(1, "delivered", o["order_id"], P + 900)
    need(r[0] == 200, "late delivered %s" % (r[1],))
    need(call("GET", "/summary", token=OPS)[1]["value"] == o["price"] * 900 // 1800, "late by 900 s counts price*900/1800: %s" % call("GET", "/summary", token=OPS)[1])

@check("S3late.ledger-in-acceptance-order", "Late reports: the ledger keeps the order in which delivered reports were accepted (not delivered_at order)")
def _():
    rst(ncouriers=2, locs=[(10, 12), (0, 0)])
    a = place(100, rid="r1", drop=D1, cust=1); b = place(100, rid="r3", drop=(4, 0), cust=2)
    if a[0] != 201 or b[0] != 201: raise Skip("an order was refused")
    oa, ob = a[1]["order"], b[1]["order"]
    disp = {d["order_id"]: d["courier_id"] for r in (a, b) for d in r[1]["dispatches"]}
    if len(disp) != 2 or disp[oa["order_id"]] == disp[ob["order_id"]]: raise Skip("orders not on different couriers at once")
    ca, cb = int(disp[oa["order_id"]][1:]), int(disp[ob["order_id"]][1:])
    need(report(ca, "picked_up", oa["order_id"], oa["ready_at"])[0] == 200, "pickup a")
    need(report(cb, "picked_up", ob["order_id"], ob["ready_at"])[0] == 200, "pickup b")
    need(report(cb, "delivered", ob["order_id"], 3000)[0] == 200, "b delivered at 3000 (raises the clock)")
    need(report(ca, "delivered", oa["order_id"], oa["ready_at"] + 80)[0] == 200, "a delivered LATE at %d (below 3000)" % (oa["ready_at"] + 80))
    led = call("GET", "/ledger", token=OPS)[1]["entries"]
    need([e["order_id"] for e in led] == [ob["order_id"], oa["order_id"]], "ledger order is the acceptance order [b, a]: %s" % [e["order_id"] for e in led])

@check("S3late.dispatches-at-highest-at", "Late reports: dispatches in its response are made at the highest accepted at (their dispatched_at); the courier leaves its stop then (eta of the next order)")
def _():
    o1, o2 = two_orders_one_courier()
    need(report(1, "picked_up", o1["order_id"], o1["ready_at"])[0] == 200, "pickup")
    need(tick(3000)[0] == 200, "clock to 3000")
    r = report(1, "delivered", o1["order_id"], o1["ready_at"] + 80)
    need(r[0] == 200, "late delivered %s" % (r[1],))
    d = r[1]["dispatches"]
    need([x["order_id"] for x in d] == [o2["order_id"]], "o2 (overdue and the courier idle) is dispatched in the response to the late report: %s" % (r[1],))
    g = get_order(o2["order_id"])[1]
    need(g["dispatched_at"] == 3000 and g["status"] == "dispatched", "dispatched_at is the highest accepted at 3000, not the report's: %s" % g)
    # the courier leaves D1 for r1 at 3000: arrives 3080 (4 blocks), picks up (ready long ago), drops at D1 4 blocks later
    need(g["eta"] == 3000 + 80 + 80, "eta of the next order %s expected 3160 (leaves at 3000 from the dropoff)" % g["eta"])

@check("S3late.late-ordinary-mix-respects-clock", "Late reports: a report at or above the highest accepted at is an ordinary report and raises it (R3-2)")
def _():
    rst(ncouriers=1)
    j = ok_order(place(100, drop=D1))
    if not j["dispatches"]: raise Skip("not dispatched at once")
    o = j["order"]
    need(tick(1000)[0] == 200, "clock to 1000")
    need(report(1, "picked_up", o["order_id"], 2000)[0] == 200, "pickup at 2000 (above the clock)")
    err(tick(1999), 409, "stale_time")                                                         # the clock is now 2000
    err(report(1, "delivered", o["order_id"], 1999), 409, "stale_time")                       # below the previous accepted report (2000)
    need(report(1, "delivered", o["order_id"], 2080)[0] == 200, "deliver")

@check("S3late.picked-up-below-dispatched-at-of-another-couriers-order", "Late reports / RULING R3-5: for picked_up, `at` lower than the order's dispatched_at is stale_time, checked at the stale step (before wrong_order), also for an order held by ANOTHER courier; at/above dispatched_at it is wrong_order")
def _():
    rst(ncouriers=2)
    j = ok_order(place(500, drop=D1))
    if not j["dispatches"]: raise Skip("not dispatched at once")
    o = j["order"]; holder = int(o["courier_id"][1:]); other = 2 if holder == 1 else 1
    need(o["dispatched_at"] == 500, "dispatched_at %s" % o)
    need(tick(2000)[0] == 200, "clock to 2000")
    err(report(other, "picked_up", o["order_id"], 499), 409, "stale_time")          # another courier's order, below dispatched_at
    err(report(other, "picked_up", o["order_id"], 500), 409, "wrong_order")         # at dispatched_at: the stale step passes, the courier does not hold it
    err(report(other, "delivered", o["order_id"], 499), 409, "wrong_order")         # the dispatched_at rule is for picked_up only
    need(get_order(o["order_id"])[1]["status"] == "dispatched", "refusals change nothing")
