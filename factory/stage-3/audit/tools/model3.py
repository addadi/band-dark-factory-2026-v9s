#!/usr/bin/env python3
"""Auditor replay model for dispatch stage 2 (capacity, routes, shared pay, as_of).
usage: model.py BASE_URL SEED [couriers=8] [orders=120] [--capmax 4]
Plays a faithful courier-app world over HTTP and replays EVERY response against an independent model.
Exit 0 only when no violation was found.  Standard library only."""
import http.client, heapq, json, random, sys, urllib.parse, time

URL = None
VIOL = []
LAT = []


def call(method, path, body=None, token=None, key=None):
    u = urllib.parse.urlparse(URL)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=12)
    h = {}
    if token:
        h["Authorization"] = "Bearer " + token
    if key:
        h["Idempotency-Key"] = key
    data = json.dumps(body).encode() if body is not None else None
    if data:
        h["Content-Type"] = "application/json"
    t = time.time()
    try:
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        txt = r.read()
    finally:
        c.close()
    LAT.append(time.time() - t)
    return r.status, (json.loads(txt) if txt else None)


def bad(msg):
    if len(VIOL) < 40:
        print("VIOLATION", msg, flush=True)
    VIOL.append(msg)


TRAFFIC = [{"from": 0, "seconds_per_block": 20}]


def rate(t):
    r = TRAFFIC[0]["seconds_per_block"]
    for e in TRAFFIC:
        if e["from"] <= t:
            r = e["seconds_per_block"]
    return r


