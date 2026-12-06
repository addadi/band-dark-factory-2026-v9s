"""Stage-2 scenario driver: plays a day as the apps do (route-following couriers: leave at the response's `at`; after a report leave at once
for the first stop of the route the response leaves it with; wait at a pickup until ready_at), with every response replayed (lib.replay:
capacity, exact stop set, pickup<dropoff, on-its-way) and the day compared to an independent model: courier records, ledger with shared-travel
pay, summary, and as_of views of orders and summary at arbitrary past times."""
import heapq, random
from lib import *

RLOC = {"r1": (10, 12, 600), "r2": (200, 200, 300), "r3": (0, 0, 60)}
MAXHELD = [0]

class Sim2:
    def __init__(self, seed, caps, norders=100, day=2500, spread=12):
        self.rnd = random.Random(seed)
        self.caps = caps; self.n = len(caps); self.norders = norders; self.day = day; self.spread = spread
        self.body = reset_body(ncouriers=self.n, caps=caps)
        self.loc = {"c%d" % (i + 1): COURIER_LOCS[i % 12] for i in range(self.n)}
        self.leave = {c: 0 for c in self.loc}
        self.sched = {c: None for c in self.loc}
        self.board = {c: [] for c in self.loc}
        self.delivered_count = {c: 0 for c in self.loc}
        self.orders = {}; self.pay = {}; self.ledger = []
        self.heap = []; self.seq = 0; self.latest = 0; self.refused = 0; self.nresp = 0

    def push(self, t, kind, data=None):
        self.seq += 1; heapq.heappush(self.heap, (t, self.seq, kind, data)); return self.seq

    # ---- bookkeeping after every response
    def after(self, t, r, own=None):
        need(r[0] in (200, 201), "response %s %s" % (r[0], r[1]))
        self.latest = max(self.latest, t); self.nresp += 1
        for d in r[1]["dispatches"]:
            self.orders[d["order_id"]]["dispatched_at"] = t; self.orders[d["order_id"]]["courier"] = d["courier_id"]
        m = replay_model()
        need(m["enabled"], "replay model unavailable")
        for c, route in m["route"].items():
            MAXHELD[0] = max(MAXHELD[0], len(m["held"][c]))
            if not route:
                self.sched[c] = None; continue
            first = route[0]; key = (first["order_id"], first["action"])
            if self.sched[c] and self.sched[c][1] == key and c != own: continue
            if self.sched[c] is None or c == own: self.leave[c] = t
            o = self.orders[first["order_id"]]
            tgt = (RLOC[o["rid"]][0], RLOC[o["rid"]][1]) if first["action"] == "pickup" else o["drop"]
            arrive = self.leave[c] + travel(self.loc[c], tgt)
            when = max(arrive, o["ready_at"]) if first["action"] == "pickup" else arrive
            self.sched[c] = (self.push(when, "report", (c, key)), key)

    def place_order(self, t, rid, drop, price, cust):
        r = place(t, rid=rid, drop=drop, price=price, cust=cust)
        if r[0] == 409:
            err(r, 409, "no_capacity"); self.refused += 1; return
        need(r[0] == 201, "order %s %s" % (r[0], r[1]))
        o = r[1]["order"]
        need(o["ready_at"] == t + RLOC[rid][2] and o["promised_by"] == o["ready_at"] + travel(RLOC[rid][:2], drop) + 900 and o["placed_at"] == t, "order fields %s" % o)
        self.orders[o["order_id"]] = {"rid": rid, "drop": drop, "price": price, "ready_at": o["ready_at"], "promised_by": o["promised_by"], "placed_at": t,
                                      "cust": cust, "dispatched_at": None, "picked_up_at": None, "delivered_at": None, "courier": None}
        self.pay[o["order_id"]] = 0
        need(o["status"] == ("dispatched" if any(d["order_id"] == o["order_id"] for d in r[1]["dispatches"]) else "placed"), "order status vs dispatches")
        self.after(t, r)
        # §1.4 (strict): no courier that holds nothing while an accepted order is undispatched past its promised_by
        m = replay_model()
        idle = [c for c, h in m["held"].items() if not h]
        if idle:
            for oid, x in self.orders.items():
                need(not (x["dispatched_at"] is None and x["promised_by"] < t), "§1.4 courier(s) %s idle at %s while %s is undispatched past promised_by %s" % (idle[:2], t, oid, x["promised_by"]))

    def do_report(self, t, c, key, token):
        if not self.sched[c] or self.sched[c][0] != token: return
        oid, action = key
        o = self.orders[oid]
        tgt = (RLOC[o["rid"]][0], RLOC[o["rid"]][1]) if action == "pickup" else o["drop"]
        ev = "picked_up" if action == "pickup" else "delivered"
        r = report(int(c[1:]), ev, oid, t)
        need(r[0] == 200 and set(r[1]) == {"courier", "dispatches", "routes"}, "report %s %s: %s" % (ev, oid, r[1]))
        # shared travel pay
        blocks = abs(self.loc[c][0] - tgt[0]) + abs(self.loc[c][1] - tgt[1])
        if self.board[c]:
            for b in self.board[c]: self.pay[b] += 10 * blocks // len(self.board[c])
        self.loc[c] = tgt
        if action == "pickup":
            self.board[c].append(oid); o["picked_up_at"] = t
        else:
            self.board[c].remove(oid); o["delivered_at"] = t; self.delivered_count[c] += 1
            rest = o["price"] * 70 // 100
            cour = min(600 + self.pay[oid], o["price"] - rest)
            self.ledger.append({"order_id": oid, "courier_id": c, "restaurant_id": o["rid"], "second_restaurant_id": None, "second_restaurant": 0, "price": o["price"], "restaurant": rest, "courier": cour, "platform": o["price"] - rest - cour})
        self.sched[c] = None
        self.after(t, r, own=c)
        cr = r[1]["courier"]
        m = replay_model()
        need(cr["route"] == m["route"][c] and cr["order_ids"] == m["held"][c], "courier shown after report differs from model: %s" % cr)
        need((cr["location"]["x"], cr["location"]["y"]) == self.loc[c] and cr["delivered_count"] == self.delivered_count[c], "courier location/delivered_count %s vs %s %s" % (cr, self.loc[c], self.delivered_count[c]))

    def run(self, check_every=40):
        need(call("POST", "/_test/reset", self.body)[0] == 204, "reset")
        for k in range(self.norders):
            t = self.rnd.randrange(0, self.day); rid = self.rnd.choice(("r1", "r2", "r3"))
            bx, by = RLOC[rid][0], RLOC[rid][1]
            drop = (min(399, bx + self.rnd.randrange(0, self.spread)), min(399, by + self.rnd.randrange(0, self.spread)))
            self.push(t, "order", (rid, drop, self.rnd.randrange(1000, 100001, 13), self.rnd.choice((1, 2))))
        t = 0
        while t <= self.day + 5000:
            self.push(t, "tick"); t += 60
        n = 0
        while self.heap:
            t, _, kind, data = heapq.heappop(self.heap)
            if kind == "order": self.place_order(t, *data)
            elif kind == "tick":
                r = tick(t); need(r[0] == 200, r[1]); self.after(t, r)
            else: self.do_report(t, data[0], data[1], _)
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
        return {"order_id": oid, "placed_at": x["placed_at"], "dispatched_at": da, "picked_up_at": pa, "delivered_at": dl,
                "courier_id": x["courier"] if da is not None else None,
                "status": "delivered" if dl is not None else "picked_up" if pa is not None else "dispatched" if da is not None else "placed"}

    def compare(self, final=False):
        s = call("GET", "/summary", token=OPS)[1]
        need(s == self.exp_summary(self.latest), "summary %s != model %s" % (s, self.exp_summary(self.latest)))
        for t in {self.rnd.randrange(0, self.latest + 1) for _ in range(3)} | {0, self.latest}:
            s = call("GET", "/summary?as_of=%d" % t, token=OPS)
            need(s[0] == 200 and s[1] == self.exp_summary(t), "summary as_of=%d: %s != model %s" % (t, s[1], self.exp_summary(t)))
        ids = list(self.orders)
        sample = ids if final else self.rnd.sample(ids, min(len(ids), 8))
        for oid in sample:
            for t in {self.rnd.randrange(0, self.latest + 1) for _ in range(2)} | {self.latest}:
                e = self.exp_order(oid, t)
                r = call("GET", "/orders/%s?as_of=%d" % (oid, t), token=OPS)
                if e is None:
                    err(r, 404, "not_found"); continue
                need(r[0] == 200 and all(r[1][k] == v for k, v in e.items()), "order %s as_of=%d: %s != model %s" % (oid, t, {k: r[1].get(k) for k in e}, e))
        led = call("GET", "/ledger?limit=200", token=OPS)[1]["entries"] if len(self.ledger) <= 200 else None
        if led is not None:
            need(led == self.ledger, "ledger differs from the model (shared-travel pay / order):\n%s\n%s" % ([e for e in led if e not in self.ledger][:2], [e for e in self.ledger if e not in led][:2]))
        cs = call("GET", "/couriers", token=OPS)[1]["couriers"]
        m = replay_model()
        for c in cs:
            cid = c["courier_id"]
            need(c["route"] == m["route"][cid] and c["order_ids"] == m["held"][cid] and c["capacity"] == self.caps[int(cid[1:]) - 1], "courier %s record vs replay model" % cid)
            need((c["location"]["x"], c["location"]["y"]) == self.loc[cid] and c["delivered_count"] == self.delivered_count[cid], "courier %s location/count %s vs %s %s" % (cid, c, self.loc[cid], self.delivered_count[cid]))

