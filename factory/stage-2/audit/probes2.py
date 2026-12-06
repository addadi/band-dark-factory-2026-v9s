#!/usr/bin/env python3
"""Auditor black-box probes for dispatch stage 1.  Usage:
  probes.py main  BASE_URL [--only SUBSTR]      run all probes (resets state first)
  probes.py snap  BASE_URL FILE                 dump state + recorded idempotent calls
  probes.py cmp   BASE_URL FILE                 compare against snapshot after restart
Exit code 0 = all pass.  Standard library only."""
import http.client, json, sys, threading, time, urllib.parse

URL = None
FAILS = []
PASSES = [0]
LAT = []


def conn():
    u = urllib.parse.urlparse(URL)
    return http.client.HTTPConnection(u.hostname, u.port, timeout=12)


def call(method, path, body=None, token=None, key=None, raw=None, headers=None):
    h = {}
    if token is not None:
        h["Authorization"] = "Bearer " + token
    if key is not None:
        h["Idempotency-Key"] = key
    if headers:
        h.update(headers)
    data = None
    if raw is not None:
        data = raw
    elif body is not None:
        data = json.dumps(body).encode()
    if data is not None:
        h["Content-Type"] = "application/json"
    c = conn()
    t = time.time()
    try:
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        txt = r.read()
    finally:
        c.close()
    LAT.append(time.time() - t)
    try:
        js = json.loads(txt) if txt else None
    except Exception:
        js = {"_raw": txt.decode("latin1")}
    return r.status, js


def check(name, cond, detail=""):
    if cond:
        PASSES[0] += 1
    else:
        FAILS.append(f"{name} :: {str(detail)[:300]}")
        print("FAIL", name, str(detail)[:300], flush=True)


def eq(name, got, want):
    check(name, got == want, f"got {got!r} want {want!r}")


def err(name, resp, status, code):
    s, b = resp
    ok = s == status and isinstance(b, dict) and b.get("error", {}).get("code") == code and \
        isinstance(b["error"].get("message"), str)
    check(name, ok, f"got {s} {b!r} want {status} {code}")


FIX = {
    "restaurants": [
        {"restaurant_id": "r1", "location": {"x": 10, "y": 12}, "prep_seconds": 600},
        {"restaurant_id": "r2", "location": {"x": 200, "y": 200}, "prep_seconds": 300},
    ],
    "couriers": [
        {"courier_id": "c1", "location": {"x": 3, "y": 40}, "token": "tc1"},
        {"courier_id": "c2", "location": {"x": 100, "y": 100}, "token": "tc2"},
    ],
    "customers": [
        {"customer_id": "u1", "token": "tu1"},
        {"customer_id": "u2", "token": "tu2"},
    ],
    "ops_token": "tops",
}
OPS, U1, U2, C1, C2 = "tops", "tu1", "tu2", "tc1", "tc2"
_k = [0]


def K():
    _k[0] += 1
    return f"k{int(time.time()*1000)%10**8}-{_k[0]}"


def reset(fix=None):
    s, b = call("POST", "/_test/reset", fix or FIX)
    assert s == 204, (s, b)


def place(tok, at, rid="r1", drop=(30, 18), price=8400, key=None, **kw):
    body = {"restaurant_id": rid, "dropoff": {"x": drop[0], "y": drop[1]}, "price": price, "at": at}
    body.update(kw)
    return call("POST", "/orders", body, tok, key or K())


def report(cid, tok, ev, oid, at, key=None):
    return call("POST", f"/couriers/{cid}/reports", {"event": ev, "order_id": oid, "at": at}, tok, key or K())


def tick(at, key=None):
    return call("POST", "/ticks", {"at": at}, OPS, key or K())


def travel(a, b):
    return 20 * (abs(a[0] - b[0]) + abs(a[1] - b[1]))


# ---------------------------------------------------------------- probes
def p_health():
    eq("health", call("GET", "/health")[0], 200)


def p_auth():
    reset()
    err("noauth orders", call("POST", "/orders", {"restaurant_id": "r1"}, None, K()), 401, "unauthenticated")
    err("badtoken orders", call("POST", "/orders", {}, "nope", K()), 401, "unauthenticated")
    err("noauth get", call("GET", "/orders/x"), 401, "unauthenticated")
    err("noauth summary", call("GET", "/summary"), 401, "unauthenticated")
    err("empty bearer", call("GET", "/summary", token=""), 401, "unauthenticated")
    err("non-bearer scheme", call("GET", "/summary", headers={"Authorization": "Basic " + OPS}), 401, "unauthenticated")
    err("courier place", place(C1, 1), 403, "forbidden")
    err("ops place", place(OPS, 1), 403, "forbidden")
    err("customer list", call("GET", "/orders", token=U1), 403, "forbidden")
    err("customer summary", call("GET", "/summary", token=U1), 403, "forbidden")
    err("customer ledger", call("GET", "/ledger", token=U1), 403, "forbidden")
    err("customer tick", call("POST", "/ticks", {"at": 1}, U1, K()), 403, "forbidden")
    err("courier tick", call("POST", "/ticks", {"at": 1}, C1, K()), 403, "forbidden")
    err("courier summary", call("GET", "/summary", token=C1), 403, "forbidden")
    err("customer courier get", call("GET", "/couriers/c1", token=U1), 403, "forbidden")
    err("ops report", call("POST", "/couriers/c1/reports", {"event": "delivered", "order_id": "x", "at": 1}, OPS, K()), 403, "forbidden")
    err("customer report", call("POST", "/couriers/c1/reports", {}, U1, K()), 403, "forbidden")
    err("c2 on c1 report", call("POST", "/couriers/c1/reports", {}, C2, K()), 403, "forbidden")
    err("c2 on unknown courier report", call("POST", "/couriers/zz/reports", {}, C2, K()), 403, "forbidden")
    err("c2 get c1", call("GET", "/couriers/c1", token=C2), 403, "forbidden")
    err("c2 get unknown", call("GET", "/couriers/zz", token=C2), 403, "forbidden")
    err("courier get order", call("GET", "/orders/x", token=C1), 403, "forbidden")
    # permission before path ids / body / key
    err("perm before path", call("POST", "/couriers/zz/reports", {}, U1), 403, "forbidden")
    eq("ops get courier", call("GET", "/couriers/c1", token=OPS)[0], 200)
    err("ops unknown courier", call("GET", "/couriers/zz", token=OPS), 404, "not_found")
    err("ops unknown order", call("GET", "/orders/zz", token=OPS), 404, "not_found")
    err("ops report unknown courier", call("POST", "/couriers/zz/reports", {"x": 1}, OPS), 403, "forbidden")
    err("courier unknown path before body", call("POST", "/couriers/zz/reports", {"junk": 1}, C1, K()), 403, "forbidden")


