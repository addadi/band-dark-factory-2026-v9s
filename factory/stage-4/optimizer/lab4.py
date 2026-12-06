"""Stage-4 in-process lab: plays make_day(seed, stage=4) against a policy module directly.

Stage 4 (modelled): cancellations at cancel_at (only while placed), couriers going offline at
day["offline"][cid] (sent when idle at that time, else right after its next stop report),
two-restaurant orders (pickup, second_pickup, dropoff). NOT modelled: reports sent by mistake
and undone (day["mistakes"]). Overdue guard: lowest idle courier on shift and not offline.

Stage 3: traffic (rate at departure), shifts (dispatch guard and overdue guard: on shift at T),
scheduled orders (ready_at = scheduled_for), late reports: APPROXIMATED with the lab's own RNG
(day["late"] share and longest delay; the world's own choice of late reports is not modelled),
so lab values differ from HTTP; use for ranking, the container for truth. T = highest accepted at.

World model from the stage-2 text ("What the courier apps do"): a courier given a route while
idle leaves at that response's `at`; it reaches a stop travel_seconds after leaving, waits for
ready_at at a pickup, reports; after the response it leaves at once for its new first stop.
Domain guards per factory/stage-2/PLAN.md: dispatch guard, route guard, overdue guard,
answer-time guard (0.35 s, then base).
usage: python lab2.py <stage-2 dir> <policy> <seed> <orders> <couriers> <restaurants>
"""
import heapq
import importlib
import json
import sys
import time

KICK = "/home/guy/src/tlv-buildathon-2026/challenges/dispatch/test"


TABLE = [(0, 20)]


def rate(t):
    r = TABLE[0][1]
    for f, s in TABLE:
        if f <= t:
            r = s
        else:
            break
    return r


def travel(a, b, t=0):
    return rate(t) * (abs(a["x"] - b["x"]) + abs(a["y"] - b["y"]))


def value_of(o, last_at):
    if o.get("cancelled_at") is not None:
        return 0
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
    return world.make_day(seed, stage=4, orders=orders, couriers=couriers, restaurants=restaurants)


