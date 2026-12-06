#!/usr/bin/env python3.12
"""probes4.py URL — black-box edges of the stage-4 additions (cancel, offline, undo, two-restaurant orders). Resets the service."""
import http.client, json, sys, urllib.parse

URL = sys.argv[1]
FAILS, N = [], [0]


def call(method, path, body=None, token=None, key=None):
    u = urllib.parse.urlparse(URL)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=12)
    h = {}
    if token: h["Authorization"] = "Bearer " + token
    if key: h["Idempotency-Key"] = key
    d = json.dumps(body).encode() if body is not None else None
    if d: h["Content-Type"] = "application/json"
    c.request(method, path, body=d, headers=h)
    r = c.getresponse(); t = r.read(); c.close()
    return r.status, (json.loads(t) if t else None)


def ck(name, cond, detail=""):
    N[0] += 1
    if not cond:
        FAILS.append(name); print("FAIL", name, str(detail)[:300], flush=True)


def code(r):
    return (r[0], (r[1] or {}).get("error", {}).get("code"))


KC = [0]
def k():
    KC[0] += 1
    return f"p4-{KC[0]}"


FIX = {"restaurants": [{"restaurant_id": "r1", "location": {"x": 10, "y": 12}, "prep_seconds": 600}, {"restaurant_id": "r2", "location": {"x": 40, "y": 20}, "prep_seconds": 300}],
       "couriers": [{"courier_id": "c1", "location": {"x": 12, "y": 14}, "token": "t1", "capacity": 2}, {"courier_id": "c2", "location": {"x": 14, "y": 14}, "token": "t2"},
                    {"courier_id": "c3", "location": {"x": 300, "y": 300}, "token": "t3"}],
       "customers": [{"customer_id": "u1", "token": "tu1"}, {"customer_id": "u2", "token": "tu2"}], "ops_token": "tops"}


def order(body, tok="tu1"):
    return call("POST", "/orders", body, tok, k())


