"""§3 time, §4 runtime contract, §5 callers."""
import copy
from lib import *

@check("R4.health", "§4 GET /health returns 200 once the service is ready")
def _():
    st, j, _, _ = call("GET", "/health")
    need(st == 200, "health %s" % st)

@check("R4.reset-204", "§4 POST /_test/reset replaces all state with the body and returns 204")
def _():
    reset()
    r = place(10)
    need(r[0] in (201, 409), "place %s" % (r[1],))
    reset()
    r = call("GET", "/orders", token=OPS)
    need(r[0] == 200 and r[1]["orders"] == [] and r[1]["has_more"] is False, "orders after reset: %s" % (r[1],))

@check("R4.reset-initial-courier", "§4 After a reset every courier is idle at its seeded location; no orders")
def _():
    reset(ncouriers=3)
    for i in (1, 2, 3):
        st, j, _, _ = get_courier(i)
        need(st == 200, st)
        loc = COURIER_LOCS[i - 1]
        need(j == {"courier_id": "c%d" % i, "status": "idle", "location": {"x": loc[0], "y": loc[1]}, "order_id": None, "delivered_count": 0, "capacity": 1, "order_ids": [], "route": [], "shift": None, "offline": False}, "courier %s" % j)

@check("R4.reset-replaces-roster", "§4 reset replaces all state (old tokens stop working, new ones work)")
def _():
    reset(ncouriers=3)
    b = reset_body(ncouriers=1)
    b["ops_token"] = "ops-other"
    b["customers"] = [{"customer_id": "z1", "token": "tk-z1"}]
    st, *_r = call("POST", "/_test/reset", b)
    need(st == 204, st)
    err(call("GET", "/orders", token=OPS), 401, "unauthenticated")
    need(call("GET", "/orders", token="ops-other")[0] == 200, "new ops token")
    err(call("GET", "/couriers/c2", token="ops-other"), 404, "not_found")
    reset()

@check("R4.reset-at-zero", "§4 After a reset the highest accepted at is 0")
def _():
    reset()
    r = tick(100); need(r[0] == 200, r[1])
    reset()
    r = tick(0); need(r[0] == 200, "tick at 0 after reset should be accepted: %s" % (r[1],))

def bad_resets():
    base = reset_body(ncouriers=2)
    def mod(f):
        b = copy.deepcopy(base); f(b); return b
    yield "missing-restaurants", mod(lambda b: b.pop("restaurants"))
    yield "missing-couriers", mod(lambda b: b.pop("couriers"))
    yield "missing-customers", mod(lambda b: b.pop("customers"))
    yield "missing-ops-token", mod(lambda b: b.pop("ops_token"))
    yield "extra-top-field", mod(lambda b: b.update(foo=1))
    yield "extra-restaurant-field", mod(lambda b: b["restaurants"][0].update(foo=1))
    yield "extra-courier-field", mod(lambda b: b["couriers"][0].update(foo=1))
    yield "extra-customer-field", mod(lambda b: b["customers"][0].update(foo=1))
    yield "extra-location-field", mod(lambda b: b["couriers"][0]["location"].update(z=1))
    yield "dup-restaurant-id", mod(lambda b: b["restaurants"].append(dict(b["restaurants"][0])))
    yield "dup-courier-id", mod(lambda b: b["couriers"].append(dict(b["couriers"][0], token="other")))
    yield "dup-courier-token", mod(lambda b: b["couriers"][1].update(token=b["couriers"][0]["token"]))
    yield "dup-customer-id", mod(lambda b: b["customers"].append(dict(b["customers"][0], token="other")))
    yield "empty-ops-token", mod(lambda b: b.update(ops_token=""))
    yield "empty-courier-id", mod(lambda b: b["couriers"][0].update(courier_id=""))
    yield "empty-courier-token", mod(lambda b: b["couriers"][0].update(token=""))
    yield "empty-restaurant-id", mod(lambda b: b["restaurants"][0].update(restaurant_id=""))
    yield "x-400", mod(lambda b: b["couriers"][0]["location"].update(x=400))
    yield "y-negative", mod(lambda b: b["restaurants"][0]["location"].update(y=-1))
    yield "x-float", mod(lambda b: b["couriers"][0]["location"].update(x=1.5))
    yield "x-string", mod(lambda b: b["couriers"][0]["location"].update(x="3"))
    yield "location-missing-y", mod(lambda b: b["couriers"][0]["location"].pop("y"))
    yield "courier-id-int", mod(lambda b: b["couriers"][0].update(courier_id=5))
    yield "restaurants-not-list", mod(lambda b: b.update(restaurants={}))
    yield "ops-token-int", mod(lambda b: b.update(ops_token=5))
    yield "prep-string", mod(lambda b: b["restaurants"][0].update(prep_seconds="600"))
    yield "prep-missing", mod(lambda b: b["restaurants"][0].pop("prep_seconds"))
    yield "location-missing", mod(lambda b: b["couriers"][0].pop("location"))