def p_validation():
    reset()
    good = {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 10}

    def bad(name, **chg):
        b = dict(good)
        for k, v in chg.items():
            if v is KeyError:
                b.pop(k)
            else:
                b[k] = v
        err("val " + name, call("POST", "/orders", b, U1, K()), 422, "validation_failed")

    bad("missing rid", restaurant_id=KeyError)
    bad("missing dropoff", dropoff=KeyError)
    bad("missing price", price=KeyError)
    bad("missing at", at=KeyError)
    bad("unknown rest", restaurant_id="nope")
    bad("rest int", restaurant_id=1)
    bad("price low", price=999)
    bad("price high", price=100001)
    bad("price str", price="8400")
    bad("price float", price=8400.5)
    bad("price float-int", price=8400.0)
    bad("price bool", price=True)
    bad("price null", price=None)
    bad("at neg", at=-1)
    bad("at str", at="3")
    bad("at float", at=3.0)
    bad("at bool", at=False)
    bad("drop x 400", dropoff={"x": 400, "y": 1})
    bad("drop y -1", dropoff={"x": 1, "y": -1})
    bad("drop extra", dropoff={"x": 1, "y": 1, "z": 1})
    bad("drop missing y", dropoff={"x": 1})
    bad("drop float", dropoff={"x": 1.5, "y": 1})
    bad("drop str", dropoff="1,1")
    bad("extra top", color="red")
    bad("customer_id in body", customer_id="u1")
    err("body list", call("POST", "/orders", [1], U1, K()), 422, "validation_failed")
    err("body not json", call("POST", "/orders", raw=b"{nope", token=U1, key=K()), 422, "validation_failed")
    err("body empty", call("POST", "/orders", raw=b"", token=U1, key=K()), 422, "validation_failed")
    err("body null", call("POST", "/orders", raw=b"null", token=U1, key=K()), 422, "validation_failed")
    err("no key", call("POST", "/orders", good, U1), 422, "validation_failed")
    err("empty key", call("POST", "/orders", good, U1, ""), 422, "validation_failed")
    err("key 201", call("POST", "/orders", good, U1, "k" * 201), 422, "validation_failed")
    s, b = call("POST", "/orders", good, U1, "k" * 200)
    eq("key 200 ok", s, 201)
    # body before key reuse/stale: stale + invalid body -> 422
    err("422 before stale", call("POST", "/orders", dict(good, price=1, at=0), U1, K()), 422, "validation_failed")
    # boundary prices
    s, b = place(U2, 11, price=1000)
    check("price 1000 not 422", s in (201, 409), (s, b))
    s, b = place(U2, 12, price=100000)
    check("price 100000 not 422", s in (201, 409), (s, b))
    # at huge int fine
    s, b = place(U2, 12, drop=(399, 399))
    check("loc 399 ok", s in (201, 409), (s, b))
    s, b = place(U2, 12, drop=(0, 0))
    check("loc 0 ok", s in (201, 409), (s, b))
    # report/tick bodies
    reset()
    err("tick extra", call("POST", "/ticks", {"at": 1, "x": 1}, OPS, K()), 422, "validation_failed")
    err("tick missing", call("POST", "/ticks", {}, OPS, K()), 422, "validation_failed")
    err("tick neg", call("POST", "/ticks", {"at": -5}, OPS, K()), 422, "validation_failed")
    err("tick nokey", call("POST", "/ticks", {"at": 1}, OPS), 422, "validation_failed")
    err("report bad event", call("POST", "/couriers/c1/reports", {"event": "flew", "order_id": "x", "at": 1}, C1, K()), 422, "validation_failed")
    err("report no oid", call("POST", "/couriers/c1/reports", {"event": "delivered", "at": 1}, C1, K()), 422, "validation_failed")
    err("report extra", call("POST", "/couriers/c1/reports", {"event": "delivered", "order_id": "x", "at": 1, "z": 1}, C1, K()), 422, "validation_failed")
    err("report nokey", call("POST", "/couriers/c1/reports", {"event": "delivered", "order_id": "x", "at": 1}, C1), 422, "validation_failed")
    # reset validation
    for name, mut in [
        ("dup rest", lambda f: f["restaurants"].append(dict(f["restaurants"][0]))),
        ("dup courier tok", lambda f: f["couriers"][1].update(token="tc1")),
        ("tok shared courier-customer", lambda f: f["customers"][0].update(token="tc1")),
        ("ops tok shared", lambda f: f.update(ops_token="tu1")),
        ("empty id", lambda f: f["customers"][0].update(customer_id="")),
        ("empty token", lambda f: f["customers"][0].update(token="")),
        ("loc 400", lambda f: f["couriers"][0].update(location={"x": 400, "y": 0})),
        ("prep neg", lambda f: f["restaurants"][0].update(prep_seconds=-1)),
        ("extra field", lambda f: f.update(extra=1)),
        ("missing ops", lambda f: f.pop("ops_token")),
        ("extra in rest", lambda f: f["restaurants"][0].update(z=1)),
    ]:
        f = json.loads(json.dumps(FIX))
        mut(f)
        s1, _ = call("POST", "/_test/reset", f)
        check("reset invalid " + name, s1 == 422, s1)
        # state unchanged: tokens of FIX still work
        eq("reset invalid keeps state " + name, call("GET", "/couriers/c1", token=OPS)[0], 200)
    eq("reset ok", call("POST", "/_test/reset", FIX)[0], 204)