def dist(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def trav(a, b, t=0):
    return rate(t) * dist(a, b)


def run(seed, nc, no, capmax):
    rnd = random.Random(seed)
    rests = {f"r{i}": {"loc": (rnd.randrange(400), rnd.randrange(400)), "prep": rnd.choice([300, 600, 900])} for i in range(12)}
    # cluster restaurants and drop-offs so that batching is attractive
    cx, cy = rnd.randrange(100, 300), rnd.randrange(100, 300)
    for r in rests.values():
        r["loc"] = (min(399, max(0, cx + rnd.randrange(-40, 40))), min(399, max(0, cy + rnd.randrange(-40, 40))))
    cour = {}
    for i in range(nc):
        cour[f"c{i:02d}"] = {"cap": rnd.randint(1, capmax), "loc": (min(399, max(0, cx + rnd.randrange(-60, 60))), min(399, max(0, cy + rnd.randrange(-60, 60)))),
                             "route": [], "held": [], "on_way": False, "ver": 0, "delivered": 0}
    global TRAFFIC
    TRAFFIC = [{"from": 0, "seconds_per_block": rnd.choice([10, 20, 25])}]
    for k in range(rnd.randint(1, 3)):
        TRAFFIC.append({"from": TRAFFIC[-1]["from"] + rnd.randint(600, 4000), "seconds_per_block": rnd.choice([5, 12, 20, 32, 45, 120])})
    span = no * 32 + 6000
    for cid, c in cour.items():
        c["seed_loc"] = c["loc"]
        c["leave_at"] = 0
        c["shift"] = None
        if rnd.random() < 0.4:
            st = rnd.randrange(0, span // 4)
            c["shift"] = {"start": st, "end": rnd.randrange(int(span * 0.6), span + 30000)}
    fix = {"traffic": TRAFFIC, "restaurants": [{"restaurant_id": k, "location": {"x": v["loc"][0], "y": v["loc"][1]}, "prep_seconds": v["prep"]} for k, v in rests.items()],
           "couriers": [{"courier_id": k, "location": {"x": v["loc"][0], "y": v["loc"][1]}, "token": "t" + k, "capacity": v["cap"], **({"shift": v["shift"]} if v["shift"] else {})} for k, v in cour.items()],
           "customers": [{"customer_id": "u1", "token": "tu1"}], "ops_token": "tops"}
    s, b = call("POST", "/_test/reset", fix)
    assert s == 204, (s, b)
    for name, mut in [("traffic empty", lambda f: f.update(traffic=[])), ("traffic first from 5", lambda f: f.update(traffic=[{"from": 5, "seconds_per_block": 20}])),
                      ("traffic not rising", lambda f: f.update(traffic=[{"from": 0, "seconds_per_block": 20}, {"from": 0, "seconds_per_block": 30}])),
                      ("rate 4", lambda f: f.update(traffic=[{"from": 0, "seconds_per_block": 4}])), ("rate 121", lambda f: f.update(traffic=[{"from": 0, "seconds_per_block": 121}])),
                      ("shift start==end", lambda f: f["couriers"][0].update(shift={"start": 5, "end": 5})), ("shift neg", lambda f: f["couriers"][0].update(shift={"start": -1, "end": 5})),
                      ("shift extra", lambda f: f["couriers"][0].update(shift={"start": 1, "end": 5, "x": 1}))]:
        f2 = json.loads(json.dumps(fix)); mut(f2)
        s2, b2 = call("POST", "/_test/reset", f2)
        if s2 != 422:
            bad(f"reset invalid {name} -> {s2}")
    s, b = call("GET", "/couriers", token="tops")
    if s != 200 or len(b["couriers"]) != nc or [c.get("shift") for c in b["couriers"]] != [cour[x]["shift"] for x in sorted(cour)]:
        bad("state changed by an invalid reset or shift missing in the courier record")
    orders = {}   # oid -> model order
    pending = set()
    pay = {}
    ledger_expect = {}
    events = []   # (time, seq, kind, data)
    seq = [0]

    def push(t, kind, data):
        seq[0] += 1
        heapq.heappush(events, (t, seq[0], kind, data))
    t = 0
    for i in range(no):
        t += rnd.randrange(5, 60)
        push(t, "place", {"i": i})
    horizon = t + 20000
    tk = 0
    while tk <= horizon:
        push(tk, "tick", None)
        tk += 60
    kc = [0]

    def key():
        kc[0] += 1
        return f"m{seed}-{kc[0]}"

    def stop_loc(st):
        o = orders[st["order_id"]]
        return rests[o["rid"]]["loc"] if st["action"] == "pickup" else o["drop"]

    def need_stops(cid):
        c = cour[cid]
        out = []
        for oid in c["held"]:
            if not orders[oid]["picked"]:
                out.append((oid, "pickup"))
            out.append((oid, "dropoff"))
        return sorted(out)

    def valid_route(cid, stops):
        c = cour[cid]
        tup = [(s["order_id"], s["action"]) for s in stops]
        if sorted(tup) != need_stops(cid) or len(set(tup)) != len(tup):
            return False
        pos = {x: i for i, x in enumerate(tup)}
        for oid in c["held"]:
            if (oid, "pickup") in pos and pos[(oid, "pickup")] > pos[(oid, "dropoff")]:
                return False
        return True

    def schedule(cid, at):
        """courier left (or will leave) at `at` for first stop of its route: queue its report."""
        c = cour[cid]
        if not c["route"]:
            return
        st = c["route"][0]
        c["leave_at"] = at
        arrive = at + trav(c["loc"], stop_loc(st), at)
        if st["action"] == "pickup":
            arrive = max(arrive, orders[st["order_id"]]["ready"])
        c["ver"] += 1
        d = rnd.randint(20, 500) if rnd.random() < 0.18 else 0
        push(arrive + d, "report", {"cid": cid, "ver": c["ver"], "stop": dict(st), "at": arrive})

    def apply_resp(at, status, body, reporter=None, what="", req_at=None):
        """replay one 200/201 response against the model; returns nothing."""
        if status not in (200, 201):
            return
        ds, rs = body.get("dispatches"), body.get("routes")
        if not isinstance(ds, list) or not isinstance(rs, list):
            bad(f"{what}@{at}: dispatches/routes missing {sorted(body)}")
            return
        seen_o, touched = set(), set()
        pre_first = {cid: (dict(c["route"][0]) if c["route"] else None) for cid, c in cour.items()}
        was_on_way = {cid: c["on_way"] for cid, c in cour.items()}
        for d in ds:
            cid, oid = d["courier_id"], d["order_id"]
            if oid in seen_o:
                bad(f"{what}@{at}: order {oid} named twice")
            seen_o.add(oid)
            if oid not in pending:
                bad(f"{what}@{at}: dispatch of non-pending order {oid}")
                continue
            c = cour.get(cid)
            if c is None:
                bad(f"{what}@{at}: unknown courier {cid}")
                continue
            sh = c["shift"]
            if sh and not (sh["start"] <= at < sh["end"]) and not (req_at is not None and sh["start"] <= req_at < sh["end"]):
                bad(f"{what}@{at}: dispatch to {cid} off shift {sh}")
            if len(c["held"]) >= c["cap"]:
                bad(f"{what}@{at}: dispatch to {cid} at capacity {c['cap']} (holds {c['held']})")
            pending.discard(oid)
            c["held"].append(oid)
            o = orders[oid]
            o["courier"], o["dispatched_at"] = cid, at
            c["route"] = c["route"] + [{"order_id": oid, "action": "pickup"}, {"order_id": oid, "action": "dropoff"}]
            touched.add(cid)
        seen_c = set()
        for r in rs:
            cid, stops = r["courier_id"], r["stops"]
            if cid in seen_c:
                bad(f"{what}@{at}: two routes for {cid}")
            seen_c.add(cid)
            c = cour[cid]
            if not valid_route(cid, stops):
                bad(f"{what}@{at}: invalid route for {cid}: {stops} held={c['held']} need={need_stops(cid)}")
            own = reporter == cid
            if was_on_way[cid] and not own and pre_first[cid] is not None and stops and stops[0] != pre_first[cid]:
                bad(f"{what}@{at}: route for {cid} on its way does not start with its next stop {pre_first[cid]}: {stops[:2]}")
            c["route"] = [dict(x) for x in stops]
            touched.add(cid)
        # who is on its way / when it leaves
        for cid in set(touched) | ({reporter} if reporter else set()):
            c = cour[cid]
            first = c["route"][0] if c["route"] else None
            if first is None:
                c["on_way"] = False
                continue
            if reporter == cid or not was_on_way[cid]:
                c["on_way"] = True
                schedule(cid, at)
            elif first != pre_first[cid]:
                bad(f"{what}@{at}: {cid} on its way changed first stop {pre_first[cid]} -> {first}")
        # held-courier sanity: every courier with held orders has a route with a first stop
        for cid, c in cour.items():
            if c["held"] and not c["route"]:
                bad(f"{what}@{at}: {cid} holds {c['held']} with empty route")
        # §1.4: idle courier while accepted undispatched order past promised_by
        idle = [cid for cid, c in cour.items() if not c["held"] and (not c["shift"] or c["shift"]["start"] <= at < c["shift"]["end"])]
        for oid in pending:
            if idle and orders[oid]["promised"] <= at:
                bad(f"{what}@{at}: idle courier {idle[0]} while {oid} undispatched past promised_by {orders[oid]['promised']}")
                break
        # response's courier (report) shows the post-response state
        if reporter and "courier" in body:
            cr = body["courier"]
            c = cour[reporter]
            exp_route = c["route"]
            if cr.get("route") != exp_route or cr.get("order_ids") != c["held"]:
                bad(f"{what}@{at}: courier record after response differs: got route={cr.get('route')} ids={cr.get('order_ids')} want route={exp_route} ids={c['held']}")

    checked = [0]

    def check_couriers(at):
        s, b = call("GET", "/couriers", token="tops")
        if s != 200 or "couriers" not in b:
            bad(f"GET /couriers -> {s} {b}")
            return
        ids = [x["courier_id"] for x in b["couriers"]]
        if ids != sorted(cour):
            bad("GET /couriers ids/order differ")
        for x in b["couriers"]:
            c = cour[x["courier_id"]]
            st = "idle" if not c["route"] else ("to_pickup" if c["route"][0]["action"] == "pickup" else "to_dropoff")
            exp = {"courier_id": x["courier_id"], "status": st, "location": {"x": c["loc"][0], "y": c["loc"][1]},
                   "order_id": c["route"][0]["order_id"] if c["route"] else None, "delivered_count": c["delivered"],
                   "capacity": c["cap"], "order_ids": c["held"], "route": c["route"], "shift": c["shift"]}
            if x != exp:
                bad(f"@{at}: courier record {x['courier_id']} differs: got {x} want {exp}")
                break
        checked[0] += 1
        check_eta(at)

    def model_eta():
        res = {}
        for cid, c in cour.items():
            t, loc = c["leave_at"], c["loc"]
            for st in c["route"]:
                sl = stop_loc(st)
                arr = t + rate(t) * dist(loc, sl)
                if st["action"] == "pickup":
                    arr = max(arr, orders[st["order_id"]]["ready"])
                arr = max(arr, maxat)
                t, loc = arr, sl
                if st["action"] == "dropoff":
                    res[st["order_id"]] = t
        return res

    def check_eta(at):
        me = model_eta()
        for stt in ("dispatched", "picked_up", "placed", "delivered"):
            if stt == "delivered" and checked[0] % 5:
                continue
            after, n = None, 0
            while True:
                s, b = call("GET", f"/orders?status={stt}&limit=200" + (f"&after={after}" if after else ""), token="tops")
                if s != 200:
                    bad(f"GET /orders?status={stt} -> {s}"); return
                for o in b["orders"]:
                    want = me.get(o["order_id"]) if stt in ("dispatched", "picked_up") else None
                    if o.get("eta", "MISSING") != want:
                        bad(f"@{at}: eta of {o['order_id']} ({stt}) is {o.get('eta','MISSING')!r}, model {want!r} (max_at {maxat})")
                        return
                    n += 1
                if not b["has_more"] or n > 400:
                    break
                after = b["orders"][-1]["order_id"]

    nlate = [0]
    maxat = 0
    nplaced = 0
    while events:
        at, _, kind, data = heapq.heappop(events)
        if kind == "tick":
            if not pending and nplaced >= no and not any(c["held"] for c in cour.values()):
                break
            s, b = call("POST", "/ticks", {"at": at}, "tops", key())
            if s != 200:
                bad(f"tick@{at} -> {s} {b}"); continue
            maxat = max(maxat, at)
            apply_resp(at, s, b, None, "tick")
        elif kind == "place":
            nplaced += 1
            rid = rnd.choice(sorted(rests))
            rl = rests[rid]["loc"]
            drop = (min(399, max(0, rl[0] + rnd.randrange(-50, 50))), min(399, max(0, rl[1] + rnd.randrange(-50, 50))))
            price = rnd.randrange(1000, 12000)
            body = {"restaurant_id": rid, "dropoff": {"x": drop[0], "y": drop[1]}, "price": price, "at": at}
            sched = None
            if rnd.random() < 0.2:
                sched = at + rests[rid]["prep"] + rnd.randrange(0, 3000)
                body["scheduled_for"] = sched
            if rnd.random() < 0.05:
                s0, b0 = call("POST", "/orders", dict(body, scheduled_for=at + rests[rid]["prep"] - 1), "tu1", key())
                if s0 != 422:
                    bad(f"scheduled_for below at+prep -> {s0} {b0}")
            s, b = call("POST", "/orders", body, "tu1", key())
            if s == 409:
                continue
            maxat = max(maxat, at)
            if s != 201:
                bad(f"place@{at} -> {s} {b}"); continue
            o = b["order"]
            ready = sched if sched is not None else at + rests[rid]["prep"]
            if o["ready_at"] != ready or o["promised_by"] != ready + trav(rl, drop, ready) + 900 or o.get("scheduled_for", "MISSING") != sched:
                bad(f"order times wrong {o} (ready {ready} scheduled {sched})")
            orders[o["order_id"]] = {"rid": rid, "drop": drop, "price": price, "placed": at, "ready": ready, "promised": o["promised_by"],
                                     "picked": False, "courier": None, "dispatched_at": None, "picked_at": None, "delivered_at": None, "sched": sched}
            pending.add(o["order_id"])
            apply_resp(at, s, b, None, "order")
            disp_here = [d for d in b["dispatches"] if d["order_id"] == o["order_id"]]
            exp_status = "dispatched" if disp_here else "placed"
            if o["status"] != exp_status:
                bad(f"order status in 201 {o['status']} want {exp_status}")
        elif kind == "report":
            cid, st = data["cid"], data["stop"]
            c = cour[cid]
            if data["ver"] != c["ver"] or not c["route"] or c["route"][0] != st:
                continue   # superseded by a reorder before the courier left
            oid = st["order_id"]
            ev = "picked_up" if st["action"] == "pickup" else "delivered"
            # shared-pay leg: location -> this stop, orders on board at departure
            onboard = [x for x in c["held"] if orders[x]["picked"]]
            blocks = abs(c["loc"][0] - stop_loc(st)[0]) + abs(c["loc"][1] - stop_loc(st)[1])
            body_at = data["at"]
            late = body_at < maxat
            s, b = call("POST", f"/couriers/{cid}/reports", {"event": ev, "order_id": oid, "at": body_at}, "t" + cid, key())
            if s != 200:
                bad(f"report {cid} {ev} {oid}@{body_at} (max_at {maxat}) -> {s} {b}"); continue
            nlate[0] += 1 if late else 0
            maxat = max(maxat, body_at)
            for x in onboard:
                pay[x] = pay.get(x, 0) + (10 * blocks) // len(onboard)
            c["loc"] = stop_loc(st)
            c["route"] = c["route"][1:]
            c["on_way"] = False
            o = orders[oid]
            if ev == "picked_up":
                o["picked"], o["picked_at"] = True, body_at
            else:
                o["delivered_at"] = body_at
                c["held"].remove(oid)
                c["delivered"] += 1
                rest_share = o["price"] * 70 // 100
                ledger_expect[oid] = (cid, rest_share, min(600 + pay.get(oid, 0), o["price"] - rest_share))
            apply_resp(maxat, s, b, cid, "report", req_at=body_at)
        if kind in ("report", "place") and checked[0] < 400 and rnd.random() < 0.15:
            check_couriers(at)
    check_couriers(maxat)
    # end-of-day: orders, ledger, summary
    for oid, o in orders.items():
        s, b = call("GET", f"/orders/{oid}", token="tops")
        exp_status = "delivered" if o["delivered_at"] is not None else ("picked_up" if o["picked"] else ("dispatched" if o["courier"] else "placed"))
        if s == 200 and (b.get("eta", "MISSING") is not None and exp_status in ("placed", "delivered") or b.get("scheduled_for", "MISSING") != o["sched"]):
            bad(f"order {oid} eta/scheduled_for: got eta={b.get('eta','MISSING')!r} scheduled_for={b.get('scheduled_for','MISSING')!r} want sched {o['sched']}")
        if s != 200 or b["status"] != exp_status or b["courier_id"] != o["courier"] or b["delivered_at"] != o["delivered_at"] \
                or b["picked_up_at"] != o["picked_at"] or b["dispatched_at"] != o["dispatched_at"]:
            bad(f"order {oid} differs: got {b} model {o}")
            break
    s, L = call("GET", "/ledger?limit=200", token="tops")
    ents = []
    after = None
    while True:
        s, L = call("GET", "/ledger?limit=200" + (f"&after={after}" if after else ""), token="tops")
        ents += L["entries"]
        if not L["has_more"]:
            break
        after = L["entries"][-1]["order_id"]
    got = {e["order_id"]: e for e in ents}
    if set(got) != set(ledger_expect):
        bad(f"ledger orders differ: missing {set(ledger_expect) - set(got)} extra {set(got) - set(ledger_expect)}")
    for oid, (cid, rs, cp) in ledger_expect.items():
        e = got.get(oid)
        if e and (e["courier_id"] != cid or e["restaurant"] != rs or e["courier"] != cp or e["restaurant"] + e["courier"] + e["platform"] != e["price"]):
            bad(f"ledger {oid}: got {e} want courier {cid} rest {rs} courier {cp}")
            break
    # as_of
    def value_at(t):
        v = acc = dl = rt = ct = pt = 0
        for oid, o in orders.items():
            if o["placed"] > t:
                continue
            acc += 1
            if o["delivered_at"] is not None and o["delivered_at"] <= t:
                dl += 1
                late = o["delivered_at"] - o["promised"]
                p = o["price"]
                v += p if late <= 0 else (p * (1800 - late) // 1800 if late <= 1800 else -(p // 2))
                e = got[oid]
                rt += e["restaurant"]; ct += e["courier"]; pt += e["platform"]
            elif t > o["promised"] + 1800:
                v -= o["price"] // 2
        return {"at": t, "accepted": acc, "delivered": dl, "value": v, "restaurant_total": rt, "courier_total": ct, "platform_total": pt}
    s, S = call("GET", "/summary", token="tops")
    if S != value_at(S["at"]):
        bad(f"summary differs: got {S} want {value_at(S['at'])}")
    ts = sorted({rnd.randrange(0, maxat + 1) for _ in range(12)} | {0, maxat})
    for t in ts:
        s, S = call("GET", f"/summary?as_of={t}", token="tops")
        if s != 200 or S != value_at(t):
            bad(f"summary as_of={t}: got {S} want {value_at(t)}")
            break
    sample = rnd.sample(sorted(orders), min(25, len(orders)))
    for oid in sample:
        o = orders[oid]
        for t in [o["placed"] - 1, o["placed"], o["ready"], maxat] + [x for x in (o["dispatched_at"], o["picked_at"], o["delivered_at"]) if x is not None] + [rnd.randrange(0, maxat + 1)]:
            if t < 0 or t > maxat:
                continue
            s, b = call("GET", f"/orders/{oid}?as_of={t}", token="tops")
            if o["placed"] > t:
                if s != 404:
                    bad(f"order {oid} as_of={t} before placed -> {s}")
                continue
            d = o["dispatched_at"] if o["dispatched_at"] is not None and o["dispatched_at"] <= t else None
            p = o["picked_at"] if o["picked_at"] is not None and o["picked_at"] <= t else None
            dv = o["delivered_at"] if o["delivered_at"] is not None and o["delivered_at"] <= t else None
            st = "delivered" if dv is not None else "picked_up" if p is not None else "dispatched" if d is not None else "placed"
            if s == 200 and b.get("eta", "MISSING") is not None:
                bad(f"order {oid} as_of={t} eta {b.get('eta','MISSING')!r}, must be null in a read of the past")
            if s != 200 or (b["dispatched_at"], b["picked_up_at"], b["delivered_at"], b["status"], b["courier_id"]) != (d, p, dv, st, o["courier"] if d is not None else None):
                bad(f"order {oid} as_of={t}: got {b} want d={d} p={p} dv={dv} st={st}")
    for q in ["-1", str(maxat + 1), "x", "1.5", ""]:
        s, b = call("GET", f"/summary?as_of={q}", token="tops")
        if s != 422:
            bad(f"summary as_of={q!r} -> {s}")
    if orders:
        oid0 = next(iter(orders))
        s, b = call("GET", f"/orders/{oid0}?as_of={maxat + 1}", token="tops")
        if s != 422:
            bad(f"order as_of past max -> {s}")
        s, b = call("GET", f"/orders/nope?as_of=x", token="tops")
        if s != 404:
            bad(f"unknown order with bad as_of -> {s} (id is checked first)")
    n_del = sum(1 for o in orders.values() if o["delivered_at"] is not None)
    multi = sum(1 for c in cour.values() if c["cap"] > 1)
    print(f"seed={seed} couriers={nc} (cap>1: {multi}) orders accepted={len(orders)} delivered={n_del} model_checks={checked[0]} "
          f"late_reports={nlate[0]} requests={len(LAT)} max_latency={max(LAT):.3f}s violations={len(VIOL)}")


if __name__ == "__main__":
    URL = sys.argv[1]
    seed = int(sys.argv[2])
    nc = int(sys.argv[3]) if len(sys.argv) > 3 else 8
    no = int(sys.argv[4]) if len(sys.argv) > 4 else 120
    run(seed, nc, no, 4)
    sys.exit(1 if VIOL else 0)
