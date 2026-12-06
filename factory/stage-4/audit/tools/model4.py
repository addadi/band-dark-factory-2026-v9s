#!/usr/bin/env python3
"""Auditor replay model for dispatch stage 4 (stage 3 + cancellations, offline, undo, two-restaurant orders).
usage: model4.py BASE_URL SEED [couriers=8] [orders=120]   env M4_CANCEL/M4_OFF/M4_UNDO/M4_TWO=0 disable a feature (regression vs stage 3)
Plays a faithful courier-app world over HTTP and replays EVERY response against an independent model.
Exit 0 only when no violation was found.  Standard library only."""
import http.client, heapq, json, os, random, sys, urllib.parse, time
F_CANCEL, F_OFF, F_UNDO, F_TWO = [os.environ.get(k, '1') != '0' for k in ('M4_CANCEL', 'M4_OFF', 'M4_UNDO', 'M4_TWO')]

URL = None
V3 = os.environ.get("M4_V3") == "1"   # run against the accepted stage-3 service: fill the stage-4 keys with their defaults


def _patch(x):
    if isinstance(x, dict):
        if "route" in x and "capacity" in x:
            x.setdefault("offline", False)
        if "order_id" in x and "promised_by" in x:
            x.setdefault("cancelled_at", None); x.setdefault("second_restaurant_id", None); x.setdefault("second_ready_at", None); x.setdefault("second_picked_up_at", None)
        if "restaurant" in x and "platform" in x and "price" in x:
            x.setdefault("second_restaurant_id", None); x.setdefault("second_restaurant", 0)
        if "accepted" in x and "platform_total" in x:
            x.setdefault("cancelled", 0)
        for v in x.values():
            _patch(v)
    elif isinstance(x, list):
        for v in x:
            _patch(v)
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
    out = json.loads(txt) if txt else None
    if V3 and r.status in (200, 201) and out is not None:
        _patch(out)
    return r.status, out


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
    cx, cy = rnd.randrange(100, 300), rnd.randrange(100, 300)
    for r in rests.values():
        r["loc"] = (min(399, max(0, cx + rnd.randrange(-40, 40))), min(399, max(0, cy + rnd.randrange(-40, 40))))
    cour = {}
    for i in range(nc):
        cour[f"c{i:02d}"] = {"cap": rnd.randint(1, capmax), "loc": (min(399, max(0, cx + rnd.randrange(-60, 60))), min(399, max(0, cy + rnd.randrange(-60, 60)))),
                             "route": [], "held": [], "on_way": False, "ver": 0, "delivered": 0, "offline": False, "must": None, "undo": None}
    global TRAFFIC
    TRAFFIC = [{"from": 0, "seconds_per_block": rnd.choice([10, 20, 25])}]
    for k in range(rnd.randint(1, 3)):
        TRAFFIC.append({"from": TRAFFIC[-1]["from"] + rnd.randint(600, 4000), "seconds_per_block": rnd.choice([5, 12, 20, 32, 45, 120])})
    span = no * 32 + 6000
    for cid, c in cour.items():
        c["leave_at"] = 0
        c["shift"] = None
        if rnd.random() < 0.4:
            st = rnd.randrange(0, span // 4)
            c["shift"] = {"start": st, "end": rnd.randrange(int(span * 0.6), span + 30000)}
    fix = {"traffic": TRAFFIC, "restaurants": [{"restaurant_id": k, "location": {"x": v["loc"][0], "y": v["loc"][1]}, "prep_seconds": v["prep"]} for k, v in rests.items()],
           "couriers": [{"courier_id": k, "location": {"x": v["loc"][0], "y": v["loc"][1]}, "token": "t" + k, "capacity": v["cap"], **({"shift": v["shift"]} if v["shift"] else {})} for k, v in cour.items()],
           "customers": [{"customer_id": "u1", "token": "tu1"}, {"customer_id": "u2", "token": "tu2"}], "ops_token": "tops"}
    s, b = call("POST", "/_test/reset", fix)
    assert s == 204, (s, b)
    orders = {}
    pending = set()
    pay = {}
    ledger_expect = {}
    events = []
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
        if st["action"] == "pickup":
            return rests[o["rid"]]["loc"]
        if st["action"] == "second_pickup":
            return rests[o["srid"]]["loc"]
        return o["drop"]

    def stop_ready(st):
        o = orders[st["order_id"]]
        return o["ready"] if st["action"] == "pickup" else o["sready"] if st["action"] == "second_pickup" else 0

    def need_stops(cid):
        c = cour[cid]
        out = []
        for oid in c["held"]:
            o = orders[oid]
            if not o["pk1"]:
                out.append((oid, "pickup"))
            if o["srid"] and not o["pk2"]:
                out.append((oid, "second_pickup"))
            out.append((oid, "dropoff"))
        return sorted(out)

    def valid_route(cid, stops):
        tup = [(s["order_id"], s["action"]) for s in stops]
        if sorted(tup) != need_stops(cid) or len(set(tup)) != len(tup):
            return False
        pos = {x: i for i, x in enumerate(tup)}
        for oid in cour[cid]["held"]:
            for a in ("pickup", "second_pickup"):
                if (oid, a) in pos and pos[(oid, a)] > pos[(oid, "dropoff")]:
                    return False
        return True

    def onboard_of(c):
        return [x for x in c["held"] if orders[x]["pk1"] or orders[x]["pk2"]]

    def schedule(cid, at):
        c = cour[cid]
        if not c["route"]:
            return
        st = c["route"][0]
        c["leave_at"] = at
        arrive = at + trav(c["loc"], stop_loc(st), at)
        if st["action"] != "dropoff":
            arrive = max(arrive, stop_ready(st))
        c["ver"] += 1
        d = rnd.randint(20, 500) if rnd.random() < 0.18 else 0
        push(arrive + d, "report", {"cid": cid, "ver": c["ver"], "stop": dict(st), "at": arrive})

    def back_to_placed(cid, oid):
        c = cour[cid]
        o = orders[oid]
        if oid in c["held"]:
            c["held"].remove(oid)
        c["route"] = [x for x in c["route"] if x["order_id"] != oid]
        o["courier"], o["dispatched_at"] = None, None
        o["rewound"] = True
        pending.add(oid)

    def apply_resp(at, status, body, reporter=None, what="", req_at=None):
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
                bad(f"{what}@{at}: dispatch of non-placed order {oid} (cancelled={orders.get(oid, {}).get('cancelled_at')})")
                continue
            c = cour.get(cid)
            if c is None:
                bad(f"{what}@{at}: unknown courier {cid}")
                continue
            if c["offline"]:
                bad(f"{what}@{at}: dispatch to offline courier {cid}")
            sh = c["shift"]
            if sh and not (sh["start"] <= at < sh["end"]) and not (req_at is not None and sh["start"] <= req_at < sh["end"]):
                bad(f"{what}@{at}: dispatch to {cid} off shift {sh}")
            if len(c["held"]) >= c["cap"]:
                bad(f"{what}@{at}: dispatch to {cid} at capacity {c['cap']} (holds {c['held']})")
            pending.discard(oid)
            c["held"].append(oid)
            o = orders[oid]
            o["courier"], o["dispatched_at"] = cid, at
            new = [{"order_id": oid, "action": "pickup"}]
            if o["srid"]:
                new.append({"order_id": oid, "action": "second_pickup"})
            new.append({"order_id": oid, "action": "dropoff"})
            c["route"] = c["route"] + new
            if c["undo"] is not None:
                c["undo"]["since"].append(oid)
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
            if c["must"] and (not stops or stops[0] != c["must"]):
                bad(f"{what}@{at}: route for {cid} does not start with the taken-back stop {c['must']}: {stops[:2]}")
            c["route"] = [dict(x) for x in stops]
            touched.add(cid)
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
        for cid, c in cour.items():
            if c["held"] and not c["route"]:
                bad(f"{what}@{at}: {cid} holds {c['held']} with empty route")
            if c["must"] and c["route"] and c["route"][0] != c["must"]:
                bad(f"{what}@{at}: {cid} route does not start with the taken-back stop {c['must']}: {c['route'][:2]}")
        idle = [cid for cid, c in cour.items() if not c["held"] and not c["offline"] and (not c["shift"] or c["shift"]["start"] <= at < c["shift"]["end"])]
        for oid in pending:
            if idle and orders[oid]["promised"] <= at:
                bad(f"{what}@{at}: idle courier {idle[0]} while {oid} undispatched past promised_by {orders[oid]['promised']}")
                break
        if reporter and "courier" in body:
            cr = body["courier"]
            c = cour[reporter]
            if cr.get("route") != c["route"] or cr.get("order_ids") != c["held"] or cr.get("offline") != c["offline"]:
                bad(f"{what}@{at}: courier record after response differs: got route={cr.get('route')} ids={cr.get('order_ids')} off={cr.get('offline')} want route={c['route']} ids={c['held']} off={c['offline']}")

    checked = [0]

    def exp_status(o):
        if o["cancelled_at"] is not None:
            return "cancelled"
        if o["delivered_at"] is not None:
            return "delivered"
        if o["pk1"] and (o["pk2"] or not o["srid"]):
            return "picked_up"
        return "dispatched" if o["courier"] else "placed"

    def check_couriers(at):
        s, b = call("GET", "/couriers", token="tops")
        if s != 200 or "couriers" not in b:
            bad(f"GET /couriers -> {s} {b}")
            return
        if [x["courier_id"] for x in b["couriers"]] != sorted(cour):
            bad("GET /couriers ids/order differ")
        for x in b["couriers"]:
            c = cour[x["courier_id"]]
            st = "idle" if not c["route"] else ("to_dropoff" if c["route"][0]["action"] == "dropoff" else "to_pickup")
            exp = {"courier_id": x["courier_id"], "status": st, "location": {"x": c["loc"][0], "y": c["loc"][1]},
                   "order_id": c["route"][0]["order_id"] if c["route"] else None, "delivered_count": c["delivered"],
                   "capacity": c["cap"], "order_ids": c["held"], "route": c["route"], "shift": c["shift"], "offline": c["offline"]}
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
                if st["action"] != "dropoff":
                    arr = max(arr, stop_ready(st))
                arr = max(arr, maxat)
                t, loc = arr, sl
                if st["action"] == "dropoff":
                    res[st["order_id"]] = t
        return res

    def check_eta(at):
        me = model_eta()
        for stt in ("dispatched", "picked_up", "placed", "delivered", "cancelled"):
            if (stt in ("delivered", "cancelled") and checked[0] % 5) or (V3 and stt == "cancelled"):
                continue
            after, n = None, 0
            while True:
                s, b = call("GET", f"/orders?status={stt}&limit=200" + (f"&after={after}" if after else ""), token="tops")
                if s != 200:
                    bad(f"GET /orders?status={stt} -> {s} {b}"); return
                for o in b["orders"]:
                    want = me.get(o["order_id"]) if stt in ("dispatched", "picked_up") else None
                    if o.get("eta", "MISSING") != want:
                        bad(f"@{at}: eta of {o['order_id']} ({stt}) is {o.get('eta','MISSING')!r}, model {want!r} (max_at {maxat})")
                        return
                    if o["status"] != stt:
                        bad(f"@{at}: order {o['order_id']} listed under {stt} has status {o['status']}"); return
                    n += 1
                if not b["has_more"] or n > 400:
                    break
                after = b["orders"][-1]["order_id"]

    nlate = [0]
    nev = {"cancel": 0, "too_late": 0, "offline": 0, "undo": 0, "two": 0, "second_pu": 0}
    maxat = 0
    nplaced = 0

    def do_offline(cid, at):
        """send an offline report for cid at the highest accepted at; replay."""
        nonlocal maxat
        c = cour[cid]
        at = maxat
        s, b = call("POST", f"/couriers/{cid}/reports", {"event": "offline", "at": at}, "t" + cid, key())
        if s != 200:
            bad(f"offline {cid}@{at} -> {s} {b}"); return
        nev["offline"] += 1
        c["offline"] = True
        c["undo"] = None
        c["must"] = None
        for oid in list(c["held"]):
            o = orders[oid]
            if not o["pk1"] and not o["pk2"]:
                back_to_placed(cid, oid)
        c["on_way"] = False
        c["ver"] += 1
        apply_resp(at, s, b, cid, "offline")
        # refusals: second offline, offline with order_id, late offline
        s2, b2 = call("POST", f"/couriers/{cid}/reports", {"event": "offline", "at": at}, "t" + cid, key())
        if (s2, (b2 or {}).get("error", {}).get("code")) != (409, "wrong_state"):
            bad(f"second offline {cid} -> {s2} {b2}")
        s2, b2 = call("POST", f"/couriers/{cid}/reports", {"event": "offline", "order_id": "x", "at": at}, "t" + cid, key())
        if s2 != 422:
            bad(f"offline with order_id -> {s2} {b2}")
        if at > 0:
            s2, b2 = call("POST", f"/couriers/{cid}/reports", {"event": "offline", "at": at - 1}, "t" + cid, key())
            if (s2, (b2 or {}).get("error", {}).get("code")) != (409, "stale_time"):
                bad(f"late offline -> {s2} {b2}")
        s2, b2 = call("POST", f"/couriers/{cid}/reports", {"event": "undo", "order_id": "x", "at": at}, "t" + cid, key())
        if (s2, (b2 or {}).get("error", {}).get("code")) != (409, "wrong_state"):
            bad(f"undo after offline -> {s2} {b2}")

    def do_undo(cid):
        nonlocal maxat
        c = cour[cid]
        u = c["undo"]
        at = maxat
        oid = u["oid"]
        s, b = call("POST", f"/couriers/{cid}/reports", {"event": "undo", "order_id": oid, "at": at}, "t" + cid, key())
        if s != 200:
            bad(f"undo {cid} {u['event']} {oid}@{at} -> {s} {b}"); return
        nev["undo"] += 1
        o = orders[oid]
        o["rewound"] = True
        st = u["stop"]
        if u["event"] == "delivered":
            o["delivered_at"] = None
            c["held"].insert(u["held_idx"], oid)
            c["delivered"] -= 1
            ledger_expect.pop(oid, None)
        elif u["event"] == "picked_up":
            o["pk1"], o["picked_at"] = False, None
        else:
            o["pk2"], o["p2_at"] = False, None
        for x, v in u["pay"].items():
            pay[x] = pay.get(x, 0) - v
        c["loc"] = u["pre_loc"]
        for x in u["since"]:
            back_to_placed(cid, x)
        c["route"] = [dict(st)] + c["route"]
        c["must"] = dict(st)
        c["undo"] = None
        c["on_way"] = False
        c["ver"] += 1
        apply_resp(at, s, b, cid, "undo")
        # undo again: last report is an undo now
        s2, b2 = call("POST", f"/couriers/{cid}/reports", {"event": "undo", "order_id": oid, "at": at}, "t" + cid, key())
        if (s2, (b2 or {}).get("error", {}).get("code")) != (409, "wrong_state"):
            bad(f"undo after undo -> {s2} {b2}")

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
            if F_OFF and rnd.random() < 0.004:
                cands = [cid for cid, c in cour.items() if not c["offline"] and not c["held"]]
                if cands:
                    do_offline(rnd.choice(cands), at)
        elif kind == "place":
            nplaced += 1
            rid = rnd.choice(sorted(rests))
            rl = rests[rid]["loc"]
            drop = (min(399, max(0, rl[0] + rnd.randrange(-50, 50))), min(399, max(0, rl[1] + rnd.randrange(-50, 50))))
            price = rnd.randrange(1000, 12000)
            body = {"restaurant_id": rid, "dropoff": {"x": drop[0], "y": drop[1]}, "price": price, "at": at}
            sched = None
            srid = None
            if F_TWO and rnd.random() < 0.3:
                srid = rnd.choice([x for x in sorted(rests) if x != rid])
                body["second_restaurant_id"] = srid
            if rnd.random() < 0.2:
                sched = at + rests[rid]["prep"] + rnd.randrange(0, 3000)
                body["scheduled_for"] = sched
            if rnd.random() < 0.05:
                s0, b0 = call("POST", "/orders", dict(body, scheduled_for=at + rests[rid]["prep"] - 1), "tu1", key())
                if s0 != 422:
                    bad(f"scheduled_for below at+prep -> {s0} {b0}")
            if F_TWO and rnd.random() < 0.05:
                for bad_s in (rid, "nope"):
                    s0, b0 = call("POST", "/orders", dict(body, second_restaurant_id=bad_s), "tu1", key())
                    if s0 != 422:
                        bad(f"second_restaurant_id {bad_s!r} -> {s0} {b0}")
            s, b = call("POST", "/orders", body, "tu1", key())
            if s == 409:
                continue
            maxat = max(maxat, at)
            if s != 201:
                bad(f"place@{at} -> {s} {b}"); continue
            o = b["order"]
            ready = sched if sched is not None else at + rests[rid]["prep"]
            sready = (sched if sched is not None else at + rests[srid]["prep"]) if srid else None
            rm = max(ready, sready) if srid else ready
            if srid:
                nev["two"] += 1
                promised = rm + trav(rl, rests[srid]["loc"], rm) + trav(rests[srid]["loc"], drop, rm) + 900
            else:
                promised = ready + trav(rl, drop, ready) + 900
            if o["ready_at"] != ready or o["promised_by"] != promised or o.get("scheduled_for", "MISSING") != sched or o.get("second_restaurant_id", "MISSING") != srid \
                    or o.get("second_ready_at", "MISSING") != sready or o.get("second_picked_up_at", "MISSING") is not None or o.get("cancelled_at", "MISSING") is not None:
                bad(f"order fields wrong {o} (ready {ready} promised {promised} sched {sched} second {srid} {sready})")
            orders[o["order_id"]] = {"rid": rid, "srid": srid, "drop": drop, "price": price, "placed": at, "ready": ready, "sready": sready, "promised": o["promised_by"],
                                     "pk1": False, "pk2": False, "courier": None, "dispatched_at": None, "picked_at": None, "p2_at": None, "delivered_at": None,
                                     "sched": sched, "cancelled_at": None, "rewound": False}
            pending.add(o["order_id"])
            apply_resp(at, s, b, None, "order")
            disp_here = [d for d in b["dispatches"] if d["order_id"] == o["order_id"]]
            es = "dispatched" if disp_here else "placed"
            if o["status"] != es:
                bad(f"order status in 201 {o['status']} want {es}")
            if F_CANCEL and rnd.random() < 0.08:
                push(at + rnd.randrange(1, 600), "cancel", {"oid": o["order_id"]})
        elif kind == "cancel":
            oid = data["oid"]
            o = orders[oid]
            at = max(at, maxat)
            k = key()
            s, b = call("POST", f"/orders/{oid}/cancel", {"at": at}, "tu1", k)
            if oid in pending:
                if s != 200:
                    bad(f"cancel placed {oid}@{at} -> {s} {b}"); continue
                maxat = max(maxat, at)
                nev["cancel"] += 1
                pending.discard(oid)
                o["cancelled_at"] = at
                ord_ = b.get("order", {})
                if ord_.get("status") != "cancelled" or ord_.get("cancelled_at") != at or ord_.get("courier_id") is not None or ord_.get("eta") is not None:
                    bad(f"cancel response order wrong {ord_}")
                apply_resp(at, s, b, None, "cancel")
                s2, b2 = call("POST", f"/orders/{oid}/cancel", {"at": at}, "tu1", k)
                if (s2, b2) != (s, b):
                    bad(f"cancel repeat differs: {s2} {b2} vs {s} {b}")
                s2, b2 = call("POST", f"/orders/{oid}/cancel", {"at": at}, "tu1", key())
                if (s2, (b2 or {}).get("error", {}).get("code")) != (409, "too_late"):
                    bad(f"cancel of cancelled -> {s2} {b2}")
            else:
                nev["too_late"] += 1
                if (s, (b or {}).get("error", {}).get("code")) != (409, "too_late"):
                    bad(f"cancel of {exp_status(o)} order {oid} -> {s} {b}")
            s3, b3 = call("POST", f"/orders/{oid}/cancel", {"at": at}, "tu2", key())
            if s3 != 404:
                bad(f"cancel of another customer's order -> {s3} {b3}")
        elif kind == "report":
            cid, st = data["cid"], data["stop"]
            c = cour[cid]
            if data["ver"] != c["ver"] or not c["route"] or c["route"][0] != st:
                continue
            oid = st["order_id"]
            act = st["action"]
            ev = {"pickup": "picked_up", "second_pickup": "second_picked_up", "dropoff": "delivered"}[act]
            onboard = onboard_of(c)
            sl = stop_loc(st)
            blocks = abs(c["loc"][0] - sl[0]) + abs(c["loc"][1] - sl[1])
            body_at = data["at"]
            late = body_at < maxat
            pre_loc, pre_leave = c["loc"], c["leave_at"]
            o = orders[oid]
            held_idx = c["held"].index(oid)
            s, b = call("POST", f"/couriers/{cid}/reports", {"event": ev, "order_id": oid, "at": body_at}, "t" + cid, key())
            if s != 200:
                bad(f"report {cid} {ev} {oid}@{body_at} (max_at {maxat}) -> {s} {b}"); continue
            nev["second_pu"] += 1 if ev == "second_picked_up" else 0
            nlate[0] += 1 if late else 0
            maxat = max(maxat, body_at)
            padd = {}
            for x in onboard:
                sh = (10 * blocks) // len(onboard)
                pay[x] = pay.get(x, 0) + sh
                padd[x] = sh
            c["loc"] = sl
            c["route"] = c["route"][1:]
            c["on_way"] = False
            if c["must"] == st:
                c["must"] = None
            if ev == "picked_up":
                o["pk1"], o["picked_at"] = True, body_at
            elif ev == "second_picked_up":
                o["pk2"], o["p2_at"] = True, body_at
            else:
                o["delivered_at"] = body_at
                c["held"].remove(oid)
                c["delivered"] += 1
                rt = o["price"] * 70 // 100
                sec = rt // 2 if o["srid"] else 0
                ledger_expect[oid] = (cid, rt - sec, min(600 + pay.get(oid, 0), o["price"] - rt), o["srid"], sec)
            c["undo"] = {"event": ev, "oid": oid, "stop": dict(st), "pre_loc": pre_loc, "pre_leave": pre_leave, "pay": padd, "held_idx": held_idx, "since": []}
            apply_resp(maxat, s, b, cid, "report", req_at=body_at)
            roll = rnd.random()
            if F_UNDO and roll < 0.05:
                do_undo(cid)
            elif F_OFF and roll < 0.08 and not c["offline"]:
                do_offline(cid, maxat)
            elif F_UNDO and roll < 0.12 and c["undo"] is not None:
                # refusal probes: wrong order id (wrong_order), at below the highest (stale_time)
                s2, b2 = call("POST", f"/couriers/{cid}/reports", {"event": "undo", "order_id": "no-such", "at": maxat}, "t" + cid, key())
                if (s2, (b2 or {}).get("error", {}).get("code")) != (409, "wrong_order"):
                    bad(f"undo wrong order -> {s2} {b2}")
                if maxat > 0:
                    s2, b2 = call("POST", f"/couriers/{cid}/reports", {"event": "undo", "order_id": oid, "at": maxat - 1}, "t" + cid, key())
                    if (s2, (b2 or {}).get("error", {}).get("code")) != (409, "stale_time"):
                        bad(f"late undo -> {s2} {b2}")
        if kind in ("report", "place", "cancel") and checked[0] < 400 and rnd.random() < 0.15:
            check_couriers(at)
    check_couriers(maxat)
    # end of day
    for oid, o in orders.items():
        s, b = call("GET", f"/orders/{oid}", token="tops")
        es = exp_status(o)
        if s != 200 or b["status"] != es or b["courier_id"] != (o["courier"] if es not in ("cancelled",) else None) or b["delivered_at"] != o["delivered_at"] \
                or b["picked_up_at"] != o["picked_at"] or b["dispatched_at"] != (o["dispatched_at"] if es != "cancelled" else None) \
                or b.get("second_picked_up_at", "MISSING") != o["p2_at"] or b.get("cancelled_at", "MISSING") != o["cancelled_at"] \
                or b.get("second_restaurant_id", "MISSING") != o["srid"] or b.get("second_ready_at", "MISSING") != o["sready"] or b.get("scheduled_for", "MISSING") != o["sched"] \
                or (es in ("placed", "delivered", "cancelled") and b.get("eta", "MISSING") is not None):
            bad(f"order {oid} differs: got {b} model {o}")
            break
    ents, after = [], None
    while True:
        s, L = call("GET", "/ledger?limit=200" + (f"&after={after}" if after else ""), token="tops")
        ents += L["entries"]
        if not L["has_more"]:
            break
        after = L["entries"][-1]["order_id"]
    got = {e["order_id"]: e for e in ents}
    if set(got) != set(ledger_expect):
        bad(f"ledger orders differ: missing {set(ledger_expect) - set(got)} extra {set(got) - set(ledger_expect)}")
    for oid, (cid, rs, cp, srid, sec) in ledger_expect.items():
        e = got.get(oid)
        if e and (e["courier_id"] != cid or e["restaurant"] != rs or e["courier"] != cp or e.get("second_restaurant_id", "MISSING") != srid or e.get("second_restaurant", "MISSING") != sec
                  or e["restaurant"] + e["second_restaurant"] + e["courier"] + e["platform"] != e["price"]):
            bad(f"ledger {oid}: got {e} want courier {cid} rest {rs} courier {cp} second {srid} {sec}")
            break
    def value_at(t):
        v = acc = dl = rt = ct = pt = cn = 0
        for oid, o in orders.items():
            if o["placed"] > t:
                continue
            acc += 1
            if o["cancelled_at"] is not None and o["cancelled_at"] <= t:
                cn += 1
                continue
            if o["delivered_at"] is not None and o["delivered_at"] <= t:
                dl += 1
                late = o["delivered_at"] - o["promised"]
                p = o["price"]
                v += p if late <= 0 else (p * (1800 - late) // 1800 if late <= 1800 else -(p // 2))
                e = got[oid]
                rt += e["restaurant"] + e["second_restaurant"]; ct += e["courier"]; pt += e["platform"]
            elif t > o["promised"] + 1800:
                v -= o["price"] // 2
        return {"at": t, "accepted": acc, "cancelled": cn, "delivered": dl, "value": v, "restaurant_total": rt, "courier_total": ct, "platform_total": pt}
    s, S = call("GET", "/summary", token="tops")
    if S != value_at(S["at"]):
        bad(f"summary differs: got {S} want {value_at(S['at'])}")
    ts = sorted({rnd.randrange(0, maxat + 1) for _ in range(12)} | {0, maxat})
    for t in ts:
        s, S = call("GET", f"/summary?as_of={t}", token="tops")
        if s != 200 or S != value_at(t):
            bad(f"summary as_of={t}: got {S} want {value_at(t)}")
            break
    sample = rnd.sample([x for x in sorted(orders) if not orders[x]["rewound"]], min(25, len([x for x in orders if not orders[x]["rewound"]])))
    for oid in sample:
        o = orders[oid]
        for t in [o["placed"] - 1, o["placed"], o["ready"], maxat] + [x for x in (o["dispatched_at"], o["picked_at"], o["p2_at"], o["delivered_at"], o["cancelled_at"]) if x is not None] + [rnd.randrange(0, maxat + 1)]:
            if t < 0 or t > maxat:
                continue
            s, b = call("GET", f"/orders/{oid}?as_of={t}", token="tops")
            if o["placed"] > t:
                if s != 404:
                    bad(f"order {oid} as_of={t} before placed -> {s}")
                continue
            can = o["cancelled_at"] if o["cancelled_at"] is not None and o["cancelled_at"] <= t else None
            d = o["dispatched_at"] if o["dispatched_at"] is not None and o["dispatched_at"] <= t and can is None else None
            p = o["picked_at"] if o["picked_at"] is not None and o["picked_at"] <= t else None
            p2 = o["p2_at"] if o["p2_at"] is not None and o["p2_at"] <= t else None
            dv = o["delivered_at"] if o["delivered_at"] is not None and o["delivered_at"] <= t else None
            both = p is not None and (p2 is not None or not o["srid"])
            st = "cancelled" if can is not None else "delivered" if dv is not None else "picked_up" if both else "dispatched" if d is not None else "placed"
            if s == 200 and b.get("eta", "MISSING") is not None:
                bad(f"order {oid} as_of={t} eta {b.get('eta','MISSING')!r}, must be null in a read of the past")
            got_t = (b.get("dispatched_at"), b.get("picked_up_at"), b.get("second_picked_up_at"), b.get("delivered_at"), b.get("status"), b.get("courier_id"), b.get("cancelled_at")) if s == 200 else None
            want_t = (d, p, p2, dv, st, o["courier"] if d is not None else None, can)
            if got_t != want_t:
                bad(f"order {oid} as_of={t}: got {got_t} want {want_t}")
    for q in ["-1", str(maxat + 1), "x", "1.5", ""]:
        s, b = call("GET", f"/summary?as_of={q}", token="tops")
        if s != 422:
            bad(f"summary as_of={q!r} -> {s}")
    n_del = sum(1 for o in orders.values() if o["delivered_at"] is not None)
    multi = sum(1 for c in cour.values() if c["cap"] > 1)
    print(f"seed={seed} couriers={nc} (cap>1: {multi}) orders accepted={len(orders)} delivered={n_del} model_checks={checked[0]} "
          f"late_reports={nlate[0]} events={nev} requests={len(LAT)} max_latency={max(LAT):.3f}s violations={len(VIOL)}")


if __name__ == "__main__":
    URL = sys.argv[1]
    seed = int(sys.argv[2])
    nc = int(sys.argv[3]) if len(sys.argv) > 3 else 8
    no = int(sys.argv[4]) if len(sys.argv) > 4 else 120
    run(seed, nc, no, 4)
    sys.exit(1 if VIOL else 0)