def p_order_shape():
    reset()
    s, b = place(U1, 3605)
    eq("201", s, 201)
    o = b["order"]
    eq("keys", sorted(b), ["dispatches", "order", "routes"])
    eq("order keys", sorted(o), sorted(["order_id", "customer_id", "restaurant_id", "dropoff", "price", "status", "placed_at",
                                         "ready_at", "promised_by", "courier_id", "dispatched_at", "picked_up_at", "delivered_at"]))
    eq("ready_at", o["ready_at"], 3605 + 600)
    eq("promised_by", o["promised_by"], 3605 + 600 + travel((10, 12), (30, 18)) + 900)
    eq("customer_id", o["customer_id"], "u1")
    eq("placed_at", o["placed_at"], 3605)
    check("order_id str", isinstance(o["order_id"], str) and o["order_id"])
    if b["dispatches"]:
        d = b["dispatches"][0]
        eq("dispatch keys", sorted(d), ["courier_id", "order_id"])
        eq("dispatched status", o["status"], "dispatched")
        eq("dispatched_at", o["dispatched_at"], 3605)
        eq("courier_id set", o["courier_id"], d["courier_id"])
        s2, cb = call("GET", f"/couriers/{d['courier_id']}", token=OPS)
        eq("courier to_pickup", cb["status"], "to_pickup")
        eq("courier order", cb["order_id"], o["order_id"])
        eq("courier keys", sorted(cb), ["capacity", "courier_id", "delivered_count", "location", "order_id", "order_ids", "route", "status"])
    else:
        eq("placed status", o["status"], "placed")
    s2, g = call("GET", f"/orders/{o['order_id']}", token=U1)
    eq("get own", (s2, g), (200, o))
    err("other customer 404", call("GET", f"/orders/{o['order_id']}", token=U2), 404, "not_found")
    eq("ops get", call("GET", f"/orders/{o['order_id']}", token=OPS), (200, o))
    # unique ids
    ids = {o["order_id"]}
    for i in range(6):
        s, b = place(U1, 3606 + i, price=1000)
        if s == 201:
            check("unique id", b["order"]["order_id"] not in ids)
            ids.add(b["order"]["order_id"])
    # idle courier at start
    s, cb = call("GET", "/couriers/c2", token=C2)
    eq("c2 own get", s, 200)


def p_stale():
    reset()
    s, b = place(U1, 100)
    eq("place 100", s, 201)
    err("stale place", place(U1, 99), 409, "stale_time")
    err("stale tick", tick(50), 409, "stale_time")
    eq("equal at ok", tick(100)[0], 200)
    eq("fwd tick", tick(160)[0], 200)
    err("stale after tick", place(U1, 159), 409, "stale_time")
    # refusal (no_capacity / 422) must not raise highest at
    s, b = call("GET", "/summary", token=OPS)
    eq("summary at", b["at"], 160)
    err("422 no raise", place(U1, 99999, price=5), 422, "validation_failed")
    eq("still 160", call("GET", "/summary", token=OPS)[1]["at"], 160)
    eq("tick 161 ok", tick(161)[0], 200)
    # stale before state: wrong_order stale
    err("stale before wrong_order", report("c1", C1, "delivered", "nope", 10), 409, "stale_time")
    # state after reset
    reset()
    eq("at after reset 0", call("GET", "/summary", token=OPS)[1]["at"], 0)
    eq("tick 0 ok after reset", tick(0)[0], 200)
    # unauthenticated/forbidden before stale
    err("401 before stale", call("POST", "/ticks", {"at": 0}), 401, "unauthenticated")
    err("404 before stale", call("POST", "/couriers/zz/reports", {"event": "delivered", "order_id": "x", "at": 0}, OPS, K()), 403, "forbidden")
    tick(500)
    err("404 path before stale", call("POST", "/couriers/zz/reports", {"event": "delivered", "order_id": "x", "at": 1}, "tc1", K()), 403, "forbidden")


