"""Scenario driver: plays a day as the customer/courier apps would, asserts every stated invariant on every response,
and compares /summary, /ledger and every order/courier to an independent model."""
import heapq, random, threading
from lib import *

class Sim:
    def __init__(self, seed, ncour=12, norders=120, day=3000, nrest=3, tick_every=60):
        self.rnd = random.Random(seed)
        self.ncour = ncour; self.norders = norders; self.day = day
        self.rest = [{"restaurant_id": "r%d" % i, "location": {"x": self.rnd.randrange(400), "y": self.rnd.randrange(400)},
                      "prep_seconds": self.rnd.choice([60, 300, 600, 900])} for i in range(1, nrest + 1)]
        body = reset_body(ncouriers=0)
        body["restaurants"] = self.rest
        self.cloc = {}
        for i in range(1, ncour + 1):
            loc = (self.rnd.randrange(400), self.rnd.randrange(400))
            body["couriers"].append({"courier_id": "c%d" % i, "location": {"x": loc[0], "y": loc[1]}, "token": ctok(i)})
            self.cloc[i] = loc
        self.body = body
        self.rl = {r["restaurant_id"]: (r["location"]["x"], r["location"]["y"], r["prep_seconds"]) for r in self.rest}
        self.orders = {}       # oid -> model dict
        self.cstate = {i: ("idle", None) for i in range(1, ncour + 1)}
        self.ledger_ids = []
        self.events = []       # heap (time, seq, kind, data)
        self.seq = 0
        self.now = 0
        self.refused = 0
        self.nreq = 0
        self.latest = 0

    def push(self, t, kind, data=None):
        self.seq += 1
        heapq.heappush(self.events, (t, self.seq, kind, data))

    def post_check(self, at, r):
        """after any 200/201 response: §1.4 and dispatch effect on the model"""
        self.latest = max(self.latest, at)
        j = r[1]
        for d in j.get("dispatches", []):
            c = int(d["courier_id"][1:]); oid = d["order_id"]
            m = self.orders.get(oid)
            need(m is not None and m["status"] == "placed", "§1.1/§1.3 dispatch of unknown/already dispatched order %s: %s" % (oid, m))
            need(self.cstate[c][0] == "idle", "§1.2/§1.3 dispatch to non-idle courier %s (state %s)" % (c, self.cstate[c]))
            m.update(status="dispatched", courier=c, dispatched_at=at)
            self.cstate[c] = ("to_pickup", oid)
            rx, ry, prep = self.rl[m["rid"]]
            arrive = at + travel(self.cloc[c], (rx, ry))
            pick = max(arrive, m["ready_at"])
            self.push(pick, "pickup", (c, oid))
        # §1.4: no idle courier while an accepted order is undispatched past promised_by
        idle = [c for c, s in self.cstate.items() if s[0] == "idle"]
        if idle:
            for oid, m in self.orders.items():
                need(not (m["status"] == "placed" and m["promised_by"] < at),
                     "§1.4 courier(s) %s idle at %s while order %s is undispatched past promised_by %s" % (idle[:3], at, oid, m["promised_by"]))

    def apply_order(self, at, rid, drop, price, cust):
        r = place(at, rid=rid, drop=drop, price=price, cust=cust)
        self.nreq += 1
        if r[0] == 409:
            err(r, 409, "no_capacity"); self.refused += 1; return
        need(r[0] == 201, "order %s %s" % (r[0], r[1]))
        o = r[1]["order"]
        rx, ry, prep = self.rl[rid]
        need(o["ready_at"] == at + prep and o["promised_by"] == at + prep + travel((rx, ry), drop) + 900 and o["placed_at"] == at and o["status"] in ("placed", "dispatched")
             and o["price"] == price and o["customer_id"] == "u%d" % cust, "order fields %s" % o)
        self.orders[o["order_id"]] = {"rid": rid, "drop": drop, "price": price, "ready_at": o["ready_at"], "promised_by": o["promised_by"],
                                      "status": "placed", "placed_at": at, "cust": cust}
        disp = [d for d in r[1]["dispatches"] if d["order_id"] == o["order_id"]]
        need(bool(disp) == (o["status"] == "dispatched"), "order shows %s but dispatches %s" % (o["status"], r[1]["dispatches"]))
        self.post_check(at, r)

    def run(self, check_every=25):
        r = call("POST", "/_test/reset", self.body); need(r[0] == 204, "reset")
        for k in range(self.norders):
            t = self.rnd.randrange(0, self.day)
            self.push(t, "order", (self.rnd.choice(self.rest)["restaurant_id"], (self.rnd.randrange(400), self.rnd.randrange(400)),
                                   self.rnd.randrange(1000, 100001, 7), self.rnd.choice((1, 2))))
        t = 0
        while t <= self.day + 4000:
            self.push(t, "tick", None); t += 60
        n = 0
        while self.events:
            t, _, kind, data = heapq.heappop(self.events)
            self.now = t
            if kind == "order":
                self.apply_order(t, *data)
            elif kind == "tick":
                r = tick(t); self.nreq += 1
                need(r[0] == 200, "tick %s" % (r[1],))
                self.post_check(t, r)
            elif kind == "pickup":
                c, oid = data
                r = report(c, "picked_up", oid, t); self.nreq += 1
                need(r[0] == 200, "pickup %s %s" % (r[0], r[1]))
                m = self.orders[oid]; m.update(status="picked_up", picked_up_at=t)
                self.cstate[c] = ("to_dropoff", oid)
                self.cloc[c] = self.rl[m["rid"]][:2]
                cr = r[1]["courier"]
                need(cr["status"] == "to_dropoff" and cr["order_id"] == oid and (cr["location"]["x"], cr["location"]["y"]) == self.cloc[c], "courier after pickup %s" % cr)
                self.push(t + travel(self.cloc[c], m["drop"]), "deliver", (c, oid))
                self.post_check(t, r)
            elif kind == "deliver":
                c, oid = data
                m = self.orders[oid]
                r = report(c, "delivered", oid, t); self.nreq += 1
                need(r[0] == 200, "deliver %s %s" % (r[0], r[1]))
                m.update(status="delivered", delivered_at=t)
                self.cstate[c] = ("idle", None)
                self.cloc[c] = m["drop"]
                self.ledger_ids.append(oid)
                self.post_check(t, r)   # applies the response's own dispatches (courier may be dispatched again)
                cr = r[1]["courier"]
                exp_status = self.cstate[c][0]
                need(cr["status"] == exp_status and cr["order_id"] == self.cstate[c][1], "courier shown as the response's dispatches leave it: %s vs model %s" % (cr, self.cstate[c]))
            n += 1
            if n % check_every == 0:
                self.compare()
        self.compare(final=True)

    def expected_value(self):
        v = 0
        for oid, m in self.orders.items():
            if m["status"] == "delivered":
                late = m["delivered_at"] - m["promised_by"]
                p = m["price"]
                v += p if late <= 0 else (p * (1800 - late) // 1800 if late <= 1800 else -(p // 2))
            elif self.latest > m["promised_by"] + 1800:
                v += -(m["price"] // 2)
        return v

    def compare(self, final=False):
        s = call("GET", "/summary", token=OPS)[1]
        dl = [oid for oid in self.ledger_ids]
        tot = [0, 0, 0]
        for oid in dl:
            m = self.orders[oid]
            rx, ry, _ = self.rl[m["rid"]]
            a, b, c = money(m["price"], rx, ry, m["drop"][0], m["drop"][1])
            tot[0] += a; tot[1] += b; tot[2] += c
        exp = {"at": self.latest, "accepted": len(self.orders), "delivered": len(dl), "value": self.expected_value(),
               "cancelled": 0, "restaurant_total": tot[0], "courier_total": tot[1], "platform_total": tot[2]}
        need(s == exp, "summary %s != model %s" % (s, exp))
        if final or len(dl) % 3 == 0:
            L = []; after = None
            while True:
                q = "?limit=%d" % self.rnd.choice((1, 7, 50, 200)) + ("&after=" + after if after else "")
                j = call("GET", "/ledger" + q, token=OPS)[1]
                L += j["entries"]
                if not j["has_more"]: break
                after = j["entries"][-1]["order_id"]
            need([e["order_id"] for e in L] == dl, "ledger order differs from delivered report order")
            for e in L:
                m = self.orders[e["order_id"]]
                rx, ry, _ = self.rl[m["rid"]]
                a, b, c = money(m["price"], rx, ry, m["drop"][0], m["drop"][1])
                need(e == {"order_id": e["order_id"], "courier_id": "c%d" % m["courier"], "restaurant_id": m["rid"], "price": m["price"],
                           "restaurant": a, "courier": b, "platform": c, "second_restaurant_id": None, "second_restaurant": 0}, "ledger entry %s" % e)
        for c, (st, oid) in self.cstate.items():
            j = get_courier(c)[1]
            need(j["status"] == st and j["order_id"] == oid, "courier c%d %s vs model %s" % (c, j, self.cstate[c]))
            loc = self.cloc[c]
            need((j["location"]["x"], j["location"]["y"]) == loc, "courier c%d location %s vs model %s" % (c, j["location"], loc))
        for oid, m in list(self.orders.items())[:: max(1, len(self.orders) // 15)] if not final else self.orders.items():
            j = get_order(oid, utok(m["cust"]))[1]
            need(j["status"] == m["status"], "order %s %s vs model %s" % (oid, j["status"], m["status"]))
            if m["status"] != "placed":
                need(j["courier_id"] == "c%d" % m["courier"] and j["dispatched_at"] == m["dispatched_at"], "order dispatch fields %s" % j)
            if m["status"] == "delivered":
                need(j["delivered_at"] == m["delivered_at"] and j["picked_up_at"] == m["picked_up_at"], "order times %s" % j)

@check("R1.scenario-small-day", "§1 all five invariants, §7 courier behaviour, §9 value/ledger/summary vs an independent model (12 couriers, 120 orders)")
def _():
    s = Sim(1); s.run()
    need(s.refused < 120, "everything refused")

@check("R1.scenario-busy-day", "§1/§9 many orders per courier (4 couriers, 150 orders) - queues, overdue guard, late values")
def _():
    s = Sim(2, ncour=4, norders=150, day=2400); s.run()

@check("R1.scenario-sparse-day", "§1 few orders, ticks only, long idle spans")
def _():
    s = Sim(3, ncour=6, norders=25, day=6000); s.run()

@check("R1.scenario-one-courier", "§1.2 a single courier: every order waits its turn; §1.4 on each response")
def _():
    s = Sim(4, ncour=1, norders=40, day=3000); s.run()

@check("R1.concurrency-50-in-flight", "§1/§2 up to 50 requests in flight: no courier or order dispatched twice, every response < 1 s, state consistent")
def _():
    reset(ncouriers=0)
    b = reset_body(ncouriers=0)
    for i in range(1, 31):
        b["couriers"].append({"courier_id": "c%d" % i, "location": {"x": i * 10, "y": i * 5}, "token": ctok(i)})
    need(call("POST", "/_test/reset", b)[0] == 204, "reset")
    loose().__enter__()
    res = []; lock = threading.Lock()
    errs = []
    def w(i):
        try:
            r = place(1000, rid="r%d" % (1 + i % 3), drop=((i * 17) % 400, (i * 29) % 400), price=2000 + i, cust=1 + i % 2)
        except Exception as e:
            with lock: errs.append(repr(e))
            return
        with lock: res.append(r)
    for rnd_ in range(3):
        ts = [threading.Thread(target=w, args=(i + rnd_ * 50,)) for i in range(50)]
        [t.start() for t in ts]; [t.join() for t in ts]
    need(not errs, "%d of 150 requests failed at the connection level (e.g. %s): 50 in flight must all be served" % (len(errs), errs[:1]))
    acc = [r for r in res if r[0] == 201]
    need(all(r[0] in (201, 409) for r in res), "statuses %s" % sorted({r[0] for r in res}))
    disp = [d for r in acc for d in r[1]["dispatches"]]
    cs = [d["courier_id"] for d in disp]; os_ = [d["order_id"] for d in disp]
    need(len(set(cs)) == len(cs) and len(set(os_)) == len(os_), "double dispatch under concurrency")
    need(len(cs) <= 30, "more dispatches than couriers")
    ods = call("GET", "/orders?limit=200", token=OPS)[1]["orders"]
    need(len(ods) == len(acc), "orders listed %d vs accepted %d" % (len(ods), len(acc)))
    need(len({o["order_id"] for o in ods}) == len(ods), "order ids unique")
    busy = {o["courier_id"] for o in ods if o["status"] != "placed"}
    need(busy == set(cs), "dispatched set matches")
