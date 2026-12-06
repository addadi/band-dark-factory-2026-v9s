"""R1.guard-*: dispatch guard (§1.1-1.3) and overdue guard (§1.4) with a test-only adversarial policy (see guard/run-guard.sh).
Skipped in the ordinary run; run-guard.sh sets GUARD_RUN=bad|hold and starts the scratch service accordingly."""
import os
from lib import *
from t_scenario import Sim

def need_mode(m):
    if os.environ.get("GUARD_RUN") != m:
        raise Skip("needs the scratch service of checks/guard/run-guard.sh (GUARD_RUN=%s)" % m)

@check("R1.guard-bad-1.1-1.3", "§1.1-1.3 With a policy returning dispatches naming a busy courier, an already-dispatched or unknown order, or the same courier/order twice, no response contains any of them and no courier ever carries two orders")
def _():
    need_mode("bad")
    for seed, kw in ((11, dict(ncour=6, norders=70, day=2500)), (12, dict(ncour=2, norders=40, day=2000)), (13, dict(ncour=15, norders=100, day=3000))):
        Sim(seed, **kw).run()     # asserts every dispatch against its model of idle couriers/undispatched orders, on every response

@check("R1.guard-bad-no-double-dispatch-direct", "§1.1-1.3 direct: two orders, two couriers; whatever the policy offers each order is dispatched at most once and each courier carries one")
def _():
    need_mode("bad")
    reset(ncouriers=3)
    seen_c = {}; seen_o = {}
    for i in range(6):
        r = place(100 + i, rid="r%d" % (1 + i % 3), drop=(11 + i, 12), cust=1)
        need(r[0] in (201, 409), r[1])
        if r[0] == 201:
            for d in r[1]["dispatches"]:
                need(d["order_id"] not in seen_o and d["courier_id"] not in seen_c, "illegal dispatch %s" % d)
                seen_o[d["order_id"]] = d["courier_id"]; seen_c[d["courier_id"]] = d["order_id"]
    for t in (200, 260, 320):
        for d in tick(t)[1]["dispatches"]:
            need(d["order_id"] not in seen_o and d["courier_id"] not in seen_c, "illegal dispatch from tick %s" % d)
            seen_o[d["order_id"]] = d["courier_id"]; seen_c[d["courier_id"]] = d["order_id"]
    for i in (1, 2, 3):
        c = get_courier(i)[1]
        need((c["order_id"] is None) == (c["status"] == "idle") and (("c%d" % i) in seen_c) == (c["status"] != "idle"), "courier %s vs dispatches %s" % (c, seen_c))
    for oid, cid in seen_o.items():
        o = get_order(oid)[1]
        need(o["courier_id"] == cid and o["status"] == "dispatched", "order %s" % o)

@check("R1.guard-hold-1.4", "§1.4 With a policy that holds every order, no response leaves a courier idle while an accepted order is undispatched past its promised_by")
def _():
    need_mode("hold")
    for seed, kw in ((21, dict(ncour=5, norders=50, day=2500)), (22, dict(ncour=1, norders=15, day=2000)), (23, dict(ncour=12, norders=60, day=3000))):
        Sim(seed, **kw).run()

@check("R1.guard-hold-1.4-direct", "§1.4 direct (holding policy): a lone order is dispatched by the response at promised_by (R1-1) to an idle courier")
def _():
    need_mode("hold")
    reset(ncouriers=2)
    r = place(100, rid="r3", drop=(1, 1))
    need(r[0] == 201, r[1])
    o = r[1]["order"]
    need(not r[1]["dispatches"] or r[1]["dispatches"][0]["order_id"] == o["order_id"], "dispatch shape")
    if r[1]["dispatches"]:
        return          # service dispatched anyway
    t = tick(o["promised_by"] + 60)
    need(any(d["order_id"] == o["order_id"] for d in t[1]["dispatches"]), "an idle courier and an order past promised_by: tick must dispatch it: %s" % (t[1],))

@check("R1.guard-bad-replay-burst", "§1.1-1.3 (R1-8) replay every response in order: a dispatch never names an order already dispatched or a courier whose previous order has no accepted delivered report yet (50-order burst + ticks, then deliveries)")
def _():
    need_mode("bad")
    reset(ncouriers=6)
    oids = []
    for i in range(50):
        r = place(500 + i // 10, rid="r%d" % (1 + i % 3), drop=(11 + i % 5, 12 + i % 3), cust=1 + i % 2)
        need(r[0] in (201, 409), r[1])
    for t in (600, 660, 720):
        need(tick(t)[0] == 200, "tick")
    # deliver whatever got dispatched, then keep ticking: every dispatch is replayed by lib.replay (violations fail the check)
    at = 800
    for _round in range(6):
        busy = [(i, get_courier(i)[1]) for i in range(1, 7)]
        for i, c in busy:
            if c["status"] == "to_pickup":
                o = get_order(c["order_id"])[1]
                at = max(at, o["ready_at"])
                need(report(i, "picked_up", c["order_id"], at)[0] == 200, "pickup")
        for i, c in busy:
            c2 = get_courier(i)[1]
            if c2["status"] == "to_dropoff":
                at += 30
                need(report(i, "delivered", c2["order_id"], at)[0] == 200, "delivered")
        at += 60
        need(tick(at)[0] == 200, "tick")