@check("R4.reset-invalid-422-no-change", "§4 An invalid reset body is 422 validation_failed and changes nothing")
def _():
    reset(ncouriers=2)
    r = place(50); need(r[0] == 201 or r[0] == 409, r[1])
    n_before = call("GET", "/orders", token=OPS)[1]
    for name, body in bad_resets():
        r = call("POST", "/_test/reset", body)
        try:
            err(r, 422, "validation_failed")
        except Fail as e:
            raise Fail("%s: %s" % (name, e))
        # state unchanged: old token still works and orders intact
        n = call("GET", "/orders", token=OPS)
        need(n[0] == 200 and n[1] == n_before, "state changed after invalid reset %s: %s" % (name, n[1]))
    for raw in ["not json", "[]", "null", "", '{"restaurants":']:
        r = call("POST", "/_test/reset", raw=raw)
        err(r, 422, "validation_failed")
    n = call("GET", "/orders", token=OPS)
    need(n[1] == n_before, "state changed after malformed reset")

@check("R4.reset-valid-edges", "§4 Ids and tokens are unique non-empty strings; empty lists and boundary locations are valid")
def _():
    b = reset_body(ncouriers=1)
    b["restaurants"][0]["location"] = {"x": 399, "y": 399}
    b["couriers"][0]["location"] = {"x": 0, "y": 0}
    st = call("POST", "/_test/reset", b)[0]
    need(st == 204, "boundary locations 0..399 valid, got %s" % st)
    reset()

@check("R4.error-envelope-404-path", "§4 An unknown id in a path is 404 not_found")
def _():
    reset()
    err(call("GET", "/orders/nope", token=OPS), 404, "not_found")
    err(call("GET", "/couriers/nope", token=OPS), 404, "not_found")
    # courier token is not the owner of "nope": permission first (R5)
    err(call("GET", "/couriers/c9", token=ctok(1)), 403, "forbidden")

@check("R4.validation-body-shapes", "§4 A malformed body, a missing field, a wrong type or a value out of range is 422 validation_failed")
def _():
    reset()
    for raw in ["not json", "[]", "null", "42", '"s"', "", '{"restaurant_id":']:
        err(call("POST", "/orders", raw=raw, token=utok(1)), 422, "validation_failed")
        err(call("POST", "/ticks", raw=raw, token=OPS), 422, "validation_failed")
        err(call("POST", "/couriers/c1/reports", raw=raw, token=ctok(1)), 422, "validation_failed")

@check("R4.check-order-token-first", "§4 Check order: the token comes before everything")
def _():
    reset()
    err(call("POST", "/orders", raw="garbage"), 401, "unauthenticated")
    err(call("POST", "/orders", {"x": 1}, token="wrong"), 401, "unauthenticated")
    err(call("GET", "/orders/nope"), 401, "unauthenticated")
    err(call("GET", "/orders"), 401, "unauthenticated")
    err(call("GET", "/couriers/c1"), 401, "unauthenticated")
    err(call("POST", "/ticks", {"at": 1}), 401, "unauthenticated")
    err(call("POST", "/couriers/nope/reports", {"at": 1}), 401, "unauthenticated")
    err(call("GET", "/orders", headers={"Authorization": "Basic " + OPS}), 401, "unauthenticated")
    err(call("GET", "/orders", headers={"Authorization": OPS}), 401, "unauthenticated")

@check("R4.check-order-permission-before-path", "§4 Check order: what the caller may do comes before ids in the path")
def _():
    reset()
    err(call("GET", "/orders/nope", token=ctok(1)), 403, "forbidden")      # courier may not read orders
    err(call("GET", "/couriers/nope", token=utok(1)), 403, "forbidden")    # customer may not read couriers
    err(call("POST", "/couriers/nope/reports", {"event": "picked_up", "order_id": "x", "at": 1}, utok(1)), 403, "forbidden")
    err(call("POST", "/couriers/nope/reports", {"event": "picked_up", "order_id": "x", "at": 1}, OPS), 403, "forbidden")