def run_sim(seed, caps, **kw):
    s = Sim2(seed, caps, **kw); s.run(); return s

@check("S2sim.routes-day-mixed-capacities", "Stage 2 day: capacities 1-4, multi-stop routes; every response replayed (capacity, routes, on-its-way), pay/ledger/summary/as_of/couriers vs an independent model")
def _():
    run_sim(31, [1, 2, 3, 4, 2, 1, 4, 3], norders=110, day=2500)

@check("S2sim.routes-day-busy-small-fleet", "Stage 2 day: few couriers of capacity 3-4 and many orders (long routes, reorders, late values)")
def _():
    run_sim(32, [4, 3, 4], norders=120, day=2200, spread=20)

@check("S2sim.routes-day-capacity-one", "Stage 2 day with default capacity: behaves as stage 1")
def _():
    run_sim(33, [1, 1, 1, 1, 1], norders=70, day=2500)

@check("S2sim.routes-day-wide-spread", "Stage 2 day: long distances, late and undelivered-past-promise orders in the as_of views")
def _():
    run_sim(34, [2, 2, 4, 1], norders=80, day=3000, spread=90)

@check("S2sim.multi-order-routes-exercised", "(assumption) the stage-2 starting policy puts several orders on one courier at least once in the days above")
def _():
    if MAXHELD[0] < 2:
        raise Skip("no courier held 2+ orders in the sim days (policy dependent)")