def main():
    assert call("POST", "/_test/reset", FIX)[0] == 204
    # --- cancel: a scheduled order far ahead stays placed
    s, b = order({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8000, "at": 100, "scheduled_for": 50000})
    ck("scheduled order placed", s == 201 and b["order"]["status"] == "placed" and b["order"]["cancelled_at"] is None, (s, b))
    oid = b["order"]["order_id"]
    c = f"/orders/{oid}/cancel"
    ck("cancel no token 401", code(call("POST", c, {"at": 200}, None, k())) == (401, "unauthenticated"))
    ck("cancel ops 403", code(call("POST", c, {"at": 200}, "tops", k())) == (403, "forbidden"))
    ck("cancel courier 403", code(call("POST", c, {"at": 200}, "t1", k())) == (403, "forbidden"))
    ck("cancel other customer 404", code(call("POST", c, {"at": 200}, "tu2", k())) == (404, "not_found"))
    ck("cancel other customer 404 before body check", code(call("POST", c, {"at": "x"}, "tu2", k())) == (404, "not_found"))
    ck("cancel unknown order 404", code(call("POST", "/orders/nope/cancel", {"at": 200}, "tu1", k())) == (404, "not_found"))
    ck("cancel missing key 422", code(call("POST", c, {"at": 200}, "tu1")) == (422, "validation_failed"))
    for nm, bd in [("no at", {}), ("string at", {"at": "5"}), ("negative at", {"at": -1}), ("extra field", {"at": 200, "x": 1})]:
        ck(f"cancel {nm} 422", code(call("POST", c, bd, "tu1", k())) == (422, "validation_failed"), nm)
    ck("cancel stale_time", code(call("POST", c, {"at": 50}, "tu1", k())) == (409, "stale_time"))
    ck("still placed after refusals", call("GET", f"/orders/{oid}", token="tu1")[1]["status"] == "placed")
    kk = k()
    s, b = call("POST", c, {"at": 300}, "tu1", kk)
    ck("cancel ok", s == 200 and b["order"]["status"] == "cancelled" and b["order"]["cancelled_at"] == 300 and b["order"]["courier_id"] is None and b["order"]["eta"] is None
       and isinstance(b.get("dispatches"), list) and isinstance(b.get("routes"), list), (s, b))
    ck("cancel repeat same key identical", call("POST", c, {"at": 300}, "tu1", kk) == (s, b))
    ck("cancel same key other body 409 reuse", code(call("POST", c, {"at": 301}, "tu1", kk)) == (409, "idempotency_key_reuse"))
    ck("cancel again too_late", code(call("POST", c, {"at": 301}, "tu1", k())) == (409, "too_late"))
    ck("cancelled order readable", call("GET", f"/orders/{oid}", token="tu1")[1]["status"] == "cancelled")
    s, L = call("GET", "/orders?status=cancelled", token="tops")
    ck("list status=cancelled", s == 200 and [o["order_id"] for o in L["orders"]] == [oid], (s, L))
    s, S = call("GET", "/summary", token="tops")
    ck("summary cancelled 1 accepted 1 value 0", s == 200 and S["cancelled"] == 1 and S["accepted"] == 1 and S["value"] == 0, S)
    ck("as_of before cancel: placed, cancelled 0", call("GET", f"/orders/{oid}?as_of=299", token="tops")[1]["status"] == "placed"
       and call("GET", f"/orders/{oid}?as_of=299", token="tops")[1]["cancelled_at"] is None and call("GET", "/summary?as_of=299", token="tops")[1]["cancelled"] == 0)
    ck("as_of at cancel: cancelled", call("GET", f"/orders/{oid}?as_of=300", token="tops")[1]["status"] == "cancelled" and call("GET", "/summary?as_of=300", token="tops")[1]["cancelled"] == 1)
    # --- dispatched order cannot be cancelled
    s, b = order({"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8000, "at": 400})
    o1 = b["order"]["order_id"]; cid = b["dispatches"][0]["courier_id"] if b["dispatches"] else None
    ck("order dispatched at once", cid is not None, b)
    ck("cancel dispatched too_late", code(call("POST", f"/orders/{o1}/cancel", {"at": 401}, "tu1", k())) == (409, "too_late"))
    ck("order unchanged after too_late", call("GET", f"/orders/{o1}", token="tu1")[1]["status"] == "dispatched")
    # --- undo before any report, offline refusals
    tok = "t" + cid[1:]
    ck("undo with no report wrong_state", code(call("POST", f"/couriers/{cid}/reports", {"event": "undo", "order_id": o1, "at": 410}, tok, k())) == (409, "wrong_state"))
    ck("undo missing order_id 422", code(call("POST", f"/couriers/{cid}/reports", {"event": "undo", "at": 410}, tok, k())) == (422, "validation_failed"))
    ck("offline with order_id 422", code(call("POST", f"/couriers/{cid}/reports", {"event": "offline", "order_id": o1, "at": 410}, tok, k())) == (422, "validation_failed"))
    ck("offline late stale_time", code(call("POST", f"/couriers/{cid}/reports", {"event": "offline", "at": 399}, tok, k())) == (409, "stale_time"))
    # pickup then undo
    ready = b["order"]["ready_at"]
    s, r = call("POST", f"/couriers/{cid}/reports", {"event": "picked_up", "order_id": o1, "at": ready}, tok, k())
    ck("picked_up ok", s == 200 and r["courier"]["route"][0] == {"order_id": o1, "action": "dropoff"}, (s, r))
    ck("undo wrong_order", code(call("POST", f"/couriers/{cid}/reports", {"event": "undo", "order_id": "zzz", "at": ready}, tok, k())) == (409, "wrong_order"))
    ck("undo stale_time before wrong_order", code(call("POST", f"/couriers/{cid}/reports", {"event": "undo", "order_id": "zzz", "at": ready - 1}, tok, k())) == (409, "stale_time"))
    s, r = call("POST", f"/couriers/{cid}/reports", {"event": "undo", "order_id": o1, "at": ready}, tok, k())
    ck("undo ok", s == 200 and r["courier"]["route"][0] == {"order_id": o1, "action": "pickup"} and r["courier"]["location"] == {"x": 12, "y": 14} if cid == "c1" else s == 200, (s, r))
    ck("order picked_up_at null again", call("GET", f"/orders/{o1}", token="tops")[1]["picked_up_at"] is None and call("GET", f"/orders/{o1}", token="tops")[1]["status"] == "dispatched")
    ck("second undo wrong_state", code(call("POST", f"/couriers/{cid}/reports", {"event": "undo", "order_id": o1, "at": ready}, tok, k())) == (409, "wrong_state"))
    ck("must_start: report again works", call("POST", f"/couriers/{cid}/reports", {"event": "picked_up", "order_id": o1, "at": ready + 5}, tok, k())[0] == 200)
    s, r = call("POST", f"/couriers/{cid}/reports", {"event": "delivered", "order_id": o1, "at": ready + 600}, tok, k())
    ck("delivered ok", s == 200)
    led1 = call("GET", "/ledger", token="tops")[1]["entries"]
    cnt1 = call("GET", f"/couriers/{cid}", token="tops")[1]["delivered_count"]
    s, r = call("POST", f"/couriers/{cid}/reports", {"event": "undo", "order_id": o1, "at": ready + 600}, tok, k())
    ck("undo delivered ok", s == 200 and o1 in r["courier"]["order_ids"] and r["courier"]["route"][0] == {"order_id": o1, "action": "dropoff"}, (s, r))
    ck("ledger entry removed and count down", [e for e in call("GET", "/ledger", token="tops")[1]["entries"] if e["order_id"] == o1] == [] and
       call("GET", f"/couriers/{cid}", token="tops")[1]["delivered_count"] == cnt1 - 1 and len(led1) == 1)
    ck("order not delivered again", call("GET", f"/orders/{o1}", token="tops")[1]["status"] == "picked_up" and call("GET", f"/orders/{o1}", token="tops")[1]["delivered_at"] is None)
    # --- offline of the other courier: ok, second wrong_state, undo after offline wrong_state, no dispatch after
    other = "c3"
    s, r = call("POST", f"/couriers/{other}/reports", {"event": "offline", "at": ready + 700}, "t3", k())
    ck("offline ok", s == 200 and r["courier"]["offline"] is True and isinstance(r["dispatches"], list) and isinstance(r["routes"], list), (s, r))
    ck("second offline wrong_state", code(call("POST", f"/couriers/{other}/reports", {"event": "offline", "at": ready + 700}, "t3", k())) == (409, "wrong_state"))
    ck("undo after offline wrong_state", code(call("POST", f"/couriers/{other}/reports", {"event": "undo", "order_id": "x", "at": ready + 700}, "t3", k())) == (409, "wrong_state"))
    ck("offline in courier record", call("GET", f"/couriers/{other}", token="tops")[1]["offline"] is True and call("GET", f"/couriers/{cid}", token="tops")[1]["offline"] is False)
    ck("offline other courier's token 403", code(call("POST", f"/couriers/c2/reports", {"event": "offline", "at": ready + 800}, "t3", k())) == (403, "forbidden"))
    # --- two-restaurant order
    s, b = order({"restaurant_id": "r1", "dropoff": {"x": 100, "y": 100}, "price": 10000, "at": ready + 900, "second_restaurant_id": "r1"})
    ck("second == first 422", code((s, b)) == (422, "validation_failed"))
    s, b = order({"restaurant_id": "r1", "dropoff": {"x": 100, "y": 100}, "price": 10000, "at": ready + 900, "second_restaurant_id": "zz"})
    ck("second unknown 422", code((s, b)) == (422, "validation_failed"))
    s, b = order({"restaurant_id": "r1", "dropoff": {"x": 100, "y": 100}, "price": 10000, "at": ready + 900, "scheduled_for": ready + 900 + 599, "second_restaurant_id": "r2"})
    ck("scheduled below first prep 422", code((s, b)) == (422, "validation_failed"))
    at0 = ready + 900
    s, b = order({"restaurant_id": "r1", "dropoff": {"x": 100, "y": 100}, "price": 10000, "at": at0, "second_restaurant_id": "r2"})
    o = (b or {}).get("order", {})
    ck("two-restaurant accepted", s == 201 and o.get("second_restaurant_id") == "r2" and o.get("second_ready_at") == at0 + 300 and o.get("second_picked_up_at") is None, (s, b))
    rd = max(o["ready_at"], o["second_ready_at"])
    prom = rd + 20 * (abs(10 - 40) + abs(12 - 20)) + 20 * (abs(40 - 100) + abs(20 - 100)) + 900
    ck("promised_by formula", o.get("promised_by") == prom, (o.get("promised_by"), prom))
    ck("ready_at from first restaurant", o.get("ready_at") == at0 + 600)
    holders = b["dispatches"]
    if holders:
        hc = holders[0]["courier_id"]
        route = call("GET", f"/couriers/{hc}", token="tops")[1]["route"]
        mine = [x for x in route if x["order_id"] == o["order_id"]]
        ck("stops pickup, second_pickup, dropoff", [x["action"] for x in mine] == ["pickup", "second_pickup", "dropoff"], mine)
    print(f"passed={N[0] - len(FAILS)} failed={len(FAILS)}")
    sys.exit(1 if FAILS else 0)


main()