@check("R4.check-order-path-before-body", "§4 Check order: ids in the path come before the body")
def _():
    reset()
    err(call("GET", "/orders/nope", token=utok(1)), 404, "not_found")
    err(call("POST", "/couriers/c9/reports", raw="garbage", token=ctok(1)), 403, "forbidden")

@check("R4.check-order-body-before-stale", "§4 Check order: the body comes before stale_time")
def _():
    reset()
    need(tick(500)[0] == 200, "tick")
    err(call("POST", "/ticks", {"at": "x"}, OPS), 422, "validation_failed")
    err(call("POST", "/ticks", {"at": 100, "bogus": 1}, OPS), 422, "validation_failed")
    err(call("POST", "/orders", {"restaurant_id": "nope", "dropoff": {"x": 1, "y": 1}, "price": 5000, "at": 100}, utok(1)), 422, "validation_failed")

# ---- §3 time
@check("R3.stale-time-tick", "§3 A request whose at is lower than the highest at accepted is refused 409 stale_time")
def _():
    reset()
    need(tick(100)[0] == 200, "tick 100")
    err(tick(99), 409, "stale_time")
    need(tick(100)[0] == 200, "equal at is not stale")
    err(tick(0), 409, "stale_time")
    need(tick(101)[0] == 200, "tick 101")

@check("R3.stale-time-orders-reports-share-clock", "§3 The highest accepted at is shared by orders, reports and ticks")
def _():
    reset()
    need(tick(1000)[0] == 200, "tick")
    err(place(999), 409, "stale_time")
    r = place(1000); need(r[0] in (201, 409) and (r[0] == 201 or r[1]["error"]["code"] == "no_capacity"), r[1])
    err(call("POST", "/couriers/c1/reports", {"event": "delivered", "order_id": "zz", "at": 999}, ctok(1)), 409, "wrong_order")   # S3: late reports: no previous report of c1, so not stale

@check("R3.stale-time-before-state", "§3/§4 stale_time is checked before the state the request needs (wrong_order/wrong_state); S3: for a report, stale means below the courier's previous accepted report")
def _():
    reset()
    o = ok_order(place(100))["order"]
    need(tick(1000)[0] == 200, "tick")
    c = int(o["courier_id"][1:]) if o["status"] == "dispatched" else None
    if c is None: raise Skip("order not dispatched")
    need(report(c, "picked_up", o["order_id"], o["ready_at"])[0] == 200, "late pickup")
    err(call("POST", "/couriers/c%d/reports" % c, {"event": "delivered", "order_id": "zz", "at": o["ready_at"] - 1}, ctok(c)), 409, "stale_time")   # below its previous report: stale before wrong_order
    err(call("POST", "/couriers/c%d/reports" % c, {"event": "delivered", "order_id": "zz", "at": o["ready_at"]}, ctok(c)), 409, "wrong_order")

@check("R3.at-validation", "§3 at is an integer number of seconds, 0 or more")
def _():
    reset()
    for bad in [-1, 1.5, "10", None, True, [], {}]:
        err(call("POST", "/ticks", {"at": bad}, OPS), 422, "validation_failed")
    err(call("POST", "/ticks", {}, OPS), 422, "validation_failed")
    need(tick(0)[0] == 200, "at 0 valid")
    need(tick(10**9)[0] == 200, "large at valid")

@check("R3.rejected-does-not-raise-clock", "§3 The highest accepted at rises only with a 200 or 201 response")
def _():
    reset()
    need(tick(100)[0] == 200, "tick")
    # refused with 422 at higher at
    err(call("POST", "/orders", {"restaurant_id": "nope", "dropoff": {"x": 1, "y": 1}, "price": 5000, "at": 5000}, utok(1)), 422, "validation_failed")
    err(call("POST", "/orders", {"restaurant_id": "r1", "dropoff": {"x": 1, "y": 1}, "price": 5, "at": 5000}, utok(1)), 422, "validation_failed")
    err(call("POST", "/couriers/c1/reports", {"event": "delivered", "order_id": "zz", "at": 5000}, ctok(1)), 409, "wrong_order")
    err(call("POST", "/couriers/c1/reports", {"event": "picked_up", "order_id": "zz", "at": 5000}, ctok(1)), 409, "wrong_order")
    need(tick(150)[0] == 200, "refusals at at=5000 must not have raised the clock")

