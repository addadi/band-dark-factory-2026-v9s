"""Stage 3 upgrades: `POST /_test/import` accepts a document exported by the service of ANY earlier stage (the accepted stage-2 service is started
from the repo's stage-2/ on a free port; the stage-1 one is in t_compat.py). No imported order is scheduled, no courier has a shift, a block takes
20 s all day, and a response completed before the export is repeated exactly as it was. Plus a stage-3 round trip (traffic, shifts, scheduled
orders, late-report state)."""
import os, json, copy
from lib import *
import t_compat
from t_compat import Stage1, ostrip, strip, lstrip, sstrip, free_port

STAGE2 = os.environ.get("STAGE2_DIR") or os.path.normpath(os.path.join(t_compat.HERE, "..", "..", "stage-2"))

class Stage2(Stage1):
    def __enter__(self):
        t_compat.STAGE1, old = STAGE2, t_compat.STAGE1
        try: return Stage1.__enter__(self)
        finally: t_compat.STAGE1 = old

def build_day_s2(url):
    """a day on the accepted stage-2 service: capacities 3/2/1, several orders (one courier holding several if its policy groups them), some
    reports, a delivery with shared travel, stored responses; returns (export doc, stored requests/responses, views)"""
    keys = []
    def S(method, path, body, token, key):
        r = call(method, path, body, token, headers={"Idempotency-Key": key})
        keys.append((method, path, body, token, key, r[0], r[1]))
        return r
    with using(url):
        rb = reset_body(ncouriers=3, caps=[3, 2, 1])
        need(call("POST", "/_test/reset", rb)[0] == 204, "s2 reset")
        for i, (rid, drop) in enumerate([("r1", (11, 12)), ("r1", (12, 12)), ("r1", (13, 12)), ("r3", (1, 0)), ("r2", (201, 200))]):
            r = S("POST", "/orders", {"restaurant_id": rid, "dropoff": {"x": drop[0], "y": drop[1]}, "price": 4000 + 111 * i, "at": 100 + i}, utok(1 + i % 2), "s2-o%d" % i)
            need(r[0] in (201, 409), "s2 order %s" % (r[1],))
        need(S("POST", "/ticks", {"at": 300}, OPS, "s2-t0")[0] == 200, "s2 tick")
        cs = call("GET", "/couriers", token=OPS)[1]["couriers"]
        at = 1000; n = 0
        # every courier reports its first stop (pickup at ready_at at the earliest); the one with the most orders also delivers one
        for c in cs:
            if not c["route"]: continue
            st = c["route"][0]; o = call("GET", "/orders/" + st["order_id"], token=OPS)[1]
            if st["action"] != "pickup": continue
            at = max(at, o["ready_at"]) + 7; n += 1
            need(S("POST", "/couriers/%s/reports" % c["courier_id"], {"event": "picked_up", "order_id": st["order_id"], "at": at}, ctok(int(c["courier_id"][1:])), "s2-p%d" % n)[0] == 200, "s2 pickup")
        for c in call("GET", "/couriers", token=OPS)[1]["couriers"]:
            if c["route"] and c["route"][0]["action"] == "dropoff":
                at += 50; n += 1
                need(S("POST", "/couriers/%s/reports" % c["courier_id"], {"event": "delivered", "order_id": c["route"][0]["order_id"], "at": at}, ctok(int(c["courier_id"][1:])), "s2-d%d" % n)[0] == 200, "s2 delivery")
                break
        doc = call("GET", "/_test/export")[1]
        need(doc is not None, "export of the stage-2 service")
        views = {"orders": call("GET", "/orders?limit=200", token=OPS)[1], "ledger": call("GET", "/ledger?limit=200", token=OPS)[1],
                 "summary": call("GET", "/summary", token=OPS)[1], "couriers": call("GET", "/couriers", token=OPS)[1]["couriers"]}
    return doc, keys, views