def play(day, pol, base, budget=0.35, keep_orders=False):
    global TABLE
    import random
    reset = day["reset"]
    traffic = reset.get("traffic") or [{"from": 0, "seconds_per_block": 20}]
    TABLE = [(e["from"], e["seconds_per_block"]) for e in traffic]
    late_cfg = day.get("late") or {"share": 0, "longest": 0}
    if __import__("os").environ.get("NOLATE") == "1":
        late_cfg = {"share": 0, "longest": 0}
    rng = random.Random(day["seed"] * 7919 + 1)
    maxat = [0]
    R = {r["restaurant_id"]: {"x": r["location"]["x"], "y": r["location"]["y"],
                              "prep_seconds": r["prep_seconds"]} for r in reset["restaurants"]}
    C = {c["courier_id"]: {"capacity": c.get("capacity", 1), "location": dict(c["location"]), "leave_at": None,
                           "route": [], "order_ids": [], "ver": 0,
                           "shift": c.get("shift"), "last_report_at": None, "waiting": False,
                           "offline": False} for c in reset["couriers"]}
    orders, pending, plans = {}, [], {}
    ev, seq = [], 0
    for i, o in enumerate(day["orders"]):
        heapq.heappush(ev, (o["at"], 1, i, "order", o))
    heapq.heappush(ev, (60, 2, -1, "tick", None))
    for cid_off, t_off in (day.get("offline") or {}).items():
        heapq.heappush(ev, (t_off, 1, -2, "offline", cid_off))
    stats = {"calls": 0, "max_ms": 0.0, "overruns": 0, "refused": 0, "accepted": 0, "guard_dispatches": 0,
             "routes_dropped": 0, "dispatch_dropped": 0, "late_reports": 0}

    def on_shift(c, t):
        return c["shift"] is None or c["shift"]["start"] <= t < c["shift"]["end"]

    def stops_of(oid):
        s = [{"order_id": oid, "action": "pickup"}]
        if orders[oid].get("second_restaurant_id"):
            s.append({"order_id": oid, "action": "second_pickup"})
        return s + [{"order_id": oid, "action": "dropoff"}]

    def go_offline(cid, at):
        c = C[cid]
        c["offline"] = True
        c["want_offline"] = False
        ret = [o for o in c["order_ids"] if not orders[o]["picked_up"] and not orders[o].get("second_picked_up")]
        for o in ret:
            c["order_ids"].remove(o)
            c["route"] = [s for s in c["route"] if s["order_id"] != o]
            orders[o].update(status="placed", courier_id=None, dispatched_at=None)
            pending.append(o)
        stats["offline"] = stats.get("offline", 0) + 1
        c["leave_at"] = at if c["route"] else None
        c["last_report_at"] = at
        handle(at, {"kind": "offline", "at": at, "courier_id": cid, "returned": ret}, reporter=cid)

    def sloc(s):
        o = orders[s["order_id"]]
        if s["action"] == "pickup":
            return R[o["restaurant_id"]]
        if s["action"] == "second_pickup":
            return R[o["second_restaurant_id"]]
        return o["dropoff"]

    def schedule(cid):
        nonlocal seq
        c = C[cid]
        c["ver"] += 1
        if not c["route"]:
            return
        s = c["route"][0]
        t = c["leave_at"] + travel(c["location"], sloc(s), c["leave_at"])
        if s["action"] == "pickup":
            t = max(t, orders[s["order_id"]]["ready_at"])
        elif s["action"] == "second_pickup":
            t = max(t, orders[s["order_id"]]["second_ready_at"])
        seq += 1
        heapq.heappush(ev, (t, 0, seq, "stop", (cid, c["ver"])))

    def view(at, reporter):
        cv = {}
        for cid, c in C.items():
            cv[cid] = {"capacity": c["capacity"], "location": c["location"], "leave_at": c["leave_at"],
                       "route": [dict(s) for s in c["route"]], "order_ids": list(c["order_ids"]),
                       "on_its_way": bool(c["route"]) and cid != reporter, "shift": c["shift"],
                       "last_report_at": c["last_report_at"], "offline": c["offline"]}
        ov = {}
        for cid, c in C.items():
            for oid in c["order_ids"]:
                ov[oid] = orders[oid]
        for oid in pending:
            ov[oid] = orders[oid]
        return {"at": at, "max_at": at, "traffic": traffic, "restaurants": R, "couriers": cv, "orders": ov, "pending": list(pending),
                "plans": {k: [dict(s) for s in v] for k, v in plans.items()}}

    def valid_route(cid, stops, before_first, on_way):
        c = C[cid]
        need = []
        for oid in c["order_ids"]:
            if not orders[oid]["picked_up"]:
                need.append((oid, "pickup"))
            if orders[oid].get("second_restaurant_id") and not orders[oid]["second_picked_up"]:
                need.append((oid, "second_pickup"))
            need.append((oid, "dropoff"))
        got = [(s["order_id"], s["action"]) for s in stops]
        if sorted(got) != sorted(need) or len(set(got)) != len(got):
            return False
        seen = set()
        for o, a in got:
            if a == "dropoff" and any((o, p) in need and (o, p) not in seen for p in ("pickup", "second_pickup")):
                return False
            seen.add((o, a))
        if on_way and before_first is not None and (not got or got[0] != before_first):
            return False
        return True

    def handle(ev_at, event, reporter=None):
        nonlocal plans
        at = max(maxat[0], ev_at)  # T: the time of this response's decisions
        v = view(at, reporter)
        t0 = time.monotonic()
        dl = t0 + budget
        try:
            d = pol.decide(v, event, dl)
            if time.monotonic() > dl:
                raise TimeoutError
        except Exception as e:
            if pol is base or not (isinstance(e, TimeoutError) or type(e).__name__ == "Overrun"):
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
            o.update(status="placed", courier_id=None, dispatched_at=None, picked_up_at=None,
                     delivered_at=None, picked_up=False, second_picked_up=False, cancelled_at=None)
            orders[o["order_id"]] = o
            pending.append(o["order_id"])
            stats["accepted"] += 1
        maxat[0] = at
        before = {cid: (C[cid]["route"][0]["order_id"], C[cid]["route"][0]["action"]) if C[cid]["route"] else None
                  for cid in C}
        on_way = {cid: bool(C[cid]["route"]) and cid != reporter for cid in C}
        was_idle = {cid: not C[cid]["route"] for cid in C}
        used = set()
        for cid, oid in d.get("dispatches", []):
            c = C.get(cid)
            if (c is None or oid in used or oid not in pending or len(c["order_ids"]) >= c["capacity"]
                    or not on_shift(c, at) or c["offline"]):
                stats["dispatch_dropped"] += 1
                continue
            used.add(oid)
            pending.remove(oid)
            orders[oid].update(status="dispatched", courier_id=cid, dispatched_at=at)
            c["order_ids"].append(oid)
            c["route"] = c["route"] + stops_of(oid)
        for cid, stops in (d.get("routes") or {}).items():
            if cid in C and valid_route(cid, stops, before[cid], on_way[cid]):
                C[cid]["route"] = [{"order_id": s["order_id"], "action": s["action"]} for s in stops]
            else:
                stats["routes_dropped"] += 1
        idle = sorted(cid for cid, c in C.items() if not c["order_ids"] and on_shift(c, at) and not c["offline"])
        for oid in sorted((o for o in pending if orders[o]["promised_by"] <= at),
                          key=lambda o: (orders[o]["promised_by"], o)):
            if not idle:
                break
            cid = idle.pop(0)
            pending.remove(oid)
            orders[oid].update(status="dispatched", courier_id=cid, dispatched_at=at)
            C[cid]["order_ids"].append(oid)
            C[cid]["route"] = C[cid]["route"] + stops_of(oid)
            stats["guard_dispatches"] += 1
        plans = d.get("plans") or {}
        for cid, c in C.items():
            first = (c["route"][0]["order_id"], c["route"][0]["action"]) if c["route"] else None
            if was_idle[cid] and c["route"]:
                c["leave_at"] = at
                schedule(cid)
            elif cid == reporter:
                c["leave_at"] = at if c["route"] else None
                schedule(cid)
            elif first != before[cid]:
                schedule(cid)  # (only possible via guard misuse; keeps the world consistent)

    n = 0
    last_at = 0
    while ev:
        at, _, _, kind, data = heapq.heappop(ev)
        if kind == "stop":
            cid, ver = data
            if C[cid]["ver"] != ver:
                continue
        if kind != "lreport":
            last_at = max(last_at, at)
        if kind == "stop" and late_cfg["share"] > 0 and rng.random() < late_cfg["share"]:
            seq += 1
            stats["late_reports"] += 1
            heapq.heappush(ev, (at + rng.randint(1, late_cfg["longest"]), 0, seq, "lreport", (cid, at)))
            C[cid]["ver"] += 1  # waiting at the stop until the report is sent
            continue
        if kind == "lreport":
            cid, made = data
            last_at = max(last_at, at)
            at = made  # the report carries the time the stop was made
            kind = "stop"
        if kind == "order":
            r = R[data["restaurant_id"]]
            ready = data.get("scheduled_for") or at + r["prep_seconds"]
            n += 1
            oid_new = "o%05d" % n
            r2id = data.get("second_restaurant_id")
            if r2id:
                r2 = R[r2id]
                ready2 = data.get("scheduled_for") or at + r2["prep_seconds"]
                rr = max(ready, ready2)
                prom = rr + travel(r, r2, rr) + travel(r2, data["dropoff"], rr) + 900
            else:
                ready2 = None
                prom = ready + travel(r, data["dropoff"], ready) + 900
            o = {"order_id": oid_new, "restaurant_id": data["restaurant_id"], "dropoff": data["dropoff"],
                 "price": data["price"], "placed_at": at, "ready_at": ready, "promised_by": prom,
                 "scheduled_for": data.get("scheduled_for"), "second_restaurant_id": r2id,
                 "second_ready_at": ready2}
            handle(at, {"kind": "order", "at": at, "order": o})
            if data.get("cancel_at") is not None:
                seq += 1
                heapq.heappush(ev, (data["cancel_at"], 1, seq, "cancel", oid_new))
        elif kind == "cancel":
            if data in pending:
                pending.remove(data)
                orders[data].update(status="cancelled", cancelled_at=at)
                stats["cancelled"] = stats.get("cancelled", 0) + 1
                handle(at, {"kind": "cancel", "at": at, "order_id": data})
        elif kind == "offline":
            c = C[data]
            if not c["offline"] and not c["route"]:
                go_offline(data, at)
            elif not c["offline"]:
                c["want_offline"] = True
        elif kind == "tick":
            handle(at, {"kind": "tick", "at": at})
            if at < day["length"] or pending or any(c["route"] for c in C.values()):
                heapq.heappush(ev, (at + 60, 2, -1, "tick", None))
        else:
            c = C[cid]
            s = c["route"].pop(0)
            o = orders[s["order_id"]]
            if s["action"] == "pickup":
                c["location"] = {"x": R[o["restaurant_id"]]["x"], "y": R[o["restaurant_id"]]["y"]}
                o.update(picked_up_at=at, picked_up=True)
                o["on_board"] = True
                if not o.get("second_restaurant_id") or o["second_picked_up"]:
                    o["status"] = "picked_up"
            elif s["action"] == "second_pickup":
                c["location"] = {"x": R[o["second_restaurant_id"]]["x"], "y": R[o["second_restaurant_id"]]["y"]}
                o.update(second_picked_up_at=at, second_picked_up=True)
                o["on_board"] = True
                if o["picked_up"]:
                    o["status"] = "picked_up"
            else:
                c["location"] = dict(o["dropoff"])
                o.update(status="delivered", delivered_at=at)
                c["order_ids"].remove(o["order_id"])
            c["leave_at"] = max(at, maxat[0])
            c["last_report_at"] = at
            kind_r = "second_picked_up" if s["action"] == "second_pickup" else "report"
            handle(at, {"kind": kind_r, "at": at, "courier_id": cid}, reporter=cid)
            if c.get("want_offline") and not c["offline"]:
                go_offline(cid, max(at, maxat[0]))
    total = sum(value_of(o, last_at) for o in orders.values())
    stats.update(value=total, max_at=maxat[0], all_prices=sum(o["price"] for o in day["orders"]),
                 on_time=sum(1 for o in orders.values() if o["delivered_at"] is not None and o["delivered_at"] <= o["promised_by"]),
                 late=sum(1 for o in orders.values() if o["delivered_at"] is not None and o["delivered_at"] > o["promised_by"]),
                 last_at=last_at)
    if keep_orders:
        stats["_orders"] = orders
    return stats


def load_policy(stage_dir, name):
    sys.path.insert(0, stage_dir)
    importlib.invalidate_caches()
    return importlib.import_module("app.policy." + name), importlib.import_module("app.policy.base")


if __name__ == "__main__":
    stage_dir, name, seed, no, nc, nr = sys.argv[1], sys.argv[2], *map(int, sys.argv[3:7])
    pol, base = load_policy(stage_dir, name)
    st = play(load_day(seed, no, nc, nr), pol, base)
    st.update(policy=name, seed=seed, orders=no, couriers=nc, restaurants=nr)
    print(json.dumps(st))