@check("R3.tick-valid-any-at", "§8 A tick is valid at any at (no 60-second alignment)")
def _():
    reset()
    for at in (0, 1, 59, 61, 3605, 3606, 100000):
        need(tick(at)[0] == 200, "tick at %s" % at)

@check("R3.tick-response-shape", "§8 POST /ticks returns 200 {dispatches: [...]}")
def _():
    reset()
    st, j, _, _ = tick(60)
    need(st == 200 and j == {"dispatches": [], "routes": []}, "tick body %s" % (j,))

@check("R3.location-limits", "§3 A location is {x,y} integers 0..399")
def _():
    reset()
    for d in [{"x": 400, "y": 0}, {"x": 0, "y": 400}, {"x": -1, "y": 0}, {"x": 0, "y": -1}, {"x": 1.0, "y": 0}, {"x": "1", "y": 0}, {"x": 1}, {"y": 1}, {}, [], None, {"x": 1, "y": 1, "z": 1}, {"x": True, "y": 1}]:
        err(call("POST", "/orders", {"restaurant_id": "r1", "dropoff": d, "price": 8400, "at": 10}, utok(1)), 422, "validation_failed")
    for d in [(0, 0), (399, 399), (0, 399), (399, 0)]:
        r = place(10, drop=d)
        need(r[0] in (201, 409), "valid dropoff %s => %s %s" % (d, r[0], r[1]))

# ---- §5 callers
@check("R5.401-missing-or-unknown", "§5 A missing or unknown token is 401 unauthenticated")
def _():
    reset()
    err(call("GET", "/orders"), 401, "unauthenticated")
    err(call("GET", "/orders", token="nope"), 401, "unauthenticated")
    err(call("GET", "/orders", token=""), 401, "unauthenticated")
    err(call("POST", "/ticks", {"at": 1}, token="nope"), 401, "unauthenticated")

@check("R5.health-and-test-no-token", "§5 /health and /_test/ need no token")
def _():
    need(call("GET", "/health")[0] == 200, "health")
    reset()

@check("R5.403-matrix", "§5 A token that is known but not allowed to make the call is 403 forbidden (caller table)")
def _():
    reset()
    r = place(10)
    cases = [
        ("POST", "/orders", {"restaurant_id": "r1", "dropoff": {"x": 1, "y": 1}, "price": 5000, "at": 20}, [ctok(1), OPS]),
        ("POST", "/ticks", {"at": 30}, [utok(1), ctok(1)]),
        ("GET", "/orders", None, [utok(1), ctok(1)]),
        ("GET", "/orders/anything", None, [ctok(1)]),
        ("GET", "/couriers/c1", None, [utok(1)]),
        ("GET", "/couriers/c2", None, [utok(1), ctok(1)]),
        ("POST", "/couriers/c1/reports", {"event": "picked_up", "order_id": "x", "at": 40}, [utok(1), OPS, ctok(2)]),
    ]
    for m, p, b, toks in cases:
        for t in toks:
            try:
                err(call(m, p, b, t), 403, "forbidden")
            except Fail as e:
                raise Fail("%s %s with %s: %s" % (m, p, t, e))

@check("R5.403-before-body", "§4/§5 permission is checked before the body")
def _():
    reset()
    err(call("POST", "/ticks", raw="garbage", token=utok(1)), 403, "forbidden")
    err(call("POST", "/orders", raw="garbage", token=OPS), 403, "forbidden")

@check("R5.customer-reads-own-orders", "§5 customer: read their own orders; another customer's order is 404 not 403")
def _():
    reset()
    r = place(10, cust=1); need(r[0] == 201, "need an accepted order on an empty day: %s" % (r[1],))
    oid = r[1]["order"]["order_id"]
    need(get_order(oid, utok(1))[0] == 200, "own order")
    err(get_order(oid, utok(2)), 404, "not_found")
    need(get_order(oid, OPS)[0] == 200, "ops reads")
    err(get_order("nonexistent", utok(2)), 404, "not_found")

@check("R5.courier-reads-own", "§5 courier: read their own courier record; ops reads every courier")
def _():
    reset()
    need(get_courier(1, ctok(1))[0] == 200, "own")
    err(get_courier(2, ctok(1)), 403, "forbidden")
    need(get_courier(2, OPS)[0] == 200, "ops")
    err(call("GET", "/couriers/c7", token=ctok(1)), 403, "forbidden")
    err(call("GET", "/couriers/c7", token=OPS), 404, "not_found")
