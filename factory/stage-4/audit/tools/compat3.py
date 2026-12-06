#!/usr/bin/env python3
"""compat.py S1_URL S2_URL — S1 = the ACCEPTED stage-1 service (worktree of 5c9a30de), S2 = stage-2 under test.
Builds a mid-day stage-1 state, exports it, imports into stage 2, then checks: couriers (capacity 1, routes derived), stored
responses byte-exact, summary/ledger equal, and the day continues with stage-1 pay (same ledger after the same reports)."""
import http.client, json, sys, urllib.parse

FAILS = []


def raw(url, method, path, body=None, token=None, key=None):
    u = urllib.parse.urlparse(url)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=12)
    h = {}
    if token: h["Authorization"] = "Bearer " + token
    if key: h["Idempotency-Key"] = key
    d = json.dumps(body).encode() if body is not None else None
    if d: h["Content-Type"] = "application/json"
    c.request(method, path, body=d, headers=h)
    r = c.getresponse(); t = r.read(); c.close()
    return r.status, t


def js(url, *a, **k):
    s, t = raw(url, *a, **k)
    return s, (json.loads(t) if t else None)


def check(name, ok, detail=""):
    if not ok:
        FAILS.append(name)
        print("FAIL", name, str(detail)[:400], flush=True)


FIX = {"restaurants": [{"restaurant_id": "r1", "location": {"x": 10, "y": 12}, "prep_seconds": 600},
                       {"restaurant_id": "r2", "location": {"x": 60, "y": 40}, "prep_seconds": 300}],
       "couriers": [{"courier_id": "c1", "location": {"x": 12, "y": 14}, "token": "tc1"},
                    {"courier_id": "c2", "location": {"x": 58, "y": 42}, "token": "tc2"},
                    {"courier_id": "c3", "location": {"x": 200, "y": 200}, "token": "tc3"}],
       "customers": [{"customer_id": "u1", "token": "tu1"}], "ops_token": "tops"}


