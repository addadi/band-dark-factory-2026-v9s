"""Stage 4 upgrades: `POST /_test/import` accepts a document exported by the service of ANY earlier stage (the accepted stage-3 service is started
from the repo's stage-3/; stage-1 and stage-2 ones are in t_compat.py and t_compat3.py). No imported order is cancelled or has a second
restaurant, no courier is offline; a response completed before the export is repeated exactly as it was. Plus a stage-4 round trip (cancellations,
offline, undo record, two-restaurant orders, as_of history) and the same-behaviour-after-import rule of §11."""
import os, json
from lib import *
import t_compat
from t_compat import Stage1, strip, lstrip, sstrip
import t_compat3
from t_s4 import LOC, d, D1, rst, cancel, offline, undo, rep

STAGE3 = os.environ.get("STAGE3_DIR") or os.path.normpath(os.path.join(t_compat.HERE, "..", "..", "stage-3"))
NEW4 = ("cancelled_at", "second_restaurant_id", "second_ready_at", "second_picked_up_at")

class Stage3(Stage1):
    def __enter__(self):
        t_compat.STAGE1, old = STAGE3, t_compat.STAGE1
        try: return Stage1.__enter__(self)
        finally: t_compat.STAGE1 = old

def ostrip4(listing):
    """orders of a stage-4 listing without the keys stage 4 added (all null for imported orders); scheduled_for and eta are kept"""
    out = {"orders": [], "has_more": listing["has_more"]}
    for o in listing["orders"]:
        need(o["status"] != "cancelled" and all(o[k] is None for k in NEW4), "imported order %s: %s" % (o["order_id"], o))
        out["orders"].append({k: v for k, v in o.items() if k not in NEW4})
    return out

