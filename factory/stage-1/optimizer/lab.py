"""In-process lab: plays a make_day() day against a policy module directly (no HTTP).

World model from spec §7/§8: couriers leave at dispatch `at`, pick up at max(arrival, ready_at),
deliver travel later; ticks every 60 s; same-second order: reports, orders, tick.
Domain guards per PLAN: dispatch guard, overdue guard (promised_by <= at), answer-time guard.

usage: python3.12 lab.py <stage-1 dir> <policy> <seed> <orders> <couriers> <restaurants> [json]
"""
import heapq
import importlib
import json
import os
import sys
import time

KICK = "/home/guy/src/tlv-buildathon-2026/challenges/dispatch/test"


def travel(a, b):
    return 20 * (abs(a["x"] - b["x"]) + abs(a["y"] - b["y"]))


def value_of(o, last_at):
    if o.get("delivered_at") is not None:
        late = o["delivered_at"] - o["promised_by"]
        if late <= 0:
            return o["price"]
        if late <= 1800:
            return o["price"] * (1800 - late) // 1800
        return -(o["price"] // 2)
    if last_at > o["promised_by"] + 1800:
        return -(o["price"] // 2)
    return 0


def load_day(seed, orders, couriers, restaurants):
    sys.path.insert(0, KICK)
    import world  # black box: only make_day output is used
    return world.make_day(seed, stage=1, orders=orders, couriers=couriers, restaurants=restaurants)


def play(day, pol, base, budget=0.35):
    reset = day["reset"]
    R = {r["restaurant_id"]: {"x": r["location"]["x"], "y": r["location"]["y"],
                              "prep_seconds": r["prep_seconds"]} for r in reset["restaurants"]}
    C = {c["courier_id"]: {"status": "idle", "location": dict(c["location"]), "order_id": None}
         for c in reset["couriers"]}
    orders, pending, queues = {}, {}, {}
    ev, seq = [], 0
    for i, o in enumerate(day["orders"]):
        heapq.heappush(ev, (o["at"], 1, i, "order", o))
    heapq.heappush(ev, (0, 2, -1, "tick", None))
    stats = {"calls": 0, "max_ms": 0.0, "overruns": 0, "refused": 0, "accepted": 0, "guard_dispatches": 0}
    last_at = 0

    def view(at):
        cv = {}
        for cid, c in C.items():
            if c["status"] == "idle":
                fa, fl = at, c["location"]
            else:
                o = orders[c["order_id"]]
                r = R[o["restaurant_id"]]
                if c["status"] == "to_pickup":
                    fa = max(at, max(o["dispatched_at"] + travel(c["location"], r), o["ready_at"]) + travel(r, o["dropoff"]))
                else:
                    fa = max(at, o["picked_up_at"] + travel(r, o["dropoff"]))
                fl = o["dropoff"]
            cv[cid] = {"status": c["status"], "location": c["location"], "order_id": c["order_id"],
                       "free_at": fa, "free_location": fl}
        return {"at": at, "restaurants": R, "couriers": cv, "pending": pending,
                "queues": {k: list(v) for k, v in queues.items() if v}}

    def handle(at, event):
        nonlocal seq
        v = view(at)
        t0 = time.monotonic()
        dl = t0 + budget
        try:
            d = pol.decide(v, event, dl)
            if time.monotonic() > dl:
                raise TimeoutError
        except Exception as e:  # Overrun or overtime -> base
            if pol is not base and not isinstance(e, (TimeoutError,)) and type(e).__name__ != "Overrun":
                raise
            stats["overruns"] += 1
            d = base.decide(v, event, None)
        ms = (time.monotonic() - t0) * 1000
        stats["calls"] += 1
        stats["max_ms"] = max(stats["max_ms"], ms)
        if event["kind"] == "order":
            if not d.get("accept"):
                stats["refused"] += 1
                return
            o = dict(event["order"])
            o.update(status="placed", courier_id=None, dispatched_at=None, picked_up_at=None, delivered_at=None)
            orders[o["order_id"]] = o
            pending[o["order_id"]] = event["order"]
            stats["accepted"] += 1
        used_c, used_o, out = set(), set(), []
        for cid, oid in d.get("dispatches", []):
            if cid in used_c or oid in used_o or cid not in C or C[cid]["status"] != "idle" or oid not in pending:
                continue
            used_c.add(cid); used_o.add(oid); out.append((cid, oid))
        idle = sorted(cid for cid, c in C.items() if c["status"] == "idle" and cid not in used_c)
        for oid in sorted((o for o in pending if o not in used_o and pending[o]["promised_by"] <= at),
                          key=lambda o: (pending[o]["promised_by"], o)):
            if not idle:
                break
            r = R[pending[oid]["restaurant_id"]]
            cid = min(idle, key=lambda c: (travel(C[c]["location"], r), c))
            idle.remove(cid); used_c.add(cid); used_o.add(oid); out.append((cid, oid))
            stats["guard_dispatches"] += 1
        queues.clear()
        for cid, q in (d.get("queues") or {}).items():
            q = [o for o in q if o in pending and o not in used_o]
            if q and cid in C:
                queues[cid] = q
        for cid, oid in out:
            o = orders[oid]
            del pending[oid]
            o.update(status="dispatched", courier_id=cid, dispatched_at=at)
            c = C[cid]
            c.update(status="to_pickup", order_id=oid)
            r = R[o["restaurant_id"]]
            seq += 1
            heapq.heappush(ev, (max(at + travel(c["location"], r), o["ready_at"]), 0, seq, "picked_up", cid))

    n = 0
    while ev:
        at, _, _, kind, data = heapq.heappop(ev)
        last_at = at
        if kind == "order":
            r = R[data["restaurant_id"]]
            ready = at + r["prep_seconds"]
            n += 1
            o = {"order_id": "o%05d" % n, "restaurant_id": data["restaurant_id"], "dropoff": data["dropoff"],
                 "price": data["price"], "placed_at": at, "ready_at": ready,
                 "promised_by": ready + travel(r, data["dropoff"]) + 900}
            handle(at, {"kind": "order", "at": at, "order": o})
        elif kind == "tick":
            handle(at, {"kind": "tick", "at": at})
            if at < day["length"] or pending or any(c["status"] != "idle" for c in C.values()):
                heapq.heappush(ev, (at + 60, 2, -1, "tick", None))
        elif kind == "picked_up":
            c = C[data]; o = orders[c["order_id"]]; r = R[o["restaurant_id"]]
            o.update(status="picked_up", picked_up_at=at)
            c.update(status="to_dropoff", location={"x": r["x"], "y": r["y"]})
            seq += 1
            heapq.heappush(ev, (at + travel(r, o["dropoff"]), 0, seq, "delivered", data))
            handle(at, {"kind": "report", "at": at})
        elif kind == "delivered":
            c = C[data]; o = orders[c["order_id"]]
            o.update(status="delivered", delivered_at=at)
            c.update(status="idle", location=dict(o["dropoff"]), order_id=None)
            handle(at, {"kind": "report", "at": at})
    total = sum(value_of(o, last_at) for o in orders.values())
    stats.update(value=total, all_prices=sum(o["price"] for o in day["orders"]),
                 on_time=sum(1 for o in orders.values() if o["delivered_at"] is not None and o["delivered_at"] <= o["promised_by"]),
                 late=sum(1 for o in orders.values() if o["delivered_at"] is not None and o["delivered_at"] > o["promised_by"]),
                 last_at=last_at)
    return stats


def load_policy(stage_dir, name):
    sys.path.insert(0, stage_dir)
    importlib.invalidate_caches()
    pol = importlib.import_module("app.policy." + name)
    base = importlib.import_module("app.policy.base")
    return pol, base


if __name__ == "__main__":
    stage_dir, name, seed, no, nc, nr = sys.argv[1], sys.argv[2], *map(int, sys.argv[3:7])
    pol, base = load_policy(stage_dir, name)
    day = load_day(seed, no, nc, nr)
    st = play(day, pol, base)
    st.update(policy=name, seed=seed, orders=no, couriers=nc, restaurants=nr)
    print(json.dumps(st))