def p_idem():
    reset()
    key = K()
    body = {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 1000}
    r1 = call("POST", "/orders", body, U1, key)
    eq("first 201", r1[0], 201)
    r2 = call("POST", "/orders", body, U1, key)
    eq("repeat same", r2, r1)
    r2b = call("POST", "/orders", dict(reversed(list(body.items()))), U1, key)
    eq("repeat reordered keys", r2b, r1)
    n = call("GET", "/orders", token=OPS)[1]["orders"]
    eq("one order", len(n), 1)
    err("diff body", call("POST", "/orders", dict(body, price=9000), U1, key), 409, "idempotency_key_reuse")
    err("diff at", call("POST", "/orders", dict(body, at=1001), U1, key), 409, "idempotency_key_reuse")
    # key scoped to caller: other customer same key is its own
    r3 = call("POST", "/orders", dict(body, at=1001), U2, key)
    eq("other caller fresh", r3[0], 201)
    check("other caller different order", r3[1]["order"]["order_id"] != r1[1]["order"]["order_id"])
    # repeat after later at -> still first response (before stale)
    tick(2000)
    eq("repeat before stale", call("POST", "/orders", body, U1, key), r1)
    # repeat of tick
    tk = K()
    t1 = tick(2100, tk)
    eq("tick repeat", tick(2100, tk), t1)
    tick(2200)
    eq("tick repeat later", tick(2100, tk), t1)
    err("tick key diff body", tick(2300, tk), 409, "idempotency_key_reuse")
    # refusals are stored: find a refusal by overloading couriers
    reset()
    first = None
    for i in range(60):
        k = K()
        bd = {"restaurant_id": "r2", "dropoff": {"x": 399, "y": 399}, "price": 1000, "at": 10 + i}
        s, b = call("POST", "/orders", bd, U1, k)
        if s == 409:
            first = (bd, k, (s, b))
            break
    if first:
        eq("refusal code", first[2][1]["error"]["code"], "no_capacity")
        tick(200)
        eq("refusal replay", call("POST", "/orders", first[0], U1, first[1]), first[2])
        eq("refusal made nothing", len([o for o in call("GET", "/orders", token=OPS)[1]["orders"]]) < 60, True)
    else:
        print("note: no no_capacity refusal produced by this fixture (price 1000 far order)", flush=True)
    # report replay: no second ledger entry
    reset()
    s, b = place(U1, 0)
    o = b["order"]
    cid = b["dispatches"][0]["courier_id"] if b["dispatches"] else None
    if cid:
        tok = {"c1": C1, "c2": C2}[cid]
        rk, dk = K(), K()
        r = report(cid, tok, "picked_up", o["order_id"], o["ready_at"] + 2000, rk)
        eq("pickup 200", r[0], 200)
        eq("pickup replay", report(cid, tok, "picked_up", o["order_id"], o["ready_at"] + 2000, rk), r)
        d = report(cid, tok, "delivered", o["order_id"], o["ready_at"] + 3000, dk)
        eq("deliver 200", d[0], 200)
        eq("deliver replay", report(cid, tok, "delivered", o["order_id"], o["ready_at"] + 3000, dk), d)
        eq("ledger 1", len(call("GET", "/ledger", token=OPS)[1]["entries"]), 1)
        eq("delivered_count 1", call("GET", f"/couriers/{cid}", token=tok)[1]["delivered_count"], 1)
        err("diff body report", report(cid, tok, "delivered", o["order_id"], o["ready_at"] + 3001, dk), 409, "idempotency_key_reuse")
        # non-idempotent: new key repeating delivered -> wrong_order or wrong_state, never double count
        s2, b2 = report(cid, tok, "delivered", o["order_id"], o["ready_at"] + 3000)
        eq("second delivered refused", s2, 409)
        eq("ledger still 1", len(call("GET", "/ledger", token=OPS)[1]["entries"]), 1)