def build_day_s3(url, with_scheduled=True):
    """a day on the accepted stage-3 service: traffic, a shift, capacities 3/2/1, grouped orders, a scheduled one, a late report; stored responses"""
    keys = []
    def S(method, path, body, token, key):
        r = call(method, path, body, token, headers={"Idempotency-Key": key})
        keys.append((method, path, body, token, key, r[0], r[1]))
        return r
    with using(url):
        rb = reset_body(ncouriers=3, caps=[3, 2, 1], traffic=[(0, 20), (900, 32), (4000, 20)], shifts=[None, (0, 20000), None])
        need(call("POST", "/_test/reset", rb)[0] == 204, "s3 reset")
        for i, (rid, drop) in enumerate([("r1", (11, 12)), ("r1", (12, 12)), ("r1", (13, 12)), ("r3", (1, 0)), ("r2", (201, 200))]):
            extra = {"scheduled_for": 520 + 10 * i} if (with_scheduled and i == 3) else {}
            body = {"restaurant_id": rid, "dropoff": {"x": drop[0], "y": drop[1]}, "price": 4000 + 111 * i, "at": 100 + i}
            body.update(extra)
            r = S("POST", "/orders", body, utok(1 + i % 2), "s3-o%d" % i)
            need(r[0] in (201, 409), "s3 order %s" % (r[1],))
        need(S("POST", "/ticks", {"at": 300}, OPS, "s3-t0")[0] == 200, "s3 tick")
        cs = call("GET", "/couriers", token=OPS)[1]["couriers"]
        at = 1000; n = 0
        for c in cs:
            if not c["route"]: continue
            st = c["route"][0]; o = call("GET", "/orders/" + st["order_id"], token=OPS)[1]
            if st["action"] != "pickup": continue
            at = max(at, o["ready_at"]) + 7; n += 1
            need(S("POST", "/couriers/%s/reports" % c["courier_id"], {"event": "picked_up", "order_id": st["order_id"], "at": at}, ctok(int(c["courier_id"][1:])), "s3-p%d" % n)[0] == 200, "s3 pickup")
        need(S("POST", "/ticks", {"at": at + 500}, OPS, "s3-t1")[0] == 200, "tick moves the clock on")
        # a LATE delivery: the courier with a picked-up order reports below the clock
        for c in call("GET", "/couriers", token=OPS)[1]["couriers"]:
            if c["route"] and c["route"][0]["action"] == "dropoff":
                n += 1
                need(S("POST", "/couriers/%s/reports" % c["courier_id"], {"event": "delivered", "order_id": c["route"][0]["order_id"], "at": at + 60}, ctok(int(c["courier_id"][1:])), "s3-d%d" % n)[0] == 200, "s3 late delivery")
                break
        doc = call("GET", "/_test/export")[1]
        need(doc is not None, "export of the stage-3 service")
        views = {"orders": call("GET", "/orders?limit=200", token=OPS)[1], "ledger": call("GET", "/ledger?limit=200", token=OPS)[1],
                 "summary": call("GET", "/summary", token=OPS)[1], "couriers": call("GET", "/couriers", token=OPS)[1]["couriers"]}
        asof = {}
        mx = views["summary"]["at"]
        for t in (0, 300, 700, mx // 2, mx):
            asof[t] = (call("GET", "/summary?as_of=%d" % t, token=OPS)[1], [(o["order_id"], call("GET", "/orders/%s?as_of=%d" % (o["order_id"], t), token=OPS)[1]) for o in views["orders"]["orders"]])
    return doc, keys, views, asof

@check("S4up.stage3-export-imports-and-day-continues", "Upgrades: POST /_test/import accepts a document exported by the stage-3 service: orders (scheduled_for and eta included), ledger, summary, couriers (shift too), traffic, as_of history, the clock, the courier's previous report and the stored responses are as exported; nothing cancelled, nobody offline, no second restaurant")
def _():
    with Stage3() as S3:
        doc, keys, views, asof = build_day_s3(S3.url)
    r = call("POST", "/_test/import", doc)
    need(r[0] == 204, "import of a stage-3 export: expected 204, got %s %s" % (r[0], r[1]))
    need(ostrip4(call("GET", "/orders?limit=200", token=OPS)[1]) == views["orders"], "orders differ after import (scheduled_for/eta must be as exported)")
    need(lstrip(call("GET", "/ledger?limit=200", token=OPS)[1]) == views["ledger"], "ledger differs after import")
    need(sstrip(call("GET", "/summary", token=OPS)[1]) == views["summary"], "summary differs after import")
    cs = call("GET", "/couriers", token=OPS)[1]["couriers"]
    need([c["offline"] for c in cs] == [False] * len(cs), "nobody is offline")
    need([{k: v for k, v in c.items() if k != "offline"} for c in cs] == views["couriers"], "couriers (capacity, order_ids, route, shift) differ after import")
    for t, (s, orders) in asof.items():
        need(sstrip(call("GET", "/summary?as_of=%d" % t, token=OPS)[1]) == s, "summary as_of=%d differs after import" % t)
        for oid, o in orders:
            g = call("GET", "/orders/%s?as_of=%d" % (oid, t), token=OPS)
            if o.get("error"):
                need(g[0] == 404, "order %s as_of=%d: expected 404 as exported, got %s %s" % (oid, t, g[0], g[1])); continue
            need(g[0] == 200 and {k: v for k, v in g[1].items() if k not in NEW4} == o, "order %s as_of=%d differs after import: %s vs %s" % (oid, t, g[1], o))
    for method, path, body, token, key, st, bd in keys:
        with quiet():
            r = call(method, path, body, token, headers={"Idempotency-Key": key})
        need(r[0] == st and r[1] == bd, "stored response for key %s repeated differently: %s %s vs %s %s" % (key, r[0], r[1], st, bd))
    err(tick(0), 409, "stale_time")
    err(call("POST", "/ticks", {"at": 99999}, OPS, headers={"Idempotency-Key": "s3-t0"}), 409, "idempotency_key_reuse")

@check("S4up.stage3-day-continues-like-stage-3", "Upgrades / §11: after a stage-3 import the service behaves as the exporting one would have: the same follow-up (every courier makes its route in order) gives the same ledger, summary, orders and etas")
def _():
    with Stage3() as S3:
        doc, keys, views, asof = build_day_s3(S3.url, with_scheduled=False)
        f1 = t_compat3.follow2(S3.url)
    need(call("POST", "/_test/import", doc)[0] == 204, "import")
    f2 = t_compat3.follow2(None)
    need(len(f1) == len(f2), "follow-up length %d vs %d" % (len(f1), len(f2)))
    for (n1, r1, at1), (n2, r2, at2) in zip(f1, f2):
        need(r1[0] == r2[0] == 200, "%s: %s vs %s %s" % (n1, r1[0], r2[0], r2[1]))
        if n1 == "orders":
            need(ostrip4(r2[1]) == r1[1], "orders differ after import")
        elif n1 == "ledger":
            need(lstrip(r2[1]) == r1[1], "ledger differs after a stage-3 import")
        elif n1 == "summary":
            need(sstrip(r2[1]) == r1[1], "summary differs after a stage-3 import")
        else:
            need(strip(r1[1]["courier"]) == strip(r2[1]["courier"]), "%s courier: %s vs %s" % (n1, r1[1]["courier"], r2[1]["courier"]))

def build_v4():
    """a stage-4 day: a scheduled order cancelled, a two-restaurant order picked up (both), delivered, undone, delivered again and undone again, an offline
    courier; returns the context the round-trip and restart checks compare"""
    rst(ncouriers=3, caps=[2, 2, 2], locs=[(10, 12), (10, 12), (0, 0)])
    keys = []
    def S(method, path, body, token, key):
        r = call(method, path, body, token, headers={"Idempotency-Key": key}); keys.append((method, path, body, token, key, r)); return r
    p = place(100, drop=D1, extra={"scheduled_for": 20000})
    placed = p[1]["order"] if p[0] == 201 and p[1]["order"]["status"] == "placed" else None
    tw = place(105, rid="r1", drop=(14, 12), extra={"second_restaurant_id": "r3"})
    two_o = tw[1]["order"] if tw[0] == 201 else None
    if not two_o or not tw[1]["dispatches"]: raise Skip("the two-restaurant order was not dispatched at once")
    c = int(two_o["courier_id"][1:])
    cancelled = None
    if placed:
        cr = S("POST", "/orders/%s/cancel" % placed["order_id"], {"at": 110}, utok(1), "rt4-c1"); need(cr[0] == 200, cr[1]); cancelled = placed["order_id"]
    route = get_courier(c)[1]["route"]
    t = 110; pos = (10, 12)
    for st in route[:2]:
        tgt = LOC["r1"] if st["action"] == "pickup" else LOC["r3"]
        t = max(t + 20 * d(pos, tgt), two_o["ready_at"] if st["action"] == "pickup" else two_o["second_ready_at"]); pos = tgt
        ev = "picked_up" if st["action"] == "pickup" else "second_picked_up"
        need(S("POST", "/couriers/c%d/reports" % c, {"event": ev, "order_id": two_o["order_id"], "at": t}, ctok(c), "rt4-r%s" % ev)[0] == 200, ev)
    td = t + 20 * d(pos, (14, 12))
    need(S("POST", "/couriers/c%d/reports" % c, {"event": "delivered", "order_id": two_o["order_id"], "at": td}, ctok(c), "rt4-d")[0] == 200, "delivered")
    off = 2 if c != 2 else 1
    need(S("POST", "/couriers/c%d/reports" % off, {"event": "offline", "at": td + 5}, ctok(off), "rt4-off")[0] == 200, "offline")
    u = S("POST", "/couriers/c%d/reports" % c, {"event": "undo", "order_id": two_o["order_id"], "at": td + 10}, ctok(c), "rt4-undo")
    need(u[0] == 200, "undo %s" % (u[1],))
    need(S("POST", "/couriers/c%d/reports" % c, {"event": "delivered", "order_id": two_o["order_id"], "at": td + 90}, ctok(c), "rt4-d2")[0] == 200, "delivered again")
    u2 = S("POST", "/couriers/c%d/reports" % c, {"event": "undo", "order_id": two_o["order_id"], "at": td + 100}, ctok(c), "rt4-undo2")
    need(u2[0] == 200, "second undo %s" % (u2[1],))                                           # the undo record is held across the round trip
    orders = call("GET", "/orders?limit=200", token=OPS)[1]["orders"]
    mx = td + 100
    def snap():
        return {"orders": call("GET", "/orders?limit=200", token=OPS)[1], "couriers": call("GET", "/couriers", token=OPS)[1], "summary": call("GET", "/summary", token=OPS)[1],
                "ledger": call("GET", "/ledger", token=OPS)[1],
                "asof": {t_: (call("GET", "/summary?as_of=%d" % t_, token=OPS)[1], [call("GET", "/orders/%s?as_of=%d" % (o["order_id"], t_), token=OPS)[:2] for o in orders]) for t_ in (0, 105, 110, td, td + 5, td + 50, mx)}}
    return dict(keys=keys, c=c, off=off, two_o=two_o, cancelled=cancelled, td=td, mx=mx, snap=snap)

@check("S4up.v4-roundtrip", "Export/import round trip of a stage-4 day: cancellations, an offline courier, the undo record, a two-restaurant order, ledger parts and the as_of history survive; stored responses (cancel, offline, undo) repeat unchanged; an undo made after the import takes back what it should")
def _():
    X = build_v4(); keys, c, off, two_o, cancelled, td, mx, snap = X["keys"], X["c"], X["off"], X["two_o"], X["cancelled"], X["td"], X["mx"], X["snap"]
    before = snap()
    doc = call("GET", "/_test/export")[1]
    need(doc is not None, "export")
    need(call("POST", "/_test/reset", reset_body(ncouriers=1))[0] == 204, "reset to something else")
    need(call("POST", "/_test/import", doc)[0] == 204, "import of own export")
    after = snap()
    need(after == before, "views differ after the round trip: %s" % [k for k in before if before[k] != after[k]])
    with quiet():
        for method, path, body, token, key, r in keys:
            r2 = call(method, path, body, token, headers={"Idempotency-Key": key})
            need(r2[0] == r[0] and r2[1] == r[1], "stored response for key %s repeated differently: %s vs %s" % (key, r2[1], r[1]))
    err(tick(mx - 1), 409, "stale_time")
    err(call("POST", "/couriers/c%d/reports" % c, {"event": "undo", "order_id": two_o["order_id"], "at": mx + 1}, ctok(c)), 409, "wrong_state")       # the last report was an undo: survives
    err(call("POST", "/couriers/c%d/reports" % off, {"event": "offline", "at": mx + 1}, ctok(off)), 409, "wrong_state")                                  # still offline
    for t_ in range(mx + 60, mx + 3000, 300):
        for dd in tick(t_)[1]["dispatches"]:
            need(dd["courier_id"] != "c%d" % off, "dispatch to the offline courier after the import")
    if cancelled:
        err(call("POST", "/orders/%s/cancel" % cancelled, {"at": mx + 5000}, utok(1)), 409, "too_late")