def follow2(url):
    """deterministic follow-up: every courier makes the stops of its route in order"""
    out = []
    with t_compat.url_ctx(url):
        at = 20000
        for c in call("GET", "/couriers", token=OPS)[1]["couriers"]:
            i = int(c["courier_id"][1:])
            for st in c["route"]:
                o = call("GET", "/orders/" + st["order_id"], token=OPS)[1]
                at = max(at + 11, o["ready_at"]) if st["action"] == "pickup" else at + 11
                ev = "picked_up" if st["action"] == "pickup" else "delivered"
                out.append((ev, call("POST", "/couriers/%s/reports" % c["courier_id"], {"event": ev, "order_id": st["order_id"], "at": at}, ctok(i),
                                     headers={"Idempotency-Key": "f2-%s-%s" % (ev, st["order_id"])}), at))
        out.append(("ledger", call("GET", "/ledger?limit=200", token=OPS), 0))
        out.append(("summary", call("GET", "/summary", token=OPS), 0))
        out.append(("orders", call("GET", "/orders?limit=200", token=OPS), 0))
    return out

@check("S3up.stage2-export-imports-and-day-continues", "Upgrades: POST /_test/import accepts a document exported by the stage-2 service: orders, ledger, summary, couriers (capacity, order_ids, route) are as exported, no order is scheduled, no courier has a shift, the clock survives, stored responses are repeated exactly")
def _():
    with Stage2() as S2:
        doc, keys, views = build_day_s2(S2.url)
    r = call("POST", "/_test/import", doc)
    need(r[0] == 204, "import of a stage-2 export: expected 204, got %s %s" % (r[0], r[1]))
    need(ostrip(call("GET", "/orders?limit=200", token=OPS)[1]) == views["orders"], "orders differ after import")
    need(lstrip(call("GET", "/ledger?limit=200", token=OPS)[1]) == views["ledger"], "ledger differs after import")
    need(sstrip(call("GET", "/summary", token=OPS)[1]) == views["summary"], "summary differs after import")
    cs = call("GET", "/couriers", token=OPS)[1]["couriers"]
    need([c["shift"] for c in cs] == [None] * len(cs), "imported couriers have no shift: %s" % [c["shift"] for c in cs])
    need([strip(c) for c in cs] == [strip(c) for c in views["couriers"]] and [(c["capacity"], c["order_ids"], c["route"]) for c in cs] == [(c["capacity"], c["order_ids"], c["route"]) for c in views["couriers"]],
         "couriers (capacity, order_ids, route) differ after import")
    err(tick(0), 409, "stale_time")
    for method, path, body, token, key, st, bd in keys:
        with quiet():
            r = call(method, path, body, token, headers={"Idempotency-Key": key})
        need(r[0] == st and r[1] == bd, "stored response for key %s repeated differently: %s %s vs %s %s" % (key, r[0], r[1], st, bd))
    err(call("POST", "/ticks", {"at": 9999}, OPS, headers={"Idempotency-Key": "s2-t0"}), 409, "idempotency_key_reuse")
    # a block takes 20 s all day: a new order's promised_by
    r = place(5000, rid="r1", drop=(30, 18))
    if r[0] == 201:
        o = r[1]["order"]
        need(o["promised_by"] == o["ready_at"] + 20 * 26 + 900 and o["scheduled_for"] is None, "20 s per block after an import: %s" % o)

@check("S3up.stage2-day-continues-like-stage-2", "Upgrades: after a stage-2 import, the stops of the routes made in order pay and sum exactly as the stage-2 service does (shared travel; same ledger, summary, orders)")
def _():
    with Stage2() as S2:
        doc, keys, views = build_day_s2(S2.url)
        f1 = follow2(S2.url)
    need(call("POST", "/_test/import", doc)[0] == 204, "import")
    f2 = follow2(None)
    need(len(f1) == len(f2), "follow-up length %d vs %d" % (len(f1), len(f2)))
    for (n1, r1, at1), (n2, r2, at2) in zip(f1, f2):
        need(r1[0] == r2[0] == 200, "%s: %s vs %s %s" % (n1, r1[0], r2[0], r2[1]))
        if n1 == "orders":
            need(ostrip(r2[1]) == r1[1], "orders differ after import")
        elif n1 in ("ledger", "summary"):
            r2 = (r2[0], lstrip(r2[1]) if n1 == "ledger" else sstrip(r2[1]))
            need(r1[1] == r2[1], "%s differs after a stage-2 import:\n stage2 %s\n stage3 %s" % (n1, json.dumps(r1[1])[:500], json.dumps(r2[1])[:500]))
        else:
            need(strip(r1[1]["courier"]) == strip(r2[1]["courier"]) and r1[1]["courier"]["delivered_count"] == r2[1]["courier"]["delivered_count"], "%s courier: %s vs %s" % (n1, r1[1]["courier"], r2[1]["courier"]))

