"""Stage-3 scenario driver: plays a day as the apps do and compares every view to an independent model. New over stage 2:
traffic (rate at each departure, promised_by at ready_at), shifts (no dispatch off shift; invariant 4 for on-shift couriers only), scheduled orders,
late reports (a courier whose app has no signal reports later with the `at` of its stop; it leaves its stop at the highest accepted at after the
response, R3-4), and `eta` of every order (model: leave time and place of each courier, rate at each departure, wait for ready_at, every unreported
stop no earlier than the highest accepted at). Every response is replayed (lib.replay) and every order object is checked on each GET."""
import heapq, random
from lib import *

RLOC = {"r1": (10, 12, 600), "r2": (200, 200, 300), "r3": (0, 0, 60)}
MAXHELD = [0]

def dist(a, b): return abs(a[0] - b[0]) + abs(a[1] - b[1])

class Sim3:
    def __init__(self, seed, caps, norders=100, day=2500, spread=12, traffic=None, shifts=None, sched=0.0, late=0.0, ticks=60):
        self.rnd = random.Random(seed)
        self.caps = caps; self.n = len(caps); self.norders = norders; self.day = day; self.spread = spread
        self.traffic = traffic; self.shifts = shifts or [None] * self.n; self.sched_p = sched; self.late_p = late; self.tick_every = ticks
        self.body = reset_body(ncouriers=self.n, caps=caps, shifts=self.shifts, traffic=traffic)
        self.loc = {"c%d" % (i + 1): COURIER_LOCS[i % 12] for i in range(self.n)}
        self.leave = {c: 0 for c in self.loc}
        self.sched = {c: None for c in self.loc}
        self.board = {c: [] for c in self.loc}
        self.delivered_count = {c: 0 for c in self.loc}
        self.orders = {}; self.pay = {}; self.ledger = []
        self.heap = []; self.seq = 0; self.latest = 0; self.refused = 0; self.nresp = 0; self.nlate = 0; self.nsched = 0

    def rate(self, t): return rate(self.traffic, t)

    def push(self, t, kind, data=None):
        self.seq += 1; heapq.heappush(self.heap, (t, self.seq, kind, data)); return self.seq

    def on_shift(self, c, t):
        sh = self.shifts[int(c[1:]) - 1]
        return sh is None or sh[0] <= t < sh[1]

    def stop_loc(self, first):
        o = self.orders[first["order_id"]]
        return (RLOC[o["rid"]][0], RLOC[o["rid"]][1]) if first["action"] == "pickup" else o["drop"]

    # ---- bookkeeping after every response
    def after(self, t, r, own=None):
        need(r[0] in (200, 201), "response %s %s" % (r[0], r[1]))
        self.latest = max(self.latest, t); self.nresp += 1
        for d in r[1]["dispatches"]:
            self.orders[d["order_id"]]["dispatched_at"] = self.latest; self.orders[d["order_id"]]["courier"] = d["courier_id"]
        m = replay_model()
        need(m["enabled"], "replay model unavailable")
        for c, route in m["route"].items():
            MAXHELD[0] = max(MAXHELD[0], len(m["held"][c]))
            if not route:
                self.sched[c] = None; continue
            first = route[0]; key = (first["order_id"], first["action"])
            if self.sched[c] and self.sched[c][1] == key and c != own: continue
            if self.sched[c] is None or c == own: self.leave[c] = self.latest
            o = self.orders[first["order_id"]]
            tgt = self.stop_loc(first)
            arrive = self.leave[c] + self.rate(self.leave[c]) * dist(self.loc[c], tgt)
            when = max(arrive, o["ready_at"]) if first["action"] == "pickup" else arrive
            send = when
            if self.rnd.random() < self.late_p:            # no signal: the report is sent later, with the `at` of the stop
                send = when + self.rnd.randrange(1, 400); self.nlate += 1
            self.sched[c] = (self.push(send, "report", (c, key, when)), key)
        self.check_inv4(self.latest)

    def check_inv4(self, t):
        """§1.4 for couriers who are ON SHIFT: none idle while an accepted order is undispatched past its promised_by"""
        m = replay_model()
        idle = [c for c, h in m["held"].items() if not h and self.on_shift(c, t)]
        if idle:
            for oid, x in self.orders.items():
                need(not (x["dispatched_at"] is None and x["promised_by"] < t), "§1.4 on-shift courier(s) %s idle at %s while %s is undispatched past promised_by %s" % (idle[:2], t, oid, x["promised_by"]))

    def place_order(self, t, rid, drop, price, cust, sched_extra):
        extra = {"scheduled_for": t + RLOC[rid][2] + sched_extra} if sched_extra is not None else None
        r = place(t, rid=rid, drop=drop, price=price, cust=cust, extra=extra)
        if r[0] == 409:
            err(r, 409, "no_capacity"); self.refused += 1; return
        need(r[0] == 201, "order %s %s" % (r[0], r[1]))
        o = r[1]["order"]
        ready = t + RLOC[rid][2] + (sched_extra or 0)
        need(o["ready_at"] == ready and o["promised_by"] == ready + self.rate(ready) * dist(RLOC[rid][:2], drop) + 900 and o["placed_at"] == t
             and o["scheduled_for"] == (ready if sched_extra is not None else None), "order fields %s (ready_at %s)" % (o, ready))
        if sched_extra is not None: self.nsched += 1
        self.orders[o["order_id"]] = {"rid": rid, "drop": drop, "price": price, "ready_at": o["ready_at"], "promised_by": o["promised_by"], "placed_at": t,
                                      "cust": cust, "dispatched_at": None, "picked_up_at": None, "delivered_at": None, "courier": None}
        self.pay[o["order_id"]] = 0
        need(o["status"] == ("dispatched" if any(d["order_id"] == o["order_id"] for d in r[1]["dispatches"]) else "placed"), "order status vs dispatches")
        self.after(t, r)
        e = self.etas().get(o["order_id"])
        need(o["eta"] == e, "eta of the order in its own response: %s expected %s (%s)" % (o["eta"], e, o))

    def do_report(self, t, c, key, token, at):
        if not self.sched[c] or self.sched[c][0] != token: return
        oid, action = key
        o = self.orders[oid]
        tgt = self.stop_loc({"order_id": oid, "action": action})
        ev = "picked_up" if action == "pickup" else "delivered"
        r = report(int(c[1:]), ev, oid, at)
        need(r[0] == 200 and set(r[1]) == {"courier", "dispatches", "routes"}, "report %s %s at %s (clock %s): %s" % (ev, oid, at, self.latest, r[1]))
        blocks = dist(self.loc[c], tgt)
        if self.board[c]:
            for b in self.board[c]: self.pay[b] += 10 * blocks // len(self.board[c])
        self.loc[c] = tgt
        if action == "pickup":
            self.board[c].append(oid); o["picked_up_at"] = at
        else:
            self.board[c].remove(oid); o["delivered_at"] = at; self.delivered_count[c] += 1
            rest = o["price"] * 70 // 100
            cour = min(600 + self.pay[oid], o["price"] - rest)
            self.ledger.append({"order_id": oid, "courier_id": c, "restaurant_id": o["rid"], "second_restaurant_id": None, "second_restaurant": 0, "price": o["price"], "restaurant": rest, "courier": cour, "platform": o["price"] - rest - cour})
        self.sched[c] = None
        self.after(at, r, own=c)        # the clock the service keeps rises with the report's at only (a late report sent at sim time t does not raise it)
        cr = r[1]["courier"]
        m = replay_model()
        need(cr["route"] == m["route"][c] and cr["order_ids"] == m["held"][c], "courier shown after report differs from model: %s" % cr)
        need((cr["location"]["x"], cr["location"]["y"]) == self.loc[c] and cr["delivered_count"] == self.delivered_count[c], "courier location/delivered_count %s vs %s %s" % (cr, self.loc[c], self.delivered_count[c]))

    # ---- model of eta (Delivery estimates)
    def etas(self):
        m = replay_model(); out = {}
        for c, route in m["route"].items():
            if not route: continue
            t = self.leave[c]; pos = self.loc[c]
            for st in route:
                o = self.orders[st["order_id"]]; tgt = self.stop_loc(st)
                arr = max(t + self.rate(t) * dist(pos, tgt), self.latest)
                if st["action"] == "pickup": t = max(arr, o["ready_at"])
                else: t = arr; out[st["order_id"]] = arr
                pos = tgt
        return out

    def run(self, check_every=40):
        need(call("POST", "/_test/reset", self.body)[0] == 204, "reset")
        for k in range(self.norders):
            t = self.rnd.randrange(0, self.day); rid = self.rnd.choice(("r1", "r2", "r3"))
            bx, by = RLOC[rid][0], RLOC[rid][1]
            drop = (min(399, bx + self.rnd.randrange(0, self.spread)), min(399, by + self.rnd.randrange(0, self.spread)))
            se = self.rnd.randrange(0, 1800) if self.rnd.random() < self.sched_p else None
            self.push(t, "order", (rid, drop, self.rnd.randrange(1000, 100001, 13), self.rnd.choice((1, 2)), se))
        t = 0
        while t <= self.day + 5000:
            self.push(t, "tick"); t += self.tick_every
        n = 0
        while self.heap:
            t, _, kind, data = heapq.heappop(self.heap)
            if kind == "order": self.place_order(t, *data)
            elif kind == "tick":
                r = tick(t); need(r[0] == 200, r[1]); self.after(t, r)
            else: self.do_report(t, data[0], data[1], _, data[2])
            n += 1
            if n % check_every == 0: self.compare()
        self.compare(final=True)
        need(all(not r for r in replay_model()["route"].values()), "every route empty at the end of the day")

    # ---- expected views
    def val(self, x, t):
        if x["delivered_at"] is not None and x["delivered_at"] <= t:
            late = x["delivered_at"] - x["promised_by"]; p = x["price"]
            return p if late <= 0 else (p * (1800 - late) // 1800 if late <= 1800 else -(p // 2))
        return -(x["price"] // 2) if t > x["promised_by"] + 1800 else 0

    def exp_summary(self, t):
        pl = [(oid, x) for oid, x in self.orders.items() if x["placed_at"] <= t]
        led = [e for e in self.ledger if self.orders[e["order_id"]]["delivered_at"] <= t]
        return {"at": t, "accepted": len(pl), "delivered": len(led), "value": sum(self.val(x, t) for _, x in pl),
                "cancelled": 0, "restaurant_total": sum(e["restaurant"] for e in led), "courier_total": sum(e["courier"] for e in led), "platform_total": sum(e["platform"] for e in led)}

    def exp_order(self, oid, t):
        x = self.orders[oid]
        if x["placed_at"] > t: return None
        def f(v): return v if v is not None and v <= t else None
        da, pa, dl = f(x["dispatched_at"]), f(x["picked_up_at"]), f(x["delivered_at"])
        return {"order_id": oid, "placed_at": x["placed_at"], "dispatched_at": da, "picked_up_at": pa, "delivered_at": dl, "eta": None,
                "courier_id": x["courier"] if da is not None else None,
                "status": "delivered" if dl is not None else "picked_up" if pa is not None else "dispatched" if da is not None else "placed"}

    def all_orders(self):
        out = []; after = None
        while True:
            r = call("GET", "/orders?limit=200" + ("&after=" + after if after else ""), token=OPS)
            need(r[0] == 200, r[1]); out += r[1]["orders"]
            if not r[1]["has_more"]: return out
            after = r[1]["orders"][-1]["order_id"]

    def compare(self, final=False):
        s = call("GET", "/summary", token=OPS)[1]
        need(s == self.exp_summary(self.latest), "summary %s != model %s" % (s, self.exp_summary(self.latest)))
        for t in {self.rnd.randrange(0, self.latest + 1) for _ in range(3)} | {0, self.latest}:
            s = call("GET", "/summary?as_of=%d" % t, token=OPS)
            need(s[0] == 200 and s[1] == self.exp_summary(t), "summary as_of=%d: %s != model %s" % (t, s[1], self.exp_summary(t)))
        et = self.etas()
        listed = self.all_orders()
        need([o["order_id"] for o in listed] == [o["order_id"] for o in sorted(listed, key=lambda o: (o["placed_at"], o["order_id"]))] and len(listed) == len(self.orders), "GET /orders paging/order")
        for o in listed:
            x = self.orders[o["order_id"]]
            st = "delivered" if x["delivered_at"] is not None else "picked_up" if x["picked_up_at"] is not None else "dispatched" if x["dispatched_at"] is not None else "placed"
            need(o["status"] == st and o["eta"] == et.get(o["order_id"]), "order %s status/eta: %s/%s expected %s/%s" % (o["order_id"], o["status"], o["eta"], st, et.get(o["order_id"])))
            need(o["delivered_at"] == x["delivered_at"] and o["picked_up_at"] == x["picked_up_at"] and o["dispatched_at"] == x["dispatched_at"],
                 "order %s times %s vs model %s" % (o["order_id"], (o["dispatched_at"], o["picked_up_at"], o["delivered_at"]), (x["dispatched_at"], x["picked_up_at"], x["delivered_at"])))
        ids = list(self.orders)
        sample = ids if final else self.rnd.sample(ids, min(len(ids), 8))
        for oid in sample:
            g = call("GET", "/orders/" + oid, token=OPS)[1]
            need(g["eta"] == et.get(oid), "GET /orders/%s eta %s expected %s" % (oid, g["eta"], et.get(oid)))
            for t in {self.rnd.randrange(0, self.latest + 1) for _ in range(2)} | {self.latest}:
                e = self.exp_order(oid, t)
                r = call("GET", "/orders/%s?as_of=%d" % (oid, t), token=OPS)
                if e is None:
                    err(r, 404, "not_found"); continue
                need(r[0] == 200 and all(r[1][k] == v for k, v in e.items()), "order %s as_of=%d: %s != model %s" % (oid, t, {k: r[1].get(k) for k in e}, e))
        led = call("GET", "/ledger?limit=200", token=OPS)[1]["entries"] if len(self.ledger) <= 200 else None
        if led is not None:
            need(led == self.ledger, "ledger differs from the model (acceptance order / shared-travel pay):\n%s\n%s" % ([e for e in led if e not in self.ledger][:2], [e for e in self.ledger if e not in led][:2]))
        cs = call("GET", "/couriers", token=OPS)[1]["couriers"]
        m = replay_model()
        for c in cs:
            cid = c["courier_id"]; sh = self.shifts[int(cid[1:]) - 1]
            need(c["route"] == m["route"][cid] and c["order_ids"] == m["held"][cid] and c["capacity"] == self.caps[int(cid[1:]) - 1], "courier %s record vs replay model" % cid)
            need(c["shift"] == ({"start": sh[0], "end": sh[1]} if sh else None), "courier %s shift %s vs %s" % (cid, c["shift"], sh))
            need((c["location"]["x"], c["location"]["y"]) == self.loc[cid] and c["delivered_count"] == self.delivered_count[cid], "courier %s location/count %s vs %s %s" % (cid, c, self.loc[cid], self.delivered_count[cid]))

TR1 = [(0, 20), (900, 32), (1800, 20), (2600, 45)]
TR2 = [(0, 33), (700, 7), (1500, 120)]

def run_sim(seed, caps, **kw):
    s = Sim3(seed, caps, **kw); s.run(); return s

@check("S3sim.traffic-day", "Traffic: a day with a changing rate: promised_by at ready_at, trips at the rate in force at departure, pay in blocks, eta, as_of views, ledger vs an independent model")
def _():
    run_sim(71, [1, 2, 3, 4, 2], norders=100, day=2600, traffic=TR1)
    run_sim(72, [2, 2, 1], norders=80, day=2400, traffic=TR2, spread=30)

@check("S3sim.shifts-day", "Shifts: couriers with shifts (some ending mid-day, some starting late): never dispatched off shift (replay), keep their orders, invariant 4 for on-shift couriers only, record shift")
def _():
    run_sim(73, [1, 2, 3, 2], norders=90, day=2600, shifts=[(0, 1500), (600, 2200), None, (1200, 10 ** 6)])
    run_sim(74, [3, 3], norders=70, day=2400, shifts=[(300, 1300), (1000, 3000)], traffic=TR1)

@check("S3sim.scheduled-day", "Scheduled orders: a day with scheduled orders (ready_at = scheduled_for, promised_by at ready_at, accepted/refused when placed), every view vs the model")
def _():
    s = run_sim(75, [2, 2, 4, 1], norders=100, day=2600, sched=0.5, traffic=TR1)
    need(s.nsched > 10, "scenario placed %d scheduled orders" % s.nsched) if s.nsched else None

@check("S3sim.late-reports-day", "Late reports: couriers whose app reports late with the at of the stop: effects at their own at, clock not lowered, ledger in acceptance order, dispatches at the highest at, value by delivered_at, eta, as_of (R3-1)")
def _():
    s = run_sim(76, [1, 2, 3, 4, 2], norders=110, day=2600, late=0.35, traffic=TR1)
    need(s.nlate > 10, "scenario sent %d late reports" % s.nlate)
    s = run_sim(77, [4, 3, 4], norders=120, day=2200, late=0.5, spread=20)
    need(s.nlate > 10, "scenario sent %d late reports" % s.nlate)

@check("S3sim.everything-day", "Stage 3 day: traffic + shifts + scheduled orders + late reports together; every view vs the model")
def _():
    run_sim(78, [2, 3, 1, 4, 2, 1], norders=130, day=2800, traffic=TR1, shifts=[(0, 2000), None, (500, 2600), (900, 10 ** 6), None, (0, 1200)], sched=0.3, late=0.3, spread=25)
    run_sim(79, [1, 1, 1], norders=60, day=2400, traffic=TR2, shifts=[(0, 1500), (800, 3000), None], sched=0.4, late=0.4)