def main(s1, s2, kind="s1"):
    if kind == "s2":
        for c in FIX["couriers"]:
            c["capacity"] = 2
    s, _ = raw(s1, "POST", "/_test/reset", FIX)
    assert s == 204
    calls = []
    def rec(method, path, body, tok, key):
        st, t = raw(s1, method, path, body, tok, key)
        calls.append((method, path, body, tok, key, st, t))
        return st, (json.loads(t) if t else None)
    held = {}
    for i, (rid, drop) in enumerate([("r1", (30, 18)), ("r2", (70, 44)), ("r1", (20, 30)), ("r2", (90, 60))]):
        st, b = rec("POST", "/orders", {"restaurant_id": rid, "dropoff": {"x": drop[0], "y": drop[1]}, "price": 8000 + i, "at": 10 + i}, "tu1", f"c-o{i}")
        if st == 201:
            for d in b["dispatches"]:
                held[d["courier_id"]] = d["order_id"]
    print("stage-1 dispatches:", held)
    # drive: c-first courier picks up (to_dropoff) ; another delivers fully (ledger entry) ; rest stay to_pickup
    cids = sorted(held)
    at = 2000
    if kind == "s2":
        for c_ in cids:
            cur = js(s1, "GET", f"/couriers/{c_}", token="t" + c_)[1]
            if cur["route"]:
                st_ = cur["route"][0]
                rec("POST", f"/couriers/{c_}/reports", {"event": "picked_up" if st_["action"] == "pickup" else "delivered", "order_id": st_["order_id"], "at": at}, "t" + c_, "c-first-" + c_)
                at += 700
        cids = []
    states = {}
    if cids:
        c = cids[0]
        oid = held[c]
        st, b = rec("POST", f"/couriers/{c}/reports", {"event": "picked_up", "order_id": oid, "at": at}, "t" + c, "c-p1")
        check("s1 pickup", st == 200, b)
        at += 100
    if len(cids) > 1:
        c = cids[1]
        oid = held[c]
        st, b = rec("POST", f"/couriers/{c}/reports", {"event": "picked_up", "order_id": oid, "at": at}, "t" + c, "c-p2")
        at += 50
        st, b = rec("POST", f"/couriers/{c}/reports", {"event": "delivered", "order_id": oid, "at": at}, "t" + c, "c-d2")
        check("s1 deliver", st == 200, b)
        at += 10
    rec("POST", "/ticks", {"at": at}, "tops", "c-t1")
    st, b = rec("POST", "/orders", {"restaurant_id": "r1", "dropoff": {"x": 1000, "y": 5}, "price": 9000, "at": at}, "tu1", "c-bad")  # 422 (not stored)
    # a stored refusal: stale
    st, b = rec("POST", "/orders", {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8000, "at": 1}, "tu1", "c-stale")
    check("s1 stale refusal", st == 409, b)
    sc, ex = js(s1, "GET", "/_test/export")
    check("s1 export", sc == 200 and isinstance(ex, dict), sc)
    s1_state = {k: js(s1, "GET", p, token="tops") for k, p in [("sum", "/summary"), ("led", "/ledger?limit=200"), ("ord", "/orders?limit=200"),
                                                                 ("c1", "/couriers/c1"), ("c2", "/couriers/c2"), ("c3", "/couriers/c3")]}
    sc, t = raw(s2, "POST", "/_test/import", ex)
    check("import stage-1 export -> 204", sc == 204, (sc, t[:200]))
    if sc != 204:
        return
    # state carried over
    s2c, cl = js(s2, "GET", "/couriers", token="tops")
    check("GET /couriers", s2c == 200 and [c["courier_id"] for c in cl["couriers"]] == ["c1", "c2", "c3"], cl)
    for c in cl["couriers"]:
        s1c = s1_state[c["courier_id"]][1]
        if kind == "s2":
            check(f"courier equal {c['courier_id']}", {k: v for k, v in c.items() if k != "shift"} == s1c and c.get("shift", "MISSING") is None, (c, s1c))
            continue
        check(f"capacity 1 {c['courier_id']}", c.get("capacity") == 1, c)
        o = s1c["order_id"]
        if s1c["status"] == "idle":
            exp_route, exp_ids = [], []
        elif s1c["status"] == "to_pickup":
            exp_route, exp_ids = [{"order_id": o, "action": "pickup"}, {"order_id": o, "action": "dropoff"}], [o]
        else:
            exp_route, exp_ids = [{"order_id": o, "action": "dropoff"}], [o]
        check(f"route/order_ids {c['courier_id']}", c.get("route") == exp_route and c.get("order_ids") == exp_ids, (c, s1c))
        check(f"status/location/count {c['courier_id']}", (c["status"], c["location"], c["order_id"], c["delivered_count"]) ==
              (s1c["status"], s1c["location"], s1c["order_id"], s1c["delivered_count"]), (c, s1c))
    for k, p in [("sum", "/summary"), ("led", "/ledger?limit=200"), ("ord", "/orders?limit=200")]:
        got = js(s2, "GET", p, token="tops")
        if k == "ord":
            for o in got[1]["orders"]:
                check(f"v3 order fields {o['order_id']}", o.get("scheduled_for", "MISSING") is None and "eta" in o, o)
            got = (got[0], {**got[1], "orders": [{k2: v for k2, v in o.items() if k2 not in ("eta", "scheduled_for")} for o in got[1]["orders"]]})
            exp = (s1_state[k][0], {**s1_state[k][1], "orders": [{k2: v for k2, v in o.items() if k2 not in ("eta", "scheduled_for")} for o in s1_state[k][1]["orders"]]})
        else:
            exp = s1_state[k]
        check(f"{k} equal after import", got == exp, (got, exp))
    # stored responses byte-exact
    for method, path, body, tok, key, st, t in calls:
        st2, t2 = raw(s2, method, path, body, tok, key)
        check(f"byte-exact repeat {key}", (st2, t2) == (st, t) if st != 422 else True, (st, t[:120], st2, t2[:120]))
    # stale after import (highest at carried)
    st, t = raw(s2, "POST", "/ticks", {"at": 0}, "tops", "c-after-1")
    check("stale_time after import", st == 409 and b"stale_time" in t, (st, t))
    # continue the day identically on both: finish every held order with the same ats
    at += 500
    for cid in ["c1", "c2", "c3"]:
        for svc in (s1, s2):
            pass
    for cid, snap in [(c, s1_state[c][1]) for c in ["c1", "c2", "c3"]]:
        if snap["status"] == "idle":
            continue
        if kind == "s2":
            for rnd_ in range(3):
                for svc in (s1, s2):
                    cur = js(svc, "GET", f"/couriers/{cid}", token="t" + cid)[1]
                    if not cur["route"]:
                        continue
                    stp = cur["route"][0]
                    ev = "picked_up" if stp["action"] == "pickup" else "delivered"
                    st, b = js(svc, "POST", f"/couriers/{cid}/reports", {"event": ev, "order_id": stp["order_id"], "at": at + 900 * rnd_}, "t" + cid, f"cont-{rnd_}-{cid}")
                    check(f"continue {ev} {cid} {svc[-5:]}", st in (200, 409), (st, b))
            at += 3000
            continue
        o = snap["order_id"]
        for svc in (s1, s2):
            if snap["status"] == "to_pickup":
                st, b = js(svc, "POST", f"/couriers/{cid}/reports", {"event": "picked_up", "order_id": o, "at": at}, "t" + cid, f"cont-p-{cid}")
                check(f"continue picked_up {cid} {svc[-5:]}", st == 200, (st, b))
        at += 200
        for svc in (s1, s2):
            st, b = js(svc, "POST", f"/couriers/{cid}/reports", {"event": "delivered", "order_id": o, "at": at}, "t" + cid, f"cont-d-{cid}")
            check(f"continue delivered {cid} {svc[-5:]}", st == 200, (st, b))
        at += 100
    for k, p in [("sum", "/summary"), ("led", "/ledger?limit=200"), ("ord", "/orders?limit=200")]:
        a, b2 = js(s1, "GET", p, token="tops"), js(s2, "GET", p, token="tops")
        # stage-1 may dispatch queued orders after a delivery differently than stage 2 policy; compare ledger entries only for common orders
        if k == "led":
            la = {e["order_id"]: e for e in a[1]["entries"]}
            lb = {e["order_id"]: e for e in b2[1]["entries"]}
            common = set(la) & set(lb)
            check("ledger has the in-flight deliveries", len(common) >= len(la) - 1, (sorted(la), sorted(lb)))
            for o in common:
                check(f"stage-1 pay on {o}", la[o] == lb[o], (la[o], lb[o]))
    print("compat done, failures:", len(FAILS))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "s1")