@check("S3up.v3-roundtrip-keeps-traffic-shifts-schedules", "Export/import round trip of a stage-3 day: traffic, shifts, scheduled orders, eta (stored responses repeat unchanged), the courier's previous accepted report (stale rule) and the highest accepted at survive")
def _():
    tab = [(0, 20), (900, 32), (2000, 45)]
    b = reset_body(ncouriers=2, traffic=tab, shifts=[(0, 5000), None], caps=[2, 1])
    need(call("POST", "/_test/reset", b)[0] == 204, "reset")
    ob = {"restaurant_id": "r1", "dropoff": {"x": 14, "y": 12}, "price": 8400, "at": 100}
    a = call("POST", "/orders", ob, utok(1), headers={"Idempotency-Key": "rt-1"})
    sc = call("POST", "/orders", dict(ob, at=120, scheduled_for=3000), utok(2), headers={"Idempotency-Key": "rt-2"})
    if a[0] != 201 or not a[1]["dispatches"]: raise Skip("first order not dispatched at once")
    o = a[1]["order"]; cid = int(o["courier_id"][1:])
    need(tick(2500)[0] == 200, "tick")
    need(report(cid, "picked_up", o["order_id"], o["ready_at"])[0] == 200, "late pickup")                 # leaves a previous accepted report below the clock
    before = {"orders": call("GET", "/orders?limit=200", token=OPS)[1], "couriers": call("GET", "/couriers", token=OPS)[1], "summary": call("GET", "/summary", token=OPS)[1],
              "ledger": call("GET", "/ledger", token=OPS)[1]}
    doc = call("GET", "/_test/export")[1]
    need(doc is not None, "export")
    rst_b = reset_body(ncouriers=1)
    need(call("POST", "/_test/reset", rst_b)[0] == 204, "reset to something else")
    need(call("POST", "/_test/import", doc)[0] == 204, "import of own export")
    after = {"orders": call("GET", "/orders?limit=200", token=OPS)[1], "couriers": call("GET", "/couriers", token=OPS)[1], "summary": call("GET", "/summary", token=OPS)[1],
             "ledger": call("GET", "/ledger", token=OPS)[1]}
    need(after == before, "views differ after the round trip: %s" % [k for k in before if before[k] != after[k]])
    with quiet():
        need(call("POST", "/orders", ob, utok(1), headers={"Idempotency-Key": "rt-1"})[1] == a[1], "stored response (with eta) repeated differently")
        if sc[0] == 201: need(call("POST", "/orders", dict(ob, at=120, scheduled_for=3000), utok(2), headers={"Idempotency-Key": "rt-2"})[1] == sc[1], "stored scheduled response differs")
    err(tick(2499), 409, "stale_time")                                                                   # the highest accepted at survived
    err(report(cid, "delivered", o["order_id"], o["ready_at"] - 1), 409, "stale_time")                    # the courier's previous accepted report survived
    need(report(cid, "delivered", o["order_id"], o["ready_at"] + 80)[0] == 200, "late delivery after the round trip")
    # traffic survived: promised_by of a new order at ready_at 2600+600 uses the table (rate 45 from 2000)
    r = place(2700, drop=(30, 18))
    if r[0] == 201:
        o2 = r[1]["order"]
        need(o2["promised_by"] == o2["ready_at"] + rate(tab, o2["ready_at"]) * 26 + 900, "traffic table after the round trip: %s" % o2)