def p_flow_money():
    """one courier, drive an order through, check money, value, summary and report refusals."""
    f = json.loads(json.dumps(FIX))
    f["couriers"] = [f["couriers"][0]]
    reset(f)
    s, b = place(U1, 0, drop=(30, 18), price=8400)
    eq("accepted", s, 201)
    if s != 201:
        return
    o = b["order"]
    oid = o["order_id"]
    eq("dispatched immediately", [d for d in b["dispatches"]], [{"courier_id": "c1", "order_id": oid}])
    eq("shown dispatched", o["status"], "dispatched")
    # refusals precedence
    err("wrong_order unknown", report("c1", C1, "picked_up", "nope", 700), 409, "wrong_order")
    err("not_ready", report("c1", C1, "picked_up", oid, 599), 409, "not_ready")
    err("wrong_state delivered while to_pickup", report("c1", C1, "delivered", oid, 700), 409, "wrong_state")
    # wrong_order before wrong_state
    err("wrong_order before wrong_state", report("c1", C1, "delivered", "nope", 700), 409, "wrong_order")
    # nothing changed
    eq("still to_pickup", call("GET", "/couriers/c1", token=C1)[1]["status"], "to_pickup")
    eq("at not raised by refusals", call("GET", "/summary", token=OPS)[1]["at"], 0)
    r = report("c1", C1, "picked_up", oid, 700)
    eq("pickup 200", r[0], 200)
    c = r[1]["courier"]
    eq("courier to_dropoff", c["status"], "to_dropoff")
    eq("loc restaurant", c["location"], {"x": 10, "y": 12})
    eq("order id", c["order_id"], oid)
    eq("report keys", sorted(r[1]), ["courier", "dispatches", "routes"])
    eq("order picked_up", call("GET", f"/orders/{oid}", token=U1)[1]["picked_up_at"], 700)
    err("pickup again wrong_state", report("c1", C1, "picked_up", oid, 701), 409, "wrong_state")
    r = report("c1", C1, "delivered", oid, 1000)
    eq("deliver 200", r[0], 200)
    c = r[1]["courier"]
    eq("idle", c["status"], "idle")
    eq("order null", c["order_id"], None)
    eq("loc dropoff", c["location"], {"x": 30, "y": 18})
    eq("count", c["delivered_count"], 1)
    od = call("GET", f"/orders/{oid}", token=U1)[1]
    eq("delivered", (od["status"], od["delivered_at"], od["courier_id"]), ("delivered", 1000, "c1"))
    err("delivered again: wrong_order", report("c1", C1, "delivered", oid, 1001), 409, "wrong_order")
    blocks = 20 + 6
    rest = 8400 * 70 // 100
    cour = min(600 + 10 * blocks, 8400 - rest)
    plat = 8400 - rest - cour
    L = call("GET", "/ledger", token=OPS)[1]
    eq("ledger", L, {"entries": [{"order_id": oid, "courier_id": "c1", "restaurant_id": "r1", "price": 8400,
                                  "restaurant": rest, "courier": cour, "platform": plat}], "has_more": False})
    S = call("GET", "/summary", token=OPS)[1]
    eq("summary", S, {"at": 1000, "accepted": 1, "delivered": 1, "value": 8400, "restaurant_total": rest,
                      "courier_total": cour, "platform_total": plat})
    # money edge: courier capped by price-restaurant (price 1000, far dropoff)
    reset(f)
    s, b = place(U1, 0, drop=(399, 399), price=1000)
    if s == 201:
        oid = b["order"]["order_id"]
        pb = b["order"]["promised_by"]
        report("c1", C1, "picked_up", oid, b["order"]["ready_at"] + 3000)
        report("c1", C1, "delivered", oid, pb - 1)
        L = call("GET", "/ledger", token=OPS)[1]["entries"]
        if L:
            e = L[0]
            eq("courier capped", (e["restaurant"], e["courier"], e["platform"]), (700, 300, 0))
    else:
        print("note: far low-price order refused by policy", flush=True)
    # floor in restaurant share: price 1001 .. 1009
    reset(f)
    s, b = place(U1, 0, drop=(11, 12), price=1003 + 0)
    if s == 201:
        oid = b["order"]["order_id"]
        report("c1", C1, "picked_up", oid, b["order"]["ready_at"] + 100)
        report("c1", C1, "delivered", oid, b["order"]["ready_at"] + 200)
        e = call("GET", "/ledger", token=OPS)[1]["entries"][0]
        eq("floor 70%", e["restaurant"], 1003 * 70 // 100)
        eq("sum parts", e["restaurant"] + e["courier"] + e["platform"], 1003)


def p_value():
    """lateness value brackets via summary; single courier, direct reports."""
    f = json.loads(json.dumps(FIX))
    f["couriers"] = [f["couriers"][0]]
    f["restaurants"] = [f["restaurants"][0]]
    def run(delay, price=8400):
        reset(f)
        s, b = place(U1, 0, price=price)
        if s != 201:
            return None
        o = b["order"]
        report("c1", C1, "picked_up", o["order_id"], o["ready_at"])
        report("c1", C1, "delivered", o["order_id"], o["promised_by"] + delay)
        return call("GET", "/summary", token=OPS)[1]["value"]
    P = 8400
    for delay, want in [(-5, P), (0, P), (1, P * 1799 // 1800), (900, P * 900 // 1800), (1800, 0), (1801, -(P // 2)), (5000, -(P // 2))]:
        v = run(delay)
        if v is None:
            print("note: order refused, skip value", delay)
            continue
        eq(f"value late {delay}", v, want)
    # undelivered past promised_by + 1800
    reset(f)
    s, b = place(U1, 0, price=8400)
    if s == 201:
        o = b["order"]
        tick(o["promised_by"] + 1800)
        eq("not yet penalised at +1800", call("GET", "/summary", token=OPS)[1]["value"], 0)
        tick(o["promised_by"] + 1801)
        eq("penalised past +1800", call("GET", "/summary", token=OPS)[1]["value"], -(8400 // 2))
        report("c1", C1, "picked_up", o["order_id"], o["promised_by"] + 2000)
        report("c1", C1, "delivered", o["order_id"], o["promised_by"] + 2100)
        eq("value fixed after late deliver", call("GET", "/summary", token=OPS)[1]["value"], -(8400 // 2))


def p_lists():
    reset()
    ids = []
    for i in range(12):
        s, b = place(U1 if i % 2 == 0 else U2, 100 + i // 3, price=1000 + i)
        if s == 201:
            ids.append(b["order"]["order_id"])
    s, b = call("GET", "/orders", token=OPS)
    eq("list 200", s, 200)
    os_ = b["orders"]
    eq("list sorted", [(o["placed_at"], o["order_id"]) for o in os_], sorted((o["placed_at"], o["order_id"]) for o in os_))
    eq("list count", len(os_), len(ids))
    eq("has_more false", b["has_more"], False)
    seen = []
    after = None
    for _ in range(40):
        q = "/orders?limit=5" + (f"&after={urllib.parse.quote(after)}" if after else "")
        s, b = call("GET", q, token=OPS)
        eq("page 200", s, 200)
        seen += [o["order_id"] for o in b["orders"]]
        if not b["has_more"]:
            break
        after = b["orders"][-1]["order_id"]
    eq("paging complete", seen, [o["order_id"] for o in os_])
    s, b = call("GET", "/orders?limit=1", token=OPS)
    eq("limit1", len(b["orders"]), 1)
    eq("limit1 has_more", b["has_more"], len(os_) > 1)
    s, b = call("GET", f"/orders?limit={len(os_)}", token=OPS)
    eq("limit==n no more", b["has_more"], False)
    s, b = call("GET", "/orders?limit=200", token=OPS)
    eq("limit 200", s, 200)
    for bad in ["limit=0", "limit=201", "limit=-1", "limit=x", "limit=", "status=nope", "after=zzz", "status=Placed", "limit=1.5"]:
        err("list bad " + bad, call("GET", "/orders?" + bad, token=OPS), 422, "validation_failed")
    # status filter
    s, b = call("GET", "/orders?status=placed", token=OPS)
    check("status filter", s == 200 and all(o["status"] == "placed" for o in b["orders"]))
    s, b = call("GET", "/orders?status=dispatched", token=OPS)
    check("status filter 2", s == 200 and all(o["status"] == "dispatched" for o in b["orders"]))
    s, b = call("GET", "/orders?status=delivered", token=OPS)
    eq("none delivered", b["orders"], [])
    # after + status where after doesn't match filter (R1-4)
    if len(os_) > 2:
        mid = os_[1]["order_id"]
        st = os_[1]["status"]
        other = "placed" if st != "placed" else "dispatched"
        s, b = call("GET", f"/orders?status={other}&after={mid}", token=OPS)
        check("after non-matching filter", s == 200 and all((o["placed_at"], o["order_id"]) > (os_[1]["placed_at"], mid) for o in b["orders"]), (s, b))
    # ledger after not in ledger
    err("ledger bad after", call("GET", f"/ledger?after={ids[0]}", token=OPS), 422, "validation_failed")
    err("ledger bad limit", call("GET", "/ledger?limit=0", token=OPS), 422, "validation_failed")
    err("ledger limit 201", call("GET", "/ledger?limit=201", token=OPS), 422, "validation_failed")
    eq("empty ledger", call("GET", "/ledger", token=OPS), (200, {"entries": [], "has_more": False}))
    eq("empty summary", call("GET", "/summary", token=OPS)[1]["delivered"], 0)


def p_ids_string_order():
    """ids sort as strings: ids like '10' < '9' must not be numeric-sorted; verify with whatever ids service issues."""
    reset()
    for i in range(25):
        place(U1, 5, price=1000)
    os_ = call("GET", "/orders?limit=200", token=OPS)[1]["orders"]
    eq("same-time orders string-sorted", [o["order_id"] for o in os_], sorted(o["order_id"] for o in os_))


def drive_all(fix, n_orders, at0=0, step=7, price=3000):
    """place orders and play couriers faithfully; returns list of accepted orders after full play."""
    pass


def p_courier_behaviour_rules():
    """two couriers, several orders; dispatches obey 1.1-1.4."""
    reset()
    placed = {}
    disp = []
    busy = {}
    t = 0
    for i in range(10):
        s, b = place(U1 if i % 2 else U2, t, rid="r1" if i % 2 else "r2", drop=(20 + i, 30 + i), price=5000 + i)
        if s == 201:
            placed[b["order"]["order_id"]] = b["order"]
            for d in b["dispatches"]:
                check("courier idle at dispatch", d["courier_id"] not in busy, d)
                busy[d["courier_id"]] = d["order_id"]
                disp.append(d["order_id"])
        t += 2
    check("no dup dispatch", len(disp) == len(set(disp)))
    for o in call("GET", "/orders?limit=200", token=OPS)[1]["orders"]:
        if o["order_id"] in disp:
            eq("dispatched status " + o["order_id"], o["status"], "dispatched")
    cs = [call("GET", f"/couriers/{c}", token=OPS)[1] for c in ("c1", "c2")]
    for c in cs:
        eq("courier consistent " + c["courier_id"], c["order_id"], busy.get(c["courier_id"]))
        eq("courier status " + c["courier_id"], c["status"], "to_pickup" if c["courier_id"] in busy else "idle")
    # one response never names courier or order twice
    s, b = tick(t)
    names = [d["courier_id"] for d in b["dispatches"]] + [d["order_id"] for d in b["dispatches"]]
    check("tick no dup", len(names) == len(set(names)))


def p_14_delivery_triggers_dispatch():
    """§1.4 / §8: courier finishing gets next queued order in same response; no idle courier while order undispatched past promised."""
    f = json.loads(json.dumps(FIX))
    f["couriers"] = [f["couriers"][0]]
    reset(f)
    oids = []
    for i in range(4):
        s, b = place(U1, i, drop=(12, 14), price=20000)
        if s == 201:
            oids.append(b["order"]["order_id"])
    if len(oids) < 2:
        print("note: <2 accepted; §1.4 chain skipped", flush=True)
        return
    # drive the single courier through all accepted orders by following dispatches
    cur = call("GET", "/couriers/c1", token=C1)[1]["order_id"]
    at = 4000
    done = []
    for _ in range(len(oids) + 1):
        if cur is None:
            break
        o = call("GET", f"/orders/{cur}", token=OPS)[1]
        at = max(at, o["ready_at"]) + 5
        r = report("c1", C1, "picked_up", cur, at)
        eq("pickup ok chain", r[0], 200)
        at += 5
        r = report("c1", C1, "delivered", cur, at)
        eq("deliver ok chain", r[0], 200)
        done.append(cur)
        ds = r[1]["dispatches"]
        nxt = r[1]["courier"]["order_id"]
        if ds:
            eq("dispatch names courier", ds[0]["courier_id"], "c1")
            eq("courier shown with its own dispatch", nxt, ds[0]["order_id"])
            eq("courier to_pickup shown", r[1]["courier"]["status"], "to_pickup")
        cur = nxt
        at += 1
    # undispatched order past promised_by with idle courier must be dispatched by any response
    s, b = call("GET", "/orders?limit=200", token=OPS)
    for o in b["orders"]:
        if o["status"] == "placed":
            # idle courier + undispatched order -> check §1.4
            cs = call("GET", "/couriers/c1", token=OPS)[1]
            if cs["status"] == "idle":
                s2, tb = tick(max(at, o["promised_by"]) + 1)
                check("1.4 tick dispatches overdue", any(d["order_id"] == o["order_id"] for d in tb["dispatches"]) or o["order_id"] in done, (o, tb))
                break
    check("all accepted delivered in chain", len(done) >= 1)


def p_overdue_guard():
    """tick far after promised_by with idle courier and a 'placed' order must dispatch (§1.4)."""
    f = json.loads(json.dumps(FIX))
    f["couriers"] = [f["couriers"][0]]
    reset(f)
    # occupy courier with long order, queue several others, then deliver then check the response
    s, b = place(U1, 0, rid="r2", drop=(399, 0), price=50000)
    if s != 201:
        return
    first = b["order"]
    queued = []
    for i in range(3):
        s, b = place(U1, 1 + i, drop=(15, 15), price=60000)
        if s == 201:
            queued.append(b["order"])
    report("c1", C1, "picked_up", first["order_id"], first["ready_at"])
    r = report("c1", C1, "delivered", first["order_id"], first["ready_at"] + 10)
    eq("deliver 200", r[0], 200)
    s, o = call("GET", "/orders?limit=200", token=OPS)
    undisp = [x for x in o["orders"] if x["status"] == "placed"]
    cs = call("GET", "/couriers/c1", token=OPS)[1]
    if cs["status"] == "idle" and undisp:
        # this is the exact violation of 1.4 if past promised_by
        late = max(x["promised_by"] for x in undisp) + 1
        s, tb = tick(max(late, first["ready_at"] + 11))
        check("1.4 idle courier + undispatched past promised_by -> dispatched", len(tb["dispatches"]) >= 1, tb)


def p_concurrency():
    reset()
    N = 50
    res = [None] * N

    def w(i):
        res[i] = place(U1 if i % 2 else U2, 100, drop=(20 + i % 30, 20), price=3000, key=f"conc-{i}-{time.time()}")
    ts = [threading.Thread(target=w, args=(i,)) for i in range(N)]
    t0 = time.time()
    [t.start() for t in ts]
    [t.join() for t in ts]
    el = time.time() - t0
    check("conc statuses", all(r[0] in (201, 409) for r in res), [r[0] for r in res])
    check("conc elapsed < 1s", el < 1.0, el)
    disp = [d for r in res if r[0] == 201 for d in r[1]["dispatches"]]
    oids = [d["order_id"] for d in disp]
    cids = [d["courier_id"] for d in disp]
    check("conc no dup order dispatch", len(oids) == len(set(oids)), oids)
    check("conc no dup courier dispatch", len(cids) == len(set(cids)), cids)
    check("conc <=2 dispatches (2 couriers)", len(disp) <= 2, len(disp))
    all_o = call("GET", "/orders?limit=200", token=OPS)[1]["orders"]
    eq("conc orders match 201s", len(all_o), sum(1 for r in res if r[0] == 201))
    # same key concurrently
    reset()
    key = "samekey-" + K()
    out = [None] * 20

    def w2(i):
        out[i] = call("POST", "/orders", {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 50}, U1, key)
    ts = [threading.Thread(target=w2, args=(i,)) for i in range(20)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    check("same-key identical responses", all(o == out[0] for o in out), out[:2])
    eq("same-key one order", len(call("GET", "/orders", token=OPS)[1]["orders"]), 1 if out[0][0] == 201 else 0)
    # concurrent mixed ticks at different ats: no 500, stale ones 409
    ts = []
    rs = []

    def w3(a):
        rs.append(tick(a)[0])
    for a in [60, 120, 180, 240, 300, 360]:
        t = threading.Thread(target=w3, args=(a,))
        ts.append(t)
        t.start()
    [t.join() for t in ts]
    check("tick concurrency statuses", all(s in (200, 409) for s in rs), rs)
    check("max latency < 1s", max(LAT) < 1.0, max(LAT))


def p_export_import():
    reset()
    s, b = place(U1, 10)
    o = b["order"]
    cid = b["dispatches"][0]["courier_id"] if b["dispatches"] else None
    if cid:
        tok = {"c1": C1, "c2": C2}[cid]
        report(cid, tok, "picked_up", o["order_id"], o["ready_at"])
        report(cid, tok, "delivered", o["order_id"], o["ready_at"] + 400, key="rk-1")
    k = "exp-" + K()
    bd = {"restaurant_id": "r1", "dropoff": {"x": 12, "y": 30}, "price": 4000, "at": o["ready_at"] + 500}
    first = call("POST", "/orders", bd, U2, k)

    def world():
        return {
            "orders": call("GET", "/orders?limit=200", token=OPS),
            "ledger": call("GET", "/ledger", token=OPS),
            "summary": call("GET", "/summary", token=OPS),
            "c1": call("GET", "/couriers/c1", token=OPS),
            "c2": call("GET", "/couriers/c2", token=OPS),
        }
    w1 = world()
    s, doc = call("GET", "/_test/export")
    eq("export 200", s, 200)
    check("export json obj", isinstance(doc, dict))
    # mutate
    tick(o["ready_at"] + 900)
    place(U1, o["ready_at"] + 901)
    reset(json.loads(json.dumps(FIX)))
    eq("reset wiped", call("GET", "/orders", token=OPS)[1]["orders"], [])
    s, b = call("POST", "/_test/import", doc)
    eq("import 204", s, 204)
    eq("state restored", world(), w1)
    eq("idem restored", call("POST", "/orders", bd, U2, k), first)
    s, doc_a = call("GET", "/_test/export")
    eq("export stable", doc_a, doc)
    err("stale restored", place(U1, 0), 409, "stale_time")
    err("tokens restored", call("GET", "/orders", token="bad"), 401, "unauthenticated")
    eq("ops token restored", call("GET", "/orders", token=OPS)[0], 200)
    # invalid imports change nothing
    for name, bad in [("empty obj", {}), ("list", []), ("garbage", {"format": "x"}), ("restaurants only", FIX),
                      ("null", None), ("string", "hello")]:
        s, b = call("POST", "/_test/import", bad)
        check("import invalid " + name, s == 422 and b["error"]["code"] == "validation_failed", (s, b))
    if isinstance(doc, dict):
        d2 = json.loads(json.dumps(doc))
        for kk in list(d2)[:3]:
            d3 = json.loads(json.dumps(doc))
            d3.pop(kk)
            s, b = call("POST", "/_test/import", d3)
            check("import missing key " + kk, s == 422, s)
    eq("unchanged after invalid imports", world(), w1)
    # behaves as exporting one would: continue
    r = tick(o["ready_at"] + 1000)
    eq("tick after import", r[0], 200)


def p_snapshot_state():
    s, b = call("GET", "/orders?limit=200", token=OPS)
    return {
        "orders": (s, b),
        "ledger": call("GET", "/ledger?limit=200", token=OPS),
        "summary": call("GET", "/summary", token=OPS),
        "c1": call("GET", "/couriers/c1", token=OPS),
        "c2": call("GET", "/couriers/c2", token=OPS),
    }


def build_restart_state():
    reset()
    calls = []

    def rec(method, path, body, tok, key):
        r = call(method, path, body, tok, key)
        calls.append({"m": method, "p": path, "b": body, "t": tok, "k": key, "r": r})
        return r
    k1 = "rs-" + K()
    body = {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 100}
    s, b = rec("POST", "/orders", body, U1, k1)
    if s == 201 and b["dispatches"]:
        cid = b["dispatches"][0]["courier_id"]
        tok = {"c1": C1, "c2": C2}[cid]
        o = b["order"]
        rec("POST", f"/couriers/{cid}/reports", {"event": "picked_up", "order_id": o["order_id"], "at": o["ready_at"]}, tok, "rs-p-" + K())
        rec("POST", f"/couriers/{cid}/reports", {"event": "delivered", "order_id": o["order_id"], "at": o["ready_at"] + 300}, tok, "rs-d-" + K())
    at = 2000
    for i in range(5):
        rec("POST", "/orders", {"restaurant_id": "r2", "dropoff": {"x": 100 + i, "y": 90}, "price": 3000 + i, "at": at + i}, U2, "rs-o-" + K())
    rec("POST", "/ticks", {"at": at + 100}, OPS, "rs-t-" + K())
    # stored refusals must survive the kill too
    rec("POST", "/orders", {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 5}, U1, "rs-stale-" + K())
    rec("POST", "/couriers/c2/reports", {"event": "delivered", "order_id": "nope", "at": at + 200}, C2, "rs-wo-" + K())
    return calls


def mode_snap(file):
    calls = build_restart_state()
    json.dump({"calls": calls, "state": p_snapshot_state()}, open(file, "w"))
    print("snapshot written", file)


def mode_cmp(file):
    d = json.load(open(file))
    eq("health", call("GET", "/health")[0], 200)
    now = p_snapshot_state()
    for k, v in d["state"].items():
        eq("after restart " + k, list(now[k]), v)
    for c in d["calls"]:
        r = call(c["m"], c["p"], c["b"], c["t"], c["k"])
        eq(f"replay after restart {c['p']}", list(r), c["r"])
    after = p_snapshot_state()
    eq("replay changed nothing", after, now)
    # stale_time survives restart
    err("stale after restart", place(U1, 0), 409, "stale_time")
    eq("service continues", tick(10 ** 6)[0], 200)


PROBES = [p_health, p_auth, p_validation, p_order_shape, p_stale, p_idem, p_flow_money, p_value, p_lists,
          p_ids_string_order, p_courier_behaviour_rules, p_14_delivery_triggers_dispatch, p_overdue_guard,
          p_export_import, p_concurrency]


def main():
    global URL
    mode = sys.argv[1]
    URL = sys.argv[2]
    if mode == "snap":
        return mode_snap(sys.argv[3])
    if mode == "cmp":
        mode_cmp(sys.argv[3])
    else:
        only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
        for p in PROBES:
            if only and only not in p.__name__:
                continue
            try:
                p()
            except Exception as e:  # noqa
                import traceback
                FAILS.append(f"{p.__name__} crashed: {e!r}")
                print("CRASH", p.__name__, traceback.format_exc(limit=3), flush=True)
    print(f"passed={PASSES[0]} failed={len(FAILS)} max_latency={max(LAT) if LAT else 0:.3f}s requests={len(LAT)}")
    for f in FAILS:
        print(" -", f)
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
